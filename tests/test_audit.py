"""Acceptance cases from docs/audit-fa/03-recommendations.md."""

from __future__ import annotations

import itertools
import math
from pathlib import Path
import subprocess
import sys
from dataclasses import replace

import pytest

from rpkclust.api_runner import _load_trace_input, process_request
from rpkclust.boundary import find_boundary
from rpkclust.candidates import generate_candidates, generate_nfor_candidates
from rpkclust.catalog import get_catalog
from rpkclust.config import Config
from rpkclust.constraints.posterior import compute_star_posterior
from rpkclust.constraints.stage1 import _align, _coupling, _structure, evaluate_stage1
from rpkclust.constraints.stage2 import compute_bit_use_prob, evaluate_stage2
from rpkclust.detectors.address import AddressDetector
from rpkclust.detectors.base import Context
from rpkclust.detectors.length_rule import LengthDetector
from rpkclust.detectors.sequence import SequenceDetector
from rpkclust.detectors.sparse import SparseDetector
from rpkclust.eval.ground_truth import extract_ground_truth_label, label_record, match_field
from rpkclust.io.loader import _parse_raw_eth_ip, load_hex_lines
from rpkclust.io.sessions import assign_sessions_and_directions, make_trace
from rpkclust.model import BoundaryResult, Candidate, Message, Pair, Trace
from rpkclust.pipeline import run_pipeline
from rpkclust.trace import capture_cache_key


def dataset(src: str, name: str, limit: int, **config: object) -> tuple[Trace, dict]:
    return _load_trace_input(dict(source_id=src, dataset_id=name, max_messages=limit), Config(**config))


def test_sample_sizes_shortfalls_and_parity() -> None:
    for size in (100, 500, 1000):
        name = f"bgp_{size}"
        spec = dict(source_id="binaryinferno", dataset_id=name)
        row = process_request(dict(cmd="benchmark_all", msg_count=size, **spec))["benchmarks"][0]
        assert row["requested"] == row["available"] == row["consumed"] == row["evaluated"] == size
        assert row["pairs"] == row["real_pairs"] == 0
        assert list(row["inferred_keywords"]) == ["both"]
    scaling = process_request(dict(cmd="scaling_benchmark", source_id="binaryinferno", protocol="bgp"))[
        "points"
    ]
    assert [r["consumed"] for r in scaling] == [100, 500, 1000]
    run = process_request(dict(cmd="run_dataset", **spec))["benchmark"]
    clusters = process_request(dict(cmd="cluster_messages", **spec))
    message = process_request(dict(cmd="message_trace", input=spec, workspace=True, message_id=0))
    overview = process_request(dict(cmd="pipeline_trace", input=spec, workspace=True))
    for other in (run, clusters, scaling[-1], message["meta"], overview["meta"]):
        assert other["id_hash"] == row["id_hash"]
    for other in (run, clusters, scaling[-1], message):
        assert other["boundary_B"] == overview["boundary"]["B"]
        assert other["v_measure"] == overview["metrics"]["v_measure"]
        assert other["inferred_keywords"]["both"]["offset"] == overview["stage2"]["both"]["winner"]["offset"]
    assert dataset("netplier", "tftp", 500)[1]["shortfall"] == 400
    trace, meta = dataset("binaryinferno", "dhcp_1000", 1000)
    assert meta["evaluated"] == 999
    assert trace.audit["labels"][733]["reason"] == "missing_type"


@pytest.mark.parametrize(
    "name, expected, offset, width",
    [
        ("hartip", (48, 48, 23), 1, 2),
        ("modbus_part1", (50, 46, 16), 7, 1),
        ("modbus_part2", (281, 281, 140), 7, 1),
    ],
)
def test_industrial_test_captures(name: str, expected: tuple[int, int, int], offset: int, width: int) -> None:
    trace, meta = dataset("iti", name, 500)
    assert (meta["consumed"], meta["evaluated"], len(trace.pairs)) == expected
    assert (meta["true_keyword"]["offset"], meta["true_keyword"]["length"]) == (offset, width)
    assert all(m.label == m.data[offset : offset + width].hex() for m in trace.messages if m.label)
    result = process_request(dict(cmd="benchmark_all", source_id="iti", dataset_id=name, max_messages=500))
    (row,) = result["benchmarks"]
    assert row["trace_id"] == meta["trace_id"] and row["duplicate_of"] is None
    assert row["v_measure"] is not None


def test_samples_and_canonical_data() -> None:
    files = [d for s in get_catalog().values() for d in s["datasets"] if d["file"].endswith(".pcap")]
    assert len(files) == 17 and len({d["sha256"] for d in files}) == 12
    assert sum(bool(d["duplicate_of"]) for d in files) == 5
    assert next(d["packets"] for d in files if d["file"] == "data/icsreal/modbus.pcap") == 39971
    for p, off in (("smb", 4), ("smb2", 12)):
        for n in (100, 500, 1000):
            assert dataset("binaryinferno", f"{p}_{n}", n)[1]["true_keyword"]["offset"] == off
        trace, meta = dataset("netplier", p, 100)
        assert meta["true_keyword"]["offset"] == off + 4
        if p == "smb":
            assert (len(trace.messages), len(trace.pairs)) == (91, 45)
            for pair in trace.pairs:
                a, b = trace.messages[pair.req_id], trace.messages[pair.resp_id]
                assert a.direction != b.direction and a.session_id == b.session_id == pair.session_id


def test_frame_ledger_and_reassembly() -> None:
    trace, m = dataset("icsreal", "dnp3", 1000)
    assert (m["frames"], m["n_raw"], m["evaluated"]) == (214, 117, 115)
    assert len(m["skipped_frames"]["empty_payload_padding"]) == 81
    assert [r["source_ids"] for r in trace.audit["labels"] if not r["valid"]] == [(19,), (21,)]
    trace, m = dataset("netplier", "dnp3", 1000, message_unit="application")
    assert len(trace.messages) == 106 and m["cleaning_info"]["reassembled"] == 8
    assert next(x.label for x in trace.messages if x.source_ids == (4, 5)) == "81"
    trace, m = dataset("netplier", "modbus", 1000, message_unit="application")
    assert len(m["cleaning_info"]["multi_unit_frames"]) == 17
    assert len(trace.messages) == m["evaluated"] == 139
    assert len({(x.source_ids, x.unit) for x in trace.messages}) == 139
    rec = label_record("modbus", Message(0, bytes.fromhex("0000000000030a880b"), label="08"), Config())
    assert (rec["raw"], rec["base"], rec["exception"], rec["disagreement"]) == (136, 8, 11, True)
    rec = label_record("modbus", Message(0, bytes.fromhex("0000000000030a880b")), Config(modbus_label="base"))
    assert rec["label"] == "08"


def test_invalid_transports_and_flow_boundaries() -> None:
    for ip in ("450000400000000000110000", "4400001c0000000000110000", "4500001c0000000000110000"):
        assert _parse_raw_eth_ip(bytes.fromhex(ip) + bytes(16), 101) is None
    a = Message(0, b"x", src="a", dst="b", sport=90, dport=80, transport="tcp")
    b = replace(a, id=1, transport="udp")
    c = replace(a, id=2, sport=80, dport=90)
    d = replace(a, id=3, src="b", dst="a", sport=80, dport=90, ts=500)
    sessions = assign_sessions_and_directions([a, b, c, d], Config())
    assert len({m.session_id for m in sessions}) == 4
    req = replace(a, id=2, ts=1)
    reply = replace(d, ts=2, direction="s2c")
    assert make_trace([a, req, reply]).pairs == [Pair(1, 2, 0, 1)]
    assert make_trace([a, reply]).pairs == [Pair(0, 1, 0, 2)]
    assert not make_trace([a, req]).pairs
    assert not make_trace([sessions[-1]]).pairs


def test_field_validation_and_raw_evidence() -> None:
    base = bytes(236) + bytes.fromhex("63825363")
    dhcp = base + bytes.fromhex("00010105350103ff")
    assert label_record("dhcp", Message(0, dhcp), Config())["offset"] == 246
    for d in [base, b"", base + b"\xff\x35\x01\x02", base + b"\x35\x02\x01", bytes(240) + b"\x35\x01\x02"]:
        assert extract_ground_truth_label("dhcp", d) is None
    assert extract_ground_truth_label("ntp", b"\x23") == "3"
    assert match_field(dict(offset=0, length=1, mask=7), 0, 1) == "partial"
    assert extract_ground_truth_label("tftp", b"\0\3") == "0003"
    t, _ = dataset("netplier", "tftp", 100)
    assert {m.direction for m in t.messages if m.data[:2] == b"\0\3"} == {"s2c"}
    assert extract_ground_truth_label("bgp", bytes(19)) is None
    assert extract_ground_truth_label("bgp", b"\xff" * 16 + b"\x00\x14\x02") is None
    assert extract_ground_truth_label("mavlink", bytes.fromhex("fd0000000000000302010000")) == "010203"
    smb = b"\xfeSMB" + bytes(8) + b"\x03\0" + bytes(6) + b"\x40\0\0\0" + bytes(40)
    rec = label_record("smb2", Message(0, smb + smb), Config())
    assert rec["commands"] == ["0300", "0300"]
    assert extract_ground_truth_label("smb2", bytes(4) + smb) == rec["label"]
    assert capture_cache_key({}, Config(), {"sha256": "a"}) != capture_cache_key(
        {}, Config(), {"sha256": "b"}
    )


def test_tlv_parser_not_a_tag_search() -> None:
    messages = [
        Message(i, bytes.fromhex(s))
        for i, s in enumerate(
            ["3501ff 01033501aa 350102 350103", "3501ff 010155 350104", "3501ff 010155 360104"]
        )
    ]
    cfg = Config(tlv_auto_params=False, tlv_min_presence=0.6)
    pool, _ = generate_nfor_candidates(messages, 3, cfg)
    c = next(c for c in pool if c.tlv_type == b"\x35")
    assert [c.extract(m) for m in messages] == [b"\x35\x02", b"\x35\x04", None]
    assert c.occurrences == {0: (8, 11), 1: (6, 9)}
    assert not generate_nfor_candidates([Message(0, b"\x35\x07\x01")], 0, cfg)[0]
    varied = [messages[0], Message(1, bytes.fromhex("3501ff 010155 35020405"))]
    assert all(c.tlv_type != b"\x35" for c in generate_nfor_candidates(varied, 3, cfg)[0])
    assert not generate_nfor_candidates(messages, 3, replace(cfg, tlv_min_repeats=5))[0]


def test_empty_direction_cap_and_no_labels() -> None:
    assert run_pipeline([]).keywords == {"both": None}
    assert evaluate_stage2([], evaluate_stage1([], [], 0, Config()), Config()) is None
    data = [Message(i, bytes([1, i + 1, 2 * i])) for i in range(4)]
    _, diag = generate_candidates(data, BoundaryResult(3, [], 3), Config(max_candidates=1))
    assert diag["removed_by_limit"] and diag["for_diagnostics"]["removed"]["constant_window"] == [[0, 1]]
    res = run_pipeline(data)
    assert res.keywords["s2c"] is None
    assert res.diagnostics["metrics"]["v_measure"] is None
    r = process_request(
        dict(cmd="pipeline_trace", input=dict(kind="custom", text="0000\n0000"), workspace=True)
    )
    assert r["stage2"]["both"]["winner"] is None
    assert r["meta"]["coverage"] == 0 and not r["meta"]["pairs"]
    assert all(m["ts"] is None and m["direction"] == "unk" and not m["keyword_ranges"] for m in r["messages"])


def test_detector_policies_and_address_extent() -> None:
    cfg = Config()
    msgs = [Message(i, (1 + i % 11).to_bytes(2, "big")) for i in range(100)]
    ctx = Context(msgs, 0, (0, 0), [], cfg)
    assert SparseDetector().check([m.data for m in msgs], ctx)
    assert not SparseDetector().check([m.data for m in msgs], replace(ctx, config=Config(method="legacy")))
    seq = [
        Message(i, bytes([n]), direction="s2c" if i % 2 else "c2s") for i, n in enumerate([1, 1, 2, 9, 3, 5])
    ]
    assert not SequenceDetector().check([m.data for m in seq], replace(ctx, messages=seq))
    data = [Message(i, bytes(n)) for i, n in enumerate([2, 4, 5])]
    assert not LengthDetector().check(
        [bytes([len(m.data)]) for m in data], replace(ctx, messages=data, config=Config(method="legacy"))
    )
    pairs = [Pair(2 * i, 2 * i + 1, 0) for i in range(3)]

    def swap(first: list[int]) -> list[Message]:
        return [
            Message(i, x.to_bytes(2, "big") + y.to_bytes(2, "big"), direction="s2c" if i % 2 else "c2s")
            for i, (x, y) in enumerate(v for x in first for v in [(x, 900 - x), (900 - x, x)])
        ]

    constant = swap([200] * 3)
    assert not AddressDetector().check(
        [m.data[:2] for m in constant], Context(constant, 0, (0, 0), pairs, cfg)
    )
    valid = swap([0, 256, 512])
    hit = AddressDetector().check([m.data[:2] for m in valid], Context(valid, 0, (0, 0), pairs, cfg))
    assert hit.length == 4 and find_boundary(valid, cfg, pairs).B == 4


def test_cluster_constraints_and_alignment() -> None:
    groups = {b"X": list(range(4))}
    for vals, expected in (("AAAB", 0.75), ("AAAA", 1), ("ABCD", 0.25)):
        assert _coupling(groups, dict(enumerate(range(4))), dict(enumerate(vals)))[b"X"] == expected
    for vals, expected in [("AABB", 0.1), ("AAABBB", 0.95), ("AAAAB", 0.1)]:
        rows = [Message(i, v.encode()) for i, v in enumerate(vals)]
        assert evaluate_stage1(rows, [Candidate("FOR", 0, 1)], 1, Config()).ranking[0].p_d == expected
    assert _structure([b"abc", b"ac"], "alignment") == pytest.approx(5 / 6)
    data = [b"aXYZb", b"ab", b"acb"]
    assert [bytes(x for x in row if x >= 0) for row in _align(data)] == data


def test_bit_conventions_and_exact_star_marginal() -> None:
    vals = [b"\0\0", b"\x00\x01", b"\x00\x01", b"\x00\x04"]
    _, info = compute_bit_use_prob(vals)
    assert info["q_k"] == pytest.approx([1, 1 / 3, 1 / 3])
    assert compute_bit_use_prob(vals, "little")[1]["msb"] == 10
    assert compute_bit_use_prob(vals, dmax_mode="m_equals_msb")[1]["D_max"] < info["D_max"]
    assert compute_bit_use_prob([b"\x00"])[0] == 0.5
    priors = dict(zip("mrsd", [0.76, 0.61, 0.88, 0.95]))
    f = dict(zip("mrsd", [0.8, 0.9, 0.9, 0.9]))
    b = dict(zip("mrsd", [0.8, 0.8, 0.8, 0.7]))
    weights = [0.0, 0.0]
    for k, *xs in itertools.product((0, 1), repeat=5):
        weights[k] += math.prod(
            (priors[n] if x else 1 - priors[n])
            * (f[n] if not k or x else 1 - f[n])
            * (b[n] if k or not x else 1 - b[n])
            for x, n in zip(xs, priors)
        )
    assert compute_star_posterior(priors, f, b) == pytest.approx(weights[1] / sum(weights))


def test_masked_keyword_and_discarded_pool_fields() -> None:
    result = process_request({"cmd": "pipeline_trace", "workspace": True, "input": {"dataset_id": "ntp"}})
    assert result["meta"]["true_keyword"]["mask"] == 7
    assert not result["candidates"]["true_in_pool"]
    assert not any(r["is_true"] for s in result["stage1"].values() for r in s["rows"])
    dhcp = process_request(
        {
            "cmd": "pipeline_trace",
            "workspace": True,
            "input": {"source_id": "binaryinferno", "dataset_id": "dhcp_500"},
        }
    )
    assert dhcp["candidates"]["missing_reason"] == "candidate limit"
    assert ["FOR", 242, 1, None] in dhcp["candidates"]["diagnostics"]["removed_by_limit"]


def test_same_message_identity_despite_header_lines() -> None:
    t = load_hex_lines("# title\n\n00 Read\n01 Reply", literal=True)
    assert [m.source_ids for m in t.messages] == [(3,), (4,)]
    assert not t.pairs
    assert all(not m.time_known and m.session_id == -1 for m in t.messages)
    assert not any(h.rule == "timestamp" for h in run_pipeline(t).boundary.hits)


def test_remote_only_uses_the_partner_field_and_valid_pairs() -> None:
    pairs = [Pair(2 * i, 2 * i + 1, 0) for i in range(4)]

    def score(other: int) -> float:
        rows = [
            Message(i, bytes([i % 2 if i < 7 else 9, other + i]), direction="s2c" if i % 2 else "c2s")
            for i in range(8)
        ]
        r = evaluate_stage1(
            rows,
            [Candidate("FOR", 0, 1)],
            1,
            Config(stage1_normalize=False),
            pairs + [Pair(0, 123, 0), Pair(1, 2, 0)],
        )
        assert r.details["valid_pairs"] == 4
        return r.ranking[0].p_r

    assert score(0) == score(41) == 0.75


def test_cli_external_truth_uses_direction_and_skips_blank_labels(tmp_path: Path) -> None:
    data = tmp_path / "input.csv"
    truth = tmp_path / "truth.csv"
    data.write_text("direction,hex\n0,00\n1,00\n0,00\n1,00\n", encoding="utf-8")
    truth.write_text("index,label\n0,same\n1,same\n2,\n3,same\n", encoding="utf-8")
    result = subprocess.check_output(
        [sys.executable, "-m", "rpkclust.cli", "eval", str(data), "--truth", str(truth)], text=True
    )
    assert "3 of 4 messages" in result and "V-measure:    1.0000" in result

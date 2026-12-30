"""Reference v3 checks, independent of changes to the scoring model."""

from __future__ import annotations

from dataclasses import replace

import pytest

from rpkclust.api_runner import process_request
from rpkclust.config import Config
from rpkclust.eval.fields import evaluated_labels, field_counts
from rpkclust.eval.ground_truth import label_record, prepare, prepare_file
from rpkclust.io.loader import load_pcap
from rpkclust.model import Candidate, KeywordResult, Message, Trace

APP = Config(message_unit="application")
STRICT = Config(reference_validation="strict")


def test_smb_datagram_normalization_preserves_origin_and_rejects_fragments() -> None:
    path = "data/netplier/smb_100.pcap"
    old, info = prepare_file(path, "smb", Config(), None)
    assert len(old.messages) == 91 and len(info["cleaning_info"]["smb_datagrams"]) == 8
    trace, meta = prepare_file(path, "smb", APP, None)
    assert len(trace.messages) == meta["evaluated"] == 99 and len(trace.pairs) == 45
    assert meta["reference_spans"] == {"4/1": 99}
    assert meta["cleaning_info"]["excluded"] == [((29,), "bad_signature")]
    datagrams = [r for r in trace.audit["labels"] if r["reconstruction"] == "netbios_datagram"]
    assert len(datagrams) == 8
    assert all(r["payload_offset"] == 86 and r["label"] == "25" for r in datagrams)
    raw = next(m for m in load_pcap(path).messages if m.source_ids == (65,))
    d = raw.data
    scoped = d[:47] + b"\x03abc" + d[47:]
    scoped = scoped[:10] + (len(scoped) - 14).to_bytes(2, "big") + scoped[12:]
    assert label_record("smb", replace(raw, data=scoped), APP)["offset"] == 90
    for bad in (d[:-1], d[:1] + b"\x03" + d[2:], d[:14] + b"\xc0" + d[15:], d[:13] + b"\x01" + d[14:]):
        assert not label_record("smb", replace(raw, data=bad), APP)["valid"]


def test_smb2_units_and_already_split_records() -> None:
    trace, meta = prepare_file("data/netplier/smb2_100.pcap", "smb2", APP, None)
    assert meta["evaluated"] == 107 and not meta["reference_warnings"]
    assert [
        (r["unit"], r["payload_offset"], r["label"])
        for r in trace.audit["labels"]
        if r["source_ids"] == (37,)
    ] == [(0, 16, "0500"), (1, 232, "0f00")]
    _, meta = prepare_file("data/binaryinferno/100/smb2.txt.input", "smb2", APP, None)
    assert meta["evaluated"] == 100
    assert meta["reference_warnings"] == {"next_command_outside_record": 3}
    bad = b"\xfeSMB\x40\x00" + bytes(14) + b"\x08" + bytes(43)
    assert label_record("smb2", Message(0, bad), STRICT)["reason"] == "invalid_next_command"
    assert not prepare(Trace([Message(0, bad)]), bad, "smb2", APP, None)[0].messages


def test_hart_ip_command_scope_and_inference_isolation() -> None:
    request = dict(cmd="pipeline_trace", workspace=True, input=dict(source_id="iti", dataset_id="hartip"))
    outer = process_request(request)
    run = process_request(dict(request, config={"hartip_label": "command"}))
    assert outer["meta"]["evaluated"] == 48
    assert run["meta"]["reference_spans"] == {"10/1": 2, "14/1": 34}
    assert run["meta"]["reference_classes"] == 9
    assert run["metrics"]["field_matches"]["total"] == 36
    assert run["meta"]["true_keyword"] is None
    assert sum(m["truth"]["reason"] == "no_embedded_command" for m in run["messages"]) == 12
    assert [m["cluster"] for m in outer["messages"]] == [m["cluster"] for m in run["messages"]]
    for side in outer["stage2"]:
        assert outer["stage2"][side]["winner"] == run["stage2"][side]["winner"]
    cfg = Config(hartip_label="command")
    expanded = bytes.fromhex("010003000001000f 2200 aa 05 01 00 00")
    assert label_record("hartip", Message(0, expanded), cfg)["offset"] == 11
    assert not label_record("hartip", Message(0, expanded[:-3] + b"\x05\0\0"), cfg)["valid"]


def test_mixed_mavlink_versions_share_numeric_class() -> None:
    v1 = bytes.fromhex("fe010001011e010000")
    v2 = bytes.fromhex("fd0100000001011e0000010000")
    signed = v2[:2] + b"\x01" + v2[3:] + bytes(13)
    trace, meta = prepare(
        Trace([Message(i, d) for i, d in enumerate((v1, v2, signed))]),
        v1 + v2 + signed,
        "mavlink",
        Config(),
        None,
    )
    assert [m.label for m in trace.messages] == ["1e"] * 3
    assert [r["raw_hex"] for r in trace.audit["labels"]] == ["1e", "1e0000", "1e0000"]
    assert meta["reference_classes"] == 1 and meta["true_keyword"] is None
    assert meta["reference_spans"] == {"5/1": 1, "7/3": 2}


def test_bgp_and_modbus_payload_coordinates() -> None:
    keepalive = b"\xff" * 16 + b"\x00\x13\x04"
    data = keepalive * 2
    trace, _ = prepare(Trace([Message(0, data)]), data, "bgp", APP, None)
    assert [r["payload_offset"] for r in trace.audit["labels"]] == [18, 37]
    assert not prepare(Trace([Message(0, data[:-1])]), data[:-1], "bgp", APP, None)[0].messages
    data = bytes.fromhex("0101000000020101") * 2
    trace, _ = prepare(Trace([Message(0, data)]), data, "modbus", APP, None)
    assert [r["payload_offset"] for r in trace.audit["labels"]] == [7, 15]


def test_strict_modbus_keeps_evidence_and_message_ids() -> None:
    path = "data/iti/modbus_test_data_part1.pcap"
    default, before = prepare_file(path, "modbus", Config(), None)
    trace, after = prepare_file(path, "modbus", STRICT, None)
    assert before["id_hash"] == after["id_hash"] and default.pairs == trace.pairs
    assert (before["evaluated"], after["evaluated"]) == (46, 34)
    assert after["reference_warnings"] == {"invalid_exception_length": 10, "invalid_trailing_bytes": 2}
    assert all(
        r["label"] is None and r["raw_hex"] == r["extracted"]
        for r in trace.audit["labels"]
        if r.get("warning")
    )


@pytest.mark.parametrize(
    "protocol,data",
    [
        ("ntp", b"\x23"),
        ("tftp", b"\xff\xff"),
        ("smb2", b"\xfeSMB" + bytes(10)),
        ("modbus", bytes.fromhex("0001000000020100")),
    ],
)
def test_flagged_references_are_reviewable(protocol: str, data: bytes) -> None:
    before = label_record(protocol, Message(0, data), Config())
    after = label_record(protocol, Message(0, data), STRICT)
    assert before["valid"] and before["warning"] and not after["valid"]
    assert after["extracted"] == before["label"] and after["reason"] == before["warning"]


def test_reference_positions_follow_each_tlv_and_overloaded_dhcp() -> None:
    head = bytes(236) + bytes.fromhex("63825363")
    first = head + bytes.fromhex("350103ff")
    second = head + bytes.fromhex("000104ffffff00350103ff")
    third = head[:108] + bytes.fromhex("350105ff") + head[112:] + bytes.fromhex("340101ff")
    trace, meta = prepare(
        Trace([Message(i, d) for i, d in enumerate((first, second, third))]),
        first + second + third,
        "dhcp",
        Config(),
        None,
    )
    assert meta["true_keyword"] is None and meta["reference_spans"] == {"242/1": 1, "249/1": 1, "110/1": 1}
    c = Candidate("NFOR", 240, 1, kind="tlv", tlv_type=b"\x35", occurrences={0: (240, 243), 1: (247, 250)})
    kw = KeywordResult("both", c, 0.9, 0.7, 0.8, 0.9, [{}])
    records = evaluated_labels(trace, {"both": kw})
    assert [r["match"] for r in records] == ["exact", "exact", "missing"]
    assert field_counts(records)["exact_ratio"] == pytest.approx(2 / 3)
    assert "match" not in trace.audit["labels"][0]


@pytest.mark.parametrize("key", ["hartip_label", "reference_validation"])
def test_invalid_reference_settings(key: str) -> None:
    assert process_request(dict(cmd="pipeline_trace", config={key: "x"}))["status"] == "error"

"""Real capture regressions and independent link-layer framing examples."""

from __future__ import annotations

import base64
import csv
import struct
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from rpkclust.api_runner import process_request
from rpkclust.catalog import SOURCES
from rpkclust.config import Config
from rpkclust.eval.ground_truth import (
    extract_ground_truth_label,
    label_record,
    match_field,
    prepare_file,
)
from rpkclust.eval.linklayer import LINK_FIELDS
from rpkclust.io.linklayer import LINK_PROTOCOLS, link_payload
from rpkclust.io.loader import _frames, load_pcap
from rpkclust.model import Message, Trace
from rpkclust.pipeline import run_pipeline

DATASETS = {d["protocol"]: d for d in SOURCES["linklayer"]["datasets"]}

# TShark label histograms. Keep the tests independent of the installed dissectors.
EXPECTED = {
    "wifi": "08:450 28:171 20:86 1d:54 0d:18 24:1",
    "wpan": "01:95 02:53 03:5 00:2",
    "epl": "05:257 01:249 03:242 04:242 06:11",
    "ethercat": "05:486 04:344 0a:62 0b:62 08:18 02:10 07:4",
    "ethernet": "88cc:12 8809:11",
    "vlan": "86dd:763 0800:586 9000:42 8809:12 0806:7 6002:2",
    "snap": "010b:2205 0111:46 2004:22 2000:12 2003:5",
    "arp": "0002:4 0001:3",
    "vtp": "01:3 02:2",
    "stp": "00:4 80:1",
    "udld": "01:19 02:10",
    "chdlc": "8035:24 0800:10 2000:4",
    "ppp": "c021:28 c227:10 8207:7 8021:4 0207:3",
    "lcp": "09:12 0a:12 01:2 02:2",
    "cdpcp": "01:4 02:3",
    "eap": "01:3 02:3 03:1",
    "pppoe": "09:1 07:1 19:1 65:1",
    "ipcp": "01:3 02:2 03:1",
    "ipv6cp": "01:2 02:2",
}


def _check_export(name: str, trace: Trace) -> None:
    with Path(f"data/linklayer/gt/{name}.csv").open(encoding="utf-8", newline="") as file:
        for m, ref, expected in zip(trace.messages, trace.audit["labels"], csv.DictReader(file), strict=True):
            assert (m.id, m.label, m.source_ids[0], m.unit) == (
                int(expected["index"]),
                expected["label"],
                int(expected["frame"]),
                int(expected["unit"]),
            )
            assert ref["payload_basis"] == "frame" and ref["payload_offset"] == int(expected["frame_offset"])
            assert ref["raw_hex"] == expected["raw_hex"]


def test_linklayer_catalog_and_api() -> None:
    assert set(DATASETS) == LINK_PROTOCOLS == set(LINK_FIELDS) == set(EXPECTED)
    result = process_request({"cmd": "benchmark_all", "source_id": "linklayer", "max_messages": 12})
    assert {r["protocol"] for r in result["benchmarks"]} == LINK_PROTOCOLS
    for row in result["benchmarks"]:
        assert "error" not in row and row["coverage"] == 1
        assert row["v_measure"] is not None and row["expected_B"] is None


@pytest.mark.parametrize("protocol", EXPECTED)
def test_real_frames_and_positions(protocol: str) -> None:
    item = DATASETS[protocol]
    trace, meta = prepare_file(item["file"], protocol, Config(reference_validation="strict"), None)
    expected = dict(pair.split(":") for pair in EXPECTED[protocol].split())
    assert Counter(m.label for m in trace.messages) == {k: int(v) for k, v in expected.items()}
    assert meta["frames"] == meta["evaluated"] == item["packets"]
    assert not trace.pairs and not meta["synthetic"] and not meta["skipped_frames"]
    _check_export(protocol, trace)
    frames = _frames(Path(item["file"]).read_bytes())
    for i, ((_, _, frame), m, row) in enumerate(
        zip(frames, trace.messages, trace.audit["labels"], strict=True), 1
    ):
        assert m.direction == "unk" and m.source_ids == (i,)
        assert frame[m.payload_start : m.payload_start + len(m.data)] == m.data
        pos = row["payload_offset"]
        assert frame[pos : pos + row["length"]].hex() == row["raw_hex"]
    assert extract_ground_truth_label(protocol, b"") is None


def test_ethercat_expansion_and_invalid_chains() -> None:
    cfg = Config(message_unit="application")
    trace, meta = prepare_file(DATASETS["ethercat"]["file"], "ethercat", cfg, None)
    assert meta["evaluated"] == 8140 and meta["reference_classes"] == 8
    assert meta["reference_spans"] == {"0/1": 8140}
    _check_export("ethercat_datagrams", trace)
    assert len({(m.source_ids, m.unit) for m in trace.messages}) == 8140
    assert [(m.source_ids, m.unit, m.payload_start, m.label) for m in trace.messages[2:4]] == [
        ((3,), 0, 16, "08"),
        ((3,), 1, 30, "07"),
    ]
    assert all(m.label == m.data[:1].hex() for m in trace.messages)
    first = bytes.fromhex("071100000000008000000000")
    last = bytes.fromhex("011200000000000000000000")
    chain = b"\x18\x10" + first + last
    assert extract_ground_truth_label("ethercat", chain) == "07"
    for bad in (chain[:-1], b"\x18\x10" + last + first, b"\x0c\x10" + first, b"\x18\x20" + chain[2:]):
        assert extract_ground_truth_label("ethercat", bad) is None


def _pcap(link: int, *packets: bytes) -> bytes:
    return struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, link) + b"".join(
        struct.pack("<IIII", 100, i, len(p), len(p)) + p for i, p in enumerate(packets)
    )


def test_upload_qinq_filters_before_limit_and_retains_source_coordinates() -> None:
    arp = bytes.fromhex("0001080006040001") + bytes(20)
    both = bytes(12) + bytes.fromhex("88a80001810000020806") + arp + bytes(10)
    data = _pcap(1, bytes(12) + b"\x08\x00", both[:-16], both, both)
    assert not load_pcap(data).messages
    raw = load_pcap(data, protocol="vlan")
    assert label_record("vlan", raw.messages[-1], Config())["offset"] == 20
    run = process_request(
        {
            "cmd": "pipeline_trace",
            "workspace": True,
            "input": {
                "kind": "upload",
                "format": "pcap",
                "base64": base64.b64encode(data).decode(),
                "protocol": "arp",
                "max_messages": 1,
            },
        }
    )
    assert run["meta"]["skipped_frames"] == {"other_protocol": [1], "truncated_link_payload": [2]}
    assert run["meta"]["available"] == 2
    (row,) = run["messages"]
    assert row["hex"] == arp.hex() and row["source_ids"] == (3,)
    assert (row["label"], row["truth"]["payload_offset"]) == ("0001", 28)


def test_masks_padding_and_compressed_ppp() -> None:
    for protocol, data, label in [
        ("wifi", b"\x88" + bytes(25), "28"),
        ("wpan", b"\x41\x88\x05", "01"),
        ("udld", b"\x22\x00\x00\x00", "02"),
        ("epl", b"\x85\xff\xf0", "05"),
    ]:
        rec = label_record(protocol, Message(0, data), Config())
        assert rec["label"] == label and match_field(rec, 0, 1) == "partial"
    assert link_payload(bytes(8) + bytes.fromhex("00000000000742420300000080") + bytes(39), 1, "stp") == (
        17,
        21,
    )
    for pdu in ("ff03002145", "002145", "2145", "ff032145"):
        assert extract_ground_truth_label("ppp", bytes.fromhex(pdu)) == "0021"
    assert link_payload(bytes.fromhex("c22703010004"), 50, "eap") == (2, 6)
    assert link_payload(bytes(24), 105, "wifi") == (0, 24)
    assert link_payload(bytes(5), 195, "wpan") == (0, 5)


@pytest.mark.parametrize(
    "protocol,data",
    [
        ("arp", "0001080006040001"),
        ("ppp", "ff0300"),
        ("eap", "01010004"),
        ("lcp", "01010005"),
        ("pppoe", "110900000001"),
        ("snap", "00000d010b"),
        ("wifi", "8000"),
        ("stp", "00000000"),
        ("udld", "01000000"),
        ("vtp", "0201"),
    ],
)
def test_malformed_headers_have_no_gt(protocol: str, data: str) -> None:
    assert extract_ground_truth_label(protocol, bytes.fromhex(data)) is None


def test_no_label_leakage_or_synthetic_pairing() -> None:
    cfg = Config(direction_mode="none")
    trace, _ = prepare_file(DATASETS["ppp"]["file"], "ppp", cfg, None)
    assert not trace.pairs
    blind = replace(trace, audit={}, messages=[replace(m, label=None) for m in trace.messages])
    a, b = run_pipeline(trace, cfg), run_pipeline(blind, cfg)
    assert a.keywords == b.keywords and a.clusters == b.clusters
    assert b.diagnostics["metrics"]["v_measure"] is None

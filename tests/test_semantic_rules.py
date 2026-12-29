"""Dataset rule statistics and streaming stage diagnostics."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from rpkclust.api_runner import process_request
from rpkclust.config import Config
from rpkclust.detectors.registry import DEFAULT_RULES, all_hits
from rpkclust.io.loader import load_hex_lines
from rpkclust.model import Candidate, KeywordResult, Message, Trace
from rpkclust.trace import build_rule_stats, keyword_ranges


def test_rule_counts_cover_all_widths_and_distinguish_message_support() -> None:
    trace = load_hex_lines("1100\n1100\n1101\n1100", literal=True)
    stats = build_rule_stats(trace, Config())
    constant = stats["rules"]["constant"]
    assert constant["checks"] == 3  # offsets 0/1, 0/2, 1/1
    assert constant["evaluated"] == [3, 3, 3, 3]
    assert constant["passed"] == [3, 3, 1, 3]
    fired = [h for h in stats["hits"] if h["rule"] == "constant"]
    assert len(fired) == 1
    assert fired[0]["outcomes"] == "1111"
    assert stats["rules"]["address"]["evaluated"] == [0] * 4
    assert stats["message_ids"] == [0, 1, 2, 3]


def test_fired_windows_match_registry_and_keep_both_address_fields() -> None:
    config = Config(method="legacy", hex_mode="alternate")
    trace = load_hex_lines("00010002\n00020001\n" * 3 + "00010002", config, literal=True)
    stats = build_rule_stats(trace, config)
    actual = [(h["rule"], h["offset"], h["length"]) for h in stats["hits"]]
    hits = all_hits(trace.messages, config, pairs=trace.pairs, detectors=DEFAULT_RULES)
    assert actual == [(h.rule, h.offset, h.length) for h in hits]
    address = next(h for h in stats["hits"] if h["rule"] == "address")
    assert address["width"] == 2 and address["length"] == 4
    assert address["outcomes"] == "111111?"


def test_long_messages_are_not_cut_at_inspector_limit() -> None:
    trace = Trace(messages=[Message(id=12, data=b"\x22" * 302), Message(id=16, data=b"\x22" * 304)])
    stats = build_rule_stats(trace, Config(enable_float=False, enable_length=False))
    assert stats["min_length"] == 302
    assert stats["message_ids"] == [12, 16]
    assert max(h["offset"] + h["length"] for h in stats["hits"]) == 302
    assert any(h["offset"] == 301 for h in stats["hits"])
    assert stats["rules"]["float"]["checks"] == 0
    assert not stats["rules"]["length"]["enabled"]


def test_actual_keyword_positions_handle_variable_tlv_and_empty_ranking() -> None:
    def keyword(field: Candidate, ranked: bool = True) -> KeywordResult:
        return KeywordResult("c2s", field, 0.9, 0.8, 0.7, 0.6, [{}] if ranked else [])

    tlv = Candidate(region="NFOR", offset=1, length=1, kind="tlv", tlv_type=b"\xaa")
    message = Message(id=20, data=bytes.fromhex("010203aa03112233"))
    assert keyword_ranges(message, keyword(tlv)) == [(3, 4), (5, 8)]
    assert keyword_ranges(Message(id=21, data=b"\xaa\x03\x11"), keyword(tlv)) == []
    fixed = Candidate(region="FOR", offset=4, length=3)
    assert keyword_ranges(message, keyword(fixed)) == [(4, 7)]
    assert keyword_ranges(message, keyword(fixed, ranked=False)) == []
    assert keyword_ranges(message, None) == []


def test_stats_are_bound_to_the_analyzed_input() -> None:
    spec = {"kind": "upload", "format": "hex", "text": "1100\n1101\n1102\n1103", "max_messages": 3}
    run = process_request({"cmd": "pipeline_trace", "workspace": True, "input": spec})
    req = {"cmd": "semantic_rules", "workspace": True, "input": spec, "trace_id": run["meta"]["trace_id"]}
    stats = process_request(req)
    assert stats["status"] == "ok"
    assert stats["message_ids"] == [m["id"] for m in run["messages"]] == [0, 1, 2]
    assert all("keyword_ranges" in m for m in run["messages"])
    stale = process_request({**req, "input": {**spec, "max_messages": 4}})
    assert stale["status"] == "error"
    json.dumps(stats, allow_nan=False)


def test_stage_stream_contains_each_input_and_output_in_execution_order() -> None:
    request = {
        "config": {"hex_mode": "alternate"},
        "cmd": "pipeline_trace", "workspace": True,
        "input": {"kind": "upload", "format": "hex", "text": "1100 Read\n1101 Reply\n1102 Write\n1103 Reply"},
    }
    process = subprocess.run(
        [sys.executable, "-m", "rpkclust.api_runner"],
        env={**os.environ, "RPK_STREAM": "1"}, cwd=Path(__file__).resolve().parents[1],
        input=json.dumps(request), text=True, capture_output=True, check=True, timeout=60,
    )
    lines = [json.loads(line) for line in process.stdout.splitlines()]
    result = lines.pop()
    assert result["status"] == "ok"
    starts, ends = lines[::2], lines[1::2]
    assert [s["stage"] for s in starts] == [
        "load", "boundary", "tagging", "candidates", "stage1", "stage1",
        "stage2", "stage2", "cluster", "metrics", "overview",
    ]
    assert [s["direction"] for s in starts[4:8]] == ["c2s", "s2c", "c2s", "s2c"]
    for start, end in zip(starts, ends):
        assert "ms" not in start and end["ms"] >= 0
        assert (start["stage"], start["direction"]) == (end["stage"], end["direction"])
        assert "facts" in end and "rows" in end
    assert ends[1]["facts"]["Boundary"] == result["boundary"]["B"]
    assert len(ends[2]["rows"]) == result["tagging"]["n_hits"]
    assert len(ends[3]["rows"]) == len(result["candidates"]["pool"])
    assert ends[9]["facts"]["V-measure"] == result["metrics"]["v_measure"]

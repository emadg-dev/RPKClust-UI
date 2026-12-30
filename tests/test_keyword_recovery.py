"""V4 keyword selection, evaluation, and live API regressions."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from rpkclust.api_runner import process_request
from rpkclust.candidates import generate_candidates
from rpkclust.cluster import cluster_messages
from rpkclust.config import Config
from rpkclust.constraints.repair import refine_keywords
from rpkclust.eval.fields import keyword_ranges, match_field, message_reference
from rpkclust.model import BoundaryResult, Candidate, Hit, KeywordResult, Message, Trace
from rpkclust.pipeline import run_pipeline


def _keyword(start: int, width: int, side: str = "both") -> KeywordResult:
    candidate = Candidate("FOR", start, width)
    return KeywordResult(side, candidate, 0.9, 0.8, 0.7, 0.6, [{"candidate": candidate}])


def _messages(data: list[bytes]) -> list[Message]:
    return [Message(i, d, direction="unk") for i, d in enumerate(data)]


def test_profiles_validation_and_serialization() -> None:
    cfg = Config(keyword_repair="extended", expand_windows=True, infer_masks=True, repair_lookahead=8)
    assert Config.from_json(cfg.to_json()) == cfg
    for mode in ("legacy", "paper"):
        old = replace(cfg, method=mode)
        assert old.keyword_repair == "off" and not old.infer_masks and not old.expand_windows
    for key, value in (
        ("keyword_repair", "yes"),
        ("infer_masks", 1),
        ("expand_windows", None),
        ("repair_min_messages", True),
        ("repair_lookahead", -1),
        ("repair_tlv_lookback", 257),
        ("repair_fragment_ratio", 1.1),
        ("repair_chain_support", float("nan")),
    ):
        with pytest.raises(ValueError):
            Config.from_dict({key: value})


def test_expansion_relaxes_only_constant_padding_and_alignment() -> None:
    rows = _messages([bytes([i, 0, i, 0, i, i]) for i in range(10)])
    boundary = BoundaryResult(5, [Hit("constant", 1, 1), Hit("checksum", 3, 1)], 6)
    base, _ = generate_candidates(rows, boundary, Config())
    cfg = Config(expand_windows=True)
    candidates, diag = generate_candidates(rows, boundary, cfg)
    assert Candidate("FOR", 1, 2) not in base
    assert Candidate("FOR", 1, 2) in candidates
    assert Candidate("FOR", 5, 1) in candidates
    assert not any(c.offset <= 3 < c.offset + c.length for c in candidates)
    assert [1, 2] in diag["for_diagnostics"]["expanded"]
    small, info = generate_candidates(rows, boundary, replace(cfg, max_candidates=4))
    assert len(small) == 4 and len(info["removed_by_limit"]) == len(candidates) - 4
    assert all(c.offset + c.length <= 6 for c in small)


def test_cap_reserves_space_for_early_padding_and_late_fields() -> None:
    rows = _messages([bytes([i, 0]) + bytes([i] * 30) for i in range(40)])
    boundary = BoundaryResult(31, [Hit("constant", 1, 1)], 32)
    cfg = Config(expand_windows=True, max_candidates=8)
    candidates, diag = generate_candidates(rows, boundary, cfg)
    assert len(candidates) == 8 and diag["removed_by_limit"]
    assert Candidate("FOR", 0, 2) in candidates
    assert Candidate("FOR", 31, 1) in candidates


def test_length_repair_and_insufficient_evidence() -> None:
    rows = _messages([bytes([i % 5, i % 3]) + bytes(i % 5) for i in range(100)])
    base = {"both": _keyword(0, 1)}
    cfg = Config(keyword_repair="conservative")
    assert refine_keywords(rows[:31], 1, base, cfg) == base
    assert refine_keywords(rows, 1, base, replace(cfg, repair_lookahead=0))["both"].candidate.offset == 0
    key = refine_keywords(rows, 1, base, cfg)["both"]
    assert key.repair["reason"] == "length" and key.candidate.offset == 1
    assert key.posterior is None and key.ranking == base["both"].ranking
    assert base["both"].posterior == 0.9


def test_joint_veto_and_prefix_mode() -> None:
    rows = _messages([bytes([i % 4, int(i == 0), i]) for i in range(100)])
    keys = {"c2s": _keyword(0, 2, "c2s"), "s2c": _keyword(2, 1, "s2c")}
    cfg = Config(keyword_repair="conservative")
    kept = refine_keywords(rows, 3, keys, cfg)
    assert all(kept[s].candidate == keys[s].candidate for s in keys)
    assert kept["c2s"].repair["withheld"] == "prefix"
    extended = refine_keywords(rows, 3, keys, replace(cfg, keyword_repair="extended"))
    assert extended["c2s"].repair["reason"] == "prefix"
    assert extended["s2c"].repair["reason"] == "fragmentation"
    assert all(k.candidate == Candidate("FOR", 0, 1) for k in extended.values())


def test_option_presence_on_unseen_and_truncated_messages() -> None:
    rows = _messages([bytes([19, 1, i % 3, 10, 2, 0, 0, 11, 3, 0, 0, 0]) for i in range(100)])
    cfg = Config(keyword_repair="conservative")
    keys = {"both": _keyword(0, 1)}
    kw = refine_keywords(rows + [Message(101, b"\xff")], 1, keys, cfg)["both"]
    assert kw.repair["reason"] == "option" and kw.repair["chain_support"] == pytest.approx(100 / 101)
    assert kw.candidate.extract(Message(102, b"\x13\x01\x08")) == b"\x08"
    for incorrect in (b"\x13", b"\x13\x01", b"\x15\x01\x08", b"\x13\x02\x08"):
        m = Message(103, incorrect)
        assert kw.candidate.extract(m) is None
        assert not keyword_ranges(m, kw)
        assert message_reference({"valid": True, "offset": 2, "length": 1}, m, kw)["match"] == "missing"


def test_infer_mask_and_score_only_exact_bits() -> None:
    # Three low bits determine size. Higher bits change independently.
    rows = _messages([bytes([i % 16]) + bytes(i % 8) for i in range(160)])
    keys = refine_keywords(rows, 1, {"both": _keyword(0, 1)}, Config(infer_masks=True))
    kw = keys["both"]
    assert kw.candidate.mask == 7 and kw.posterior is None
    assert kw.repair["mask_search"]["best_masks"] == [7]
    assert len(set(cluster_messages(rows, keys).values())) == 8
    assert kw.candidate.key() != Candidate("FOR", 0, 1).key()
    spec = {"valid": True, "offset": 0, "length": 1, "mask": 7, "bits": (5, 7)}
    ref = message_reference(spec, rows[1], kw)
    assert ref["match"] == "exact" and ref["inferred_mask"] == 7
    assert match_field(spec, 0, 1, 3) == "partial"
    assert match_field(spec, 0, 1, 0xF0) == "miss"
    assert match_field(spec, 0, 1) == "partial"
    with pytest.raises(ValueError):
        Candidate("FOR", 0, 2, mask=7)


def test_ambiguous_masks_keep_full_byte() -> None:
    rows = _messages([bytes([(i % 4) + (i % 2) * 128]) + bytes(i % 2) for i in range(100)])
    kw = refine_keywords(rows, 1, {"both": _keyword(0, 1)}, Config(infer_masks=True))["both"]
    assert kw.candidate.mask is None
    assert len(kw.repair["mask_search"]["best_masks"]) > 1


def test_pipeline_is_blind_and_export_matches_clusters(tmp_path: Path) -> None:
    rows = _messages([bytes([i % 5, i % 3]) + bytes(i % 5) for i in range(100)])
    cfg = Config(keyword_repair="extended", infer_masks=True, expand_windows=True)
    trace = Trace([replace(m, label=str(m.id % 7)) for m in rows], audit={"protocol": "unrelated"})
    first = run_pipeline(trace, cfg, output_dir=str(tmp_path), capture=True)
    second = run_pipeline(Trace(rows), cfg)
    assert not first.trace.errors and first.keywords["both"] is not None
    assert first.keywords == second.keywords and first.clusters == second.clusters
    assert first.keywords == first.trace.stage2
    saved = json.loads((tmp_path / "keywords.json").read_text())["both"]
    assert saved["repair"] == first.keywords["both"].repair


def test_workspace_reports_recovery_separately_from_original_rank() -> None:
    request = {
        "cmd": "pipeline_trace",
        "workspace": True,
        "input": {"kind": "dataset", "source_id": "binaryinferno", "dataset_id": "bgp_100"},
        "config": {"keyword_repair": "conservative"},
    }
    report = process_request(request)
    assert report["status"] == "ok" and report["consistency"]["ok"]
    stage = report["stage2"]["both"]
    assert stage["winner"]["offset"] == 18 and stage["winner_match"] == "exact"
    assert stage["rows"][0]["offset"] == 17 and not stage["rows"][0]["is_true"]
    assert stage["repair"]["reason"] == "length"
    assert report["metrics"]["field_matches"]["exact"] == 100
    assert report["messages"][0]["keyword_ranges"] == [(18, 19)]
    detail = process_request(dict(request, cmd="message_trace", message_id=0))
    assert detail["status"] == "ok" and detail["inferred_keywords"]["both"] == stage["winner"]


def test_cli_exports_recovered_field_without_fabricating_probability(tmp_path: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "rpkclust.cli",
        "run",
        "data/binaryinferno/100/bgp.txt.input",
        "--protocol",
        "bgp",
        "--config",
        "docs/v4-conservative.json",
        "--out",
        str(tmp_path),
        "--explain",
    ]
    output = subprocess.run(command, capture_output=True, check=True, text=True)
    assert "Repaired (length)" in output.stdout and "Original ranking selected offset=17" in output.stdout
    keyword = json.loads((tmp_path / "keywords.json").read_text())["both"]
    assert keyword["posterior"] is None and keyword["offset"] == 18
    assert keyword["ranking"][0]["offset"] == 17
    assert json.loads((tmp_path / "manifest.json").read_text())["field_matches"]["exact"] == 100

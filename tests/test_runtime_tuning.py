"""Exercise runtime controls through the native scorer, joint ranking and workspace."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from bench_ablation import adjust
from rpkclust.api_runner import process_request
from rpkclust.config import Config
from rpkclust.constraints.posterior import combine_two_stage
from rpkclust.constraints.stage1 import evaluate_stage1
from rpkclust.constraints.stage2 import evaluate_stage2, rank_pairs
from rpkclust.model import Candidate, Message, Pair, Trace


@pytest.mark.parametrize(
    "key,value",
    [
        ("bituse_weight", 0),
        ("bituse_weight", 0.49),
        ("bituse_weight", 1.01),
        ("bituse_weight", True),
        ("bituse_weight", float("nan")),
        ("min_cluster_entropy", -0.01),
        ("min_cluster_entropy", 1.1),
        ("dimension_capacity", 1),
        ("unique_partitions", "no"),
        ("similarity_coverage", 0),
    ],
)
def test_workspace_rejects_invalid_tuning(key: str, value: object) -> None:
    result = process_request({"workspace": True, "cmd": "pipeline_trace", "config": {key: value}})
    assert result["status"] == "error" and key in result["message"]


def test_tuning_roundtrip_and_fixed_profiles() -> None:
    cfg = Config(
        dimension_capacity=False,
        min_cluster_entropy=0.15,
        similarity_coverage=True,
        unique_partitions=True,
        bituse_weight=0.65,
    )
    assert Config.from_json(cfg.to_json()) == cfg
    for method in ("paper", "legacy"):
        old = Config.from_dict(dict(cfg.to_dict(), method=method))
        assert not old.dimension_capacity and not old.similarity_coverage and not old.unique_partitions
        assert old.bituse_weight == 1 and old.min_cluster_entropy == 0


@pytest.mark.parametrize(
    "case,values,changes",
    [
        ("capacity", list(range(128)) * 3, {"dimension_capacity": True}),
        ("entropy", [0] * 498 + [1, 1], {"min_cluster_entropy": 0.10}),
        ("coverage", [0, 0, 0, 1], {"similarity_coverage": True}),
        ("unique", [0, 0, 1, 1, 2, 2, 2], {"unique_partitions": True}),
    ],
)
def test_runtime_agrees_with_isolated_experiments(case: str, values: list[int], changes: dict) -> None:
    trace = Trace([Message(i, bytes([v, 255 - v]), direction="unk") for i, v in enumerate(values)])
    fields = [Candidate("FOR", i, 1) for i in range(2)]
    before = Config(dimension_capacity=False, min_cluster_entropy=0)
    old = evaluate_stage1(trace.messages, fields, 2, before, direction="both")
    expected = adjust(old, case, fields, trace, "both", before)
    after = evaluate_stage1(trace.messages, fields, 2, replace(before, **changes), direction="both")
    assert after.top_k == expected.top_k
    assert len(after.ranking) == len(fields)
    if case == "unique":
        assert after.details["observations"][fields[1].key()]["equivalent_rank"] == 1
    else:
        assert after.ranking[0].p_f == pytest.approx(expected.ranking[0].p_f)
        assert after.ranking[0].p_f != old.ranking[0].p_f
        if case != "coverage":
            assert after.details["observations"][fields[0].key()]["dimension"]["reasons"] == [case]


def test_bit_weight_retains_measurement_in_both_ranking_paths() -> None:
    rows = []
    pairs = []
    for i in range(10):
        value = (i % 2) + 1
        rows.extend(
            [
                Message(2 * i, bytes([value, value + 2])),
                Message(2 * i + 1, bytes([value + 4, value + 6]), direction="s2c"),
            ]
        )
        pairs.append(Pair(2 * i, 2 * i + 1, 0))
    cfg = Config(bituse_weight=0.5, unique_partitions=True)
    fields = [Candidate("FOR", i, 1) for i in range(2)]
    stages = {d: evaluate_stage1(rows, fields, 2, cfg, pairs, d) for d in ("c2s", "s2c")}
    keys, ranked = rank_pairs(rows, stages, fields, cfg)
    assert len(ranked) == 1
    sides = []
    for d, stage in stages.items():
        normal = evaluate_stage2(rows, stage, replace(cfg, bituse_weight=1), d)
        kw = evaluate_stage2(rows, stage, cfg, d)
        assert kw.p_bit == normal.p_bit == keys[d].p_bit
        p = kw.p_bit
        bit = math.sqrt(p) / (math.sqrt(p) + math.sqrt(1 - p))
        assert kw.ranking[0]["effective_bit"] == pytest.approx(bit)
        assert bit != p
        assert kw.posterior == pytest.approx(combine_two_stage(kw.p_f, bit, kw.p_offset))
        sides.append(combine_two_stage(ranked[0]["prior"], bit, kw.p_offset))
    assert ranked[0]["posterior"] == pytest.approx(math.sqrt(math.prod(sides)))


def test_paired_workspace_diagnostics_and_export() -> None:
    request = {
        "workspace": True,
        "cmd": "pipeline_trace",
        "input": {"dataset_id": "modbus"},
        "config": {"bituse_weight": 0.65, "similarity_coverage": True, "unique_partitions": True},
    }
    result = process_request(request)
    assert result["status"] == "ok"
    assert result["meta"]["settings"]["bituse_weight"] == 0.65
    score = result["stage2"]["c2s"]["rows"][0]
    assert score["p_bit"] != score["effective_bit"]
    assert "m_coverage" in result["stage1"]["c2s"]["rows"][0]
    msg = process_request(dict(request, cmd="message_trace", message_id=0))
    assert msg["status"] == "ok"
    assert msg["v_measure"] == result["metrics"]["v_measure"]

"""Invariants for the isolated keyword-selection experiments."""

from __future__ import annotations

from dataclasses import replace

import pytest

from bench_ablation import adjust, choose, exercises, reject, reweight
from rpkclust.config import Config
from rpkclust.constraints.posterior import compute_star_posterior
from rpkclust.constraints.stage1 import evaluate_stage1
from rpkclust.eval.ground_truth import prepare
from rpkclust.model import Candidate, Message, Pair, Trace


def _stage(values: list[int], cfg: Config) -> tuple:
    messages = [Message(i, bytes([v, 255 - v]), direction="unk") for i, v in enumerate(values)]
    pool = [Candidate("FOR", i, 1) for i in range(2)]
    stage = evaluate_stage1(messages, pool, 2, cfg, direction="both")
    return Trace(messages), pool, stage


def test_dimension_penalty_and_pair_priors() -> None:
    cfg = Config(dimension_capacity=False, min_cluster_entropy=0.0)
    msgs = []
    pairs = []
    for i in range(128 * 3):
        data = bytes([i % 128, i % 4])
        msgs.extend((Message(i * 2, data), Message(i * 2 + 1, data, direction="s2c")))
        pairs.append(Pair(2 * i, 2 * i + 1, 0, 0.1))
    pool = [Candidate("FOR", i, 1) for i in range(2)]
    trace = Trace(msgs, pairs)
    stage = evaluate_stage1(msgs, pool, 2, cfg, pairs, "c2s")
    changed = adjust(stage, "capacity", pool, trace, "c2s", cfg)
    assert all(x.p_d == 0.95 for x in stage.ranking)
    assert {x.candidate.offset: x.p_d for x in changed.ranking} == {0: 0.1, 1: 0.95}
    old, new = stage.details["paired_priors"], changed.details["paired_priors"]
    assert new[1] == old[1]
    assert all(a < b for a, b in zip(new[0], old[0]))
    assert not reject(replace(stage.ranking[0], candidate=Candidate("FOR", 0, 2)), "capacity")


def test_entropy_and_equivalent_partitions() -> None:
    cfg = Config(dimension_capacity=False, min_cluster_entropy=0.0)
    trace, pool, stage = _stage([0] * 498 + [1, 1], cfg)
    assert all(reject(x, "entropy") for x in stage.ranking)
    assert all(not reject(x, "capacity") for x in stage.ranking)
    assert not reject(_stage([0, 1, 0, 1], cfg)[2].ranking[0], "entropy")
    unique = adjust(stage, "unique", pool, trace, "both", cfg)
    assert unique.top_k == pool[:1]
    assert stage.top_k == pool


def test_coverage_assigns_neutral_weight_to_missing_similarity() -> None:
    cfg = Config(dimension_capacity=False, min_cluster_entropy=0.0)
    trace, pool, stage = _stage([1, 1, 1, 2], cfg)
    item = stage.ranking[0]
    assert item.p_d == 0.1
    updated = adjust(stage, "coverage", pool, trace, "both", cfg).ranking[0]
    expected = compute_star_posterior(
        {"d": 0.1, 0: (3 * item.p_m + 0.5) / 4, 2: item.p_s},
        {"d": 0.9, 0: 0.8, 2: 0.9},
        {"d": 0.7, 0: 0.8, 2: 0.8},
    )
    assert updated.p_f == pytest.approx(expected)


def test_reference_does_not_change_fields_or_randomize_short_traces() -> None:
    cfg = Config(dimension_capacity=False, min_cluster_entropy=0.0)
    trace, pool, stage = _stage([0, 1, 2, 0, 1, 2], cfg)
    keys, pairs = choose(trace, {"both": stage}, pool, cfg)
    assert reweight(keys, pairs, 1) == keys
    trace, meta = prepare(trace, b"example", "", cfg, None)
    blind = list(exercises(trace, meta, 2))
    tagged = replace(trace, messages=[replace(m, label=str(m.id)) for m in trace.messages])
    labeled = list(exercises(tagged, dict(meta, evaluated=6), 2))
    assert all(b["v"] is None and b["fields"] == a["fields"] for a, b in zip(labeled, blind))
    assert all(r["reused"] for r in labeled if r["seed"] == 1)

"""Guard the ranking policy separately from reference extraction and V-measure."""

from __future__ import annotations

from dataclasses import replace

import pytest

from rpkclust.api_runner import process_request
from rpkclust.config import Config
from rpkclust.constraints.posterior import compute_star_posterior
from rpkclust.constraints.stage1 import evaluate_stage1
from rpkclust.eval.ground_truth import prepare_file
from rpkclust.model import Candidate, Message, Pair
from rpkclust.pipeline import run_pipeline


def test_singletons_cannot_accumulate_remote_evidence() -> None:
    msgs = [
        Message(i, bytes([i // 2, i % 2]), direction="s2c" if i % 2 else "c2s")
        for i in range(24)
    ]
    pairs = [Pair(i, i + 1, 0) for i in range(0, 24, 2)]
    field = Candidate("FOR", 0, 1)
    result = evaluate_stage1(msgs, [field], 2, Config(), pairs)
    (score,) = result.ranking
    assert result.details["raw"][field.key()][1] == 1
    assert score.p_r == pytest.approx(0.20)
    # No similarity or structure observations are possible in a singleton.
    expected = compute_star_posterior(
        {"d": 0.1, "r": 0.20}, {"d": 0.9, "r": 0.9}, {"d": 0.7, "r": 0.8}
    )
    assert score.p_f == pytest.approx(expected)
    assert result.details["paired_priors"][0][0] == pytest.approx(expected)
    # Keep normalization off on both sides. A one-field min/max range is degenerate.
    previous = evaluate_stage1(msgs, [field], 2, Config(method="paper", stage1_normalize=False), pairs)
    assert previous.ranking[0].p_r == pytest.approx(1.0)
    assert score.p_f < previous.ranking[0].p_f


def test_remote_evidence_is_size_weighted_and_missing_groups_are_omitted() -> None:
    # Sizes 6, 3 and 2. Partner agreement is 6/6 and 2/3. No pairs in group C.
    msgs = [Message(i, bytes([v])) for i, v in enumerate(b"AAAAAABBBCC")]
    msgs.extend(
        Message(i + 11, bytes([v]), direction="s2c") for i, v in enumerate(b"XXXXXXYYZ")
    )
    pairs = [Pair(i, i + 11, 0) for i in range(9)]
    result = evaluate_stage1(msgs, [Candidate("FOR", 0, 1)], 1, Config(), pairs)
    assert result.ranking[0].p_d == 0.95
    assert result.ranking[0].p_r == pytest.approx(8 / 9)


def test_modbus_replay_and_reference_isolation() -> None:
    cfg = Config()
    trace, _ = prepare_file("data/netplier/modbus_100.pcap", "modbus", cfg, 100)
    result = run_pipeline(trace, cfg, capture=True)
    assert not result.trace.errors
    assert result.diagnostics["pair_ranking"]
    assert len(set(result.clusters.values())) == 8
    assert result.diagnostics["metrics"]["v_measure"] == pytest.approx(1.0)
    # Unit ID + function code produces the correct partition but only overlaps the reference.
    assert {
        (k.candidate.offset, k.candidate.length) for k in result.keywords.values()
    } == {(6, 2)}
    blind = replace(
        trace, messages=[replace(m, label=None) for m in trace.messages], audit={}
    )
    assert run_pipeline(blind, cfg).clusters == result.clusters
    old = run_pipeline(trace, Config(method="paper"))
    assert old.candidates == result.candidates
    assert len(set(old.clusters.values())) == 100
    assert old.diagnostics["metrics"]["v_measure"] == pytest.approx(0.61134620817)


@pytest.mark.parametrize(
    "method, normalized", [("improved", False), ("paper", True), ("paper", False)]
)
def test_workspace_preserves_method_and_normalization(
    method: str, normalized: bool
) -> None:
    cfg = Config(method=method, stage1_normalize=normalized)
    reply = process_request(
        dict(
            cmd="pipeline_trace",
            workspace=True,
            input={"dataset_id": "modbus"},
            config=cfg.to_dict(),
        )
    )
    assert reply["status"] == "ok"
    assert reply["meta"]["settings"]["method"] == method
    assert reply["meta"]["settings"]["stage1_normalize"] is normalized
    mode = reply["stage1"]["c2s"]["method"]["scoring"]
    assert mode == ("size_weighted" if method == "improved" else "per_cluster")

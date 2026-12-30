"""One-at-a-time keyword experiments for the improved model. No application switches."""

from __future__ import annotations

import argparse
import base64
import csv
import json
import math
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Optional

from bench_reversions import measure
from rpkclust.candidates import generate_candidates
from rpkclust.catalog import SOURCES
from rpkclust.config import Config
from rpkclust.constraints.posterior import combine_two_stage, compute_star_posterior
from rpkclust.constraints.stage1 import _average, _coupling, evaluate_stage1
from rpkclust.constraints.stage2 import evaluate_stage2, rank_pairs
from rpkclust.eval.ground_truth import match_field, prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.model import Candidate, ScoredCandidate, Stage1Result, Trace
from rpkclust.pipeline import run_pipeline

EVIDENCE = Path("docs/audit-fa/evidence")
FIXTURES = Path("tests/fixtures")
CASES = ("base", "capacity", "entropy", "unique", "sample", "coverage", "bit_half", "bit_off", "pool")


def reject(item: ScoredCandidate, case: str) -> bool:
    """Return whether an otherwise passing D should fail the extra check."""
    sizes = [len(ids) for value, ids in item.clusters.items() if value is not None]
    k = len(sizes)
    if case == "capacity":
        return 2 * k >= 1 << (8 * item.candidate.length)
    if case == "entropy" and k > 1:
        n = sum(sizes)
        return -sum(s / n * math.log2(s / n) for s in sizes) < 0.1 * math.log2(k)
    return False


def _factor(vals: dict, groups: dict, d: float, coverage: bool = False) -> Optional[float]:
    known = {k: min(v, 0.2) if d == 0.1 else v for k, v in vals.items() if k is not None and v is not None}
    if not known:
        return None
    if coverage:
        known.update({k: 0.5 for k in groups if k is not None and vals[k] is None})
    return _average(known, groups)


def _score(d: float, m: Optional[float], s: Optional[float], remote: Optional[float], cfg: Config) -> float:
    values = {"d": d, 0: m, 2: s, 1: remote}
    return compute_star_posterior(
        {k: v for k, v in values.items() if v is not None},
        {0: 0.8, 1: 0.9, 2: 0.9, "d": 0.9},
        {0: 0.8, 1: 0.8, 2: 0.8, "d": 0.7},
        cfg.prob_clip,
    )


def adjust(
    stage: Stage1Result, case: str, candidates: list[Candidate], trace: Trace, direction: str, cfg: Config
) -> Stage1Result:
    """Replay the improved graph only for changed candidates, including paired priors."""
    if not stage.ranking:
        return stage
    if case == "unique":
        distinct = {}
        for item in stage.ranking:
            key = frozenset(frozenset(ids) for ids in item.clusters.values())
            distinct.setdefault(key, item)
        ranking = list(distinct.values())
        return replace(stage, ranking=ranking, top_k=[x.candidate for x in ranking[: cfg.stage1_top_k]])

    info = stage.details
    priors = list(info["paired_priors"])
    indices = {c.key(): i for i, c in enumerate(candidates)}
    partners = {}
    if priors:
        partners = {p.req_id: p.resp_id for p in trace.pairs}
        if direction == "s2c":
            partners = {p.resp_id: p.req_id for p in trace.pairs}
    other_values = None
    ranked = []
    for item in stage.ranking:
        key = item.candidate.key()
        obs = info["observations"][key]
        groups = item.clusters
        fail = item.p_d == 0.95 and reject(item, case)
        missing = any(k is not None and obs["m"][k] is None for k in groups)
        if not fail and not (case == "coverage" and missing):
            ranked.append(item)
            continue
        d = 0.1 if fail else item.p_d

        m = _factor(obs["m"], groups, d, case == "coverage")
        s = _factor(obs["s"], groups, d)
        if priors:
            if other_values is None:
                rows = [msg for msg in trace.messages if msg.direction != direction]
                other_values = [{msg.id: c.extract(msg) for msg in rows} for c in candidates]
            scores = [
                _score(d, m, s, _factor(_coupling(groups, partners, vals), groups, d), cfg)
                for vals in other_values
            ]
            priors[indices[key]] = scores
            pf = scores[obs["partner"]]
        else:
            pf = _score(d, m, s, None, cfg)
        ranked.append(replace(item, p_d=d, p_f=pf))
    ranked.sort(key=lambda x: (-x.p_f, indices[x.candidate.key()]))
    return replace(
        stage,
        ranking=ranked,
        top_k=[x.candidate for x in ranked[: cfg.stage1_top_k]],
        details=dict(info, paired_priors=priors),
    )


def choose(trace: Trace, stages: dict, candidates: list[Candidate], cfg: Config) -> tuple[dict, list]:
    """Use the pipeline's shared-pair and independent selection rules."""
    keys, pairs = {}, []
    if "both" not in stages:
        keys, pairs = rank_pairs(trace.messages, stages, candidates, cfg)
    if not keys:
        keys = {d: evaluate_stage2(trace.messages, s, cfg, d) for d, s in stages.items()}
    return keys, pairs


def reweight(keys: dict, pairs: list, weight: float) -> dict:
    """Reorder the original Stage 2 shortlist at a specified bit log-odds weight."""

    def posterior(row: dict, prior: float) -> float:
        p = row["p_bit"]
        bit = p**weight / (p**weight + (1 - p) ** weight)
        return combine_two_stage(prior, bit, row["p_offset"])

    def span(c: Candidate) -> tuple:
        return c.offset, c.length

    if pairs:
        entries = {d: {span(r["candidate"]): r for r in kw.ranking} for d, kw in keys.items()}
        # Pair diagnostics identify fields by span. Refuse ambiguous TLV aliases.
        assert all(len(entries[d]) == len(kw.ranking) for d, kw in keys.items())

        def joint(pair: dict) -> tuple:
            probs = [posterior(entries[d][tuple(pair[d])], pair["prior"]) for d in keys]
            return math.sqrt(math.prod(probs)), -pair["rank"]

        winner = max(pairs, key=joint)
        return {d: replace(kw, candidate=entries[d][tuple(winner[d])]["candidate"]) for d, kw in keys.items()}

    def order(row: dict) -> tuple:
        return (posterior(row, row["p_f"]), -row["candidate"].offset, -row["candidate"].length)

    return {
        d: replace(kw, candidate=max(kw.ranking, key=order)["candidate"]) if kw else None
        for d, kw in keys.items()
    }


def exercises(trace: Trace, meta: dict, seeds: int) -> Iterator[dict]:
    """Reuse only invariant stages. A new seed changes the sample within each direction."""
    cfg = Config(dimension_capacity=False, min_cluster_entropy=0.0)
    original = run_pipeline(trace, cfg, capture=True)
    capture = original.trace
    assert not capture.errors, capture.errors
    large_cfg = replace(cfg, max_candidates=256)
    wide = original.candidates
    if capture.cand_diagnostics["removed_by_limit"]:
        wide, _ = generate_candidates(trace.messages, capture.cand_boundary, large_cfg)
        assert wide[: cfg.max_candidates] == original.candidates
    dirs = list(capture.stage1)
    largest = max(sum(d == "both" or m.direction == d for m in trace.messages) for d in dirs)
    random_sample = largest > cfg.sim_sample_size
    fixed = {}
    measurements = {}

    def record(case: str, keys: dict, pool: list, seed: int, reused: bool) -> dict:
        fields = tuple((d, kw.candidate.key() if kw else None) for d, kw in keys.items())
        if fields not in measurements:
            measurements[fields] = measure(trace, meta, case, keys)
        truth = meta["true_keyword"]
        available = any(match_field(truth, c.offset, c.length) == "exact" for c in pool)
        return dict(
            measurements[fields],
            case=case,
            seed=seed,
            reused=int(reused),
            candidates=len(pool),
            reference_in_pool=int(available) if truth else None,
        )

    def evaluate(pool: list, opts: Config) -> dict:
        shared = {}
        return {
            d: evaluate_stage1(trace.messages, pool, original.boundary.B, opts, trace.pairs, d, shared)
            for d in dirs
        }

    for seed in range(seeds):
        if seed and not random_sample:
            for row in fixed.values():
                yield dict(row, seed=seed, reused=1)
            continue
        opts = replace(cfg, seed=seed)
        stages = evaluate(original.candidates, opts) if seed else capture.stage1
        base, pairs = choose(trace, stages, original.candidates, opts)
        if not seed:
            assert base == original.keywords
        assert {k: v.candidate if v else None for k, v in reweight(base, pairs, 1).items()} == {
            k: v.candidate if v else None for k, v in base.items()
        }
        for case in CASES:
            pool = original.candidates
            keys = base
            reused = False
            if case in ("capacity", "entropy", "unique", "coverage"):
                alt = {d: adjust(s, case, pool, trace, d, opts) for d, s in stages.items()}
                keys, _ = choose(trace, alt, pool, opts)
            elif case == "sample":
                if random_sample:
                    sample_cfg = replace(opts, sim_sample_size=1000)
                    keys, _ = choose(trace, evaluate(pool, sample_cfg), pool, sample_cfg)
                else:
                    reused = True
            elif case.startswith("bit_"):
                keys = reweight(base, pairs, 0.5 if case == "bit_half" else 0)
            elif case == "pool":
                pool = wide
                if len(pool) > len(original.candidates):
                    larger = replace(large_cfg, seed=seed)
                    keys, _ = choose(trace, evaluate(pool, larger), pool, larger)
                else:
                    reused = True
            row = record(case, keys, pool, seed, reused)
            if not seed:
                fixed[case] = row
            yield row


def inputs() -> Iterator[tuple]:
    """Use every catalog entry and the DLI label selections frozen in the last audit."""
    for src, entry in SOURCES.items():
        for d in entry["datasets"]:
            yield src + "/" + d["id"], d["file"], d["protocol"], None
    with (EVIDENCE / "stage1-dli.csv").open(encoding="utf-8-sig") as file:
        labels = {row["dataset"]: row["reference"] for row in csv.DictReader(file)}
    for item in json.loads((FIXTURES / "dli_packets.json").read_text(encoding="utf-8")):
        variant = item["variant"] or "default"
        name = f"dli/{item['preset']}/{variant}"
        spec = {"preset": item["preset"], "variant": variant}
        if labels[name]:
            spec["label"] = labels[name]
        yield name, base64.b64decode(item["wire"]), "", spec
    preset = json.loads((FIXTURES / "aurora.protocol.json").read_text(encoding="utf-8"))
    yield (
        "dli/custom/aurora",
        (FIXTURES / "aurora.bin").read_bytes(),
        "",
        {"preset": preset, "label": "Opcode"},
    )


def job(task: tuple) -> list:
    """Load one immutable input and evaluate all interventions on it."""
    (name, data, protocol, spec), seeds = task
    if spec is not None:
        trace, meta = prepare(load_dli(data, "dli-bin", spec), data, "", Config(), None)
    else:
        trace, meta = prepare_file(data, protocol, Config(), None)
    rows = [dict(dataset=name, **row) for row in exercises(trace, meta, seeds)]
    print(
        name,
        len(trace.messages),
        " ".join(f"{r['case']}={r['v']:.4f}" for r in rows[: len(CASES)] if r["v"] is not None),
        flush=True,
    )
    return rows


def main() -> None:
    """Save reproducible paired results, keeping DLI and duplicate paths identifiable."""
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--datasets", nargs="+")
    args = parser.parse_args()
    if args.workers < 1 or args.seeds < 1:
        parser.error("Choose a positive worker and seed count.")
    jobs = [(item, args.seeds) for item in inputs() if not args.datasets or item[0] in args.datasets]
    if not jobs or (args.datasets and len(jobs) != len(set(args.datasets))):
        parser.error("Unknown dataset")
    with (
        ProcessPoolExecutor(args.workers) as workers,
        args.out.open("w", encoding="utf-8", newline="") as file,
    ):
        writer = None
        for rows in workers.map(job, jobs):
            if writer is None:
                writer = csv.DictWriter(file, fieldnames=list(rows[0]))
                writer.writeheader()
            writer.writerows(rows)
            file.flush()


if __name__ == "__main__":
    main()

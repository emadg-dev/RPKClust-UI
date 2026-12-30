"""Compare inference changes on identical messages, pairs and labels."""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import replace
from pathlib import Path
from typing import Optional, Sequence

from rpkclust.catalog import SOURCES, get_catalog
from rpkclust.cluster import cluster_messages
from rpkclust.config import Config
from rpkclust.constraints.posterior import compute_star_posterior
from rpkclust.constraints.stage1 import evaluate_stage1
from rpkclust.constraints.stage2 import evaluate_stage2, rank_pairs
from rpkclust.eval.ground_truth import match_field, prepare_file
from rpkclust.metrics import evaluate_clusters_against_messages
from rpkclust.model import Trace
from rpkclust.pipeline import run_pipeline

CASES = (
    "singleton",
    "cap",
    "penalty",
    "weighted",
    "raw",
    "independent",
    "old_stage",
    "legacy",
    "old_pool",
    "singleton+cap",
    "old_stage_norm",
    "weighted+cap",
    "weighted+singleton",
    "weighted+penalty",
    "weighted+raw",
    "weighted+independent",
    "weighted+cap+singleton+penalty",
    "weighted+cap+raw",
    "cap+raw",
    "weighted+cap+raw+singleton",
    "weighted+cap+raw+penalty",
    "weighted+cap+raw+independent",
    "weighted+cap+raw+independent+penalty+singleton",
    "improved",
)


def measure(trace: Trace, meta: dict, case: str, keywords: dict) -> dict:
    """Compare using the same direction-aware H, C, V and physical keyword spans."""
    clusters = cluster_messages(trace.messages, keywords, "per_direction")
    h, c, v = evaluate_clusters_against_messages(trace.messages, clusters)
    fields = {d: kw.candidate for d, kw in keywords.items() if kw}
    exact = sum(
        match_field(meta["true_keyword"], f.offset, f.length) == "exact"
        for f in fields.values()
    )
    return dict(
        case=case,
        n=len(trace.messages),
        labeled=meta["evaluated"],
        pairs=len(trace.pairs),
        sha256=meta["sha256"],
        trace_id=meta["trace_id"],
        h=h,
        c=c,
        v=v,
        clusters=len(set(clusters.values())),
        singles=sum(n == 1 for n in Counter(clusters.values()).values()),
        fields=" ".join(f"{d}={f.offset}/{f.length}" for d, f in fields.items()),
        exact=exact,
    )


def controls(trace: Trace, meta: dict, cases: Sequence[str]) -> list[dict]:
    """Reuse the prepared trace for each control. No labels enter candidate selection."""
    cfg = Config(method="paper")
    base = run_pipeline(trace, cfg, capture=True)
    assert not base.trace.errors, base.trace.errors
    result = [measure(trace, meta, "paper", base.keywords)]
    legacy = None
    rows = trace.messages
    for case in cases:
        if case in ("legacy", "old_pool") and legacy is None:
            legacy = run_pipeline(
                trace, replace(cfg, method="legacy", stage1_normalize=False)
            )
        if case == "legacy":
            result.append(measure(trace, meta, case, legacy.keywords))
            continue
        if case == "improved":
            # Reproduce the improved method used in the original stage-1 audit.
            previous = Config(dimension_capacity=False, min_cluster_entropy=0.0)
            result.append(measure(trace, meta, case, run_pipeline(trace, previous).keywords))
            continue
        flags = set(case.split("+"))
        if not trace.pairs:
            flags -= {"singleton", "independent"}
        cached = "+".join(f for f in case.split("+") if f in flags) or "paper"
        previous = next((r for r in result if r["case"] == cached), None)
        if previous is not None:
            result.append(dict(previous, case=case))
            continue
        pool = legacy if "old_pool" in flags else base
        opts = replace(
            cfg,
            method="legacy"
            if flags.intersection({"old_stage", "old_stage_norm"})
            else "paper",
            pair_mode="independent" if "independent" in flags else "joint",
            stage1_normalize=not flags.intersection({"raw", "old_stage"}),
        )
        shared, stages = {}, {}
        for direction in base.trace.stage1:
            if flags == {"independent"}:
                stages[direction] = base.trace.stage1[direction]
                continue
            size = sum(direction == "both" or m.direction == direction for m in rows)

            def score(obs: dict, fwd: dict, back: dict, clip: Optional[tuple]) -> float:
                # The audit graph encodes the exact group fraction in b = .6 + .2 n/N.
                if "singleton" in flags:
                    obs = {
                        k: v
                        for k, v in obs.items()
                        if k == "d"
                        or k[0] != 1
                        or round((back[k] - 0.6) * 5 * size) > 1
                    }
                if obs["d"] == 0.1:
                    if "cap" in flags:
                        obs = {
                            k: min(v, 0.2) if k != "d" else v for k, v in obs.items()
                        }
                    if "penalty" in flags:
                        obs = dict(obs, d=0.01)
                if "weighted" in flags:
                    merged = {"d": obs["d"]}
                    for col in range(3):
                        vals = [
                            (v, round((back[k] - 0.6) * 5 * size))
                            for k, v in obs.items()
                            if k != "d" and k[0] == col
                        ]
                        if vals:
                            merged[col] = sum(v * n for v, n in vals) / sum(
                                n for _, n in vals
                            )
                    return compute_star_posterior(
                        merged,
                        {0: 0.8, 1: 0.9, 2: 0.9, "d": 0.9},
                        {0: 0.8, 1: 0.8, 2: 0.8, "d": 0.7},
                        clip,
                    )
                return compute_star_posterior(obs, fwd, back, clip)

            stages[direction] = evaluate_stage1(
                rows,
                pool.candidates,
                pool.boundary.B,
                opts,
                trace.pairs,
                direction,
                shared,
                posterior_fn=score,
            )
        keys = {}
        if "both" not in stages:
            keys, _ = rank_pairs(rows, stages, pool.candidates, opts)
        if not keys:
            keys = {d: evaluate_stage2(rows, s, opts, d) for d, s in stages.items()}
        result.append(measure(trace, meta, case, keys))
    return result


def job(item: tuple) -> list:
    """Run on a complete file or on the matching dashboard prefix."""
    name, path, protocol, limit, cases = item
    trace, meta = prepare_file(path, protocol, Config(method="paper"), limit)
    results = controls(trace, meta, cases)
    print(
        name,
        len(trace.messages),
        " ".join(f"{x['case']}={x['v']:.4f}" for x in results),
        flush=True,
    )
    return [dict(dataset=name, **row) for row in results]


def main() -> None:
    """Write all comparisons, including duplicate paths for provenance."""
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--sources", nargs="+", choices=list(SOURCES))
    parser.add_argument("--extra", action="store_true")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    jobs = []
    for src, entry in get_catalog().items():
        if args.sources and src not in args.sources:
            continue
        for d in entry["datasets"]:
            name = src + "/" + d["id"]
            if args.extra:
                if d["packets"] <= 100 or src == "binaryinferno":
                    continue
                name += "/full"
            jobs.append(
                (
                    name,
                    d["file"],
                    d["protocol"],
                    None if args.extra or src == "binaryinferno" else 100,
                    args.cases,
                )
            )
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

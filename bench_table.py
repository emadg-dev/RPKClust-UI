"""Reproducible local measurements, one row per content, setting and prefix."""

from __future__ import annotations

import argparse
import csv
import json
import platform
import statistics
import time
import tracemalloc
from dataclasses import replace
from pathlib import Path
from typing import Optional

from rpkclust.catalog import get_catalog
from rpkclust.config import Config
from rpkclust.eval.ground_truth import benchmark_result, match_field, prepare_file
from rpkclust.metrics import compute_metrics
from rpkclust.pipeline import run_pipeline


def measure(
    path: str, proto: str, cfg: Config, limit: Optional[int], repeats: int = 1, memory: bool = False
) -> tuple[dict, dict]:
    """Measure elapsed times separately from the optional traced allocation pass."""
    start = time.perf_counter()
    trace, meta = prepare_file(path, proto, cfg, limit)
    load = time.perf_counter() - start
    times = []
    for _ in range(repeats):
        res = run_pipeline(trace, cfg, capture=True)
        if res.trace.errors:
            raise RuntimeError(str(res.trace.errors))
        times.append(res.diagnostics["timing"]["total_sec"])
    peak = None
    if memory:
        tracemalloc.start()
        try:
            run_pipeline(trace, cfg)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    r = benchmark_result(trace, meta, res)
    spec = r["true_keyword"]
    diag = res.diagnostics["cand_diagnostics"]
    fields = (
        "requested",
        "available",
        "consumed",
        "evaluated",
        "shortfall",
        "coverage",
        "id_hash",
        "sha256",
        "trace_id",
        "pairs",
        "real_pairs",
        "expected_B",
        "boundary_B",
        "boundary_error",
        "candidate_count",
        "unclassified",
        "homogeneity",
        "completeness",
        "v_measure",
        "algorithm_sha256",
    )
    row = {k: r[k] for k in fields}
    row.update(
        file=path,
        protocol=proto,
        directions="+".join(r["direction_sources"]),
        unit=cfg.message_unit,
        method=cfg.method,
        k=cfg.stage1_top_k,
        pairing=cfg.pair_mode,
        structure=cfg.struct_mode,
        truth_version=r["truth_version"],
        code=r["commit"],
        dirty=r["dirty"],
        settings=cfg.to_json(indent=None),
        reference=json.dumps(spec),
        paper_estimates=json.dumps(r["paper_estimates"]),
        for_before=diag["for_count"],
        nfor_before=diag["nfor_count"],
        for_after=diag["after_limit"]["FOR"],
        nfor_after=diag["after_limit"]["NFOR"],
        top_pairs=json.dumps(r["pair_ranking"]),
        seconds=statistics.mean(times),
        stdev=statistics.pstdev(times),
        repeats=repeats,
        load_sec=load,
        stage_sec=json.dumps(r["timing"]),
        python_peak_bytes=peak,
        cpu=platform.processor(),
        python=platform.python_version(),
    )
    history = {}
    row["rule_order"] = json.dumps(res.diagnostics["detector_order"])
    row["cluster_observations"] = (
        json.dumps(
            {
                d: [
                    [sc.candidate.offset, sc.candidate.length, *s.details["raw"][sc.candidate.key()], sc.p_d]
                    for sc in s.ranking
                ]
                for d, s in res.trace.stage1.items()
                if s.ranking
            }
        )
        if limit is not None and limit <= 50
        else None
    )
    for d in ("c2s", "s2c", "both"):
        kw = r["inferred_keywords"].get(d)
        row[d] = f"{kw['offset']}/{kw['length']}" if kw else None
        row[d + "_match"] = kw and kw["match"]
        for k in ("homogeneity", "completeness", "v_measure"):
            row[d + "_" + k] = r["per_direction"].get(d, {}).get(k)
        history[d] = None
        if d in res.trace.stage1:

            def positions(pool: list) -> dict:
                return {
                    how: next(
                        (i for i, c in enumerate(pool, 1) if match_field(spec, c.offset, c.length) == how),
                        None,
                    )
                    for how in ("exact", "partial")
                }

            final = res.keywords[d]
            history[d] = dict(
                pool=positions(res.candidates),
                stage1=positions([sc.candidate for sc in res.trace.stage1[d].ranking]),
                stage2=positions([x["candidate"] for x in final.ranking] if final else []),
            )
    row["reference_ranks"] = json.dumps(history)
    row["removed"] = None
    if spec and not any(match_field(spec, c.offset, c.length) == "exact" for c in res.candidates):
        from rpkclust.trace import _true_keyword_missing_reason

        row["removed"] = _true_keyword_missing_reason(res.trace, spec)
    labels = {
        (m.source_ids, m.unit): ((m.direction, m.label), res.clusters[m.id])
        for m in trace.messages
        if m.label is not None
    }
    return row, labels


def experiment(path: str, proto: str, limit: int, repeats: int, memory: bool, compare: bool) -> list:
    """Never select a winner from test scores. Re-score every contrast on common original IDs."""
    cases = {"improved": Config()}
    if compare:
        cfg = Config(method="paper")
        cases.update(
            audit=cfg,
            legacy=Config(method="legacy"),
            independent=replace(cfg, pair_mode="independent"),
            k3=replace(cfg, stage1_top_k=3),
            raw=replace(cfg, stage1_normalize=False),
            aligned=replace(cfg, struct_mode="alignment"),
        )
        if path.endswith(".input"):
            cases["alternating"] = replace(cfg, hex_mode="alternate")
        if proto in ("dnp3", "modbus"):
            cases["application"] = replace(cfg, message_unit="application")
        if proto == "modbus":
            cases["base"] = replace(cfg, modbus_label="base")
    rows, results = [], []
    for name, c in cases.items():
        row, scores = measure(path, proto, c, limit, repeats, memory)
        rows.append(dict(case=name, **row))
        results.append(scores)
    common = sorted(set.intersection(*(set(s) for s in results)))
    for row, scores in zip(rows, results):
        row["common_ids"] = len(common)
        row["common_v"] = (
            compute_metrics([str(scores[i][0]) for i in common], [scores[i][1] for i in common])[2]
            if common
            else None
        )
    return rows


def main() -> None:
    """Write CSV for the selected catalog files. An explicit limit always takes priority."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label", nargs="?", default="run")
    parser.add_argument("limit", nargs="?", type=int)
    parser.add_argument("--dataset", action="append", help="source/dataset")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--memory", action="store_true")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--hartip", help="Optional local HART-IP sample for parser checks only")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    selected, seen = [], set()
    for src, group in get_catalog().items():
        for d in group["datasets"]:
            name = src + "/" + d["id"]
            if args.dataset and name not in args.dataset:
                continue
            if not d["exists"] or d["sha256"] in seen:
                continue
            seen.add(d["sha256"])
            selected.append((name, d["file"], d["protocol"], d["packets"] if src == "binaryinferno" else 100))
    if args.hartip:
        selected.append(("external/hartip-parser-only", args.hartip, "hartip", 1000))
    if not selected:
        parser.error("no matching files")
    dest = Path(f"bench_{args.label}.csv")
    with dest.open("w", encoding="utf-8", newline="") as stream:
        writer = None
        for name, path, p, size in selected:
            for row in experiment(
                path,
                p,
                args.limit if args.limit is not None else size,
                args.repeats,
                args.memory,
                args.compare,
            ):
                row.update(dataset=name, file=Path(path).name if name.startswith("external/") else path)
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
                print(name, row["case"], row["consumed"], row["v_measure"], flush=True)


if __name__ == "__main__":
    main()

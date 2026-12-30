"""Full-length seed-zero evaluation of catalog views and the existing DLI fixtures."""

from __future__ import annotations

import csv
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from bench_ablation import EVIDENCE, inputs
from rpkclust.config import Config
from rpkclust.eval.ground_truth import benchmark_result, prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.pipeline import run_pipeline
from rpkclust.trace import _true_keyword_missing_reason


def measure(item: tuple) -> list[dict]:
    """Measure all messages and check that removing link references leaves inference unchanged."""
    name, data, protocol, spec = item
    results = []
    for unit in ("frame", "application") if protocol == "ethercat" else ("frame",):
        cfg = Config(message_unit=unit)
        if spec is None:
            trace, meta = prepare_file(data, protocol, cfg, None)
        else:
            trace, meta = prepare(load_dli(data, "dli-bin", spec), data, "", cfg, None)
        if not trace.messages:
            raise ValueError(f"No messages in {name}")
        link = name.startswith("linklayer/")
        result = run_pipeline(trace, cfg, capture=link)
        rank = final_rank = excluded = None
        if link:
            if result.trace.errors:
                raise ValueError(f"{name}: {result.trace.errors}")
            blind = replace(trace, audit={}, messages=[replace(m, label=None) for m in trace.messages])
            check = run_pipeline(blind, cfg)
            if (check.keywords, check.clusters) != (result.keywords, result.clusters):
                raise ValueError(f"Reference leakage in {name}")
            # Rank the containing bytes even when GT is narrower than a byte.
            ref = meta["true_keyword"]
            span = (ref["offset"], ref["length"])
            stage = result.trace.stage1["both"]
            winner = result.keywords["both"]
            rank = next(
                (s.rank for s in stage.ranking if (s.candidate.offset, s.candidate.length) == span), None
            )
            if rank is None:
                excluded = _true_keyword_missing_reason(result.trace, ref)
            if winner:
                final_rank = next(
                    (
                        i
                        for i, s in enumerate(winner.ranking, 1)
                        if (s["candidate"].offset, s["candidate"].length) == span
                    ),
                    None,
                )
        row = benchmark_result(trace, meta, result)
        fields = row["field_matches"]
        keys = " ".join(
            f"{side}={kw['offset']}/{kw['length']}" for side, kw in row["inferred_keywords"].items()
        )
        results.append(
            dict(
                dataset=name,
                unit=unit,
                n=row["consumed"],
                labeled=row["evaluated"],
                classes=row["reference_classes"],
                pairs=row["pairs"],
                clusters=len(set(result.clusters.values())),
                unclassified=row["unclassified"],
                B=row["boundary_B"],
                candidates=row["candidate_count"],
                reference=" ".join(row["reference_spans"]),
                inferred=keys,
                link_byte_rank1=rank,
                link_byte_rank2=final_rank,
                link_exclusion=excluded,
                **{key: fields[key] for key in ("exact", "partial", "miss", "missing")},
                h=row["homogeneity"],
                c=row["completeness"],
                v=row["v_measure"],
                sha256=row["sha256"],
                trace_id=row["trace_id"],
            )
        )
        print(name, unit, row["consumed"], row["v_measure"], flush=True)
    return results


def main() -> None:
    """Write all rows including repeated file digests, in stable catalog order."""
    with ProcessPoolExecutor(3) as pool:
        rows = [row for group in pool.map(measure, inputs()) for row in group]
    with (EVIDENCE / "catalog-v4.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()

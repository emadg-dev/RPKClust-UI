from __future__ import annotations

import csv
import io
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from zipfile import ZipFile

from bench_ablation import EVIDENCE, choose, inputs
from bench_reversions import measure
from rpkclust.config import Config
from rpkclust.constraints.stage1 import evaluate_stage1
from rpkclust.eval.ground_truth import prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.pipeline import run_pipeline

REPEATED = {
    "binaryinferno/modbus_500",
    "binaryinferno/modbus_1000",
    "binaryinferno/dhcp_500",
    "binaryinferno/dhcp_1000",
}


def compare(item: tuple) -> list[dict]:
    """Run each full file and resample the four traces that motivated the changes."""
    name, data, protocol, spec = item
    cfg = Config(dimension_capacity=True, min_cluster_entropy=0.1, similarity_coverage=False)
    if spec is not None:
        trace, meta = prepare(load_dli(data, "dli-bin", spec), data, "", cfg, None)
    else:
        trace, meta = prepare_file(data, protocol, cfg, None)
    base = run_pipeline(trace, cfg, capture=True)
    assert not base.trace.errors, base.trace.errors
    seeds = 20 if name in REPEATED else 1
    results = []
    shared = {}
    for seed in range(seeds):
        for coverage in (False, True):
            config = replace(cfg, seed=seed, similarity_coverage=coverage)
            if config == cfg:
                keys = base.keywords
            else:
                stages = {
                    d: evaluate_stage1(
                        trace.messages, base.candidates, base.boundary.B, config, trace.pairs, d, shared
                    )
                    for d in base.trace.stage1
                }
                keys, _ = choose(trace, stages, base.candidates, config)
            case = "capacity+entropy" + ("+coverage" if coverage else "")
            results.append(dict(dataset=name, seed=seed, **measure(trace, meta, case, keys)))
    print(name, len(results), flush=True)
    return results


def baselines() -> dict:
    """Load prior Improved scores for matching files and seeds from the frozen audit."""
    with ZipFile(EVIDENCE / "ablation-runs.zip") as archive:
        data = io.StringIO(archive.read("ablation-runs.csv").decode("utf-8-sig"))
    return {(r["dataset"], int(r["seed"])): r for r in csv.DictReader(data) if r["case"] == "base"}


def comparison(row: dict, previous: dict) -> dict:
    """Reject mismatched traces before comparing V, field spans and cluster counts."""
    before = previous[row["dataset"], int(row["seed"])]
    for key in ("sha256", "trace_id", "n", "labeled", "pairs"):
        if str(row[key]) != before[key]:
            raise ValueError(f"{row['dataset']} changed {key} since the independent trials")
    delta = (float(row["v"]) - float(before["v"])) * 100 if before["v"] else None
    return dict(
        row,
        before_v=before["v"],
        delta_pp=round(delta, 6) if delta is not None else None,
        before_fields=before["fields"],
        before_clusters=before["clusters"],
    )


def main() -> None:
    """Compare two production configurations on the inputs from the independent trials."""
    previous = baselines()
    jobs = [item for item in inputs() if (item[0], 0) in previous]
    jobs.sort(key=lambda i: (i[0] != "icsreal/modbus", "dhcp_" not in i[0], i[0].startswith("dli/")))
    output = EVIDENCE / "runtime-tuning.csv"
    with ProcessPoolExecutor(5) as pool, output.open("w", encoding="utf-8", newline="") as file:
        writer = None
        for rows in pool.map(compare, jobs):
            rows = [comparison(row, previous) for row in rows]
            if writer is None:
                writer = csv.DictWriter(file, fieldnames=rows[0].keys(), lineterminator="\n")
                writer.writeheader()
            writer.writerows(rows)
            file.flush()


if __name__ == "__main__":
    main()

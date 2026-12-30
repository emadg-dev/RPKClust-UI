"""Compare v3 reference policies with the frozen c0602de dashboard inputs at seed zero."""

from __future__ import annotations

import csv
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from bench_ablation import EVIDENCE, inputs
from bench_reversions import measure
from rpkclust.cluster import cluster_messages
from rpkclust.config import Config
from rpkclust.eval.fields import evaluated_labels, field_counts
from rpkclust.eval.ground_truth import prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.metrics import evaluate_clusters_against_messages
from rpkclust.pipeline import run_pipeline


def compare(item: tuple) -> list[dict]:
    """Rerun the default and relevant alternatives, holding inference settings fixed."""
    name, data, protocol, spec = item
    defaults = Config()
    cases = {"default": defaults}
    if protocol in ("smb", "smb2", "dnp3", "modbus", "bgp"):
        cases["application"] = replace(defaults, message_unit="application")
    if protocol == "hartip":
        cases["command"] = replace(defaults, hartip_label="command")
    if protocol == "modbus":
        cases["base"] = replace(defaults, modbus_label="base")
    if protocol in ("modbus", "smb2"):
        cases["strict"] = replace(defaults, reference_validation="strict")
    combined = None
    if name.startswith("dli/can.") and ("extended-" in name or "iso-ext-" in name):
        combined = "IdentifierA+IdentifierB"
    if name.startswith("dli/wifi."):
        combined = "FrameType+Subtype"
    if combined:
        cases["combined"] = defaults
    rows = []
    for case, cfg in cases.items():
        if spec is not None:
            opts = dict(spec, label=combined) if case == "combined" else spec
            trace, meta = prepare(load_dli(data, "dli-bin", opts), data, "", cfg, None)
        else:
            trace, meta = prepare_file(data, protocol, cfg, None)
        if case == "default":
            original_ids = meta["id_hash"]
            initial = run_pipeline(trace, cfg).keywords
            if protocol == "smb":
                sessions = {m.source_ids for m in trace.messages}
        if case == "application" and meta["trace_id"] != rows[0]["trace_id"]:
            keys = run_pipeline(trace, cfg).keywords
        else:
            assert meta["id_hash"] == original_ids
            keys = initial
        row = measure(trace, meta, case, keys)
        counts = field_counts(evaluated_labels(trace, keys))
        shared_v = None
        if protocol == "smb" and case == "application":
            shared = [m for m in trace.messages if m.source_ids in sessions]
            assert len(shared) == len(sessions)
            shared_v = evaluate_clusters_against_messages(
                shared, cluster_messages(trace.messages, keys, cfg.cluster_label_mode)
            )[2]
        rows.append(
            dict(
                dataset=name,
                **row,
                classes=meta["reference_classes"],
                smb_session_v=shared_v,
                **{"field_" + k: v for k, v in counts.items()},
            )
        )
    return rows


def main() -> None:
    """Keep the original comparison data intact and write a separate v3 table."""
    with (EVIDENCE / "runtime-tuning.csv").open(encoding="utf-8") as file:
        before = {
            r["dataset"]: r
            for r in csv.DictReader(file)
            if r["seed"] == "0" and r["case"] == "capacity+entropy"
        }
    items = sorted((item for item in inputs() if item[0] in before), key=lambda item: item[0] != "icsreal/modbus")
    with (
        ProcessPoolExecutor(4) as pool,
        (EVIDENCE / "reference-v3.csv").open("w", encoding="utf-8", newline="") as file,
    ):
        writer = None
        for rows in pool.map(compare, items):
            for row in rows:
                baseline = before[row["dataset"]]
                assert baseline["sha256"] == row["sha256"]
                row.update(
                    before_n=baseline["n"],
                    before_labeled=baseline["labeled"],
                    before_v=baseline["v"],
                    same_trace=baseline["trace_id"] == row["trace_id"],
                )
                if row["case"] == "default":
                    assert row["same_trace"] and baseline["fields"] == row["fields"], row["dataset"]
                    assert not baseline["v"] or abs(float(baseline["v"]) - row["v"]) < 1e-10
                if writer is None:
                    writer = csv.DictWriter(file, row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
            print(rows[0]["dataset"], flush=True)


if __name__ == "__main__":
    main()

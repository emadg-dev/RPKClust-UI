"""Reproduce the v4 comparisons using identical blind rankings for post-selection rules."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from statistics import mean

from bench_ablation import EVIDENCE, inputs
from rpkclust.cluster import cluster_messages
from rpkclust.config import Config
from rpkclust.constraints.repair import refine_keywords
from rpkclust.eval.fields import candidate_span, match_field
from rpkclust.eval.ground_truth import prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.metrics import evaluate_clusters_against_messages
from rpkclust.model import Trace
from rpkclust.pipeline import run_pipeline

PROFILES = {
    "baseline": {},
    "conservative": {"keyword_repair": "conservative"},
    "extended": {"keyword_repair": "extended"},
    "masked": {"keyword_repair": "conservative", "infer_masks": True},
    "expanded": {"keyword_repair": "conservative", "expand_windows": True},
    "combined": {"keyword_repair": "conservative", "expand_windows": True, "infer_masks": True},
}


def load_case(item: tuple, ref: dict) -> Trace:
    """Verify data identity before generating hypotheses."""
    name, data, protocol, spec = item
    cfg = Config(message_unit=ref["unit"])
    if spec is None:
        trace, meta = prepare_file(data, protocol, cfg, None)
    else:
        trace, meta = prepare(load_dli(data, "dli-bin", spec), data, "", cfg, None)
    if any(meta[k] != ref[k] for k in ("trace_id", "sha256")):
        raise ValueError(f"Trace mismatch in {name}")
    return trace


def training_trace(trace: Trace, split: int) -> Trace:
    """Exclude labels, audit metadata, future messages and pairs crossing the split."""
    messages = [replace(m, label=None) for m in trace.messages[: split or None]]
    ids = {m.id for m in messages}
    pairs = [p for p in trace.pairs if p.req_id in ids and p.resp_id in ids]
    bounds = (min(m.ts for m in messages), max(m.ts for m in messages)) if split else trace.capture_range
    return Trace(messages, pairs, bounds)


def rank(train: Trace, cfg: Config) -> tuple:
    """Keep the original stage-two output and every surviving fixed window."""
    result = run_pipeline(train, cfg)
    fields = {(c.offset, c.length) for c in result.candidates if c.region == "FOR"}
    return result.boundary.B, result.keywords, fields, len(result.candidates)


def jobs() -> list[tuple]:
    """Use exactly the catalog and DLI fixtures in the frozen v3 results."""
    catalog = {item[0]: item for item in inputs()}
    with (EVIDENCE / "catalog-v4.csv").open(encoding="utf-8") as file:
        return [(catalog[row["dataset"]], row) for row in csv.DictReader(file)]


def _describe(keywords: dict) -> str:
    parts = []
    for side, kw in keywords.items():
        if not kw:
            parts.append(f"{side}=-")
            continue
        c = kw.candidate
        mask = f"&{c.mask:02x}" if c.mask is not None else ""
        parts.append(f"{side}={c.offset}/{c.length}{mask}")
    return " ".join(parts)


def measure(trace: Trace, ref: dict, split: int, rankings: dict) -> list[dict]:
    """Reapply each post-selection policy to frozen stage-two outputs, then score it."""
    train = training_trace(trace, split)
    test = trace.messages[split:]
    labels = trace.audit["labels"][split:]
    rows = []
    for profile, settings in PROFILES.items():
        cfg = Config(message_unit=ref["unit"], **settings)
        boundary, winners, pool, count = rankings[cfg.expand_windows]
        selected = refine_keywords(train.messages, boundary, winners, cfg)
        if split and any(kw and kw.candidate.occurrences is not None for kw in selected.values()):
            raise ValueError(f"{ref['dataset']} cannot reuse training occurrence maps")
        clusters = cluster_messages(test, selected, cfg.cluster_label_mode)
        h, c, v = evaluate_clusters_against_messages(test, clusters)
        fields = exact = partial = available = 0
        for m, label in zip(test, labels, strict=True):
            if not label.get("valid") or label.get("offset") is None:
                continue
            fields += 1
            available += (label["offset"], label["length"]) in pool
            kw = selected.get(m.direction) or selected.get("both")
            if kw and kw.ranking and (span := candidate_span(kw.candidate, m)):
                match = match_field(label, *span, kw.candidate.mask)
                exact += match == "exact"
                partial += match == "partial"
        rows.append(
            {
                "dataset": ref["dataset"],
                "unit": ref["unit"],
                "sha256": ref["sha256"],
                "split": "tail" if split else "full",
                "profile": profile,
                "train": len(train.messages),
                "test": len(test),
                "fields": fields,
                "classes": len({m.label for m in test if m.label is not None}),
                "B": boundary,
                "candidates": count,
                "reference_span_in_pool": available,
                "key": _describe(selected),
                "reasons": " ".join(
                    f"{side}={'mask' if kw.candidate.mask else kw.repair.get('reason', 'keep')}"
                    for side, kw in selected.items()
                    if kw
                ),
                "clusters": len(set(clusters.values())),
                "exact": exact,
                "partial": partial,
                "h": h,
                "c": c,
                "v": v,
            }
        )
    return rows


def run_case(job: tuple) -> list[dict]:
    """Compute each expensive ranking once per input, window policy and split."""
    item, ref = job
    trace = load_case(item, ref)
    rows = []
    splits = [0, 7 * len(trace.messages) // 10] if item[3] is None and len(trace.messages) >= 100 else [0]
    for split in splits:
        train = training_trace(trace, split)
        rankings = {
            wide: rank(train, Config(message_unit=ref["unit"], expand_windows=wide)) for wide in (False, True)
        }
        rows.extend(measure(trace, ref, split, rankings))
    print(ref["dataset"], ref["unit"], flush=True)
    return rows


def verify(rows: list[dict]) -> None:
    """Require agreement with the previous independent full and tail experiment."""
    with (EVIDENCE / "repair.csv").open(encoding="utf-8") as file:
        frozen = {(r["dataset"], r["unit"], r["split"]): r for r in csv.DictReader(file)}
    seen = set()
    for row in rows:
        key = row["dataset"], row["unit"], row["split"]
        ref = frozen[key]
        profile = row["profile"]
        if (key, profile) in seen:
            raise ValueError(f"Duplicate row {key}, {profile}")
        seen.add((key, profile))
        row["protocol"] = ref["protocol"]
        if row["sha256"] != ref["sha256"] or row["fields"] != int(ref["fields"]):
            raise ValueError(f"Evaluation set changed for {key}")
        if profile not in ("baseline", "conservative", "extended"):
            continue
        original = profile == "baseline" or (profile == "conservative" and "=prefix" in ref["reason"])
        before = "base" if original else "option"
        score = ref[f"{before}_v"]
        if (
            row["key"] != ref["base_key" if original else "final_key"]
            or row["exact"] != int(ref[f"{before}_exact"])
            or row["clusters"] != int(ref[f"{before}_clusters"])
            or (not score) != (row["v"] is None)
            or (score and not math.isclose(row["v"], float(score), abs_tol=1e-10))
        ):
            raise ValueError(f"Mismatch in {profile} for {key}: {row}")
    if len(seen) != len(frozen) * len(PROFILES):
        raise ValueError("Incomplete benchmark")


def summarize(rows: list[dict], split: str) -> None:
    """Compare equally weighted protocols, counting repeated file contents once."""
    baseline = {}
    for profile in PROFILES:
        scores, rates = defaultdict(list), defaultdict(list)
        seen = set()
        wins = losses = covered = 0
        for r in rows:
            digest = r["sha256"]
            if r["split"] != split or r["profile"] != profile or r["unit"] != "frame":
                continue
            if not r["protocol"] or int(r["classes"]) < 2 or digest in seen:
                continue
            seen.add(digest)
            v = float(r["v"])
            diff = v - baseline.setdefault(digest, v)
            wins += diff > 1e-10
            losses += diff < -1e-10
            scores[r["protocol"]].append(v)
            rates[r["protocol"]].append(int(r["exact"]) / int(r["fields"]))
            covered += int(r["reference_span_in_pool"]) == int(r["fields"])
        print(
            split,
            profile,
            len(seen),
            len(scores),
            f"V={mean(map(mean, scores.values())):.5f}",
            f"exact={mean(map(mean, rates.values())):.5f}",
            "wins",
            wins,
            "losses",
            losses,
            "pool",
            covered,
        )


def save(rows: list[dict]) -> None:
    """Validate all measurements before replacing the output."""
    verify(rows)
    with (EVIDENCE / "v4.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for split in ("full", "tail"):
        summarize(rows, split)


if __name__ == "__main__":
    with ProcessPoolExecutor(3) as pool:
        save([row for group in pool.map(run_case, jobs()) for row in group])

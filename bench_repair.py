"""Exploratory keyword repairs after blind RPKClust inference. No runtime switches."""

from __future__ import annotations

import csv
import math
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from statistics import mean
from typing import Optional

from bench_ablation import EVIDENCE, inputs
from rpkclust.config import Config
from rpkclust.eval.fields import candidate_span, match_field
from rpkclust.eval.ground_truth import prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.metrics import evaluate_clusters_against_messages
from rpkclust.model import Candidate, Message, Result, Trace
from rpkclust.pipeline import run_pipeline

STEPS = ("base", "prefix", "broad", "guard", "option")


@dataclass(frozen=True)
class Choice:
    """Keep the original candidate or propose a byte, optionally guarded by a TLV header."""

    field: Optional[Candidate]
    reason: str = "keep"
    header: bytes = b""

    def present(self, data: bytes) -> bool:
        """Check the learned tag and length independently on each message."""
        if self.field is None:
            return False
        end = self.field.offset
        return not self.header or data[end - len(self.header) : end] == self.header


def _entropy(counts: Counter) -> float:
    n = sum(counts.values())
    return -sum(k / n * math.log2(k / n) for k in counts.values())


def _compact(counts: Counter, cfg: Config) -> bool:
    k = len(counts)
    return (
        1 < k and k * k <= sum(counts.values()) and _entropy(counts) >= cfg.min_cluster_entropy * math.log2(k)
    )


def _chain(data: bytes, start: int) -> bool:
    for _ in range(3):
        if start + 2 > len(data) or not data[start] or not data[start + 1]:
            return False
        start += 2 + data[start + 1]
    return start <= len(data)


def _option(data: list[bytes], boundary: int, cfg: Config) -> Optional[Choice]:
    # Require a unique, well-supported chain near the uncertain boundary.
    choices = []
    for start in range(max(0, boundary - 16), boundary + 2):
        counts = Counter(d[start : start + 2] for d in data)
        header, hits = counts.most_common(1)[0]
        if hits < 0.95 * len(data) or header[1:] != b"\x01" or not header[0]:
            continue
        rows = [d for d in data if len(d) > start + 2 and d[start : start + 2] == header]
        if len(rows) < 0.95 * len(data) or not _compact(Counter(d[start + 2] for d in rows), cfg):
            continue
        if sum(_chain(d, start) for d in rows) >= 0.90 * len(data):
            choices.append(Choice(Candidate("FOR", start + 2, 1), "option", header))
    return choices[0] if len(choices) == 1 else None


def propose(data: list[bytes], boundary: int, winner: Optional[Candidate], cfg: Config) -> list[Choice]:
    """Return successive ablations using only raw training bytes and blind inference."""
    base = Choice(winner)
    n = len(data)
    if n < 32 or winner is None or winner.region != "FOR" or winner.length < 1:
        return [base] * len(STEPS)
    start = winner.offset
    end = start + winner.length
    lengths = [len(d) for d in data]
    if start < 0 or min(lengths) < end:
        return [base] * len(STEPS)
    limit = min(min(lengths), boundary + 4)
    whole = Counter(d[start:end] for d in data)
    variable_size = min(lengths) != max(lengths)

    def is_length(i: int) -> bool:
        return variable_size and len({(size - d[i]) % 256 for size, d in zip(lengths, data)}) == 1

    def usable(i: int) -> bool:
        return _compact(Counter(d[i] for d in data), cfg) and not is_length(i)

    # A shorter leading byte must retain most of the evidence and remove actual splits.
    local = base
    head = Counter(d[start] for d in data)
    if 1 < len(head) < len(whole) and usable(start) and _entropy(head) >= 0.8 * _entropy(whole):
        local = Choice(Candidate("FOR", start, 1), "prefix")

    rescue = local
    length = any(is_length(i) for i in range(start, end))
    if length or len(whole) ** 2 > n:
        offsets = range(start if length else 0, limit)
        offset = next((i for i in offsets if usable(i)), None)
        if offset is not None:
            rescue = Choice(Candidate("FOR", offset, 1), "length" if length else "fragmentation")
    guard = local
    if rescue.reason == "length" and rescue.field.offset <= end:
        guard = rescue
    if rescue.reason == "fragmentation" and 4 * len(whole) >= n:
        guard = rescue
    return [base, local, rescue, guard, _option(data, boundary, cfg) or guard]


def _predict(train: Trace, cfg: Config) -> tuple[Result, list[dict[str, Choice]]]:
    blind = replace(train, audit={}, messages=[replace(m, label=None) for m in train.messages])
    result = run_pipeline(blind, cfg, capture=True)
    if result.trace.errors:
        raise ValueError(result.trace.errors)
    return result, variants(blind.messages, result, cfg)


def variants(messages: list[Message], result: Result, cfg: Config) -> list[dict[str, Choice]]:
    """Pool bytes across directions for field statistics, preserving per-side winners."""
    data = [m.data for m in messages]
    sides = {
        side: propose(data, result.boundary.B, kw.candidate if kw else None, cfg)
        for side, kw in result.keywords.items()
    }
    return [{side: choices[i] for side, choices in sides.items()} for i in range(len(STEPS))]


def _describe(choices: dict[str, Choice]) -> str:
    return " ".join(
        f"{side}={item.field.offset}/{item.field.length}" if item.field else f"{side}=-"
        for side, item in choices.items()
    )


def _score(messages: list[Message], labels: list[dict], choices: dict[str, Choice]) -> dict:
    clusters = {}
    matches = Counter()
    for m, ref in zip(messages, labels, strict=True):
        item = choices.get(m.direction) or choices.get("both") or Choice(None)
        field = item.field if item.present(m.data) else None
        raw = field.extract(m) if field else None
        value = raw.hex() if raw is not None else "none" if item.field else "unclassified"
        clusters[m.id] = f"{m.direction}_{value}"
        if ref.get("valid") and ref.get("offset") is not None:
            span = candidate_span(field, m) if field else None
            matches[match_field(ref, *span) if span else "missing"] += 1
    h, c, v = evaluate_clusters_against_messages(messages, clusters)
    return {
        "key": _describe(choices),
        "clusters": len(set(clusters.values())),
        "h": h,
        "c": c,
        "v": v,
        "exact": matches["exact"],
        "partial": matches["partial"],
        "total": sum(matches.values()),
    }


def _ranks(result: Result, labels: list[dict]) -> str:
    spans = {(r["offset"], r["length"]) for r in labels if r.get("valid") and r.get("offset") is not None}
    if len(spans) != 1:
        return ""
    ranks = []
    for side, stage in result.trace.stage1.items():
        rank = next(
            (
                item.rank
                for item in stage.ranking
                if item.candidate.region == "FOR" and (item.candidate.offset, item.candidate.length) in spans
            ),
            None,
        )
        ranks.append(f"{side}={rank or '-'}")
    return " ".join(ranks)


def _measure(trace: Trace, cfg: Config, split: int) -> dict:
    train = trace
    if split:
        messages = trace.messages[:split]
        ids = {m.id for m in messages}
        train = Trace(
            messages,
            [p for p in trace.pairs if p.req_id in ids and p.resp_id in ids],
            (min(m.ts for m in messages), max(m.ts for m in messages)),
        )
    result, choices = _predict(train, cfg)
    if split and any(c.field and c.field.occurrences is not None for c in choices[0].values()):
        raise ValueError("Training-specific occurrence maps cannot be applied to new messages")
    test = trace.messages[split:]
    labels = trace.audit["labels"][split:]
    scores = {step: _score(test, labels, fields) for step, fields in zip(STEPS, choices, strict=True)}
    outcome = scores["option"]
    return dict(
        split="tail" if split else "full",
        train=len(train.messages),
        test=len(test),
        labeled=sum(m.label is not None for m in test),
        classes=len({m.label for m in test if m.label is not None}),
        B=result.boundary.B,
        ranks=_ranks(result, labels),
        base_key=scores["base"]["key"],
        final_key=outcome["key"],
        reason=" ".join(f"{side}={item.reason}" for side, item in choices[-1].items()),
        **{f"{step}_v": score["v"] for step, score in scores.items()},
        **{
            f"{step}_{key}": scores[step][key]
            for step in ("base", "option")
            for key in ("h", "c", "clusters", "exact", "partial")
        },
        fields=outcome["total"],
    )


def _job(task: tuple) -> list[dict]:
    (name, data, protocol, spec), ref = task
    cfg = Config(message_unit=ref["unit"])
    if spec is None:
        trace, meta = prepare_file(data, protocol, cfg, None)
    else:
        trace, meta = prepare(load_dli(data, "dli-bin", spec), data, "", cfg, None)
    if meta["trace_id"] != ref["trace_id"] or meta["sha256"] != ref["sha256"]:
        raise ValueError(f"Trace mismatch in {name}")
    full = _measure(trace, cfg, 0)
    expected = float(ref["v"]) if ref["v"] else None
    if (
        (expected is None) != (full["base_v"] is None)
        or (expected is not None and not math.isclose(full["base_v"], expected, abs_tol=1e-10))
        or full["base_exact"] != int(ref["exact"])
    ):
        raise ValueError(f"Baseline mismatch in {name}")
    results = [full]
    if spec is None and len(trace.messages) >= 100:
        results.append(_measure(trace, cfg, 7 * len(trace.messages) // 10))
    print(name, ref["unit"], flush=True)
    return [
        dict(dataset=name, protocol=protocol, unit=ref["unit"], sha256=ref["sha256"], **row)
        for row in results
    ]


def summarize(rows: list[dict], split: str = "full") -> None:
    """Report one vote per protocol after removing duplicate files and single-class tests."""
    seen = set()
    groups = defaultdict(list)
    for row in rows:
        if row["split"] != split or row["unit"] != "frame" or not row["protocol"]:
            continue
        if row["sha256"] in seen or int(row["classes"]) < 2:
            continue
        seen.add(row["sha256"])
        groups[row["protocol"]].append(row)
    print(split, len(seen), "files,", len(groups), "protocols")
    for step in (*STEPS, "conservative"):
        scores, rates, changes = [], [], []
        for group in groups.values():
            values, exact = [], []
            for row in group:
                # Withhold the whole change if either direction relies on prefix shortening.
                key = step
                if key == "conservative":
                    key = "base" if "=prefix" in row["reason"] else "option"
                v = float(row[f"{key}_v"])
                values.append(v)
                changes.append(v - float(row["base_v"]))
                if key in ("base", "option"):
                    exact.append(int(row[f"{key}_exact"]) / int(row["fields"]))
            scores.append(mean(values))
            if exact:
                rates.append(mean(exact))
        wins = sum(d > 1e-10 for d in changes)
        losses = sum(d < -1e-10 for d in changes)
        rate = f" exact={mean(rates):.5f}" if rates else ""
        print(step, f"V={mean(scores):.5f} wins={wins} losses={losses}{rate}")


def main() -> None:
    """Recompute every baseline and write full and ordered suffix measurements."""
    catalog = {item[0]: item for item in inputs()}
    with (EVIDENCE / "catalog-v4.csv").open(encoding="utf-8") as file:
        jobs = [(catalog[row["dataset"]], row) for row in csv.DictReader(file)]
    with ProcessPoolExecutor(3) as pool:
        rows = [row for group in pool.map(_job, jobs) for row in group]
    with (EVIDENCE / "repair.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for split in ("full", "tail"):
        summarize(rows, split)


if __name__ == "__main__":
    main()

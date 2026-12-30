"""Optional, protocol-independent checks on the winners of stage two."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import replace
from typing import Optional

from rpkclust.config import Config
from rpkclust.model import Candidate, KeywordResult, Message


def _entropy(counts: Counter) -> float:
    total = sum(counts.values())
    return -sum(n / total * math.log2(n / total) for n in counts.values())


def _compact(counts: Counter, cfg: Config) -> bool:
    k = len(counts)
    return (
        1 < k and k * k <= sum(counts.values()) and _entropy(counts) >= cfg.min_cluster_entropy * math.log2(k)
    )


def _chain(data: bytes, start: int) -> bool:
    # Three complete, nonempty 1-byte tag/length options including the proposed field.
    for _ in range(3):
        if start + 2 > len(data) or not data[start] or not data[start + 1]:
            return False
        start += 2 + data[start + 1]
    return start <= len(data)


def _option(data: list[bytes], boundary: int, cfg: Config) -> tuple[Optional[Candidate], dict]:
    candidates = []
    n = len(data)
    for start in range(max(0, boundary - cfg.repair_tlv_lookback), boundary + 2):
        header, hits = Counter(d[start : start + 2] for d in data).most_common(1)[0]
        if hits < cfg.repair_header_support * n or header[1:] != b"\x01" or not header[0]:
            continue
        rows = [d for d in data if len(d) > start + 2 and d[start : start + 2] == header]
        if len(rows) < cfg.repair_header_support * n or not _compact(
            Counter(d[start + 2] for d in rows), cfg
        ):
            continue
        support = sum(_chain(d, start) for d in rows) / n
        if support >= cfg.repair_chain_support:
            field = Candidate("FOR", start + 2, 1, required_header=header)
            candidates.append((field, {"header_support": len(rows) / n, "chain_support": support}))
    return candidates[0] if len(candidates) == 1 else (None, {"option_count": len(candidates)})


def _choose(
    data: list[bytes], sizes: list[int], boundary: int, field: Candidate, cfg: Config
) -> tuple[Candidate, dict]:
    start, end = field.offset, field.offset + field.length
    counts = Counter(d[start:end] for d in data)
    info = {"reason": "keep", "distinct": len(counts)}
    if cfg.keyword_repair == "off":
        return field, info

    def length_byte(offset: int) -> bool:
        if not variable_size:
            return False
        delta = (sizes[0] - data[0][offset]) % 256
        return all((n - row[offset]) % 256 == delta for n, row in zip(sizes, data))

    def usable(offset: int) -> bool:
        return _compact(Counter(row[offset] for row in data), cfg) and not length_byte(offset)

    n = len(data)
    variable_size = min(sizes) != max(sizes)
    length = any(length_byte(i) for i in range(start, end))
    info["length_evidence"] = length
    fragmented = len(counts) ** 2 > n and len(counts) / n >= cfg.repair_fragment_ratio
    if length or fragmented:
        limit = min(min(sizes), boundary + cfg.repair_lookahead)
        if length:
            limit = min(limit, end + 1)
        for offset in range(start if length else 0, limit):
            if usable(offset):
                info["reason"] = "length" if length else "fragmentation"
                return Candidate("FOR", offset, 1), info
    head = Counter(d[start] for d in data)
    if 1 < len(head) < len(counts) and usable(start):
        fraction = _entropy(head) / _entropy(counts)
        info["entropy_retained"] = fraction
        if fraction >= cfg.repair_prefix_entropy:
            info["reason"] = "prefix"
            return Candidate("FOR", start, 1), info
    return field, info


def _mask(data: list[bytes], sizes: list[int], field: Candidate, cfg: Config) -> tuple[Candidate, dict]:
    """Compare contiguous bit fields by normalized mutual information with message length."""
    pairs = Counter((d[field.offset], size) for d, size in zip(data, sizes))
    values = {v for v, _ in pairs}
    size_entropy = _entropy(Counter(sizes))
    if len(values) < 3 or not size_entropy:
        return field, {}
    scores = {}
    equivalent = []
    for width in range(8, 0, -1):
        for shift in range(9 - width):
            mask = ((1 << width) - 1) << shift
            groups, joint = Counter(), Counter()
            for (value, size), count in pairs.items():
                groups[value & mask] += count
                joint[value & mask, size] += count
            if mask != 255:
                if len(groups) == len(values):
                    equivalent.append(mask)
                    continue
                if not _compact(groups, cfg):
                    continue
            denom = _entropy(groups) + size_entropy
            scores[mask] = 2 * (1 - _entropy(joint) / denom)
    best = max(scores.values())
    tied = [mask for mask, score in scores.items() if abs(score - best) <= 1e-10]
    evidence = {"length_nmi": scores[255], "best_nmi": best, "best_masks": tied, "equivalent": equivalent}
    # A tie does not identify a physical field, even when the clusters are identical.
    if len(tied) == 1 and tied[0] != 255:
        return replace(field, mask=tied[0]), evidence
    return field, evidence


def refine_keywords(
    messages: list[Message], boundary: int, winners: dict[str, Optional[KeywordResult]], cfg: Config
) -> dict[str, Optional[KeywordResult]]:
    """Apply blind checks jointly and retain the original rankings for inspection."""
    if cfg.method != "improved" or (cfg.keyword_repair == "off" and not cfg.infer_masks):
        return winners
    data = [m.data for m in messages]
    sizes = list(map(len, data))
    if len(data) < cfg.repair_min_messages:
        return winners
    option, support = _option(data, boundary, cfg) if cfg.keyword_repair != "off" else (None, {})
    proposals = {}
    for side, kw in winners.items():
        if not kw or kw.candidate.region != "FOR":
            continue
        field = kw.candidate
        if field.offset < 0 or field.length <= 0 or field.offset + field.length > min(sizes):
            continue
        selected, info = _choose(data, sizes, boundary, field, cfg)
        if option:
            selected = option
            info["reason"] = "option"
        proposals[side] = selected, info

    veto = cfg.keyword_repair == "conservative" and any(
        info["reason"] == "prefix" for _, info in proposals.values()
    )
    result = dict(winners)
    for side, (selected, info) in proposals.items():
        kw = winners[side]
        if veto:
            selected = kw.candidate
            info["withheld"] = info["reason"]
            info["reason"] = "keep"
        if cfg.infer_masks and selected.length == 1 and not selected.required_header:
            selected, evidence = _mask(data, sizes, selected, cfg)
            if evidence:
                info["mask_search"] = evidence
        changed = selected != kw.candidate
        diagnostic = {
            **support,
            **info,
            "before": kw.candidate.location(),
            "after": selected.location(),
            "changed": changed,
            "messages": len(data),
        }
        # A rule-selected field has no Bayesian posterior. The ranking is the pre-repair shortlist.
        if changed:
            result[side] = KeywordResult(side, selected, None, None, None, None, kw.ranking, diagnostic)
        else:
            result[side] = replace(kw, repair=diagnostic)
    return result

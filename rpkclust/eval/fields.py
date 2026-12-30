"""Post-inference location diagnostics shared by the dashboard and CLI."""

from __future__ import annotations

from collections import Counter
from typing import Optional, List, Tuple

from rpkclust.model import Candidate, KeywordResult, Message, Trace


def nfor_covered_range(c: Candidate, m: Message) -> Optional[Tuple[int, int]]:
    """Mirror of Candidate.extract's NFOR search; returns the absolute byte
    range [start, end) covered in this message (T-V), or None."""
    if c.occurrences is not None:
        return c.occurrences.get(m.id)
    if c.region != "NFOR":
        return None
    if c.tlv_type is None:
        end = c.offset + c.length
        if len(m.data) >= end:
            return (c.offset, end)
        return None
    t_len, l_len = c.t_len, c.l_len
    off = 0
    while off + t_len + l_len <= len(m.data):
        tag = m.data[off : off + t_len]
        if tag == c.tlv_type:
            val_len = int.from_bytes(m.data[off + t_len : off + t_len + l_len], byteorder=c.endian)
            val_start = off + t_len + l_len
            val_end = val_start + val_len
            if val_end <= len(m.data):
                return (off, val_end)
        off += 1
    return None


def keyword_ranges(message: Message, keyword: Optional[KeywordResult]) -> List[Tuple[int, int]]:
    """Return half-open ranges for the inferred bytes, excluding the TLV length."""
    if not keyword or not keyword.ranking:
        return []
    c = keyword.candidate
    if c.region == "FOR":
        end = c.offset + c.length
        return [(c.offset, end)] if c.extract(message) is not None else []
    bounds = nfor_covered_range(c, message)
    if bounds is None:
        return []
    if c.tlv_type is None:
        return [bounds]
    start, end = bounds
    type_end = start + c.t_len
    ranges = [(start, type_end)]
    if end > type_end + c.l_len:
        ranges.append((type_end + c.l_len, end))
    return ranges


def match_field(spec: Optional[dict], offset: int, length: int, mask: Optional[int] = None) -> Optional[str]:
    """Compare physical byte spans. A whole byte cannot exactly select masked bits."""
    if not spec or spec.get("offset") is None:
        return None
    start, width = spec["offset"], spec["length"]
    if (offset, length) == (start, width):
        if mask == spec.get("mask") and (mask is not None or not spec.get("bits")):
            return "exact"
        if mask and spec.get("mask") and not (mask & spec["mask"]):
            return "miss"
    return "partial" if start < offset + length and offset < start + width else "miss"


def candidate_span(c: Candidate, m: Message) -> Optional[tuple[int, int]]:
    """Locate a window or the value part of this message's accepted TLV."""
    if c.tlv_type is None:
        return (c.offset, c.length) if c.extract(m) is not None else None
    bounds = nfor_covered_range(c, m)
    if not bounds:
        return None
    start, end = bounds
    value_start = start + c.t_len + c.l_len
    return (value_start, end - value_start) if end > value_start else None


def message_reference(row: dict, msg: Message, keyword: Optional[KeywordResult]) -> dict:
    """Decorate a copy of the label record after inference. Missing predictions count against recall."""
    span = candidate_span(keyword.candidate, msg) if keyword and keyword.ranking else None
    match = None
    if row.get("valid") and row.get("offset") is not None:
        match = match_field(row, *span, keyword.candidate.mask) if span else "missing"
    return dict(
        row, match=match, inferred_offset=span[0] if span else None, inferred_length=span[1] if span else None,
        inferred_mask=keyword.candidate.mask if span else None,
    )


def evaluated_labels(trace: Trace, keywords: dict[str, Optional[KeywordResult]]) -> list[dict]:
    """Compare winners to each original reference without changing the trace."""
    return [
        message_reference(row, msg, keywords.get(msg.direction) or keywords.get("both"))
        for msg, row in zip(trace.messages, trace.audit.get("labels", []))
    ]


def field_counts(rows: list[dict]) -> dict:
    """Count only accepted labels with known field coordinates."""
    counts = Counter(row["match"] for row in rows if row["match"] is not None)
    n = sum(counts.values())
    return dict(
        total=n,
        exact=counts["exact"],
        partial=counts["partial"],
        miss=counts["miss"],
        missing=counts["missing"],
        exact_ratio=counts["exact"] / n if n else None,
    )

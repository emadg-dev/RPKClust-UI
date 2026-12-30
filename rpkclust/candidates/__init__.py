"""
Candidate generation module merging FOR and NFOR keyword candidate fields.
"""

from itertools import zip_longest
from typing import List, Tuple, Dict, Any, Optional
from rpkclust.model import Message, Candidate, BoundaryResult
from rpkclust.config import Config
from rpkclust.candidates.for_region import generate_for_candidates
from rpkclust.candidates.nfor_tlv import generate_nfor_candidates

def generate_candidates(
    messages: List[Message],
    boundary: BoundaryResult,
    config: Optional[Config] = None,
    direction: str = "both"
) -> Tuple[List[Candidate], Dict[str, Any]]:
    """
    Generate and merge candidate keyword fields from FOR (Algorithm 2) and NFOR (Algorithm 3).
    Deduplicates candidates and caps pool at config.max_candidates.
    """
    if config is None:
        config = Config()

    for_cands, for_diag = generate_for_candidates(
        messages=messages,
        boundary_b=boundary.B,
        semantic_hits=boundary.hits,
        config=config,
        direction=direction
    )

    nfor_cands, nfor_diag = generate_nfor_candidates(
        messages=messages,
        boundary_b=boundary.B,
        config=config,
        direction=direction
    )

    # Merge and deduplicate
    merged: List[Candidate] = []
    seen_keys = set()

    for c in for_cands + nfor_cands:
        k = c.key()
        if k not in seen_keys:
            seen_keys.add(k)
            merged.append(c)

    # Sort primarily by offset, then by length
    merged.sort(key=lambda c: (c.offset, c.length))

    cap = config.max_candidates
    if config.expand_windows and len(merged) > cap:
        # Reserve up to a quarter of the pool for exceptions and late windows.
        extra = {tuple(span) for span in for_diag.get("expanded", [])}
        regular = [c for c in merged if c.region != "FOR" or (c.offset, c.length) not in extra]
        keep = {c.key() for c in regular[:cap - cap // 4]}
        rest = [c for c in merged if c.key() not in keep]
        # Alternate boundary probes with newly allowed header fields so that
        # a long header cannot crowd out every padded or unaligned window.
        near = sorted(rest, key=lambda c: (abs(c.offset - boundary.B) * c.length, c.length))
        early = [c for c in rest if c.region == "FOR" and (c.offset, c.length) in extra]
        for pair in zip_longest(near, early):
            for candidate in pair:
                if candidate is not None and len(keep) < cap:
                    keep.add(candidate.key())
            if len(keep) == cap:
                break
        removed = [c for c in merged if c.key() not in keep]
        merged = [c for c in merged if c.key() in keep]
    else:
        removed = merged[cap:]
        merged = merged[:cap]

    diagnostics = {
        "for_count": len(for_cands),
        "nfor_count": len(nfor_cands),
        "total_merged": len(merged),
        "before_limit": len(merged) + len(removed),
        "after_limit": {region: sum(c.region == region for c in merged) for region in ("FOR", "NFOR")},
        "removed_by_limit": [[c.region, c.offset, c.length, c.tlv_type.hex() if c.tlv_type else None] for c in removed],
        "for_diagnostics": for_diag,
        "nfor_diagnostics": nfor_diag,
    }

    return merged, diagnostics

__all__ = ["generate_candidates", "generate_for_candidates", "generate_nfor_candidates"]

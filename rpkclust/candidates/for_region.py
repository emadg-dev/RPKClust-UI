"""
Algorithm 2: Keyword Candidate Generation in FOR (Fixed-Offset Region).
Uses semantic exclusion and length-aligned sliding window.
"""

from typing import List, Set, Dict, Tuple, Any
from rpkclust.model import Message, Candidate, Hit
from rpkclust.config import Config


def is_continuous(valid_set: Set[int], start: int, length: int) -> bool:
    """Validate that every byte in [start, start + length - 1] is in valid_set."""
    return all((start + i) in valid_set for i in range(length))


def generate_for_candidates(
    messages: List[Message],
    boundary_b: int,
    semantic_hits: List[Hit],
    config: Config,
    direction: str = "both"
) -> Tuple[List[Candidate], Dict[str, Any]]:
    if not messages or (boundary_b <= 0 and not config.expand_windows):
        return [], {"excluded_bytes": [], "sparse_bytes": [], "available_S": [],
                    "exclusion_reasons": {}}

    target_msgs = [m for m in messages if m.direction == direction] if direction in ("c2s", "s2c") else messages
    if not target_msgs:
        target_msgs = messages

    excluded_bytes: Set[int] = set()
    sparse_bytes: Set[int] = set()
    checksum_bytes: Set[int] = set()
    exclusion_reasons: Dict[int, List[str]] = {}
    exclude_rules = set(config.for_exclude_rules)

    for h in semantic_hits:
        h_start = h.offset
        h_end = min(h.offset + h.length, boundary_b)
        if h_start >= boundary_b:
            continue

        if h.rule == "checksum":
            checksum_bytes.update(range(h_start, h_end))
        if h.rule == "sparse":
            sparse_bytes.update(range(h_start, h_end))
        elif h.rule in exclude_rules:
            for b_idx in range(h_start, h_end):
                excluded_bytes.add(b_idx)
                exclusion_reasons.setdefault(b_idx, []).append(h.rule)

    # Line 3: E = E_sem \ F_sparse  (checksum bytes stay excluded: deviation)
    effective_excluded = (excluded_bytes - sparse_bytes) | checksum_bytes

    # Line 4: U = [0, B-1] \ E
    all_for_bytes = set(range(boundary_b))
    U = all_for_bytes - effective_excluded

    # Line 5: S = U ∪ F_sparse  (minus checksum bytes)
    S = U | (sparse_bytes - checksum_bytes)

    candidates = []
    dropped = {}
    one_side = []
    expanded = []
    limit = boundary_b
    if config.expand_windows:
        limit = min(min(len(m.data) for m in target_msgs), boundary_b + config.repair_lookahead)
    # Relax only constant padding. Keep semantic exclusions such as checksums.
    padding = {i for i in effective_excluded if set(exclusion_reasons.get(i, [])) == {"constant"}}
    relaxed = S | padding | set(range(boundary_b, limit))
    for length in config.fo_lengths_for_candidates:
        extra = config.expand_windows and length in (1, 2)
        stop = limit if extra else boundary_b
        for start in range(stop):
            end = start + length
            cause = None
            if end > stop:
                cause = "beyond_boundary"
            elif start % length and not extra:
                cause = "not_aligned"
            elif not is_continuous(relaxed if extra else S, start, length):
                cause = "semantic_exclusion"
            else:
                values = [m.data[start:end] for m in target_msgs]
                distinct = len(set(values))
                if any(len(v) != length for v in values):
                    cause = "short_message"
                elif config.method != "legacy" and distinct == 1:
                    cause = "constant_window"
                elif config.candidate_max_distinct_ratio is not None and distinct / len(values) > config.candidate_max_distinct_ratio:
                    cause = "cardinality"
                elif distinct > 1:
                    for side in ("c2s", "s2c"):
                        if len({v for v, m in zip(values, target_msgs) if m.direction == side}) == 1:
                            one_side.append([start, length, side])
            if cause:
                dropped.setdefault(cause, []).append([start, length])
            else:
                candidates.append(Candidate("FOR", start, length, direction=direction))
                if extra and (end > boundary_b or start % length or not is_continuous(S, start, length)):
                    expanded.append([start, length])

    diagnostics = {
        "boundary_b": boundary_b, "removed": dropped, "constant_side": one_side,
        "expanded": expanded,
        "overlap_policy": "sparse restores bytes except checksum",
        "excluded_bytes": sorted(effective_excluded),
        "sparse_bytes": sorted(sparse_bytes),
        "available_S": sorted(S),
        "exclusion_reasons": {k: sorted(set(v)) for k, v in exclusion_reasons.items()},
    }
    return candidates, diagnostics

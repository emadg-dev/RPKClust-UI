"""
Stage 2: Self-Constraints Inference and Final Keyword Field Selection.
Calculates Bit-use constraint (p_bit), Position constraint (p_offset),
and final Bayesian combination probability P(K=1).
"""

from __future__ import annotations

from dataclasses import replace
from typing import List, Dict, Tuple, Optional, Any
import math
from rpkclust.model import Message, Candidate, KeywordResult, Stage1Result
from rpkclust.config import Config
from rpkclust.constraints.posterior import combine_two_stage


def compute_bit_use_prob(
    values: List[bytes],
    endian: str = "big",
    dmax_mode: str = "max_over_m",
    prob_clip: Optional[Tuple[float, float]] = None,
) -> Tuple[float, Dict[str, Any]]:
    if not values:
        return 0.50, {"msb": -1, "D": 0.0, "D_max": 0.0}

    # D-B3: Q(k) is computed over ALL message values (multiset), not distinct values.
    int_vals = [int.from_bytes(v, byteorder=endian) for v in values]

    # D-B1: zero has no active bit; exclude it from both numerator and denominator.
    nonzero = [v for v in int_vals if v > 0]
    if not nonzero:
        return 0.50, {"msb": -1, "D": 0.0, "D_max": 0.0}

    msb_list = [v.bit_length() - 1 for v in nonzero]
    max_msb = max(msb_list)
    total_valid = len(msb_list)  # == len(nonzero)

    q_k = []
    p_k = []
    for k in range(max_msb + 1):
        q_k.append(sum(1 for m in msb_list if m >= k) / total_valid)
        p_k.append(1.0 - 2.0 ** (-(max_msb + 1 - k)))

    d_sq = sum((q - p) ** 2 for q, p in zip(q_k, p_k))
    D = math.sqrt(d_sq)

    d_max = 0.0
    if dmax_mode == "m_equals_msb":
        # Alternative reading: m = MSB, single D_max value
        m = max_msb
        d_m_sq = sum((1.0 - p_k[k]) ** 2 for k in range(m + 1)) + sum(
            p_k[k] ** 2 for k in range(m + 1, max_msb + 1)
        )
        d_max = math.sqrt(d_m_sq)
    else:
        # Default: max over all possible m
        for m in range(max_msb + 1):
            d_m_sq = sum((1.0 - p_k[k]) ** 2 for k in range(m + 1)) + sum(
                p_k[k] ** 2 for k in range(m + 1, max_msb + 1)
            )
            d_m = math.sqrt(d_m_sq)
            if d_m > d_max:
                d_max = d_m

    if d_max > 0:
        p_bit = 1.0 - (D / d_max)
    else:
        p_bit = 1.0

    if prob_clip is not None:
        p_bit = max(prob_clip[0], min(prob_clip[1], p_bit))
    else:
        p_bit = max(1e-12, min(1.0 - 1e-12, p_bit))

    details = {"msb": max_msb, "D": D, "D_max": d_max, "q_k": q_k, "p_k": p_k, "p_bit_raw": p_bit}

    return p_bit, details


def compute_position_prob(
    candidate: Candidate, config: Config, prob_clip: Optional[Tuple[float, float]] = None
) -> float:
    """
    Compute Position constraint probability p_offset (Equation 11):
    R-14: Position constraint depends on candidate type and offset.
    - If cand in FOR: max(0.95 - 0.01 * offset, 0.70)
    - If cand in NFOR: 0.60
    R-12: prob_clip controls clamping (default None = no clamp, only numeric guard).
    """
    if candidate.region == "FOR":
        base, slope, floor_val = config.pos_for
        p_off = max(base - slope * candidate.offset, floor_val)
    else:
        p_off = config.pos_nfor

    if prob_clip is not None:
        p_off = max(prob_clip[0], min(prob_clip[1], p_off))
    else:
        p_off = max(1e-12, min(1.0 - 1e-12, p_off))

    return p_off


def effective_bit_probability(p_bit: float, config: Config) -> float:
    """Apply a positive log-odds weight while retaining the original bit-use statistic."""
    weight = config.bituse_weight if config.method == "improved" else 1.0
    if type(weight) not in (int, float) or not 0.5 <= weight <= 1:
        raise ValueError("bituse_weight must be between 0.5 and 1")
    if weight == 1.0:
        return p_bit
    return p_bit**weight / (p_bit**weight + (1 - p_bit)**weight)


def evaluate_stage2(
    messages: List[Message], stage1_result: Stage1Result, config: Config, direction: str = "c2s"
) -> Optional[KeywordResult]:
    """
    Evaluate Stage 2 self-constraints on top-K candidates from Stage 1.
    Selects the winning candidate with highest posterior P(K=1).
    """
    target_msgs = (
        [m for m in messages if m.direction == direction] if direction in ("c2s", "s2c") else messages
    )
    if not target_msgs or not stage1_result.top_k:
        return None

    candidates_evaluated = []

    for cand in stage1_result.top_k:
        # Find scored candidate from stage 1
        s1_item = next((s for s in stage1_result.ranking if s.candidate == cand), None)
        p_f = s1_item.p_f if s1_item is not None else 0.50

        p_m = s1_item.p_m if s1_item is not None else 0.50
        p_r = s1_item.p_r if s1_item is not None else 0.50
        p_s = s1_item.p_s if s1_item is not None else 0.50
        p_d = s1_item.p_d if s1_item is not None else 0.50

        # Extract values for bit-use calculation
        values = [cand.extract(m) for m in target_msgs]
        valid_values = [v for v in values if v is not None]
        if not valid_values:
            continue

        p_bit, bit_details = compute_bit_use_prob(
            valid_values, endian=config.bituse_endian, dmax_mode=config.dmax_mode, prob_clip=config.prob_clip
        )
        effective = effective_bit_probability(p_bit, config)
        p_offset = compute_position_prob(cand, config, prob_clip=config.prob_clip)

        # R-12: pass prob_clip from config (default None = no clamp, only numeric guard)
        posterior = combine_two_stage(p_f=p_f, p_bit=effective, p_offset=p_offset, prob_clip=config.prob_clip)

        candidates_evaluated.append(
            {
                "candidate": cand,
                "posterior": posterior,
                "p_f": p_f,
                "p_m": p_m,
                "p_r": p_r,
                "p_s": p_s,
                "p_d": p_d,
                "p_bit": p_bit,
                "effective_bit": effective,
                "p_offset": p_offset,
                "bit_details": bit_details,
            }
        )

    # Sort by posterior descending
    # Tie-breaks: smaller offset, then shorter length
    candidates_evaluated.sort(
        key=lambda item: (item["posterior"], -item["candidate"].offset, -item["candidate"].length),
        reverse=True,
    )

    if not candidates_evaluated:
        return None
    winner = candidates_evaluated[0]

    return KeywordResult(
        direction=direction,
        candidate=winner["candidate"],
        posterior=winner["posterior"],
        p_bit=winner["p_bit"],
        p_offset=winner["p_offset"],
        p_f=winner["p_f"],
        ranking=candidates_evaluated,
    )


def rank_pairs(
    messages: List[Message], stages: Dict[str, Stage1Result], candidates: List[Candidate], config: Config
) -> Tuple[dict, list]:
    """Score paired fields. Joint pooling and tie breaks are local choices, not specified by R."""
    left, right = stages["c2s"], stages["s2c"]
    if not left.details.get("coupling") or not right.details.get("coupling"):
        return {}, []
    index = {c.key(): i for i, c in enumerate(candidates)}

    def eligible(stage: Stage1Result) -> list:
        observations = stage.details.get("observations", {})
        return [r for r in stage.ranking if not observations.get(r.candidate.key(), {}).get("equivalent_rank")]

    scores = []
    right_pool = eligible(right)
    for a in eligible(left):
        if not any(k is not None for k in a.clusters):
            continue
        i = index[a.candidate.key()]
        for b in right_pool:
            if not any(k is not None for k in b.clusters):
                continue
            j = index[b.candidate.key()]
            # A constant side only borrows evidence at a shared, varying field.
            if min(len(a.clusters), len(b.clusters)) == 1 and (
                i != j or max(len(a.clusters), len(b.clusters)) == 1
            ):
                continue
            ra, rb = left.details["coupling"][i][j], right.details["coupling"][j][i]
            prior = math.sqrt(left.details["paired_priors"][i][j] * right.details["paired_priors"][j][i])
            scores.append((prior, i, j, ra, rb))
    scores.sort(key=lambda t: (-t[0], t[1] != t[2], t[1], t[2]))
    if not scores:
        return {}, []
    selected = scores[: config.stage1_top_k]
    sides = {}
    for idx, (name, stage) in enumerate(stages.items(), 1):
        pool = [candidates[i] for i in dict.fromkeys(t[idx] for t in selected)]
        kw = evaluate_stage2(messages, replace(stage, top_k=pool), config, name)
        sides[name] = {index[r["candidate"].key()]: r for r in kw.ranking}
    pairs = []
    for rank, (prior, i, j, ra, rb) in enumerate(selected, 1):
        a, b = sides["c2s"][i], sides["s2c"][j]
        post = math.sqrt(
            combine_two_stage(prior, a["effective_bit"], a["p_offset"], config.prob_clip)
            * combine_two_stage(prior, b["effective_bit"], b["p_offset"], config.prob_clip)
        )
        pairs.append(dict(c2s=i, s2c=j, p_r_c2s=ra, p_r_s2c=rb, prior=prior, rank=rank, posterior=post))
    pairs.sort(key=lambda x: -x["posterior"])
    results = {}
    if config.pair_mode == "joint":
        for name, fields in sides.items():
            ordered = []
            seen = set()
            for pair in pairs:
                if pair[name] in seen:
                    continue
                seen.add(pair[name])
                field = fields[pair[name]]
                ordered.append(dict(field, p_f=pair["prior"], posterior=pair["posterior"]))
            w = ordered[0]
            results[name] = KeywordResult(
                name, w["candidate"], w["posterior"], w["p_bit"], w["p_offset"], w["p_f"], ordered
            )
    return results, [
        {**pair, **{d: [candidates[pair[d]].offset, candidates[pair[d]].length] for d in sides}}
        for pair in pairs
    ]

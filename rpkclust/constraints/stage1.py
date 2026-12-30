"""
Stage 1: Clustering Constraint Inference (NetPlier-style constraints without global MSA).
Evaluates Message Similarity, Remote Coupling, Structural Consistency, and Dimension constraints.
"""

from __future__ import annotations

from dataclasses import replace
from collections import Counter, defaultdict
from bisect import bisect_left, bisect_right
from itertools import combinations
from statistics import median
from typing import Callable, List, Dict, Optional
import difflib
import math
import random
from rpkclust.model import Message, Candidate, Pair, ScoredCandidate, Stage1Result
from rpkclust.config import Config
from rpkclust.constraints.posterior import compute_star_posterior


def compute_pairwise_similarity(msg_a: Message, msg_b: Message, boundary_b: int) -> float:
    """
    Alignment-free similarity surrogate (Decision D-07):
    Positional exact match within FOR [0, B) + sequence matching within NFOR.
    """
    data_a = msg_a.data
    data_b = msg_b.data
    len_a = len(data_a)
    len_b = len(data_b)

    if len_a + len_b == 0:
        return 1.0

    # 1. FOR region positional matches
    for_len = min(boundary_b, min(len_a, len_b))
    for_matches = 0
    if for_len > 0:
        for_matches = sum(1 for i in range(for_len) if data_a[i] == data_b[i])

    # 2. NFOR region sequence matching
    nfor_a = data_a[boundary_b : boundary_b + 64] if len_a > boundary_b else b""
    nfor_b = data_b[boundary_b : boundary_b + 64] if len_b > boundary_b else b""

    nfor_matches = 0
    if nfor_a and nfor_b:
        matcher = difflib.SequenceMatcher(None, nfor_a, nfor_b, autojunk=False)
        nfor_matches = sum(match.size for match in matcher.get_matching_blocks())

    denom = for_len * 2 + len(nfor_a) + len(nfor_b)
    if denom == 0:
        return 1.0
    total_matches = for_matches + nfor_matches
    return min(1.0, (2.0 * total_matches) / denom)


def compute_eer(inner_scores: List[float], inter_scores: List[float]) -> float:
    """Compute Equal Error Rate (EER) between intra-cluster and inter-cluster similarities."""
    if not inner_scores or not inter_scores:
        return 0.90  # High error if degenerate

    thresholds = [i / 100.0 for i in range(101)]
    n_inter = len(inter_scores)
    n_inner = len(inner_scores)

    best_diff = float("inf")
    best_eer = 0.90

    for t in thresholds:
        fmr = sum(1 for s in inter_scores if s >= t) / n_inter
        fnmr = sum(1 for s in inner_scores if s < t) / n_inner
        diff = abs(fmr - fnmr)
        if diff < best_diff:
            best_diff = diff
            best_eer = (fmr + fnmr) / 2.0

    return float(best_eer)


def _legacy_stage1(
    messages: List[Message],
    candidates: List[Candidate],
    boundary_b: int,
    config: Config,
    pairs: Optional[List[Pair]] = None,
    direction: str = "c2s",
) -> Stage1Result:
    """
    Run Stage 1 constraint inference across all candidate fields for a specific direction.
    """
    if pairs is None:
        pairs = []

    target_msgs = (
        [m for m in messages if m.direction == direction] if direction in ("c2s", "s2c") else messages
    )
    if not target_msgs or not candidates:
        return Stage1Result(ranking=[], top_k=[])

    # Precompute sampled similarity matrix
    rng = random.Random(config.seed)
    n_msgs = len(target_msgs)
    sample_indices = list(range(n_msgs))
    if n_msgs > config.sim_sample_size:
        sample_indices = rng.sample(sample_indices, config.sim_sample_size)

    sample_msgs = [target_msgs[i] for i in sample_indices]

    sim_matrix = [[0.0] * len(sample_msgs) for _ in range(len(sample_msgs))]
    for i in range(len(sample_msgs)):
        sim_matrix[i][i] = 1.0
        for j in range(i + 1, len(sample_msgs)):
            s = compute_pairwise_similarity(sample_msgs[i], sample_msgs[j], boundary_b)
            sim_matrix[i][j] = s
            sim_matrix[j][i] = s

    # Message pairs lookup
    req_to_resp = {p.req_id: p.resp_id for p in pairs}
    resp_to_req = {p.resp_id: p.req_id for p in pairs}
    pair_map = req_to_resp if direction == "c2s" else resp_to_req

    raw_candidates_data = []

    for cand in candidates:
        # Cluster messages by candidate value
        clusters: Dict[Optional[bytes], List[int]] = {}
        for m in target_msgs:
            val = cand.extract(m)
            clusters.setdefault(val, []).append(m.id)

        unique_vals = set(clusters.keys()) - {None}

        # If field has <= 1 distinct non-null value in this direction, it cannot cluster messages
        if len(unique_vals) <= 1:
            raw_candidates_data.append(
                {
                    "candidate": cand,
                    "raw_m": 0.01,
                    "raw_r": 0.01,
                    "raw_s": 0.01,
                    "p_d": 0.01,
                    "clusters": clusters,
                }
            )
            continue

        # 1. Message Similarity Constraint p_m = 1 - EER
        # Map clusters into sample indices
        inner_pairs = []
        inter_pairs = []

        for s_i in range(len(sample_msgs)):
            msg_i = sample_msgs[s_i]
            val_i = cand.extract(msg_i)
            for s_j in range(s_i + 1, len(sample_msgs)):
                msg_j = sample_msgs[s_j]
                val_j = cand.extract(msg_j)
                score = float(sim_matrix[s_i][s_j])
                if val_i == val_j and val_i is not None:
                    inner_pairs.append(score)
                else:
                    inter_pairs.append(score)

        if inner_pairs and inter_pairs:
            eer = compute_eer(inner_pairs, inter_pairs)
            raw_p_m = 1.0 - eer
        else:
            raw_p_m = 0.10

        # 2. Remote Coupling Constraint p_r
        # Measure mutual similarity of partner response messages across pairs
        paired_count = sum(1 for m in target_msgs if m.id in pair_map)
        all_msg_by_id = {m.id: m for m in messages}

        if paired_count >= config.pair_min_ratio * len(target_msgs) and paired_count > 0:
            weighted_pr_sum = 0.0
            total_paired = 0

            for c_val, c_msg_ids in clusters.items():
                c_partners = [pair_map[m_id] for m_id in c_msg_ids if m_id in pair_map]
                if not c_partners:
                    continue
                if len(c_partners) <= 1:
                    # Singletons provide NO evidence of remote coupling
                    c_pr = 0.10
                else:
                    # Measure intra-type similarity of response messages
                    pair_sims = []
                    sub_sample = c_partners[:5]
                    for i_p in range(len(sub_sample)):
                        for j_p in range(i_p + 1, len(sub_sample)):
                            r1 = all_msg_by_id.get(sub_sample[i_p])
                            r2 = all_msg_by_id.get(sub_sample[j_p])
                            if r1 and r2:
                                pair_sims.append(compute_pairwise_similarity(r1, r2, boundary_b))
                    c_pr = float(sum(pair_sims) / len(pair_sims)) if pair_sims else 0.10

                weighted_pr_sum += (len(c_partners) / paired_count) * c_pr
                total_paired += len(c_partners)

            raw_p_r = weighted_pr_sum if total_paired > 0 else 0.50
        else:
            raw_p_r = 0.50  # Neutral if one-way traffic or missing pairs

        # 3. Structure Consistency Constraint p_s
        # Measure length variance within each cluster (singletons penalized)
        weighted_ps_sum = 0.0
        msg_len_map = {m.id: len(m.data) for m in target_msgs}

        for c_val, c_msg_ids in clusters.items():
            c_lens = [msg_len_map[m_id] for m_id in c_msg_ids]
            if len(c_lens) <= 1:
                c_ps = 0.10  # Singletons provide no evidence of length coherence
            else:
                sorted_l = sorted(c_lens)
                n_l = len(sorted_l)
                median_l = float(
                    sorted_l[n_l // 2]
                    if n_l % 2 == 1
                    else (sorted_l[n_l // 2 - 1] + sorted_l[n_l // 2]) / 2.0
                )
                max_l = float(max(c_lens))
                if max_l > 0:
                    gap_proxy = float(sum(abs(l - median_l) for l in c_lens) / len(c_lens)) / max_l
                    c_ps = max(0.0, 1.0 - gap_proxy)
                else:
                    c_ps = 1.0
            weighted_ps_sum += (len(c_msg_ids) / len(target_msgs)) * c_ps

        raw_p_s = weighted_ps_sum

        # 4. Dimension Constraint p_d
        unique_vals = set(clusters.keys()) - {None}
        r_distinct = len(unique_vals) / max(len(target_msgs), 1)
        single_item_clusters = sum(1 for c_msgs in clusters.values() if len(c_msgs) == 1)
        r_single = single_item_clusters / max(len(clusters), 1)

        if r_distinct <= 0.5 and r_single < 0.5:
            p_d = 0.95
        else:
            p_d = 0.01  # Hard penalty for high-cardinality noise
            raw_p_m = min(raw_p_m, 0.20)
            raw_p_r = min(raw_p_r, 0.20)
            raw_p_s = min(raw_p_s, 0.20)

        raw_candidates_data.append(
            {
                "candidate": cand,
                "raw_m": raw_p_m,
                "raw_r": raw_p_r,
                "raw_s": raw_p_s,
                "p_d": p_d,
                "clusters": clusters,
            }
        )

    # R-10: Stage 1 posterior is each candidate's prior (Eq. 14).
    # Normalization across candidates is NOT the default — off by default.
    if config.stage1_normalize:
        low_norm, high_norm = config.norm_range

        def normalize(vals: List[float]) -> List[float]:
            min_v = min(vals) if vals else 0.0
            max_v = max(vals) if vals else 1.0
            if max_v > min_v:
                return [low_norm + ((v - min_v) / (max_v - min_v)) * (high_norm - low_norm) for v in vals]
            return [0.50 for _ in vals]

        norm_m = normalize([d["raw_m"] for d in raw_candidates_data])
        norm_r = normalize([d["raw_r"] for d in raw_candidates_data])
        norm_s = normalize([d["raw_s"] for d in raw_candidates_data])
    else:
        norm_m = [d["raw_m"] for d in raw_candidates_data]
        norm_r = [d["raw_r"] for d in raw_candidates_data]
        norm_s = [d["raw_s"] for d in raw_candidates_data]

    scored: List[ScoredCandidate] = []
    # R-11: p_arrow and p_back are NetPlier-originated constants, documented in DECISIONS (D-09)
    p_arrow = {"sim": 0.8, "coupling": 0.9, "struct": 0.9, "dim": 0.9}
    p_back = {"sim": 0.8, "coupling": 0.8, "struct": 0.8, "dim": 0.7}

    for idx, d in enumerate(raw_candidates_data):
        cand = d["candidate"]
        p_m = norm_m[idx]
        p_r = norm_r[idx]
        p_s = norm_s[idx]
        p_d = d["p_d"]

        p_obs = {
            "sim": p_m,
            "coupling": p_r,
            "struct": p_s,
            "dim": p_d,
        }

        # R-12: pass prob_clip from config (default None = no clamp, only numeric guard)
        p_f = compute_star_posterior(p_obs, p_arrow, p_back, prob_clip=config.prob_clip)

        scored.append(
            ScoredCandidate(
                candidate=cand, p_m=p_m, p_r=p_r, p_s=p_s, p_d=p_d, p_f=p_f, clusters=d["clusters"]
            )
        )

    # Rank by p_f descending
    scored.sort(key=lambda s: s.p_f, reverse=True)
    scored = [replace(s, rank=i) for i, s in enumerate(scored, 1)]

    top_k = [s.candidate for s in scored[: config.stage1_top_k]]

    return Stage1Result(
        ranking=scored,
        top_k=top_k,
        details={
            "scoring": "legacy",
            "total_evaluated": len(scored),
            "direction": direction,
            "raw": {r["candidate"].key(): (r["raw_m"], r["raw_r"], r["raw_s"]) for r in raw_candidates_data},
        },
    )


def _align(payloads: List[bytes]) -> list[list[int]]:
    """Small center-star MSA control. Anchor all rows to the same longest message."""
    anchor = max(payloads, key=len)
    widths = [0] * (len(anchor) + 1)
    rows = []
    for data in payloads:
        row = [-1] * len(anchor)
        insertions = {}
        for op, i, j, a, b in difflib.SequenceMatcher(None, anchor, data, autojunk=False).get_opcodes():
            take = min(j - i, b - a)
            row[i : i + take] = data[a : a + take]
            if b - a > take:
                insertions[j] = data[a + take : b]
                widths[j] = max(widths[j], b - a - take)
        rows.append((row, insertions))
    aligned = []
    for row, insertions in rows:
        result = []
        for i, n in enumerate(widths):
            part = insertions.get(i, b"")
            result.extend(part)
            result.extend([-1] * (n - len(part)))
            if i < len(row):
                result.append(row[i])
        aligned.append(result)
    return aligned


def _similarities(rows: List[Message], boundary: int, config: Config) -> list:
    rng = random.Random(config.seed)
    sample = rng.sample(rows, config.sim_sample_size) if len(rows) > config.sim_sample_size else rows
    if config.struct_mode == "alignment":
        aligned = _align([m.data for m in sample])
    pairs = list(combinations(range(len(sample)), 2))
    if len(pairs) > config.sim_sample_pairs:
        pairs = rng.sample(pairs, config.sim_sample_pairs)
    scores = []
    for i, j in pairs:
        a, b = sample[i], sample[j]
        if config.struct_mode == "alignment":
            equal = sum(x == y and x != -1 for x, y in zip(aligned[i], aligned[j]))
            value = equal / max(1, len(a.data) + len(b.data))
        else:
            value = compute_pairwise_similarity(a, b, boundary)
        scores.append((a.id, b.id, value))
    return scores


def _similarity(inner: list, outer: list) -> Optional[float]:
    if not inner or not outer:
        return None
    inner.sort()
    outer.sort()
    # Strict false matches (> t) and false nonmatches (< t) as in N.
    errors = [
        (1 - bisect_right(outer, t) / len(outer), bisect_left(inner, t) / len(inner))
        for t in sorted(set(inner + outer))
    ]
    a, b = min(errors, key=lambda pair: abs(pair[0] - pair[1]))
    return 1 - (a + b) / 2


def _structure(data: List[bytes], mode: str) -> Optional[float]:
    if len(data) < 2:
        return None
    sizes = [len(d) for d in data]
    if mode == "alignment":
        width = len(_align(data)[0])
        return sum(sizes) / max(1, len(sizes) * width)
    center = median(sizes)
    return 1 - sum(abs(n - center) for n in sizes) / max(1, len(sizes) * max(sizes))


def _coupling(groups: dict, partners: dict, opposite: dict) -> dict:
    # Each row of the contingency table uses the entire source cluster as denominator.
    result = {}
    for value, ids in groups.items():
        counts = Counter(
            opposite[partners[i]] for i in ids if i in partners and opposite.get(partners[i]) is not None
        )
        result[value] = max(counts.values()) / len(ids) if counts else None
    return result


def _average(values: dict, groups: dict) -> float:
    known = [(v, len(groups[k])) for k, v in values.items() if v is not None]
    return sum(v * n for v, n in known) / sum(n for _, n in known) if known else 0.5


def evaluate_stage1(
    messages: List[Message],
    candidates: List[Candidate],
    boundary_b: int,
    config: Config,
    pairs: Optional[List[Pair]] = None,
    direction: str = "c2s",
    shared: Optional[dict] = None,
    *,
    posterior_fn: Callable = compute_star_posterior,
) -> Stage1Result:
    """Score the selected pool with the aggregate or audit model."""
    if config.method == "legacy":
        return _legacy_stage1(messages, candidates, boundary_b, config, pairs, direction)
    rows = [m for m in messages if direction == "both" or m.direction == direction]
    if not rows or not candidates:
        return Stage1Result([], [])
    if shared is None:
        shared = {}
    if "values" not in shared:
        shared["values"] = [{m.id: c.extract(m) for m in messages} for c in candidates]
    values = shared["values"]
    lookup = {m.id: m for m in rows}
    by_id = {m.id: m for m in messages}
    pairs = [
        p
        for p in (pairs or [])
        if p.req_id in by_id
        and p.resp_id in by_id
        and by_id[p.req_id].direction == "c2s"
        and by_id[p.resp_id].direction == "s2c"
        and by_id[p.req_id].session_id == by_id[p.resp_id].session_id == p.session_id
    ]
    partners = (
        {p.req_id: p.resp_id for p in pairs} if direction == "c2s" else {p.resp_id: p.req_id for p in pairs}
    )
    partners = {i: j for i, j in partners.items() if i in lookup}
    use_pairs = bool(partners) and len(partners) >= config.pair_min_ratio * len(rows)
    similarities = _similarities(rows, boundary_b, config)
    observations, coupling, summaries = {}, [], {}
    aggregate = config.method == "improved"
    r_min, r_max = 1.0, 0.0
    for idx, (cand, vals) in enumerate(zip(candidates, values)):
        groups = defaultdict(list)
        for msg in rows:
            groups[vals[msg.id]].append(msg.id)
        sizes = [len(ids) for k, ids in groups.items() if k is not None]
        distinct = len(sizes)
        valid_n = sum(sizes)
        entropy = None
        if distinct > 1:
            entropy = -sum(n / valid_n * math.log2(n / valid_n) for n in sizes) / math.log2(distinct)
        capacity = len(rows)
        if aggregate and config.dimension_capacity and 8 * cand.length < capacity.bit_length():
            capacity = 1 << (8 * cand.length)
        reasons = []
        if distinct / capacity >= 0.5:
            reasons.append("capacity" if capacity < len(rows) else "distinct")
        if sum(len(ids) == 1 for ids in groups.values()) / len(groups) >= 0.5:
            reasons.append("singletons")
        if aggregate and entropy is not None and entropy < config.min_cluster_entropy:
            reasons.append("entropy")
        dim = 0.1 if reasons else 0.95
        inner, outer = defaultdict(list), defaultdict(list)
        for a, b, score in similarities:
            x, y = vals[a], vals[b]
            if x == y:
                inner[x].append(score)
            else:
                outer[x].append(score)
                outer[y].append(score)
        ms = {k: _similarity(inner[k], outer[k]) for k in groups}
        ss = {k: _structure([lookup[i].data for i in ids], config.struct_mode) for k, ids in groups.items()}
        rs = dict.fromkeys(groups)
        partner = None
        if use_pairs:
            scores = []
            for other in values:
                remote = _coupling(groups, partners, other)
                scores.append(_average(remote, groups))
                for v in remote.values():
                    if v is not None:
                        r_min, r_max = min(r_min, v), max(r_max, v)
            partner = max(range(len(scores)), key=lambda j: (scores[j], j == idx))
            rs = _coupling(groups, partners, values[partner])
            coupling.append(scores)
        observations[cand.key()] = (groups, ms, rs, ss, dim, partner)
        measured = sum(len(groups[k]) for k, value in ms.items() if k is not None and value is not None)
        summaries[cand.key()] = {
            "partner": partner, "m": ms, "r": rs, "s": ss,
            "dimension": {"r_distinct": distinct / capacity, "entropy": entropy, "reasons": reasons},
            "m_coverage": measured / valid_n if valid_n else None,
        }
    limits = []
    for col in (1, 2, 3):
        observed = [v for obs in observations.values() for v in obs[col].values() if v is not None]
        limits.append((min(observed), max(observed)) if observed else (0, 0))
    if use_pairs:
        limits[1] = r_min, r_max

    def evidence(v: float, col: int, dimension: float) -> float:
        if config.stage1_normalize:
            lo, hi = limits[col]
            low, high = config.norm_range
            v = low + (v - lo) * (high - low) / (hi - lo) if hi > lo else 0.5
        # A failed dimension check limits each observation before averaging.
        return min(v, 0.20) if aggregate and dimension == 0.1 else v

    ranked, raw, paired_priors = [], {}, []
    for cand in candidates:
        groups, ms, rs, ss, dim, partner = observations[cand.key()]
        obs, fwd, back = {"d": dim}, {"d": 0.9}, {"d": 0.7}
        priors = []
        raw[cand.key()] = tuple(_average(x, groups) for x in (ms, rs, ss))
        for col, measures in enumerate((ms, rs, ss)):
            normalized = {
                k: evidence(v, col, dim) for k, v in measures.items() if v is not None and k is not None
            }
            # Neutral weight for missing M only when at least one group has a measurement.
            if aggregate and col == 0 and config.similarity_coverage and normalized:
                normalized.update({k: 0.5 for k, v in measures.items() if k is not None and v is None})
            priors.append(_average(normalized, groups))
            if col == 1:
                continue
            if aggregate:
                # One factor per constraint prevents large numbers of tiny clusters
                # from multiplying evidence. Missing observations contribute no factor.
                if normalized:
                    obs[col], fwd[col], back[col] = priors[-1], 0.8 if col == 0 else 0.9, 0.8
                continue
            for k, v in normalized.items():
                key = (col, k)
                obs[key], fwd[key], back[key] = (
                    v,
                    0.8 if col == 0 else 0.9,
                    0.6 + 0.2 * len(groups[k]) / len(rows),
                )
        if use_pairs:
            # Only R changes with the opposite field. Keep one posterior per field pair.
            if aggregate:
                fwd[1], back[1] = 0.9, 0.8
            else:
                for k in groups:
                    if k is not None:
                        fwd[1, k], back[1, k] = 0.9, 0.6 + 0.2 * len(groups[k]) / len(rows)
            scores = []
            for other in values:
                remote = _coupling(groups, partners, other)
                known = {k: evidence(v, 1, dim) for k, v in remote.items() if k is not None and v is not None}
                if aggregate:
                    r_obs = {1: _average(known, groups)} if known else {}
                else:
                    r_obs = {(1, k): v for k, v in known.items()}
                scores.append(posterior_fn({**obs, **r_obs}, fwd, back, config.prob_clip))
            paired_priors.append(scores)
            pf = scores[partner]
        else:
            pf = posterior_fn(obs, fwd, back, config.prob_clip)
        ranked.append(ScoredCandidate(cand, *priors, dim, pf, clusters=dict(groups)))
    ranked.sort(key=lambda r: -r.p_f)
    ranked = [replace(s, rank=i) for i, s in enumerate(ranked, 1)]
    shortlist = []
    partitions = {}
    for item in ranked:
        if aggregate and config.unique_partitions:
            partition = frozenset(frozenset(ids) for ids in item.clusters.values())
            first = partitions.setdefault(partition, item.rank)
            if first != item.rank:
                summaries[item.candidate.key()]["equivalent_rank"] = first
                continue
        shortlist.append(item.candidate)
    return Stage1Result(
        ranked,
        shortlist[: config.stage1_top_k],
        {
            "scoring": "size_weighted" if aggregate else "per_cluster",
            "raw": raw,
            "observations": summaries,
            "coupling": coupling,
            "paired_priors": paired_priors,
            "valid_pairs": len(partners),
            "denominator": "all cluster members",
            "similarity": "aligned" if config.struct_mode == "alignment" else "FOR + 64-byte NFOR",
            "structure": config.struct_mode,
            "sample_pairs": len(similarities),
        },
    )

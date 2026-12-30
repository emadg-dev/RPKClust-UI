"""Small, JSON-safe stage reports for the streaming dashboard."""

from __future__ import annotations

from collections import Counter
import json
from typing import Any, Optional

from rpkclust.model import Candidate
from rpkclust.trace import _jsonify


def _field(c: Candidate) -> dict:
    return {"Region": c.region, "Offset": c.offset, "Bytes": c.length,
            "Type": c.tlv_type.hex() if c.tlv_type else c.kind}


def _snapshot(stage: str, result: Any) -> tuple[dict, list[dict]]:
    if stage == "load":
        trace, meta = result
        directions = Counter(m.direction for m in trace.messages)
        return {
            "Parsed": meta["n_raw"], "Analyzed": len(trace.messages),
            "Dropped": meta["dropped_by_cleaning"], "Pairs": len(trace.pairs),
            "C2S": directions["c2s"], "S2C": directions["s2c"],
            "Labeled": sum(m.label is not None for m in trace.messages),
            "Sessions": len({m.session_id for m in trace.messages if m.session_id >= 0}),
            "Requested": meta["requested"], "Available": meta["available"], "Shortfall": meta["shortfall"],
            "Unknown direction": directions["unk"], "Real endpoint pairs": meta["real_pairs"],
        }, [{"ID": m.id, "Direction": m.direction, "Bytes": len(m.data),
             "Session": m.session_id if m.session_id >= 0 else None, "Label": m.label,
             "Source": ",".join(map(str,m.source_ids)), "Unit": m.unit} for m in trace.messages]
    if stage in ("boundary", "tagging"):
        hits = result.hits if stage == "boundary" else result
        facts = {"Detector hits": len(hits), "Distinct rules": len({h.rule for h in hits})}
        if stage == "boundary":
            facts.update({"Boundary": result.B, "Shortest message": result.min_len})
        return facts, [{"Rule": h.rule, "Offset": h.offset, "Bytes": h.length,
                        "Evidence": h.info} for h in hits]
    if stage == "candidates":
        pool, diag = result
        return {"Candidates": len(pool), "Before limit": diag["before_limit"],
                "Removed by limit": len(diag["removed_by_limit"]), **Counter(c.region for c in pool)}, [
            _field(c) for c in pool
        ]
    if stage == "stage1":
        observations = result.details.get("observations", {})
        rows = []
        for c in result.ranking:
            obs = observations.get(c.candidate.key(), {})
            dim = obs.get("dimension", {})
            rows.append({"Rank": c.rank, **_field(c.candidate), "P(m)": c.p_m, "P(r)": c.p_r,
                         "P(s)": c.p_s, "P(d)": c.p_d, "P(f)": c.p_f,
                         "D penalty": ", ".join(dim.get("reasons", [])) or None,
                         "Entropy": dim.get("entropy"), "M coverage": obs.get("m_coverage"),
                         "Equivalent rank": obs.get("equivalent_rank")})
        return {"Ranked": len(result.ranking), "Shortlisted": len(result.top_k)}, rows
    if stage == "stage2":
        if result is None:
            return {"Ranked": 0, "Keyword": "No evidence"}, []
        facts = {"Ranked": len(result.ranking)}
        if result.ranking:
            facts.update({"Winning offset": result.candidate.offset,
                          "Bytes": result.candidate.length, "Posterior": result.posterior})
            if result.repair.get("changed"):
                facts["Recovery"] = "mask" if result.candidate.mask else result.repair["reason"]
                if result.candidate.mask:
                    facts["Mask"] = hex(result.candidate.mask)
        return facts, [
            {"Rank": i, **_field(row["candidate"]), "P(bit)": row["p_bit"],
             "Weighted bit": row["effective_bit"], "P(offset)": row["p_offset"], "Posterior": row["posterior"]}
            for i, row in enumerate(result.ranking, 1)
        ]
    if stage == "cluster":
        counts = Counter(result.values())
        return {"Clusters": len(counts), "Assigned": len(result)}, [
            {"Cluster": key, "Messages": size} for key, size in counts.most_common()
        ]
    if stage == "metrics":
        h, c, v = result
        return {"Homogeneity": h, "Completeness": c, "V-measure": v}, []
    if stage == "overview":
        return {"Consistent": result["consistency"]["ok"], "Diagnostics": len(result["health"])}, [
            {"Stage": item["stage"], "Level": item["severity"], "Finding": item["text"]}
            for item in result["health"]
        ]
    return {}, []


def emit_stage(stage: str, direction: Optional[str] = None,
               ms: Optional[float] = None, result: Any = None) -> None:
    """Flush stage starts immediately and include measured outputs on completion."""
    event: dict = {"stage": stage, "direction": direction}
    if ms is not None:
        facts, rows = _snapshot(stage, result)
        event.update({"ms": round(ms, 3), "facts": facts, "rows": rows})
    print(json.dumps(_jsonify(event), allow_nan=False), flush=True)

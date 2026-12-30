"""One-factor controls on the same development prefixes as bench_table.py --compare."""

from __future__ import annotations

import csv
from dataclasses import replace
from typing import Iterator, Optional

from rpkclust.cluster import cluster_messages
from rpkclust.config import Config
from rpkclust.constraints.posterior import compute_star_posterior
from rpkclust.constraints.stage1 import evaluate_stage1
from rpkclust.constraints.stage2 import evaluate_stage2, rank_pairs
from rpkclust.eval.ground_truth import match_field, prepare_file
from rpkclust.metrics import evaluate_clusters_against_messages
from rpkclust.pipeline import run_pipeline


def controls(path: str, protocol: str) -> Iterator[dict]:
    """Freeze input, pairing and truth. Change one decision at a time."""
    cfg = Config(method="paper")
    trace, meta = prepare_file(path, protocol, cfg, 16)
    rows = trace.messages
    base = run_pipeline(trace, cfg, capture=True)
    for case in (
        "audit",
        "legacy_pool",
        "omit_M",
        "omit_R",
        "omit_S",
        "omit_D",
        "fail_001",
        "cap_020",
        "little_endian",
        "m_equals_msb",
    ):
        pool = run_pipeline(trace, replace(cfg, method="legacy")) if case == "legacy_pool" else base
        opts = cfg
        if case == "little_endian":
            opts = replace(cfg, bituse_endian="little")
        elif case == "m_equals_msb":
            opts = replace(cfg, dmax_mode=case)

        def score(obs: dict, fwd: dict, back: dict, clip: Optional[tuple]) -> float:
            # Tuple keys address individual cluster factors. D is the only scalar key.
            if case.startswith("omit_"):
                remove = case[-1]
                obs = {k: v for k, v in obs.items() if ("D" if k == "d" else "MRS"[k[0]]) != remove}
            elif obs["d"] == 0.1:
                if case == "fail_001":
                    obs = dict(obs, d=0.01)
                elif case == "cap_020":
                    obs = {k: min(v, 0.2) if k != "d" else v for k, v in obs.items()}
            return compute_star_posterior(obs, fwd, back, clip)

        shared = {}
        stages = {
            d: evaluate_stage1(
                rows, pool.candidates, pool.boundary.B, opts, trace.pairs, d, shared, posterior_fn=score
            )
            for d in base.trace.stage1
        }
        keys = {}
        if "both" not in stages:
            keys, _ = rank_pairs(rows, stages, pool.candidates, opts)
        if not keys:
            keys = {d: evaluate_stage2(rows, s, opts, d) for d, s in stages.items()}
        clusters = cluster_messages(rows, keys, opts.cluster_label_mode)
        if case == "audit":
            assert keys == base.keywords and clusters == base.clusters
        for direction, stage in stages.items():
            kw = keys[direction]
            spec = meta["true_keyword"]
            rank = next(
                (
                    s.rank
                    for s in stage.ranking
                    if match_field(spec, s.candidate.offset, s.candidate.length) == "exact"
                ),
                None,
            )
            yield dict(
                file=path,
                code=meta["commit"],
                dirty=meta["dirty"],
                sha256=meta["sha256"],
                id_hash=meta["id_hash"],
                evaluated=meta["evaluated"],
                case=case,
                direction=direction,
                B=pool.boundary.B,
                candidates=len(pool.candidates),
                exact_stage1_rank=rank,
                winner=f"{kw.candidate.offset}/{kw.candidate.length}" if kw else None,
                match=match_field(spec, kw.candidate.offset, kw.candidate.length) if kw else None,
                v_measure=evaluate_clusters_against_messages(rows, clusters)[2],
            )


if __name__ == "__main__":
    with open("bench_factors.csv", "w", encoding="utf-8", newline="") as stream:
        writer = None
        for path, protocol in (
            ("data/netplier/modbus_100.pcap", "modbus"),
            ("data/netplier/dnp3_100.pcap", "dnp3"),
            ("data/binaryinferno/100/bgp.txt.input", "bgp"),
        ):
            for row in controls(path, protocol):
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)

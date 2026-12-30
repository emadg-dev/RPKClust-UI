"""
Command-line interface for RPKClust.
Provides run, eval, and bench commands.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import json
import csv
from rpkclust.config import Config
from rpkclust.eval.ground_truth import PROTOCOL_TRUE_KEYWORDS, prepare_file, run_benchmark_on_pcap
from rpkclust.eval.fields import evaluated_labels, field_counts
from rpkclust.pipeline import run_pipeline
from rpkclust.metrics import evaluate_clusters_against_messages

def main() -> None:
    """Run a local analysis or benchmark on the dashboard preparation path."""
    parser = argparse.ArgumentParser(description="RPKClust: Region-Partitioned Keywords Inference for Binary Protocol Reverse")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # 1. run command
    run_parser = subparsers.add_parser("run", help="Run RPKClust on a trace or DLI packet export")
    run_parser.add_argument("input", help="Path to PCAP, hex, CSV or DLI packet data")
    run_parser.add_argument("--out", default="out", help="Output directory for JSON artifacts")
    run_parser.add_argument("--explain", action="store_true", help="Print detailed diagnostic tables")

    # 2. eval command
    eval_parser = subparsers.add_parser("eval", help="Evaluate clustering on dataset with ground truth")
    eval_parser.add_argument("input", help="Path to input trace")
    eval_parser.add_argument("--truth", required=True, help="Path to ground truth labels CSV (index,label)")

    # 3. bench command
    bench_parser = subparsers.add_parser("bench", help="Run benchmark across datasets")
    bench_parser.add_argument("dataset_dir", help="Directory containing dataset files")
    bench_parser.add_argument("--sizes", nargs="+", type=int, default=[100, 500, 1000], help="Subset sizes")
    bench_parser.add_argument("--out-csv", default="benchmark_results.csv", help="Output CSV path")

    for command in (run_parser, eval_parser, bench_parser):
        command.add_argument("--protocol", choices=sorted(PROTOCOL_TRUE_KEYWORDS), default="")
        command.add_argument("--config", help="Path to custom JSON configuration file")
    for command in (run_parser, eval_parser):
        command.add_argument("--limit", type=int)
        command.add_argument("--dli-preset", help="Built-in DLI preset ID or path to a preset JSON file")
        command.add_argument("--dli-variant", help="Standards Library frame variant ID")
        command.add_argument("--dli-field", help="DLI field name used only for evaluation")
        command.add_argument("--packet-bits", type=int, nargs="+", help="DLI wire length or per-packet lengths")
    args = parser.parse_args()

    try:
        cfg = Config.from_json(Path(args.config).read_text(encoding="utf-8-sig")) if args.config else Config()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.command == "bench":
        with open(args.out_csv, "w", encoding="utf-8", newline="") as stream:
            columns = ["file","protocol","requested","available","consumed","evaluated","shortfall",
                       "sha256","id_hash","boundary_B","homogeneity","completeness","v_measure","timing_sec",
                       "truth_version","reference_validation","message_unit","modbus_label","hartip_label",
                       "field_matches","reference_warnings"]
            writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            seen = set()
            for f in sorted(Path(args.dataset_dir).iterdir()):
                if f.suffix.lower() not in (".pcap",".pcapng",".cap",".csv",".hex",".input",".txt"):
                    continue
                stem = f.name.split(".")[0].lower().replace("hart_ip", "hartip")
                proto = args.protocol or stem.split("_")[0]
                if proto not in PROTOCOL_TRUE_KEYWORDS:
                    proto = ""
                for size in args.sizes:
                    row = run_benchmark_on_pcap(str(f), proto, config=cfg, max_messages=size)
                    key = (row["sha256"], size)
                    if key not in seen:
                        writer.writerow({**row, **row["settings"], "field_matches": json.dumps(row["field_matches"]),
                                         "reference_warnings": json.dumps(row["reference_warnings"])})
                        seen.add(key)
        return
    dli = None
    try:
        if args.dli_preset or args.dli_field or args.dli_variant or args.packet_bits:
            preset = args.dli_preset
            if preset and preset.lower().endswith(".json"):
                preset = json.loads(Path(preset).read_text(encoding="utf-8-sig"))
                if not isinstance(preset, dict):
                    raise ValueError("Expected a DLI preset JSON object.")
            dli = dict(preset=preset, label=args.dli_field or "", lengths=args.packet_bits or [])
            if args.dli_variant:
                dli["variant"] = args.dli_variant
        trace, meta = prepare_file(args.input, args.protocol, cfg, args.limit, dli=dli)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if args.command == "run":
        print(f"[*] Loaded {len(trace.messages)} messages, {len(trace.pairs)} request-response pairs.")
        result = run_pipeline(trace, cfg, output_dir=args.out)

        print(f"[+] FOR-NFOR Boundary B: {result.boundary.B} (min message length: {result.boundary.min_len})")
        print(f"[+] Semantic detector hits: {len(result.boundary.hits)}")
        print(f"[+] Generated keyword candidates: {len(result.candidates)}")

        for d_name, kw in result.keywords.items():
            if kw and kw.candidate:
                c = kw.candidate
                type_info = f" (Type: 0x{c.tlv_type.hex()})" if c.tlv_type else ""
                if c.mask is not None:
                    type_info += f" mask=0x{c.mask:02x}"
                if c.required_header:
                    type_info += f" header={c.required_header.hex()}"
                score = (f"Posterior P(K=1)={kw.posterior:.4f}" if kw.posterior is not None
                         else f"Repaired ({'mask' if c.mask else kw.repair['reason']})")
                print(f"[+] Keyword [{d_name}]: {c.region} offset={c.offset}, len={c.length}{type_info} | {score}")
                if kw.posterior is not None:
                    print(f"    p_f={kw.p_f:.4f}, p_bit={kw.p_bit:.4f}, p_offset={kw.p_offset:.4f}")
                else:
                    before = kw.repair["before"]
                    print(f"    Original ranking selected offset={before['offset']}, len={before['length']}")

        records = evaluated_labels(trace, result.keywords)
        Path(args.out, "manifest.json").write_text(json.dumps({**meta, **trace.audit,
            "labels": records, "field_matches": field_counts(records),
            "timing":result.diagnostics["timing"]}, indent=2), encoding="utf-8")
        num_clusters = len(set(result.clusters.values()))
        print(f"[+] Clustered into {num_clusters} message clusters.")

        if result.diagnostics["metrics"]["v_measure"] is not None:
            m = result.diagnostics["metrics"]
            print(f"[+] Evaluation Metrics: Homogeneity={m['homogeneity']:.4f}, Completeness={m['completeness']:.4f}, V-measure={m['v_measure']:.4f}")

        if args.explain:
            print("\n" + "=" * 60)
            print("EXPLANATION & DIAGNOSTICS")
            print("=" * 60)
            print(f"Timing Breakdown: {result.diagnostics['timing']}")
            print("\nSemantic Hits:")
            for h in result.boundary.hits:
                print(f"  Offset {h.offset:3d} | Len {h.length:2d} | Rule: {h.rule:12s} | Info: {h.info}")

            print("\nCandidate Ranking:")
            for d_name, kw in result.keywords.items():
                if kw:
                    print(f"\n--- Direction: {d_name} ---")
                    for idx, item in enumerate(kw.ranking):
                        c = item["candidate"]
                        print(f"  #{idx + 1:2d} Offset: {c.offset:3d} Len: {c.length:2d} Region: {c.region:4s} | Post: {item['posterior']:.4f} | p_f: {item['p_f']:.4f} | p_bit: {item['p_bit']:.4f} | p_off: {item['p_offset']:.4f}")
            print("=" * 60)

    elif args.command == "eval":
        # Load truth labels
        truth_map = {}
        with open(args.truth, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            for row in reader:
                if len(row) >= 2 and row[1].strip():
                    try:
                        truth_map[int(row[0])] = row[1].strip()
                    except ValueError:
                        pass

        result = run_pipeline(trace, cfg)
        labeled = [replace(m, label=truth_map[m.id]) for m in trace.messages if m.id in truth_map]
        if not labeled:
            print("No matching labels. H, C and V unavailable.")
            return
        h, c, v = evaluate_clusters_against_messages(labeled, result.clusters)
        print(f"Evaluation over {len(labeled)} of {len(trace.messages)} messages")
        print(f"Homogeneity:  {h:.4f}")
        print(f"Completeness: {c:.4f}")
        print(f"V-measure:    {v:.4f}")

if __name__ == "__main__":
    main()

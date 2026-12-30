"""
API runner for web frontend integration.
Takes input trace or dataset name and returns complete JSON serialization.
"""

from __future__ import annotations

import sys
import csv
import json
import os
import time
from typing import List, Dict
from rpkclust.config import Config
from rpkclust.io.uploads import load_upload
from rpkclust.io.dli_presets import describe_preset, preset_catalog
from rpkclust.model import Trace
from rpkclust.live import emit_stage
from rpkclust.pipeline import run_pipeline
from rpkclust.eval.fields import evaluated_labels, message_reference
from rpkclust.eval.ground_truth import (
    prepare_file,
    prepare,
    benchmark_result,
    PROTOCOL_TRUE_KEYWORDS,
)
from rpkclust.catalog import SOURCES, get_catalog, resolve_dataset
from rpkclust.trace import (
    build_overview,
    build_message_trace,
    build_rule_stats,
    keyword_ranges,
    capture_cache_key,
    load_cached_capture,
    save_cached_capture,
)


def _format_pipeline_output(
    pipeline_res, sample_msgs, benchmark_res=None, source_meta=None, pairs=None
) -> dict:
    out = {
        "status": "ok",
        "source_meta": source_meta,
        "benchmark": benchmark_res,
        "pairs": [{"req_id": p.req_id, "resp_id": p.resp_id, "dt": round(p.dt, 6)} for p in (pairs or [])],
        "boundary": {
            "B": pipeline_res.boundary.B,
            "min_len": pipeline_res.boundary.min_len,
            "hits": [
                {"rule": h.rule, "offset": h.offset, "length": h.length, "info": h.info}
                for h in pipeline_res.boundary.hits
            ],
        },
        "candidates": [
            {
                "region": c.region,
                "offset": c.offset,
                "length": c.length,
                "kind": c.kind,
                "type": c.tlv_type.hex() if c.tlv_type else None,
                "t_len": c.t_len,
                "l_len": c.l_len,
                "endian": c.endian,
            }
            for c in pipeline_res.candidates
        ],
        "keywords": {
            d: None
            if kw is None
            else {
                "offset": kw.candidate.offset if kw and kw.candidate else None,
                "length": kw.candidate.length if kw and kw.candidate else None,
                "region": kw.candidate.region if kw and kw.candidate else None,
                "posterior": kw.posterior if kw else 0.0,
                "p_bit": kw.p_bit if kw else 0.0,
                "p_offset": kw.p_offset if kw else 0.0,
                "p_f": kw.p_f if kw else 0.0,
                "ranking": [
                    {
                        "offset": r["candidate"].offset,
                        "length": r["candidate"].length,
                        "region": r["candidate"].region,
                        "posterior": r["posterior"],
                        "p_f": r["p_f"],
                        "p_m": r.get("p_m", 0.5),
                        "p_r": r.get("p_r", 0.5),
                        "p_s": r.get("p_s", 0.5),
                        "p_d": r.get("p_d", 0.5),
                        "p_bit": r["p_bit"], "effective_bit": r["effective_bit"],
                        "p_offset": r["p_offset"],
                        "q_k": r.get("bit_details", {}).get("q_k", []),
                        "p_k": r.get("bit_details", {}).get("p_k", []),
                        "msb": r.get("bit_details", {}).get("msb", -1),
                        "D": r.get("bit_details", {}).get("D", 0.0),
                        "D_max": r.get("bit_details", {}).get("D_max", 0.0),
                    }
                    for r in (kw.ranking if kw else [])
                ],
            }
            for d, kw in pipeline_res.keywords.items()
        },
        "diagnostics": pipeline_res.diagnostics,
        "sample_messages": sample_msgs,
    }
    return out


def _message_dicts(trace, pipeline_res) -> List[dict]:
    """Serialize every message in the trace with its cluster assignment."""
    pair_lookup = {}
    for p in trace.pairs:
        pair_lookup[p.req_id] = p.resp_id
        pair_lookup[p.resp_id] = p.req_id
    records = evaluated_labels(trace, pipeline_res.keywords)
    out = []
    for m in trace.messages:
        out.append(
            {
                "id": m.id,
                "direction": m.direction,
                "hex": m.data.hex(),
                "length": len(m.data),
                "cluster": pipeline_res.clusters.get(m.id, "unclassified"),
                "label": m.label,
                "session_id": m.session_id,
                "ts": round(m.ts, 6) if m.time_known else None,
                "source_ids": m.source_ids,
                "unit": m.unit,
                "direction_source": m.direction_source,
                "truth": records[m.id] if records else None,
                "paired_id": pair_lookup.get(m.id),
            }
        )
    return out


def _load_trace_input(input_spec: dict, config: Config) -> tuple[Trace, dict]:
    """Resolve the input once. File variant and post-cleaning limit are independent."""
    kind = input_spec.get("kind", "dataset")
    source_id = input_spec.get("source_id", "netplier") if kind == "dataset" else kind
    if kind == "dataset":
        dataset_id = input_spec.get("dataset_id", "modbus")
        d = resolve_dataset(source_id, dataset_id)
        if not d:
            raise FileNotFoundError(f"Dataset {source_id}/{dataset_id} not found")
        limit = input_spec.get("max_messages", d["packets"] if source_id == "binaryinferno" else 100)
        trace, meta = prepare_file(d["file"], d["protocol"], config, limit)
    elif kind in ("upload", "custom"):
        if kind == "custom":
            input_spec = dict(input_spec, format="hex")
        dataset_id = input_spec.get("format")
        limit = input_spec.get("max_messages", 100 if kind == "upload" else 1000)
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Select a message limit between 1 and 1000.")
        protocol = input_spec.get("protocol") or ""
        if protocol and protocol not in PROTOCOL_TRUE_KEYWORDS:
            raise ValueError("Unknown protocol for label extraction.")
        raw, data = load_upload(input_spec, config)
        trace, meta = prepare(raw, data, protocol, config, limit)
        meta["file"] = None
    else:
        raise ValueError("Unknown trace input.")
    if not trace.messages:
        raise ValueError("No usable messages. Check the format, TCP/UDP payloads and protocol filter.")
    return trace, dict(meta, source_id=source_id, dataset_id=dataset_id)


def _cmd_semantic_rules(data: dict, config: Config) -> dict:
    try:
        trace, meta = _load_trace_input(data.get("input", {}), config)
    except (FileNotFoundError, ValueError, csv.Error) as e:
        return {"status": "error", "message": str(e)}
    if data.get("trace_id") != meta["trace_id"]:
        return {"status": "error", "message": "Dataset changed. Run analysis again before comparing rules."}
    return {"status": "ok", **build_rule_stats(trace, config)}


def _cmd_pipeline_trace(data: dict, config: Config) -> dict:
    input_spec = data.get("input", {})
    streaming = os.environ.get("RPK_STREAM") == "1"
    if streaming:
        emit_stage("load")
    t_load = time.perf_counter()
    try:
        trace, meta = _load_trace_input(input_spec, config)
    except (FileNotFoundError, ValueError, csv.Error) as e:
        return {"status": "error", "message": str(e)}
    meta["load_ms"] = round((time.perf_counter() - t_load) * 1000.0, 3)
    if streaming:
        emit_stage("load", ms=meta["load_ms"], result=(trace, meta))
    res = run_pipeline(trace, config, capture=True, stage_event=emit_stage if streaming else None)
    capture = res.trace
    if data.get("workspace") and capture.errors:
        stage, problem = next(iter(capture.errors.items()))
        return {"status": "error", "message": f"{stage} failed. {problem.splitlines()[-1]}"}
    if streaming:
        emit_stage("overview")
    checking = time.perf_counter()
    overview = build_overview(capture, meta, config)
    overview["meta"].update(meta)
    if res.boundary:
        report = benchmark_result(trace, meta, res)
        overview["metrics"]["per_direction"] = report["per_direction"]
        overview["metrics"]["field_matches"] = report["field_matches"]
        for direction, key in report["inferred_keywords"].items():
            rows = overview["stage2"][direction]["rows"]
            if rows:
                rows[0].update(match=key["match"], is_true=key["match"] == "exact")
    overview["metrics"]["coverage"] = meta["coverage"]
    if data.get("workspace"):
        overview["messages"] = _message_dicts(trace, res)
        for item, msg in zip(overview["messages"], trace.messages):
            keyword = res.keywords.get(msg.direction) or res.keywords.get("both")
            item["keyword_ranges"] = keyword_ranges(msg, keyword)
        for stage in overview["stages"]:
            stage.pop("summary", None)  # Already included under the stage ID.
    if streaming:
        emit_stage("overview", ms=(time.perf_counter() - checking) * 1000, result=overview)
    overview["status"] = "ok"
    return overview


def _cmd_message_trace(data: dict, config: Config) -> dict:
    input_spec = data.get("input", {})
    message_id = data.get("message_id", 0)
    t_load = time.perf_counter()
    try:
        trace, meta = _load_trace_input(input_spec, config)
    except (FileNotFoundError, ValueError, csv.Error) as e:
        return {"status": "error", "message": str(e)}
    meta["load_ms"] = round((time.perf_counter() - t_load) * 1000.0, 3)
    if data.get("trace_id", meta["trace_id"]) != meta["trace_id"]:
        return {"status": "error", "message": "Dataset changed. Run analysis again."}
    cache = input_spec.get("kind") not in ("upload", "custom") and not data.get("workspace")
    key = capture_cache_key(input_spec, config, meta) if cache else None
    capture = load_cached_capture(key) if key else None
    if capture is None:
        capture = run_pipeline(trace, config, capture=True).trace
        if key and not capture.errors:
            save_cached_capture(key, capture)
    if capture.errors:
        raise ValueError("Analysis failed in " + next(iter(capture.errors)))
    if type(message_id) is not int or not 0 <= message_id < len(trace.messages):
        raise ValueError("Invalid message ID")
    msg = trace.messages[message_id]
    kw = capture.stage2.get(msg.direction) or capture.stage2.get("both")
    record = message_reference(trace.audit["labels"][message_id], msg, kw)
    result = build_message_trace(capture, message_id, config, record if record["valid"] else None)
    result["message"]["truth"] = record
    result.update(
        status="ok",
        meta=meta,
        boundary_B=capture.boundary.B,
        v_measure=capture.metrics[2],
        inferred_keywords={
            d: {"offset": kw.candidate.offset, "length": kw.candidate.length}
            for d, kw in capture.stage2.items()
            if kw
        },
    )
    return result


def process_request(data: dict) -> dict:
    """Return user input errors as API errors for both CLI and dashboard callers."""
    try:
        return _process_request(data)
    except (ValueError, OSError, csv.Error) as exc:
        return {"status": "error", "message": str(exc)}


def _process_request(data: dict) -> dict:
    cmd = data.get("cmd", "run")
    options = data.get("config", {})
    if not isinstance(options, dict):
        raise ValueError("Expected a settings object")
    if data.get("workspace"):
        # JS serializes integral floats as ints. Keep the same fingerprint as
        # the Python defaults for semantically identical configurations.
        defaults = Config().to_dict()
        options = {
            k: v for k, v in options.items()
            if k in defaults and (
                k == "stage1_normalize" or v != defaults[k]
                or isinstance(v, bool) != isinstance(defaults[k], bool)
            )
        }
    config = Config.from_dict(options)

    if cmd == "dli_preset":
        return {"status": "ok", "preset": describe_preset(data.get("definition"))}

    if cmd in ("get_sources", "list_sources"):
        return {
            "status": "ok",
            "catalog": get_catalog(),
            "defaults": Config().to_dict(),
            "protocols": sorted(PROTOCOL_TRUE_KEYWORDS),
            "dli_presets": preset_catalog(),
        }

    elif cmd == "benchmark_all":
        source_id = data.get("source_id", "all")
        msg_count_filter = data.get("msg_count")
        results = []

        for src in get_catalog().values():
            if source_id not in ("all", src["id"]):
                continue
            for d in src["datasets"]:
                if not d["exists"] or (data.get("dataset_id") and d["id"] != data["dataset_id"]):
                    continue
                if src["id"] == "binaryinferno" and msg_count_filter and d["packets"] != msg_count_filter:
                    continue
                row = dict(
                    source_id=src["id"],
                    source_name=src["name"],
                    dataset_id=d["id"],
                    dataset_name=d["name"],
                    category=d["category"],
                    protocol=d["protocol"],
                    duplicate_of=d.get("duplicate_of"),
                )
                try:
                    spec = dict(source_id=src["id"], dataset_id=d["id"])
                    if "max_messages" in data:
                        spec["max_messages"] = data["max_messages"]
                    trace, meta = _load_trace_input(spec, config)
                    row.update(benchmark_result(trace, meta, run_pipeline(trace, config)))
                except (ValueError, OSError, csv.Error) as e:
                    row["error"] = str(e)
                results.append(row)
        return {"status": "ok", "benchmarks": results, "source_id": source_id}

    elif cmd in ("run_dataset", "run_custom", "cluster_messages", "scaling_benchmark"):
        spec = dict(
            data,
            kind="custom" if cmd == "run_custom" else "dataset",
            dataset_id=data.get("dataset_id", data.get("protocol", "modbus")),
        )
        if cmd == "scaling_benchmark":
            points = []
            for size in (100, 500, 1000):
                start = time.perf_counter()
                sub = dict(spec, max_messages=size)
                if data.get("source_id") == "binaryinferno" and not data.get("dataset_id"):
                    sub["dataset_id"] = f"{spec['dataset_id']}_{size}"
                trace, meta = _load_trace_input(sub, config)
                row = benchmark_result(trace, meta, run_pipeline(trace, config))
                points.append(dict(row, size=size, rpkclust_sec=time.perf_counter() - start))
            return dict(status="ok", protocol=meta["protocol"], dataset_id=spec["dataset_id"], points=points)
        if cmd == "run_dataset" and data.get("pcap_path"):
            if not any(d["file"] == data["pcap_path"] for src in SOURCES.values() for d in src["datasets"]):
                raise ValueError("Select a catalog file or upload a local trace.")
            trace, meta = prepare_file(
                data["pcap_path"], data.get("protocol", "modbus"), config, data.get("max_messages", 100)
            )
        else:
            trace, meta = _load_trace_input(spec, config)
        pipeline_res = run_pipeline(trace, config)
        msgs = _message_dicts(trace, pipeline_res)
        report = benchmark_result(trace, meta, pipeline_res)
        if cmd != "cluster_messages":
            return _format_pipeline_output(pipeline_res, msgs[:60], report, meta, trace.pairs)
        groups: Dict[str, Dict[str, object]] = {}
        for m in msgs:
            g = groups.setdefault(
                m["cluster"],
                {
                    "key": m["cluster"],
                    "size": 0,
                    "c2s": 0,
                    "s2c": 0,
                    "unk": 0,
                    "labels": {},
                    "example_hex": m["hex"][:64],
                },
            )
            g["size"] = int(g["size"]) + 1
            g[m["direction"]] += 1
            if m["label"] is not None:
                lbl = str(m["label"])
                g["labels"][lbl] = int(g["labels"].get(lbl, 0)) + 1

        cluster_list = sorted(groups.values(), key=lambda g: -int(g["size"]))

        return {
            **report,
            "status": "ok",
            "keyword": report["inferred_keywords"],
            "clusters": cluster_list,
            "messages": msgs,
        }

    elif cmd == "semantic_rules":
        return _cmd_semantic_rules(data, config)

    elif cmd == "pipeline_trace":
        return _cmd_pipeline_trace(data, config)

    elif cmd == "message_trace":
        return _cmd_message_trace(data, config)

    elif cmd == "simulate_error":
        msg = data.get("message", "Simulated protocol parsing exception for debugging")
        sys.stderr.write(
            f"Traceback (most recent call last):\n  File 'rpkclust/pipeline.py', line 142, in run_pipeline\n    raise ValueError('{msg}')\nValueError: {msg}\n"
        )
        sys.stderr.flush()
        sys.exit(1)

    return {"status": "error", "message": f"Unknown command {cmd}"}


def main():
    try:
        input_data = json.load(sys.stdin)
        out = process_request(input_data)
        if out.get("status") == "error":
            err_text = out.get("message", "Error in processing")
            sys.stderr.write(f"[rpkclust.api_runner ERROR] {err_text}\n")
            sys.stderr.flush()
        print(json.dumps(out))
    except Exception as e:
        import traceback

        tb = traceback.format_exc()
        sys.stderr.write(tb)
        sys.stderr.flush()
        err_msg = {"status": "error", "message": str(e), "trace": tb, "stderr": tb}
        print(json.dumps(err_msg))
        sys.exit(1)


if __name__ == "__main__":
    main()

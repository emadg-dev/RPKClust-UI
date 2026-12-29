"""Versioned evaluation fields. Labels are never inputs to keyword inference."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import hashlib
import subprocess
from functools import lru_cache

from rpkclust.io.sessions import make_trace
from rpkclust.io.loader import load_csv, load_hex_lines, load_pcap
from rpkclust.model import Result, Trace
from rpkclust.metrics import evaluate_clusters_against_messages
from typing import Optional
from rpkclust.model import Message
from rpkclust.config import Config

TRUTH_VERSION = "2"
# Table 2 uses exclusive boundaries. Its estimates are not ground truth.
PAPER_B = {
    "dnp3": (12, 14, 12, 12),
    "modbus": (8, 8, 8, 8),
    "ntp": (48, 48, 48, 48),
    "dhcp": (240, 245, 245, 245),
    "bgp": (19, 19, 19, 19),
    "tftp": (1, 2, 1, 1),
    "smb": (32, 29, 35, 35),
    "smb2": (64, 68, 68, 68),
}

PROTOCOL_TRUE_KEYWORDS = {
    "hartip": {"offset": 1, "length": 2, "region": "FOR", "name": "HART-IP type and ID"},
    "dnp3": {"offset": 12, "length": 1, "region": "FOR", "name": "Application Function Code"},
    "modbus": {"offset": 7, "length": 1, "region": "FOR", "name": "Function Code"},
    "ntp": {"offset": 0, "length": 1, "bits": (5, 7), "mask": 7, "name": "Mode (bits 5-7)"},
    "ntp48": {"offset": 0, "length": 1, "bits": (5, 7), "mask": 7, "name": "Mode (bits 5-7)"},
    "dhcp": {"offset": 242, "length": 1, "region": "NFOR", "name": "DHCP Message Type (Option 53)"},
    "tftp": {"offset": 0, "length": 2, "region": "FOR", "name": "Opcode (RRQ/WRQ/DATA/ACK)"},
    "smb": {"offset": 8, "length": 1, "region": "FOR", "name": "SMB Command"},
    "smb2": {"offset": 16, "length": 2, "region": "FOR", "name": "SMB2 Command"},
    "bgp": {"offset": 18, "length": 1, "region": "FOR", "name": "BGP Message Type"},
    "mavlink": {"offset": 5, "length": 1, "region": "FOR", "name": "MAVLink Message ID (v1)"},
}


def field_spec(protocol: str, prefix: int = 0) -> Optional[dict]:
    """Describe byte offsets relative to the supplied payload, never the outer packet."""
    spec = PROTOCOL_TRUE_KEYWORDS.get(protocol)
    if not spec:
        return None
    if protocol in ("smb", "smb2"):
        spec = dict(spec, offset=prefix + (4 if protocol == "smb" else 12), prefix=prefix)
    return dict(spec, basis="payload", version=TRUTH_VERSION)


def _mbap_end(data: bytes, start: int) -> Optional[int]:
    if start + 8 > len(data) or data[start + 2 : start + 4] != b"\0\0":
        return None
    length = int.from_bytes(data[start + 4 : start + 6], "big")
    end = start + length + 6
    return end if 2 <= length <= 254 and end <= len(data) else None


def _dhcp_type(data: bytes) -> Optional[int]:
    if data[236:240] != b"\x63\x82\x53\x63":
        return None
    i = 240
    while i < len(data):
        code = data[i]
        i += 1
        if code == 255:
            break
        if code == 0:
            continue
        if i >= len(data) or i + 1 + data[i] > len(data):
            return None
        if code == 53:
            return i + 1 if data[i] == 1 else None
        i += data[i] + 1
    return None


def _smb_prefix(p: str, data: bytes) -> Optional[int]:
    signature = b"\xffSMB" if p == "smb" else b"\xfeSMB"
    return next((i for i in (0, 4) if data[i : i + 4] == signature), None)


def _dnp_header(d: bytes) -> bool:
    if len(d) < 11 or d[:2] != b"\x05\x64" or d[2] <= 5:
        return False
    n = d[2] - 5
    return len(d) == 10 + n + 2 * ((n + 15) // 16)


def label_record(p: str, m: Message, config: Config) -> dict:
    """Explain one accepted or rejected reference, retaining the supplied class."""
    d = m.data
    rec = dict(
        source_ids=m.source_ids,
        unit=m.unit,
        direction=m.direction,
        direction_source=m.direction_source,
        reconstruction=m.reconstruction,
        input_label=m.label,
        extracted=None,
        protocol=p or "custom",
        label=m.label if not p else None,
        reason=None,
        source="protocol" if p else "input",
    )
    if not p:
        return dict(rec, valid=m.label is not None, reason=None if m.label is not None else "no_input_label")
    prefix = _smb_prefix(p, d) if p in ("smb", "smb2") else 0
    spec = field_spec(p, prefix or 0)
    if not spec:
        return dict(rec, valid=False, reason="unsupported_protocol")
    rec.update(spec)
    reason = None
    if p == "dhcp":
        rec["offset"] = _dhcp_type(d)
        if rec["offset"] is None:
            reason = "missing_type" if d[236:240] == b"\x63\x82\x53\x63" else "invalid_cookie"
    elif p == "dnp3":
        if m.reconstruction == "original":
            if not _dnp_header(d):
                reason = "invalid_link_header"
            elif d[10] & 0xC0 != 0xC0:
                reason = "incomplete_transport"
            elif d[2] < 8:
                reason = "missing_function"
        elif len(d) < 13:
            reason = "missing_function"
    elif p == "modbus":
        if _mbap_end(d, 0) is None:
            reason = "invalid_mbap"
        else:
            rec.update(raw=d[7], base=d[7] & 127, exception=d[8] if d[7] >= 128 and len(d) >= 9 else None)
            if config.modbus_label == "base":
                rec["mask"] = 127
    elif p in ("smb", "smb2"):
        if prefix is None:
            reason = "bad_signature"
        elif p == "smb2":
            pos, commands = prefix, []
            while d[pos : pos + 4] == b"\xfeSMB" and pos + 14 <= len(d):
                commands.append(d[pos + 12 : pos + 14].hex())
                step = int.from_bytes(d[pos + 20 : pos + 24], "little")
                if step < 64 or step % 8:
                    break
                pos += step
            rec["commands"] = commands
    elif p == "hartip":
        if len(d) < 8 or d[0] != 1 or int.from_bytes(d[6:8], "big") != len(d):
            reason = "invalid_hart_header"
    elif p == "bgp" and (d[:16] != b"\xff" * 16 or int.from_bytes(d[16:18], "big") != len(d)):
        reason = "bad_marker_or_length"
    elif p == "mavlink":
        if d[:1] == b"\xfd":
            rec.update(protocol_version=2, offset=7, length=3, name="MAVLink v2 message ID")
            if len(d) < 12 or len(d) != d[1] + 12 + (13 if d[2] & 1 else 0):
                reason = "bad_v2_length"
        elif len(d) < 8 or d[0] != 254 or len(d) != d[1] + 8:
            reason = "bad_magic_or_length"
        else:
            rec["protocol_version"] = 1
    off, width = rec["offset"], rec["length"]
    if reason or off + width > len(d):
        return dict(rec, valid=False, reason=reason or "short_field")
    raw = d[off : off + width]
    label = raw.hex()
    if p in ("ntp", "ntp48"):
        label = str(raw[0] & 7)
    elif p == "modbus" and config.modbus_label == "base":
        label = f"{rec['base']:02x}"
    elif p == "mavlink" and width == 3:
        label = f"{int.from_bytes(raw, 'little'):06x}"
    return dict(
        rec,
        valid=True,
        raw_hex=raw.hex(),
        label=label,
        extracted=label,
        disagreement=m.label is not None and m.label != label,
    )


def extract_ground_truth_label(protocol: str, data: bytes) -> Optional[str]:
    """Return a validated default label or None."""
    return label_record(protocol.lower(), Message(0, data), Config())["label"]


def _units(messages: list[Message], p: str, config: Config, info: dict) -> list[Message]:
    application = config.message_unit == "application"
    out, pending, transfers = [], {}, {}
    rejected = info["excluded"]
    for m in messages:
        d = m.data
        if p in ("smb", "smb2") and _smb_prefix(p, d) is None:
            info[p + "_filtered"] += 1
            rejected.append((m.source_ids, "bad_signature"))
            continue
        if p == "hartip" and (len(d) < 8 or d[0] != 1 or int.from_bytes(d[6:8], "big") != len(d)):
            rejected.append((m.source_ids, "invalid_hart_header"))
            continue
        if p == "modbus":
            start, units = 0, []
            while start < len(d):
                end = _mbap_end(d, start)
                if end is None:
                    info.setdefault("invalid_mbap_or_tail", []).append(m.source_ids)
                    if application and not units:
                        rejected.append((m.source_ids, "invalid_mbap"))
                    break
                units.append(replace(m, data=d[start:end], unit=len(units)))
                start = end
            info["functions"] += len(units)
            if len(units) > 1:
                info["multi_unit_frames"].append(m.source_ids)
            if application:
                out.extend(units)
                continue
            if units:
                m = units[0]
                info["modbus_truncated"] += int(len(m.data) < len(d))
        if p == "dnp3" and application:
            if not _dnp_header(d):
                rejected.append((m.source_ids, "invalid_link_header"))
                continue
            key = m.session_id, m.direction, d[4:8]
            first, final, seq = d[10] & 64, d[10] & 128, d[10] & 63
            prev = pending.pop(key, None)
            if first and prev:
                rejected.append((prev[0].source_ids, "missing_end"))
            count = d[2] - 5
            body = b"".join(
                d[10 + 18 * i : 10 + 18 * i + min(16, count - 16 * i)] for i in range((count + 15) // 16)
            )
            if first and final:
                m = replace(m, data=d[:10] + body, reconstruction="single")
            else:
                # A line without real endpoints cannot identify a fragment stream.
                if not m.transport or (not first and (not prev or seq != (prev[1] + 1) % 64)):
                    rejected.append((m.source_ids, "unknown_fragment_order"))
                    if prev and not first:
                        rejected.append((prev[0].source_ids, "sequence_gap"))
                    continue
                if first:
                    pending[key] = (m, seq, body[1:])
                    continue
                head, _, parts = prev
                head = replace(head, source_ids=head.source_ids + m.source_ids)
                if not final:
                    pending[key] = (head, seq, parts + body[1:])
                    continue
                m = replace(head, data=head.data[:11] + parts + body[1:], reconstruction="reassembled")
                info["reassembled"] += 1
        if p == "tftp" and m.transport == "udp" and config.direction_mode == "port":
            if m.dport == 69 and d[:2] in (b"\0\1", b"\0\2"):
                transfers[m.src, m.sport, m.dst] = (m.session_id, None, m.ts)
            for client, port, server, direction in (
                (m.src, m.sport, m.dst, "c2s"),
                (m.dst, m.dport, m.src, "s2c"),
            ):
                transfer = transfers.get((client, port, server))
                if not transfer:
                    continue
                session, tid, last = transfer
                other = m.dport if direction == "c2s" else m.sport
                if m.ts - last > config.session_gap_s or (tid is not None and other != tid):
                    continue
                transfers[client, port, server] = (session, other if direction == "s2c" else tid, m.ts)
                m = replace(m, session_id=session, direction=direction, direction_source="transfer_id")
                break
        out.append(m)
    for head, _, _ in pending.values():
        rejected.append((head.source_ids, "missing_end"))
    return sorted(out, key=lambda x: x.id)


def clean_protocol_messages(
    messages: list[Message],
    protocol: str,
    max_messages: Optional[int] = None,
    config: Optional[Config] = None,
) -> tuple[list[Message], int, dict]:
    """Select a prefix after framing and filtering, then derive evaluation-only labels."""
    cfg = config or Config()
    info = dict(
        modbus_truncated=0,
        smb_filtered=0,
        smb2_filtered=0,
        excluded=[],
        functions=0,
        multi_unit_frames=[],
        reassembled=0,
    )
    units = _units(messages, protocol.lower(), cfg, info)
    info["available"] = len(units)
    rows = units[:max_messages]
    ledger = [label_record(protocol.lower(), m, cfg) for m in rows]
    info["labels"] = ledger
    dropped = sum(len(ids) for ids, _ in info["excluded"])
    return ([replace(m, id=i, label=r["label"]) for i, (m, r) in enumerate(zip(rows, ledger))], dropped, info)


@lru_cache(maxsize=1)
def revision() -> dict:
    """Identify both the checked-out commit and the actual Python implementation."""
    root = Path(__file__).resolve().parents[2]
    h = hashlib.sha256()
    for path in sorted((root / "rpkclust").rglob("*.py")):
        h.update(path.read_bytes())
    try:

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args], cwd=root, stderr=subprocess.DEVNULL, text=True
            ).strip()

        head, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain", "--", "rpkclust", "src"))
    except (OSError, subprocess.CalledProcessError):
        head = dirty = None
    return dict(commit=head, dirty=dirty, algorithm_sha256=h.hexdigest())


def prepare(raw: Trace, data: bytes, protocol: str, cfg: Config, limit: Optional[int]) -> tuple[Trace, dict]:
    """Build the same selected trace and reproducibility manifest for every consumer."""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("The message limit must be a positive integer.")
    rows, dropped, info = clean_protocol_messages(raw.messages, protocol, limit, cfg)
    ledger = info.pop("labels")
    audit = dict(raw.audit)
    if "dli" in audit:
        protocol = "dli"
        records = audit.pop("dli_records")
        ledger = [dict(r, **extra) for r, extra in zip(ledger, records)]
    trace = make_trace(rows, {"labels": ledger})
    valid = [r for r in ledger if r["valid"]]
    spec = None
    if valid and protocol:
        fields = {(r["offset"], r["length"], r.get("mask"), tuple(r.get("bits", ()))) for r in valid}
        if len(fields) == 1:
            spec = {
                k: valid[0][k]
                for k in (
                    "name",
                    "offset",
                    "length",
                    "region",
                    "mask",
                    "prefix",
                    "bits",
                    "basis",
                    "version",
                    "protocol_version",
                    "start_bit",
                    "bit_length",
                )
                if k in valid[0]
            }
    b = PAPER_B.get(protocol)
    digest = hashlib.sha256()
    if "dli" in audit:
        digest.update(repr(audit["dli"]).encode())
    ids = hashlib.sha256(hashlib.sha256(data).digest())
    for m in trace.messages:
        ids.update(repr((m.source_ids, m.unit)).encode())
        digest.update(
            repr((m.id, m.ts, m.session_id, m.direction, len(m.data), m.source_ids, m.unit, m.label)).encode()
        )
        digest.update(m.data)
    requested = limit if limit is not None else len(rows)
    meta = dict(
        protocol=protocol or "custom",
        true_keyword=spec,
        expected_B=b[0] if b else None,
        paper_estimates=dict(zip((100, 500, 1000), b[1:])) if b else {},
        n_raw=len(raw.messages),
        requested=requested,
        available=info["available"],
        consumed=len(rows),
        evaluated=len(valid),
        coverage=len(valid) / len(rows) if rows else 0,
        shortfall=max(0, requested - len(rows)),
        selection="prefix_after_cleaning",
        id_hash=ids.hexdigest(),
        trace_id=digest.hexdigest(),
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        pairs=len(trace.pairs),
        real_pairs=sum(
            trace.messages[p.req_id].direction_source not in ("alternate", "csv") for p in trace.pairs
        ),
        synthetic=any(m.direction_source in ("alternate", "csv") for m in rows),
        direction_sources=sorted({m.direction_source for m in rows}),
        truth_version=TRUTH_VERSION,
        reference="DLI preset" if "dli" in audit else "internal decoder",
        settings=cfg.to_dict(),
        dropped_by_cleaning=dropped,
        cleaning_info=info,
        **audit,
        **revision(),
    )
    return trace, meta


def prepare_file(
    path: str, protocol: str, cfg: Config, limit: Optional[int], *, dli: Optional[dict] = None
) -> tuple[Trace, dict]:
    """Load exactly the bytes whose digest is recorded."""
    data = Path(path).read_bytes()
    path = str(path)
    if dli is not None or path.lower().endswith((".bin", ".json")):
        from rpkclust.io.dli import load_dli

        if protocol:
            raise ValueError("Select a DLI reference field instead of a network decoder.")
        fmt = {".bin": "dli-bin", ".json": "dli-json"}.get(Path(path).suffix.lower(), "dli-hex")
        raw = load_dli(data, fmt, dli or {})
    elif path.lower().endswith(".csv"):
        raw = load_csv(data, cfg, strict=True)
    elif path.lower().endswith((".pcap", ".pcapng", ".cap")):
        raw = load_pcap(data, cfg)
    else:
        raw = load_hex_lines(data.decode("utf-8-sig"), cfg, literal=True)
    trace, meta = prepare(raw, data, protocol.lower(), cfg, limit)
    return trace, dict(meta, file=path)


def match_field(spec: Optional[dict], offset: int, length: int) -> Optional[str]:
    """Compare physical byte spans. A whole byte cannot exactly select masked bits."""
    if not spec or spec.get("offset") is None:
        return None
    start, width = spec["offset"], spec["length"]
    if (offset, length) == (start, width) and not (spec.get("mask") or spec.get("bits")):
        return "exact"
    return "partial" if start < offset + length and offset < start + width else "miss"


def benchmark_result(trace: Trace, meta: dict, result: Result) -> dict:
    """Report actual coverage, per-side scores and measured times, without guessed baselines."""
    names = ("homogeneity", "completeness", "v_measure")
    by_side, inferred = {}, {}
    for direction, kw in result.keywords.items():
        subset = [m for m in trace.messages if direction == "both" or m.direction == direction]
        by_side[direction] = dict(zip(names, evaluate_clusters_against_messages(subset, result.clusters)))
        if kw:
            c = kw.candidate
            inferred[direction] = dict(
                offset=c.offset,
                length=c.length,
                region=c.region,
                posterior=kw.posterior,
                match=match_field(meta["true_keyword"], c.offset, c.length),
            )
    diag = result.diagnostics
    expected = meta["expected_B"]
    return dict(
        meta,
        total_messages=len(trace.messages),
        boundary_B=result.boundary.B,
        min_len=result.boundary.min_len,
        boundary_error=result.boundary.B - expected if expected is not None else None,
        candidate_count=len(result.candidates),
        inferred_keywords=inferred,
        per_direction=by_side,
        pair_ranking=diag.get("pair_ranking", [])[:3],
        unclassified=sum(v.endswith(("_unclassified", "_none")) for v in result.clusters.values()),
        timing_sec=diag["timing"]["total_sec"],
        timing=diag["timing"],
        **diag["metrics"],
    )


def run_benchmark_on_pcap(
    pcap_file: str,
    protocol: str,
    config: Optional[Config] = None,
    max_messages: Optional[int] = None,
    expected_B: Optional[int] = None,
) -> dict:
    """Run a local benchmark using the same trace as the dashboard."""
    from rpkclust.pipeline import run_pipeline

    cfg = config or Config()
    trace, meta = prepare_file(pcap_file, protocol, cfg, max_messages)
    if expected_B is not None and meta["expected_B"] is None:
        meta["expected_B"] = expected_B
    return dict(benchmark_result(trace, meta, run_pipeline(trace, cfg)), pcap=Path(pcap_file).name)


def run_benchmark_on_csv(
    csv_path: str,
    protocol: str,
    config: Optional[Config] = None,
    max_messages: Optional[int] = None,
    expected_B: Optional[int] = None,
) -> dict:
    """Benchmark a CSV without discarding supplied labels."""
    result = run_benchmark_on_pcap(csv_path, protocol, config, max_messages, expected_B)
    result["dataset"] = result.pop("pcap")
    return result

"""Reproduce the offline reference audit with TShark, Scapy and pymavlink."""

from __future__ import annotations

import csv
import io
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

from scapy.layers.inet import IP, TCP, UDP
from scapy.layers.l2 import Ether
from scapy.packet import Raw
from scapy.utils import PcapWriter, RawPcapReader

from bench_ablation import EVIDENCE, inputs
from rpkclust.catalog import SOURCES
from rpkclust.config import Config
from rpkclust.eval.ground_truth import prepare, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.io.dli_presets import describe_preset, preset_catalog
from rpkclust.model import Message, Trace

FIELDS = {
    "bgp": ["bgp.type"],
    "dhcp": ["dhcp.option.dhcp"],
    "dnp3": ["dnp3.al.func"],
    "hartip": ["hart_ip.message_type", "hart_ip.message_id", "hart_ip.pt.command"],
    "modbus": ["@modbus.func_code", "modbus.func_code"],
    "ntp": ["ntp.flags.mode"],
    "smb": ["smb.cmd"],
    "smb2": ["smb2.cmd"],
    "tftp": ["tftp.opcode"],
}
PORTS = {"bgp": 179, "dhcp": 67, "dnp3": 20000, "modbus": 502, "ntp": 123, "smb": 445, "smb2": 445}
TSHARK = shutil.which("tshark") or "C:/Program Files/Wireshark/tshark.exe"

LINK_DISSECTORS = {
    "wifi": ("wlan", "wlan.fc.type_subtype"),
    "wpan": ("wpan", "wpan.frame_type"),
    "ethercat": ("ecat", "ecat.cmd"),
    "epl": ("epl", "epl.mtyp"),
    "ethernet": ("eth", "eth.type"),
    "vlan": ("vlan", "vlan.etype"),
    "snap": ("llc", "llc.cisco_pid"),
    "arp": ("arp", "arp.opcode"),
    "stp": ("stp", "stp.type"),
    "vtp": ("vtp", "vtp.code"),
    "udld": ("udld", "udld.opcode"),
    "chdlc": ("chdlc", "chdlc.protocol"),
    "ppp": ("ppp", "ppp.protocol"),
    "pppoe": ("pppoed", "pppoe.code"),
    "eap": ("eap", "eap.code"),
    **{p: (p, "ppp.code") for p in ("lcp", "cdpcp", "ipcp", "ipv6cp")},
}


def audit_linklayer() -> None:
    """Verify values and absolute field positions by frame and occurrence against TShark PDML."""
    rows = []
    for dataset in SOURCES["linklayer"]["datasets"]:
        p, path = dataset["protocol"], dataset["file"]
        parent, field = LINK_DISSECTORS[p]
        command = [TSHARK, "-n", "-r", path, "-T", "pdml", "-J", parent]
        decoded = {}
        with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
            for _, packet in ElementTree.iterparse(process.stdout):
                if packet.tag != "packet":
                    continue
                number = int(packet.find('./proto/field[@name="num"]').get("show"))
                for i, f in enumerate(packet.findall(f'.//field[@name="{field}"]')):
                    # The 802.15.4 mask occupies the low byte of a little-endian 16-bit container.
                    width = 1 if p == "wpan" else int(f.get("size"))
                    decoded[number, i] = (int(f.get("show"), 0), int(f.get("pos")), width)
                packet.clear()
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, command)
        for unit in ("frame", "application") if p == "ethercat" else ("frame",):
            trace, meta = prepare_file(path, p, Config(message_unit=unit), None)
            expected = {key: v for key, v in decoded.items() if unit == "application" or key[1] == 0}
            actual = {
                (r["source_ids"][0], r["unit"]): (int(r["label"], 16), r["payload_offset"], r["length"])
                for r in trace.audit["labels"]
                if r["valid"]
            }
            agree = sum(actual.get(k) == v for k, v in expected.items())
            if not (agree == len(expected) == len(actual) == len(trace.messages) > 0):
                raise ValueError(f"{p}/{unit}: {agree} matches, {len(expected)} TShark, {len(actual)} local")
            gt = Path(path).parent / "gt"
            gt.mkdir(exist_ok=True)
            suffix = "_datagrams" if unit == "application" else ""
            save(
                gt / f"{p}{suffix}.csv",
                [
                    {
                        "index": i,
                        "label": r["label"],
                        "frame": r["source_ids"][0],
                        "unit": r["unit"],
                        "frame_offset": r["payload_offset"],
                        "offset": r["offset"],
                        "length": r["length"],
                        "mask": hex(r["mask"]) if "mask" in r else "",
                        "raw_hex": r["raw_hex"],
                    }
                    for i, r in enumerate(trace.audit["labels"])
                ],
            )
            rows.append(
                {
                    "protocol": p,
                    "unit": unit,
                    "field": field,
                    "frames": meta["frames"],
                    "evaluated": meta["evaluated"],
                    "classes": meta["reference_classes"],
                    "value_and_span_agree": agree,
                    "sha256": meta["sha256"],
                }
            )
            print(p, unit, agree, flush=True)
    save(EVIDENCE / "keyword-linklayer-v4.csv", rows)


def wrapped(path: str, protocol: str) -> bytes:
    """Supply isolated transport envelopes for bare hex lines, entirely in memory."""
    buf = io.BytesIO()
    writer = PcapWriter(buf, linktype=1)
    eth = Ether(src="02:00:00:00:00:01", dst="02:00:00:00:00:02")
    for i, line in enumerate(Path(path).read_text().splitlines()):
        payload = bytes.fromhex(line)
        if protocol.startswith("smb"):
            payload = len(payload).to_bytes(4, "big") + payload
        udp = protocol in ("dhcp", "ntp")
        src = 68 if protocol == "dhcp" else 30000 + i
        port = PORTS[protocol]
        segment = UDP(sport=src, dport=port) if udp else TCP(sport=src, dport=port, flags="PA")
        packet = eth / IP(src="192.0.2.1", dst="192.0.2.2") / segment / Raw(load=payload)
        packet.time = i
        writer.write(packet)
    writer.flush()
    return buf.getvalue()


def dissect(path: str, protocol: str) -> dict[int, list[str]]:
    """Read each field in capture order. Retain all occurrences in a frame."""
    if protocol == "mavlink":
        from pymavlink.dialects.v20 import ardupilotmega

        parser = ardupilotmega.MAVLink(None)
        result = {}
        for i, line in enumerate(Path(path).read_text().splitlines(), 1):
            message = parser.decode(bytearray.fromhex(line))
            assert not message.get_type().startswith("UNKNOWN")
            result[i] = [str(message.get_msgId())]
        return result
    bare = path.endswith(".input")
    cmd = [TSHARK, "-n", "-r", "-" if bare else path, "-T", "fields", "-e", "frame.number"]
    if protocol == "tftp":
        for port in (42560, 24547):
            cmd.extend(["-d", f"udp.port=={port},tftp"])
    for field in FIELDS[protocol]:
        cmd.extend(["-e", field])
    data = wrapped(path, protocol) if bare else None
    output = subprocess.check_output(cmd, input=data).decode("utf-8")
    rows = (line.split("\t") for line in output.splitlines())
    return {int(i): fields for i, *fields in rows}


def compare_value(protocol: str, msg: Message, record: dict, fields: list[str], counts: Counter) -> None:
    """Compare the matching application unit, or the first field for frame-based scoring."""
    index = msg.unit if protocol in ("modbus", "smb2", "bgp") else 0
    values = fields[0].split(",") if fields[0] else []
    counts["multiple"] += len(values) > 1 and index == 0
    if index >= len(values):
        counts["gt_only" if record["valid"] else "neither"] += 1
        return
    if not record["valid"]:
        counts["dissector_only"] += 1
        return
    observed = int(values[index], 16 if protocol == "modbus" else 0)
    expected = int(record["label"], 16)
    if protocol == "smb2":
        expected = int.from_bytes(bytes.fromhex(record["label"]), "little")
    if protocol == "modbus":
        base = int(fields[1].split(",")[index], 0)
        counts["raw_differs_from_base"] += expected != base
        counts["base_disagrees"] += (expected & 127) != base
    if protocol == "hartip":
        observed = observed * 256 + int(fields[1], 0)
        if fields[2]:
            pos = 8
            while msg.data[pos] == 255:
                pos += 1
            delimiter = msg.data[pos]
            pos += 1 + (5 if delimiter & 128 else 1) + ((delimiter >> 5) & 3)
            assert msg.data[pos] == int(fields[2], 0)
            counts[f"command_at_{pos}"] += 1
    counts["agree" if expected == observed else "differ"] += 1


def reference_span(p: str, data: bytes) -> tuple[int, int]:
    """Compute the field span for accepted messages from the documented layouts."""
    if p == "dhcp":
        pos = 240
        while pos < len(data) and data[pos] != 255:
            if data[pos] == 53 and data[pos + 1] == 1:
                return pos + 2, 1
            pos += 1 if data[pos] == 0 else 2 + data[pos + 1]
        raise ValueError("No complete Option 53")
    if p in ("smb", "smb2"):
        signature = b"\xffSMB" if p == "smb" else b"\xfeSMB"
        start = data.index(signature)
        return (start + 4, 1) if p == "smb" else (start + 12, 2)
    if p == "mavlink":
        signed = data[0] == 253 and data[2] & 1
        assert data[0] in (253, 254)
        assert len(data) == data[1] + (8 if data[0] == 254 else 12 + 13 * signed)
        return (5, 1) if data[0] == 254 else (7, 3)
    return {
        "bgp": (18, 1),
        "dnp3": (12, 1),
        "modbus": (7, 1),
        "ntp": (0, 1),
        "tftp": (0, 2),
        "hartip": (1, 2),
    }[p]


def frame_positions(path: str, trace: Trace, decoded: dict) -> dict:
    """Audit the original Ethernet captures, including excluded payloads with decoded fields."""
    messages = {m.source_ids[0]: m for m in trace.messages}
    starts, positions, excluded_fields = Counter(), Counter(), []
    with RawPcapReader(path) as frames:
        for i, (frame, meta) in enumerate(frames, 1):
            assert getattr(meta, "linktype", getattr(frames, "linktype", None)) == 1
            if i not in messages and not decoded[i][0]:
                continue
            ip = 14
            while frame[ip - 2 : ip] in (b"\x81\x00", b"\x88\xa8"):
                ip += 4
            assert frame[ip] >> 4 == 4
            transport = ip + 4 * (frame[ip] & 15)
            udp = frame[ip + 9] == 17
            start = transport + (8 if udp else 4 * (frame[transport + 12] >> 4))
            if i in messages:
                msg = messages[i]
                assert frame[start : start + len(msg.data)] == msg.data
                if msg.label is not None:
                    starts[start] += 1
                    positions[start + trace.audit["labels"][msg.id]["offset"]] += 1
            else:
                # RFC 1002, section 4.4.2. The two names here have an empty scope.
                data = frame[start:]
                assert udp and data[0] == 0x11 and data[12:14] == b"\0\0"
                assert data[14] == data[48] == 32 and data[47] == data[81] == 0
                assert data[82:86] == b"\xffSMB" and data[86] == int(decoded[i][0], 0)
                excluded_fields.append(f"{i}@{start}+86={data[86]:02x}")
    return {
        "payload_start_counts": " ".join(f"{k}={v}" for k, v in sorted(starts.items())),
        "absolute_start_counts": " ".join(f"{k}={v}" for k, v in sorted(positions.items())),
        "filtered_with_field": " ".join(excluded_fields),
    }


def network(name: str, path: str, p: str, unit: str, decoded: dict) -> dict:
    """Audit the active decoder with a full input and no message limit."""
    trace, meta = prepare_file(path, p, Config(message_unit=unit), None)
    ledger = trace.audit["labels"]
    counts: Counter = Counter()
    unmatched = []
    spans, reasons = Counter(), Counter()
    for msg, row in zip(trace.messages, ledger, strict=True):
        if row["valid"]:
            off, length = reference_span(p, msg.data)
            spans[f"{off}/{length}"] += 1
            value = msg.data[off : off + length]
            if p == "ntp":
                value = bytes([value[0] & 7])
            if p == "mavlink" and length == 3:
                value = value[::-1]
            counts["span_or_value_diff"] += (row["offset"], row["length"]) != (off, length) or int(
                row["label"], 16
            ) != int.from_bytes(value, "big")
        else:
            reasons[row["reason"]] += 1
        fields = decoded[msg.source_ids[-1]]
        compare_value(p, msg, row, fields, counts)
        if bool(fields[0]) != row["valid"]:
            unmatched.append(str(msg.source_ids[-1]))
    info = meta["cleaning_info"]
    valid = meta["evaluated"]
    assert counts["agree"] + counts["differ"] + counts["gt_only"] == valid
    assert counts["neither"] + counts["dissector_only"] == len(ledger) - valid
    checks = ("agree", "differ", "gt_only", "dissector_only", "neither", "multiple")
    physical = {"payload_start_counts": "", "absolute_start_counts": "", "filtered_with_field": ""}
    if path.endswith(".pcap") and unit == "frame":
        physical = frame_positions(path, trace, decoded)
    return dict(
        dataset=name,
        sha256=meta["sha256"],
        protocol=p,
        unit=unit,
        loaded=meta["n_raw"],
        messages=len(ledger),
        valid=valid,
        classes=len({m.label for m in trace.messages if m.label}),
        warnings=" ".join(f"{k}={v}" for k, v in sorted(meta["reference_warnings"].items())),
        spans=" ".join(f"{k}={v}" for k, v in sorted(spans.items())),
        span_or_value_diff=counts["span_or_value_diff"],
        rejected=" ".join(f"{k}={v}" for k, v in sorted(reasons.items())),
        excluded=meta["dropped_by_cleaning"],
        reassembled=info["reassembled"],
        decoder="pymavlink" if p == "mavlink" else "tshark",
        compared_fields=" ".join(FIELDS.get(p, ["get_msgId"])),
        **{key: counts[key] for key in checks},
        one_sided_source_ids=" ".join(unmatched),
        raw_differs_from_base=counts["raw_differs_from_base"] if p == "modbus" else None,
        base_disagrees=counts["base_disagrees"] if p == "modbus" else None,
        command_at_10=counts["command_at_10"] if p == "hartip" else None,
        command_at_14=counts["command_at_14"] if p == "hartip" else None,
        andx_end_marker=sum(v[0].endswith(",0xff") for v in decoded.values()) if p == "smb" else None,
        **physical,
    )


def dli(name: str, data: bytes, options: dict) -> dict:
    """Check selected bit coordinates and values against Packet Builder's logical layout."""
    trace, meta = prepare(load_dli(data, "dli-bin", options), data, "", Config(), None)
    preset = options["preset"]
    definition = describe_preset(preset) if isinstance(preset, dict) else preset_catalog()[preset]
    variants = definition["variants"]
    variant = next(v for v in variants if v["id"] == options.get("variant", variants[0]["id"]))
    field = options.get("label")
    start = width = None
    diff = 0
    if field:
        start = 0
        for f in variant["fields"]:
            if f["name"] == field:
                width = f["bits"]
                break
            start += f["bits"]
        assert width
        for msg, row in zip(trace.messages, trace.audit["labels"], strict=True):
            raw = int.from_bytes(msg.data, "big") >> (len(msg.data) * 8 - start - width)
            diff += (row["start_bit"], row["bit_length"], int(msg.label, 16)) != (
                start,
                width,
                raw % (1 << width),
            )
    return {
        "dataset": name,
        "sha256": meta["sha256"],
        "messages": len(trace.messages),
        "valid": meta["evaluated"],
        "field": field,
        "start_bit": start,
        "bit_length": width,
        "classes": len({m.label for m in trace.messages if m.label}),
        "span_or_value_diff": diff if field else None,
    }


def save(path: Path, rows: list[dict]) -> None:
    """Write stable UTF-8 comparison tables."""
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    """Measure all catalog entries plus DLI fixtures and alternate application framing."""
    print(subprocess.check_output([TSHARK, "-v"]).decode().splitlines()[0])
    audit_linklayer()
    rows, layouts = [], []
    for name, data, p, spec in inputs():
        if p in LINK_DISSECTORS:
            continue
        if spec is not None:
            layouts.append(dli(name, data, spec))
            continue
        decoded = dissect(data, p)
        units = ["frame", "application"] if p in ("modbus", "dnp3", "smb", "smb2", "bgp") else ["frame"]
        for unit in units:
            row = network(name, data, p, unit, decoded)
            rows.append(row)
            print(name, unit, row["valid"], row["agree"], row["differ"], row["gt_only"], flush=True)
    save(EVIDENCE / "keyword-network-v3.csv", rows)
    save(EVIDENCE / "keyword-dli-v3.csv", layouts)


if __name__ == "__main__":
    main()

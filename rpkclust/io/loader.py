"""
Data loading module for RPKClust. Supports PCAP/PCAPNG files, hex-lines, and CNN-pre CSV.
"""

from __future__ import annotations

import io
import os
import re
import csv as _csv
import struct
import socket
from typing import List, Tuple, Optional, Union, Iterator
from rpkclust.model import Message, Trace
from rpkclust.config import Config
from rpkclust.io.linklayer import LINK_PROTOCOLS, link_payload
from rpkclust.io.sessions import assign_sessions_and_directions, make_trace


def load_hex_lines(file_or_content: str, config: Optional[Config] = None, *, literal: bool = False) -> Trace:
    """
    Load messages from hex-lines format.
    Supports:
    1. Plain hex string per line (with optional trailing label name, e.g. '05 64 ... Read')
    2. TSV / CSV format: ts, src, dst, sport, dport, hex_data[, label]
    """
    if config is None:
        config = Config()

    if not literal and os.path.exists(file_or_content):
        with open(file_or_content, "r", encoding="utf-8-sig") as f:
            file_or_content = f.read()
    lines = [
        (i, s.strip())
        for i, s in enumerate(file_or_content.splitlines(), 1)
        if s.strip() and not s.lstrip().startswith("#")
    ]
    messages: List[Message] = []
    cur_time = 1000.0

    for idx, (number, line) in enumerate(lines):
        known = False
        label = None
        ts = cur_time + idx * 0.1
        # Default synthetic endpoints with alternating request-response for plain hex
        if idx % 2 == 0:
            src = "10.0.0.1"
            dst = "10.0.0.2"
            sport = 10000
            dport = 502
        else:
            src = "10.0.0.2"
            dst = "10.0.0.1"
            sport = 502
            dport = 10000

        # Check if line contains tabs or commas
        if "\t" in line or "," in line:
            delim = "\t" if "\t" in line else ","
            parts = [p.strip() for p in line.split(delim)]
            if len(parts) >= 6:
                # Format: ts, src, dst, sport, dport, hex_data[, label]
                try:
                    ts = float(parts[0])
                    src = parts[1]
                    dst = parts[2]
                    sport = int(parts[3])
                    dport = int(parts[4])
                    raw_hex = parts[5]
                    known = True
                    if len(parts) >= 7:
                        label = parts[6] or None
                except ValueError as exc:
                    raise ValueError(f"Invalid metadata on line {number}") from exc
            else:
                raw_hex = parts[0]
        else:
            # Check for trailing label (e.g., "05 64 0b ... Read" or "m1 05 64 0b ... Read")
            line_clean = line
            # Strip optional message id like "m1", "m2"
            line_clean = re.sub(r"^[mM]\d+[\s:]+", "", line_clean).strip()
            tokens = line_clean.split()
            # If the last token is not valid hex byte (2 chars 0-9a-f), it is a label
            if tokens and not re.fullmatch(r"[0-9a-fA-F]+", tokens[-1]):
                label = tokens[-1]
                tokens = tokens[:-1]

            # Recombine hex tokens
            raw_hex = "".join(tokens)

        raw_hex = "".join(raw_hex.split())
        if not raw_hex or len(raw_hex) % 2 or not re.fullmatch(r"[a-fA-F0-9]+", raw_hex):
            raise ValueError(f"Line {number} needs complete hex bytes.")

        payload = bytes.fromhex(raw_hex)
        if not known and config.hex_mode == "unknown":
            messages.append(
                Message(
                    idx,
                    payload,
                    src="",
                    dst="",
                    direction="unk",
                    session_id=-1,
                    source_ids=(number,),
                    direction_source="unknown",
                    time_known=False,
                    label=label,
                )
            )
            continue
        msg = Message(
            id=idx,
            source_ids=(number,),
            time_known=known,
            direction_source="input" if known else "alternate",
            data=payload,
            ts=ts,
            src=src,
            dst=dst,
            sport=sport,
            dport=dport,
            direction="c2s",
            session_id=0,
            label=label,
        )
        messages.append(msg)

    return make_trace(assign_sessions_and_directions(messages, config))


def load_csv(csv_path: Union[str, bytes], config: Optional[Config] = None, *, strict: bool = False) -> Trace:
    """
    Load messages from a CNN-pre format CSV file.
    Expected columns: direction, type, hex, Full
    - direction: "0" = client-to-server (c2s), "1" = server-to-client (s2c)
    - type: protocol-specific type tag
    - hex: hex-encoded payload bytes
    - Full: binary bit-string representation (unused)

    Synthetic endpoints are assigned based on direction. Request-response pairs
    are inferred from direction alternation.
    """
    if config is None:
        config = Config()

    messages: List[Message] = []
    cur_time = 1000.0

    stream = (
        io.StringIO(csv_path.decode("utf-8-sig"), newline="")
        if isinstance(csv_path, bytes)
        else open(csv_path, "r", encoding="utf-8", errors="ignore", newline="")
    )
    with stream as f:
        reader = _csv.DictReader(f, strict=strict)
        if strict and not {"direction", "hex"}.issubset(reader.fieldnames or []):
            raise ValueError("CSV needs direction and hex columns. The type column is optional.")
        for idx, row in enumerate(reader):
            if strict:
                if (
                    None in row
                    or None in row.values()
                    or row["direction"].strip() not in ("0", "1", "unk")
                    or not re.fullmatch(r"(?:[a-fA-F0-9]{2}\s*)+", row["hex"].strip())
                ):
                    raise ValueError(
                        f"CSV line {reader.line_num} needs direction 0 or 1 (or unk) and complete hex bytes."
                    )
            direction_raw = row.get("direction", "0").strip()
            hex_str = row.get("hex", "").strip()
            type_tag = row.get("type", "").strip()

            if not hex_str:
                continue

            hex_str = re.sub(r"[^0-9a-fA-F]", "", hex_str)
            if len(hex_str) % 2 != 0:
                hex_str = hex_str[:-1]

            payload = bytes.fromhex(hex_str)
            is_client = direction_raw == "0"
            ts = cur_time + idx * 0.001

            if is_client:
                src = "10.0.0.1"
                dst = "10.0.0.2"
                sport = 10000
                dport = 502
                direction = "c2s"
            else:
                src = "10.0.0.2"
                dst = "10.0.0.1"
                sport = 502
                dport = 10000
                direction = "s2c"

            if direction_raw == "unk":
                direction = "unk"
            msg = Message(
                id=idx,
                source_ids=(reader.line_num,),
                direction_source="csv",
                time_known=False,
                data=payload,
                ts=ts,
                src=src,
                dst=dst,
                sport=sport,
                dport=dport,
                direction=direction,
                session_id=-1 if direction == "unk" else 0,
                label=type_tag if type_tag else None,
            )
            messages.append(msg)

    return make_trace(messages)


def _frames(data: bytes) -> Iterator[Tuple[float, int, bytes]]:
    """Read classic or next-generation captures, including the interface link type."""
    magic = data[:4]
    if magic == b"\x0a\x0d\x0d\x0a":
        pos, order = 0, "<"
        interfaces = []
        while pos + 12 <= len(data):
            if data[pos : pos + 4] == magic:
                order = ">" if data[pos + 8 : pos + 12] == b"\x1a\x2b\x3c\x4d" else "<"
                interfaces.clear()
            kind, size = struct.unpack_from(order + "II", data, pos)
            if (
                size < 12
                or pos + size > len(data)
                or struct.unpack_from(order + "I", data, pos + size - 4)[0] != size
            ):
                raise ValueError("Invalid PCAPNG block length")
            body = data[pos + 8 : pos + size - 4]
            pos += size
            if kind == 1 and len(body) >= 8:
                resolution = 1e6
                off = 8
                while off + 4 <= len(body):
                    code, length = struct.unpack_from(order + "HH", body, off)
                    off += 4
                    if code == 9 and length == 1 and off < len(body):
                        unit = body[off]
                        resolution = (2 if unit & 128 else 10) ** (unit & 127)
                    off += (length + 3) & ~3
                interfaces.append((struct.unpack_from(order + "H", body)[0], resolution))
            elif kind in (6, 2) and len(body) >= 20:
                iface = struct.unpack_from(order + ("I" if kind == 6 else "H"), body)[0]
                hi, lo, cap = struct.unpack_from(order + "III", body, 4)
                if iface >= len(interfaces) or cap > len(body) - 20:
                    raise ValueError("Invalid PCAPNG packet")
                link, resolution = interfaces[iface]
                yield ((hi << 32) + lo) / resolution, link, body[20 : 20 + cap]
            elif kind == 3 and len(body) >= 4 and interfaces:
                yield 0.0, interfaces[0][0], body[4 : 4 + struct.unpack_from(order + "I", body)[0]]
        return
    if len(data) < 24 or magic not in (
        b"\xa1\xb2\xc3\xd4",
        b"\xa1\xb2\x3c\x4d",
        b"\xd4\xc3\xb2\xa1",
        b"\x4d\x3c\xb2\xa1",
    ):
        return
    order = ">" if magic[0] == 0xA1 else "<"
    scale = 1e9 if b"\x3c" in magic else 1e6
    link = struct.unpack_from(order + "I", data, 20)[0] & 0xFFFF
    pos = 24
    while pos + 16 <= len(data):
        sec, frac, cap, _ = struct.unpack_from(order + "IIII", data, pos)
        pos += 16
        if cap > len(data) - pos:
            raise ValueError("Truncated PCAP record")
        yield sec + frac / scale, link, data[pos : pos + cap]
        pos += cap


def _transport(raw: bytes, link: int) -> tuple:
    if link in (1, 113):
        start = 14 if link == 1 else 16
        while raw[start - 2 : start] in (b"\x81\x00", b"\x88\xa8"):
            start += 4
        if raw[start - 2 : start] != b"\x08\x00":
            return ("not_ipv4",)
    elif link in (12, 101):
        start = 0
    else:
        return ("unsupported_link",)
    ip = raw[start:]
    if len(ip) < 20 or ip[0] >> 4 != 4:
        return ("invalid_ip",)
    ihl = (ip[0] & 15) * 4
    total, _, flags = struct.unpack_from(">HHH", ip, 2)
    if not 20 <= ihl <= total <= len(ip):
        return ("invalid_ip_length",)
    if flags & 0x3FFF:
        return ("ip_fragment",)
    segment = ip[ihl:total]
    if ip[9] == 6:
        if len(segment) < 20 or not 20 <= (segment[12] >> 4) * 4 <= len(segment):
            return ("invalid_tcp_length",)
        transport, payload = "tcp", segment[(segment[12] >> 4) * 4 :]
    elif ip[9] == 17:
        length = int.from_bytes(segment[4:6], "big")
        if not 8 <= length <= len(segment):
            return ("invalid_udp_length",)
        transport, payload = "udp", segment[8:length]
    else:
        return ("not_tcp_udp",)
    if not payload:
        return ("empty_payload_padding" if len(ip) > total else "empty_payload",)
    return (
        transport,
        socket.inet_ntoa(ip[12:16]),
        socket.inet_ntoa(ip[16:20]),
        *struct.unpack_from(">HH", segment),
        payload,
    )


def _parse_raw_eth_ip(raw_pkt: bytes, link_type: int = 1) -> Optional[tuple]:
    packet = _transport(raw_pkt, link_type)
    return packet[1:] if len(packet) > 1 else None


def parse_pcap_packets(pcap_path: Union[str, bytes]) -> Iterator[Tuple[float, str, str, int, int, bytes]]:
    """Yield validated timestamp, endpoints and payload in capture order."""
    for m in load_pcap(pcap_path).messages:
        yield m.ts, m.src, m.dst, m.sport, m.dport, m.data


def load_pcap(
    pcap_path: Union[str, bytes], config: Optional[Config] = None, *, protocol: str = ""
) -> Trace:
    """Preserve physical frame numbers and record why unusable packets were skipped."""
    if isinstance(pcap_path, str) and pcap_path.endswith((".txt.input", ".hex")):
        return load_hex_lines(pcap_path, config)
    if isinstance(pcap_path, bytes):
        data = pcap_path
    else:
        with open(pcap_path, "rb") as f:
            data = f.read()
    messages = []
    skipped = {}
    number = 0
    protocol = protocol.lower()
    link_layer = protocol in LINK_PROTOCOLS
    for number, (ts, link, raw) in enumerate(_frames(data), 1):
        if link_layer:
            try:
                start, end = link_payload(raw, link, protocol)
            except ValueError as exc:
                skipped.setdefault(str(exc), []).append(number)
                continue
            messages.append(
                Message(
                    len(messages),
                    raw[start:end],
                    ts,
                    src=raw[6:12].hex(":") if link == 1 else "",
                    dst=raw[:6].hex(":") if link == 1 else "",
                    direction="unk",
                    direction_source="unknown",
                    session_id=-1,
                    transport="link",
                    source_ids=(number,),
                    payload_start=start,
                    time_known=ts > 0,
                )
            )
            continue
        packet = _transport(raw, link)
        if len(packet) == 1:
            skipped.setdefault(packet[0], []).append(number)
            continue
        transport, src, dst, sport, dport, payload = packet
        messages.append(
            Message(
                len(messages),
                payload,
                ts,
                src,
                dst,
                sport,
                dport,
                transport=transport,
                source_ids=(number,),
                time_known=ts > 0,
            )
        )
    return make_trace(
        messages if link_layer else assign_sessions_and_directions(messages, config or Config()),
        {"frames": number, "skipped_frames": skipped},
    )

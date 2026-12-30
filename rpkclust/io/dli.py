"""Import DLI Packet Builder exports, retaining wire coordinates and logical bit lengths."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from typing import Iterator, Optional

from rpkclust.io.dli_presets import describe_preset, number, preset_catalog
from rpkclust.io.sessions import make_trace
from rpkclust.model import Message, Trace

MAX_BITS = 2_000_000
MAX_PACKETS = 5000


def _lengths(lo: int, hi: int, seed: int) -> Iterator[int]:
    """DLI Mulberry32 length schedule. Skip the RNG draw for each generated payload byte."""
    step, mask = 0x6D2B79F5, 0xFFFFFFFF
    while True:
        seed = (seed + step) & mask
        x = ((seed ^ (seed >> 15)) * (seed | 1)) & mask
        x ^= (x + (x ^ (x >> 7)) * (x | 61)) & mask
        width = lo + ((x ^ (x >> 14)) * (hi - lo + 1) >> 32)
        yield width
        seed = (seed + step * ((width + 7) // 8)) & mask


def _bits(data: bytes, size: Optional[int] = None) -> str:
    if not data or len(data) * 8 > MAX_BITS:
        raise ValueError("DLI packet data must contain 1–2,000,000 bits.")
    bits = format(int.from_bytes(data, "big"), f"0{len(data) * 8}b")
    if size is not None:
        if not 0 <= len(bits) - size < 8 or "1" in bits[size:]:
            raise ValueError("DLI bit length or trailing padding does not match the data.")
        return bits[:size]
    return bits


def _stream(obj: dict) -> str:
    if obj["kind"] != "bit-stream" or obj["bitOrder"] != "msb-first":
        raise ValueError("Expected a DLI MSB-first serialized bit stream.")
    return _bits(base64.b64decode(obj["dataBase64"], validate=True), number(obj["bitLength"]))


def _read(data: bytes, fmt: str) -> tuple[str, list[int], Optional[int], int]:
    """Return transmitted bits, known prefix of lengths, count and allowed file padding."""
    if fmt == "dli-bin":
        return _bits(data), [], None, 7
    if fmt == "dli-hex":
        value = re.sub(r"\s+", "", data.decode("utf-8-sig")).removeprefix("0x")
        if not re.fullmatch("[0-9a-fA-F]+", value):
            raise ValueError("Paste the combined DLI hex string without ellipses.")
        return _bits(bytes.fromhex(value + ("0" if len(value) % 2 else "")))[: len(value) * 4], [], None, 3
    if fmt != "dli-json":
        raise ValueError("Choose dli-bin, dli-hex or dli-json.")
    obj = json.loads(data.decode("utf-8-sig"))
    obj = obj.get("operation", obj)
    obj = obj.get("result", obj)
    if obj.get("kind") == "packet-batch":
        if obj["bitOrder"] != "msb-first":
            raise ValueError("DLI packets must be MSB-first.")
        count = number(len(obj["packets"]), MAX_PACKETS)
        lengths = [number(p["bitLength"]) for p in obj["packets"]]
        if sum(lengths) > MAX_BITS:
            raise ValueError("DLI packet batch exceeds 2,000,000 bits.")
        return "".join(_stream(p) for p in obj["packets"]), lengths, count, 0
    if obj.get("executionMode") != "packet":
        raise ValueError(
            "Choose a DLI packet result or packet-batch. Add preset definitions under Add preset."
        )
    count = number(obj["packetCount"], MAX_PACKETS)
    bits = _stream(obj["outputStream"])
    if obj.get("bitOrder", "msb-first") != "msb-first" or len(bits) != number(obj["totalBits"]):
        raise ValueError("DLI stream metadata does not match the packet result.")
    lengths = []
    for i, preview in enumerate(obj.get("packetPreviews", [])):
        if i >= count or preview["packetIndex"] != i:
            raise ValueError("DLI packet preview indexes do not match packet order.")
        lengths.append(number(preview["bitLength"]))
    return bits, lengths, count, 0


def _serial(bits: str, mode: str, parity: str) -> str:
    block = 10 if mode in ("UART", "ASCII") else 11
    if len(bits) % block:
        raise ValueError(f"Incomplete DLI {mode} symbol.")
    pieces = []
    for i in range(0, len(bits), block):
        part = bits[i : i + block]
        if mode == "ARCNET":
            if not part.startswith("110"):
                raise ValueError("Invalid ARCNET prefix.")
            pieces.append(part[3:])
            continue
        if part[0] != "0" or part[-1] != "1":
            raise ValueError(f"Invalid DLI {mode} start or stop bit.")
        value = part[1:-1] if mode == "UART" else part[1:-2]
        if mode != "UART":
            expected = (
                1
                if parity == "No Parity (Legacy Ones)"
                else (value.count("1") + (parity == "Odd Parity")) % 2
            )
            if int(part[-2]) != expected:
                raise ValueError(f"Invalid DLI {mode} parity.")
        if mode == "ASCII":
            char = chr(int(value[::-1], 2))
            if char not in "0123456789ABCDEF":
                raise ValueError("Invalid DLI ASCII nibble.")
            value = format(int(char, 16), "04b")
        pieces.append(value)
    return "".join(pieces)


def _unstuff(bits: str, pos: int, end: int, width: Optional[int], layout: dict) -> tuple[str, int]:
    rules = layout["rules"]
    stride = 8 if layout["mode"] == "Byte Stuffing" else 1
    result, size = [], 0
    while pos < end and (width is None or size < width):
        # A partial pattern at the end of one packet cannot continue into the next.
        candidates = rules if width is None or size + len(rules[0][0]) <= width else ()
        for raw, encoded in candidates:
            if bits.startswith(encoded, pos, end):
                result.append(raw)
                pos += len(encoded)
                size += len(raw)
                break
        else:
            if any(bits.startswith(raw, pos, end) for raw, _ in candidates):
                raise ValueError("Invalid DLI stuffing or escape sequence.")
            take = min(stride, end - pos, width - size if width is not None else stride)
            result.append(bits[pos : pos + take])
            size += take
            pos += take
    return "".join(result), pos


def _decode(bits: str, start: int, length: Optional[int], layout: dict) -> tuple[str, int]:
    """Invert only the first non-delimiter run as in DLI applyTransmissionMode."""
    fields, mode = layout["fields"], layout["mode"]
    fixed = sum(f["bits"] or 0 for f in fields)
    variable = any(f["bits"] is None for f in fields)
    if variable and not length:
        raise ValueError(
            "Variable packet size. Supply all wire lengths in bits or a complete DLI packet batch."
        )
    end = start + length if length else len(bits)
    if end > len(bits):
        raise ValueError("Packet extends beyond DLI output.")
    first = next((i for i, f in enumerate(fields) if f["type"] != "Delimiter"), len(fields))
    if mode == "None" or first == len(fields) or ("Stuffing" in mode and not layout["rules"]):
        pos = start + (length if variable else fixed)
        logical = bits[start:pos]
    else:
        last = next((i for i in range(first, len(fields)) if fields[i]["type"] == "Delimiter"), len(fields))
        before = sum(f["bits"] for f in fields[:first])
        if variable and (
            mode not in ("Bit Stuffing", "Byte Stuffing") or any(f["bits"] is None for f in fields[last:])
        ):
            raise ValueError("This encoded layout needs the original data widths or generation settings.")
        after = sum(f["bits"] for f in fields[last:])
        width = None if variable else fixed - before - after
        pos = start + before
        if "Stuffing" in mode:
            body, pos = _unstuff(bits, pos, end - after, width, layout)
        else:
            unit = 4 if mode == "ASCII" else 8
            size = 10 if mode in ("UART", "ASCII") else 11
            n = end - after - pos if variable else (width + unit - 1) // unit * size
            body = _serial(bits[pos : pos + n], mode, layout["parity"])
            if width is not None and "1" in body[width:]:
                raise ValueError("Nonzero DLI serial padding.")
            body = body[:width]
            pos += n
        logical = bits[start : start + before] + body + bits[pos : pos + after]
        pos += after
    if pos > end or (length and pos != end) or (len(logical) <= fixed if variable else len(logical) != fixed):
        raise ValueError("Packet size does not match the DLI preset. Check the variant and packet lengths.")
    return logical, pos


def _packet(logical: str, layout: dict, label: str, start: int, pos: int) -> tuple[bytes, dict]:
    packet = int(logical + "0" * (-len(logical) % 8), 2).to_bytes((len(logical) + 7) // 8, "big")
    record = dict(
        wire_start_bit=start,
        wire_bits=pos - start,
        logical_bits=len(logical),
        padding_bits=-len(logical) % 8,
        source="dli",
        protocol="dli",
        valid=bool(label),
        label=None,
        extracted=None,
        reason=None if label else "no_reference_field",
        input_label=None,
    )
    fields = layout["fields"]
    variable = len(logical) - sum(f["bits"] or 0 for f in fields)
    cursor = 0
    selected = layout.get("combined_reference", [label])
    ranges = []
    for field in fields:
        width = field["bits"] or variable
        if field.get("delimiter") and logical[cursor : cursor + width] != field["delimiter"]:
            raise ValueError(f"Delimiter {field['name']} does not match the selected DLI preset.")
        if field["name"] in selected:
            ranges.append((cursor, cursor + width))
        cursor += width
    if label:
        width = sum(b - a for a, b in ranges)
        if not 1 <= width <= 128 or len(ranges) != len(selected):
            raise ValueError("Select a reference field of 1 to 128 bits.")
        value_bits = "".join(logical[a:b] for a, b in ranges)
        value = format(int(value_bits, 2), f"0{(width + 3) // 4}x")
        first, end = ranges[0][0], ranges[-1][1]
        offset = first // 8
        length = (end + 7) // 8 - offset
        record.update(
            name=label,
            label=value,
            extracted=value,
            offset=offset,
            length=length,
            raw_hex=packet[offset : offset + length].hex(),
            start_bit=first,
            bit_length=width,
            basis="logical_packet",
            version="DLI-1",
        )
        if len(ranges) > 1:
            record["bit_ranges"] = ranges
        if first % 8 or width % 8 or end - first != width:
            record["bits"] = [first % 8, end - offset * 8 - 1]
    return packet, record


def load_dli(data: bytes, fmt: str, options: dict) -> Trace:
    """Parse packet output without manufacturing time, direction, or a request pair."""
    try:
        preset = options.get("preset")
        if isinstance(preset, dict):
            definition = describe_preset(preset)
        elif preset:
            definition = preset_catalog().get(preset)
            if not definition:
                raise ValueError("Unknown DLI preset.")
        else:
            definition = dict(
                name="Packet data",
                variants=[
                    dict(
                        id="raw",
                        name="Raw",
                        fields=[dict(name="Packet", type="Data", bits=None)],
                        mode="None",
                    )
                ],
            )
        variants = definition["variants"]
        variant = options.get("variant", variants[0]["id"])
        layout = next((v for v in variants if v["id"] == variant), None)
        if not layout:
            raise ValueError("Choose a valid DLI variant.")
        label = options.get("label", "")
        names = [f["name"] for f in layout["fields"]]
        if not isinstance(label, str):
            raise ValueError("Unknown DLI reference field.")
        if label and label not in names:
            if (
                isinstance(preset, str)
                and preset.startswith("can.")
                and label == "IdentifierA+IdentifierB"
                and "IdentifierB" in names
            ):
                layout = dict(layout, combined_reference=["IdentifierA", "IdentifierB"])
            elif preset == "wifi.ieee802_11.mac" and label == "FrameType+Subtype":
                layout = dict(layout, combined_reference=["FrameType", "Subtype"])
            else:
                raise ValueError("Unknown DLI reference field.")
        bits, lengths, count, padding = _read(data, fmt)
        provided = options.get("lengths", [])
        if provided:
            if not isinstance(provided, list) or len(provided) > MAX_PACKETS:
                raise ValueError("Provide up to 5,000 wire lengths in bits.")
            sizes = [number(n) for n in provided]
            if len(sizes) == 1:
                if count is None and sizes[0] <= padding:
                    raise ValueError("Ambiguous final padding. Supply every packet length or a packet batch.")
                sizes *= number(count or len(bits) // sizes[0], MAX_PACKETS)
            if (count and count != len(sizes)) or lengths != sizes[: len(lengths)]:
                raise ValueError("Supplied wire lengths disagree with the packet result.")
            lengths, count = sizes, len(sizes)
        prefixes = {
            f["name"]: f["length_prefix"]
            for f in layout["fields"]
            if layout["mode"] == "None" and "length_prefix" in f
        }
        schedules = {
            f["name"]: _lengths(*f["random_length"])
            for f in layout["fields"]
            if "random_length" in f and f["name"] not in prefixes
        }
        if (
            provided
            and layout["mode"] == "None"
            and len(schedules) == 1
            and sum(f["bits"] is None for f in layout["fields"]) == 1
        ):
            schedules = {}
        if (
            not count
            and sum(f["bits"] or f.get("random_length", [0])[0] for f in layout["fields"]) < 8
            and padding
        ):
            raise ValueError("Packet boundaries are ambiguous. Supply wire lengths or a packet batch.")
        rows, records, pos = [], [], 0
        while (count is not None and len(rows) < count) or (count is None and pos + padding < len(bits)):
            i = len(rows)
            if i >= MAX_PACKETS:
                raise ValueError("DLI is limited to 5,000 packets.")
            try:
                current = layout
                if schedules or prefixes:
                    widths = {name: next(seq) for name, seq in schedules.items()}
                    for name, prefix in prefixes.items():
                        start = pos + prefix["start"]
                        part = bits[start : start + prefix["width"]]
                        if prefix["mirror"]:
                            part = part[::-1]
                        if prefix["little"] and len(part) % 8 == 0:
                            part = "".join(reversed(re.findall(".{8}", part)))
                        widths[name] = number(int(part, 2) * prefix["scale"])
                    current = dict(
                        layout,
                        fields=[
                            dict(f, bits=widths[f["name"]]) if f["name"] in widths else f
                            for f in layout["fields"]
                        ],
                    )
                logical, end = _decode(bits, pos, lengths[i] if i < len(lengths) else None, current)
                payload, record = _packet(logical, current, label, pos, end)
            except ValueError as exc:
                raise ValueError(f"DLI packet {i + 1}: {exc}") from exc
            records.append(record)
            rows.append(
                Message(
                    i,
                    payload,
                    src="",
                    dst="",
                    direction="unk",
                    session_id=-1,
                    source_ids=(i + 1,),
                    label=record["label"],
                    time_known=False,
                    direction_source="unknown",
                    reconstruction="dli_logical",
                )
            )
            pos = end
        if not rows or len(bits) - pos > padding or "1" in bits[pos:]:
            raise ValueError("Unexpected trailing DLI data. Check packet count, variant and padding.")
        packet_hash = hashlib.sha256()
        for row, record in zip(rows, records):
            packet_hash.update(record["logical_bits"].to_bytes(4, "big"))
            packet_hash.update(row.data)
        meta = dict(
            packet_sha256=packet_hash.hexdigest(),
            name=definition["name"],
            variant=layout["name"],
            variant_id=variant,
            preset=preset if isinstance(preset, str) else None,
            mode=layout["mode"],
            label=label,
            fields=[{k: f[k] for k in ("name", "bits", "type")} for f in layout["fields"]],
            wire_bits=pos,
            file_padding_bits=len(bits) - pos,
            format=fmt,
            layout_sha256=hashlib.sha256(json.dumps(layout, sort_keys=True).encode()).hexdigest(),
        )
        return make_trace(rows, dict(dli=meta, dli_records=records))
    except (TypeError, KeyError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
        raise ValueError("Invalid DLI packet data or preset. Check the JSON structure and lengths.") from exc

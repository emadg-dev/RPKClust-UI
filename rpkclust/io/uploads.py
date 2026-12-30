"""Validate dashboard uploads in memory, without interpreting text as file paths."""

from __future__ import annotations

import base64
import math
import re
from typing import Tuple

from rpkclust.config import Config
from rpkclust.io.dli import load_dli
from rpkclust.io.loader import load_csv, load_hex_lines, load_pcap
from rpkclust.model import Trace

MAX_UPLOAD = 16 * 1024 * 1024


def _validate_hex(text: str) -> None:
    """Check each row before loading a user-supplied trace."""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "," in line or "\t" in line:
            parts = [s.strip() for s in line.split("\t" if "\t" in line else ",")]
            try:
                if (
                    len(parts) not in (6, 7)
                    or not math.isfinite(float(parts[0]))
                    or not all(parts[1:3])
                    or not all(0 <= int(p) <= 65535 for p in parts[3:5])
                ):
                    raise ValueError
            except ValueError:
                raise ValueError(f"Line {number} needs time,src,dst,sport,dport,hex[,label].") from None
            payload = "".join(parts[5].split())
        else:
            tokens = re.sub(r"^[mM]\d+[\s:]+", "", line).split()
            if tokens and not re.fullmatch("[0-9a-fA-F]+", tokens[-1]):
                tokens.pop()
            payload = "".join(tokens)
        if not payload or len(payload) % 2 or not re.fullmatch("[0-9a-fA-F]+", payload):
            raise ValueError(f"Line {number} needs complete hex bytes, optionally followed by a label.")


def load_upload(spec: dict, config: Config) -> Tuple[Trace, bytes]:
    """Validate the upload and retain the original bytes for hashing."""
    fmt = spec.get("format")
    data = (
        spec["text"].encode("utf-8")
        if fmt in ("hex", "dli-hex", "dli-json") and "text" in spec
        else base64.b64decode(spec.get("base64", ""), validate=True)
    )
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError("Choose a non-empty file of at most 16 MiB.")
    if fmt in ("dli-bin", "dli-hex", "dli-json"):
        if spec.get("protocol"):
            raise ValueError("Select a DLI reference field instead of a network decoder.")
        return load_dli(data, fmt, spec.get("dli", {})), data
    if fmt == "pcap":
        return load_pcap(data, config, protocol=spec.get("protocol") or ""), data
    if fmt == "csv":
        return load_csv(data, config, strict=True), data
    if fmt == "hex":
        text = data.decode("utf-8-sig")
        _validate_hex(text)
        return load_hex_lines(text, config, literal=True), data
    raise ValueError("Choose a PCAP, PCAPNG, hex text or CSV file.")

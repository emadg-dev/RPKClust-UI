"""Evaluation fields relative to each selected link-layer PDU."""

from __future__ import annotations

from typing import Optional

from rpkclust.io.linklayer import PPP_CODES, ethernet_type, ppp_field
from rpkclust.model import Message


def _field(name: str, offset: int, length: int = 1, mask: Optional[int] = None) -> dict:
    spec = {"name": name, "offset": offset, "length": length, "region": "FOR"}
    if mask is not None:
        # Bit coordinates in the dashboard are MSB first, inclusive.
        first = 8 - mask.bit_length()
        width = mask.bit_count()
        spec.update(
            mask=mask, bits=(first, first + width - 1), start_bit=offset * 8 + first, bit_length=width
        )
    return spec


LINK_FIELDS = {
    "wifi": _field("802.11 type and subtype", 0, mask=0xFC),
    "wpan": _field("802.15.4 frame type", 0, mask=0x07),
    "epl": _field("POWERLINK message type", 0, mask=0x7F),
    "ethercat": _field("EtherCAT first datagram command", 2),
    "ethernet": _field("Outer EtherType", 12, 2),
    "vlan": _field("Innermost VLAN EtherType", 16, 2),
    "snap": _field("Cisco SNAP protocol ID", 3, 2),
    "arp": _field("ARP operation", 6, 2),
    "stp": _field("BPDU type", 3),
    "vtp": _field("VTP message code", 1),
    "udld": _field("UDLD opcode", 0, mask=0x1F),
    "chdlc": _field("Cisco HDLC protocol", 2, 2),
    "ppp": _field("PPP protocol", 2, 2),
    "pppoe": _field("PPPoE discovery code", 1),
    **{p: _field(f"{p.upper()} code", 0) for p in PPP_CODES},
}


def ethercat_spans(data: bytes) -> list[tuple[int, int]]:
    """Validate the EtherCAT frame length and the full datagram chain, including WKC."""
    header = int.from_bytes(data[:2], "little")
    if header >> 12 != 1 or header & 0x7FF != len(data) - 2:
        return []
    start = 2
    spans = []
    while start < len(data):
        # 10-byte header, 11-bit data length and two-byte working counter.
        flags = int.from_bytes(data[start + 6 : start + 8], "little")
        end = start + 12 + (flags & 0x7FF)
        if end > len(data) or bool(flags & 0x8000) != (end < len(data)):
            return []
        spans.append((start, end))
        start = end
    return spans


def validate_link_field(p: str, message: Message, record: dict) -> Optional[str]:
    """Resolve variable field locations and reject malformed headers before scoring."""
    d = message.data
    n = len(d)
    if p == "wifi":
        if n < 10 or d[0] & 3:
            return "invalid_wifi_header"
        kind, subtype = (d[0] >> 2) & 3, d[0] >> 4
        if kind == 3 or (kind == 1 and subtype == 6):
            return "unsupported_wifi_extension"
        if kind != 1 and n < 24:
            return "short_wifi_header"
    elif p == "wpan":
        if n < 2 or (not d[1] & 1 and n < 3):
            return "short_wpan_header"
    elif p == "epl":
        if n < 3:
            return "short_powerlink_header"
    elif p == "ethercat":
        if message.reconstruction == "ethercat_datagram":
            record.update(offset=0, name="EtherCAT datagram command")
        elif not ethercat_spans(d):
            return "invalid_ethercat_chain"
    elif p in ("ethernet", "vlan"):
        try:
            pos, kind = ethernet_type(d)
        except ValueError as exc:
            return str(exc)
        if p == "vlan":
            if pos == 12 or kind < 1536:
                return "missing_vlan_ethertype"
            record["offset"] = pos
        elif int.from_bytes(d[12:14], "big") < 1536:
            return "not_ethernet_ii"
    elif p == "snap":
        if n < 5 or d[:3] != b"\0\0\x0c":
            return "invalid_cisco_snap"
    elif p == "arp":
        if n < 8 or not d[4] or not d[5] or n < 8 + 2 * (d[4] + d[5]):
            return "invalid_arp_addresses"
    elif p == "stp":
        if n < 4 or d[:2] != b"\0\0" or n < {0: 35, 2: 36, 128: 4}.get(d[3], 4):
            return "invalid_bpdu"
    elif p == "vtp":
        if n < 36 or d[0] not in (1, 2, 3) or d[3] > 32:
            return "invalid_vtp_header"
    elif p == "udld":
        if n < 4 or d[0] >> 5 != 1:
            return "invalid_udld_header"
    elif p == "chdlc":
        if n < 4 or d[0] not in (0x0F, 0x8F) or d[1] != 0:
            return "invalid_chdlc_header"
    elif p == "ppp":
        try:
            record["offset"], record["length"] = ppp_field(d)
        except ValueError as exc:
            return str(exc)
    elif p == "pppoe":
        if n < 6 or d[0] != 0x11 or not d[1] or int.from_bytes(d[4:6], "big") != n - 6:
            return "invalid_pppoe_discovery"
    elif p in PPP_CODES:
        if n < 4 or not 4 <= int.from_bytes(d[2:4], "big") <= n:
            return "invalid_control_length"
        if p == "eap" and (d[0] not in (1, 2, 3, 4) or (d[0] <= 2 and int.from_bytes(d[2:4], "big") < 5)):
            return "invalid_eap_header"
    return None


def link_label(protocol: str, raw: bytes, field: dict) -> str:
    """Canonical hex labels, retaining the original wire bytes separately."""
    if protocol == "wifi":
        # Wireshark packs type in the upper nibble and subtype in the lower.
        return f"{((raw[0] & 0x0C) << 2) | (raw[0] >> 4):02x}"
    if protocol == "ppp":
        return raw.hex().zfill(4)
    if "mask" in field:
        return f"{raw[0] & field['mask']:02x}"
    return raw.hex()

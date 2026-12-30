"""Select native link-layer PDUs without assuming IP, transport ports or client roles."""

from __future__ import annotations

VLAN_TAGS = {0x8100, 0x88A8}
ETHERTYPES = {
    "arp": 0x0806,
    "eap": 0x888E,
    "wpan": 0x809A,
    "epl": 0x88AB,
    "ethercat": 0x88A4,
    "pppoe": 0x8863,
}
PPP_CODES = {"lcp": 0xC021, "ipcp": 0x8021, "ipv6cp": 0x8057, "cdpcp": 0x8207, "eap": 0xC227}
CISCO_PIDS = {"stp": 0x010B, "udld": 0x0111, "vtp": 0x2003}
LINK_PROTOCOLS = (
    set(ETHERTYPES)
    | set(PPP_CODES)
    | set(CISCO_PIDS)
    | {
        "ethernet",
        "vlan",
        "snap",
        "ppp",
        "chdlc",
        "wifi",
    }
)


def ethernet_type(frame: bytes) -> tuple[int, int]:
    """Return the innermost type/length offset and value after all VLAN tags."""
    pos = 12
    while pos + 2 <= len(frame):
        value = int.from_bytes(frame[pos : pos + 2], "big")
        if value not in VLAN_TAGS:
            return pos, value
        pos += 4
    raise ValueError("short_ethernet_or_vlan")


def ppp_field(data: bytes) -> tuple[int, int]:
    """Locate PPP Protocol, including Address/Control and Protocol field compression."""
    pos = 2 if data.startswith(b"\xff\x03") else 0
    if len(data) <= pos:
        raise ValueError("short_ppp")
    width = 1 if data[pos] & 1 else 2
    if len(data) < pos + width or not data[pos + width - 1] & 1:
        raise ValueError("invalid_ppp_protocol")
    return pos, width


def _ppp(data: bytes, protocol: str) -> int:
    if protocol == "ppp":
        return 0
    pos, width = ppp_field(data)
    if int.from_bytes(data[pos : pos + width], "big") != PPP_CODES.get(protocol):
        raise ValueError("other_protocol")
    return pos + width


def _ethernet(frame: bytes, protocol: str) -> tuple[int, int]:
    pos, kind = ethernet_type(frame)
    start = pos + 2
    end = len(frame)
    if protocol == "ethernet":
        if int.from_bytes(frame[12:14], "big") < 1536:
            raise ValueError("not_ethernet_ii")
        return 0, end
    if protocol == "vlan" and pos > 12 and kind >= 1536:
        return 0, end
    if kind <= 1500 and (protocol in CISCO_PIDS or protocol == "snap"):
        # 802.3 length excludes the MAC pad. STP may use LLC or Cisco PVST+ SNAP.
        end = start + kind
        if end > len(frame):
            raise ValueError("short_802_3")
        llc = frame[start:end]
        if protocol == "stp" and llc.startswith(b"\x42\x42\x03"):
            return start + 3, end
        if llc.startswith(b"\xaa\xaa\x03\x00\x00\x0c") and len(llc) >= 8:
            if protocol == "snap":
                return start + 3, end
            if int.from_bytes(llc[6:8], "big") == CISCO_PIDS.get(protocol):
                return start + 8, end
        raise ValueError("other_protocol")
    if kind == 0x8864 and (protocol == "ppp" or protocol in PPP_CODES):
        if frame[start : start + 2] != b"\x11\x00" or start + 6 > end:
            raise ValueError("bad_pppoe_session")
        start += 6
        end = start + int.from_bytes(frame[start - 2 : start], "big")
        if end > len(frame):
            raise ValueError("short_pppoe_session")
        return start + _ppp(frame[start:end], protocol), end
    if ETHERTYPES.get(protocol) != kind:
        raise ValueError("other_protocol")
    # Discard Ethernet padding only when the PDU carries its own size.
    d = frame[start:]
    if protocol == "eap":
        if len(d) < 4 or d[0] not in (1, 2, 3) or d[1] != 0:
            raise ValueError("not_eap_packet")
        start += 4
        end = start + int.from_bytes(d[2:4], "big")
    elif protocol == "arp" and len(d) >= 8:
        end = start + 8 + 2 * (d[4] + d[5])
    elif protocol == "pppoe" and len(d) >= 6:
        end = start + 6 + int.from_bytes(d[4:6], "big")
    elif protocol == "ethercat" and len(d) >= 2:
        end = start + 2 + (int.from_bytes(d[:2], "little") & 0x7FF)
    if end > len(frame):
        raise ValueError("truncated_link_payload")
    return start, end


def link_payload(frame: bytes, link: int, protocol: str) -> tuple[int, int]:
    """Return a half-open PDU span in captured bytes or a diagnostic skip reason."""
    if link == 1:
        start, end = _ethernet(frame, protocol)
    elif link in (9, 50) and (protocol == "ppp" or protocol in PPP_CODES):
        start, end = _ppp(frame, protocol), len(frame)
    elif link == 104 and protocol == "chdlc":
        start, end = 0, len(frame)
    elif link in (105, 127) and protocol == "wifi":
        start, end = 0, len(frame)
        if link == 127:
            start = int.from_bytes(frame[2:4], "little")
            if not 8 <= start <= end or frame[0] != 0:
                raise ValueError("invalid_radiotap")
    elif link in (195, 230) and protocol == "wpan":
        start, end = 0, len(frame)
    else:
        raise ValueError("unsupported_link_for_protocol")
    if start >= end:
        raise ValueError("empty_link_payload")
    return start, end

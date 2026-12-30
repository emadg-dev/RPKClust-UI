"""
Datasets and Sources catalog for RPKClust.
Organizes datasets from NetPlier benchmark, Real ICS Traffic, and BinaryInferno sources,
plus ITI industrial test captures and link-layer PCAPs.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from rpkclust.eval.ground_truth import PAPER_B, field_spec
from rpkclust.io.loader import _frames
from typing import Dict, Any, Optional

SOURCES = {
    "netplier": {
        "id": "netplier",
        "name": "NetPlier Official Benchmark",
        "short_name": "NetPlier",
        "citation": "Ye et al., IEEE S&P / USENIX Sec",
        "url": "https://github.com/yapengye/NetPlier/tree/master/data",
        "badge": "Official Benchmark",
        "color": "indigo",
        "description": "The official benchmark dataset from the NetPlier repository, covering the 7 supported protocols (Modbus, DNP3, DHCP, TFTP, NTP, SMB, SMB2).",
        "datasets": [
            {
                "id": "modbus",
                "name": "Modbus TCP",
                "protocol": "modbus",
                "file": "data/netplier/modbus_100.pcap",
                "category": "SCADA / Industrial",
                "packets": 100,
                "header_len": 8,
                "description": "Standard Modbus TCP request/response frames querying holding registers and coils."
            },
            {
                "id": "dnp3",
                "name": "DNP3 SCADA",
                "protocol": "dnp3",
                "file": "data/netplier/dnp3_100.pcap",
                "category": "Electric Utility SCADA",
                "packets": 114,
                "header_len": 13,
                "description": "Distributed Network Protocol 3 telemetry and control between master and outstation RTUs."
            },
            {
                "id": "dhcp",
                "name": "DHCP (BOOTP)",
                "protocol": "dhcp",
                "file": "data/netplier/dhcp_100.pcap",
                "category": "Network Infrastructure",
                "packets": 100,
                "header_len": 240,
                "description": "Dynamic Host Configuration Protocol discover/offer/request/ack exchanges."
            },
            {
                "id": "tftp",
                "name": "TFTP",
                "protocol": "tftp",
                "file": "data/netplier/tftp_100.pcap",
                "category": "File Transfer",
                "packets": 100,
                "header_len": 2,
                "description": "Trivial File Transfer Protocol RRQ, WRQ, DATA, ACK, and ERROR message packets."
            },
            {
                "id": "ntp",
                "name": "NTP Time Sync",
                "protocol": "ntp",
                "file": "data/netplier/ntp_100.pcap",
                "category": "Time Synchronization",
                "packets": 100,
                "header_len": 48,
                "description": "Network Time Protocol packets with client, server, and symmetric active synchronization modes."
            },
            {
                "id": "smb",
                "name": "SMBv1",
                "protocol": "smb",
                "file": "data/netplier/smb_100.pcap",
                "category": "Storage / File Sharing",
                "packets": 100,
                "header_len": 32,
                "description": "Server Message Block version 1 commands (Negotiate, Session Setup, Tree Connect, Trans2)."
            },
            {
                "id": "smb2",
                "name": "SMBv2",
                "protocol": "smb2",
                "file": "data/netplier/smb2_100.pcap",
                "category": "Storage / File Sharing",
                "packets": 100,
                "header_len": 64,
                "description": "SMBv2 multi-credit protocol commands including Create, Close, Read, Write, and Ioctl."
            }
        ]
    }
,
    "icsreal": {
        "id": "icsreal",
        "name": "Real ICS Traffic",
        "short_name": "ICS Real",
        "citation": "ICS-Security-Tools",
        "url": "https://github.com/ICS-Security-Tools",
        "badge": "Real ICS",
        "color": "sky",
        "description": "Real ICS protocol captures from the ICS-Security-Tools repository and other public traffic sources, covering all 7 supported protocols with larger, more diverse message volumes.",
        "datasets": [
            {
                "id": "modbus",
                "name": "Modbus TCP (Real)",
                "protocol": "modbus",
                "file": "data/icsreal/modbus.pcap",
                "category": "SCADA / Industrial",
                "packets": 39971,
                "header_len": 8,
                "description": "Real Modbus TCP traffic with diverse function codes from ICS-Security-Tools."
            },
            {
                "id": "dnp3",
                "name": "DNP3 SCADA (Real)",
                "protocol": "dnp3",
                "file": "data/icsreal/dnp3.pcap",
                "category": "Electric Utility SCADA",
                "packets": 214,
                "header_len": 13,
                "description": "Real DNP3 telemetry and control traffic between master and outstation RTUs."
            },
            {
                "id": "dhcp",
                "name": "DHCP (Real)",
                "protocol": "dhcp",
                "file": "data/icsreal/dhcp.pcap",
                "category": "Network Infrastructure",
                "packets": 100,
                "header_len": 240,
                "description": "Real DHCP discover/offer/request/ack exchanges."
            },
            {
                "id": "tftp",
                "name": "TFTP (Real)",
                "protocol": "tftp",
                "file": "data/icsreal/tftp.pcap",
                "category": "File Transfer",
                "packets": 100,
                "header_len": 2,
                "description": "Real TFTP RRQ, WRQ, DATA, ACK, and ERROR message packets."
            },
            {
                "id": "ntp",
                "name": "NTP Time Sync (Real)",
                "protocol": "ntp",
                "file": "data/icsreal/ntp.pcap",
                "category": "Time Synchronization",
                "packets": 100,
                "header_len": 48,
                "description": "Real NTP packets with client, server, and symmetric active synchronization modes."
            },
            {
                "id": "smb",
                "name": "SMBv1 (Real)",
                "protocol": "smb",
                "file": "data/icsreal/smb.pcap",
                "category": "Storage / File Sharing",
                "packets": 100,
                "header_len": 32,
                "description": "Real SMBv1 commands (Negotiate, Session Setup, Tree Connect, Trans2)."
            },
            {
                "id": "smb2",
                "name": "SMBv2 (Real)",
                "protocol": "smb2",
                "file": "data/icsreal/smb2.pcap",
                "category": "Storage / File Sharing",
                "packets": 100,
                "header_len": 64,
                "description": "Real SMBv2 multi-credit protocol commands including Create, Close, Read, Write, and Ioctl."
            }
        ]
    },
    "iti": {
        "id": "iti",
        "name": "ITI · Industrial test captures",
        "short_name": "ITI",
        "citation": "ITI / ICS-Security-Tools contributors · CC BY 4.0 · HART-IP filtered",
        "url": "https://github.com/ITI/ICS-Security-Tools/tree/9b826091e7ba3fbdd5997d31e116f29e09cbbb48/pcaps",
        "badge": "Test captures",
        "color": "teal",
        "description": "HART-IP exchanges and Modbus TCP protocol tests, including exception responses.",
        "datasets": [
            {
                "id": "hartip",
                "name": "HART-IP · Session and device traffic",
                "protocol": "hartip",
                "file": "data/iti/hart_ip.pcap",
                "category": "Industrial instrumentation",
                "packets": 48,
                "header_len": 8,
                "description": "HART-IP v1 only. Labels combine message type and message ID.",
            },
            {
                "id": "modbus_part1",
                "name": "Modbus TCP · Function tests",
                "protocol": "modbus",
                "file": "data/iti/modbus_test_data_part1.pcap",
                "category": "Industrial testing",
                "packets": 118,
                "header_len": 8,
                "description": "Function and exception examples with some invalid or incomplete frames.",
            },
            {
                "id": "modbus_part2",
                "name": "Modbus TCP · Function code sweep",
                "protocol": "modbus",
                "file": "data/iti/modbus_test_data_part2.pcap",
                "category": "Industrial testing",
                "packets": 350,
                "header_len": 8,
                "description": "High-cardinality stress test. Select 500 messages to include all 281 payloads.",
            },
        ],
    },
    "binaryinferno": {
        "id": "binaryinferno",
        "name": "BinaryInferno Dataset",
        "short_name": "BinaryInferno",
        "citation": "BinaryInferno Project",
        "url": "https://github.com/binaryinferno/binaryinferno",
        "badge": "BinaryInferno",
        "color": "emerald",
        "description": "BinaryInferno protocol datasets from the BinaryInferno project, covering 9 protocols across 3 message counts (100, 500, 1000). Messages are stored as hex strings, one per line.",
        "datasets": [
            {
                "id": "bgp_100",
                "name": "BGP (100 msgs)",
                "protocol": "bgp",
                "file": "data/binaryinferno/100/bgp.txt.input",
                "category": "Routing / BGP",
                "packets": 100,
                "header_len": 19,
                "description": "BGP Open, Update, Notification, Keepalive messages."
            },
            {
                "id": "dhcp_100",
                "name": "DHCP (100 msgs)",
                "protocol": "dhcp",
                "file": "data/binaryinferno/100/dhcp.txt.input",
                "category": "Network Infrastructure",
                "packets": 100,
                "header_len": 240,
                "description": "DHCP discover/offer/request/ack exchanges."
            },
            {
                "id": "dnp3_100",
                "name": "DNP3 (100 msgs)",
                "protocol": "dnp3",
                "file": "data/binaryinferno/100/dnp3.txt.input",
                "category": "Electric Utility SCADA",
                "packets": 100,
                "header_len": 13,
                "description": "DNP3 telemetry and control between master and outstation RTUs."
            },
            {
                "id": "mavlink_100",
                "name": "MAVLink (100 msgs)",
                "protocol": "mavlink",
                "file": "data/binaryinferno/100/mavlink.txt.input",
                "category": "UAV / Robotics",
                "packets": 100,
                "header_len": 8,
                "description": "MAVLink v1/v2 messages from UAV telemetry."
            },
            {
                "id": "modbus_100",
                "name": "Modbus TCP (100 msgs)",
                "protocol": "modbus",
                "file": "data/binaryinferno/100/modbus.txt.input",
                "category": "SCADA / Industrial",
                "packets": 100,
                "header_len": 8,
                "description": "Modbus TCP request/response frames querying holding registers and coils."
            },
            {
                "id": "ntp48_100",
                "name": "NTP (100 msgs)",
                "protocol": "ntp",
                "file": "data/binaryinferno/100/ntp48.txt.input",
                "category": "Time Synchronization",
                "packets": 100,
                "header_len": 48,
                "description": "NTP packets with client, server, and symmetric active modes."
            },
            # BinaryInferno SMB has no NetBIOS header
            {
                "id": "smb_100",
                "name": "SMBv1 (100 msgs)",
                "protocol": "smb",
                "file": "data/binaryinferno/100/smb.txt.input",
                "category": "Storage / File Sharing",
                "packets": 100,
                "header_len": 28,
                "description": "SMBv1 commands (Negotiate, Session Setup, Tree Connect, Trans2)."
            },
            # BinaryInferno SMB has no NetBIOS header
            # BinaryInferno SMB has no NetBIOS header
            {
                "id": "smb2_100",
                "name": "SMBv2 (100 msgs)",
                "protocol": "smb2",
                "file": "data/binaryinferno/100/smb2.txt.input",
                "category": "Storage / File Sharing",
                "packets": 100,
                "header_len": 60,
                "description": "SMBv2 multi-credit protocol commands."
            },
            {
                "id": "bgp_500",
                "name": "BGP (500 msgs)",
                "protocol": "bgp",
                "file": "data/binaryinferno/500/bgp.txt.input",
                "category": "Routing / BGP",
                "packets": 500,
                "header_len": 19,
                "description": "BGP Open, Update, Notification, Keepalive messages."
            },
            {
                "id": "dhcp_500",
                "name": "DHCP (500 msgs)",
                "protocol": "dhcp",
                "file": "data/binaryinferno/500/dhcp.txt.input",
                "category": "Network Infrastructure",
                "packets": 500,
                "header_len": 240,
                "description": "DHCP discover/offer/request/ack exchanges."
            },
            {
                "id": "dnp3_500",
                "name": "DNP3 (500 msgs)",
                "protocol": "dnp3",
                "file": "data/binaryinferno/500/dnp3.txt.input",
                "category": "Electric Utility SCADA",
                "packets": 500,
                "header_len": 13,
                "description": "DNP3 telemetry and control between master and outstation RTUs."
            },
            {
                "id": "mavlink_500",
                "name": "MAVLink (500 msgs)",
                "protocol": "mavlink",
                "file": "data/binaryinferno/500/mavlink.txt.input",
                "category": "UAV / Robotics",
                "packets": 500,
                "header_len": 8,
                "description": "MAVLink v1/v2 messages from UAV telemetry."
            },
            {
                "id": "modbus_500",
                "name": "Modbus TCP (500 msgs)",
                "protocol": "modbus",
                "file": "data/binaryinferno/500/modbus.txt.input",
                "category": "SCADA / Industrial",
                "packets": 500,
                "header_len": 8,
                "description": "Modbus TCP request/response frames querying holding registers and coils."
            },
            {
                "id": "ntp48_500",
                "name": "NTP (500 msgs)",
                "protocol": "ntp",
                "file": "data/binaryinferno/500/ntp48.txt.input",
                "category": "Time Synchronization",
                "packets": 500,
                "header_len": 48,
                "description": "NTP packets with client, server, and symmetric active modes."
            },
            # BinaryInferno SMB has no NetBIOS header
            {
                "id": "smb_500",
                "name": "SMBv1 (500 msgs)",
                "protocol": "smb",
                "file": "data/binaryinferno/500/smb.txt.input",
                "category": "Storage / File Sharing",
                "packets": 500,
                "header_len": 28,
                "description": "SMBv1 commands (Negotiate, Session Setup, Tree Connect, Trans2)."
            },
            # BinaryInferno SMB has no NetBIOS header
            {
                "id": "smb2_500",
                "name": "SMBv2 (500 msgs)",
                "protocol": "smb2",
                "file": "data/binaryinferno/500/smb2.txt.input",
                "category": "Storage / File Sharing",
                "packets": 500,
                "header_len": 60,
                "description": "SMBv2 multi-credit protocol commands."
            },
            {
                "id": "bgp_1000",
                "name": "BGP (1000 msgs)",
                "protocol": "bgp",
                "file": "data/binaryinferno/1000/bgp.txt.input",
                "category": "Routing / BGP",
                "packets": 1000,
                "header_len": 19,
                "description": "BGP Open, Update, Notification, Keepalive messages."
            },
            {
                "id": "dhcp_1000",
                "name": "DHCP (1000 msgs)",
                "protocol": "dhcp",
                "file": "data/binaryinferno/1000/dhcp.txt.input",
                "category": "Network Infrastructure",
                "packets": 1000,
                "header_len": 240,
                "description": "DHCP discover/offer/request/ack exchanges."
            },
            {
                "id": "dnp3_1000",
                "name": "DNP3 (1000 msgs)",
                "protocol": "dnp3",
                "file": "data/binaryinferno/1000/dnp3.txt.input",
                "category": "Electric Utility SCADA",
                "packets": 1000,
                "header_len": 13,
                "description": "DNP3 telemetry and control between master and outstation RTUs."
            },
            {
                "id": "mavlink_1000",
                "name": "MAVLink (1000 msgs)",
                "protocol": "mavlink",
                "file": "data/binaryinferno/1000/mavlink.txt.input",
                "category": "UAV / Robotics",
                "packets": 1000,
                "header_len": 8,
                "description": "MAVLink v1/v2 messages from UAV telemetry."
            },
            {
                "id": "modbus_1000",
                "name": "Modbus TCP (1000 msgs)",
                "protocol": "modbus",
                "file": "data/binaryinferno/1000/modbus.txt.input",
                "category": "SCADA / Industrial",
                "packets": 1000,
                "header_len": 8,
                "description": "Modbus TCP request/response frames querying holding registers and coils."
            },
            {
                "id": "ntp48_1000",
                "name": "NTP (1000 msgs)",
                "protocol": "ntp",
                "file": "data/binaryinferno/1000/ntp48.txt.input",
                "category": "Time Synchronization",
                "packets": 1000,
                "header_len": 48,
                "description": "NTP packets with client, server, and symmetric active modes."
            },
            # BinaryInferno SMB has no NetBIOS header
            {
                "id": "smb_1000",
                "name": "SMBv1 (1000 msgs)",
                "protocol": "smb",
                "file": "data/binaryinferno/1000/smb.txt.input",
                "category": "Storage / File Sharing",
                "packets": 1000,
                "header_len": 28,
                "description": "SMBv1 commands (Negotiate, Session Setup, Tree Connect, Trans2)."
            },
            {
                "id": "smb2_1000",
                "name": "SMBv2 (1000 msgs)",
                "protocol": "smb2",
                "file": "data/binaryinferno/1000/smb2.txt.input",
                "category": "Storage / File Sharing",
                "packets": 1000,
                "header_len": 64,
                "description": "SMBv2 multi-credit protocol commands."
            }
        ],
    },
    "linklayer": {
        "id": "linklayer",
        "name": "Link layer · Wired, wireless and industrial",
        "short_name": "Link layer",
        "citation": "Wireshark SampleCaptures · PacketLife · Johannes Weber (CCNP SWITCH lab)",
        "url": "https://wiki.wireshark.org/SampleCaptures",
        "badge": "Layer 2",
        "color": "teal",
        "description": "Native frames and protocol-specific views. See data/linklayer for sources and filters.",
        "datasets": [
            {
                "id": p,
                "name": name,
                "protocol": p,
                "file": f"data/linklayer/{p}.pcap",
                "category": "Link layer",
                "packets": count,
                "description": field_spec(p)["name"],
            }
            for p, name, count in [
                ("wifi", "Wi-Fi · 802.11s mesh", 780),
                ("wpan", "IEEE 802.15.4 · Zigbee traffic", 155),
                ("epl", "Ethernet POWERLINK", 1001),
                ("ethercat", "EtherCAT · Boot sequence", 986),
                ("ethernet", "Ethernet II · Untagged", 23),
                ("vlan", "802.1Q · Tagged Ethernet II", 1412),
                ("snap", "LLC/SNAP · Cisco PID", 2290),
                ("arp", "ARP · Tagged Ethernet", 7),
                ("vtp", "VLAN Trunking Protocol", 5),
                ("stp", "Spanning Tree · Configuration and TCN", 5),
                ("udld", "Unidirectional Link Detection", 29),
                ("chdlc", "Cisco HDLC", 38),
                ("ppp", "Point-to-Point Protocol", 52),
                ("lcp", "PPP · Link Control Protocol", 28),
                ("cdpcp", "PPP · Cisco Discovery Control Protocol", 7),
                ("eap", "EAP over 802.1X", 7),
                ("pppoe", "PPPoE · Discovery", 4),
                ("ipcp", "PPP · IPv4 Control Protocol", 6),
                ("ipv6cp", "PPP · IPv6 Control Protocol", 4),
            ]
        ],
    },
}


for _source in SOURCES.values():
    for _d in _source["datasets"]:
        _p = _d["protocol"]
        _d["true_keyword"] = field_spec(_p, 0 if _source["id"] == "binaryinferno" else 4)
        _d["keyword_field"] = _d["true_keyword"]["name"]
        _d["expected_B"] = PAPER_B.get(_p, (None,))[0]


def get_catalog() -> Dict[str, Any]:
    """Return all sources and their datasets with live file status."""
    catalog, originals = {}, {}
    for src_id, src in SOURCES.items():
        src_copy = dict(src)
        datasets = []
        for d in src["datasets"]:
            d_copy = dict(d)
            file_path = d["file"]
            d_copy["exists"] = os.path.exists(file_path)
            d_copy["file_size_kb"] = round(os.path.getsize(file_path) / 1024, 1) if os.path.exists(file_path) else 0
            if d_copy["exists"]:
                data = Path(file_path).read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                d_copy["sha256"] = digest
                d_copy["duplicate_of"] = originals.get(digest)
                originals.setdefault(digest, file_path)
                d_copy["packets"] = (sum(1 for _ in _frames(data)) if file_path.endswith(".pcap")
                                     else sum(bool(l.strip()) for l in data.splitlines()))
            datasets.append(d_copy)
        src_copy["datasets"] = datasets
        catalog[src_id] = src_copy
    return catalog

def resolve_dataset(source_id: Optional[str], dataset_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Find dataset by source_id and dataset_id, or search across sources."""
    sources = [SOURCES[source_id]] if source_id in SOURCES else ([] if source_id else SOURCES.values())
    for src in sources:
        for d in src["datasets"]:
            if d["id"] == dataset_id:
                return d
    return None

"""Rebuild the link-layer PCAPs with Python and TShark. No network use at run time."""

from __future__ import annotations

import gzip
import hashlib
import io
import shutil
import subprocess
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

WIKI = "https://wiki.wireshark.org/uploads/__moin_import__/attachments/SampleCaptures/"
PACKETLIFE = "https://raw.githubusercontent.com/epiecs/packetlife-backup/4a77a47e71d48b40faafac6a84589fdcc496fab1/pcaps/"
LAB = "https://weberblog.net/wp-content/uploads/2017/03/CCNP-SWITCH-final.zip"

# SHA-256 of each download, followed by capture names and display filters.
# Keep original link headers. No decoded fields are written into the packets.
SOURCES = {
    WIKI + "mesh.pcap": (
        "fc5e5aaf9830436354d97ce91251a050cd814f53d5025175bf44a728fae398d0",
        {"wifi": ""},
    ),
    WIKI + "sample_control4_2012-03-24.pcap": (
        "73e3e3a7ae90a746c6cd34173844f3f2c0c9beab738e05bef31efbe734ada1c2",
        {"wpan": ""},
    ),
    WIKI + "epl.cap.gz": (
        "d91a96ba0adfdbceae24d979d4ae2152ae3a08c0b9fe38e960e8bd3774309823",
        {"epl": ""},
    ),
    WIKI + "ethercat.cap.gz": (
        "67b032932255ae49b792cc14f0ed40ee00354957ba977bc689a1c6bd8f4a507f",
        {"ethercat": ""},
    ),
    LAB: (
        "4274c8c61bcfb3ade0557535164afceb7fce47c59601dbfb85059909d5ff8f32",
        {
            "ethernet": "eth.type && !vlan",
            "vlan": "vlan.etype",
            "snap": "llc.oui == 0x00000c",
            "arp": "arp",
            "vtp": "vtp",
        },
    ),
    PACKETLIFE + "STP-TCN-TCAck.pcapng.cap": (
        "20e09f62c9f2784cac0411088c59968818f98a222d2ef286d7cd855ebd26a1ce",
        {"stp": "stp"},
    ),
    PACKETLIFE + "UDLD.cap": (
        "ee41749b5314947fe2725a1fe1001bf7c8a3411188a5022c8b2f4b3e6b0bfbaf",
        {"udld": ""},
    ),
    PACKETLIFE + "HDLC.cap": (
        "f073ffd170df87c69704c03619689e38f61fe3ba147c8d3f5155147378bb2cde",
        {"chdlc": ""},
    ),
    PACKETLIFE + "802.1X.cap": (
        "b54f75f6302e0be0c9538399d21fd83595d1dda35c990b0177443b26695e4172",
        {"eap": ""},
    ),
    PACKETLIFE + "PPP_EAP.cap": (
        "26118a147e912ab31272fbf8ae95c8725a06232267d3e9f25c32b3898bde6db7",
        {"ppp": "", "lcp": "ppp.protocol == 0xc021", "cdpcp": "ppp.protocol == 0x8207"},
    ),
    PACKETLIFE + "PPPoE_Dual-Stack_IPv4_IPv6-with_DHCPv6.cap": (
        "7be25659357f12c47ba02221d531176728bc189ea3cde623923d0fe52a079f8b",
        {"pppoe": "pppoed", "ipcp": "ppp.protocol == 0x8021", "ipv6cp": "ppp.protocol == 0x8057"},
    ),
}


def main() -> None:
    """Fetch pinned captures and write each protocol view next to this script."""
    tshark = shutil.which("tshark") or "C:/Program Files/Wireshark/tshark.exe"
    for url, (digest, filters) in SOURCES.items():
        with urlopen(url, timeout=45) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected download digest for {url}")
        if url == LAB:
            with ZipFile(io.BytesIO(data)) as archive:
                data = archive.read("CCNP-SWITCH-final.pcap")
        if url.endswith(".gz"):
            data = gzip.decompress(data)
        for protocol, expression in filters.items():
            capture = data
            if expression:
                capture = subprocess.check_output(
                    [tshark, "-n", "-r", "-", "-Y", expression, "-F", "pcap", "-w", "-"], input=data
                )
            if len(capture) <= 24:
                raise ValueError(f"No packets for {protocol}")
            path = Path(__file__).with_name(protocol + ".pcap")
            path.write_bytes(capture)
            print(path.name, hashlib.sha256(capture).hexdigest(), flush=True)


if __name__ == "__main__":
    main()

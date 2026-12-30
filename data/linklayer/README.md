# Link-layer benchmark

The 19 PCAP files are protocol views of 11 public captures. The same source frame can appear in more than one view. For example, the ARP frames are also part of the VLAN sample, VTP is part of SNAP, and the LCP and CDPCP samples come from the PPP trace. Count these as separate tasks when comparing algorithms. They are unsuitable as independent training and test splits.

## Provenance

| Collection | Original captures | Views |
|---|---|---|
| [Wireshark SampleCaptures](https://wiki.wireshark.org/SampleCaptures) | `mesh.pcap`, `sample_control4_2012-03-24.pcap`, `epl.cap.gz`, `ethercat.cap.gz` | Wi-Fi, IEEE 802.15.4, POWERLINK and EtherCAT. Full captures, decompressed where needed. |
| [Johannes Weber, CCNP SWITCH lab](https://weberblog.net/wireshark-layer-2-3-pcap-analysis-w-challenges-ccnp-switch/) | `CCNP-SWITCH-final.pcap` in the author's ZIP | Untagged Ethernet II, tagged frames with an inner EtherType, Cisco SNAP, ARP and VTP. |
| [PacketLife archive](https://github.com/epiecs/packetlife-backup/tree/4a77a47e71d48b40faafac6a84589fdcc496fab1/pcaps) | `HDLC.cap`, `802.1X.cap`, `UDLD.cap`, `STP-TCN-TCAck.pcapng.cap`, `PPP_EAP.cap`, `PPPoE_Dual-Stack_IPv4_IPv6-with_DHCPv6.cap` | Cisco HDLC, EAP, UDLD, STP, PPP, LCP, CDPCP, PPPoE discovery, IPCP and IPv6CP. Only discovery and the two network control protocols are retained from the PPPoE file. |

[fetch.py](fetch.py) records download URLs, hashes and TShark display filters. It preserves packet bytes, order and link headers, and writes filtered views as classic PCAP. Check the original sources for reuse terms. The sources did not provide manual type annotations.

## Labels and evaluation

Each file in [gt](gt) starts with the two columns expected by `rpkclust eval`. Read `label` and `raw_hex` as hexadecimal strings, preserving leading zeros. `index` and `unit` start at zero. `frame` starts at one in the corresponding local PCAP. `frame_offset` is measured from the captured frame, `offset` from the supplied message. Both offsets and `length` are in bytes. A mask indicates a sub-byte field. Wi-Fi uses the type and subtype in TShark's nibble order. The 802.15.4 mask occupies the first byte of a little-endian 16-bit field.

The CSVs were exported after comparing the decoded value and absolute field position against TShark 4.6.9 for every frame and occurrence. The runtime decoder reads the packet bytes directly. It does not read these tables. The [Persian report](../../docs/audit-fa/11-linklayer.md) lists all GT definitions and inference results.

From the project root, run any of the following commands as needed. The first command downloads and rebuilds the PCAPs. The second regenerates the verified CSVs and needs TShark and the test dependencies. Neither is required to analyze the existing files.

```sh
python data/linklayer/fetch.py
python -c "from audit_keywords import audit_linklayer; audit_linklayer()"
python -m rpkclust.cli eval data/linklayer/wifi.pcap --protocol wifi --truth data/linklayer/gt/wifi.csv
python -m rpkclust.cli run data/linklayer/ethercat.pcap --protocol ethercat --out out/ethercat
python bench_catalog.py
```

EtherCAT frame mode uses the first datagram command. For all commands, save `{"message_unit":"application"}` in a JSON config file and pass it with `--config`. Use `gt/ethercat_datagrams.csv` for that mode. The two modes share the same 986 frames.

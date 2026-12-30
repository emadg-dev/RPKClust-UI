# ITI industrial test captures

Source and attribution — [ITI / ICS-Security-Tools contributors](https://github.com/ITI/ICS-Security-Tools/tree/9b826091e7ba3fbdd5997d31e116f29e09cbbb48/pcaps), revision `9b826091e7ba3fbdd5997d31e116f29e09cbbb48`. The [repository license](https://github.com/ITI/ICS-Security-Tools/blob/9b826091e7ba3fbdd5997d31e116f29e09cbbb48/LICENSE.md) is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The original contributors do not endorse this project. The upstream bytes were verified against that revision.

| Source file | Change | Frames here | Payloads | Labeled | Reference |
|---|---|---:|---:|---:|---|
| [hart/hart_ip.pcap](https://github.com/ITI/ICS-Security-Tools/blob/9b826091e7ba3fbdd5997d31e116f29e09cbbb48/pcaps/hart/hart_ip.pcap) | Filtered to HART-IP traffic | 48 | 48 | 48 | Message type and ID, bytes 1–2 |
| [ModbusTCP/modbus_test_data_part1.pcap](https://github.com/ITI/ICS-Security-Tools/blob/9b826091e7ba3fbdd5997d31e116f29e09cbbb48/pcaps/ModbusTCP/modbus_test_data_part1.pcap) | Unmodified | 118 | 50 | 46 | First valid MBAP function byte at offset 7 |
| [ModbusTCP/modbus_test_data_part2.pcap](https://github.com/ITI/ICS-Security-Tools/blob/9b826091e7ba3fbdd5997d31e116f29e09cbbb48/pcaps/ModbusTCP/modbus_test_data_part2.pcap) | Unmodified | 350 | 281 | 281 | Same, with 250 distinct raw function codes |

Counts use all frames, the default frame unit and raw labels. Set the dashboard limit to 500 to include all of part 2. It deliberately exercises many function codes. A high score there can reward many tiny clusters. Keep its result separate from typical traffic. Part 1 has four incomplete or invalid payloads. These participate in inference and are excluded from scoring.

The HART-IP input was previously used for an external parser check. This filtered derivative adds it to the catalog. The original SHA-256 was `dda914bff86358caf5bc6e3ed06814124104ecb0eff71e5c7e806fe1b24a09a6`. To reproduce the subset with TShark 4.6.9, run from the upstream checkout and choose an output path outside it.

```sh
tshark -n -r pcaps/hart/hart_ip.pcap -Y "hart_ip && !icmp" -F pcap -w hart_ip.pcap
```

All 48 HART-IP labels agreed with TShark's first message type and message ID. For Modbus, 34 and 281 source frames respectively had a comparable first `modbus.func_code`. The decoder's base code matched every comparable value. Raw exception codes retained the high bit on 4 and 130 of those frames respectively. Twelve additional labels in part 1 come only from the internal parser. These are protocol-derived labels, with no independent annotations.

## SHA-256 of bundled files

```text
075947c08c6cbd7ac022d25b2198f54c106bad3fc418591f3766aaf18a40d6f9  hart_ip.pcap
94942b3d014810710f50836c95d3faf6df6e6370a6560bae541397c1df50213d  modbus_test_data_part1.pcap
f7cca627fe9b740b5881e8b33b4143b59158240192ecbf5caa727a7dda35d110  modbus_test_data_part2.pcap
```

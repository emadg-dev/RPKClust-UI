"""Round trips against DLI Packet Builder edc1b09 and independent bit-level cases."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from rpkclust.api_runner import process_request
from rpkclust.config import Config
from rpkclust.eval.ground_truth import match_field, prepare_file
from rpkclust.io.dli import load_dli
from rpkclust.io.dli_presets import preset_catalog

FIXTURES = Path(__file__).parent / "fixtures"
PACKETS = json.loads((FIXTURES / "dli_packets.json").read_text(encoding="utf-8"))
PRESET = json.loads((FIXTURES / "aurora.protocol.json").read_text(encoding="utf-8"))
DATA = (FIXTURES / "aurora.bin").read_bytes()


def stream(data: bytes, length: int) -> dict:
    return dict(
        kind="bit-stream", bitOrder="msb-first", bitLength=length, dataBase64=base64.b64encode(data).decode()
    )


def test_all_dli_packet_presets() -> None:
    catalog = preset_catalog()
    assert len(catalog) == 24
    assert {(p, v["id"]) for p, s in catalog.items() for v in s["variants"]} == {
        (x["preset"], x["variant"] or "default") for x in PACKETS
    }
    assert len(PACKETS) == 56 and sum(x["count"] for x in PACKETS) == 536
    for sample in PACKETS:
        opts = {"preset": sample["preset"], "variant": sample["variant"] or "default"}
        trace = load_dli(base64.b64decode(sample["wire"]), "dli-bin", opts)
        assert len(trace.messages) == sample["count"] and not trace.pairs
        assert all(m.direction == "unk" and not m.time_known and m.session_id == -1 for m in trace.messages)
        assert all(r["logical_bits"] == sample["bits"] for r in trace.audit["dli_records"])
        bits = "".join(
            format(int.from_bytes(m.data, "big"), f"0{len(m.data) * 8}b")[: sample["bits"]]
            for m in trace.messages
        )
        packed = int(bits + "0" * (-len(bits) % 8), 2).to_bytes((len(bits) + 7) // 8, "big")
        assert hashlib.sha256(packed).hexdigest() == sample["logical_sha256"], opts


@pytest.mark.parametrize(
    "preset,variant,label,ranges",
    [
        ("can.cc.iso11898_1", "extended-data-29b", "IdentifierA+IdentifierB", [(1, 12), (14, 32)]),
        ("can.fd.iso11898_1", "iso-ext-64b", "IdentifierA+IdentifierB", [(1, 12), (14, 32)]),
        ("wifi.ieee802_11.mac", "qos-data-4addr-wds-ht", "FrameType+Subtype", [(2, 4), (4, 8)]),
    ],
)
def test_dli_combined_fields(
    preset: str, variant: str, label: str, ranges: list[tuple[int, int]]
) -> None:
    sample = next(s for s in PACKETS if s["preset"] == preset and s["variant"] == variant)
    options = dict(preset=preset, variant=variant, label=label)
    trace = load_dli(base64.b64decode(sample["wire"]), "dli-bin", options)
    assert len(trace.messages) == sample["count"]
    for msg, row in zip(trace.messages, trace.audit["dli_records"], strict=True):
        bits = "".join(f"{byte:08b}" for byte in msg.data)
        assert row["bit_ranges"] == ranges
        assert int(msg.label, 16) == int("".join(bits[a:b] for a, b in ranges), 2)
        assert match_field(row, row["offset"], row["length"]) == "partial"


def test_variable_layout_partial_preview_and_reference_isolation() -> None:
    preset = process_request({"cmd": "dli_preset", "definition": PRESET})["preset"]
    assert preset["variants"][0]["fields"][3]["bits"] is None
    execution = dict(
        executionMode="packet",
        packetCount=51,
        totalBits=3530,
        outputStream=stream(DATA, 3530),
        packetPreviews=[dict(packetIndex=0, bitLength=70, hexPreview="IGNORE", truncated=True)],
    )
    spec = dict(
        kind="upload",
        format="dli-json",
        text=json.dumps({"operation": {"result": execution}}),
        dli={"preset": PRESET, "label": "Opcode"},
        max_messages=50,
    )
    response = process_request(dict(cmd="pipeline_trace", workspace=True, input=spec))
    meta = response["meta"]
    assert (meta["available"], meta["consumed"], meta["evaluated"]) == (51, 50, 50)
    assert meta["true_keyword"]["bits"] == [0, 4]
    assert match_field(meta["true_keyword"], 1, 1) == "partial"
    assert [m["label"] for m in response["messages"][:4]] == ["01", "15", "1f", "01"]
    assert response["messages"][1]["truth"]["wire_start_bit"] == 70
    assert response["messages"][1]["truth"]["logical_bits"] == 88
    assert response["messages"][0]["truth"]["padding_bits"] == 2
    assert response["messages"][0]["ts"] is None and not meta["pairs"]
    rules = process_request(dict(cmd="semantic_rules", input=spec, trace_id=meta["trace_id"]))
    assert rules["status"] == "ok"
    replay = process_request(dict(cmd="message_trace", input=spec, message_id=1, trace_id=meta["trace_id"]))
    assert replay["message"]["truth"]["label"] == "15"
    other = dict(spec, dli={"preset": PRESET})
    blind = process_request(dict(cmd="pipeline_trace", workspace=True, input=other))
    assert blind["meta"]["trace_id"] != meta["trace_id"] and blind["metrics"]["v_measure"] is None
    assert blind["stage2"]["both"]["winner"]["offset"] == response["stage2"]["both"]["winner"]["offset"]
    assert [m["cluster"] for m in response["messages"]] == [m["cluster"] for m in blind["messages"]]
    assert (
        process_request(dict(cmd="semantic_rules", input=other, trace_id=meta["trace_id"]))["status"]
        == "error"
    )


def test_project_last_stage_and_non_byte_packets() -> None:
    project = dict(
        schemaVersion=1,
        name="Example",
        protocolStages=[
            dict(
                name="Final",
                order=1,
                fields=[
                    dict(name="Body", order=1, type="Data", config={"channels": {"Main": {"lengthBits": 6}}}),
                    dict(name="Key", order=0, type="Fixed", config={"format": "binary", "value": "00"}),
                    dict(name="Off", order=2, type="Data", enabled=False),
                ],
            ),
            dict(name="Inner", order=0, fields=[]),
        ],
    )
    trace = load_dli(b"41 81", "dli-hex", dict(preset=project, label="Key"))
    assert [m.label for m in trace.messages] == ["1", "2"]
    batch = dict(kind="packet-batch", bitOrder="msb-first", packets=[stream(b"\xa8", 5), stream(b"\xc0", 3)])
    explicit = load_dli(bytes.fromhex("ae"), "dli-bin", {"lengths": [5, 3]})
    serialized = load_dli(json.dumps(batch).encode(), "dli-json", {})
    assert explicit.messages == serialized.messages
    assert explicit.audit["dli"]["packet_sha256"] == serialized.audit["dli"]["packet_sha256"]
    assert [m.data for m in explicit.messages] == [b"\xa8", b"\xc0"]


def test_dli_custom_byte_escapes() -> None:
    doc = dict(
        schemaVersion="1.0",
        protocol={
            "name": "ESC",
            "stages": [dict(name="S", fields=[dict(name="Data", type="Data", bitLength=16)])],
        },
        transmission=dict(
            encoding="Byte Stuffing",
            pattern="01111101 01111110",
            substitution="0111110101011101 0111110101011110",
        ),
    )
    trace = load_dli(bytes.fromhex("7d5e7d5d127d5e"), "dli-bin", dict(preset=doc))
    assert [m.data.hex() for m in trace.messages] == ["7e7d", "127e"]


def test_stuffing_stops_at_packet_boundaries() -> None:
    doc = dict(
        schemaVersion="1.0",
        protocol={
            "name": "Short",
            "stages": [dict(name="S", fields=[dict(name="Data", type="Data", bitLength=8)])],
        },
        transmission=dict(encoding="Bit Stuffing"),
    )
    trace = load_dli(b"\x07\xc0", "dli-bin", dict(preset=doc))
    assert [m.data for m in trace.messages] == [b"\x07", b"\xc0"]
    with pytest.raises(ValueError, match="Ambiguous"):
        load_dli(b"\x80", "dli-bin", dict(lengths=[3]))


def test_reject_incomplete_or_incompatible_dli_data() -> None:
    for definition in (
        None,
        {},
        {"schemaVersion": "3.0"},
        dict(schemaVersion="1.0", protocol={"stages": []}),
    ):
        assert process_request(dict(cmd="dli_preset", definition=definition))["status"] == "error"
    with pytest.raises(ValueError, match="Variable|ambiguous"):
        load_dli(DATA, "dli-bin", {})
    for data in (DATA[:-1], DATA[:-1] + bytes([DATA[-1] | 1]), b"\x00" + DATA[1:]):
        with pytest.raises(ValueError):
            load_dli(data, "dli-bin", dict(preset=PRESET))
    with pytest.raises(ValueError, match="variant"):
        load_dli(DATA, "dli-bin", dict(preset="ethernet.ii", variant="fake"))
    with pytest.raises(ValueError, match="parity"):
        data = bytearray(
            base64.b64decode(next(x["wire"] for x in PACKETS if x["preset"] == "builtin_modbus_rtu"))
        )
        data[1] ^= 0x40
        load_dli(data, "dli-bin", dict(preset="builtin_modbus_rtu"))
    for data in (
        b'{"executionMode":"stream"}',
        b'{"kind":"packet-batch"}',
        b'{"executionMode":"packet","packetPreviews":[]}',
    ):
        with pytest.raises(ValueError):
            load_dli(data, "dli-json", {})


def test_cli_import_and_manifest(tmp_path: Path) -> None:
    path = FIXTURES / "aurora.bin"
    trace, meta = prepare_file(str(path), "", Config(), 4, dli=dict(preset=PRESET, label="Opcode"))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "rpkclust.cli",
            "run",
            str(path),
            "--dli-preset",
            str(FIXTURES / "aurora.protocol.json"),
            "--dli-field",
            "Opcode",
            "--limit",
            "4",
            "--out",
            str(tmp_path),
        ],
        check=True,
    )
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["trace_id"] == meta["trace_id"]
    assert manifest["labels"][3]["label"] == trace.messages[3].label == "01"


def test_seeded_lengths_and_explicit_length_header() -> None:
    header_only = json.loads(json.dumps(PRESET))
    seeded = json.loads(json.dumps(PRESET))
    header_only["protocol"]["stages"][0]["fields"][3].pop("generation")
    seeded["protocol"]["stages"][0]["fields"][2] = {
        "name": "Control",
        "type": "Fixed",
        "bitLength": 11,
        "value": "0x0",
    }
    a, b = (load_dli(DATA, "dli-bin", dict(preset=p, label="Opcode")) for p in (header_only, seeded))
    assert a.messages == b.messages and len(a.messages) == 51
    assert [r["wire_bits"] for r in a.audit["dli_records"]][:5] == [70, 88, 55, 89, 90]

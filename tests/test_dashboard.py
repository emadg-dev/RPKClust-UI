"""Exercise the API used by the dashboard without a browser or external datasets."""

from __future__ import annotations

import base64
import json
import struct
from typing import Any

from rpkclust.api_runner import process_request
from rpkclust.config import Config


def upload(fmt: str, data: bytes, **options: Any) -> dict:
    """Submit a file using the same input schema as the browser."""
    spec = {"kind": "upload", "format": fmt, "base64": base64.b64encode(data).decode(), **options}
    return process_request({"cmd": "pipeline_trace", "workspace": True, "input": spec})


def test_upload_csv_keeps_supplied_labels_and_direction() -> None:
    data = b"\xef\xbb\xbfdirection,hex,type\r\n1,0018,Read\r\n0,0021,\r\n1,0042,Write\r\n"
    run = upload("csv", data)
    assert run["status"] == "ok"
    assert run["meta"]["synthetic"]
    assert run["metrics"]["available"]
    assert [m["direction"] for m in run["messages"]] == ["s2c", "c2s", "s2c"]
    assert [m["label"] for m in run["messages"]] == ["Read", None, "Write"]
    assert [m["paired_id"] for m in run["messages"]] == [None, 2, 1]
    assert sum(c["size"] for c in run["metrics"]["per_cluster"]) == 2
    extracted = upload("csv", data, protocol="modbus")
    assert extracted["messages"][0]["truth"]["input_label"] == "Read"
    assert extracted["messages"][0]["truth"]["reason"] == "invalid_mbap"
    assert extracted["metrics"]["v_measure"] is None
    json.dumps(run, allow_nan=False)


def test_limit_recomputes_pairs_and_capture_span() -> None:
    run = process_request({"cmd":"pipeline_trace", "workspace":True, "config":{"hex_mode":"alternate"},
                           "input":{"kind":"upload","format":"hex","text":"0001\n0002\n0003\n0004","max_messages":3}})
    assert run["load"]["n_raw"] == 4
    assert run["load"]["capture_range"] == [1000, 1000.2]
    assert run["load"]["paired_ratio"] == 2 / 3
    assert [m["paired_id"] for m in run["messages"]] == [1, 0, None]
    assert run["metrics"]["v_measure"] is None
    assert run["meta"]["n_messages"] == 3


def test_smb_filter_reindexes_pairs_after_cleaning() -> None:
    run = upload("csv", b"direction,hex\n0,00\n1,01\n0,ff534d4202\n1,ff534d4203", protocol="smb")
    assert run["load"]["dropped_by_cleaning"] == 2
    assert [m["paired_id"] for m in run["messages"]] == [1, 0]
    assert [m["label"] for m in run["messages"]] == ["02", "03"]


def test_empty_input() -> None:
    assert "non-empty" in upload("hex", b"")["message"]


def test_hex_reports_offending_line() -> None:
    assert "Line 2" in upload("hex", b"01\n234")["message"]


def test_hex_rejects_stripped_characters() -> None:
    assert "Line 1" in upload("hex", b"00!!22")["message"]


def test_upload_never_treats_text_as_a_path() -> None:
    assert "Line 1" in upload("hex", b"README.md")["message"]


def test_nonfinite_timestamp() -> None:
    assert "Line 1" in upload("hex", b"nan,host,peer,1,2,ff")["message"]


def test_csv_requires_payloads() -> None:
    assert "columns" in upload("csv", b"direction,type\n1,Test")["message"]


def test_csv_does_not_truncate_odd_hex() -> None:
    assert "line 2" in upload("csv", b"direction,hex\n1,fff")["message"]


def test_csv_invalid_direction() -> None:
    assert "direction 0 or 1" in upload("csv", b"direction,hex\n3,01")["message"]


def test_invalid_capture() -> None:
    assert "No usable messages" in upload("pcap", b"not a capture")["message"]


def _check_capture_upload(ng: bool) -> None:
    payload = bytes.fromhex("000300000003ff0600")
    ethernet = bytes(12) + b"\x08\x00"
    ip = struct.pack(">BBHHHBBHII", 0x45, 0, 28 + len(payload), 0, 0, 64, 17, 0, 1, 2)
    udp = struct.pack(">HHHH", 30000, 502, 8 + len(payload), 0)
    frame = ethernet + ip + udp + payload
    n = len(frame)
    if ng:
        section = struct.pack("<IIIHHqI", 0x0A0D0D0A, 28, 0x1A2B3C4D, 1, 0, -1, 28)
        interface = struct.pack("<IIHHII", 1, 20, 1, 0, 65535, 20)
        padded = frame + bytes(-n % 4)
        size = len(padded) + 32
        block = struct.pack("<IIIIIII", 6, size, 0, 0, 1000, n, n)
        data = section + interface + block + padded + struct.pack("<I", size)
    else:
        header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
        data = header + struct.pack("<IIII", 10, 0, n, n) + frame
    result = upload("pcap", data, protocol="modbus")
    assert not result["meta"]["synthetic"]
    assert result["messages"][0]["hex"] == payload.hex()
    assert result["messages"][0]["label"] == "06"


def test_pcap_upload() -> None:
    _check_capture_upload(False)


def test_pcapng_upload() -> None:
    _check_capture_upload(True)


def test_workspace_uses_exact_dataset_and_backend_defaults() -> None:
    sources = process_request({"cmd": "get_sources"})
    assert sources["defaults"] == Config().to_dict()
    assert "tftp" in sources["protocols"]
    invalid = {"source_id": "missing", "dataset_id": "modbus"}
    assert process_request({"cmd": "pipeline_trace", "input": invalid})["status"] == "error"


def test_message_trace_and_run_agree_on_message_identity() -> None:
    spec = {"kind": "upload", "format": "hex", "text": "0001 Read\n0002 Reply"}
    info = process_request({"cmd": "message_trace", "input": spec, "message_id": 1})
    assert info["message"]["paired_id"] is None
    assert info["message"]["hex"] == "0002"


def test_text_trace_without_labels_and_js_numeric_defaults() -> None:
    text = "1.5,a,b,10001,42,0001,\n2,b,a,42,10001,0002"
    spec = {"kind": "upload", "format": "hex", "text": text}
    request = {"cmd": "pipeline_trace", "input": spec, "workspace": True}
    original = process_request(request)
    rerun = process_request({**request, "config": {"session_gap_s": 300, "seq_match_ratio": 1}})
    assert rerun["meta"]["config_fingerprint"] == original["meta"]["config_fingerprint"]
    assert not original["meta"]["synthetic"]
    assert original["metrics"]["v_measure"] is None
    assert original["messages"][0]["hex"] == "0001"
    assert original["messages"][0]["paired_id"] == 1

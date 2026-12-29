"""Read the last Packet Builder stage of DLI projects and preset JSON as data."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional


def number(value: object, maximum: int = 2_000_000) -> int:
    """Check a bit length or count before allocating or slicing."""
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"Expected a whole number between 1 and {maximum}.")
    return value


def _name(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 240:
        raise ValueError("Missing or invalid DLI name.")
    return value.strip()


def _literal(s: str, fmt: Optional[str] = None) -> str:
    s = re.sub(r"[\s_:-]", "", s).lower()
    if s.startswith("0b") and fmt != "hex":
        fmt, s = "binary", s[2:]
    elif s.startswith("0x"):
        fmt, s = "hex", s[2:]
    if not fmt:
        fmt = "binary" if re.fullmatch("[01]{4,}", s) else "hex"
    if not s or len(s) > 65536 or not re.fullmatch("[01]+" if fmt == "binary" else "[a-f0-9]+", s):
        raise ValueError("Invalid binary or hex literal in the DLI preset.")
    return s if fmt == "binary" else format(int(s, 16), f"0{4 * len(s)}b")


def _fcs(field: dict) -> int:
    alg = field.get("algorithmId", field.get("algorithm", "")).upper()
    if alg == "CUSTOM":
        return field.get("customDegree", field.get("bitLength", 16))
    widths = {"IPV4": 16, "TCP": 16, "UDP": 16, "LRC8": 8, "LRC-8": 8}
    match = re.match(r"CRC-?(\d+)", alg)
    if match:
        return int(match[1])
    width = widths.get(alg.removesuffix("-CHECKSUM"))
    if not width:
        raise ValueError(f"Unknown DLI FCS algorithm {alg}.")
    return width


def _present(c: dict, values: dict) -> bool:
    for op, test in (("all", all), ("any", any)):
        if op in c:
            return test(_present(x, values) for x in c[op])
    if "not" in c:
        return not _present(c["not"], values)
    v = values[c["field"]]
    result = ("equals" not in c or v == c["equals"]) and ("notEquals" not in c or v != c["notEquals"])
    if "in" in c:
        result = result and v in c["in"]
    if "bitMask" in c:
        result = result and v & c["bitMask"] == c["maskEquals"]
    if "and" in c:
        result = result and _present(c["and"], values)
    return result or ("or" in c and _present(c["or"], values))


def _snapshot(doc: dict, variant: dict) -> list:
    """Resolve the logical layout used by DLI's convertStandardsPresetToDliProject."""
    fields = [dict(f, **variant.get("fieldOverrides", {}).get(f["name"], {})) for f in doc["fields"]]
    values = {}
    for f in fields:
        v = f.get("defaultValue")
        if isinstance(v, str) and v:
            v = int(_literal(v, None if v.lower().startswith("0b") else "hex"), 2)
        values[f["name"]] = v
    widths, result = {}, []
    for f in fields:
        name, width = f["name"], f["bitLength"]
        cond = f.get("presenceCondition")
        if f.get("forceDisabled") or (
            not f.get("forceEnabled")
            and not (
                _present(cond, values) if cond else not f.get("optional") or values[name] not in (None, "")
            )
        ):
            continue
        v, calc = f.get("defaultValue"), f.get("calculation", {})
        if width == "variable":
            if calc.get("kind") == "padding":
                width = max(0, calc["minTotalBits"] - sum(widths.get(k, 0) for k in calc["coveredFields"]))
            elif calc.get("kind") == "can-fd-crc":
                width = 17 if widths[calc["payloadField"]] <= 128 else 21
            elif isinstance(v, str) and v:
                width = len(_literal(v, None if v.lower().startswith("0b") else "hex"))
            elif not calc:
                step = number(f.get("stepBits", 8))
                width = int(f.get("minBits", 8) / step + 0.5) * step
            else:
                raise ValueError(f"Export a materialized .dli.json for calculated field {name}.")
        widths[name] = width
        if width:
            result.append(
                dict(f, bitLength=width, value=v, format="binary" if str(v).startswith("0b") else "hex")
            )
    return result


def _field(field: dict, project: bool, standard: bool) -> dict:
    name, kind = _name(field["name"]), field["type"]
    if standard and kind not in (
        "Fixed",
        "Delimiter",
        "Control",
        "BitField",
        "Address",
        "Length",
        "Data",
        "Padding",
        "FCS",
        "Parity",
        "Counter",
        "Reserved",
    ):
        raise ValueError(f"Unknown DLI standards field type for {name}.")
    cfg = field["config"] if project else field
    width = cfg.get("bitWidth") if project else field.get("bitLength")
    out = {"name": name, "type": kind}
    if kind == "Delimiter" or (kind == "Fixed" and width is None):
        val = cfg["value"]
        bits = _literal(val, cfg.get("format")) if isinstance(val, str) else format(val, "b")
        width = number(width if width is not None else len(bits), 65536)
        if kind == "Delimiter":
            bits = bits[-width:].zfill(width)
            if cfg.get("littleEndian") and width % 8 == 0:
                bits = "".join(reversed(re.findall(".{8}", bits)))
            out["delimiter"] = bits[::-1] if cfg.get("mirror") else bits
    elif kind == "FCS" and not standard:
        width = _fcs(cfg)
    elif kind == "Data":
        if project:
            channel = cfg.get("multiplexMethod", "Main Input Only").split(" ")[0]
            if "inlineGeneration" in cfg:
                channel = "Main"
            if channel in ("Main", "Left", "Right"):
                width = cfg["channels"][channel]["lengthBits"]
            else:
                channels = re.findall("Main|Left|Right", cfg["multiplexMethod"])
                widths = {cfg["channels"][key]["lengthBits"] for key in channels}
                if not widths:
                    raise ValueError(f"Unknown input channels for {name}.")
                width = widths.pop() if len(widths) == 1 else "variable"
        if width in (0, "variable"):
            gen = cfg.get("inlineGeneration" if project else "generation", {})
            width = None
            if gen.get("strategy") == "constant" and gen.get("value"):
                width = len(_literal(gen["value"], gen.get("format")))
            elif gen.get("minLength") and gen.get("minLength") == gen.get("maxLength"):
                width = gen["minLength"]
            if width is None:
                return dict(out, bits=None)
    elif kind not in ("Fixed", "Length", "Counter") and not standard:
        raise ValueError(f"Unsupported DLI field type {kind}.")
    return dict(out, bits=number(width, 65536))


def _layout(stage: dict, tx: dict, project: bool, standard: bool, index: int = 0) -> dict:
    raw = stage["fields"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 30:
        raise ValueError("A DLI stage needs 1–30 fields.")
    if project:
        raw = sorted(raw, key=lambda x: x["order"])
    fields = []
    sizes = {}
    for order, f in enumerate(raw):
        if not isinstance(f.get("enabled", True), bool):
            raise ValueError("DLI enabled must be a boolean.")
        if not f.get("enabled", True):
            continue
        item = _field(f, project, standard)
        if item["type"] == "Length" and not standard and all(x["bits"] for x in fields):
            cfg = f["config"] if project else f
            refs = cfg.get("contributingFieldIds" if project else "calculatedFrom", [])
            if isinstance(refs, str):
                refs = [refs]
            scale = {"Bits": 1, "Nibble": 4, "Bytes": 8, "16-Bits": 16, "32-Bits": 32}[
                cfg.get("unit", "Bytes")
            ]
            if len(refs) == 1 and (scale == 1 or cfg.get("roundingPolicy") == "exact-error"):
                sizes[refs[0]] = dict(
                    start=sum(x["bits"] for x in fields),
                    width=item["bits"],
                    scale=scale,
                    mirror=bool(cfg.get("mirror")),
                    little=bool(cfg.get("littleEndian")),
                )
        if item["bits"] is None:
            prefix = sizes.get(f.get("id") if project else f["name"])
            if prefix:
                item["length_prefix"] = prefix
            cfg = f.get("config", {})
            gen = cfg.get("inlineGeneration") if project else f.get("generation")
            main = stage.get("inputs", {}).get("Main", {})
            if gen:
                default_seed = (
                    (main.get("seed") or 42) + f["order"] * 53
                    if project
                    else stage.get("seed", 1024 + index * 97) + order * 53
                )
                lo = number(gen.get("minLength", 8), 65536)
                hi = number(gen.get("maxLength", lo), 65536)
                item["random_length"] = [lo, hi, gen.get("seed", default_seed)]
            elif (
                project
                and index == 0
                and main.get("mode") in ("random-packets", "random-stream")
                and (
                    cfg.get("multiplexMethod") == "Main Input Only"
                    and not main.get("startBit")
                    and not main.get("endBit")
                )
            ):
                item["random_length"] = [
                    number(main["bitLengthMin"]),
                    number(main["bitLengthMax"]),
                    main["seed"],
                ]
            if "random_length" in item:
                lo, hi, seed = item["random_length"]
                if hi < lo or type(seed) is not int or abs(seed) > 2**53 - 1:
                    raise ValueError("Invalid bounds or seed for DLI variable data.")
        fields.append(item)
    if not fields or len({f["name"] for f in fields}) != len(fields):
        raise ValueError("Use unique names for enabled DLI fields.")
    if sum(f["bits"] is None and "random_length" not in f and "length_prefix" not in f for f in fields) > 1:
        raise ValueError(
            "Multiple variable fields require explicit per-field lengths. Use a packet batch without a preset."
        )
    if standard:
        # Builder snapshots only enable these two transformations, even for PPP and CAN.
        mode = {"hdlc-bit-stuffing": "Bit Stuffing", "arcnet-word-framing": "ARCNET"}.get(
            tx.get("kind"), "None"
        )
    else:
        mode = tx.get("mode" if project else "encoding", "None")
    if mode not in ("None", "Bit Stuffing", "Byte Stuffing", "ASCII", "RTU", "UART", "ARCNET"):
        raise ValueError(f"Unsupported DLI transmission mode {mode}.")
    rules = []
    if mode in ("Bit Stuffing", "Byte Stuffing"):
        p = tx.get("pattern", "11111" if mode == "Bit Stuffing" else "")
        s = tx.get("substitution", "111110" if mode == "Bit Stuffing" else "")
        patterns, substitutions = (re.findall(r"[^\s,]+", v) for v in (p, s))
        if len(patterns) != len(substitutions) or len(patterns) > 16:
            raise ValueError("Invalid DLI stuffing rules.")
        for a, b in zip(patterns, substitutions):
            if not all(re.fullmatch("[01]{1,128}", v) for v in (a, b)):
                raise ValueError("Invalid DLI stuffing bits.")
            if mode == "Bit Stuffing" and not (len(patterns) == 1 and b.startswith(a) and len(b) > len(a)):
                raise ValueError("Only reversible bit stuffing is supported.")
            if mode == "Byte Stuffing" and (len(a) != 8 or len(b) % 8 or b[:8] not in patterns):
                raise ValueError("Byte escapes need a mapped prefix and whole bytes.")
            if any(r[0] == a or r[1].startswith(b) or b.startswith(r[1]) for r in rules):
                raise ValueError("Ambiguous DLI escape sequences.")
            rules.append([a, b])
    parity = tx.get("parityMode", "Even Parity")
    if parity not in ("Even Parity", "Odd Parity", "No Parity (Legacy Ones)"):
        raise ValueError("Invalid DLI parity mode.")
    return dict(
        id=_name(stage.get("id", "default")),
        name=_name(stage["name"]),
        fields=fields,
        mode=mode,
        parity=parity,
        rules=rules,
    )


def describe_preset(doc: dict) -> dict:
    """Validate an import layout. No scripts or generator code are executed."""
    try:
        if len(json.dumps(doc, ensure_ascii=False).encode()) > 512 * 1024:
            raise ValueError("DLI presets are limited to 512 KiB.")
        version = doc["schemaVersion"]
        if version == "2.0":
            if not 1 <= len(doc["frameVariants"]) <= 64 or not 1 <= len(doc["fields"]) <= 30:
                raise ValueError("Invalid DLI standards preset size.")
            layouts = [
                _layout(dict(v, fields=_snapshot(doc, v)), doc["transmission"], False, True)
                for v in doc["frameVariants"]
            ]
            if len({v["id"] for v in layouts}) != len(layouts):
                raise ValueError("Duplicate DLI variant ID.")
            return dict(name=_name(doc["name"]), variants=layouts)
        project = type(version) is int and version == 1
        if not project and version != "1.0":
            raise ValueError("Supported DLI versions are project 1, protocol 1.0 and standards 2.0.")
        protocol = doc if project else doc["protocol"]
        stages = protocol["protocolStages" if project else "stages"]
        if not 1 <= len(stages) <= 7:
            raise ValueError("A DLI project needs 1–7 stages.")
        stage = max(stages, key=lambda x: x["order"]) if project else stages[-1]
        tx = stage.get("transmission", doc.get("transmission", {}))
        return dict(
            name=_name(protocol["name"]), variants=[_layout(stage, tx, project, False, len(stages) - 1)]
        )
    except (TypeError, KeyError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
        raise ValueError(
            "Invalid DLI preset structure. Check schemaVersion, stages, fields and widths."
        ) from exc


@lru_cache(maxsize=1)
def preset_catalog() -> dict:
    """Packet Builder layouts from DLI edc1b09, limited to import-relevant properties."""
    docs = json.loads(Path(__file__).with_name("dli_catalog.json").read_text(encoding="utf-8"))
    return {key: describe_preset(doc) for key, doc in docs.items()}

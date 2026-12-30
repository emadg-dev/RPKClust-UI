"""
Core data models and dataclasses for RPKClust.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple, Any

@dataclass(frozen=True)
class Message:
    id: int
    data: bytes              # Selected protocol message
    ts: float = 0.0          # Epoch seconds
    src: str = "127.0.0.1"
    dst: str = "127.0.0.1"
    sport: int = 0
    dport: int = 0
    direction: str = "c2s"   # "c2s" | "s2c" | "unk"
    session_id: int = 0
    label: Optional[str] = None  # Ground truth label (evaluation only)
    source_ids: Tuple[int, ...] = ()
    unit: int = 0
    transport: str = ""
    direction_source: str = "input"
    reconstruction: str = "original"
    time_known: bool = True
    payload_start: int = 0  # Offset in the transport payload, or captured frame for link-layer PCAPs.

@dataclass(frozen=True)
class Pair:
    req_id: int
    resp_id: int
    session_id: int
    dt: float = 0.0

@dataclass(frozen=True)
class Trace:
    messages: List[Message]
    pairs: List[Pair] = field(default_factory=list)
    capture_range: Tuple[float, float] = (0.0, 0.0)
    audit: Dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class Hit:
    rule: str
    offset: int
    length: int
    info: Dict[str, Any] = field(default_factory=dict)

# DetectionResult is an alias for Hit
DetectionResult = Hit

@dataclass(frozen=True)
class Candidate:
    region: str              # "FOR" | "NFOR"
    offset: int              # FOR: fixed offset; NFOR: first observed offset
    length: int              # Window length (FOR) or V length (NFOR)
    kind: str = "window"     # "window" | "tlv"
    direction: str = "both"  # "both" | "c2s" | "s2c"
    tlv_type: Optional[bytes] = None
    endian: str = "big"
    t_len: int = 1           # TLV Type field length (NFOR only)
    l_len: int = 1           # TLV Length field length (NFOR only)

    # Message ID -> (type start, exclusive end) from the accepted parse.
    occurrences: Optional[Dict[int, Tuple[int, int]]] = field(default=None, hash=False, repr=False)
    mask: Optional[int] = None
    required_header: bytes = b""

    def __post_init__(self) -> None:
        if self.mask is not None and (
            self.region != "FOR" or self.length != 1 or type(self.mask) is not int or not 0 < self.mask < 255
        ):
            raise ValueError("Expected a nonempty sub-byte mask on a one-byte FOR candidate")
        if self.required_header and (self.region != "FOR" or self.offset < len(self.required_header)):
            raise ValueError("Invalid fixed keyword header")

    def extract(self, m: Message) -> Optional[bytes]:
        """
        Extract field bytes from message according to candidate specification.

        For NFOR TLV candidates, returns the combined Type+Value (T-V) bytes
        as the keyword field (Sec. 3.5: "use T-V as the combined keyword field
        candidates").
        """
        if self.region == "FOR":
            end = self.offset + self.length
            if self.required_header and m.data[self.offset - len(self.required_header):self.offset] != self.required_header:
                return None
            if len(m.data) >= end:
                if self.mask is not None:
                    return bytes([m.data[self.offset] & self.mask])
                return m.data[self.offset:end]
            return None
        elif self.region == "NFOR":
            if self.tlv_type is None:
                end = self.offset + self.length
                if len(m.data) >= end:
                    return m.data[self.offset:end]
                return None

            if self.occurrences is not None:
                bounds = self.occurrences.get(m.id)
                if bounds is None:
                    return None
                start, end = bounds
                return self.tlv_type + m.data[start + self.t_len + self.l_len:end]

            # Use stored t_len and l_len (no guessing)
            t_len = self.t_len
            l_len = self.l_len
            off = 0
            while off + t_len + l_len <= len(m.data):
                tag = m.data[off:off + t_len]
                if tag == self.tlv_type:
                    val_len = int.from_bytes(
                        m.data[off + t_len:off + t_len + l_len], byteorder=self.endian
                    )
                    val_start = off + t_len + l_len
                    val_end = val_start + val_len
                    if val_end <= len(m.data):
                        # R-01: return combined T-V (type_bytes + value_bytes), not T-L-V
                        return m.data[off:off + t_len] + m.data[val_start:val_end]
                off += 1
            return None
        return None

    def key(self) -> Tuple:
        key = (self.region, self.offset, self.length, self.kind, self.tlv_type, self.t_len, self.l_len)
        return key + (self.mask, self.required_header) if self.mask or self.required_header else key

    def location(self) -> Dict[str, Any]:
        """Return JSON-safe coordinates, including constraints only where applicable."""
        coords: Dict[str, Any] = {"offset": self.offset, "length": self.length}
        if self.mask is not None:
            coords["mask"] = self.mask
        if self.required_header:
            coords["required_header"] = self.required_header.hex()
        return coords

@dataclass(frozen=True)
class BoundaryResult:
    B: int
    hits: List[Hit]
    min_len: int
    direction: str = "both"

@dataclass(frozen=True)
class ScoredCandidate:
    candidate: Candidate
    p_m: float
    p_r: float
    p_s: float
    p_d: float
    p_f: float
    rank: int = 0
    clusters: Dict[Optional[bytes], List[int]] = field(default_factory=dict)

@dataclass(frozen=True)
class Stage1Result:
    ranking: List[ScoredCandidate]
    top_k: List[Candidate]
    details: Dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class KeywordResult:
    direction: str
    candidate: Candidate
    posterior: Optional[float]
    p_bit: Optional[float]
    p_offset: Optional[float]
    p_f: Optional[float]
    ranking: List[Dict[str, Any]] = field(default_factory=list)
    repair: Dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class Result:
    boundary: BoundaryResult
    candidates: List[Candidate]
    keywords: Dict[str, Optional[KeywordResult]]
    clusters: Dict[int, str]
    diagnostics: Dict[str, Any] = field(default_factory=dict)
    trace: Optional["PipelineCapture"] = None


@dataclass(frozen=True)
class PipelineCapture:
    """
    Read-only capture of pipeline intermediates for the Pipeline Tracker.
    Built only when run_pipeline(capture=True); attaching it never changes
    algorithm output (same input + same Config -> identical keywords/clusters).
    """
    messages: List[Message]
    pairs: List[Pair]
    capture_range: Tuple[float, float]
    boundary: Optional[BoundaryResult]
    tag_hits: List[Hit]
    cand_boundary: Optional[BoundaryResult]
    candidates: List[Candidate]
    cand_diagnostics: Dict[str, Any]
    stage1: Dict[str, Stage1Result]
    stage2: Dict[str, Optional[KeywordResult]]
    clusters: Dict[int, str]
    metrics: Tuple[Optional[float], Optional[float], Optional[float]]
    timing: Dict[str, float]
    errors: Dict[str, str] = field(default_factory=dict)

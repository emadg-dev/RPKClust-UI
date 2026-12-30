"""
Configuration module for RPKClust.
Single source of truth for all parameters, thresholds, and options.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
import json
from typing import Tuple, List, Dict, Any, Optional

@dataclass
class Config:
    """Inference profiles share the same trace selection and ground truth."""

    method: str = "improved"  # improved | paper | legacy
    hex_mode: str = "unknown"  # unknown | alternate
    message_unit: str = "frame"  # frame | application
    modbus_label: str = "raw"  # raw | base
    hartip_label: str = "outer"  # outer | command
    reference_validation: str = "readable"  # readable | strict
    pair_mode: str = "joint"  # joint | independent

    # FOR candidate generation window sizes
    fo_lengths_for_candidates: Tuple[int, ...] = (1, 2, 4)

    # FOR cardinality pre-filter (R-07: None disables by default)
    candidate_max_distinct_ratio: Optional[float] = None

    # NFOR TLV parameters
    # When tlv_auto_params=False, use fixed tlv_t_len / tlv_l_len / tlv_endian
    # When True, grid search over tlv_t_lens / tlv_l_lens / tlv_endians
    tlv_auto_params: bool = True
    tlv_t_len: int = 1
    tlv_l_len: int = 1
    tlv_endian: str = "big"
    tlv_t_lens: Tuple[int, ...] = (1, 2)
    tlv_l_lens: Tuple[int, ...] = (1, 2)
    tlv_endians: Tuple[str, ...] = ("big", "little")
    tlv_min_repeats: int = 2
    tlv_min_coverage: float = 0.6
    tlv_min_presence: float = 0.8
    tlv_max_type_cardinality: int = 255

    # Semantic Detectors
    const_max_len: int = 8
    timestamp_slack_s: float = 86400.0
    sparse_ratio: float = 0.02
    address_corr_threshold: float = -0.8
    checksum_algorithms: List[str] = field(default_factory=lambda: [
        "sum8", "xor8", "crc8", "crc16-ccitt", "crc16-modbus", "crc16-dnp", "crc32"
    ])
    float_min_distinct: int = 5
    enable_float: bool = True
    enable_length: bool = True
    # Rules excluded from FOR candidates (R-05: Length excluded from boundary, kept in FOR exclusion)
    for_exclude_rules: List[str] = field(default_factory=lambda: [
        "constant", "sequence", "timestamp", "float", "length", "checksum", "address"
    ])

    # Boundary detection
    # R-05: Include Float and Length detectors in boundary scan (only 6 rules by default)
    boundary_include_extra_rules: bool = False

    # Stage 1 Clustering constraints
    stage1_top_k: int = 5  # R-19: default between 3 and 5
    sim_sample_size: int = 200
    sim_sample_pairs: int = 20000
    pair_min_ratio: float = 0.3
    struct_mode: str = "length"  # "length" or "alignment"
    # R-10: Min-max normalization of p_m, p_r, p_s across candidates
    stage1_normalize: Optional[bool] = None
    norm_range: Tuple[float, float] = (0.1, 0.95)

    # Improved ranking only. The audit and historical profiles keep their original scores.
    dimension_capacity: bool = True
    min_cluster_entropy: float = 0.1
    similarity_coverage: bool = False
    unique_partitions: bool = False
    bituse_weight: float = 1.0
    keyword_repair: str = "off"  # off | conservative | extended
    expand_windows: bool = False
    infer_masks: bool = False
    repair_min_messages: int = 32
    repair_lookahead: int = 4
    repair_tlv_lookback: int = 16
    repair_prefix_entropy: float = 0.8
    repair_fragment_ratio: float = 0.25
    repair_header_support: float = 0.95
    repair_chain_support: float = 0.90

    # Stage 2 Self-constraints
    pos_for: Tuple[float, float, float] = (0.95, 0.01, 0.70)  # base, slope, floor
    pos_nfor: float = 0.60
    bituse_endian: str = "big"
    # R-14: Mode for D_max computation in bit-use constraint
    dmax_mode: str = "max_over_m"  # "max_over_m" | "m_equals_msb"

    # R-12: Probability clip range (None = no clamp, only 1e-12 numeric guard)
    prob_clip: Optional[Tuple[float, float]] = None

    # R-18: Clustering label mode
    cluster_label_mode: str = "per_direction"  # "per_direction" or "global"

    # Execution & Reproducibility
    seed: int = 0
    session_gap_s: float = 300.0
    direction_mode: str = "port"  # "port", "first_packet", "none"
    max_candidates: int = 64

    def __post_init__(self) -> None:
        if self.hartip_label not in ("outer", "command"):
            raise ValueError("Invalid hartip_label")
        if self.reference_validation not in ("readable", "strict"):
            raise ValueError("Invalid reference_validation")
        if self.stage1_normalize is None:
            self.stage1_normalize = self.method == "paper"
        if self.keyword_repair not in ("off", "conservative", "extended"):
            raise ValueError("Invalid keyword_repair")
        for key, lower, upper in (("repair_min_messages", 2, 1000000), ("repair_lookahead", 0, 256),
                                  ("repair_tlv_lookback", 0, 256)):
            value = getattr(self, key)
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"{key} must be an integer between {lower} and {upper}")
        for key in ("dimension_capacity", "similarity_coverage", "unique_partitions", "expand_windows", "infer_masks"):
            if type(getattr(self, key)) is not bool:
                raise ValueError(f"Invalid {key}")
        for key, lower in (("min_cluster_entropy", 0.0), ("bituse_weight", 0.5),
                           ("repair_prefix_entropy", 0.0), ("repair_fragment_ratio", 0.0),
                           ("repair_header_support", 0.0), ("repair_chain_support", 0.0)):
            value = getattr(self, key)
            if type(value) not in (int, float) or not lower <= value <= 1:
                raise ValueError(f"{key} must be between {lower} and 1")
            setattr(self, key, float(value))
        if self.method != "improved":
            self.keyword_repair = "off"
            self.expand_windows = self.infer_masks = False
            self.dimension_capacity = self.similarity_coverage = self.unique_partitions = False
            self.min_cluster_entropy = 0.0
            self.bituse_weight = 1.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: Optional[int] = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Config":
        if not isinstance(data, dict):
            raise ValueError("Expected a settings object")
        fields = {}
        for k, v in data.items():
            if k in cls.__dataclass_fields__:
                # Ensure tuples if expected
                current_val = getattr(cls, k, None)
                if isinstance(current_val, tuple) and isinstance(v, list):
                    fields[k] = tuple(v)
                else:
                    fields[k] = v
        cfg = cls(**fields)
        if data.get("struct_mode") == "mafft":
            cfg.struct_mode = "length"  # Earlier exports used this name for the length proxy.
        for key, options in {
            "method": ("improved", "paper", "legacy"), "hex_mode": ("unknown", "alternate"),
            "message_unit": ("frame", "application"), "modbus_label": ("raw", "base"),
            "dmax_mode": ("max_over_m", "m_equals_msb"),
            "direction_mode": ("port", "first_packet", "none"),
            "cluster_label_mode": ("per_direction", "global"),
            "bituse_endian": ("big", "little"),
            "pair_mode": ("joint", "independent"), "struct_mode": ("length", "alignment"),
        }.items():
            if getattr(cfg, key) not in options:
                raise ValueError(f"Invalid {key}")
        if any(type(n) is not int or n <= 0 for n in (cfg.sim_sample_size, cfg.sim_sample_pairs,
                cfg.max_candidates, cfg.stage1_top_k, cfg.tlv_min_repeats)):
            raise ValueError("Counts must be positive integers")
        for n in (cfg.tlv_t_len, cfg.tlv_l_len, *cfg.tlv_t_lens, *cfg.tlv_l_lens, *cfg.fo_lengths_for_candidates):
            if type(n) is not int or not 1 <= n <= 256:
                raise ValueError("Invalid field width")
        if type(cfg.stage1_normalize) is not bool:
            raise ValueError("Invalid stage1_normalize")
        return cfg

    @classmethod
    def from_json(cls, json_str: str) -> "Config":
        return cls.from_dict(json.loads(json_str))

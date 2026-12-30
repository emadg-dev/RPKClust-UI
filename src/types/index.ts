export interface DliOptions {
  preset?: string | Record<string, unknown>;
  variant?: string;
  label?: string;
  lengths?: number[];
}

export interface DliLayout {
  id: string;
  name: string;
  mode: string;
  fields: { name: string; type: string; bits: number | null }[];
}

export interface DliPreset {
  name: string;
  variants: DliLayout[];
}

export interface DatasetMeta {
  id: string;
  name: string;
  protocol: string;
  file: string;
  packets?: number;
  duplicate_of?: string | null;
  sha256?: string;
  localFile?: File;
  exists?: boolean;
  file_size_kb?: number;
}

export interface SourceMeta {
  id: string;
  name: string;
  short_name: string;
  datasets: DatasetMeta[];
  dli?: DliOptions;
}

export type PipelineStageId =
  'load' | 'boundary' | 'tagging' | 'candidates' | 'stage1' | 'stage2' | 'cluster' | 'metrics';

export type StageStatus = 'ok' | 'error' | 'skipped' | 'warn';

export interface PipelineStage {
  id: PipelineStageId;
  name: string;
  status: StageStatus;
  ms: number;
  headline: string;
  attention: string[];
  error?: string | null;
}

export interface TrueKeyword {
  offset: number;
  length: number;
  mask?: number;
  region?: string | null;
  name?: string | null;
  bits?: number[] | null;
  start_bit?: number;
  bit_length?: number;
  bit_ranges?: [number, number][];
}

export interface PipelineMeta {
  trace_id: string;
  dli?: {
    name: string;
    variant: string;
    label: string;
    mode: string;
    fields: DliLayout['fields'];
    wire_bits: number;
    file_padding_bits: number;
    layout_sha256: string;
    packet_sha256: string;
  };
  sha256: string;
  id_hash: string;
  evaluated: number;
  coverage: number;
  shortfall: number;
  available: number;
  frames?: number;
  direction_sources: string[];
  truth_version: string;
  reference_warnings: Record<string, number>;
  reference_classes: number;
  reference_spans: Record<string, number>;
  real_pairs: number;
  source_id: string;
  dataset_id: string;
  protocol: string;
  file: string | null;
  n_messages: number;
  synthetic: boolean;
  true_keyword: TrueKeyword | null;
  config_fingerprint: string;
  config_nondefault: Record<string, unknown>;
}

export interface DirectionStats {
  n: number;
  min: number;
  median: number;
  max: number;
}

export interface LoadSummary {
  per_direction: Record<string, DirectionStats>;
  sessions: number;
  paired_ratio: number;
  length_hist: Array<[number, number]>;
  capture_range: [number, number];
  dropped_by_cleaning: number;
  cleaning_info: {
    modbus_truncated: number;
    smb_datagrams: { source_ids: number[]; payload_offset: number; raw_hex: string }[];
    multi_unit_frames: number[][];
    reassembled: number;
    excluded: [number[], string][];
  };
  n_raw: number;
  file: string | null;
}

export interface BoundaryHit {
  rule: string;
  offset: number;
  length: number;
  info: Record<string, unknown>;
}

export interface BoundarySummary {
  B: number;
  min_len: number;
  hits: BoundaryHit[];
  true_B: number | null;
}

export interface TaggingSummary {
  n_hits: number;
  by_byte: Record<string, string[]>;
  multi_tag_bytes: number[];
}

export interface CandidatePoolItem {
  offset: number;
  length: number;
  region: string;
  kind: string;
  tlv_type: string | null;
  distinct: number;
  direction: string;
}

export interface CandidatesSummary {
  pool: CandidatePoolItem[];
  excluded: Record<string, string[]>;
  rescued: number[];
  S: number[];
  dropped: Record<string, number>;
  true_in_pool: boolean | null;
  missing_reason?: string | null;
  for_count: number;
  nfor_count: number;
}

export interface Stage1Raw {
  p_m: number;
  p_r: number;
  p_s: number;
}

export interface Stage1Row {
  offset: number;
  length: number;
  region: string;
  kind: string;
  n_clusters: number;
  n_distinct: number;
  dimension: { r_distinct: number; entropy: number | null; reasons: string[] } | null;
  equivalent_rank: number | null;
  m_coverage: number | null;
  singletons: number;
  raw: Stage1Raw;
  p_m: number;
  p_r: number;
  p_s: number;
  p_d: number;
  p_f: number;
  rank: number;
  is_true: boolean;
}

export interface Stage1Direction {
  top_k: number;
  method: {
    scoring?: 'size_weighted' | 'per_cluster' | 'legacy';
    pair_ranking?: { c2s: number[]; s2c: number[]; prior: number; posterior: number; rank: number }[];
  };
  rows: Stage1Row[];
}

export interface BitsInfo {
  msb: number;
  D: number;
  D_max: number;
  q_k: number[];
  p_k: number[];
}

export interface Stage2Row {
  match: 'exact' | 'partial' | 'miss' | 'mixed' | 'missing' | null;
  offset: number;
  length: number;
  region: string;
  p_bit: number;
  effective_bit: number;
  p_offset: number;
  p_f: number;
  posterior: number;
  rank: number;
  stage1_rank: number;
  is_true: boolean;
  bits: BitsInfo;
}

export interface FieldLocation {
  offset: number;
  length: number;
  mask?: number;
  required_header?: string;
}

export interface KeywordRepair {
  reason: 'keep' | 'prefix' | 'fragmentation' | 'length' | 'option';
  changed: boolean;
  before: FieldLocation;
  after: FieldLocation;
  messages: number;
  distinct: number;
  withheld?: string;
  entropy_retained?: number;
  length_evidence?: boolean;
  option_count?: number;
  header_support?: number;
  chain_support?: number;
  mask_search?: {
    length_nmi: number;
    best_nmi: number;
    best_masks: number[];
    equivalent: number[];
  };
}

export interface Stage2Direction {
  winner: FieldLocation | null;
  winner_match?: Stage2Row['match'];
  repair?: KeywordRepair;
  rows: Stage2Row[];
}

export interface ClusterRow {
  key: string;
  size: number;
  examples: number[];
}

export interface ClusterDirection {
  keyword: FieldLocation | null;
  clusters: ClusterRow[];
  none: number;
  unclassified: number;
}

export interface PerClusterRow {
  cluster: string;
  size: number;
  purity: number;
  top_label: string | null;
}

export interface ConfusionRow {
  cluster: string;
  label: string;
  count: number;
}

export interface FieldMatches {
  total: number;
  exact: number;
  partial: number;
  miss: number;
  missing: number;
  exact_ratio: number | null;
}

export interface MetricsSummary {
  field_matches: FieldMatches;
  per_direction: Record<
    string,
    {
      homogeneity: number | null;
      completeness: number | null;
      v_measure: number | null;
      field_matches: FieldMatches;
    }
  >;
  available: boolean;
  homogeneity: number | null;
  completeness: number | null;
  v_measure: number | null;
  per_cluster: PerClusterRow[];
  confusion: ConfusionRow[];
}

export type HealthSeverity = 'info' | 'warn' | 'error';

export interface HealthItem {
  id: string;
  severity: HealthSeverity;
  stage: string;
  text: string;
  data: Record<string, unknown>;
}

export interface ConsistencyMismatch {
  direction: string;
  candidate: number;
  field: string;
  pipeline: number;
  recomputed: number;
}

export interface ConsistencyInfo {
  ok: boolean;
  mismatches: ConsistencyMismatch[];
  skipped: string[];
}

export interface MessageSummary {
  keyword_ranges: [number, number][];
  id: number;
  direction: string;
  length: number;
  session_id: number;
  paired_id: number | null;
  cluster: string;
  label: string | null;
  hex: string;
  ts: number | null;
  source_ids: number[];
  unit: number;
  direction_source: string;
  truth: {
    valid: boolean;
    warning?: string | null;
    name?: string;
    raw_hex?: string;
    payload_offset?: number;
    payload_basis?: 'frame';
    inferred_offset: number | null;
    inferred_length: number | null;
    inferred_mask?: number | null;
    match: 'exact' | 'partial' | 'miss' | 'missing' | null;
    bit_ranges?: [number, number][];
    command_offset?: number | null;
    command?: number | null;
    commands?: string[];
    command_offsets?: number[];
    message_id?: number;
    protocol_version?: number;
    control_opcode?: number;
    base?: number;
    exception?: number | null;
    reason: string | null;
    input_label: string | null;
    extracted: string | null;
    disagreement?: boolean;
    offset?: number;
    length?: number;
    reconstruction: string;
    wire_start_bit?: number;
    wire_bits?: number;
    logical_bits?: number;
    padding_bits?: number;
    start_bit?: number;
    bit_length?: number;
    mask?: number;
  };
}

export interface PipelineTraceResponse {
  status: string;
  meta: PipelineMeta;
  stages: PipelineStage[];
  load: LoadSummary;
  boundary: BoundarySummary;
  tagging: TaggingSummary;
  candidates: CandidatesSummary;
  stage1: Record<string, Stage1Direction>;
  stage2: Record<string, Stage2Direction>;
  cluster: Record<string, ClusterDirection>;
  metrics: MetricsSummary;
  health: HealthItem[];
  consistency: ConsistencyInfo;
  messages: MessageSummary[];
}

// ---- message_trace (spec 4.2) ----

export interface MessageInfo {
  id: number;
  direction: string;
  length: number;
  session_id: number;
  paired_id: number | null;
  label: string | null;
  hex: string;
  truncated: boolean;
}

export type ByteStatus = 'excluded' | 'rescued' | 'available' | 'not_evaluated';

export interface ByteInfo {
  offset: number;
  hex: string;
  ascii: string;
  region: 'FOR' | 'NFOR';
  beyond_min_len: boolean;
  status: ByteStatus;
  tags: string[];
  exclusion_reasons: string[];
  in_S: boolean;
  candidate_ids: number[];
}

export interface RuleEval {
  rule: string;
  offset: number;
  length: number;
  fires: boolean;
  msg_ok: boolean | null;
  blocking: boolean | null;
  fraction_ok: number;
  detail: string;
  info: Record<string, unknown>;
}

export interface SimilarityInfo {
  inner_mean: number;
  inter_mean: number;
  n_inner: number;
  n_inter: number;
  formula: string;
}

export interface CouplingInfo {
  partner_id: number | null;
  partner_value: string | null;
  partner_direction: string | null;
  cluster_pr: number;
  formula: string;
}

export interface StructureInfo {
  length: number;
  cluster_median: number;
  deviation: number;
  cluster_ps: number;
  formula: string;
}

export interface DimensionInfo {
  r_distinct: number;
  r_single: number;
  entropy?: number | null;
  reasons?: string[];
  p_d: number;
}

export interface PathStage1 {
  p_m: number;
  p_r: number;
  p_s: number;
  p_d: number;
  p_f: number;
  rank: number;
}

export interface PathStage2 {
  in_top_k: boolean;
  int_value: number;
  msb: number;
  p_bit: number;
  effective_bit: number;
  p_offset: number;
  posterior: number;
  rank: number;
  q_k: number[];
  p_k: number[];
}

export interface CandidatePath {
  candidate_id: number;
  offset: number;
  length: number;
  region: string;
  kind: string;
  tlv_type: string | null;
  value: string | null;
  cluster_key: string | null;
  cluster_size: number;
  n_clusters: number;
  similarity: SimilarityInfo;
  coupling: CouplingInfo;
  structure: StructureInfo;
  dimension: DimensionInfo;
  stage1: PathStage1;
  stage2: PathStage2 | null;
  is_winner: boolean;
  is_true: boolean;
}

export interface FinalInfo {
  cluster: string;
  cluster_size: number;
  keyword: FieldLocation | null;
  repair?: KeywordRepair;
  label: string | null;
  cluster_pure: boolean | null;
}

export interface MessageTraceResponse {
  message: MessageInfo;
  bytes: ByteInfo[];
  rules: RuleEval[];
  offset_histograms: Record<string, Array<[string, number]>>;
  candidate_path: CandidatePath[];
  final: FinalInfo;
  status: string;
}

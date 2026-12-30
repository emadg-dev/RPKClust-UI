import type {
  MessageSummary,
  PipelineTraceResponse,
  SourceMeta,
  DatasetMeta,
  DliOptions,
  DliPreset,
  FieldMatches,
} from './types';

export interface ScoringOptions {
  keyword_repair: 'off' | 'conservative' | 'extended';
  expand_windows: boolean;
  infer_masks: boolean;
  repair_min_messages: number;
  repair_lookahead: number;
  repair_tlv_lookback: number;
  repair_prefix_entropy: number;
  repair_fragment_ratio: number;
  repair_header_support: number;
  repair_chain_support: number;
  dimension_capacity: boolean;
  min_cluster_entropy: number;
  similarity_coverage: boolean;
  unique_partitions: boolean;
  bituse_weight: number;
}
export type Config = Record<string, number | boolean | string | number[] | string[] | null> &
  Partial<ScoringOptions> & {
    hartip_label?: 'outer' | 'command';
    reference_validation?: 'readable' | 'strict';
  };

export interface Catalog {
  catalog: Record<string, SourceMeta>;
  defaults: Config;
  protocols: string[];
  dli_presets: Record<string, DliPreset>;
}

interface DatasetInput {
  kind: 'dataset';
  source_id: string;
  dataset_id: string;
}
interface UploadInput {
  kind: 'upload';
  format: 'hex' | 'pcap' | 'csv' | 'dli-bin' | 'dli-hex' | 'dli-json';
  dli?: DliOptions;
  protocol: string;
  text?: string;
  base64?: string;
}
export interface Source {
  sha256?: string;
  title: string;
  group: string;
  file: string;
  input: DatasetInput | UploadInput;
  localFile?: File;
}
export interface Plan {
  source: Source;
  scoped?: boolean;
  limit: number;
  config: Config;
}
export interface Run extends PipelineTraceResponse {
  plan: Plan;
  date: string;
}
export interface Group {
  name: string;
  direction: string;
  count: number;
  labeled: number;
  label?: string;
  purity?: number;
}
export interface Summary {
  truth_version: string;
  field_matches: FieldMatches;
  reference_classes: number;
  reference_warnings: Record<string, number>;
  source: string;
  dataset: string;
  limit: number;
  messages: number;
  labeled: number;
  clusters: number;
  boundary: number;
  sha256: string;
  packet_sha256?: string;
  dli_preset?: string;
  dli_variant?: string;
  dli_field?: string;
  id_hash: string;
  available: number;
  shortfall: number;
  undirected: string;
  c2s: string;
  s2c: string;
  homogeneity: number | null;
  completeness: number | null;
  v_measure: number | null;
  stage_ms: number;
  config: string;
}
export type Detail = 'load' | 'boundary' | 'ranking' | 'metrics' | 'pipeline' | 'traffic';

export interface StageEvent {
  stage: string;
  direction?: string | null;
  ms?: number;
  facts?: Record<string, string | boolean | number | null>;
  rows?: Record<string, unknown>[];
}

export const stages: Record<string, string> = {
  start: 'Starting Python',
  load: 'Loading messages',
  boundary: 'Detecting boundary',
  tagging: 'Tagging bytes',
  candidates: 'Generating candidates',
  stage1: 'Scoring candidates',
  stage2: 'Inferring keywords',
  cluster: 'Clustering messages',
  metrics: 'Evaluating clusters',
  overview: 'Checking results',
};

export const supportedFile = /\.(pcap(ng)?|cap|csv|txt|hex|input|tsv)$/i;
export const uploadLimit = 16 * 1024 ** 2;
export const inBrowser = import.meta.env.MODE === 'cloudflare';

export function folderSource(files: File[], dli?: DliOptions): SourceMeta {
  const name = files[0]?.webkitRelativePath.split('/')[0] || 'Local folder';
  const datasets = files
    .filter((f) => (dli ? /\.(bin|packets\.json|result\.json)$/i.test(f.name) : supportedFile.test(f.name)))
    .map((file) => {
      const path = file.webkitRelativePath || file.name;
      return {
        id: path,
        name: path.substring(path.indexOf('/') + 1),
        file: path,
        localFile: file,
        protocol: '',
        exists: file.size > 0 && file.size <= uploadLimit,
      };
    })
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  return { id: 'local', name, short_name: name, datasets, dli };
}

export function uploadSource(file: File, protocol: string, dli?: DliOptions): Source {
  if (dli)
    return {
      title: file.name,
      file: file.name,
      group: 'DLI',
      localFile: file,
      input: {
        kind: 'upload',
        format: /\.bin$/i.test(file.name) ? 'dli-bin' : 'dli-json',
        protocol: '',
        dli,
      },
    };
  const format = /\.(pcap(ng)?|cap)$/i.test(file.name) ? 'pcap' : /\.csv$/i.test(file.name) ? 'csv' : 'hex';
  return {
    title: file.name,
    file: format.toUpperCase(),
    group: 'Import',
    localFile: file,
    input: { kind: 'upload', format, protocol },
  };
}

export function dataset(source: SourceMeta, data: DatasetMeta, protocol = data.protocol): Source {
  if (data.localFile)
    return {
      ...uploadSource(data.localFile, protocol, source.dli),
      title: data.name,
      file: data.name,
      group: source.short_name,
    };
  return {
    title: data.name,
    group: source.short_name,
    file: data.file.split('/').pop()!,
    sha256: data.sha256,
    input: { kind: 'dataset', source_id: source.id, dataset_id: data.id },
  };
}

export function requestFor(plan: Plan) {
  return { workspace: true, input: { ...plan.source.input, max_messages: plan.limit }, config: plan.config };
}

// Keep one warm interpreter between runs. An abort terminates only the requesting worker.
let idle: Worker | undefined;

function browserApi<T>(
  body: object,
  signal: AbortSignal,
  progress?: (event: StageEvent) => void,
): Promise<T> {
  signal.throwIfAborted();
  const worker = idle ?? new Worker('/runner.js');
  idle = undefined;
  return new Promise<T>((resolve, reject) => {
    function stop(reason: unknown) {
      signal.removeEventListener('abort', abort);
      worker.terminate();
      reject(reason);
    }
    const abort = () => stop(signal.reason);
    signal.addEventListener('abort', abort, { once: true });
    worker.onerror = (e) => stop(Error(e.message || 'Could not load the Python worker.'));
    worker.onmessage = ({ data }) => {
      if (data.stage) return progress?.(data);
      if (data.status !== 'ok') return stop(Error(data.message || 'Analysis failed.'));
      signal.removeEventListener('abort', abort);
      worker.onmessage = worker.onerror = null;
      idle?.terminate();
      idle = worker;
      resolve(data);
    };
    worker.postMessage(JSON.stringify(body));
  });
}

export async function api<T>(
  body: object,
  signal: AbortSignal,
  progress?: (event: StageEvent) => void,
): Promise<T> {
  if (inBrowser) return browserApi<T>(body, signal, progress);
  const response = await fetch('/api/run', {
    method: 'POST',
    signal,
    body: JSON.stringify(body),
    headers: {
      'Content-Type': 'application/json',
      Accept: progress ? 'application/x-ndjson' : 'application/json',
    },
  });
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader();
  if (!reader) throw Error('Empty API response.');
  let pending = '';
  while (true) {
    const { value, done } = await reader.read();
    pending += value ?? '';
    const lines = pending.split('\n');
    pending = done ? '' : lines.pop()!;
    for (const line of lines) {
      if (!line.trim()) continue;
      let event;
      try {
        event = JSON.parse(line);
      } catch {
        throw Error('Unexpected API response. Run the Vite server with the Python backend.');
      }
      if (!response.ok || event.status === 'error') throw Error(event.message || 'Analysis failed.');
      if (event.stage) progress?.(event);
      else if (event.status === 'ok') return event as T;
    }
    if (done) throw Error('The runner stopped before returning a result.');
  }
}

export async function analyze(
  plan: Plan,
  signal: AbortSignal,
  progress: (event: StageEvent) => void,
): Promise<Run> {
  const { localFile, ...source } = plan.source;
  if (localFile && source.input.kind === 'upload') {
    if (!localFile.size || localFile.size > uploadLimit)
      throw Error('Choose a non-empty file of at most 16 MiB.');
    const base64 = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      const stop = () => reader.abort();
      signal.addEventListener('abort', stop, { once: true });
      reader.onloadend = () => signal.removeEventListener('abort', stop);
      reader.onload = () => resolve(String(reader.result).split(',')[1]);
      reader.onabort = () => reject(signal.reason);
      reader.onerror = () => reject(Error('Could not read the file. Select the location again.'));
      reader.readAsDataURL(localFile);
    });
    plan = { ...plan, source: { ...source, input: { ...source.input, base64 } } };
  }
  const result = await api<PipelineTraceResponse>(
    { cmd: 'pipeline_trace', ...requestFor(plan) },
    signal,
    progress,
  );
  return { ...result, plan, date: new Date().toISOString() };
}

export const percent = (n?: number | null) => (n == null ? '—' : `${(100 * n).toFixed(1)}%`);
export const duration = (n: number) =>
  n >= 1000 ? `${(n / 1000).toFixed(2)} s` : n > 0 && n < 0.1 ? '<0.1 ms' : `${Number(n.toFixed(1))} ms`;
export const number = (n: number) => n.toLocaleString('en-US');
export const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));
export const labeled = (run: Run) => run.messages.filter((m) => m.label != null).length;
export const total = (run: Run) => run.stages.reduce((s, item) => s + item.ms, 0);
export function winner(run: Run, dir: string) {
  const stage = run.stage2[dir] ?? run.stage2.both;
  if (!run.load.per_direction[dir] || !stage?.winner) return;
  const original = stage.rows[0];
  return {
    ...stage.winner,
    region: original?.region,
    posterior: stage.repair?.changed ? null : original?.posterior,
    match: stage.winner_match ?? original?.match,
    repaired: stage.repair?.changed,
  };
}
export const field = (row?: { offset: number; length: number; mask?: number } | null) =>
  row
    ? `${row.offset} / ${row.length} B${row.mask ? ' & 0x' + row.mask.toString(16).padStart(2, '0') : ''}`
    : '—';

export function groups(run: Run): Group[] {
  const metrics = new Map(run.metrics.per_cluster.map((c) => [c.cluster, c]));
  const map = new Map<string, Group>();
  for (const msg of run.messages) {
    const name = msg.cluster;
    const metric = metrics.get(name);
    if (!map.has(name))
      map.set(name, {
        name,
        direction: msg.direction,
        count: 0,
        labeled: metric?.size ?? 0,
        label: metric?.top_label ?? undefined,
        purity: metric?.purity,
      });
    map.get(name)!.count++;
  }
  return [...map.values()].sort((a, b) => b.count - a.count);
}

export function summary(run: Run): Summary {
  const { homogeneity, completeness, v_measure } = run.metrics;
  return {
    truth_version: run.meta.truth_version,
    field_matches: run.metrics.field_matches,
    reference_classes: run.meta.reference_classes,
    reference_warnings: run.meta.reference_warnings,
    source: run.plan.source.group,
    dataset: run.plan.source.title,
    limit: run.plan.limit,
    messages: run.messages.length,
    labeled: labeled(run),
    clusters: groups(run).length,
    boundary: run.boundary.B,
    sha256: run.meta.sha256,
    packet_sha256: run.meta.dli?.packet_sha256,
    dli_preset: run.meta.dli?.name,
    dli_variant: run.meta.dli?.variant,
    dli_field: run.meta.dli?.label,
    id_hash: run.meta.id_hash,
    available: run.meta.available,
    shortfall: run.meta.shortfall,
    undirected: field(winner(run, 'unk')),
    c2s: field(winner(run, 'c2s')),
    s2c: field(winner(run, 's2c')),
    homogeneity,
    completeness,
    v_measure,
    stage_ms: Number(total(run).toFixed(3)),
    config: run.meta.config_fingerprint,
  };
}

export function download(name: string, value: string, mime = 'application/json') {
  const url = URL.createObjectURL(new Blob([value], { type: mime + ';charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function csv<T extends object>(name: string, rows: T[]) {
  if (!rows.length) return;
  const keys = Object.keys(rows[0]) as (keyof T)[];
  const quote = (v: unknown) => {
    const s = v != null && typeof v === 'object' ? JSON.stringify(v) : String(v ?? '');
    const safe = typeof v === 'string' && /^\s*[=+@-]/.test(s) ? "'" + s : s;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const lines = [keys.map(quote).join(','), ...rows.map((row) => keys.map((k) => quote(row[k])).join(','))];
  download(name + '.csv', '\uFEFF' + lines.join('\r\n'), 'text/csv');
}

export function messageRow({ direction, label, hex, ...rest }: MessageSummary) {
  const { offset, length, payload_offset, inferred_offset, inferred_length, match, warning } = rest.truth;
  return {
    direction: direction === 'c2s' ? 0 : direction === 's2c' ? 1 : 'unk',
    type: label,
    hex,
    reference_offset: offset,
    reference_length: length,
    payload_offset,
    inferred_offset,
    inferred_length,
    field_match: match,
    reference_warning: warning,
    ...rest,
  };
}

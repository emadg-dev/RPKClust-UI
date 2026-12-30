import { useState } from 'react';
import { RotateCcw, Upload } from 'lucide-react';
import { type Config, type ScoringOptions, errorText } from '../workspace';
import { Alert, button, Dialog, label, link, primary } from './ui';

const previous: ScoringOptions = {
  keyword_repair: 'off',
  expand_windows: false,
  infer_masks: false,
  repair_min_messages: 32,
  repair_lookahead: 4,
  repair_tlv_lookback: 16,
  repair_prefix_entropy: 0.8,
  repair_fragment_ratio: 0.25,
  repair_header_support: 0.95,
  repair_chain_support: 0.9,
  dimension_capacity: false,
  min_cluster_entropy: 0,
  similarity_coverage: false,
  unique_partitions: false,
  bituse_weight: 1,
};

const tuning: Record<string, [string, number, number, number, string]> = {
  min_cluster_entropy: [
    'Minimum cluster entropy',
    0,
    1,
    0.01,
    '0–1 · Penalize imbalanced splits below this value. Set 0 to skip.',
  ],
  bituse_weight: ['Bit-use weight', 0.5, 1, 0.05, '0.5–1 · Full weight is 1. Bit-use is always active.'],
};
const adjustments: Record<string, [string, string]> = {
  expand_windows: [
    'Expand candidate windows',
    'Test unaligned pairs, constant padding and bytes beyond the boundary within the candidate limit.',
  ],
  infer_masks: [
    'Infer bit masks',
    'Test contiguous bits on single-byte winners. Keep the whole byte when the best masks tie.',
  ],
  dimension_capacity: [
    'Account for field width',
    'Check distinct values against the number a field can hold.',
  ],
  similarity_coverage: [
    'Account for missing similarity',
    'Give unmeasured groups neutral weight when other groups have evidence.',
  ],
  unique_partitions: [
    'Diversify the shortlist',
    'Keep the first field for each equivalent grouping. This can change the winning offset.',
  ],
};

const recoveryLimits: Record<string, [string, number, number, number]> = {
  repair_min_messages: ['Minimum messages', 2, 1000000, 1],
  repair_lookahead: ['Bytes past boundary', 0, 256, 1],
  repair_tlv_lookback: ['TLV lookback (bytes)', 0, 256, 1],
  repair_prefix_entropy: ['Minimum retained entropy', 0, 1, 0.01],
  repair_fragment_ratio: ['Minimum distinct ratio', 0, 1, 0.01],
  repair_header_support: ['Minimum header coverage', 0, 1, 0.01],
  repair_chain_support: ['Minimum TLV chain coverage', 0, 1, 0.01],
};

const limits: Record<string, [string, number, number, number]> = {
  ...recoveryLimits,
  stage1_top_k: ['Stage 1 top K', 1, 256, 1],
  max_candidates: ['Candidate limit', 1, 256, 1],
  sim_sample_pairs: ['Similarity pair limit', 1, 500000, 1],
  sim_sample_size: ['Similarity sample size', 1, 1000, 1],
  pair_min_ratio: ['Minimum pair ratio', 0, 1, 0.01],
  sparse_ratio: ['Sparse ratio', 0, 1, 0.001],
  session_gap_s: ['Session gap (seconds)', 0, 86400, 1],
  seed: ['Random seed', 0, 2147483647, 1],
  tlv_min_coverage: ['Min. TLV coverage', 0, 1, 0.01],
  tlv_min_presence: ['Min. TLV presence', 0, 1, 0.01],
  pos_nfor: ['NFOR position prior', 0, 1, 0.01],
};

const modes: Record<string, [string, Record<string, string>]> = {
  keyword_repair: [
    'Keyword recovery',
    {
      off: 'Off · original ranking',
      conservative: 'Conservative',
      extended: 'Extended · allow shorter prefixes',
    },
  ],
  direction_mode: [
    'Direction mode',
    { port: 'Lower port', first_packet: 'First sender', none: 'Alternating' },
  ],
  method: ['Inference', { improved: 'Improved', paper: 'Audit v2', legacy: 'Historical rules' }],
  hex_mode: ['Plain hex', { unknown: 'Unknown direction', alternate: 'Synthetic pairs' }],
  message_unit: ['Message unit', { frame: 'Frame', application: 'Application message' }],
  modbus_label: ['Modbus labels', { raw: 'Raw function', base: 'Base function' }],
  hartip_label: ['HART-IP labels', { outer: 'Message type + ID', command: 'Embedded command' }],
  reference_validation: [
    'Reference checks',
    { readable: 'Keep flagged labels', strict: 'Exclude flagged labels' },
  ],
  pair_mode: ['Key ranking', { joint: 'Joint', independent: 'Independent' }],
  struct_mode: ['Similarity / structure', { length: 'Position / length', alignment: 'Alignment control' }],
};

const switches: Record<string, string> = {
  stage1_normalize: 'Normalize stage 1',
  tlv_auto_params: 'Auto-detect TLV format',
  enable_float: 'Float detector',
  enable_length: 'Length detector',
  boundary_include_extra_rules: 'Extra boundary rules',
};

function validate(data: Config, defaults: Config): Config {
  if (!data || Array.isArray(data) || typeof data !== 'object') throw Error('Expected a settings object.');
  // Earlier exports included inactive settings that had no effect on inference.
  const next = { ...defaults };
  if (data.method === 'paper') next.stage1_normalize = true;
  for (const [k, v] of Object.entries(data)) {
    if (
      [
        'boundary_per_direction',
        'boundary_require_contiguous',
        'boundary_min_msgs',
        'predicate_mode',
        'seq_match_ratio',
      ].includes(k)
    )
      continue;
    if (k === 'struct_mode' && v === 'mafft') continue;
    const original = defaults[k];
    const fail = () => {
      throw Error('Invalid setting · ' + k);
    };
    if (!Object.hasOwn(defaults, k)) fail();
    if (k === 'candidate_max_distinct_ratio') {
      if (v !== null && (typeof v !== 'number' || v < 0 || v > 1)) fail();
    } else if (k === 'prob_clip' || k === 'norm_range' || k === 'pos_for') {
      if (v === null && k === 'prob_clip') continue;
      if (
        !Array.isArray(v) ||
        v.length !== (k === 'pos_for' ? 3 : 2) ||
        v.some((x) => typeof x !== 'number' || x < 0 || x > 1) ||
        (k !== 'pos_for' && v[0] >= v[1])
      )
        fail();
    } else if (Array.isArray(original)) {
      if (
        !Array.isArray(v) ||
        v.length > 32 ||
        (original[0] && typeof original[0] === 'number'
          ? !v.length || v.some((x) => !Number.isInteger(x) || +x < 1 || +x > 32)
          : v.some((x) => typeof x !== 'string'))
      )
        fail();
    } else if (typeof v !== typeof original) fail();
    if (typeof v === 'number') {
      const bound = limits[k] ?? tuning[k];
      if (
        !Number.isFinite(v) ||
        (bound && (v < bound[1] || v > bound[2] || (bound[3] === 1 && !Number.isInteger(v))))
      )
        fail();
      if (
        ['tlv_t_len', 'tlv_l_len', 'tlv_min_repeats', 'const_max_len'].includes(k) &&
        (!Number.isInteger(v) || v <= 0 || v > 256)
      )
        fail();
    }
    if (Object.hasOwn(modes, k) && !Object.hasOwn(modes[k][1], String(v))) fail();
    if (k === 'direction_mode' && !['port', 'first_packet', 'none'].includes(String(v))) fail();
    next[k] = v;
    if (k.endsWith('_endian') && !['little', 'big'].includes(String(v))) fail();
  }
  if (next.method !== 'improved') Object.assign(next, previous);
  return next;
}

export function Settings({
  config,
  defaults,
  close,
  save,
  target,
}: {
  target?: string;
  config: Config;
  defaults: Config;
  close: () => void;
  save: (c: Config) => void;
}) {
  const [values, setValues] = useState(config);
  const [advanced, setAdvanced] = useState(false);
  const [json, setJson] = useState('');
  const [error, setError] = useState('');
  function update(key: string, value: Config[string]) {
    const next = { ...values, [key]: value };
    if (key === 'method') {
      next.stage1_normalize = value === 'paper';
      for (const k of Object.keys(previous)) {
        next[k] = value === 'improved' ? defaults[k] : previous[k as keyof ScoringOptions];
      }
    }
    setValues(next);
  }
  function reset(next: Config) {
    setValues(next);
    setAdvanced(false);
    setError('');
  }
  function apply(done: boolean) {
    try {
      const next = validate(advanced ? JSON.parse(json) : values, defaults);
      if (done && target) {
        const keys = [
          ...Object.keys(previous),
          'stage1_top_k',
          'max_candidates',
          'sim_sample_size',
          'sim_sample_pairs',
          'pair_min_ratio',
        ];
        save(Object.fromEntries(keys.map((k) => [k, next[k]])));
      } else if (done) save(next);
      else reset(next);
    } catch (e) {
      setError(errorText(e));
    }
  }
  async function load(file?: File) {
    if (!file) return;
    try {
      if (file.size > 65536) throw Error('Select a settings JSON file up to 64 KiB.');
      reset(validate(JSON.parse(await file.text()), defaults));
    } catch (e) {
      setError(errorText(e));
    }
  }
  function choice(k: string) {
    const [title, choices] = modes[k];
    return (
      <label key={k}>
        <span className={label}>{title}</span>
        <select
          className="w-full"
          value={String(values[k])}
          onChange={(e) => update(k, e.target.value)}
          disabled={values.method === 'legacy' && ['struct_mode', 'pair_mode'].includes(k)}
        >
          {Object.entries(choices).map(([v, name]) => (
            <option key={v} value={v}>
              {name}
            </option>
          ))}
        </select>
      </label>
    );
  }
  function numeric(k: string) {
    const [title, min, max, step] = limits[k];
    return (
      <label key={k}>
        <span className={label}>{title}</span>
        <input
          type="number"
          className="w-full"
          min={min}
          max={max}
          step={step}
          value={String(values[k] ?? '')}
          onChange={(e) => update(k, e.target.value === '' ? null : +e.target.value)}
        />
      </label>
    );
  }
  function toggle(key: string) {
    return (
      <label key={key} className="flex items-center gap-2">
        <input type="checkbox" checked={!!values[key]} onChange={(e) => update(key, e.target.checked)} />
        {switches[key]}
      </label>
    );
  }
  return (
    <Dialog title={target ? 'Dataset scoring' : 'Analysis settings'} onClose={close} wide>
      {target ? (
        <p className="text-muted">
          <strong className="block wrap-anywhere text-slate-100">{target}</strong>
          Save scoring and sampling limits for this dataset in Improved benchmarks. Identical catalog files
          share these settings.
        </p>
      ) : (
        <div className="flex flex-wrap justify-between gap-3">
          <label className={`${button} cursor-pointer focus-within:ring-1 focus-within:ring-mint`}>
            <Upload size={15} />
            Load settings
            <input
              className="sr-only"
              type="file"
              accept=".json"
              onChange={(e) => {
                load(e.target.files?.[0]);
                e.target.value = '';
              }}
            />
          </label>
          <button className={link} onClick={() => reset(defaults)}>
            <RotateCcw size={15} />
            Restore defaults
          </button>
        </div>
      )}
      {advanced ? (
        <textarea
          aria-label="Configuration JSON"
          className="w-full font-mono text-xs leading-5"
          rows={17}
          value={json}
          onChange={(e) => setJson(e.target.value)}
        />
      ) : (
        <>
          {!target && (
            <div className="grid gap-3 sm:grid-cols-3">
              {['method', 'pair_mode', 'struct_mode'].map(choice)}
            </div>
          )}
          <div className="rounded-xl border border-edge bg-base/40 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">Keyword scoring</h3>
              {values.method === 'improved' && (
                <button className={link} onClick={() => setValues({ ...values, ...previous })}>
                  Use previous scoring
                </button>
              )}
            </div>
            {values.method === 'improved' ? (
              <>
                <div className="mt-4 grid items-end gap-3 sm:grid-cols-2">
                  {choice('keyword_repair')}
                  <p className="text-xs leading-5 text-muted">
                    Conservative checks for length bytes, excessive splits and recurring TLV options. Extended
                    can also shorten the winning window.
                  </p>
                </div>
                <div className="my-4 grid gap-4 sm:grid-cols-2">
                  {Object.entries(tuning).map(([k, [title, min, max, step, hint]]) => (
                    <label key={k}>
                      <span className={label}>{title}</span>
                      <input
                        type="number"
                        aria-label={title}
                        className="w-full"
                        min={min}
                        max={max}
                        step={step}
                        value={String(values[k] ?? '')}
                        onChange={(e) => update(k, e.target.value === '' ? null : +e.target.value)}
                      />
                      <span className="mt-1 block text-xs text-muted">{hint}</span>
                    </label>
                  ))}
                </div>
                <div className="grid gap-3">
                  {Object.entries(adjustments).map(([k, [title, hint]]) => (
                    <label key={k} className="flex cursor-pointer items-start gap-3">
                      <input
                        type="checkbox"
                        className="mt-0.5 shrink-0"
                        aria-label={title}
                        checked={!!values[k]}
                        onChange={(e) => update(k, e.target.checked)}
                      />
                      <span>
                        {title}
                        <span className="block text-xs leading-5 text-muted">{hint}</span>
                      </span>
                    </label>
                  ))}
                </div>
                <details className="mt-4 border-t border-edge">
                  <summary>Recovery thresholds</summary>
                  <div className="grid gap-3 sm:grid-cols-2">{Object.keys(recoveryLimits).map(numeric)}</div>
                </details>
              </>
            ) : (
              <p className="mt-2 text-sm text-muted">
                This profile uses its original scoring and full Bit-use weight. Choose Improved to tune it.
              </p>
            )}
          </div>
          {!target && (
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
              {toggle('stage1_normalize')}
              <label className="flex items-center gap-2">
                Bit byte order
                <select
                  value={String(values.bituse_endian)}
                  onChange={(e) => update('bituse_endian', e.target.value)}
                >
                  <option value="big">Big-endian</option>
                  <option value="little">Little-endian</option>
                </select>
              </label>
            </div>
          )}
          <details className="border-t border-edge">
            <summary>Sampling &amp; candidate limits</summary>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {[
                'stage1_top_k',
                'max_candidates',
                'sim_sample_size',
                'sim_sample_pairs',
                ...(target ? [] : ['seed']),
                'pair_min_ratio',
              ].map(numeric)}
            </div>
            <p className="mt-2 text-xs text-muted">
              The sample size limits similarity scoring per direction. The message limit controls the whole
              run.
            </p>
          </details>
          {!target && (
            <details className="border-t border-edge">
              <summary>Input, labels &amp; detectors</summary>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {[
                  'direction_mode',
                  'hex_mode',
                  'message_unit',
                  'modbus_label',
                  'hartip_label',
                  'reference_validation',
                ].map(choice)}
                {['sparse_ratio', 'session_gap_s', 'tlv_min_coverage', 'tlv_min_presence', 'pos_nfor'].map(
                  numeric,
                )}
              </div>
              <p className="mt-2 text-xs leading-5 text-muted">
                Application mode reassembles DNP3, separates Modbus and BGP messages, removes SMB prefixes,
                includes SMB datagrams and splits SMB2 commands. For EtherCAT it scores each datagram. Frame
                mode scores the first EtherCAT command. Reference checks affect scores only.
              </p>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {Object.keys(switches)
                  .filter((k) => k !== 'stage1_normalize')
                  .map(toggle)}
              </div>
            </details>
          )}
        </>
      )}
      <div className="sticky bottom-0 z-10 -mx-5 -mb-5 space-y-3 border-t border-edge bg-panel p-5 sm:-mx-6 sm:-mb-6">
        {error && <Alert>{error}</Alert>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          {target ? (
            <button className={link} onClick={close}>
              Cancel
            </button>
          ) : (
            <button
              className={link}
              onClick={() => {
                if (advanced) apply(false);
                else {
                  setJson(JSON.stringify(values, null, 2));
                  setAdvanced(true);
                }
              }}
            >
              {advanced ? 'Back to controls' : 'Edit full configuration JSON'}
            </button>
          )}
          <button className={primary} onClick={() => apply(true)}>
            {target ? 'Save for dataset' : 'Save settings'}
          </button>
        </div>
      </div>
    </Dialog>
  );
}

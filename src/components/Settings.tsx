import { useState } from 'react';
import { RotateCcw, Upload } from 'lucide-react';
import { type Config, errorText } from '../workspace';
import { Alert, button, Dialog, label, link, primary } from './ui';

const limits: Record<string, [string, number, number, number]> = {
  stage1_top_k: ['Stage 1 top K', 1, 256, 1],
  max_candidates: ['Candidate limit', 1, 256, 1],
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
  method: ['Inference', { improved: 'Improved', paper: 'Audit v2', legacy: 'Historical rules' }],
  hex_mode: ['Plain hex', { unknown: 'Unknown direction', alternate: 'Synthetic pairs' }],
  message_unit: ['DNP3 / Modbus unit', { frame: 'Frame', application: 'Application message' }],
  modbus_label: ['Modbus labels', { raw: 'Raw function', base: 'Base function' }],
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
      const bound = limits[k];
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
  return next;
}

export function Settings({
  config,
  defaults,
  close,
  save,
}: {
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
      if (done) save(next);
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
  return (
    <Dialog title="Analysis settings" onClose={close} wide>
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
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <label>
              <span className={label}>Direction mode</span>
              <select
                className="w-full"
                value={String(values.direction_mode)}
                onChange={(e) => update('direction_mode', e.target.value)}
              >
                <option value="port">Lower port</option>
                <option value="first_packet">First sender</option>
                <option value="none">Alternating</option>
              </select>
            </label>
            {Object.entries(modes).map(([k, [title, choices]]) => (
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
            ))}
            {Object.entries(limits).map(([k, [title, min, max, step]]) => (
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
            ))}
            <label>
              <span className={label}>Bit byte order</span>
              <select
                className="w-full"
                value={String(values.bituse_endian)}
                onChange={(e) => update('bituse_endian', e.target.value)}
              >
                <option value="big">Big-endian</option>
                <option value="little">Little-endian</option>
              </select>
            </label>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {Object.entries(switches).map(([key, title]) => (
              <label key={key} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={!!values[key]}
                  onChange={(e) => update(key, e.target.checked)}
                />
                {title}
              </label>
            ))}
          </div>
        </>
      )}
      {error && <Alert>{error}</Alert>}
      <div className="flex flex-wrap justify-between gap-3">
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
        <button className={primary} onClick={() => apply(true)}>
          Save settings
        </button>
      </div>
    </Dialog>
  );
}

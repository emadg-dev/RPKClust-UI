import { useEffect, useState } from 'react';
import { FileUp, FolderOpen, Play, Plus, Trash2 } from 'lucide-react';
import type { DliOptions, DliPreset, SourceMeta } from '../types';
import { api, folderSource, uploadLimit, uploadSource, type Source } from '../workspace';
import { Alert, button, label, link, primary } from './ui';

interface Saved {
  id: string;
  definition: Record<string, unknown>;
  preset: DliPreset;
  labels?: Record<string, string>;
}

const storage = 'rpkclust.dli.presets.v1';
function savedPresets(): Saved[] {
  try {
    const saved = JSON.parse(localStorage.getItem(storage) || '[]');
    return Array.isArray(saved)
      ? saved.filter((item) => item?.preset?.variants?.length && item.definition)
      : [];
  } catch {
    return [];
  }
}

export function DliImport({
  builtins,
  initialFile,
  current,
  limit,
  start,
  openFolder,
}: {
  builtins: Record<string, DliPreset>;
  initialFile?: File;
  current?: Source;
  limit: number;
  start: (source: Source) => void;
  openFolder: (folder: SourceMeta) => void;
}) {
  const prior = current?.input.kind === 'upload' ? current.input : undefined;
  const previous = prior?.dli;
  const [saved, setSaved] = useState(savedPresets);
  const [id, setId] = useState(() =>
    typeof previous?.preset === 'string'
      ? previous.preset
      : (saved.find((s) => JSON.stringify(s.definition) === JSON.stringify(previous?.preset))?.id ?? ''),
  );
  const [variant, setVariant] = useState(previous?.variant ?? '');
  const [field, setField] = useState<string | undefined>(previous?.label);
  const [file, setFile] = useState(initialFile ?? (previous ? current?.localFile : undefined));
  const [hex, setHex] = useState(previous && !initialFile ? (prior?.text ?? '') : '');
  const [paste, setPaste] = useState(!!hex && !initialFile);
  const [lengths, setLengths] = useState(previous?.lengths?.join(', ') ?? '');
  const [adding, setAdding] = useState(false);
  const [json, setJson] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const custom = saved.find((s) => s.id === id);
  const preset = custom?.preset ?? builtins[id];
  const layout = preset?.variants.find((v) => v.id === variant) ?? preset?.variants[0];
  const fields = layout?.fields ?? [];
  const recommended = fields.find(
    (f) =>
      f.bits != null &&
      f.bits <= 128 &&
      /^(functioncode|opcode|messagetype|type|frametype|ethertype|protocol|identifier11|identifiera|pid|protectedid|frameid|fid|fc|command)$/i.test(
        f.name,
      ),
  );
  const combined =
    id.startsWith('can.') && fields.some((f) => f.name === 'IdentifierB')
      ? 'IdentifierA+IdentifierB'
      : id === 'wifi.ieee802_11.mac'
        ? 'FrameType+Subtype'
        : undefined;
  const selected = field ?? custom?.labels?.[layout?.id] ?? combined ?? recommended?.name ?? '';
  const fixed = fields.every((f) => f.bits != null);
  const size = fields.reduce((n, f) => n + (f.bits ?? 0), 0);

  function choose(key: string) {
    setId(key);
    setVariant('');
    setField(undefined);
    setError('');
  }

  function store(next: Saved[]) {
    localStorage.setItem(storage, JSON.stringify(next));
    setSaved(next);
  }

  async function save() {
    setError('');
    setSaving(true);
    try {
      const definition = JSON.parse(json);
      const { preset } = await api<{ preset: DliPreset }>(
        { cmd: 'dli_preset', definition },
        new AbortController().signal,
      );
      const existing = saved.find((s) => JSON.stringify(s.definition) === JSON.stringify(definition));
      const key = existing?.id ?? 'user-' + Date.now();
      if (!existing) store([...saved, { id: key, definition, preset }]);
      choose(key);
      setJson('');
      setAdding(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save this preset. Check browser storage.');
    } finally {
      setSaving(false);
    }
  }

  function options(): DliOptions {
    const sizes = lengths.trim()
      ? lengths
          .trim()
          .split(/[,\s]+/)
          .map(Number)
      : undefined;
    if (sizes?.some((n) => !Number.isSafeInteger(n) || n <= 0))
      throw Error('Use positive bit lengths separated by commas.');
    return {
      preset: custom?.definition ?? (id || undefined),
      variant: layout?.id,
      label: selected,
      lengths: sizes,
    };
  }

  function submit() {
    try {
      const dli = options();
      if (paste)
        start({
          title: preset?.name ?? 'DLI hex',
          file: 'Combined hex',
          group: 'DLI',
          input: { kind: 'upload', format: 'dli-hex', protocol: '', dli, text: hex },
        });
      else if (file) start(uploadSource(file, '', dli));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    if (initialFile) void chooseFile(initialFile);
  }, [initialFile]);

  async function chooseFile(f?: File) {
    setError('');
    if (f && (!/\.(bin|json)$/i.test(f.name) || !f.size || f.size > uploadLimit)) {
      setFile(undefined);
      setError('Choose a non-empty .bin or packet JSON file up to 16 MiB.');
      return;
    }
    if (f && /\.json$/i.test(f.name) && f.size <= 512 * 1024) {
      try {
        const source = await f.text();
        if (JSON.parse(source)?.schemaVersion != null) {
          setFile(undefined);
          setJson(source);
          setAdding(true);
          return;
        }
      } catch {
        setError('Could not read the selected JSON file.');
        setFile(undefined);
        return;
      }
    }
    setFile(f);
  }

  if (adding)
    return (
      <>
        <div className="flex items-center justify-between">
          <h2>Add DLI preset</h2>
          <label className={button + ' cursor-pointer'}>
            <FileUp size={15} />
            Load JSON
            <input
              aria-label="Choose preset JSON"
              type="file"
              className="sr-only"
              accept=".json"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                e.target.value = '';
                if (!f) return;
                if (f.size > 512 * 1024) {
                  setError('Presets are limited to 512 KiB.');
                  return;
                }
                try {
                  setJson(await f.text());
                  setError('');
                } catch {
                  setError('Could not read the selected preset.');
                }
              }}
            />
          </label>
        </div>
        <textarea
          aria-label="DLI preset JSON"
          className="w-full font-mono text-xs leading-5"
          rows={9}
          spellCheck={false}
          value={json}
          onChange={(e) => setJson(e.target.value)}
          placeholder="Paste a .protocol.json, .dli.json or Standards Library definition"
        />
        <p className="text-xs leading-5 text-muted">
          The Python runner validates the final packet layout. The definition, including any literal values,
          is saved in this browser. Supported versions are project 1, protocol 1.0 and standards 2.0.
        </p>
        {error && <Alert>{error}</Alert>}
        <div className="flex justify-end gap-3">
          <button
            className={button}
            disabled={saving}
            onClick={() => {
              setAdding(false);
              setError('');
            }}
          >
            Back
          </button>
          <button className={primary} onClick={save} disabled={!json.trim() || saving}>
            {saving ? 'Checking…' : 'Validate and save'}
          </button>
        </div>
      </>
    );

  return (
    <>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="dli-preset" className="text-sm font-medium">
            DLI packet preset
          </label>
          <div className="flex gap-4">
            {custom && (
              <button
                className={link}
                aria-label="Remove saved preset"
                onClick={() => {
                  if (!confirm('Remove this preset from this browser?')) return;
                  try {
                    store(saved.filter((s) => s.id !== id));
                    choose('');
                  } catch {
                    setError('Could not update browser storage.');
                  }
                }}
              >
                <Trash2 size={14} />
                Remove
              </button>
            )}
            <button
              className={link}
              onClick={() => {
                setAdding(true);
                setError('');
              }}
            >
              <Plus size={15} />
              Add preset
            </button>
          </div>
        </div>
        <select className="w-full" id="dli-preset" value={id} onChange={(e) => choose(e.target.value)}>
          <option value="">No preset · use explicit packet lengths</option>
          {saved.length > 0 && (
            <optgroup label="Saved in this browser">
              {saved.map((s, i) => (
                <option key={s.id} value={s.id}>
                  {i + 1} · {s.preset.name}
                </option>
              ))}
            </optgroup>
          )}
          {[false, true].map((standard) => (
            <optgroup
              key={String(standard)}
              label={standard ? 'Standards Library · Builder snapshots' : 'Protocol presets'}
            >
              {Object.entries(builtins)
                .filter(([k]) => k.startsWith('builtin_') !== standard)
                .map(([k, p]) => (
                  <option key={k} value={k}>
                    {p.name}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        {layout && (
          <>
            {preset.variants.length > 1 && (
              <label className="block">
                <span className={label}>Frame variant</span>
                <select
                  className="w-full"
                  value={layout.id}
                  onChange={(e) => {
                    setVariant(e.target.value);
                    setField(undefined);
                  }}
                >
                  {preset.variants.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="block">
              <span className={label}>Ground truth field · evaluation only</span>
              <select
                aria-label="DLI reference field"
                className="w-full"
                value={selected}
                onChange={(e) => {
                  const next = e.target.value;
                  setField(next);
                  if (custom)
                    try {
                      store(
                        saved.map((s) =>
                          s === custom ? { ...s, labels: { ...s.labels, [layout.id]: next } } : s,
                        ),
                      );
                    } catch {
                      setError('Could not save this choice in the browser.');
                    }
                }}
              >
                <option value="">Skip ground truth</option>
                {combined && (
                  <option value={combined}>
                    {combined} · {combined.startsWith('Identifier') ? '29' : '6'} bits
                  </option>
                )}
                {fields.map((f) => (
                  <option key={f.name} value={f.name} disabled={f.bits === null || f.bits > 128}>
                    {f.name} · {f.bits == null ? 'variable' : f.bits + ' bits'} · {f.type}
                  </option>
                ))}
              </select>
            </label>
            {combined && selected === 'IdentifierA' && (
              <Alert>
                Identifier A covers only 11 bits. Select both fields for the complete 29-bit CAN ID.
              </Alert>
            )}
            {combined && selected === 'FrameType' && (
              <Alert>Frame type alone groups different Wi-Fi subtypes together.</Alert>
            )}
            {['builtin_udp', 'builtin_tcp'].includes(id) && selected === 'Protocol' && (
              <Alert>
                This preset field identifies the transport. Choose a payload field to distinguish application
                messages.
              </Alert>
            )}
            <details className="text-xs leading-5 text-muted">
              <summary>
                {fields.length} fields · {fixed ? size + ' logical bits' : 'Variable length'} ·{' '}
                {layout.mode === 'None' ? 'Unencoded' : layout.mode}
              </summary>
              {fields.map((f, i) => {
                const before = fields.slice(0, i);
                const offset = before.some((x) => x.bits === null)
                  ? '—'
                  : before.reduce((n, x) => n + (x.bits ?? 0), 0);
                return (
                  <div key={f.name} className={'flex gap-3 py-1 ' + (selected === f.name ? 'text-mint' : '')}>
                    <span className="w-16 shrink-0">Bit {offset}</span>
                    <span className="flex-1 wrap-anywhere">{f.name}</span>
                    <span>{f.bits ?? 'Variable'} bits</span>
                  </div>
                );
              })}
            </details>
          </>
        )}
      </div>
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm">Packet output</span>
          <button
            className={link}
            onClick={() => {
              setPaste(!paste);
              setError('');
            }}
          >
            {paste ? 'Use file' : 'Paste combined hex'}
          </button>
        </div>
        {paste ? (
          <textarea
            aria-label="DLI combined hex"
            rows={3}
            className="w-full font-mono text-xs"
            placeholder="Use only complete DLI hex output"
            value={hex}
            onChange={(e) => setHex(e.target.value)}
          />
        ) : (
          <label
            className="block cursor-pointer rounded-xl border border-dashed border-slate-500 bg-base p-3 sm:p-5 text-center hover:border-mint focus-within:border-mint"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              chooseFile(e.dataTransfer.files[0]);
            }}
          >
            <input
              aria-label="DLI packet file"
              className="sr-only"
              type="file"
              accept=".bin,.json"
              onChange={(e) => {
                chooseFile(e.target.files?.[0]);
                e.target.value = '';
              }}
            />
            <FileUp className="mx-auto mb-2 text-mint" />
            <span className="block wrap-anywhere font-semibold">
              {file?.name ?? 'Choose .bin or packet JSON'}
            </span>
            <span className="mt-1 block text-xs text-muted">
              DLI Builder · Packet mode · up to 2,000,000 bits
            </span>
          </label>
        )}
        <p className="text-xs leading-5 text-muted">
          {paste
            ? 'Copy Hex can truncate the stream. Use Download .bin for long runs.'
            : 'Use the preset and variant that generated this file. Raw .bin has no packet boundaries.'}{' '}
          Direction and time stay unknown.{' '}
          {layout && !fixed && 'Use the exact project and seed for generated lengths.'}
        </p>
      </div>
      <details open={!layout || !fixed || !!lengths}>
        <summary className="text-xs text-muted">Explicit packet sizes · optional for fixed layouts</summary>
        <input
          className="mt-2 w-full"
          aria-label="DLI wire lengths"
          placeholder="Wire bits per packet, e.g. 108 or 64, 80, 72"
          value={lengths}
          onChange={(e) => setLengths(e.target.value)}
        />
      </details>
      {error && <Alert>{error}</Alert>}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className={link + ' cursor-pointer focus-within:underline'}>
          <FolderOpen size={16} />
          Packet folder
          <input
            ref={(el) => el?.setAttribute('webkitdirectory', '')}
            className="sr-only"
            aria-label="DLI packet folder"
            type="file"
            multiple
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = '';
              if (!files.length) return;
              try {
                const folder = folderSource(files, options());
                if (!folder.datasets.length)
                  throw Error('Choose a folder with .bin, .result.json or .packets.json files.');
                openFolder(folder);
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          />
        </label>
        <button
          className={primary + ' max-sm:px-2 max-sm:text-xs'}
          disabled={
            (paste ? !hex.trim() : !file) ||
            (!layout && !lengths.trim() && (paste || /\.bin$/i.test(file?.name ?? '')))
          }
          onClick={submit}
        >
          <Play size={15} />
          Analyze up to {limit} packets
        </button>
      </div>
    </>
  );
}

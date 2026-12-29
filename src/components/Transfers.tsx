import { useEffect, useRef, useState } from 'react';
import {
  Database,
  FileCode2,
  FileText,
  FileUp,
  FileSpreadsheet,
  Play,
  Search,
  Settings2,
} from 'lucide-react';
import { FIG1_HEX } from '../constants';
import {
  csv,
  dataset,
  download,
  errorText,
  groups,
  messageRow,
  summary,
  type Catalog,
  type Run,
  type Source,
} from '../workspace';
import { Alert, button, Dialog, label, link, primary } from './ui';

type Mode = 'Datasets' | 'Upload' | 'Paste hex';

async function readFile(file: File): Promise<string> {
  if (file.size === 0 || file.size > 16 * 1024 ** 2)
    throw Error('Choose a non-empty file of at most 16 MiB.');
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = () => reject(Error('Could not read the file.'));
    reader.readAsDataURL(file);
  });
}

export function ImportDialog({
  catalog,
  current,
  mode,
  limit,
  start,
  close,
}: {
  catalog: Catalog;
  current?: Source;
  mode: Mode;
  limit: number;
  start: (source: Source) => void;
  close: () => void;
}) {
  const [tab, setTab] = useState<Mode>(mode);
  const [query, setQuery] = useState('');
  const [group, setGroup] = useState(
    current?.input.kind === 'dataset' ? current.input.source_id : Object.keys(catalog.catalog)[0],
  );
  const [text, setText] = useState(current?.input.kind === 'upload' ? (current.input.text ?? '') : '');
  const [file, setFile] = useState<File>();
  const [protocol, setProtocol] = useState('');
  const [error, setError] = useState('');
  const [reading, setReading] = useState(false);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  const source = catalog.catalog[group];
  const items =
    source?.datasets.filter((item) =>
      `${item.name} ${item.file}`.toLowerCase().includes(query.toLowerCase()),
    ) ?? [];
  function choose(f?: File) {
    setError('');
    if (f && !/\.(pcap(ng)?|cap|csv|txt|hex|input|tsv)$/i.test(f.name)) {
      setError('Unsupported extension. Choose a capture, CSV or hex text.');
      setFile(undefined);
    } else setFile(f);
  }
  async function submit() {
    setReading(true);
    try {
      if (tab === 'Paste hex') {
        start({
          title: 'Pasted trace',
          file: 'Hex text',
          group: 'Import',
          input: { kind: 'upload', format: 'hex', text, protocol },
        });
      } else if (file) {
        const format = /\.(pcap(ng)?|cap)$/i.test(file.name)
          ? 'pcap'
          : /\.csv$/i.test(file.name)
            ? 'csv'
            : 'hex';
        const base64 = await readFile(file);
        if (!active.current) return;
        start({
          title: file.name,
          file: format.toUpperCase(),
          group: 'Import',
          input: { kind: 'upload', format, base64, protocol },
        });
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setReading(false);
    }
  }
  return (
    <Dialog title="Import data" onClose={close}>
      <div className="flex gap-1 rounded-xl bg-base p-1">
        {(['Datasets', 'Upload', 'Paste hex'] as const).map((t) => (
          <button
            key={t}
            disabled={reading}
            aria-pressed={tab === t}
            className={`flex-1 rounded-lg px-2 py-2 text-[13px] font-medium ${tab === t ? 'bg-raised text-white' : 'text-muted hover:text-white'}`}
            onClick={() => {
              setTab(t);
              setError('');
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === 'Datasets' ? (
        <>
          <select
            aria-label="Dataset collection"
            className="w-full"
            value={group}
            onChange={(e) => {
              setGroup(e.target.value);
              setQuery('');
            }}
          >
            {Object.values(catalog.catalog).map((s) => (
              <option key={s.id} value={s.id}>
                {s.short_name} · {s.datasets.length} datasets
              </option>
            ))}
          </select>
          <div className="relative">
            <Search className="absolute top-3 left-3 text-muted" size={16} />
            <input
              aria-label="Search datasets"
              className="w-full pl-10"
              placeholder="Search datasets"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <p className="text-xs text-muted">Select a dataset to analyze up to {limit} messages.</p>
          <div className="max-h-[42dvh] divide-y divide-edge overflow-auto">
            {items.map((item) => (
              <button
                key={item.id}
                disabled={!item.exists}
                onClick={() => start(dataset(source, item))}
                className="flex w-full items-center gap-3 rounded-lg px-2 py-3 text-left hover:bg-raised"
              >
                <Database size={16} className="shrink-0 text-muted" />
                <span className="flex-1">
                  {item.name}
                  <span className="block text-xs text-muted">{item.file.split('/').pop()}</span>
                </span>
                {item.exists ? <Play size={15} className="text-mint" /> : 'File missing'}
              </button>
            ))}
            {!items.length && <p className="py-4 text-muted">No matching datasets.</p>}
          </div>
        </>
      ) : (
        <>
          {tab === 'Upload' ? (
            <label
              className="block cursor-pointer rounded-xl border border-dashed border-slate-500 bg-base p-7 text-center hover:border-mint focus-within:border-mint"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                choose(e.dataTransfer.files[0]);
              }}
            >
              <input
                aria-label="Choose file"
                type="file"
                className="sr-only"
                accept=".pcap,.pcapng,.cap,.csv,.txt,.hex,.input,.tsv"
                onChange={(e) => {
                  choose(e.target.files?.[0]);
                  e.target.value = '';
                }}
              />
              <FileUp className="mx-auto mb-3 text-mint" />
              <span className="block wrap-anywhere font-semibold">
                {file?.name ?? 'Drop a file or browse'}
              </span>
              <span className="mt-1 block text-xs text-muted">
                PCAP, PCAPNG, CSV or hex text · up to 16 MiB
              </span>
            </label>
          ) : (
            <>
              <div className="flex items-center justify-between">
                <span>One message per line</span>
                <button
                  className={link}
                  onClick={() => {
                    setText(FIG1_HEX);
                    setProtocol('');
                  }}
                >
                  Load paper example
                </button>
              </div>
              <textarea
                aria-label="Hex messages"
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={7}
                spellCheck={false}
                className="w-full font-mono text-xs leading-5"
                placeholder={'05 64 01 Read\n05 64 02 Response'}
              />
            </>
          )}
          <details className="text-[13px] text-muted">
            <summary>Input formats and directions</summary>
            <p>
              Captures use TCP or UDP payloads. Plain hex accepts an optional final non-hex label and assigns
              alternating directions. For explicit endpoints use one row per message with{' '}
              <code>time,src,dst,sport,dport,hex[,label]</code> in a text file.
            </p>
            <p className="mt-2">
              CSV requires <code>direction,hex</code> and accepts an optional <code>type</code> label. Use 0
              for client and 1 for server with port mode. Timestamps and endpoints are synthetic.
            </p>
          </details>
          <label className="block">
            <span className={label}>Ground truth</span>
            <select className="w-full" value={protocol} onChange={(e) => setProtocol(e.target.value)}>
              <option value="">Use input labels · skip scores if absent</option>
              {catalog.protocols.map((p) => (
                <option key={p} value={p}>
                  Extract using {p.toUpperCase()} rules
                </option>
              ))}
            </select>
          </label>
          <p className="text-xs leading-5 text-muted">
            {protocol
              ? 'Rules apply protocol cleaning and estimate labels from bytes. Use only with a matching protocol.'
              : 'Data is sent to the Python runner on this server for analysis.'}
          </p>
          {error && <Alert>{error}</Alert>}
          <button
            className={`${primary} w-full`}
            disabled={reading || (tab === 'Upload' ? !file : !text.trim())}
            onClick={submit}
          >
            <Play size={15} />
            Analyze up to {limit} messages
          </button>
        </>
      )}
    </Dialog>
  );
}

export function ExportDialog({ run, close }: { run: Run; close: () => void }) {
  const { plan, ...result } = run;
  const [raw, setRaw] = useState(false);
  const name = `rpk-${plan.source.title.replace(/[^\p{L}\d_-]+/gu, '-')}-${run.date.slice(0, 19).replaceAll(':', '')}`;
  function report() {
    const { messages, ...overview } = result;
    const value = {
      ...overview,
      title: plan.source.title,
      config: plan.config,
      summary: summary(run),
      ...(raw ? { messages } : {}),
    };
    download(name + '.json', JSON.stringify(value, null, 2));
  }
  const options = [
    {
      icon: FileText,
      title: 'Analysis report',
      hint: 'JSON · stages, scores, diagnostics and settings',
      save: report,
    },
    {
      icon: FileSpreadsheet,
      title: 'Cluster summary',
      hint: 'CSV · sizes, dominant labels and purity',
      save: () => csv(name + '-clusters', groups(run)),
    },
    {
      icon: FileSpreadsheet,
      title: 'Metrics',
      hint: 'CSV · one row for this run',
      save: () => csv(name + '-metrics', [summary(run)]),
    },
    {
      icon: FileCode2,
      title: 'Messages',
      hint: 'CSV · assignments, pairs, labels and optional hex',
      save: () =>
        csv(
          name + '-messages',
          run.messages.map((m) => {
            const row = messageRow(m);
            if (raw) return row;
            const { hex, ...rest } = row;
            return rest;
          }),
        ),
    },
    {
      icon: Settings2,
      title: 'Run settings',
      hint: 'JSON · reusable configuration',
      save: () => download(name + '-config.json', JSON.stringify(plan.config, null, 2)),
    },
  ];
  return (
    <Dialog title="Export results" onClose={close}>
      <p className="wrap-anywhere text-muted">
        {plan.source.title} · {run.messages.length} messages
      </p>
      <div className="divide-y divide-edge">
        {options.map(({ icon: Icon, title, hint, save }) => (
          <button
            key={title}
            className="flex w-full items-center gap-4 rounded-lg p-3 text-left hover:bg-raised"
            onClick={save}
          >
            <Icon size={20} className="shrink-0 text-mint" />
            <span>
              {title}
              <span className="mt-1 block text-xs text-muted">{hint}</span>
            </span>
          </button>
        ))}
      </div>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={raw} onChange={(e) => setRaw(e.target.checked)} />
        Include message payloads in JSON and CSV
      </label>
      <p className="text-xs leading-5 text-muted">
        Exports can contain sensitive fields, labels and keyword values. Enable payloads to re-import the
        message CSV with synthetic timestamps.
      </p>
    </Dialog>
  );
}

import { useState } from 'react';
import { DliImport } from './DliImport';
import type { SourceMeta } from '../types';
import {
  Database,
  FileCode2,
  FileText,
  FileUp,
  FolderOpen,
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
  folderSource,
  inBrowser,
  supportedFile,
  uploadSource,
  groups,
  messageRow,
  summary,
  type Catalog,
  type Run,
  type Source,
} from '../workspace';
import { Alert, button, Dialog, label, link, primary } from './ui';

type Mode = 'Datasets' | 'Upload' | 'Paste hex' | 'DLI';

export function ImportDialog({
  catalog,
  current,
  mode,
  limit,
  start,
  setFolder,
  close,
}: {
  catalog: Catalog;
  current?: Source;
  mode: Mode;
  limit: number;
  start: (source: Source) => void;
  setFolder: (folder?: SourceMeta) => void;
  close: () => void;
}) {
  const [tab, setTab] = useState<Mode>(mode);
  const [query, setQuery] = useState('');
  const [group, setGroup] = useState(
    current?.input.kind === 'dataset'
      ? current.input.source_id
      : catalog.catalog.local
        ? 'local'
        : Object.keys(catalog.catalog)[0],
  );
  const [text, setText] = useState(current?.input.kind === 'upload' ? (current.input.text ?? '') : '');
  const [file, setFile] = useState<File>();
  const [protocol, setProtocol] = useState('');
  const [error, setError] = useState('');
  const source = catalog.catalog[group];
  const items =
    source?.datasets.filter((item) =>
      `${item.name} ${item.file}`.toLowerCase().includes(query.toLowerCase()),
    ) ?? [];
  function choose(f?: File) {
    setError('');
    if (f && /\.(bin|json)$/i.test(f.name)) {
      setFile(f);
      setTab('DLI');
    } else if (f && !supportedFile.test(f.name)) {
      setError('Unsupported extension. Choose a capture, CSV or hex text.');
      setFile(undefined);
    } else setFile(f);
  }
  function submit() {
    if (tab === 'Paste hex') {
      start({
        title: 'Pasted trace',
        file: 'Hex text',
        group: 'Import',
        input: { kind: 'upload', format: 'hex', text, protocol },
      });
    } else if (file) {
      start(uploadSource(file, protocol));
    }
  }
  const groundTruth = (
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
  );
  return (
    <Dialog title="Import data" onClose={close}>
      <div className="flex gap-1 rounded-xl bg-base p-1">
        {(['Datasets', 'Upload', 'Paste hex', 'DLI'] as const).map((t) => (
          <button
            key={t}
            aria-pressed={tab === t}
            className={`flex-1 rounded-lg px-2 py-2 text-[13px] font-medium ${tab === t ? 'bg-raised text-white' : 'text-muted hover:text-white'}`}
            onClick={() => {
              if (t === 'Upload' && file && !supportedFile.test(file.name)) setFile(undefined);
              setTab(t);
              setError('');
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {tab !== 'Paste hex' && tab !== 'DLI' && (
        <div>
          <div className="flex items-center justify-between gap-2">
            <label className={`${button} cursor-pointer focus-within:ring-1 focus-within:ring-mint`}>
              <FolderOpen size={16} />
              Choose folder
              <input
                ref={(element) => element?.setAttribute('webkitdirectory', '')}
                className="sr-only"
                type="file"
                multiple
                aria-label="Choose dataset folder"
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []);
                  e.target.value = '';
                  if (!files.length) return;
                  const folder = folderSource(files);
                  if (!folder.datasets.length) {
                    setError('No supported captures, CSV or hex files in that folder.');
                    return;
                  }
                  setFolder(folder);
                  setGroup('local');
                  setTab('Datasets');
                  setQuery('');
                  setError('');
                  setProtocol('');
                }}
              />
            </label>
            {catalog.catalog.local && (
              <button
                className={link}
                onClick={() => {
                  setFolder();
                  setGroup(Object.keys(catalog.catalog)[0]);
                  setQuery('');
                  setError('');
                }}
              >
                Remove folder
              </button>
            )}
          </div>
          <p className="mt-2 text-xs leading-5 text-muted">
            Folders stay available in this tab until reload.{' '}
            {inBrowser ? 'Files are analyzed in this browser.' : 'Only files you run are sent to the server.'}
          </p>
        </div>
      )}
      {error && <Alert>{error}</Alert>}
      {tab === 'DLI' ? (
        <DliImport
          builtins={catalog.dli_presets}
          initialFile={file && /\.(bin|json)$/i.test(file.name) ? file : undefined}
          current={current}
          limit={limit}
          start={start}
          openFolder={(folder) => {
            setFolder(folder);
            setGroup('local');
            setQuery('');
            setProtocol('');
            setTab('Datasets');
          }}
        />
      ) : tab === 'Datasets' ? (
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
          {group === 'local' &&
            (source?.dli ? (
              <p className="text-xs text-muted">
                DLI packet folder · {source.dli.label || 'No reference field'} · one preset for every file
              </p>
            ) : (
              groundTruth
            ))}
          <p className="text-xs text-muted">Select a dataset to analyze up to {limit} messages.</p>
          <div className="max-h-[42dvh] divide-y divide-edge overflow-auto">
            {items.map((item) => (
              <button
                key={item.id}
                disabled={!item.exists}
                onClick={() => start(dataset(source, item, protocol))}
                className="flex w-full items-center gap-3 rounded-lg px-2 py-3 text-left hover:bg-raised"
              >
                <Database size={16} className="shrink-0 text-muted" />
                <span className="min-w-0 flex-1 wrap-anywhere">
                  {item.name}
                  {item.duplicate_of && (
                    <span className="block text-xs text-amber-300">Duplicate of {item.duplicate_of}</span>
                  )}
                  <span className="block text-xs text-muted">
                    {item.localFile
                      ? item.localFile.size < 1024
                        ? item.localFile.size + ' B'
                        : (item.localFile.size / 1024).toFixed(1) + ' KiB'
                      : item.file.split('/').pop()}
                  </span>
                </span>
                {item.exists ? (
                  <Play size={15} className="text-mint" />
                ) : item.localFile ? (
                  'Empty or over 16 MiB'
                ) : (
                  'File missing'
                )}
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
                accept=".pcap,.pcapng,.cap,.csv,.txt,.hex,.input,.tsv,.bin,.json"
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
                PCAP, CSV, hex text or DLI packets · up to 16 MiB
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
              Captures use TCP or UDP payloads by default. Select a link-layer protocol below to read its
              frames with unknown direction. Plain hex accepts an optional final non-hex label and defaults
              to unknown direction. For explicit endpoints use one row per message with{' '}
              <code>time,src,dst,sport,dport,hex[,label]</code> in a text file.
            </p>
            <p className="mt-2">
              CSV requires <code>direction,hex</code> and accepts an optional <code>type</code> label. Use 0
              for client, 1 for server or unk for unknown. Timestamps and endpoints are synthetic.
            </p>
          </details>
          {groundTruth}
          <p className="text-xs leading-5 text-muted">
            {protocol
              ? 'Rules apply protocol cleaning and estimate labels from bytes. Use only with a matching protocol.'
              : inBrowser
                ? 'Python runs in this browser. Your input stays on this device.'
                : 'Data is sent to the Python runner on this server for analysis.'}
          </p>
          <button
            className={`${primary} w-full`}
            disabled={tab === 'Upload' ? !file : !text.trim()}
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
      labels: messages.map(({ id, truth }) => ({ id, ...truth })),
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

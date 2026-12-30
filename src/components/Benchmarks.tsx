import { useState } from 'react';
import { Download, Play } from 'lucide-react';
import {
  csv,
  dataset,
  duration,
  inBrowser,
  percent,
  type Catalog,
  type Config,
  type Plan,
  type Source,
  type Summary,
} from '../workspace';
import { Card, Grid, link, primary } from './ui';
import { Settings } from './Settings';

function keyFor(source: Source) {
  return source.localFile ?? source.sha256 ?? JSON.stringify(source.input);
}

export interface Batch {
  jobs: Plan[];
  seedCount: number;
  results: { row?: Summary; error?: string }[];
}

export function Benchmarks({
  catalog,
  batch,
  busy,
  running,
  config,
  overrides,
  setOverrides,
  onStart,
  onOpen,
}: {
  catalog: Catalog;
  batch?: Batch;
  busy: boolean;
  running: boolean;
  config: Config;
  overrides: Map<string | File, Config>;
  setOverrides: (next: Map<string | File, Config>) => void;
  onStart: (sources: { source: Source; settings?: Config }[], count: number) => void;
  onOpen: (plan: Plan) => void;
}) {
  const first = batch?.jobs[0]?.source.input;
  const [target, setTarget] = useState<Source>();
  const seed = Number(config.seed);
  const [collection, setCollection] = useState(() => {
    if (first?.kind === 'upload' && catalog.catalog.local) return 'local';
    if (first?.kind !== 'dataset') return Object.keys(catalog.catalog)[0];
    const mixed = batch?.jobs.some(
      ({ source: { input } }) => input.kind === 'dataset' && input.source_id !== first.source_id,
    );
    return mixed ? 'all' : first.source_id;
  });
  const [repeats, setRepeats] = useState(batch?.seedCount ?? 1);
  const [selected, setSelected] = useState('');
  const [fileSize, setFileSize] = useState('');
  const sources =
    collection === 'all'
      ? Object.values(catalog.catalog).filter((s) => s.id !== 'local')
      : [catalog.catalog[collection]];
  const [protocol, setProtocol] = useState(first?.kind === 'upload' ? first.protocol : '');
  const variants =
    collection === 'binaryinferno' ? [...new Set(sources[0].datasets.map((d) => d.packets))] : [];
  const available = sources.flatMap((source) =>
    source.datasets
      .filter((d) => d.exists && (!fileSize || !variants.length || d.packets === +fileSize))
      .map((d) => dataset(source, d, protocol)),
  );
  const jobs = selected === '' ? available : available.filter((_, i) => String(i) === selected);
  const active = config.method === 'improved';
  const custom = jobs.filter((source) => overrides.has(keyFor(source)));
  function edit(source: Source, options?: Config) {
    const next = new Map(overrides);
    if (options) next.set(keyFor(source), options);
    else next.delete(keyFor(source));
    setOverrides(next);
    setTarget(undefined);
  }
  const grouped = new Map<string, { name: string; scores: Map<number, number> }>();
  for (const [i, { row }] of (batch?.results ?? []).entries()) {
    if (!batch || row?.v_measure == null) continue;
    const hash = row.packet_sha256 ?? row.sha256;
    const entry = grouped.get(hash) ?? { name: row.dataset, scores: new Map<number, number>() };
    entry.scores.set(Number(batch.jobs[i].config.seed), row.v_measure);
    grouped.set(hash, entry);
  }
  const metrics = Array.from(grouped, ([hash, { name, scores }]) => {
    const vs = [...scores.values()];
    const mean = vs.reduce((a, b) => a + b, 0) / vs.length;
    return {
      hash,
      name,
      mean,
      count: vs.length,
      min: Math.min(...vs),
      max: Math.max(...vs),
      sd: Math.sqrt(vs.reduce((sum, v) => sum + (v - mean) ** 2, 0) / vs.length),
    };
  });
  const avg = metrics.length ? metrics.reduce((s, v) => s + v.mean, 0) / metrics.length : null;
  const multi = (batch?.seedCount ?? 1) > 1;
  function save() {
    if (!batch) return;
    csv(
      'rpk-benchmarks',
      batch.results.map(({ row, error }, i) => ({
        source: batch.jobs[i].source.group,
        dataset: batch.jobs[i].source.title,
        limit: batch.jobs[i].limit,
        seed: batch.jobs[i].config.seed,
        settings: batch.jobs[i].config,
        dataset_scoring: batch.jobs[i].scoped ?? false,
        messages: row?.messages,
        labeled: row?.labeled,
        truth_version: row?.truth_version,
        reference_classes: row?.reference_classes,
        reference_warnings: row?.reference_warnings,
        field_matches: row?.field_matches,
        clusters: row?.clusters,
        boundary: row?.boundary,
        sha256: row?.sha256,
        packet_sha256: row?.packet_sha256,
        dli_preset: row?.dli_preset,
        dli_variant: row?.dli_variant,
        dli_field: row?.dli_field,
        id_hash: row?.id_hash,
        available: row?.available,
        shortfall: row?.shortfall,
        undirected: row?.undirected,
        c2s: row?.c2s,
        s2c: row?.s2c,
        homogeneity: row?.homogeneity,
        completeness: row?.completeness,
        v_measure: row?.v_measure,
        stage_ms: row?.stage_ms,
        config: row?.config,
        error,
      })),
    );
  }
  return (
    <Card
      title="Dataset benchmarks"
      action={
        <button className={link} disabled={!batch?.results.length} onClick={save}>
          <Download size={15} />
          Export CSV
        </button>
      }
    >
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <select
          aria-label="Benchmark collection"
          value={collection}
          disabled={busy}
          onChange={(e) => {
            setSelected('');
            setFileSize('');
            setCollection(e.target.value);
          }}
        >
          {Object.values(catalog.catalog).map((s) => (
            <option key={s.id} value={s.id}>
              {s.short_name}
            </option>
          ))}
          <option value="all">All built-in collections</option>
        </select>
        {collection === 'local' && !catalog.catalog.local?.dli && (
          <select
            aria-label="Folder labels"
            value={protocol}
            disabled={busy}
            onChange={(e) => setProtocol(e.target.value)}
          >
            <option value="">Use input labels</option>
            {catalog.protocols.map((p) => (
              <option key={p} value={p}>
                Extract {p.toUpperCase()} labels
              </option>
            ))}
          </select>
        )}
        {variants.length > 0 && (
          <select
            aria-label="Source file size"
            value={fileSize}
            disabled={busy}
            onChange={(e) => {
              setSelected('');
              setFileSize(e.target.value);
            }}
          >
            <option value="">All file sizes</option>
            {variants.map((n) => (
              <option key={n} value={n}>
                {n}-message files
              </option>
            ))}
          </select>
        )}
        <select
          className="max-w-full sm:max-w-60"
          aria-label="Benchmark dataset"
          disabled={busy}
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
        >
          <option value="">All datasets</option>
          {available.map((s, i) => (
            <option value={i} key={i}>
              {collection === 'all' ? s.group + ' · ' : ''}
              {s.title}
            </option>
          ))}
        </select>
        <select
          aria-label="Seeds per dataset"
          value={repeats}
          disabled={busy}
          onChange={(e) => setRepeats(Number(e.target.value))}
        >
          {[1, 5, 10, 20].map((n) => (
            <option key={n} value={n}>
              {n} {n === 1 ? 'seed' : 'seeds'}
            </option>
          ))}
        </select>
        <button
          className={primary}
          disabled={busy || !jobs.length}
          onClick={() =>
            onStart(
              jobs.map((source) => ({
                source,
                settings: active ? overrides.get(keyFor(source)) : undefined,
              })),
              repeats,
            )
          }
        >
          <Play size={15} />
          {repeats === 1
            ? `Run ${jobs.length} ${jobs.length === 1 ? 'dataset' : 'datasets'}`
            : `Start ${jobs.length * repeats} runs`}
        </button>
      </div>
      {active && (
        <details className="mb-3 rounded-xl border border-edge px-4">
          <summary>Dataset scoring · {custom.length} customized</summary>
          <p className="pb-2 text-xs text-muted">
            These settings apply to future benchmarks in this session. Other datasets use Analysis settings.
          </p>
          <div className="mb-3 max-h-56 divide-y divide-edge overflow-auto">
            {jobs.map((source, i) => {
              const saved = overrides.get(keyFor(source));
              return (
                <div key={i} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span className="min-w-0 wrap-anywhere">
                    <span className="text-xs text-muted">{source.group} · </span>
                    {source.title}
                    {saved && <span className="ml-2 text-xs text-iris">Custom</span>}
                  </span>
                  <div className="flex gap-3">
                    {saved && (
                      <button className={link} disabled={busy} onClick={() => edit(source)}>
                        Clear
                      </button>
                    )}
                    <button className={link} disabled={busy} onClick={() => setTarget(source)}>
                      {saved ? 'Edit' : 'Customize'}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </details>
      )}
      {target && (
        <Settings
          config={{ ...config, ...overrides.get(keyFor(target)) }}
          defaults={catalog.defaults}
          target={target.group + ' · ' + target.title}
          close={() => setTarget(undefined)}
          save={(options) => edit(target, options)}
        />
      )}
      {repeats > 1 && (
        <p className="mb-4 text-xs leading-5 text-muted">
          Each dataset uses {repeats} consecutive seeds starting at {seed}. If every message and pair fits the
          sample limits, scores repeat.
        </p>
      )}
      {collection === 'local' && catalog.catalog.local?.dli && (
        <p className="mb-4 text-xs text-muted">
          DLI packet folder · {catalog.catalog.local.dli.label || 'No reference field'} · the same preset
          applies to all files.
        </p>
      )}
      {collection === 'local' && !catalog.catalog.local?.dli && (
        <p className="mb-4 text-xs text-muted">
          {inBrowser
            ? `This browser will analyze ${jobs.length} eligible files locally.`
            : `Each of the ${jobs.length} eligible files will be sent to this server for analysis.`}{' '}
          Only select a protocol if it applies to the whole folder.
        </p>
      )}
      {!batch ? (
        <p className="max-w-2xl leading-6 text-muted">
          V-measure is averaged across completed seeds for each labeled dataset, then across unique datasets.
          You can stop the batch and export partial results.
        </p>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2 text-muted">
            <span>
              {batch.results.length} / {batch.jobs.length} processed · Limit {batch.jobs[0].limit} per dataset
            </span>
            <span>
              Mean V-measure <strong className="ml-1 text-slate-100">{percent(avg)}</strong> ({metrics.length}{' '}
              unique {metrics.length === 1 ? 'dataset' : 'datasets'} scored)
            </span>
          </div>
          {multi && metrics.length > 0 && (
            <div className="mb-4">
              <h3 className="mb-2 font-semibold">Stability across seeds</h3>
              <Grid headers={['Dataset', 'Scored seeds', 'Mean V', 'Min V', 'Max V', 'Std. dev. (pp)']}>
                {metrics.map((m) => (
                  <tr key={m.hash}>
                    <td>{m.name}</td>
                    <td>
                      {m.count} / {batch.seedCount}
                    </td>
                    <td className="text-mint">{percent(m.mean)}</td>
                    <td>{percent(m.min)}</td>
                    <td>{percent(m.max)}</td>
                    <td>{m.count > 1 ? (100 * m.sd).toFixed(2) : '—'}</td>
                  </tr>
                ))}
              </Grid>
            </div>
          )}
          <details key={batch.seedCount} open={!multi || undefined} className="group">
            <summary>{multi ? 'Individual runs' : 'Run details'}</summary>
            <Grid
              headers={[
                'Dataset',
                'Messages',
                'Labeled',
                'Clusters',
                'H',
                'C',
                'V-measure',
                'Stage time',
                '',
              ]}
            >
              {batch.jobs.map((plan, i) => {
                const job = plan.source;
                const result = batch.results[i];
                const row = result?.row;
                return (
                  <tr key={i}>
                    <td>
                      <span className="mr-2 text-xs text-muted">{job.group}</span>
                      {job.title}
                      {plan.scoped && <span className="ml-2 text-xs text-iris">Custom</span>}
                      {multi && (
                        <span className="ml-2 text-xs text-muted">seed {String(plan.config.seed)}</span>
                      )}
                    </td>
                    {row ? (
                      <>
                        <td>
                          {row.messages}
                          {row.shortfall > 0 && (
                            <span className="block text-xs text-amber-300">{row.shortfall} short</span>
                          )}
                        </td>
                        <td>
                          {row.labeled}
                          {row.dli_field && row.reference_classes === 1 && (
                            <span className="block text-xs text-amber-300">Single class</span>
                          )}
                          {!!Object.keys(row.reference_warnings).length && (
                            <span className="block text-xs text-amber-300">Flagged labels</span>
                          )}
                        </td>
                        <td>{row.clusters}</td>
                        <td>{percent(row.homogeneity)}</td>
                        <td>{percent(row.completeness)}</td>
                        <td className="font-medium text-mint">{percent(row.v_measure)}</td>
                        <td>{duration(row.stage_ms)}</td>
                      </>
                    ) : (
                      <td
                        colSpan={7}
                        className={result?.error ? 'max-w-xs whitespace-normal text-amber-300' : 'text-muted'}
                      >
                        {result?.error ??
                          (running && i === batch.results.length
                            ? 'Running…'
                            : running
                              ? 'Queued'
                              : 'Not run')}
                      </td>
                    )}
                    <td>
                      <button className={link} disabled={busy} onClick={() => onOpen(plan)}>
                        Run & inspect
                      </button>
                    </td>
                  </tr>
                );
              })}
            </Grid>
          </details>
          <details className="mt-4">
            <summary>Batch settings</summary>
            {batch.jobs
              .filter((_, i) => i % batch.seedCount === 0)
              .map((job, i) => (
                <details key={i}>
                  <summary>
                    {job.source.group} · {job.source.title} · first seed {String(job.config.seed)}
                  </summary>
                  <pre className="max-h-64 overflow-auto text-xs text-muted">
                    {JSON.stringify(job.config, null, 2)}
                  </pre>
                </details>
              ))}
          </details>
        </>
      )}
    </Card>
  );
}

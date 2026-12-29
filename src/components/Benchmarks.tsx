import { useState } from 'react';
import { Download, Play } from 'lucide-react';
import {
  csv,
  dataset,
  duration,
  percent,
  type Catalog,
  type Plan,
  type Source,
  type Summary,
} from '../workspace';
import { Card, Grid, link, primary } from './ui';

export interface Batch {
  plan: Omit<Plan, 'source'>;
  jobs: Source[];
  results: { row?: Summary; error?: string }[];
}

export function Benchmarks({
  catalog,
  batch,
  busy,
  running,
  onStart,
  onOpen,
}: {
  catalog: Catalog;
  batch?: Batch;
  busy: boolean;
  running: boolean;
  onStart: (sources: Source[]) => void;
  onOpen: (plan: Plan) => void;
}) {
  const [collection, setCollection] = useState(
    batch?.jobs[0]?.input.kind === 'dataset'
      ? batch.jobs[0].input.source_id
      : Object.keys(catalog.catalog)[0],
  );
  const [fileSize, setFileSize] = useState('');
  const sources = collection === 'all' ? Object.values(catalog.catalog) : [catalog.catalog[collection]];
  const variants =
    collection === 'binaryinferno' ? [...new Set(sources[0].datasets.map((d) => d.packets))] : [];
  const jobs = sources.flatMap((source) =>
    source.datasets
      .filter((d) => d.exists && (!fileSize || !variants.length || d.packets === +fileSize))
      .map((d) => dataset(source, d)),
  );
  const scores = batch?.results.flatMap((r) => (r.row?.v_measure == null ? [] : [r.row.v_measure])) ?? [];
  const avg = scores.length ? scores.reduce((s, v) => s + v, 0) / scores.length : null;
  function save() {
    if (!batch) return;
    csv(
      'rpk-benchmarks',
      batch.results.map(({ row, error }, i) => ({
        source: batch.jobs[i].group,
        dataset: batch.jobs[i].title,
        limit: batch.plan.limit,
        messages: row?.messages,
        labeled: row?.labeled,
        clusters: row?.clusters,
        boundary: row?.boundary,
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
          onChange={(e) => setCollection(e.target.value)}
        >
          {Object.values(catalog.catalog).map((s) => (
            <option key={s.id} value={s.id}>
              {s.short_name}
            </option>
          ))}
          <option value="all">All collections</option>
        </select>
        {variants.length > 0 && (
          <select
            aria-label="Source file size"
            value={fileSize}
            disabled={busy}
            onChange={(e) => setFileSize(e.target.value)}
          >
            <option value="">All file sizes</option>
            {variants.map((n) => (
              <option key={n} value={n}>
                {n}-message files
              </option>
            ))}
          </select>
        )}
        <button className={primary} disabled={busy || !jobs.length} onClick={() => onStart(jobs)}>
          <Play size={15} />
          Run {jobs.length} datasets
        </button>
      </div>
      {!batch ? (
        <p className="max-w-2xl leading-6 text-muted">
          Each dataset runs once with the selected message limit and settings. The comparison includes only
          completed runs with labels. You can stop the batch and export partial results.
        </p>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2 text-muted">
            <span>
              {batch.results.length} / {batch.jobs.length} processed · Limit {batch.plan.limit} per dataset
            </span>
            <span>
              Mean V-measure <strong className="ml-1 text-slate-100">{percent(avg)}</strong> ({scores.length}{' '}
              scored)
            </span>
          </div>
          <Grid
            headers={['Dataset', 'Messages', 'Labeled', 'Clusters', 'H', 'C', 'V-measure', 'Stage time', '']}
          >
            {batch.jobs.map((job, i) => {
              const result = batch.results[i];
              const row = result?.row;
              return (
                <tr key={i}>
                  <td>
                    <span className="mr-2 text-xs text-muted">{job.group}</span>
                    {job.title}
                  </td>
                  {row ? (
                    <>
                      <td>{row.messages}</td>
                      <td>{row.labeled}</td>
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
                        (running && i === batch.results.length ? 'Running…' : running ? 'Queued' : 'Not run')}
                    </td>
                  )}
                  <td>
                    <button
                      className={link}
                      disabled={busy}
                      onClick={() => onOpen({ ...batch.plan, source: job })}
                    >
                      Run & inspect
                    </button>
                  </td>
                </tr>
              );
            })}
          </Grid>
          <details className="mt-4">
            <summary>Batch settings</summary>
            <pre className="max-h-64 overflow-auto text-xs text-muted">
              {JSON.stringify(batch.plan.config, null, 2)}
            </pre>
          </details>
        </>
      )}
    </Card>
  );
}

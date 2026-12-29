import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Circle, CircleAlert, LoaderCircle, Radio } from 'lucide-react';
import { duration, type StageEvent } from '../workspace';
import { Alert, button, Card, Grid, Pages, panel } from './ui';

export interface PipelineLog {
  name: string;
  batch: boolean;
  steps: Record<string, StageEvent>;
  status: 'Running' | 'Completed' | 'Stopped' | 'Failed';
  error?: string;
}

export const stepKey = (event: StageEvent) => [event.stage, event.direction].filter(Boolean).join('.');
const titles: Record<string, string> = {
  load: 'Load & preprocess',
  boundary: 'FOR boundary',
  tagging: 'Semantic tagging',
  candidates: 'Candidate pool',
  stage1: 'Stage 1 · Scoring',
  stage2: 'Stage 2 · Selection',
  cluster: 'Clustering',
  metrics: 'Evaluation',
  overview: 'Diagnostics',
};
const descriptions: Record<string, string> = {
  load: 'Payloads after cleaning and limiting. Pairing uses just these messages.',
  boundary: 'First matching rule at each offset. The boundary follows the final covered byte.',
  tagging: 'All matching fields starting before the boundary, including overlaps.',
  candidates: 'Fixed windows and variable fields passed to the scoring stage.',
  stage1: 'Similarity, coupling, structure and dimension scores for the candidate pool.',
  stage2: 'The shortlist ranked by posterior using bit use and position.',
  cluster: 'Messages grouped by direction and extracted field value.',
  metrics: 'Comparison with direction-specific labels. Missing scores indicate no labels.',
  overview: 'Cross-checks and warnings for this analysis.',
};
const directed = [
  'load',
  'boundary',
  'tagging',
  'candidates',
  'stage1.c2s',
  'stage1.s2c',
  'stage2.c2s',
  'stage2.s2c',
  'cluster',
  'metrics',
  'overview',
];

function value(v: unknown) {
  if (v == null) return '—';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : v.toFixed(5);
  if (typeof v === 'object')
    return Object.entries(v)
      .map(([k, x]) => k + ' = ' + String(x))
      .join(' · ');
  return String(v);
}

function Snapshot({ step, status }: { step: StageEvent; status: PipelineLog['status'] }) {
  const [page, setPage] = useState(0);
  const rows = step.rows ?? [];
  const columns = Object.keys(rows[0] ?? {});
  return (
    <Card
      title={titles[step.stage] + (step.direction ? ' · ' + step.direction.toUpperCase() : '')}
      action={
        <span className="shrink-0 text-xs text-muted">{step.ms == null ? status : duration(step.ms)}</span>
      }
    >
      <p className="text-sm leading-6 text-muted">{descriptions[step.stage]}</p>
      {step.ms == null ? (
        <p className="my-8 text-center text-muted">
          {status === 'Running' ? 'Waiting for stage output…' : 'No output recorded.'}
        </p>
      ) : (
        <>
          <dl className="my-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
            {Object.entries(step.facts ?? {}).map(([key, v]) => (
              <div key={key}>
                <dt className="text-xs text-muted">{key}</dt>
                <dd className="mt-1 text-lg font-semibold">{value(v)}</dd>
              </div>
            ))}
          </dl>
          {rows.length > 0 && (
            <>
              <Grid headers={columns}>
                {rows.slice(page * 10, page * 10 + 10).map((row, i) => (
                  <tr key={i}>
                    {columns.map((k) => (
                      <td
                        key={k}
                        className="max-w-80 min-w-16 text-[13px] whitespace-normal wrap-anywhere"
                        title={String(row[k] ?? '')}
                      >
                        {value(row[k])}
                      </td>
                    ))}
                  </tr>
                ))}
              </Grid>
              <Pages page={page} count={rows.length} setPage={setPage} size={10} />
            </>
          )}
        </>
      )}
    </Card>
  );
}

export function Pipeline({ logs }: { logs: PipelineLog[] }) {
  const [pinned, setPinned] = useState<string>();
  const [job, setJob] = useState<number>();
  const index = job ?? logs.length - 1;
  const log = logs[index] ?? logs.at(-1)!;
  const known = Object.keys(log.steps);
  const order = log.steps['stage1.both']
    ? [...directed.slice(0, 4), 'stage1.both', 'stage2.both', ...directed.slice(8)]
    : directed;
  const last = known.at(-1);
  const selected = pinned && log.steps[pinned] ? pinned : (last ?? 'load');
  const step = log.steps[selected];
  const rail = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setPinned(undefined);
  }, [index]);
  useEffect(() => {
    const active = rail.current?.querySelector<HTMLElement>('[aria-pressed=true]');
    if (active && rail.current && rail.current.scrollWidth > rail.current.clientWidth)
      rail.current.scrollLeft = active.offsetLeft - 16;
  }, [selected, index]);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {logs.length > 1 ? (
            <select
              aria-label="Pipeline dataset"
              className="max-w-full"
              value={index}
              onChange={(e) => {
                setPinned(undefined);
                setJob(+e.target.value);
              }}
            >
              {logs.map((l, i) => (
                <option key={i} value={i}>
                  {i + 1} · {l.name} · {l.status}
                </option>
              ))}
            </select>
          ) : (
            <h2 className="wrap-anywhere">{log.name}</h2>
          )}
          <span className={`text-xs ${log.status === 'Completed' ? 'text-mint' : 'text-muted'}`}>
            {log.status} · {Object.values(log.steps).filter((e) => e.ms != null).length} / {order.length}{' '}
            steps
          </span>
        </div>
        {logs.at(-1)?.status === 'Running' && (
          <button
            className={`${button} aria-pressed:text-mint`}
            aria-pressed={pinned == null && job == null}
            onClick={() => {
              setJob(undefined);
              setPinned(undefined);
            }}
          >
            <Radio size={16} />
            Follow live
          </button>
        )}
      </div>
      {log.error && <Alert>{log.error}</Alert>}
      <div className="grid items-start gap-4 lg:grid-cols-[286px_1fr]">
        <div ref={rail} className={`${panel} relative flex gap-1 overflow-x-auto p-2 lg:flex-col`}>
          {order.map((key, i) => {
            const e = log.steps[key];
            const [name, dir] = key.split('.');
            const done = e?.ms != null;
            const active = !!e && !done && log.status === 'Running';
            const Icon = done ? CheckCircle2 : active ? LoaderCircle : e ? CircleAlert : Circle;
            return (
              <button
                key={key}
                disabled={!e}
                aria-pressed={key === selected}
                onClick={() => {
                  setPinned(key);
                  setJob(index);
                }}
                className="flex shrink-0 items-center gap-2 rounded-lg px-3 py-3 text-left text-[13px] hover:enabled:bg-raised aria-pressed:bg-mint/10 aria-pressed:text-mint"
              >
                <Icon
                  size={15}
                  className={
                    active
                      ? 'animate-spin text-mint'
                      : done
                        ? 'text-mint'
                        : e
                          ? 'text-amber-300'
                          : 'text-muted'
                  }
                />
                <span className="flex-1">{titles[name]}</span>
                {dir && <span className="font-mono text-[11px] uppercase">{dir}</span>}
                <span className="text-xs text-muted">
                  {done
                    ? duration(e.ms!)
                    : active
                      ? 'Live'
                      : !e
                        ? String(i + 1).padStart(2, '0')
                        : log.status}
                </span>
              </button>
            );
          })}
        </div>
        {step ? (
          <Snapshot key={index + selected} step={step} status={log.status} />
        ) : (
          <section className={`${panel} p-10 text-center text-muted`}>
            {log.status === 'Running' ? 'Starting the analysis…' : 'No stages recorded.'}
          </section>
        )}
      </div>
    </div>
  );
}

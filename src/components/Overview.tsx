import { useState } from 'react';
import {
  ArrowLeftRight,
  Box,
  ChevronRight,
  CircleCheck,
  Layers3,
  MessagesSquare,
  ScanLine,
  TriangleAlert,
} from 'lucide-react';
import {
  duration,
  field,
  groups,
  labeled,
  number,
  percent,
  total,
  winner,
  type Detail,
  type Run,
} from '../workspace';
import { Card, Direction, More, panel } from './ui';

function Traffic({ run }: { run: Run }) {
  const [active, setActive] = useState<number>();
  const size = Math.ceil(run.messages.length / 32);
  const bins = Array.from({ length: Math.ceil(run.messages.length / size) }, (_, i) => {
    const sample = run.messages.slice(i * size, (i + 1) * size);
    const sum = (dir: string) => sample.reduce((s, m) => s + (m.direction === dir ? m.length : 0), 0);
    return {
      start: sample[0].id,
      end: sample.at(-1)!.id,
      up: sum('c2s'),
      down: sum('s2c'),
      unknown: sum('unk'),
    };
  });
  const max = Math.max(...bins.map((b) => b.up + b.down + b.unknown));
  const step = 10 ** Math.floor(Math.log10(max / 4));
  const ceiling = Math.ceil(max / (step * 4)) * step * 4;

  return (
    <>
      <div className="mb-5 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted sm:text-[13px]">
        <span className="flex items-center gap-2">
          <i className="size-2 rounded-sm bg-mint" />
          Client → server
        </span>
        <span className="flex items-center gap-2">
          <i className="size-2 rounded-sm bg-iris" />
          Server → client
        </span>
        {run.load.per_direction.unk && <span className="text-slate-300">■ Unknown</span>}
        <span className="ml-auto">{size} msg / bar</span>
      </div>
      <div className="relative mt-1 mb-6 ml-12 min-h-40 flex-1">
        {[4, 3, 2, 1, 0].map((t) => {
          const value = (t * ceiling) / 4;
          return (
            <div
              key={t}
              style={{ bottom: t * 25 + '%' }}
              className="absolute inset-x-0 border-t border-dashed border-slate-700/70"
            >
              <span className="absolute right-full -translate-y-1/2 pr-2 text-[11px] whitespace-nowrap text-muted">
                {value >= 1000 ? Number((value / 1000).toFixed(1)) + ' kB' : Number(value.toFixed(2)) + ' B'}
              </span>
            </div>
          );
        })}
        <div className="absolute inset-0 flex">
          {bins.map(({ up, down, unknown, start, end }, i) => (
            <div
              key={i}
              tabIndex={0}
              role="img"
              aria-label={`Messages ${start} to ${end}, client ${up} bytes, server ${down} bytes, unknown ${unknown} bytes`}
              onMouseEnter={() => setActive(i)}
              onMouseLeave={() => setActive(undefined)}
              onFocus={() => setActive(i)}
              onBlur={() => setActive(undefined)}
              className="relative flex h-full flex-1 flex-col items-center justify-end hover:bg-white/5"
            >
              <div
                className="flex w-[68%] max-w-12 flex-col justify-end overflow-hidden rounded-t-[3px]"
                style={{ height: ((up + down + unknown) / ceiling) * 100 + '%' }}
              >
                <div className="bg-slate-400" style={{ flex: unknown }} />
                <div className="bg-iris" style={{ flex: down }} />
                <div className="bg-mint" style={{ flex: up }} />
              </div>
              {i % Math.ceil(bins.length / 6) === 0 && (
                <span className="absolute top-full mt-2 text-[11px] text-muted">#{start}</span>
              )}
              {active === i && (
                <div
                  className={`pointer-events-none absolute top-3 z-10 rounded-lg border border-edge bg-base p-3 text-xs leading-5 whitespace-nowrap shadow-xl ${i < bins.length / 2 ? 'left-0' : 'right-0'}`}
                >
                  #{start}
                  {start !== end && '–' + end}
                  <br />
                  <span className="text-mint">C2S · {number(up)} B</span>
                  <br />
                  <span className="text-iris">S2C · {number(down)} B</span>
                  {unknown > 0 && <div>Unknown · {number(unknown)} B</div>}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

function Quality({ run, show }: { run: Run; show: (detail: Detail) => void }) {
  const { v_measure, homogeneity, completeness } = run.metrics;
  return (
    <>
      <div className="flex flex-1 items-center justify-evenly gap-6 py-3">
        <div className="relative grid size-28 shrink-0 place-items-center sm:size-32">
          <svg viewBox="0 0 120 120" className="absolute -rotate-90" aria-hidden="true">
            <circle cx="60" cy="60" r="54" className="stroke-edge" fill="none" strokeWidth="9" />
            {!!v_measure && (
              <circle
                cx="60"
                cy="60"
                r="54"
                className="stroke-mint"
                fill="none"
                pathLength="100"
                strokeDasharray={`${v_measure * 100} 100`}
                strokeWidth="9"
                strokeLinecap="round"
              />
            )}
          </svg>
          <div className="text-center">
            <strong className="text-2xl font-semibold tracking-tight">{percent(v_measure)}</strong>
            <div className="text-xs text-muted">V-measure</div>
          </div>
        </div>
        <div className="flex-1 space-y-5">
          {(
            [
              ['Homogeneity', homogeneity],
              ['Completeness', completeness],
            ] as const
          ).map(([name, value]) => (
            <div key={name}>
              <div className="mb-2 flex flex-wrap justify-between gap-1 text-[13px] text-muted">
                {name}
                <span className="font-semibold text-slate-100">{percent(value)}</span>
              </div>
              <div className="h-1.5 rounded-full bg-edge">
                <div className="h-full rounded-full bg-mint" style={{ width: (value ?? 0) * 100 + '%' }} />
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="mt-5 flex justify-between gap-3 border-t border-edge pt-4 text-[13px] text-muted">
        {run.metrics.available ? (
          <>
            <span>
              {run.meta.dli
                ? 'DLI · ' + run.meta.dli.label
                : run.meta.protocol === 'custom'
                  ? 'Input labels'
                  : 'Protocol-derived labels'}
            </span>
            <span className="text-slate-200">
              {labeled(run)} / {run.messages.length}
            </span>
          </>
        ) : (
          'No labels available for evaluation.'
        )}
      </div>
      {run.meta.reference_classes === 1 && (
        <p className="mt-2 text-xs text-amber-300">
          Only one reference value in this sample. Scores cannot show separation of message types.
        </p>
      )}
      {!!Object.keys(run.meta.reference_warnings).length && (
        <button className="mt-2 text-left text-xs text-amber-300 underline" onClick={() => show('metrics')}>
          Review flagged reference labels
        </button>
      )}
    </>
  );
}

export default function Overview({
  run,
  show,
  clusters,
}: {
  run: Run;
  show: (detail: Detail) => void;
  clusters: () => void;
}) {
  const pairs = run.messages.filter((m) => m.paired_id != null).length / 2;
  const stats = [
    {
      icon: MessagesSquare,
      name: 'Messages',
      value: number(run.messages.length),
      action: () => show('load'),
    },
    { icon: ArrowLeftRight, name: 'Request pairs', value: number(pairs), action: () => show('load') },
    { icon: Layers3, name: 'Clusters', value: number(groups(run).length), action: clusters },
    { icon: ScanLine, name: 'FOR boundary', value: run.boundary.B + ' B', action: () => show('boundary') },
  ];
  const warnings = run.health.filter((h) => h.severity !== 'info').length;
  const times = [
    ['Preprocessing', run.stages.slice(0, 3)],
    ['Candidates', run.stages.slice(3, 4)],
    ['Inference', run.stages.slice(4, 6)],
    ['Clustering & scores', run.stages.slice(6)],
  ] as const;
  return (
    <div className="grid gap-4 lg:grid-cols-[1.55fr_1fr] lg:gap-5">
      <section className={`${panel} grid grid-cols-2 overflow-hidden sm:grid-cols-4 lg:col-span-2`}>
        {stats.map(({ icon: Icon, name, value, action }, i) => (
          <button
            key={name}
            onClick={action}
            className="group flex items-center gap-3.5 px-4 py-4 text-left hover:bg-raised sm:px-5 sm:py-5 sm:not-first:border-l sm:border-edge xl:px-7"
          >
            <span
              className={`hidden size-10 shrink-0 place-items-center rounded-xl md:grid ${['bg-mint/10 text-mint', 'bg-sky-400/10 text-sky-300', 'bg-iris/10 text-iris', 'bg-orange-300/10 text-orange-300'][i]}`}
            >
              <Icon size={20} />
            </span>
            <span className="flex-1">
              <span className="block text-[13px] text-muted">{name}</span>
              <span className="mt-0.5 block text-2xl font-semibold tracking-tight">{value}</span>
            </span>
            <ChevronRight className="text-slate-500 group-hover:text-white" size={16} />
          </button>
        ))}
      </section>
      <Card title="Traffic volume" action={<More name="Traffic details" onClick={() => show('traffic')} />}>
        <Traffic run={run} />
      </Card>
      <Card title="Cluster quality" action={<More name="Quality details" onClick={() => show('metrics')} />}>
        <Quality run={run} show={show} />
      </Card>
      <Card
        title="Inferred keywords"
        action={
          <More name="Keyword rankings" onClick={() => show('ranking')}>
            Rankings
          </More>
        }
      >
        <div className="grid grid-cols-[1fr_1.25fr_0.8fr_1.3fr] gap-2 pb-2 text-xs text-muted">
          <span>Direction</span>
          <span>Offset / size</span>
          <span>Region</span>
          <span className="text-right">Posterior</span>
        </div>
        {Object.keys(run.load.per_direction).map((dir) => {
          const row = winner(run, dir);
          return (
            <div
              key={dir}
              className="grid grid-cols-[1fr_1.25fr_0.8fr_1.3fr] items-center gap-2 border-t border-edge py-4"
            >
              <Direction dir={dir} />
              <code className="text-[13px]">{field(row)}</code>
              <span className="text-xs text-slate-300">{row?.region ?? '—'}</span>
              <div className="flex items-center justify-end gap-3 text-[13px] font-medium">
                {!row?.repaired && (
                  <div className="hidden h-1.5 flex-1 overflow-hidden rounded-full bg-edge sm:block">
                    <div
                      className={`h-full rounded-full ${dir === 'c2s' ? 'bg-mint' : 'bg-iris'}`}
                      style={{ width: (row?.posterior ?? 0) * 100 + '%' }}
                    />
                  </div>
                )}
                {row?.repaired ? (
                  <span className="text-xs text-mint">Recovered</span>
                ) : (
                  percent(row?.posterior)
                )}
              </div>
            </div>
          );
        })}
        <div className="mt-auto flex flex-wrap items-center gap-2 pt-2 text-xs text-muted">
          <Box size={14} />
          {run.candidates.pool.length} candidates
          {run.meta.true_keyword && <span>· Reference field at {field(run.meta.true_keyword)}</span>}
          {!run.meta.true_keyword && Object.keys(run.meta.reference_spans).length > 1 && (
            <span>· Reference varies by message</span>
          )}
        </div>
      </Card>
      <Card title="Pipeline" action={<More name="Pipeline details" onClick={() => show('pipeline')} />}>
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          {warnings || !run.consistency.ok ? (
            <span className="flex items-center gap-1.5 text-amber-300">
              <TriangleAlert size={15} />
              {warnings ? `${warnings} warning${warnings === 1 ? '' : 's'}` : 'Check consistency'}
            </span>
          ) : (
            <span className="flex items-center gap-1.5 text-mint">
              <CircleCheck size={15} />
              All stages complete
            </span>
          )}
          <span className="text-sm font-medium">{duration(total(run))}</span>
        </div>
        <div className="mt-4 space-y-3">
          {times.map(([name, stages]) => {
            const ms = stages.reduce((s, stage) => s + stage.ms, 0);
            return (
              <div key={name} className="flex items-center gap-4 text-[13px]">
                <span className="w-32 text-muted">{name}</span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-edge">
                  <div
                    className="h-full rounded-full bg-sky-300"
                    style={{ width: (ms / (total(run) || 1)) * 100 + '%' }}
                  />
                </div>
                <span className="w-16 text-right">{duration(ms)}</span>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}

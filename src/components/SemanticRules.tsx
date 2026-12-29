import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronRight, Download, LoaderCircle, RotateCcw } from 'lucide-react';
import { api, csv, errorText, percent, requestFor, type Run } from '../workspace';
import {
  byteExtent,
  counts,
  firedCounts,
  outcome,
  palette,
  parseIds,
  type RuleHit,
  type RuleStats,
} from '../rules';
import { Alert, button, Card, Dialog, Direction, Grid, link, Pages, panel } from './ui';
import type { MessageSummary } from '../types';

interface Selection {
  index: number;
  offset?: number;
}
interface Row {
  m: MessageSummary;
  index: number;
}
const modes = ['Byte map', 'By message', 'Fired fields'] as const;
function Dot({ rule }: { rule: string }) {
  return <i className="inline-block size-2 rounded-sm" style={{ backgroundColor: palette[rule] }} />;
}

function SummaryTable({ stats, index }: { stats: RuleStats; index?: number }) {
  const values = counts(stats, index);
  return (
    <>
      <Grid headers={['Rule', 'Fires', 'Bytes', 'Passed', 'Evaluated', 'Pass rate']}>
        {values.map((r) => (
          <tr key={r.rule}>
            <td className="capitalize">
              <Dot rule={r.rule} /> {r.rule}
            </td>
            <td>{r.enabled ? r.fires : 'Off'}</td>
            <td>{r.bytes}</td>
            <td>{r.passed}</td>
            <td>{r.evaluated}</td>
            <td>{percent(r.rate)}</td>
          </tr>
        ))}
      </Grid>
      <p className="text-xs leading-5 text-muted">
        Fires count matching offset and width combinations across the dataset. Bytes count distinct covered
        positions. Pass rates use diagnostic checks across all tested windows, including windows that did not
        fire. N/A checks are excluded.
      </p>
      <button
        className={link}
        onClick={() => csv(index == null ? 'rpk-rules' : 'rpk-rules-' + stats.message_ids[index], values)}
      >
        <Download size={15} />
        Export statistics
      </button>
    </>
  );
}

function HitTable({ hits, index }: { hits: RuleHit[]; index?: number }) {
  const [page, setPage] = useState(0);
  const size = 10;
  if (!hits.length) return <p className="text-muted">No matching fields.</p>;
  return (
    <div>
      <Grid headers={['Rule', 'Offset', 'Bytes', index == null ? 'Pass / tested' : 'Message', 'Evidence']}>
        {hits.slice(page * size, (page + 1) * size).map((h, i) => (
          <tr key={i}>
            <td className="capitalize">
              <Dot rule={h.rule} /> {h.rule}
            </td>
            <td>{h.offset}</td>
            <td>{h.length}</td>
            <td>
              {index == null
                ? `${h.outcomes.replace(/[^1]/g, '').length} / ${h.outcomes.replace(/\?/g, '').length}`
                : outcome(h.outcomes[index])}
            </td>
            <td className="min-w-52 whitespace-normal text-xs text-muted">
              <details>
                <summary className="py-1 font-normal text-muted">{h.detail}</summary>
                <pre className="max-w-72 overflow-auto py-2">{JSON.stringify(h.info, null, 2)}</pre>
              </details>
            </td>
          </tr>
        ))}
      </Grid>
      <Pages page={page} count={hits.length} setPage={setPage} size={size} />
    </div>
  );
}

function ByteMap({
  stats,
  rows,
  rule,
  inspect,
}: {
  stats: RuleStats;
  rows: Row[];
  rule: string;
  inspect: (s: Selection) => void;
}) {
  const [scroll, setScroll] = useState(0);
  const [overflow, setOverflow] = useState(false);
  const viewport = useRef<HTMLDivElement>(null);
  const end = byteExtent(
    stats.hits,
    rows.map((r) => r.m),
  );
  const hits = useMemo(() => stats.hits.filter((h) => !rule || h.rule === rule), [stats, rule]);
  const coverage = useMemo(() => {
    const map = new Map<number, RuleHit[]>();
    for (const h of hits)
      for (let b = h.offset; b < h.offset + h.length; b++) {
        if (!map.has(b)) map.set(b, []);
        map.get(b)!.push(h);
      }
    return map;
  }, [hits]);
  const width = end <= 14 ? 44 : 36;
  const first = Math.max(0, Math.floor(scroll / width) - 8);
  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setOverflow(el.scrollWidth > el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, [end]);
  const extra = 'ml-auto hidden w-[355px] grid-cols-[75px_1fr_100px] gap-3 pl-8 xl:grid';
  const start = Math.min(first, Math.max(0, end - 80));
  const offsets = Array.from({ length: Math.min(80, end - start) }, (_, i) => start + i);
  const fixed = 'sticky left-0 z-10 flex w-[150px] shrink-0 items-center gap-2 bg-panel pr-2 sm:w-[195px]';
  if (!end) return <p className="text-muted">No rule fired and no keyword was located in these messages.</p>;
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted">
        <span>Offsets 0–{end - 1}</span>
        <span className="flex items-center gap-2">
          <i className="size-3 rounded-sm border-2 border-white" />
          Keyword
        </span>
        <span>Stacked colors · overlapping rules</span>
        <span className="text-amber-300">× Fail</span>
        <span>? N/A</span>
        {overflow && (
          <button
            className={`${link} ml-auto`}
            onClick={() => {
              const el = viewport.current;
              if (el) el.scrollLeft = scroll > 0 ? 0 : el.scrollWidth;
            }}
          >
            {scroll > 0 ? 'First offsets' : 'Jump to end'}
          </button>
        )}
      </div>
      <div
        ref={viewport}
        className="overflow-x-auto pb-2"
        onScroll={(e) => setScroll(e.currentTarget.scrollLeft)}
      >
        <div className="w-max min-w-full">
          <div className="flex h-8 items-center text-[11px] text-muted">
            <div className={fixed}>
              Message <span className="ml-auto">Pass</span>
            </div>
            <div className="flex" style={{ width: end * width, paddingLeft: start * width }}>
              {offsets.map((b) => (
                <div key={b} style={{ width }} className="shrink-0 text-center">
                  {b}
                </div>
              ))}
            </div>
            {end <= 13 && (
              <div className={extra}>
                <span>Length</span>
                <span>Keyword value</span>
                <span>Label</span>
              </div>
            )}
          </div>
          {rows.map(({ m, index }) => {
            const passed = hits.filter((h) => h.outcomes[index] === '1').length;
            const evaluated = hits.filter((h) => h.outcomes[index] !== '?').length;
            const keywordValue = m.keyword_ranges.map(([a, b]) => m.hex.slice(2 * a, 2 * b)).join(' ');
            return (
              <div key={m.id} className="flex h-10 items-center border-t border-edge/60">
                <button
                  className={`${fixed} h-full text-xs hover:text-mint`}
                  aria-label={`Rule details for message ${m.id}`}
                  onClick={() => inspect({ index })}
                >
                  <span className="w-9 text-left">#{m.id}</span>
                  <Direction dir={m.direction} />
                  <span
                    className="ml-auto text-muted"
                    title="Passed / evaluated among highlighted fired fields"
                  >
                    {evaluated ? `${passed}/${evaluated}` : '—'}
                  </span>
                </button>
                <div className="flex" style={{ width: end * width, paddingLeft: start * width }}>
                  {offsets.map((b) => {
                    const fields = coverage.get(b) ?? [];
                    const keyword = m.keyword_ranges.some(([a, z]) => b >= a && b < z);
                    const names = [...new Set(fields.map((h) => h.rule))];
                    const color = palette[names[0]];
                    const fail = fields.some((h) => h.outcomes[index] === '0');
                    const na = fields.some((h) => h.outcomes[index] === '?');
                    const hex = m.hex.slice(2 * b, 2 * b + 2);
                    const title = `#${m.id} · offset ${b}${keyword ? ' · Keyword' : ''}${fields.map((h) => ' · ' + h.rule + ' ' + h.offset + '/' + h.length + ' ' + outcome(h.outcomes[index])).join('')}`;
                    return (
                      <div key={b} className="flex shrink-0 justify-center" style={{ width }}>
                        {hex ? (
                          <button
                            title={title}
                            aria-label={title}
                            className={`relative size-8 overflow-hidden rounded-md bg-raised font-mono text-[13px] text-muted hover:ring-1 hover:ring-mint ${keyword ? 'ring-2 ring-white ring-inset' : ''}`}
                            style={color ? { color, backgroundColor: color + '20' } : undefined}
                            onClick={() => inspect({ index, offset: b })}
                          >
                            {hex}
                            {(fail || na) && (
                              <span className="absolute -top-0.5 right-0 text-[10px] text-amber-300">
                                {fail ? '×' : '?'}
                              </span>
                            )}
                            <span className="absolute inset-x-1 bottom-0.5 flex h-[3px] gap-px">
                              {names.map((n) => (
                                <i key={n} className="flex-1" style={{ background: palette[n] }} />
                              ))}
                            </span>
                          </button>
                        ) : (
                          <span className="text-slate-600">—</span>
                        )}
                      </div>
                    );
                  })}
                </div>
                {end <= 13 && (
                  <div className={`${extra} text-xs text-muted`}>
                    <span>{m.length} B</span>
                    <code title={keywordValue} className="truncate text-slate-200">
                      {keywordValue || '—'}
                    </code>
                    <span className="truncate" title={m.label ?? ''}>
                      {m.label ?? '—'}
                    </span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
      <p className="mt-2 text-xs leading-5 text-muted">
        Pass counts use the highlighted fired fields. Select a message ID for all checks or a byte for every
        overlapping field.
      </p>
    </>
  );
}

function Results({ run, stats }: { run: Run; stats: RuleStats }) {
  const [rule, setRule] = useState('');
  const [mode, setMode] = useState<(typeof modes)[number]>('Byte map');
  const [selection, setSelection] = useState<Selection>();
  const [dataset, setDataset] = useState(false);
  const [query, setQuery] = useState('');
  const [dir, setDir] = useState('');
  const [size, setSize] = useState(10);
  const [page, setPage] = useState(0);
  const [onlyFired, setOnlyFired] = useState(false);
  const fired = useMemo(() => firedCounts(stats), [stats]);
  const table = onlyFired ? fired : stats.rules;
  const ranges = parseIds(query);
  const visible = run.messages
    .map((m, index) => ({ m, index }))
    .filter(
      ({ m }) =>
        (!dir || m.direction === dir) &&
        ranges &&
        (!ranges.length || ranges.some(([a, b]) => m.id >= a && m.id <= b)),
    );
  const rows = visible.slice(page * size, (page + 1) * size);
  const summary = useMemo(() => counts(stats), [stats]);
  const rules = summary.filter((r) => !rule || rule === r.rule);
  const focused = selection && run.messages[selection.index];
  const off = selection?.offset;
  const fields = stats.hits.filter((h) => !rule || h.rule === rule);
  function exportRows() {
    if (mode === 'Fired fields') {
      csv(
        'rpk-fired-fields',
        fields.map((h) => ({
          rule: h.rule,
          offset: h.offset,
          bytes: h.length,
          width: h.width,
          passed: h.outcomes.replace(/[^1]/g, '').length,
          evaluated: h.outcomes.replace(/\?/g, '').length,
          detail: h.detail,
        })),
      );
    } else {
      csv(
        'rpk-message-rules',
        visible.flatMap(({ m, index }) =>
          rules.map(({ rule }) => {
            const r = stats.rules[rule];
            return {
              id: m.id,
              direction: m.direction,
              rule,
              passed: r.passed[index],
              evaluated: r.evaluated[index],
              checks: r.checks,
              fired_fields: fired[rule].checks,
              passed_fired: fired[rule].passed[index],
              evaluated_fired: fired[rule].evaluated[index],
            };
          }),
        ),
      );
    }
  }
  return (
    <div className="space-y-5">
      <Card
        title="Semantic rules"
        action={
          <button className={link} onClick={() => setDataset(true)}>
            Dataset statistics
            <ChevronRight size={14} />
          </button>
        }
      >
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
          {summary.map((r) => (
            <button
              key={r.rule}
              disabled={!r.enabled}
              className="rounded-xl border border-edge bg-base/45 p-2 text-left hover:bg-raised max-sm:flex max-sm:flex-wrap max-sm:items-center max-sm:justify-between sm:p-3 aria-pressed:border-mint aria-pressed:bg-mint/5"
              aria-pressed={rule === r.rule}
              onClick={() => setRule(rule === r.rule ? '' : r.rule)}
            >
              <span className="block text-xs capitalize text-muted">
                <Dot rule={r.rule} /> {r.rule}
              </span>
              <span className="block font-semibold sm:mt-1 sm:text-lg">
                {r.enabled ? (
                  <>
                    {r.fires}
                    <span className="ml-1 text-xs font-normal text-muted">/ {r.checks}</span>
                  </>
                ) : (
                  'Off'
                )}
              </span>
            </button>
          ))}
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
          <span>
            Fires / checks across {stats.message_ids.length} messages · {stats.min_length} shared bytes · All
            valid offsets and widths
          </span>
          {rule ? (
            <button className={link} onClick={() => setRule('')}>
              Show all rules
            </button>
          ) : (
            'Select a rule to isolate it'
          )}
        </div>
      </Card>
      <div className={`${panel} p-4 sm:p-6`}>
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex rounded-lg bg-base p-1">
            {modes.map((t) => (
              <button
                key={t}
                aria-pressed={t === mode}
                className="rounded-md px-2 py-2 text-xs text-muted aria-pressed:bg-raised aria-pressed:text-white sm:px-4 sm:text-sm"
                onClick={() => setMode(t)}
              >
                {t}
              </button>
            ))}
          </div>
          <button
            className={link}
            disabled={mode === 'Fired fields' ? !fields.length : !visible.length}
            onClick={exportRows}
          >
            <Download size={15} />
            {mode === 'Fired fields' ? 'Export fields' : 'Export message stats'}
          </button>
        </div>
        {mode === 'Fired fields' ? (
          <HitTable hits={fields} key={rule} />
        ) : (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-2">
              <input
                className="min-w-44 flex-1"
                aria-label="Message IDs"
                placeholder="Message IDs, e.g. 0, 3, 6-9"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPage(0);
                }}
              />
              <select
                aria-label="Rule direction"
                value={dir}
                onChange={(e) => {
                  setDir(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All directions</option>
                <option value="c2s">C2S</option>
                <option value="s2c">S2C</option>
                <option value="unk">Unknown</option>
              </select>
              <select
                aria-label="Rows per page"
                value={size}
                onChange={(e) => {
                  setSize(+e.target.value);
                  setPage(0);
                }}
              >
                {[5, 10, 20, 50].map((n) => (
                  <option key={n} value={n}>
                    {n} rows
                  </option>
                ))}
              </select>
              {(query || dir) && (
                <button
                  className={link}
                  onClick={() => {
                    setQuery('');
                    setDir('');
                    setPage(0);
                  }}
                >
                  Clear
                </button>
              )}
            </div>
            {!ranges ? (
              <Alert>Enter numeric message IDs or ascending ranges separated by commas.</Alert>
            ) : !rows.length ? null : mode === 'Byte map' ? (
              <ByteMap stats={stats} rows={rows} rule={rule} inspect={setSelection} />
            ) : (
              <>
                <label className="mb-3 flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={onlyFired}
                    onChange={(e) => setOnlyFired(e.target.checked)}
                  />
                  Only fields that fired on the dataset
                </label>
                <p className="mb-3 text-xs text-muted">
                  Diagnostic passes / evaluated {onlyFired ? 'fired fields' : 'windows across all checks'}. A
                  dash means no applicable checks.
                </p>
                <Grid headers={['ID', 'Direction', ...rules.map((r) => r.rule)]}>
                  {rows.map(({ m, index }) => (
                    <tr key={m.id}>
                      <td>
                        <button className={link} onClick={() => setSelection({ index })}>
                          #{m.id}
                        </button>
                      </td>
                      <td>
                        <Direction dir={m.direction} />
                      </td>
                      {rules.map(({ rule }) => {
                        const r = table[rule];
                        return (
                          <td key={rule}>
                            {r.evaluated[index] ? `${r.passed[index]}/${r.evaluated[index]}` : '—'}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </Grid>
              </>
            )}
            <Pages page={page} setPage={setPage} count={visible.length} size={size} />
          </>
        )}
      </div>
      {dataset && (
        <Dialog title="Dataset statistics" wide onClose={() => setDataset(false)}>
          <SummaryTable stats={stats} />
        </Dialog>
      )}
      {selection && focused && (
        <Dialog
          title={`Message #${focused.id}${off == null ? '' : ' · Offset ' + off}`}
          wide
          onClose={() => setSelection(undefined)}
        >
          <div className="flex flex-wrap gap-3 text-muted">
            <Direction dir={focused.direction} />
            <span>{focused.length} B</span>
            {off != null && <code className="text-white">0x{focused.hex.slice(off * 2, off * 2 + 2)}</code>}
            <span>
              Keyword bytes{' '}
              {focused.keyword_ranges.map(([a, b]) => (a === b - 1 ? a : `${a}–${b - 1}`)).join(', ') || '—'}
            </span>
          </div>
          {off == null && <SummaryTable stats={stats} index={selection.index} />}
          <h2>{off == null ? 'Fired fields' : 'Fields covering this byte'}</h2>
          <HitTable
            index={selection.index}
            hits={stats.hits.filter((h) => off == null || (h.offset <= off && off < h.offset + h.length))}
          />
        </Dialog>
      )}
    </div>
  );
}

export function SemanticRules({ run, active }: { run: Run; active: boolean }) {
  const [stats, setStats] = useState<RuleStats>();
  const [error, setError] = useState('');
  useEffect(() => {
    if (!active || stats || error) return;
    const controller = new AbortController();
    const { signal } = controller;
    api<RuleStats>({ cmd: 'semantic_rules', ...requestFor(run.plan), trace_id: run.meta.trace_id }, signal)
      .then((data) => {
        if (signal.aborted) return;
        if (
          data.message_ids.length !== run.messages.length ||
          data.message_ids.some((id, i) => id !== run.messages[i].id)
        )
          throw Error('The message order changed. Run analysis again.');
        setStats(data);
      })
      .catch((e) => {
        if (!signal.aborted) setError(errorText(e));
      });
    return () => controller.abort();
  }, [active, run, stats, error]);
  if (!active) return null;
  if (error)
    return (
      <Alert>
        {error}{' '}
        <button className={link} onClick={() => setError('')}>
          <RotateCcw size={14} />
          Retry
        </button>
      </Alert>
    );
  if (!stats)
    return (
      <div role="status" className={`${panel} flex items-center justify-center gap-3 p-10 text-muted`}>
        <LoaderCircle size={18} className="animate-spin text-mint" />
        Checking all shared offsets…
      </div>
    );
  return <Results run={run} stats={stats} />;
}

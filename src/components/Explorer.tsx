import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, ChevronRight, Copy, Download, Search } from 'lucide-react';
import type { MessageSummary, MessageTraceResponse } from '../types';
import { api, csv, errorText, field, groups, percent, requestFor, type Run } from '../workspace';
import { Alert, button, Card, Dialog, Direction, Facts, Grid, link, Pages } from './ui';

function Payload({ msg, run, focus }: { msg: MessageSummary; run: Run; focus?: (offset: number) => void }) {
  const [copied, setCopied] = useState('');
  const [chunk, setChunk] = useState(0);
  const bytes = msg.hex.slice(chunk * 512, (chunk + 1) * 512).match(/../g) ?? [];
  async function copy() {
    try {
      await navigator.clipboard.writeText(msg.hex);
      setCopied('Copied');
    } catch {
      setCopied('Copy unavailable');
    }
  }
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <Direction dir={msg.direction} />
        <span>
          #{msg.id} · {msg.length} B
        </span>
        <code className="text-muted">{msg.cluster}</code>
        <button className={`${link} ml-auto`} onClick={copy}>
          <Copy size={14} />
          {copied || 'Copy hex'}
        </button>
      </div>
      <div className="flex flex-wrap gap-1 rounded-xl bg-base p-3 font-mono text-[13px]">
        {bytes.map((b, i) => {
          const offset = chunk * 256 + i;
          const key = msg.keyword_ranges.some(([start, end]) => offset >= start && offset < end);
          const style = key
            ? 'bg-mint font-bold text-base'
            : offset < run.boundary.B
              ? 'bg-sky-400/15 text-sky-200'
              : 'bg-raised text-muted';
          const ref =
            msg.truth.valid &&
            msg.truth.offset != null &&
            offset >= msg.truth.offset &&
            offset < msg.truth.offset + (msg.truth.length ?? 0);
          const title = `Offset ${offset}${ref ? ' · Reference' : ''} · ${run.tagging.by_byte[offset]?.join(', ') || 'No tags'}`;
          return focus ? (
            <button
              className={`rounded px-1.5 py-1 hover:ring-1 hover:ring-mint ${style} ${ref ? 'ring-1 ring-amber-300' : ''}`}
              title={title}
              key={offset}
              onClick={() => focus(offset)}
            >
              {b}
            </button>
          ) : (
            <span key={offset} className={`rounded px-1.5 py-1 ${style}`} title={title}>
              {b}
            </span>
          );
        })}
      </div>
      {msg.length > 256 && <Pages count={msg.length} page={chunk} setPage={setChunk} size={256} />}
    </section>
  );
}

function Inspect({ run, msg, close }: { run: Run; msg: MessageSummary; close: () => void }) {
  const [offset, setOffset] = useState(0);
  const [trace, setTrace] = useState<MessageTraceResponse>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const peer = run.messages.find((m) => m.id === msg.paired_id);
  const rules = trace?.rules.filter((r) => r.offset === offset) ?? [];
  const info = trace?.bytes[offset];
  async function explain() {
    controller.current = new AbortController();
    setBusy(true);
    setError('');
    try {
      setTrace(
        await api<MessageTraceResponse>(
          { cmd: 'message_trace', ...requestFor(run.plan), trace_id: run.meta.trace_id, message_id: msg.id },
          controller.current.signal,
        ),
      );
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog wide title={`Message #${msg.id}`} onClose={close}>
      <div className="flex flex-wrap gap-4 text-xs">
        <span className="text-sky-200">Fixed offset</span>
        <span className="text-muted">Non-fixed offset</span>
        <span className="text-mint">Inferred keyword</span>
        {msg.truth.valid && msg.truth.offset != null && (
          <span className="text-amber-300">Reference bytes</span>
        )}
      </div>
      <Payload msg={msg} run={run} focus={setOffset} />
      <div className="rounded-lg border border-edge p-3 text-[13px]">
        Offset {offset} · 0x{msg.hex.slice(offset * 2, offset * 2 + 2)} ·{' '}
        {offset < run.boundary.B ? 'FOR' : 'NFOR'} · {run.tagging.by_byte[offset]?.join(', ') || 'No tags'}
      </div>
      <Facts
        items={{
          'Ground truth': msg.label,
          ...(msg.truth.inferred_mask != null && {
            'Inferred mask': '0x' + msg.truth.inferred_mask.toString(16).padStart(2, '0'),
          }),
          ...(msg.truth.name && { 'Reference field': msg.truth.name }),
          ...(msg.truth.warning && { 'Reference warning': msg.truth.warning.replaceAll('_', ' ') }),
          ...(msg.truth.raw_hex && { 'Reference bytes': msg.truth.raw_hex }),
          ...(msg.truth.match && { 'Field match': msg.truth.match }),
          ...(msg.truth.protocol_version && { 'Protocol version': msg.truth.protocol_version }),
          ...(msg.truth.message_id != null && { 'Message ID': msg.truth.message_id }),
          ...(msg.truth.command != null && {
            'HART command / offset': `${msg.truth.command} / ${msg.truth.command_offset}`,
          }),
          ...(msg.truth.commands?.length && {
            'SMB2 commands': msg.truth.commands
              .map((v, i) => `${v} @ ${msg.truth.command_offsets?.[i]}`)
              .join(', '),
          }),
          ...(msg.truth.control_opcode != null && { 'NTP control opcode': msg.truth.control_opcode }),
          ...(msg.truth.base != null && {
            'Base function': msg.truth.base,
            'Exception code': msg.truth.exception,
          }),
          ...(run.meta.dli
            ? {
                'DLI field': run.meta.dli.label || 'No field selected',
                ...(msg.truth.bit_ranges
                  ? {
                      'Reference bit ranges': msg.truth.bit_ranges
                        .map(([a, b]) => `${a}–${b - 1}`)
                        .join(', '),
                    }
                  : {
                      'Reference start / width (bits)':
                        msg.truth.start_bit == null
                          ? null
                          : [msg.truth.start_bit, msg.truth.bit_length].join(' / '),
                    }),
                'Wire start / size (bits)': [msg.truth.wire_start_bit, msg.truth.wire_bits].join(' / '),
                'Logical bits': msg.truth.logical_bits,
                'Right padding (bits)': msg.truth.padding_bits,
              }
            : {}),
          Session: msg.session_id < 0 ? null : msg.session_id,
          'Source rows / frames': msg.source_ids.join(', '),
          'Unit (zero-based)': msg.unit,
          'Direction source': msg.direction_source,
          'Input label': msg.truth.input_label,
          'Extracted label': msg.truth.extracted,
          'Label status': msg.truth.reason ?? (msg.truth.disagreement ? 'Disagrees with input' : 'Valid'),
          Reconstruction: msg.truth.reconstruction,
          'Reference offset': msg.truth.offset,
          ...(msg.truth.payload_offset != null && {
            [msg.truth.payload_basis === 'frame' ? 'Offset in captured frame' : 'Offset in original payload']:
              msg.truth.payload_offset,
          }),
          'Reference mask':
            msg.truth.mask == null ? null : '0x' + msg.truth.mask.toString(16).padStart(2, '0'),
          Timestamp: msg.ts,
          'Keyword value offset / size':
            msg.truth.inferred_offset == null
              ? null
              : `${msg.truth.inferred_offset} / ${msg.truth.inferred_length} B`,
          'Paired message': peer ? '#' + peer.id : 'Unpaired',
        }}
      />
      {peer && <Payload msg={peer} run={run} />}
      {error && <Alert>{error}</Alert>}
      {!trace ? (
        <div>
          <button className={button} onClick={explain} disabled={busy}>
            {busy ? 'Tracing…' : 'Trace rules & candidates'}
          </button>
          <p className="mt-2 text-xs text-muted">Replays this run on demand with its original settings.</p>
        </div>
      ) : (
        <>
          <h2>
            Byte {offset} · {info?.status ?? 'Outside diagnostic range'}
          </h2>
          {info && (
            <p className="text-xs text-muted">
              Most common values ·{' '}
              {trace.offset_histograms[offset]?.map(([v, n]) => `${v} (×${n})`).join(', ') || '—'}
            </p>
          )}
          {rules.length > 0 && (
            <Grid headers={['Rule', 'Width', 'Fires', 'Message', 'Fraction']}>
              {rules.map((r, i) => (
                <tr key={i}>
                  <td title={r.detail}>{r.rule}</td>
                  <td>{r.length}</td>
                  <td>{r.fires ? 'Yes' : 'No'}</td>
                  <td>{r.msg_ok == null ? '—' : r.msg_ok ? 'Pass' : 'Fail'}</td>
                  <td>{percent(r.fraction_ok)}</td>
                </tr>
              ))}
            </Grid>
          )}
          <h2>Candidate path</h2>
          <Grid headers={['Field', 'Value', 'Group size', 'Stage 1', 'Stage 2', 'Posterior']}>
            {trace.candidate_path.map((c) => (
              <tr key={c.candidate_id} className={c.is_winner ? 'text-mint' : ''}>
                <td>{field(c)}</td>
                <td>{c.value ?? '—'}</td>
                <td>{c.cluster_size}</td>
                <td>{c.stage1?.rank ?? '—'}</td>
                <td>{c.stage2?.rank ?? '—'}</td>
                <td>{percent(c.stage2?.posterior)}</td>
              </tr>
            ))}
          </Grid>
          <details>
            <summary>Full trace</summary>
            <pre className="max-h-80 overflow-auto text-xs">{JSON.stringify(trace, null, 2)}</pre>
          </details>
        </>
      )}
    </Dialog>
  );
}

export function Explorer({
  run,
  mode,
  cluster,
  openCluster,
}: {
  run: Run;
  mode: 'Messages' | 'Clusters';
  cluster: string;
  openCluster: (name: string) => void;
}) {
  const [query, setQuery] = useState('');
  const [dir, setDir] = useState('');
  const [group, setGroup] = useState(cluster);
  const [paired, setPaired] = useState('');
  const [page, setPage] = useState(0);
  const [msg, setMsg] = useState<MessageSummary>();
  const list = useMemo(() => groups(run), [run]);
  const messages = mode === 'Messages';
  const term = query.toLowerCase().trim();
  const filtered = list.filter(
    (g) => (!dir || g.direction === dir) && [g.name, g.label].some((v) => v?.toLowerCase().includes(term)),
  );
  const rows = run.messages.filter(
    (m) =>
      (!dir || dir === m.direction) &&
      (!group || m.cluster === group) &&
      (!paired || (paired === 'paired') === (m.paired_id != null)) &&
      (!term ||
        (term.startsWith('#')
          ? term === '#' + m.id
          : [m.label, m.cluster].some((v) => v?.toLowerCase().includes(term)) ||
            String(m.id) === term ||
            m.hex.includes(term.replace(/\s+/g, '')))),
  );
  const size = 15;
  const slice = [page * size, (page + 1) * size] as const;
  const count = messages ? rows.length : filtered.length;
  const clear = () => {
    setGroup('');
    setPaired('');
    setDir('');
    setQuery('');
    setPage(0);
  };
  return (
    <Card
      title={mode}
      action={
        <button
          className={link}
          disabled={!count}
          onClick={() => {
            if (messages)
              csv(
                'rpk-filtered-messages',
                rows.map(({ hex, ...rest }) => rest),
              );
            else csv('rpk-filtered-clusters', filtered);
          }}
        >
          <Download size={15} />
          Export filtered CSV
        </button>
      }
    >
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="relative min-w-44 flex-1">
          <Search size={16} className="absolute top-3 left-3 text-muted" />
          <input
            aria-label="Search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(0);
            }}
            placeholder={messages ? 'Search ID, hex, label or cluster' : 'Search cluster or label'}
            className="w-full pl-10"
          />
        </div>
        <select
          aria-label="Direction"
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
        {messages && (
          <>
            <select
              aria-label="Cluster"
              value={group}
              className="max-w-52"
              onChange={(e) => {
                setGroup(e.target.value);
                setPage(0);
              }}
            >
              <option value="">All clusters</option>
              {list.map((g) => (
                <option key={g.name}>{g.name}</option>
              ))}
            </select>
            <select
              aria-label="Pair status"
              value={paired}
              onChange={(e) => {
                setPaired(e.target.value);
                setPage(0);
              }}
            >
              <option value="">All messages</option>
              <option value="paired">Paired</option>
              <option value="single">Unpaired</option>
            </select>
          </>
        )}
        {(query || dir || group || paired) && (
          <button className={link} onClick={clear}>
            Clear
          </button>
        )}
      </div>
      <div className="divide-y divide-edge lg:hidden">
        {messages
          ? rows.slice(...slice).map((m) => (
              <button
                key={m.id}
                onClick={() => setMsg(m)}
                className="flex w-full items-center gap-2 py-3 text-left"
                aria-label={`Message #${m.id} details`}
              >
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="flex items-center gap-3">
                    <strong>#{m.id}</strong>
                    <Direction dir={m.direction} />
                    <span className="ml-auto text-xs text-muted">{m.length} B</span>
                  </span>
                  <span className="block truncate font-mono text-xs text-muted">
                    {m.cluster} · {m.label ?? 'Unlabeled'}
                  </span>
                </span>
                <ChevronRight className="text-mint" size={16} />
              </button>
            ))
          : filtered.slice(...slice).map((g) => (
              <button
                key={g.name}
                onClick={() => openCluster(g.name)}
                className="flex w-full items-center gap-2 py-3 text-left"
              >
                <span className="min-w-0 flex-1">
                  <code className="block truncate text-[13px]">{g.name}</code>
                  <span className="text-xs text-muted">
                    {g.count} messages · Purity {percent(g.purity)}
                  </span>
                </span>
                <ChevronRight className="text-mint" size={16} />
              </button>
            ))}
      </div>
      <div className="hidden lg:block">
        {messages ? (
          <Grid headers={['ID', 'Direction', 'Length', 'Payload prefix', 'Cluster', 'Label', 'Pair', '']}>
            {rows.slice(...slice).map((m) => (
              <tr key={m.id} onClick={() => setMsg(m)} className="cursor-pointer hover:bg-raised">
                <td>
                  <button className={link} aria-label={`Inspect message ${m.id}`}>
                    #{m.id}
                  </button>
                </td>
                <td>
                  <Direction dir={m.direction} />
                </td>
                <td>{m.length} B</td>
                <td className="font-mono text-xs text-muted">
                  {m.hex.slice(0, 24).match(/../g)?.join(' ')}
                  {m.length > 12 && '…'}
                </td>
                <td className="max-w-44 truncate font-mono text-xs">{m.cluster}</td>
                <td className="max-w-44 truncate">{m.label ?? '—'}</td>
                <td>{m.paired_id == null ? '—' : '#' + m.paired_id}</td>
                <td>
                  <button className={link}>
                    Details <ChevronRight size={14} />
                  </button>
                </td>
              </tr>
            ))}
          </Grid>
        ) : (
          <Grid headers={['Cluster', 'Direction', 'Messages', 'Top label', 'Labeled', 'Purity', '']}>
            {filtered.slice(...slice).map((g) => (
              <tr key={g.name} className="cursor-pointer hover:bg-raised" onClick={() => openCluster(g.name)}>
                <td className="max-w-64 truncate font-mono text-xs" title={g.name}>
                  {g.name}
                </td>
                <td>
                  <Direction dir={g.direction} />
                </td>
                <td>
                  <div className="flex items-center gap-3">
                    <span className="w-10">{g.count}</span>
                    <div className="h-1.5 w-24 rounded-full bg-edge">
                      <div
                        className={`h-full rounded-full ${g.direction === 'c2s' ? 'bg-mint' : 'bg-iris'}`}
                        style={{ width: (g.count * 100) / list[0].count + '%' }}
                      />
                    </div>
                  </div>
                </td>
                <td>{g.label ?? '—'}</td>
                <td>{g.labeled}</td>
                <td>{percent(g.purity)}</td>
                <td>
                  <button className={link}>
                    Messages <ArrowRight size={14} />
                  </button>
                </td>
              </tr>
            ))}
          </Grid>
        )}
      </div>
      <Pages page={page} count={count} size={size} setPage={setPage} />
      {messages && (
        <p className="mt-4 text-xs text-muted">
          Filtered CSV excludes payloads. Use Export to include hex for all messages.
        </p>
      )}
      {msg && <Inspect run={run} msg={msg} close={() => setMsg(undefined)} />}
    </Card>
  );
}

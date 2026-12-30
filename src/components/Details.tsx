import { useState } from 'react';
import { ChevronRight } from 'lucide-react';
import {
  duration,
  field,
  labeled,
  number,
  percent,
  total,
  winner,
  type Detail,
  type Run,
} from '../workspace';
import { Alert, button, Dialog, Direction, Facts, Grid, link } from './ui';

const titles: Record<Detail, string> = {
  load: 'Input & preprocessing',
  boundary: 'Boundary & tagging',
  ranking: 'Candidate rankings',
  metrics: 'Cluster quality',
  pipeline: 'Pipeline diagnostics',
  traffic: 'Traffic volume',
};

function Ranking({ run }: { run: Run }) {
  const directions = Object.keys(run.load.per_direction);
  const [dir, setDir] = useState(directions[0]);
  const first = run.stage1[dir] ?? run.stage1.both;
  const second = run.stage2[dir] ?? run.stage2.both;
  const repair = second?.repair;
  const top = winner(run, dir);
  const rankedBits = second?.rows[0]?.bits;
  const counts = (run.metrics.per_direction[dir] ?? run.metrics.per_direction.both)?.field_matches;
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {directions.map((d) => (
          <button
            key={d}
            className={`${button} aria-pressed:border-mint`}
            aria-pressed={dir === d}
            onClick={() => setDir(d)}
          >
            <Direction dir={d} />
          </button>
        ))}
      </div>
      {!top && <Alert>No ranked keyword for this direction. These messages are unclassified.</Alert>}
      {repair?.reason && (
        <div className="rounded-xl border border-edge bg-base/40 p-4">
          <h2 className="mb-2">{repair.changed ? 'Keyword updated' : 'Original keyword retained'}</h2>
          <Facts
            items={{
              'Ranked field': field(repair.before),
              'Selected field': field(repair.after),
              'Window decision': repair.withheld
                ? 'Prefix change withheld across directions'
                : {
                    keep: 'Keep ranking',
                    prefix: 'Shorten prefix',
                    length: 'Skip length byte',
                    fragmentation: 'Reduce excessive splits',
                    option: 'Recurring TLV option',
                  }[repair.reason],
              'Distinct values / messages': `${repair.distinct} / ${repair.messages}`,
              ...(repair.entropy_retained != null
                ? { 'Entropy retained': percent(repair.entropy_retained) }
                : {}),
              ...(repair.after.required_header
                ? {
                    'Required tag and length': repair.after.required_header,
                    'Header coverage': percent(repair.header_support),
                    'Three-option coverage': percent(repair.chain_support),
                  }
                : {}),
              ...(repair.mask_search?.best_masks
                ? {
                    'Length NMI · byte / best': `${repair.mask_search.length_nmi.toFixed(3)} / ${repair.mask_search.best_nmi.toFixed(3)}`,
                    'Best masks': repair.mask_search.best_masks.map((m) => '0x' + m.toString(16)).join(', '),
                    'Masks equivalent to whole byte':
                      repair.mask_search.equivalent.map((m) => '0x' + m.toString(16)).join(', ') || 'None',
                  }
                : {}),
            }}
          />
          {repair.changed && (
            <p className="mt-2 text-xs text-muted">
              Posterior scores below describe the original shortlist. The selected field uses a recovery rule.
            </p>
          )}
        </div>
      )}
      <Facts
        items={{
          'Inferred offset / size': field(top),
          'Reference offset / size': run.meta.true_keyword
            ? field(run.meta.true_keyword)
            : Object.keys(run.meta.reference_spans).length
              ? 'Varies by message'
              : null,
          ...(run.meta.true_keyword?.bit_ranges
            ? {
                'Reference bit ranges': run.meta.true_keyword.bit_ranges
                  .map(([a, b]) => `${a}–${b - 1}`)
                  .join(', '),
              }
            : run.meta.true_keyword?.bit_length
              ? {
                  'Bit offset / width': [
                    run.meta.true_keyword.start_bit,
                    run.meta.true_keyword.bit_length,
                  ].join(' / '),
                }
              : {}),
          'Reference in pool':
            run.candidates.true_in_pool == null ? '—' : run.candidates.true_in_pool ? 'Yes' : 'No',
          'Reference match': top?.match,
          ...(counts?.total
            ? {
                'Exact field matches': `${counts.exact} / ${counts.total}`,
                'Partial / missed / absent': `${counts.partial} / ${counts.miss} / ${counts.missing}`,
              }
            : {}),
          'Exclusion reason': run.candidates.missing_reason,
          'Removed by limit': run.candidates.dropped.candidate_limit,
          'FOR / NFOR before limit': `${run.candidates.for_count} / ${run.candidates.nfor_count}`,
        }}
      />
      {!!first?.method.pair_ranking?.length && (
        <details>
          <summary>Paired keys · {String(run.plan.config.pair_mode)}</summary>
          <Grid headers={['C2S', 'S2C', 'Stage 1 rank', 'Prior', 'Joint score']}>
            {first.method.pair_ranking.map((p) => (
              <tr key={p.rank}>
                <td>{p.c2s.join('/')}</td>
                <td>{p.s2c.join('/')}</td>
                <td>#{p.rank}</td>
                <td>{percent(p.prior)}</td>
                <td>{percent(p.posterior)}</td>
              </tr>
            ))}
          </Grid>
        </details>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2>Stage 2 · {repair?.changed ? 'Original ranking' : 'Final ranking'}</h2>
        <span className="text-xs text-muted">Bit-use weight ×{String(run.plan.config.bituse_weight)}</span>
      </div>
      <Grid
        headers={[
          'Rank',
          'Field',
          'Region',
          'Stage 1',
          'P(bit)',
          ...(run.plan.config.bituse_weight === 1 ? [] : ['Weighted bit']),
          'P(offset)',
          'Posterior',
        ]}
      >
        {second?.rows.map((r) => (
          <tr key={r.rank} className={r.rank === 1 && !repair?.changed ? 'text-mint' : ''}>
            <td>{r.rank}</td>
            <td>
              {field(r)}
              {r.is_true && ' · ref'}
            </td>
            <td>{r.region}</td>
            <td>#{r.stage1_rank}</td>
            <td>{percent(r.p_bit)}</td>
            {run.plan.config.bituse_weight !== 1 && <td>{percent(r.effective_bit)}</td>}
            <td>{percent(r.p_offset)}</td>
            <td>{percent(r.posterior)}</td>
          </tr>
        ))}
      </Grid>
      <p className="text-xs leading-5 text-muted">
        Offsets start at zero. Exact matches require the same span and bit mask. TLV positions describe
        observed fields and can vary across messages. Posterior is a model score. Use cluster quality to check
        against labels.
      </p>
      <div className="divide-y divide-edge">
        <details>
          <summary>Stage 1 · Clustering constraints</summary>
          {first?.method.scoring === 'size_weighted' && (
            <p className="my-2 text-xs leading-5 text-muted">
              Each constraint uses a cluster-size weighted mean. When P(d) is 10%, each observed contribution
              is capped at 20%.{' '}
              {run.plan.config.similarity_coverage
                ? 'Missing M scores get neutral weight if any group has a measurement.'
                : 'Missing evidence is omitted.'}{' '}
              M coverage counts messages in groups with a similarity score.
            </p>
          )}
          <Grid
            headers={[
              'Rank',
              'Field',
              'Groups',
              'P(m)',
              'P(r)',
              'P(s)',
              'P(d)',
              'P(f)',
              'D penalty',
              'Entropy',
              'M coverage',
              'Equivalent rank',
            ]}
          >
            {first?.rows.map((r) => (
              <tr key={r.rank}>
                <td>{r.rank}</td>
                <td>
                  {field(r)}
                  {r.is_true && ' · ref'}
                </td>
                <td>{r.n_clusters}</td>
                {[r.p_m, r.p_r, r.p_s, r.p_d, r.p_f].map((p, i) => (
                  <td key={i}>{percent(p)}</td>
                ))}
                <td>{r.dimension?.reasons.join(', ') || '—'}</td>
                <td>{percent(r.dimension?.entropy)}</td>
                <td>{percent(r.m_coverage)}</td>
                <td>{r.equivalent_rank == null ? '—' : '#' + r.equivalent_rank}</td>
              </tr>
            ))}
          </Grid>
        </details>
        <details>
          <summary>Candidate pool · {run.candidates.pool.length}</summary>
          <Grid headers={['Field', 'Region', 'Method', 'Type', 'Distinct']}>
            {run.candidates.pool.map((r, i) => (
              <tr key={i}>
                <td>{field(r)}</td>
                <td>{r.region}</td>
                <td>{r.kind}</td>
                <td>{r.tlv_type ?? '—'}</td>
                <td>{r.distinct}</td>
              </tr>
            ))}
          </Grid>
        </details>
        {rankedBits && (
          <details>
            <summary>Bit use for the highest ranked field</summary>
            <Facts items={{ MSB: rankedBits.msb, D: rankedBits.D, 'D max': rankedBits.D_max }} />
            <Grid headers={['Index', 'q(k)', 'p(k)']}>
              {rankedBits.q_k.map((q, i) => (
                <tr key={i}>
                  <td>{i}</td>
                  <td>{percent(q)}</td>
                  <td>{percent(rankedBits.p_k[i])}</td>
                </tr>
              ))}
            </Grid>
          </details>
        )}
      </div>
    </>
  );
}

export function Details({
  detail,
  run,
  close,
  show,
  messages,
  clusters,
}: {
  detail: Detail;
  run: Run;
  close: () => void;
  show: (d: Detail) => void;
  messages: () => void;
  clusters: () => void;
}) {
  const { load, meta, boundary, tagging, metrics, candidates, plan } = run;
  const pairs = run.messages.filter((m) => m.paired_id != null).length / 2;
  const directions = Object.entries(load.per_direction);
  const related: Record<string, Detail> = {
    load: 'load',
    boundary: 'boundary',
    tagging: 'boundary',
    candidates: 'ranking',
    stage1: 'ranking',
    stage2: 'ranking',
    metrics: 'metrics',
  };
  return (
    <Dialog key={detail} title={titles[detail]} onClose={close} wide>
      {detail === 'load' && (
        <>
          <Facts
            items={{
              Source: plan.source.group,
              File: meta.file ?? plan.source.file,
              ...(meta.dli
                ? {
                    'DLI preset': meta.dli.name,
                    'DLI variant': meta.dli.variant,
                    'Decoded transmission': meta.dli.mode,
                    'Reference field': meta.dli.label || 'None',
                    'Wire bits': meta.dli.wire_bits,
                    'File padding (bits)': meta.dli.file_padding_bits,
                    'Layout SHA-256': meta.dli.layout_sha256,
                    'Packet SHA-256': meta.dli.packet_sha256,
                  }
                : {}),
              'Parsed payloads': number(load.n_raw),
              'Removed by cleaning': load.dropped_by_cleaning,
              'Modbus payloads shortened': load.cleaning_info.modbus_truncated ?? 0,
              'Excluded by limit': meta.available - meta.n_messages,
              'Analyzed / requested': `${meta.n_messages} / ${plan.limit}`,
              Sessions: load.sessions,
              'Request–response pairs': pairs,
              'Paired messages': percent(load.paired_ratio),
              'Direction source': meta.direction_sources.join(', '),
              'Pairs with real endpoints': meta.real_pairs,
              Shortfall: meta.shortfall,
              'Captured frames': meta.frames,
              'Truth version': meta.truth_version,
              'Message unit': String(plan.config.message_unit),
              'Multi-unit frames': load.cleaning_info.multi_unit_frames.length,
              'Reassembled messages': load.cleaning_info.reassembled,
              'File SHA-256': meta.sha256,
              'Selected IDs SHA-256': meta.id_hash,
              'Labeled messages': labeled(run),
            }}
          />
          {!!load.cleaning_info.smb_datagrams.length && (
            <details>
              <summary>SMB datagrams · {load.cleaning_info.smb_datagrams.length} detected</summary>
              <p className="mb-3 text-xs text-muted">
                {plan.config.message_unit === 'frame'
                  ? 'Frame mode keeps session traffic. Select Application message to include datagrams with normalized headers.'
                  : 'Application mode removes the outer header before applying the message limit.'}
              </p>
              <Grid headers={['Source frame', 'Payload offset', 'Command']}>
                {load.cleaning_info.smb_datagrams.map((d) => (
                  <tr key={d.source_ids.join('-')}>
                    <td>{d.source_ids.join(', ')}</td>
                    <td>{d.payload_offset}</td>
                    <td>0x{d.raw_hex}</td>
                  </tr>
                ))}
              </Grid>
            </details>
          )}
          {meta.dli && (
            <details>
              <summary>DLI packet layout</summary>
              <Grid headers={['Logical field', 'Type', 'Bits']}>
                {meta.dli.fields.map((f) => (
                  <tr key={f.name}>
                    <td className={f.name === meta.dli?.label ? 'text-mint' : ''}>{f.name}</td>
                    <td>{f.type}</td>
                    <td>{f.bits ?? 'Variable'}</td>
                  </tr>
                ))}
              </Grid>
              <p className="text-xs text-muted">
                Packets have no recorded direction or time. Logical packets end with zero padding to the next
                byte when needed.
              </p>
            </details>
          )}
          {meta.synthetic && (
            <Alert>
              Some or all endpoints and times are synthetic. Session and pair metrics can reflect the order of
              the input.
            </Alert>
          )}
          <button className={link} onClick={messages}>
            Inspect messages <ChevronRight size={14} />
          </button>
        </>
      )}
      {detail === 'traffic' && (
        <>
          <p className="leading-6 text-muted">
            Each bar sums payload bytes across consecutive message IDs. The last bar may have fewer messages.
          </p>
          <Grid headers={['Direction', 'Messages', 'Total', 'Min', 'Median', 'Max']}>
            {directions.map(([dir, d]) => (
              <tr key={dir}>
                <td>
                  <Direction dir={dir} />
                </td>
                <td>{d.n}</td>
                <td>
                  {number(run.messages.reduce((s, m) => s + (m.direction === dir ? m.length : 0), 0))} B
                </td>
                <td>{d.min} B</td>
                <td>{d.median} B</td>
                <td>{d.max} B</td>
              </tr>
            ))}
          </Grid>
          <button className={link} onClick={messages}>
            Inspect messages <ChevronRight size={14} />
          </button>
        </>
      )}
      {detail === 'boundary' && (
        <>
          <Facts
            items={{
              'First NFOR offset': boundary.B,
              'Shortest message': boundary.min_len + ' B',
              'Table 2 reference B': boundary.true_B,
              'Signed error': boundary.true_B == null ? null : boundary.B - boundary.true_B,
              'Semantic tags': tagging.n_hits,
              'Eligible offsets': candidates.S.join(', ') || 'None',
              'Rescued offsets': candidates.rescued.join(', ') || 'None',
            }}
          />
          <p className="text-muted">
            The fixed-offset region (FOR) ends immediately before byte {boundary.B}. The table shows detector
            hits and overlapping tags at each starting offset.
          </p>
          <Grid headers={['Offset', 'Width', 'Boundary rule', 'Tags']}>
            {boundary.hits.map((h, i) => (
              <tr key={i}>
                <td>{h.offset}</td>
                <td>{h.length} B</td>
                <td>{h.rule}</td>
                <td>{tagging.by_byte[h.offset]?.join(', ') || '—'}</td>
              </tr>
            ))}
          </Grid>
          <button className={link} onClick={() => show('ranking')}>
            View candidate pool <ChevronRight size={14} />
          </button>
        </>
      )}
      {detail === 'metrics' && (
        <>
          <Facts
            items={{
              'Ground truth': meta.dli
                ? 'DLI · ' + (meta.dli.label || 'No reference')
                : meta.protocol === 'custom'
                  ? 'Input labels'
                  : meta.protocol.toUpperCase() + ' extraction rules',
              'Reference field':
                meta.true_keyword?.name ?? run.messages.find((m) => m.truth.valid)?.truth.name,
              'Distinct label values': meta.reference_classes,
              'Reference checks':
                plan.config.reference_validation === 'strict'
                  ? 'Exclude flagged labels'
                  : 'Keep flagged labels',
              'Label coverage': percent(meta.coverage),
              'Labeled / analyzed': `${labeled(run)} / ${meta.n_messages}`,
              Homogeneity: percent(metrics.homogeneity),
              Completeness: percent(metrics.completeness),
              'V-measure': percent(metrics.v_measure),
            }}
          />
          {metrics.field_matches.total > 0 && (
            <details>
              <summary>
                Field locations · {metrics.field_matches.exact} / {metrics.field_matches.total} exact
              </summary>
              <Facts
                items={{
                  Exact: percent(metrics.field_matches.exact_ratio),
                  'Partial overlap': metrics.field_matches.partial,
                  'Wrong location': metrics.field_matches.miss,
                  'No predicted field': metrics.field_matches.missing,
                  'Offset / bytes × messages': Object.entries(meta.reference_spans)
                    .map(([k, n]) => `${k} × ${n}`)
                    .join(', '),
                }}
              />
              <p className="text-xs leading-5 text-muted">
                Each message uses its own reference offset. TLV matches use the value location. A byte
                containing selected bits counts as a partial match.
              </p>
            </details>
          )}
          {!!Object.keys(meta.reference_warnings).length && (
            <details open>
              <summary>Reference warnings</summary>
              <Facts
                items={Object.fromEntries(
                  Object.entries(meta.reference_warnings).map(([k, n]) => [k.replaceAll('_', ' '), n]),
                )}
              />
            </details>
          )}
          <p className="leading-6 text-muted">
            Scores use only labeled messages. Each class combines direction and label. Homogeneity measures
            whether a cluster contains one class. Completeness measures whether a class stays in one cluster.
            V-measure is their harmonic mean.
          </p>
          {meta.protocol !== 'custom' && (
            <Alert>
              Protocol rules derive labels from message bytes. Reference offsets come from metadata and can
              vary with framing or protocol version.
            </Alert>
          )}
          {metrics.available && (
            <>
              <Grid headers={['Direction', 'Homogeneity', 'Completeness', 'V-measure']}>
                {Object.entries(metrics.per_direction).map(([d, m]) => (
                  <tr key={d}>
                    <td>
                      <Direction dir={d} />
                    </td>
                    <td>{percent(m.homogeneity)}</td>
                    <td>{percent(m.completeness)}</td>
                    <td>{percent(m.v_measure)}</td>
                  </tr>
                ))}
              </Grid>
              <h2>Most frequent cluster and label pairs</h2>
              <Grid headers={['Cluster', 'Class', 'Messages']}>
                {metrics.confusion.map((r, i) => (
                  <tr key={i}>
                    <td>{r.cluster}</td>
                    <td>{r.label}</td>
                    <td>{r.count}</td>
                  </tr>
                ))}
              </Grid>
            </>
          )}
        </>
      )}
      {detail === 'ranking' && <Ranking run={run} />}
      {detail === 'pipeline' && (
        <>
          <p className="text-muted">
            Stages took {duration(total(run))} in total. This excludes Python startup, diagnostic checks and
            transfer time.
          </p>
          <div className="divide-y divide-edge">
            {run.stages.map((s) => (
              <button
                key={s.id}
                onClick={() => (related[s.id] ? show(related[s.id]) : clusters())}
                className="flex w-full items-center gap-3 py-3 text-left hover:bg-raised"
              >
                <span
                  className={`w-10 text-xs uppercase ${s.status === 'ok' ? 'text-mint' : 'text-amber-300'}`}
                >
                  {s.status}
                </span>
                <span className="flex-1">{s.name}</span>
                <span className="hidden text-xs text-muted sm:inline">{s.headline}</span>
                <span className="w-20 text-right">{duration(s.ms)}</span>
                <ChevronRight size={15} />
              </button>
            ))}
          </div>
          <h2>Diagnostics</h2>
          {!run.consistency.ok && (
            <Alert>Recomputed scores differ. Review the consistency section in the JSON report.</Alert>
          )}
          <ul className="space-y-2 text-[13px] leading-5 text-muted">
            {run.health.map((h, i) => (
              <li key={i} className={h.severity === 'info' ? '' : 'text-amber-300'}>
                {h.text}
              </li>
            ))}
          </ul>
          <details>
            <summary>Applied configuration · {meta.config_fingerprint}</summary>
            <pre className="overflow-auto text-xs text-muted">{JSON.stringify(plan.config, null, 2)}</pre>
          </details>
        </>
      )}
    </Dialog>
  );
}

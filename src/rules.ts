import type { MessageSummary } from './types';

export interface RuleHit {
  rule: string;
  offset: number;
  length: number;
  width: number;
  outcomes: string;
  info: Record<string, unknown>;
  detail: string;
}

export interface RuleCount {
  enabled: boolean;
  checks: number;
  evaluated: number[];
  passed: number[];
}

export interface RuleStats {
  message_ids: number[];
  min_length: number;
  rules: Record<string, RuleCount>;
  hits: RuleHit[];
}

export const palette: Record<string, string> = {
  constant: '#67c8ff',
  sequence: '#b99aff',
  timestamp: '#f892b4',
  sparse: '#56e5bf',
  address: '#fbbb6f',
  checksum: '#93a9ff',
  float: '#dcef80',
  length: '#ee9bff',
};

export function counts(stats: RuleStats, index?: number) {
  function count(values: number[]) {
    return index == null ? values.reduce((n, k) => n + k, 0) : values[index];
  }
  return Object.entries(stats.rules).map(([rule, data]) => {
    const hits = stats.hits.filter((h) => h.rule === rule);
    const bytes = new Set<number>();
    for (const h of hits) for (let b = h.offset; b < h.offset + h.length; b++) bytes.add(b);
    const evaluated = count(data.evaluated);
    const passed = count(data.passed);
    return {
      rule,
      enabled: data.enabled,
      checks: data.checks,
      fires: hits.length,
      bytes: bytes.size,
      evaluated,
      passed,
      rate: evaluated ? passed / evaluated : null,
    };
  });
}

export const outcome = (code: string) => (code === '1' ? 'Pass' : code === '0' ? 'Fail' : 'N/A');

export function firedCounts(stats: RuleStats) {
  const counts: Record<string, RuleCount> = {};
  for (const [name, r] of Object.entries(stats.rules)) {
    counts[name] = {
      enabled: r.enabled,
      checks: 0,
      passed: r.passed.map(() => 0),
      evaluated: r.evaluated.map(() => 0),
    };
  }
  for (const h of stats.hits) {
    const r = counts[h.rule];
    r.checks++;
    for (let i = 0; i < h.outcomes.length; i++) {
      if (h.outcomes[i] !== '?') r.evaluated[i]++;
      if (h.outcomes[i] === '1') r.passed[i]++;
    }
  }
  return counts;
}

export function byteExtent(hits: RuleHit[], messages: MessageSummary[]) {
  // Spans are half-open. The last visible column is end - 1.
  const fieldsEnd = hits.reduce((end, hit) => Math.max(end, hit.offset + hit.length), 0);
  return messages.reduce(
    (end, m) => m.keyword_ranges.reduce((max, [, stop]) => Math.max(max, stop), end),
    fieldsEnd,
  );
}

export function parseIds(text: string) {
  if (!text.trim()) return [];
  const parts = text
    .trim()
    .split(/[,\s]+/)
    .map((s) => /^#?(\d+)(?:-#?(\d+))?$/.exec(s));
  if (parts.some((m) => !m || +m[1] > +(m[2] ?? m[1]))) return null;
  return parts.map((m) => [+m![1], +(m![2] ?? m![1])]);
}

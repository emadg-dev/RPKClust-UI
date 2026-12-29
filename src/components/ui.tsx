import { useEffect, useRef, type ReactNode } from 'react';
import { ArrowDownLeft, ArrowUpRight, ChevronLeft, ChevronRight, CircleAlert, X } from 'lucide-react';

export const panel = 'min-w-0 rounded-2xl border border-edge bg-panel';
export const button =
  'inline-flex items-center justify-center gap-2 rounded-lg border border-edge bg-panel px-3.5 py-2 text-sm font-medium hover:enabled:bg-raised hover:enabled:border-slate-600';
export const primary =
  'inline-flex items-center justify-center gap-2 rounded-lg bg-mint px-4 py-2.5 font-semibold text-slate-950 hover:enabled:bg-teal-200';
export const link =
  'inline-flex items-center justify-center gap-1 text-[13px] font-medium text-mint hover:enabled:text-teal-100';
export const label = 'block text-xs font-medium text-muted mb-1.5';

export function Dialog({
  title,
  onClose,
  wide,
  children,
}: {
  title: string;
  onClose: () => void;
  wide?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = ref.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={onClose}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className={`m-auto w-[calc(100%-24px)] max-h-[90dvh] rounded-2xl border border-edge bg-panel text-slate-100 shadow-2xl backdrop:bg-black/65 backdrop:backdrop-blur-sm ${wide ? 'max-w-3xl' : 'max-w-lg'}`}
    >
      <div>
        <header className="sticky top-0 z-10 flex items-center justify-between border-b border-edge bg-panel px-5 py-3">
          <h2>{title}</h2>
          <button className="p-2 text-muted hover:text-white" aria-label="Close" onClick={onClose}>
            <X size={18} />
          </button>
        </header>
        <div className="space-y-5 p-5 sm:p-6">{children}</div>
      </div>
    </dialog>
  );
}

export function Card({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className={`${panel} flex flex-col p-5 sm:p-6`}>
      <div className="mb-5 flex items-center justify-between gap-2">
        <h2>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function More({
  name,
  onClick,
  children = 'Details',
}: {
  name: string;
  onClick: () => void;
  children?: ReactNode;
}) {
  return (
    <button aria-label={name} onClick={onClick} className={link}>
      {children}
      <ChevronRight size={14} />
    </button>
  );
}

export function Direction({ dir }: { dir: string }) {
  if (dir === 'unk' || dir === 'both')
    return (
      <span className="font-mono text-xs text-muted" title="Unknown direction">
        UNK
      </span>
    );
  const out = dir === 'c2s';
  const Icon = out ? ArrowUpRight : ArrowDownLeft;
  return (
    <span
      title={out ? 'Client to server' : 'Server to client'}
      className={`inline-flex items-center gap-1 font-mono text-xs font-semibold uppercase ${out ? 'text-mint' : 'text-iris'}`}
    >
      <Icon size={15} />
      {dir}
    </span>
  );
}

export function Alert({ children, onClose }: { children: ReactNode; onClose?: () => void }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-500/10 p-4 text-sm text-amber-100"
    >
      <CircleAlert className="mt-0.5 shrink-0" size={16} />
      <div className="flex-1 wrap-anywhere">{children}</div>
      {onClose && (
        <button aria-label="Dismiss" onClick={onClose}>
          <X size={17} />
        </button>
      )}
    </div>
  );
}

export function Grid({ headers, children }: { headers: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-edge">
      <table>
        <thead>
          <tr>
            {headers.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function Facts({ items }: { items: Record<string, ReactNode> }) {
  return (
    <dl className="divide-y divide-edge">
      {Object.entries(items).map(([k, v]) => (
        <div key={k} className="flex flex-wrap justify-between gap-2 py-2.5">
          <dt className="text-muted">{k}</dt>
          <dd className="max-w-full wrap-anywhere font-medium">{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Pages({
  count,
  page,
  setPage,
  size,
}: {
  count: number;
  page: number;
  setPage: (p: number) => void;
  size: number;
}) {
  return (
    <div className="flex items-center justify-between gap-2 pt-4 text-sm text-muted">
      {count === 0
        ? 'No matching results'
        : `${page * size + 1}–${Math.min(count, (page + 1) * size)} of ${count}`}
      {count > size && (
        <div className="flex gap-2">
          <button
            className={button}
            aria-label="Previous page"
            disabled={page === 0}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          <button
            className={button}
            aria-label="Next page"
            disabled={(page + 1) * size >= count}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      )}
    </div>
  );
}

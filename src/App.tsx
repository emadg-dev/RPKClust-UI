import { useEffect, useRef, useState } from 'react';
import {
  Boxes,
  ChartNoAxesColumn,
  ChevronDown,
  CircleCheck,
  Download,
  FileUp,
  Workflow,
  ScanLine,
  LayoutDashboard,
  LoaderCircle,
  MessagesSquare,
  Play,
  SlidersHorizontal,
  Square,
  X,
} from 'lucide-react';
import {
  analyze,
  api,
  dataset,
  errorText,
  inBrowser,
  stages,
  summary,
  type Catalog,
  type Config,
  type Detail,
  type Plan,
  type Run,
  type StageEvent,
  type Source,
} from './workspace';
import { Alert, button, link, panel, primary } from './components/ui';
import Overview from './components/Overview';
import { Benchmarks, type Batch } from './components/Benchmarks';
import { ImportDialog, ExportDialog } from './components/Transfers';
import { Settings } from './components/Settings';
import { Details } from './components/Details';
import { Explorer } from './components/Explorer';
import { Pipeline, stepKey, type PipelineLog } from './components/Pipeline';
import { SemanticRules } from './components/SemanticRules';

const tabs = [
  ['Overview', LayoutDashboard],
  ['Pipeline', Workflow],
  ['Rules', ScanLine],
  ['Messages', MessagesSquare],
  ['Clusters', Boxes],
  ['Benchmarks', ChartNoAxesColumn],
] as const;
type Tab = (typeof tabs)[number][0];
type Modal = 'Import' | 'Datasets' | 'Export' | 'Settings' | Detail;
interface Job {
  name: string;
  stage: string;
  start: number;
  index?: number;
  count?: number;
}

function Monitor({ job, stop, inspect }: { job: Job; stop: () => void; inspect?: () => void }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, []);
  return (
    <div
      className={`${panel} relative flex flex-wrap items-center justify-between gap-3 overflow-hidden p-4`}
    >
      <div role="status" className="flex min-w-0 flex-wrap items-center gap-2">
        <LoaderCircle size={18} className="animate-spin text-mint" />
        {job.count && (
          <span className="text-mint">
            {job.index! + 1} / {job.count}
          </span>
        )}
        <strong className="wrap-anywhere">{job.name}</strong>
        <span className="text-muted">{job.stage}</span>
      </div>
      <div className="flex items-center gap-4">
        {inspect && (
          <button className={link} onClick={inspect}>
            Live details
          </button>
        )}
        <span className="text-muted">{((now - job.start) / 1000).toFixed(1)} s</span>
        <button className={button} onClick={stop}>
          <Square size={13} />
          Stop
        </button>
      </div>
      {job.count && (
        <div
          className="absolute bottom-0 left-0 h-0.5 bg-mint"
          style={{ width: (job.index! / job.count) * 100 + '%' }}
        />
      )}
    </div>
  );
}

export default function App() {
  const [catalog, setCatalog] = useState<Catalog>();
  const [config, setConfig] = useState<Config>({});
  const [limit, setLimit] = useState(100);
  const [run, setRun] = useState<Run>();
  const [batch, setBatch] = useState<Batch>();
  const [overrides, setOverrides] = useState(new Map<string | File, Config>());
  const [tab, setTab] = useState<Tab>('Overview');
  const [modal, setModal] = useState<Modal>();
  const [cluster, setCluster] = useState('');
  const [job, setJob] = useState<Job>();
  const [logs, setLogs] = useState<PipelineLog[]>([]);
  const [execution, setExecution] = useState(0);
  const [error, setError] = useState('');
  const [stopped, setStopped] = useState(false);
  const [failed, setFailed] = useState<Plan>();
  const abort = useRef<AbortController | null>(null);
  const busy = !!job;
  const batchPipeline = tab === 'Pipeline' && logs[0]?.batch;
  const close = () => setModal(undefined);
  const source = run?.plan.source;
  const changed =
    run && (limit !== run.plan.limit || JSON.stringify(config) !== JSON.stringify(run.plan.config));

  function navigate(next: Tab, filter = '') {
    setCluster(filter);
    setTab(next);
    close();
    window.scrollTo(0, 0);
  }

  function cancel() {
    abort.current?.abort();
    abort.current = null;
    setLogs((list) => list.map((l) => (l.status === 'Running' ? { ...l, status: 'Stopped' } : l)));
    setJob(undefined);
    setStopped(true);
  }

  async function execute(plans: Plan[], seedCount?: number) {
    const multiple = seedCount != null;
    close();
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    const { signal } = controller;
    setExecution((n) => n + 1);
    setLogs([]);
    setStopped(false);
    setError('');
    setFailed(undefined);
    const start = Date.now();
    const results: Batch['results'] = [];
    if (multiple) setBatch({ jobs: plans, seedCount, results: [] });
    for (const [index, item] of plans.entries()) {
      const name = item.source.title + (seedCount && seedCount > 1 ? ' · seed ' + item.config.seed : '');
      const current = { name, start, index, count: multiple ? plans.length : undefined };
      setJob({ ...current, stage: stages.start });
      setLogs((list) => [...list, { name, steps: {}, status: 'Running', batch: multiple }]);
      function update(change: (log: PipelineLog) => PipelineLog) {
        setLogs((list) => list.map((l, i) => (i === index ? change(l) : l)));
      }
      const progress = (event: StageEvent) => {
        if (signal.aborted) return;
        if (event.ms == null)
          setJob({
            ...current,
            stage:
              (stages[event.stage] ?? event.stage) +
              (event.direction ? ' · ' + event.direction.toUpperCase() : ''),
          });
        update((log) => ({ ...log, steps: { ...log.steps, [stepKey(event)]: event } }));
      };
      try {
        const result = await analyze(item, signal, progress);
        if (signal.aborted) return;
        update((log) => ({ ...log, status: 'Completed' }));
        if (multiple) results.push({ row: summary(result) });
        else {
          setRun(result);
          if (!item.scoped) {
            setConfig(item.config);
            setLimit(item.limit);
          }
          setCluster('');
          setTab((current) => (current === 'Pipeline' || current === 'Rules' ? current : 'Overview'));
          close();
        }
      } catch (e) {
        if (signal.aborted) return;
        update((log) => ({ ...log, status: 'Failed', error: errorText(e) }));
        if (multiple) results.push({ error: errorText(e) });
        else {
          setError(item.source.title + ' · ' + errorText(e));
          setFailed(item);
        }
      }
      if (multiple) setBatch({ jobs: plans, seedCount, results: [...results] });
    }
    setJob(undefined);
    abort.current = null;
  }

  async function initialize() {
    const controller = new AbortController();
    abort.current = controller;
    setError('');
    setStopped(false);
    setJob({
      name: 'Workspace',
      stage: inBrowser ? 'Loading Python and sample datasets in this browser' : 'Loading datasets',
      start: Date.now(),
    });
    try {
      const data = await api<Catalog>({ cmd: 'get_sources' }, controller.signal);
      if (controller.signal.aborted) return;
      setCatalog(data);
      setConfig(data.defaults);
      const collection = data.catalog.netplier;
      const sample = collection?.datasets.find((d) => d.id === 'modbus' && d.exists);
      if (sample) await execute([{ source: dataset(collection, sample), config: data.defaults, limit: 100 }]);
      else setJob(undefined);
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(errorText(e));
        setJob(undefined);
      }
    }
  }

  useEffect(() => {
    void initialize();
    return () => abort.current?.abort();
  }, []);

  const wrap = 'mx-auto w-full max-w-[1280px] px-4 sm:px-7 lg:px-10';
  return (
    <>
      <header className="border-b border-edge bg-panel/60">
        <div className={`${wrap} flex flex-wrap items-center justify-between gap-x-4 xl:h-[72px]`}>
          <div className="flex h-16 items-center gap-2.5 text-xl font-bold tracking-tight">
            <img width="32" height="32" alt="" src="/mark.svg" />
            RPKClust
          </div>
          <nav className="order-last grid grid-cols-3 w-full items-stretch justify-between gap-x-2 sm:flex sm:gap-4 xl:order-0 xl:ml-6 xl:h-full xl:w-auto xl:flex-1 xl:justify-start xl:gap-6">
            {tabs.map(([name, Icon]) => (
              <button
                key={name}
                onClick={() => navigate(name)}
                aria-current={tab === name ? 'page' : undefined}
                disabled={!catalog || (name === 'Pipeline' ? !logs.length : !run && name !== 'Benchmarks')}
                className={`flex items-center justify-center gap-2 border-b-2 py-3 text-xs font-medium sm:text-sm ${tab === name ? 'border-mint text-mint' : 'border-transparent text-muted hover:text-white'}`}
              >
                <Icon size={16} className="hidden sm:block" />
                {name}
              </button>
            ))}
          </nav>
          <div className="flex items-center gap-2">
            <button
              className={`${button} max-sm:px-2 max-sm:text-xs`}
              disabled={busy || !catalog}
              onClick={() => setModal('Import')}
            >
              <FileUp size={16} />
              Import
            </button>
            <button
              className={`${button} max-sm:px-2 max-sm:text-xs`}
              disabled={
                !run ||
                tab === 'Benchmarks' ||
                (tab === 'Pipeline' && (logs[0]?.status !== 'Completed' || batchPipeline))
              }
              onClick={() => setModal('Export')}
            >
              <Download size={16} />
              Export
            </button>
          </div>
        </div>
      </header>
      <main className={`${wrap} space-y-5 pt-6 pb-12 sm:pt-8`}>
        {catalog && (
          <div className="flex flex-wrap items-center justify-between gap-4 pb-1">
            <div className="min-w-0">
              {tab === 'Benchmarks' || tab === 'Pipeline' ? (
                <h1 className="text-2xl font-semibold">{tab}</h1>
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-3">
                    <h1 className="min-w-0 text-2xl font-semibold tracking-tight sm:text-[28px]">
                      <button
                        className="flex max-w-full items-center gap-2 hover:text-mint"
                        title="Choose dataset"
                        disabled={busy}
                        onClick={() => setModal('Datasets')}
                      >
                        <span className="truncate">{source?.title ?? 'Choose dataset'}</span>
                        <ChevronDown size={20} className="shrink-0 text-muted" />
                      </button>
                    </h1>
                    {run && (
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-mint/10 px-2.5 py-1 text-xs font-medium text-mint">
                        <CircleCheck size={13} />
                        {job || changed || failed ? 'Last result' : 'Completed'}
                      </span>
                    )}
                  </div>
                  {run && (
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[13px] text-muted">
                      <span className="wrap-anywhere">{source!.group}</span> /{' '}
                      <span className="wrap-anywhere">{source!.file}</span>
                      <span className="mx-1">·</span>
                      <time dateTime={run.date}>{new Date(run.date).toLocaleTimeString()}</time>
                      {run.meta.shortfall > 0 && (
                        <span className="text-amber-300">· {run.meta.shortfall} fewer than requested</span>
                      )}
                      {run.load.per_direction.unk && <span>· Unknown direction</span>}
                      {run.meta.synthetic && <span className="text-amber-300">· Synthetic endpoints</span>}
                    </div>
                  )}
                </>
              )}
            </div>
            {batchPipeline ? (
              <button className={button} onClick={() => navigate('Benchmarks')}>
                View benchmarks
              </button>
            ) : tab === 'Pipeline' && !busy && logs[0]?.status !== 'Completed' ? (
              <button className={button} onClick={() => (run ? navigate('Overview') : setModal('Import'))}>
                {run ? 'View last result' : 'Import data'}
              </button>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Message limit"
                  className="h-10 bg-panel text-[13px]"
                  disabled={busy}
                  value={limit}
                  onChange={(e) => setLimit(+e.target.value)}
                >
                  {[50, 100, 250, 500, 1000].map((n) => (
                    <option key={n} value={n}>
                      {n} messages
                    </option>
                  ))}
                </select>
                <button
                  disabled={busy}
                  className={`${button} h-10 max-sm:px-2.5`}
                  aria-label="Settings"
                  onClick={() => setModal('Settings')}
                >
                  <SlidersHorizontal size={16} />
                  <span className="hidden sm:inline">Settings</span>
                </button>
                {tab !== 'Benchmarks' && (
                  <button
                    className={`${primary} h-10 max-sm:px-3`}
                    disabled={busy}
                    onClick={() => (source ? execute([{ source, limit, config }]) : setModal('Import'))}
                  >
                    <Play size={15} fill="currentColor" />
                    {source ? 'Run analysis' : 'Import data'}
                  </button>
                )}
              </div>
            )}
          </div>
        )}
        {busy && (
          <Monitor
            job={job}
            stop={cancel}
            inspect={tab !== 'Pipeline' && logs.length ? () => navigate('Pipeline') : undefined}
          />
        )}
        {error && (
          <Alert
            onClose={
              catalog
                ? () => {
                    setError('');
                    setFailed(undefined);
                  }
                : undefined
            }
          >
            {error}
            <button className={`${link} ml-3`} onClick={() => (failed ? execute([failed]) : initialize())}>
              Retry
            </button>
            {failed?.source.input.kind === 'upload' && (
              <button className={`${link} ml-3`} onClick={() => setModal('Import')}>
                Edit input
              </button>
            )}
          </Alert>
        )}
        {!busy && stopped && (
          <div role="status" className="flex items-center gap-4 text-muted">
            Stopped. Completed results are still available.
            {!catalog ? (
              <button className={link} onClick={initialize}>
                Retry
              </button>
            ) : (
              <button aria-label="Dismiss" onClick={() => setStopped(false)}>
                <X size={15} />
              </button>
            )}
          </div>
        )}
        {!busy && changed && tab !== 'Benchmarks' && (
          <Alert>
            {run.plan.scoped
              ? 'Showing a benchmark with dataset settings. A new run will use Analysis settings.'
              : 'Settings or limit changed. Run analysis to update the results and exports.'}
            <button
              className={`${link} ml-3`}
              onClick={() => {
                setConfig(run.plan.config);
                setLimit(run.plan.limit);
              }}
            >
              {run.plan.scoped ? 'Use these settings globally' : 'Revert'}
            </button>
          </Alert>
        )}
        {tab === 'Pipeline' && logs.length ? (
          <Pipeline key={execution} logs={logs} />
        ) : tab === 'Benchmarks' && catalog ? (
          <Benchmarks
            key={catalog.catalog.local?.name}
            catalog={catalog}
            batch={batch}
            busy={busy}
            running={!!job?.count}
            config={config}
            overrides={overrides}
            setOverrides={setOverrides}
            onStart={(sources, count) =>
              execute(
                sources.flatMap(({ source, settings }) =>
                  Array.from({ length: count }, (_, i) => ({
                    source,
                    limit,
                    scoped: settings !== undefined,
                    config: { ...config, ...settings, seed: (Number(config.seed) + i) % 2147483648 },
                  })),
                ),
                count,
              )
            }
            onOpen={(p) => execute([p])}
          />
        ) : run ? (
          tab === 'Overview' ? (
            <Overview run={run} show={setModal} clusters={() => navigate('Clusters')} />
          ) : tab === 'Rules' ? null : (
            <Explorer
              key={run.date + tab}
              run={run}
              mode={tab === 'Messages' ? 'Messages' : 'Clusters'}
              cluster={cluster}
              openCluster={(name) => navigate('Messages', name)}
            />
          )
        ) : (
          busy && (
            <div aria-hidden className="grid gap-5 md:grid-cols-2">
              {[0, 1].map((i) => (
                <div key={i} className={`${panel} h-60 motion-safe:animate-pulse`} />
              ))}
            </div>
          )
        )}
        {run && <SemanticRules key={run.date} run={run} active={tab === 'Rules'} />}
      </main>
      {catalog && (modal === 'Import' || modal === 'Datasets') && (
        <ImportDialog
          catalog={catalog}
          limit={limit}
          setFolder={(folder) => {
            const next = { ...catalog.catalog };
            if (folder) next.local = folder;
            else delete next.local;
            setOverrides((current) => new Map([...current].filter(([key]) => typeof key === 'string')));
            if (batch?.jobs.some((j) => j.source.localFile)) setBatch(undefined);
            setCatalog({ ...catalog, catalog: next });
          }}
          current={failed?.source ?? source}
          mode={
            modal === 'Datasets'
              ? 'Datasets'
              : failed?.source.input.kind === 'upload' && failed.source.input.dli
                ? 'DLI'
                : failed?.source.input.kind === 'upload' && failed.source.input.text
                  ? 'Paste hex'
                  : 'Upload'
          }
          close={close}
          start={(s) => execute([{ source: s, config, limit }])}
        />
      )}
      {catalog && modal === 'Settings' && (
        <Settings
          config={config}
          defaults={catalog.defaults}
          close={close}
          save={(c) => {
            setConfig(c);
            close();
          }}
        />
      )}
      {run && modal === 'Export' && <ExportDialog run={run} close={close} />}
      {run &&
        modal &&
        modal !== 'Settings' &&
        modal !== 'Export' &&
        modal !== 'Import' &&
        modal !== 'Datasets' && (
          <Details
            run={run}
            detail={modal}
            close={close}
            show={setModal}
            messages={() => navigate('Messages')}
            clusters={() => navigate('Clusters')}
          />
        )}
    </>
  );
}

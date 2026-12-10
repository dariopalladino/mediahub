import { useEffect, useState, type ReactNode } from "react";
import { api, getJobToken, setJobToken, type KnowledgeDetail, type SemanticJob } from "../api";
import { useAsync } from "../useAsync";
import { ChartCard } from "../components/ChartCard";
import { StatCard } from "../components/StatCard";
import { IconChevronLeft, IconKey, IconKnowledge, IconPlay, IconSpinner } from "../icons";
import { formatDate, formatNumber } from "../format";

const PAGE_SIZE = 50;

/** Status chip for knowledge records and semantic runs (shared vocabulary). */
function StatusChip({ status }: { status: string }) {
  const map: Record<string, string> = {
    active: "bg-s6/10 text-s6",
    done: "bg-s6/10 text-s6",
    completed: "bg-s6/10 text-s6",
    running: "bg-s1/10 text-s1",
    pending: "bg-surface-2 text-muted",
    stale: "bg-s8/10 text-s8",
    failed: "bg-s8/10 text-s8",
    interrupted: "bg-s8/10 text-s8",
    cancelled: "bg-surface-2 text-muted",
  };
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${map[status] ?? "bg-surface-2 text-muted"}`}>
      {status === "running" && <IconSpinner width={12} height={12} />}
      {status}
    </span>
  );
}

function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full bg-surface-2 px-2 py-0.5 text-xs font-medium text-ink-2">
      {children}
    </span>
  );
}

function DetailField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium text-muted">{label}</dt>
      <dd className="mt-1 text-sm text-ink">{children}</dd>
    </div>
  );
}

/** Click-through detail for one knowledge record, with related records. */
function RecordDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const detail = useAsync(() => api.knowledgeRecord(id), [id]);
  const related = useAsync(() => api.knowledgeRelated(id), [id]);

  return (
    <div className="space-y-4">
      <button onClick={onBack} className="btn-ghost -ml-2 text-sm">
        <IconChevronLeft width={16} height={16} /> All records
      </button>

      <ChartCard title="Record" subtitle={id}>
        {detail.error ? (
          <p className="text-sm text-s8">{detail.error}</p>
        ) : !detail.data ? (
          <div className="h-32 animate-pulse rounded-lg bg-surface-2" />
        ) : (
          <RecordDetailBody record={detail.data} />
        )}
      </ChartCard>

      <ChartCard title="Related records" subtitle={`${related.data?.items.length ?? 0} linked via relationships`}>
        {related.error ? (
          <p className="text-sm text-s8">{related.error}</p>
        ) : !related.data || related.data.items.length === 0 ? (
          <p className="text-sm text-muted">No related records.</p>
        ) : (
          <ul className="divide-y divide-hairline/60">
            {related.data.items.map((r) => (
              <li key={r.knowledge_id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <div className="min-w-0">
                  <span className="font-medium text-ink">{r.title ?? r.knowledge_id}</span>
                  <div className="mt-0.5 flex items-center gap-2 text-xs text-muted">
                    <Chip>{r.type}</Chip>
                    <span className="tabular-nums">{Math.round(r.confidence * 100)}%</span>
                    {r.files.length > 0 && <span>{formatNumber(r.files.length)} file{r.files.length === 1 ? "" : "s"}</span>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </ChartCard>
    </div>
  );
}

function RecordDetailBody({ record }: { record: KnowledgeDetail }) {
  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-base font-semibold text-ink">{record.title ?? "(untitled)"}</h3>
        <StatusChip status={record.status} />
      </div>

      {record.summary && <p className="text-sm text-ink-2">{record.summary}</p>}
      {record.description && <p className="text-sm text-muted">{record.description}</p>}

      {record.topics.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {record.topics.map((t) => (
            <Chip key={t}>{t}</Chip>
          ))}
        </div>
      )}

      <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
        <DetailField label="Processed">{formatDate(record.processed_at)}</DetailField>
        {record.model_name && <DetailField label="Model">{record.model_name}</DetailField>}
        {record.entities.length > 0 && (
          <DetailField label="Entities">
            <div className="flex flex-wrap gap-1.5">
              {record.entities.map((e, i) => (
                <Chip key={`${e.name}-${i}`}>
                  {e.name ?? "?"}
                  {e.type ? ` · ${e.type}` : ""}
                </Chip>
              ))}
            </div>
          </DetailField>
        )}
        {record.dates.length > 0 && (
          <DetailField label="Dates">
            <div className="flex flex-wrap gap-1.5">
              {record.dates.map((d) => (
                <Chip key={d}>{d}</Chip>
              ))}
            </div>
          </DetailField>
        )}
        {record.locations.length > 0 && (
          <DetailField label="Locations">
            <div className="flex flex-wrap gap-1.5">
              {record.locations.map((l) => (
                <Chip key={l}>{l}</Chip>
              ))}
            </div>
          </DetailField>
        )}
      </dl>

      {record.files.length > 0 && (
        <div>
          <h4 className="text-xs font-medium text-muted">Files ({record.files.length})</h4>
          <ul className="mt-1.5 divide-y divide-hairline/60">
            {record.files.map((f) => (
              <li key={f.id} className="flex items-center justify-between gap-3 py-1.5 text-sm">
                <span className="min-w-0 truncate font-mono text-xs text-ink-2" title={f.path}>
                  {f.path}
                </span>
                <Chip>{f.extension ?? "?"}</Chip>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Scheduling panel: list semantic jobs, create one, run it. */
function SchedulingPanel({ onRefresh }: { onRefresh: () => void }) {
  const [token, setToken] = useState(getJobToken());
  const [showToken, setShowToken] = useState(false);

  const jobs = useAsync(() => api.semanticJobs(), []);

  const [name, setName] = useState("");
  const [cronExpr, setCronExpr] = useState("");
  const [useCron, setUseCron] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [runningJobId, setRunningJobId] = useState<number | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  // Poll while any run is in flight so job statuses (and the records a run
  // produces) update live. Refreshing jobs.data is what lets anyRunning recompute
  // and clear the interval once runs settle — without it, a run already in flight
  // on mount would keep anyRunning true forever and poll unboundedly.
  const anyRunning = (jobs.data?.items ?? []).some((j) => j.latest_run_status === "running" || j.latest_run_status === "pending");
  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(() => {
      jobs.refresh();
      onRefresh();
    }, 3000);
    return () => clearInterval(t);
  }, [anyRunning, onRefresh, jobs.refresh]);

  function saveToken() {
    setJobToken(token.trim());
  }

  async function createJob() {
    const trimmed = name.trim();
    if (!trimmed) return;
    setCreateError(null);
    setCreating(true);
    try {
      const cron = useCron ? cronExpr.trim() || null : null;
      await api.createSemanticJob({ name: trimmed, trigger: cron ? "cron" : "manual", cron_expr: cron });
      setName("");
      setCronExpr("");
      setUseCron(false);
      jobs.refresh();
      onRefresh();
    } catch (e) {
      setCreateError(e instanceof Error ? e.message : "Failed to create job");
    } finally {
      setCreating(false);
    }
  }

  async function runJob(jobId: number) {
    setRunError(null);
    setRunningJobId(jobId);
    try {
      await api.runSemanticJob(jobId);
      jobs.refresh();
      onRefresh();
    } catch (e) {
      setRunError(e instanceof Error ? e.message : "Failed to start run");
    } finally {
      setRunningJobId(null);
    }
  }

  return (
    <div className="space-y-4">
      {/* Token */}
      <ChartCard title="API token" subtitle="Required to create or run jobs. Stored only in this browser; the server gate is fail-closed.">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted">
              <IconKey width={16} height={16} />
            </span>
            <input
              type={showToken ? "text" : "password"}
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="MEDIAHUB_API_TOKEN"
              className="w-full rounded-lg border border-hairline bg-surface-2/40 py-2 pl-9 pr-16 text-sm text-ink outline-none focus:border-s1"
            />
            <button
              type="button"
              onClick={() => setShowToken((v) => !v)}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-2 py-0.5 text-xs font-medium text-muted hover:text-ink"
            >
              {showToken ? "Hide" : "Show"}
            </button>
          </div>
          <button onClick={saveToken} className="btn-primary">Save</button>
        </div>
      </ChartCard>

      {/* Create */}
      <ChartCard title="New job" subtitle="Create a named semantic processing job.">
        <div className="space-y-3">
          <label className="block text-xs font-medium text-muted">
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. weekly-docs"
              className="mt-1 w-full rounded-lg border border-hairline bg-surface-2/40 px-3 py-2 text-sm text-ink outline-none focus:border-s1"
            />
          </label>
          <label className="flex items-center gap-2 text-sm text-ink-2">
            <input type="checkbox" checked={useCron} onChange={(e) => setUseCron(e.target.checked)} className="accent-s1" />
            Schedule with cron
          </label>
          {useCron && (
            <label className="block text-xs font-medium text-muted">
              Cron expression
              <input
                value={cronExpr}
                onChange={(e) => setCronExpr(e.target.value)}
                placeholder="0 3 * * *"
                className="mt-1 w-full rounded-lg border border-hairline bg-surface-2/40 px-3 py-2 font-mono text-sm text-ink outline-none focus:border-s1"
              />
            </label>
          )}
          <button onClick={createJob} disabled={creating || !name.trim()} className="btn-primary w-full justify-center disabled:opacity-50">
            {creating ? <IconSpinner width={16} height={16} /> : <IconPlay width={16} height={16} />} Create job
          </button>
        </div>
      </ChartCard>

      {createError && <div className="rounded-xl border border-s8/30 bg-s8/5 p-4 text-sm text-s8">{createError}</div>}
      {runError && <div className="rounded-xl border border-s8/30 bg-s8/5 p-4 text-sm text-s8">{runError}</div>}

      {/* Jobs */}
      <ChartCard title="Jobs" subtitle={`${jobs.data?.items.length ?? 0} semantic jobs`}>
        {jobs.error ? (
          <p className="text-sm text-s8">{jobs.error}</p>
        ) : !jobs.data || jobs.data.items.length === 0 ? (
          <p className="text-sm text-muted">No semantic jobs yet. Create one above.</p>
        ) : (
          <ul className="divide-y divide-hairline/60">
            {jobs.data.items.map((j) => (
              <JobRow key={j.id} job={j} running={runningJobId === j.id} onRun={() => runJob(j.id)} />
            ))}
          </ul>
        )}
      </ChartCard>
    </div>
  );
}

function JobRow({ job, running, onRun }: { job: SemanticJob; running: boolean; onRun: () => void }) {
  const busy = job.latest_run_status === "running" || job.latest_run_status === "pending";
  return (
    <li className="flex items-center justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <div className="flex items-center gap-2 text-sm">
          <span className="font-medium text-ink">{job.name}</span>
          {job.trigger === "cron" && job.cron_expr && (
            <span className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-muted">{job.cron_expr}</span>
          )}
        </div>
        <div className="mt-0.5 text-xs text-muted">
          {job.provider} · {job.model_name || "default model"}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {job.latest_run_status ? <StatusChip status={job.latest_run_status} /> : <span className="text-xs text-muted">never run</span>}
        <button onClick={onRun} disabled={running || busy} className="btn-ghost px-2.5 py-1 text-xs disabled:opacity-50">
          {running || busy ? <IconSpinner width={14} height={14} /> : <IconPlay width={14} height={14} />} Run
        </button>
      </div>
    </li>
  );
}

export function Knowledge() {
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const stats = useAsync(() => api.knowledgeStats(), []);
  const records = useAsync(() => api.knowledge(PAGE_SIZE, 0), []);

  if (selectedId) {
    return <RecordDetail id={selectedId} onBack={() => setSelectedId(null)} />;
  }

  return (
    <div className="space-y-4">
      {/* Stats row */}
      {stats.data ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard label="Records" value={formatNumber(stats.data.records)} sub={`${formatNumber(stats.data.active_records)} active`} icon={<IconKnowledge />} accent="s1" />
          <StatCard label="Entities" value={formatNumber(stats.data.entities)} sub={`${formatNumber(stats.data.topics)} topics`} icon={<IconKnowledge />} accent="s3" />
          <StatCard label="Relationships" value={formatNumber(stats.data.relationships)} sub={`${formatNumber(stats.data.stale_records)} stale records`} icon={<IconKnowledge />} accent="s4" />
          <StatCard label="Stale" value={formatNumber(stats.data.stale_records)} sub="records to reprocess" icon={<IconKnowledge />} accent="s8" />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-24 animate-pulse rounded-xl border border-hairline bg-surface" />
          ))}
        </div>
      )}

      {/* Records */}
      <ChartCard title="Knowledge records" subtitle={`${records.data?.items.length ?? 0} most recent`}>
        {records.error ? (
          <p className="text-sm text-s8">{records.error}</p>
        ) : !records.data || records.data.items.length === 0 ? (
          <p className="text-sm text-muted">No knowledge records yet. Run a semantic job below to build the knowledge base.</p>
        ) : (
          <ul className="divide-y divide-hairline/60">
            {records.data.items.map((r) => (
              <li key={r.knowledge_id}>
                <button onClick={() => setSelectedId(r.knowledge_id)} className="group flex w-full items-center justify-between gap-3 py-2.5 text-left">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 text-sm">
                      <span className="truncate font-medium text-ink group-hover:text-s1">{r.title ?? r.knowledge_id}</span>
                      <StatusChip status={r.status} />
                    </div>
                    {r.summary && <p className="mt-0.5 truncate text-xs text-muted">{r.summary}</p>}
                    {r.topics.length > 0 && (
                      <div className="mt-1 flex flex-wrap gap-1">
                        {r.topics.slice(0, 4).map((t) => (
                          <Chip key={t}>{t}</Chip>
                        ))}
                      </div>
                    )}
                  </div>
                  <span className="shrink-0 text-xs tabular-nums text-muted">{formatDate(r.processed_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </ChartCard>

      {/* Scheduling */}
      <SchedulingPanel onRefresh={records.refresh} />
    </div>
  );
}

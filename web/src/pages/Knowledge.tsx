import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  api,
  getJobToken,
  type KnowledgeDetail,
  type SemanticJob,
  type SemanticJobRun,
} from "../api";
import { useAsync } from "../useAsync";
import { ChartCard } from "../components/ChartCard";
import { StatCard } from "../components/StatCard";
import {
  IconChevronLeft,
  IconChevronRight,
  IconKnowledge,
  IconPlay,
  IconSearch,
  IconSpinner,
} from "../icons";
import { formatDate, formatNumber } from "../format";

const PAGE_SIZE = 50;

function StatusChip({ status }: { status: string }) {
  const map: Record<string, string> = {
    active: "bg-s6/10 text-s6",
    done: "bg-s6/10 text-s6",
    completed: "bg-s6/10 text-s6",
    running: "bg-surface-tint text-brand",
    pending: "bg-surface-2 text-muted",
    stale: "bg-s4/15 text-s4",
    failed: "bg-brand text-white",
    interrupted: "bg-surface-tint text-brand",
    cancelled: "bg-surface-2 text-muted",
  };
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
        map[status] ?? "bg-surface-2 text-muted"
      }`}
    >
      {status === "running" && <IconSpinner width={12} height={12} />}
      {status}
    </span>
  );
}

function Chip({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full border border-hairline bg-page px-2.5 py-0.5 text-xs font-medium text-ink-2">
      {children}
    </span>
  );
}

function DetailField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wider text-muted">{label}</dt>
      <dd className="mt-1.5 text-sm text-ink">{children}</dd>
    </div>
  );
}

function RecordDetail({
  id,
  onBack,
  onSelectRecord,
}: {
  id: string;
  onBack: () => void;
  onSelectRecord: (id: string) => void;
}) {
  const detail = useAsync(() => api.knowledgeRecord(id), [id]);
  const related = useAsync(() => api.knowledgeRelated(id), [id]);

  return (
    <div className="space-y-5">
      <button type="button" onClick={onBack} className="btn-ghost">
        <IconChevronLeft width={16} height={16} /> Back to knowledge records
      </button>

      <ChartCard title="Knowledge Record" subtitle={id}>
        {detail.error ? (
          <p className="text-sm font-medium text-brand">{detail.error}</p>
        ) : !detail.data ? (
          <div className="h-36 animate-pulse rounded-xl bg-surface-2" />
        ) : (
          <RecordDetailBody record={detail.data} />
        )}
      </ChartCard>

      <ChartCard
        title="Related Records"
        subtitle={`${related.data?.items.length ?? 0} linked via knowledge graph`}
      >
        {related.error ? (
          <p className="text-sm font-medium text-brand">{related.error}</p>
        ) : !related.data || related.data.items.length === 0 ? (
          <p className="text-sm text-muted">No related records found.</p>
        ) : (
          <ul className="divide-y divide-hairline/70">
            {related.data.items.map((r) => (
              <li key={r.knowledge_id}>
                <button
                  type="button"
                  onClick={() => onSelectRecord(r.knowledge_id)}
                  className="group flex w-full items-center justify-between gap-3 py-3 text-left transition-colors hover:text-brand"
                >
                  <div className="min-w-0">
                    <span className="font-semibold text-ink group-hover:text-brand">
                      {r.title ?? r.knowledge_id}
                    </span>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                      <Chip>{r.type}</Chip>
                      <span className="font-semibold tabular-nums text-ink-2">
                        {Math.round(r.confidence * 100)}% confidence
                      </span>
                      {r.files.length > 0 && (
                        <span>
                          {formatNumber(r.files.length)} file{r.files.length === 1 ? "" : "s"}
                        </span>
                      )}
                    </div>
                  </div>
                  <IconChevronRight width={16} height={16} className="shrink-0 text-muted group-hover:text-brand" />
                </button>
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
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h3 className="text-lg font-bold tracking-tight text-ink">
          {record.title ?? "(untitled)"}
        </h3>
        <StatusChip status={record.status} />
      </div>

      {record.summary && <p className="text-sm leading-relaxed text-ink-2">{record.summary}</p>}
      {record.description && (
        <p className="rounded-xl border border-hairline bg-page p-3.5 text-sm leading-relaxed text-muted">
          {record.description}
        </p>
      )}

      {record.topics.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {record.topics.map((t) => (
            <span
              key={t}
              className="rounded-full bg-surface-tint px-2.5 py-0.5 text-xs font-semibold text-brand"
            >
              {t}
            </span>
          ))}
        </div>
      )}

      <dl className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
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
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted">
            Source Files ({record.files.length})
          </h4>
          <ul className="mt-2 divide-y divide-hairline/70 rounded-xl border border-hairline bg-page px-3.5">
            {record.files.map((f) => (
              <li key={f.id} className="flex items-center justify-between gap-3 py-2 text-sm">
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

function SchedulingPanel({ onRefresh }: { onRefresh: () => void }) {
  const jobs = useAsync(() => api.semanticJobs(), []);
  const hasToken = Boolean(getJobToken());

  const [name, setName] = useState("");
  const [cronExpr, setCronExpr] = useState("");
  const [useCron, setUseCron] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [runningJobId, setRunningJobId] = useState<number | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [expandedJobId, setExpandedJobId] = useState<number | null>(null);

  const anyRunning = (jobs.data?.items ?? []).some(
    (j) => j.latest_run_status === "running" || j.latest_run_status === "pending"
  );

  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(() => {
      jobs.refresh();
      onRefresh();
    }, 3000);
    return () => clearInterval(t);
  }, [anyRunning, onRefresh, jobs.refresh]);

  async function createJob() {
    const trimmed = name.trim();
    if (!trimmed) return;
    setCreateError(null);
    setCreating(true);
    try {
      const cron = useCron ? cronExpr.trim() || null : null;
      await api.createSemanticJob({
        name: trimmed,
        trigger: cron ? "cron" : "manual",
        cron_expr: cron,
      });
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
      {!hasToken && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-hairline bg-surface p-4 text-sm">
          <span className="text-ink-2">
            Creating or running semantic jobs requires an API token.
          </span>
          <Link to="/operations" className="btn-secondary">
            Configure token →
          </Link>
        </div>
      )}

      <ChartCard title="New Semantic Job" subtitle="Create a named semantic analysis job.">
        <div className="space-y-3.5">
          <label className="block text-xs font-semibold text-ink-2">
            Job name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. weekly-docs"
              className="input-field mt-1.5"
            />
          </label>
          <label className="flex cursor-pointer items-center gap-2.5 text-sm text-ink-2">
            <input
              type="checkbox"
              checked={useCron}
              onChange={(e) => setUseCron(e.target.checked)}
              className="h-4 w-4 rounded border-hairline accent-brand"
            />
            Schedule with cron expression
          </label>
          {useCron && (
            <label className="block text-xs font-semibold text-ink-2">
              Cron expression
              <input
                value={cronExpr}
                onChange={(e) => setCronExpr(e.target.value)}
                placeholder="0 3 * * *"
                className="input-field mt-1.5 font-mono"
              />
            </label>
          )}
          <button
            type="button"
            onClick={createJob}
            disabled={creating || !name.trim()}
            className="btn-primary w-full sm:w-auto"
          >
            {creating ? <IconSpinner width={16} height={16} /> : <IconPlay width={16} height={16} />}
            Create semantic job
          </button>
        </div>
      </ChartCard>

      {createError && (
        <div className="rounded-2xl border border-brand/30 bg-surface-tint p-4 text-sm font-medium text-brand">
          {createError}
        </div>
      )}
      {runError && (
        <div className="rounded-2xl border border-brand/30 bg-surface-tint p-4 text-sm font-medium text-brand">
          {runError}
        </div>
      )}

      <ChartCard title="Configured Jobs" subtitle={`${jobs.data?.items.length ?? 0} semantic jobs`}>
        {jobs.error ? (
          <p className="text-sm text-brand">{jobs.error}</p>
        ) : !jobs.data || jobs.data.items.length === 0 ? (
          <p className="text-sm text-muted">No semantic jobs yet. Create one above.</p>
        ) : (
          <ul className="divide-y divide-hairline/70">
            {jobs.data.items.map((j) => (
              <JobRow
                key={j.id}
                job={j}
                running={runningJobId === j.id}
                expanded={expandedJobId === j.id}
                onToggleExpand={() =>
                  setExpandedJobId((cur) => (cur === j.id ? null : j.id))
                }
                onRun={() => runJob(j.id)}
              />
            ))}
          </ul>
        )}
      </ChartCard>
    </div>
  );
}

function JobRow({
  job,
  running,
  expanded,
  onToggleExpand,
  onRun,
}: {
  job: SemanticJob;
  running: boolean;
  expanded: boolean;
  onToggleExpand: () => void;
  onRun: () => void;
}) {
  const busy = job.latest_run_status === "running" || job.latest_run_status === "pending";
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-sm">
            <span className="font-semibold text-ink">{job.name}</span>
            {job.trigger === "cron" && job.cron_expr && (
              <span className="rounded-md border border-hairline bg-page px-1.5 py-0.5 font-mono text-[11px] text-muted">
                {job.cron_expr}
              </span>
            )}
          </div>
          <div className="mt-0.5 text-xs text-muted">
            {job.provider} · {job.model_name || "default model"}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {job.latest_run_status ? (
            <StatusChip status={job.latest_run_status} />
          ) : (
            <span className="text-xs text-muted">never run</span>
          )}
          <button type="button" onClick={onToggleExpand} className="btn-ghost px-2.5 py-1 text-xs">
            {expanded ? "Hide runs" : "Runs"}
          </button>
          <button
            type="button"
            onClick={onRun}
            disabled={running || busy}
            className="btn-secondary px-2.5 py-1 text-xs"
          >
            {running || busy ? (
              <IconSpinner width={14} height={14} />
            ) : (
              <IconPlay width={14} height={14} />
            )}
            Run
          </button>
        </div>
      </div>

      {expanded && <JobRunsList jobId={job.id} />}
    </li>
  );
}

function JobRunsList({ jobId }: { jobId: number }) {
  const runs = useAsync<{ items: SemanticJobRun[] }>(() => api.semanticJobRuns(jobId), [jobId]);

  if (runs.loading) {
    return <p className="mt-2.5 text-xs text-muted">Loading run history…</p>;
  }
  if (runs.error) {
    return <p className="mt-2.5 text-xs text-brand">{runs.error}</p>;
  }
  if (!runs.data || runs.data.items.length === 0) {
    return <p className="mt-2.5 text-xs text-muted">No runs recorded for this job.</p>;
  }

  return (
    <ul className="mt-3 space-y-1.5 rounded-xl border border-hairline bg-page p-3">
      {runs.data.items.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2">
            <StatusChip status={r.status} />
            <span className="tabular-nums text-ink-2">
              {r.files_done}/{r.files_total} files
            </span>
          </div>
          <span className="tabular-nums text-muted">{formatDate(r.started_at)}</span>
        </li>
      ))}
    </ul>
  );
}

export function Knowledge() {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tab, setTab] = useState<"records" | "jobs">("records");
  const [filterText, setFilterText] = useState("");

  const stats = useAsync(() => api.knowledgeStats(), []);
  const records = useAsync(() => api.knowledge(PAGE_SIZE, 0), []);

  const filteredRecords = useMemo(() => {
    const list = records.data?.items ?? [];
    const term = filterText.trim().toLowerCase();
    if (!term) return list;
    return list.filter(
      (r) =>
        (r.title ?? "").toLowerCase().includes(term) ||
        (r.summary ?? "").toLowerCase().includes(term) ||
        r.topics.some((t) => t.toLowerCase().includes(term))
    );
  }, [records.data, filterText]);

  if (selectedId) {
    return (
      <RecordDetail
        id={selectedId}
        onBack={() => setSelectedId(null)}
        onSelectRecord={setSelectedId}
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-bold tracking-tight text-ink">Knowledge Base</h2>
          <p className="text-sm text-muted">
            AI-extracted summaries, entities, and semantic relationships from your media.
          </p>
        </div>

        <div
          role="tablist"
          aria-label="Knowledge sections"
          className="inline-flex self-start rounded-xl border border-hairline bg-surface p-1 shadow-sm"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === "records"}
            onClick={() => setTab("records")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              tab === "records" ? "bg-brand text-white" : "text-ink-2 hover:text-ink"
            }`}
          >
            Records
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "jobs"}
            onClick={() => setTab("jobs")}
            className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              tab === "jobs" ? "bg-brand text-white" : "text-ink-2 hover:text-ink"
            }`}
          >
            Semantic Jobs
          </button>
        </div>
      </div>

      {/* Stats */}
      {stats.data ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            label="Records"
            value={formatNumber(stats.data.records)}
            sub={`${formatNumber(stats.data.active_records)} active`}
            icon={<IconKnowledge width={20} height={20} />}
            tone="brand"
          />
          <StatCard
            label="Entities"
            value={formatNumber(stats.data.entities)}
            sub={`${formatNumber(stats.data.topics)} topics`}
            icon={<IconKnowledge width={20} height={20} />}
            tone="neutral"
          />
          <StatCard
            label="Relationships"
            value={formatNumber(stats.data.relationships)}
            sub="Graph connections"
            icon={<IconKnowledge width={20} height={20} />}
            tone="neutral"
          />
          <StatCard
            label="Stale"
            value={formatNumber(stats.data.stale_records)}
            sub="Records needing refresh"
            icon={<IconKnowledge width={20} height={20} />}
            tone={stats.data.stale_records > 0 ? "critical" : "good"}
          />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="card h-[112px] animate-pulse" />
          ))}
        </div>
      )}

      {tab === "records" ? (
        <ChartCard
          title="Knowledge Records"
          subtitle={`${filteredRecords.length} of ${records.data?.items.length ?? 0} loaded`}
          action={
            <div className="relative w-full sm:w-64">
              <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted">
                <IconSearch width={14} height={14} />
              </span>
              <input
                type="search"
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter by title or topic…"
                aria-label="Filter knowledge records"
                className="w-full rounded-xl border border-hairline bg-page py-1.5 pl-8 pr-3 text-xs text-ink placeholder:text-muted focus:border-brand focus:bg-surface focus:outline-none"
              />
            </div>
          }
        >
          {records.error ? (
            <p className="text-sm text-brand">{records.error}</p>
          ) : !records.data || records.data.items.length === 0 ? (
            <p className="text-sm text-muted">
              No knowledge records yet. Switch to Semantic Jobs to run analysis.
            </p>
          ) : filteredRecords.length === 0 ? (
            <p className="text-sm text-muted">No records match "{filterText}".</p>
          ) : (
            <ul className="divide-y divide-hairline/70">
              {filteredRecords.map((r) => (
                <li key={r.knowledge_id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(r.knowledge_id)}
                    className="group flex w-full items-center justify-between gap-3 py-3 text-left"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 text-sm">
                        <span className="truncate font-semibold text-ink group-hover:text-brand">
                          {r.title ?? r.knowledge_id}
                        </span>
                        <StatusChip status={r.status} />
                      </div>
                      {r.summary && (
                        <p className="mt-0.5 truncate text-xs text-muted">{r.summary}</p>
                      )}
                      {r.topics.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap gap-1">
                          {r.topics.slice(0, 4).map((t) => (
                            <Chip key={t}>{t}</Chip>
                          ))}
                        </div>
                      )}
                    </div>
                    <span className="shrink-0 text-xs tabular-nums text-muted">
                      {formatDate(r.processed_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </ChartCard>
      ) : (
        <SchedulingPanel onRefresh={records.refresh} />
      )}
    </div>
  );
}

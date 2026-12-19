import { useEffect, useState } from "react";
import { api, getJobToken, setJobToken, type Job } from "../api";
import { useAsync } from "../useAsync";
import { useJobPolling } from "../useJobPolling";
import { ChartCard } from "../components/ChartCard";
import {
  IconCheck,
  IconDedupe,
  IconKey,
  IconLock,
  IconPlay,
  IconScan,
  IconSpinner,
  IconUnlock,
} from "../icons";

type Kind = "scan" | "dedupe";

function StatusBadge({ status }: { status: Job["status"] }) {
  const map: Record<Job["status"], string> = {
    pending: "bg-surface-2 text-muted",
    running: "bg-surface-tint text-brand",
    completed: "bg-s6/10 text-s6",
    failed: "bg-brand text-white",
  };
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${map[status]}`}
    >
      {status === "running" && <IconSpinner width={12} height={12} />}
      {status}
    </span>
  );
}

function ResultSummary({ job }: { job: Job }) {
  const r = job.result;
  if (!r) return null;
  let rows: [string, unknown][] = [];
  if (job.kind === "scan") {
    rows = [
      ["Files scanned", r.files_scanned],
      ["Files updated", r.files_updated],
      ["Errors", r.errors],
    ];
  } else {
    rows = [
      ["Duplicate groups", r.duplicate_groups],
      ["Files in duplicates", r.files_in_duplicates],
    ];
  }
  if (r.dry_run) rows.push(["Mode", "Dry run (no writes)"]);

  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div
          key={k}
          className="flex items-center justify-between gap-2 border-b border-hairline/70 pb-1.5"
        >
          <dt className="text-muted">{k}</dt>
          <dd className="font-semibold tabular-nums text-ink">{String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Operations() {
  const [token, setToken] = useState(getJobToken());
  const [savedToken, setSavedToken] = useState(getJobToken());
  const [showToken, setShowToken] = useState(false);
  const [justSaved, setJustSaved] = useState(false);

  const [scanTarget, setScanTarget] = useState("");
  const [scanDryRun, setScanDryRun] = useState(false);
  const [dedupeDryRun, setDedupeDryRun] = useState(false);

  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const activeJob = useJobPolling(activeJobId);
  const recent = useAsync(() => api.jobs(10), []);

  useEffect(() => {
    if (activeJob && (activeJob.status === "completed" || activeJob.status === "failed")) {
      recent.refresh();
    }
  }, [activeJob?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  function saveToken() {
    const trimmed = token.trim();
    setJobToken(trimmed);
    setSavedToken(trimmed);
    setJustSaved(true);
    setTimeout(() => setJustSaved(false), 1800);
  }

  async function start(kind: Kind, target: string, dryRun: boolean) {
    setStartError(null);
    setStarting(true);
    try {
      const res = await api.startJob(kind, {
        target: target.trim() || undefined,
        dry_run: dryRun,
      });
      setActiveJobId(res.id);
    } catch (e) {
      setStartError(e instanceof Error ? e.message : "Failed to start job");
    } finally {
      setStarting(false);
    }
  }

  const busy = starting || activeJob?.status === "running" || activeJob?.status === "pending";
  const isUnlocked = Boolean(savedToken);

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-bold tracking-tight text-ink">Operations</h2>
        <p className="text-sm text-muted">
          Trigger index scans, run duplicate detection, and monitor live job progress.
        </p>
      </div>

      {/* API Token */}
      <ChartCard
        title="API Authentication"
        subtitle="Mutating operations require MEDIAHUB_API_TOKEN. Stored only in this browser."
        action={
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${
              isUnlocked ? "bg-s6/10 text-s6" : "bg-surface-2 text-muted"
            }`}
          >
            {isUnlocked ? <IconUnlock width={13} height={13} /> : <IconLock width={13} height={13} />}
            {isUnlocked ? "Token configured" : "Read-only"}
          </span>
        }
      >
        <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted">
              <IconKey width={16} height={16} />
            </span>
            <input
              type={showToken ? "text" : "password"}
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Enter MEDIAHUB_API_TOKEN…"
              aria-label="API bearer token"
              className="input-field pl-10 pr-16"
            />
            <button
              type="button"
              onClick={() => setShowToken((v) => !v)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg px-2 py-1 text-xs font-semibold text-muted hover:bg-surface-2 hover:text-ink"
            >
              {showToken ? "Hide" : "Show"}
            </button>
          </div>
          <button type="button" onClick={saveToken} className="btn-primary shrink-0">
            {justSaved ? (
              <>
                <IconCheck width={16} height={16} /> Saved
              </>
            ) : (
              "Save token"
            )}
          </button>
        </div>
      </ChartCard>

      {/* Action cards */}
      <div className="grid gap-4 lg:grid-cols-2">
        <ChartCard
          title="Scan Media"
          subtitle="Index new or modified files from your configured local or SMB source."
          action={
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-surface-tint text-brand">
              <IconScan width={18} height={18} />
            </span>
          }
        >
          <div className="space-y-4">
            <label className="block text-xs font-semibold text-ink-2">
              Target path override (optional)
              <input
                value={scanTarget}
                onChange={(e) => setScanTarget(e.target.value)}
                placeholder="Leave blank to use configured source"
                className="input-field mt-1.5"
              />
            </label>
            <label className="flex cursor-pointer items-center gap-2.5 text-sm text-ink-2">
              <input
                type="checkbox"
                checked={scanDryRun}
                onChange={(e) => setScanDryRun(e.target.checked)}
                className="h-4 w-4 rounded border-hairline accent-brand"
              />
              Dry run (preview changes without writing to the index)
            </label>
            <button
              type="button"
              onClick={() => start("scan", scanTarget, scanDryRun)}
              disabled={busy}
              className="btn-primary w-full"
            >
              <IconPlay width={16} height={16} /> Run scan
            </button>
          </div>
        </ChartCard>

        <ChartCard
          title="Detect Duplicates"
          subtitle="Compare file sizes, partial hashes, and full SHA-256 checksums."
          action={
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-surface-tint text-brand">
              <IconDedupe width={18} height={18} />
            </span>
          }
        >
          <div className="flex h-full flex-col justify-between space-y-4">
            <div className="space-y-3">
              <p className="text-xs leading-relaxed text-muted">
                Deduplication never deletes files automatically. It marks duplicate copies in the
                index so you can review and remove them safely.
              </p>
              <label className="flex cursor-pointer items-center gap-2.5 text-sm text-ink-2">
                <input
                  type="checkbox"
                  checked={dedupeDryRun}
                  onChange={(e) => setDedupeDryRun(e.target.checked)}
                  className="h-4 w-4 rounded border-hairline accent-brand"
                />
                Dry run (report groups without updating flags)
              </label>
            </div>
            <button
              type="button"
              onClick={() => start("dedupe", "", dedupeDryRun)}
              disabled={busy}
              className="btn-primary w-full"
            >
              <IconDedupe width={16} height={16} /> Run dedupe
            </button>
          </div>
        </ChartCard>
      </div>

      {startError && (
        <div
          role="alert"
          className="rounded-2xl border border-brand/30 bg-surface-tint p-4 text-sm font-medium text-brand"
        >
          {startError}
        </div>
      )}

      {/* Live job progress */}
      <ChartCard
        title="Current Job"
        subtitle={activeJob ? `Job #${activeJob.id.slice(0, 8)}` : "No active job"}
      >
        {!activeJob ? (
          <p className="text-sm text-muted">
            Start a scan or duplicate check above to watch live progress here.
          </p>
        ) : (
          <div className="space-y-3.5">
            <div className="flex items-center justify-between">
              <span className="text-sm font-bold capitalize text-ink">{activeJob.kind}</span>
              <StatusBadge status={activeJob.status} />
            </div>

            {(activeJob.status === "running" || activeJob.status === "pending") && (
              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs text-muted">
                  <span className="font-medium capitalize">{activeJob.stage || "starting…"}</span>
                  <span className="font-semibold tabular-nums text-ink">
                    {activeJob.files_processed.toLocaleString()} processed
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
                  <div className="animate-indeterminate h-full w-1/3 rounded-full bg-brand" />
                </div>
                {activeJob.current && (
                  <p className="truncate font-mono text-xs text-muted" title={activeJob.current}>
                    {activeJob.current}
                  </p>
                )}
              </div>
            )}

            {activeJob.status === "completed" && <ResultSummary job={activeJob} />}
            {activeJob.status === "failed" && (
              <div className="rounded-xl border border-brand/30 bg-surface-tint p-3.5 text-sm font-medium text-brand">
                {activeJob.error ?? "Unknown error"}
              </div>
            )}
          </div>
        )}
      </ChartCard>

      {/* Recent jobs */}
      <ChartCard
        title="Recent Jobs"
        subtitle={`${recent.data?.items.length ?? 0} most recent executions`}
      >
        {recent.error ? (
          <p className="text-sm text-brand">{recent.error}</p>
        ) : !recent.data || recent.data.items.length === 0 ? (
          <p className="text-sm text-muted">No jobs recorded yet.</p>
        ) : (
          <ul className="divide-y divide-hairline/70">
            {recent.data.items.map((j) => (
              <li key={j.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                <div className="min-w-0">
                  <span className="font-semibold capitalize text-ink">{j.kind}</span>
                  <span className="ml-2 font-mono text-xs text-muted">#{j.id.slice(0, 8)}</span>
                  {j.status === "running" && j.current && (
                    <p className="mt-0.5 truncate font-mono text-xs text-muted">{j.current}</p>
                  )}
                </div>
                <StatusBadge status={j.status} />
              </li>
            ))}
          </ul>
        )}
      </ChartCard>
    </div>
  );
}

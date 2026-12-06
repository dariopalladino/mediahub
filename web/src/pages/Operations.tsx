import { useEffect, useState } from "react";
import { api, getJobToken, setJobToken, type Job } from "../api";
import { useAsync } from "../useAsync";
import { useJobPolling } from "../useJobPolling";
import { ChartCard } from "../components/ChartCard";
import { IconDedupe, IconKey, IconPlay, IconSpinner } from "../icons";

type Kind = "scan" | "dedupe";

function StatusBadge({ status }: { status: Job["status"] }) {
  const map: Record<Job["status"], string> = {
    pending: "bg-surface-2 text-muted",
    running: "bg-s1/10 text-s1",
    completed: "bg-s6/10 text-s6",
    failed: "bg-s8/10 text-s8",
  };
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${map[status]}`}>
      {status === "running" && <IconSpinner width={12} height={12} />}
      {status}
    </span>
  );
}

/** Final numbers for a completed job, keyed by kind. */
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
  if (r.dry_run) rows.push(["Mode", "dry run"]);
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k} className="flex items-center justify-between gap-2 border-b border-hairline/60 pb-1">
          <dt className="text-muted">{k}</dt>
          <dd className="font-medium tabular-nums text-ink">{String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Operations() {
  const [token, setToken] = useState(getJobToken());
  const [showToken, setShowToken] = useState(false);

  const [scanTarget, setScanTarget] = useState("");
  const [scanDryRun, setScanDryRun] = useState(false);
  const [dedupeDryRun, setDedupeDryRun] = useState(false);

  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const activeJob = useJobPolling(activeJobId);
  const recent = useAsync(() => api.jobs(10), []);

  // Refresh the history list once the active job settles.
  useEffect(() => {
    if (activeJob && (activeJob.status === "completed" || activeJob.status === "failed")) {
      recent.refresh();
    }
  }, [activeJob?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  function saveToken() {
    setJobToken(token.trim());
  }

  async function start(kind: Kind, target: string, dryRun: boolean) {
    setStartError(null);
    setStarting(true);
    try {
      const res = await api.startJob(kind, { target: target.trim() || undefined, dry_run: dryRun });
      setActiveJobId(res.id);
    } catch (e) {
      setStartError(e instanceof Error ? e.message : "Failed to start job");
    } finally {
      setStarting(false);
    }
  }

  const busy = starting || activeJob?.status === "running" || activeJob?.status === "pending";

  return (
    <div className="space-y-4">
      {/* Token */}
      <ChartCard title="API token" subtitle="Required to start jobs. Stored only in this browser; the server gate is fail-closed.">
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

      {/* Triggers */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* Scan */}
        <ChartCard title="Scan" subtitle="Index files from the configured source (local or SMB).">
          <div className="space-y-3">
            <label className="block text-xs font-medium text-muted">
              Target path (optional)
              <input
                value={scanTarget}
                onChange={(e) => setScanTarget(e.target.value)}
                placeholder="Default: configured source"
                className="mt-1 w-full rounded-lg border border-hairline bg-surface-2/40 px-3 py-2 text-sm text-ink outline-none focus:border-s1"
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-ink-2">
              <input type="checkbox" checked={scanDryRun} onChange={(e) => setScanDryRun(e.target.checked)} className="accent-s1" />
              Dry run (no writes)
            </label>
            <button onClick={() => start("scan", scanTarget, scanDryRun)} disabled={busy} className="btn-primary w-full justify-center disabled:opacity-50">
              <IconPlay width={16} height={16} /> Run scan
            </button>
          </div>
        </ChartCard>

        {/* Dedupe */}
        <ChartCard title="Dedupe" subtitle="Find duplicates by size, partial hash, then full SHA-256.">
          <div className="space-y-3">
            <label className="flex items-center gap-2 text-sm text-ink-2">
              <input type="checkbox" checked={dedupeDryRun} onChange={(e) => setDedupeDryRun(e.target.checked)} className="accent-s1" />
              Dry run (report only, no flags)
            </label>
            <button onClick={() => start("dedupe", "", dedupeDryRun)} disabled={busy} className="btn-primary w-full justify-center disabled:opacity-50">
              <IconDedupe width={16} height={16} /> Run dedupe
            </button>
          </div>
        </ChartCard>
      </div>

      {startError && <div className="rounded-xl border border-s8/30 bg-s8/5 p-4 text-sm text-s8">{startError}</div>}

      {/* Live job */}
      <ChartCard title="Current job" subtitle={activeJob ? `#${activeJob.id.slice(0, 8)}` : "No job started yet"}>
        {!activeJob ? (
          <p className="text-sm text-muted">Start a scan or dedupe above to see live progress here.</p>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium capitalize text-ink">{activeJob.kind}</span>
              <StatusBadge status={activeJob.status} />
            </div>

            {(activeJob.status === "running" || activeJob.status === "pending") && (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs text-muted">
                  <span>{activeJob.stage || "starting…"}</span>
                  <span className="tabular-nums">{activeJob.files_processed.toLocaleString()} processed</span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
                  <div className="animate-indeterminate h-full w-1/3 rounded-full bg-s1" />
                </div>
                {activeJob.current && (
                  <p className="truncate text-xs text-muted" title={activeJob.current}>
                    {activeJob.current}
                  </p>
                )}
              </div>
            )}

            {activeJob.status === "completed" && <ResultSummary job={activeJob} />}
            {activeJob.status === "failed" && (
              <div className="rounded-lg border border-s8/30 bg-s8/5 p-3 text-sm text-s8">{activeJob.error ?? "Unknown error"}</div>
            )}
          </div>
        )}
      </ChartCard>

      {/* Recent jobs */}
      <ChartCard title="Recent jobs" subtitle={`${recent.data?.items.length ?? 0} most recent`}>
        {recent.error ? (
          <p className="text-sm text-s8">{recent.error}</p>
        ) : !recent.data || recent.data.items.length === 0 ? (
          <p className="text-sm text-muted">No jobs yet.</p>
        ) : (
          <ul className="divide-y divide-hairline/60">
            {recent.data.items.map((j) => (
              <li key={j.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                <div className="min-w-0">
                  <span className="font-medium capitalize text-ink">{j.kind}</span>
                  <span className="ml-2 text-xs text-muted">#{j.id.slice(0, 8)}</span>
                  {j.status === "running" && j.current && <p className="truncate text-xs text-muted">{j.current}</p>}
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

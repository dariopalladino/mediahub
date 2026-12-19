import { api, type ActivityItem } from "../api";
import { useAsync } from "../useAsync";
import { ActivityFeed } from "../components/ActivityFeed";
import { ChartCard } from "../components/ChartCard";
import { ScanTrendChart } from "../components/ScanTrendChart";
import { IconRefresh } from "../icons";

export function Activity() {
  const activity = useAsync<{ items: ActivityItem[] }>(() => api.activity(50), []);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-bold tracking-tight text-ink">Scan Activity</h2>
          <p className="text-sm text-muted">
            Timeline and throughput of recent indexing runs.
          </p>
        </div>
        <button type="button" onClick={activity.refresh} className="btn-ghost self-start">
          <IconRefresh width={16} height={16} /> Refresh
        </button>
      </div>

      {activity.error ? (
        <div className="flex items-center justify-between gap-3 rounded-2xl border border-brand/30 bg-surface-tint p-4">
          <span className="text-sm font-medium text-brand">{activity.error}</span>
          <button type="button" onClick={activity.refresh} className="btn-ghost">
            <IconRefresh width={16} height={16} /> Retry
          </button>
        </div>
      ) : (
        <>
          <ChartCard
            title="Files scanned per run"
            subtitle="Chronological trend (oldest to newest)"
          >
            {activity.data ? (
              <ScanTrendChart items={activity.data.items} />
            ) : (
              <div className="h-56 animate-pulse rounded-xl bg-surface-2" />
            )}
          </ChartCard>

          <ChartCard
            title="Scan history"
            subtitle={`${activity.data?.items.length ?? 0} recent runs`}
          >
            {activity.data ? (
              <ActivityFeed items={activity.data.items} />
            ) : (
              <div className="h-64 animate-pulse rounded-xl bg-surface-2" />
            )}
          </ChartCard>
        </>
      )}
    </div>
  );
}

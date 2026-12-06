import { api, type ActivityItem } from "../api";
import { useAsync } from "../useAsync";
import { ActivityFeed } from "../components/ActivityFeed";
import { ChartCard } from "../components/ChartCard";
import { ScanTrendChart } from "../components/ScanTrendChart";
import { IconRefresh } from "../icons";

export function Activity() {
  const activity = useAsync<{ items: ActivityItem[] }>(() => api.activity(50), []);

  return (
    <div className="space-y-4">
      {activity.error ? (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-s8/30 bg-s8/5 p-4">
          <span className="text-sm text-s8">{activity.error}</span>
          <button onClick={activity.refresh} className="btn-ghost">
            <IconRefresh width={16} height={16} /> Retry
          </button>
        </div>
      ) : (
        <>
          <ChartCard title="Files scanned per run" subtitle="Most recent runs, oldest to newest">
            {activity.data ? <ScanTrendChart items={activity.data.items} /> : <div className="h-60 animate-pulse rounded-lg bg-surface-2" />}
          </ChartCard>

          <ChartCard title="Scan history" subtitle={`${activity.data?.items.length ?? 0} runs`}>
            {activity.data ? <ActivityFeed items={activity.data.items} /> : <div className="h-64 animate-pulse rounded-lg bg-surface-2" />}
          </ChartCard>
        </>
      )}
    </div>
  );
}

import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type ActivityItem, type FileRecord, type Stats } from "../api";
import { useAsync } from "../useAsync";
import { formatBytes, formatNumber } from "../format";
import { StatCard } from "../components/StatCard";
import { ChartCard } from "../components/ChartCard";
import { ExtensionChart } from "../components/ExtensionChart";
import { StorageMeter } from "../components/StorageMeter";
import { ScanTrendChart } from "../components/ScanTrendChart";
import { ActivityFeed } from "../components/ActivityFeed";
import { FileTable } from "../components/FileTable";
import { PreviewModal } from "../components/PreviewModal";
import { IconActivity, IconCloud, IconFiles, IconRefresh } from "../icons";

export function Dashboard() {
  const stats = useAsync<Stats>(() => api.stats(), []);
  const activity = useAsync<{ items: ActivityItem[] }>(() => api.activity(12), []);
  const [preview, setPreview] = useState<FileRecord | null>(null);

  return (
    <div className="space-y-6">
      {/* KPI row */}
      {stats.loading ? (
        <KpiSkeleton />
      ) : stats.error ? (
        <ErrorBanner message={stats.error} onRetry={stats.refresh} />
      ) : stats.data ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            label="Total files"
            value={formatNumber(stats.data.total_files)}
            sub={`${stats.data.by_extension ? Object.keys(stats.data.by_extension).length : 0} file types`}
            icon={<IconFiles />}
            accent="s1"
          />
          <StatCard
            label="Total size"
            value={formatBytes(stats.data.total_size_bytes)}
            sub="across all indexed files"
            icon={<IconCloud />}
            accent="s3"
          />
          <StatCard
            label="Duplicates"
            value={formatNumber(stats.data.duplicate_files)}
            sub={`${formatBytes(stats.data.duplicate_size_bytes)} recoverable`}
            icon={<IconFiles />}
            accent="s8"
          />
          <StatCard
            label="Scan runs"
            value={formatNumber(activity.data?.items.length ?? 0)}
            sub="recent activity"
            icon={<IconActivity />}
            accent="s4"
          />
        </div>
      ) : null}

      {/* Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <ChartCard title="Files by extension" subtitle="Most common types in the index" className="lg:col-span-2">
          {stats.data ? <ExtensionChart byExtension={stats.data.by_extension} /> : <div className="h-52 animate-pulse rounded-lg bg-surface-2" />}
        </ChartCard>

        <div className="space-y-4">
          <ChartCard title="Storage" subtitle="Unique vs duplicated bytes">
            {stats.data ? (
              <StorageMeter totalSize={stats.data.total_size_bytes} duplicateSize={stats.data.duplicate_size_bytes} />
            ) : (
              <div className="h-24 animate-pulse rounded-lg bg-surface-2" />
            )}
          </ChartCard>

          <ChartCard title="Scan activity" subtitle="Files scanned per run">
            {activity.data ? <ScanTrendChart items={activity.data.items} /> : <div className="h-40 animate-pulse rounded-lg bg-surface-2" />}
          </ChartCard>
        </div>
      </div>

      {/* Files + activity */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-ink">Recently indexed files</h2>
            <Link to="/files" className="text-xs font-medium text-s1 hover:underline">
              View all →
            </Link>
          </div>
          <FileTable onPreview={setPreview} />
        </div>

        <ChartCard title="Activity" subtitle="Latest scan runs">
          {activity.data ? (
            <div className="max-h-[420px] overflow-y-auto pr-1">
              <ActivityFeed items={activity.data.items} />
            </div>
          ) : (
            <div className="h-64 animate-pulse rounded-lg bg-surface-2" />
          )}
        </ChartCard>
      </div>

      <PreviewModal file={preview} onClose={() => setPreview(null)} />
    </div>
  );
}

function KpiSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="h-[104px] animate-pulse rounded-xl border border-hairline bg-surface" />
      ))}
    </div>
  );
}

function ErrorBanner({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-s8/30 bg-s8/5 p-4">
      <span className="text-sm text-s8">{message}</span>
      <button onClick={onRetry} className="btn-ghost">
        <IconRefresh width={16} height={16} /> Retry
      </button>
    </div>
  );
}

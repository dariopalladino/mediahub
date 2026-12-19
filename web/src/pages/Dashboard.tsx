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
import {
  IconActivity,
  IconCloud,
  IconCopy,
  IconFiles,
  IconRefresh,
  IconScan,
} from "../icons";

export function Dashboard() {
  const stats = useAsync<Stats>(() => api.stats(), []);
  const activity = useAsync<{ items: ActivityItem[] }>(() => api.activity(12), []);
  const [preview, setPreview] = useState<FileRecord | null>(null);

  return (
    <div className="space-y-6">
      {/* Page header + quick actions */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-bold tracking-tight text-ink">Library Overview</h2>
          <p className="text-sm text-muted">
            Monitor indexed storage, spot duplicates, and jump into your media.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link to="/files" className="btn-secondary">
            <IconFiles width={16} height={16} /> Browse files
          </Link>
          <Link to="/operations" className="btn-primary">
            <IconScan width={16} height={16} /> Run scan
          </Link>
        </div>
      </div>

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
            sub={`${stats.data.by_extension ? Object.keys(stats.data.by_extension).length : 0} file types indexed`}
            icon={<IconFiles width={20} height={20} />}
            tone="brand"
          />
          <StatCard
            label="Total storage"
            value={formatBytes(stats.data.total_size_bytes)}
            sub="Across local & SMB shares"
            icon={<IconCloud width={20} height={20} />}
            tone="neutral"
          />
          <StatCard
            label="Duplicates"
            value={formatNumber(stats.data.duplicate_files)}
            sub={
              <span className="font-medium text-brand">
                {formatBytes(stats.data.duplicate_size_bytes)} recoverable
              </span>
            }
            icon={<IconCopy width={20} height={20} />}
            tone={stats.data.duplicate_files > 0 ? "critical" : "good"}
          />
          <StatCard
            label="Scan runs"
            value={formatNumber(activity.data?.items.length ?? 0)}
            sub="Recent indexing sessions"
            icon={<IconActivity width={20} height={20} />}
            tone="neutral"
          />
        </div>
      ) : null}

      {/* Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <ChartCard
          title="Files by extension"
          subtitle="Most common formats in your index"
          className="lg:col-span-2"
        >
          {stats.data ? (
            <ExtensionChart byExtension={stats.data.by_extension} />
          ) : (
            <div className="h-56 animate-pulse rounded-xl bg-surface-2" />
          )}
        </ChartCard>

        <div className="space-y-4">
          <ChartCard title="Storage split" subtitle="Unique vs duplicated bytes">
            {stats.data ? (
              <StorageMeter
                totalSize={stats.data.total_size_bytes}
                duplicateSize={stats.data.duplicate_size_bytes}
              />
            ) : (
              <div className="h-28 animate-pulse rounded-xl bg-surface-2" />
            )}
          </ChartCard>

          <ChartCard title="Scan activity" subtitle="Files scanned per run">
            {activity.data ? (
              <ScanTrendChart items={activity.data.items} />
            ) : (
              <div className="h-44 animate-pulse rounded-xl bg-surface-2" />
            )}
          </ChartCard>
        </div>
      </div>

      {/* Recent files + activity */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-bold tracking-tight text-ink">Recently indexed files</h2>
            <Link to="/files" className="text-xs font-semibold text-brand hover:underline">
              Open file explorer →
            </Link>
          </div>
          <FileTable onPreview={setPreview} compact />
        </div>

        <ChartCard
          title="Recent activity"
          subtitle="Latest scan runs"
          action={
            <Link to="/activity" className="text-xs font-semibold text-brand hover:underline">
              History →
            </Link>
          }
        >
          {activity.data ? (
            <div className="max-h-[440px] overflow-y-auto pr-1">
              <ActivityFeed items={activity.data.items} />
            </div>
          ) : (
            <div className="h-64 animate-pulse rounded-xl bg-surface-2" />
          )}
        </ChartCard>
      </div>

      <PreviewModal file={preview} onClose={() => setPreview(null)} onSelectFile={setPreview} />
    </div>
  );
}

function KpiSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="card h-[112px] animate-pulse bg-surface" />
      ))}
    </div>
  );
}

function ErrorBanner({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-brand/30 bg-surface-tint p-4">
      <span className="text-sm font-medium text-brand">{message}</span>
      <button type="button" onClick={onRetry} className="btn-ghost">
        <IconRefresh width={16} height={16} /> Retry
      </button>
    </div>
  );
}

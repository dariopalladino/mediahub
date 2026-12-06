import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type FileRecord, type Stats } from "../api";
import { useAsync } from "../useAsync";
import { FileTable } from "../components/FileTable";
import { PreviewModal } from "../components/PreviewModal";
import { ConfirmDeleteModal } from "../components/ConfirmDeleteModal";

const MAX_CHIPS = 12;

export function Files() {
  const stats = useAsync<Stats>(() => api.stats(), []);
  const [params, setParams] = useSearchParams();
  const activeExt = params.get("ext") ?? "";
  const [preview, setPreview] = useState<FileRecord | null>(null);
  // The file awaiting destructive-delete confirmation (drives the in-app modal).
  const [pendingDelete, setPendingDelete] = useState<FileRecord | null>(null);
  // Bumped after a delete so the table refetches its current page.
  const [version, setVersion] = useState(0);

  // Top extensions as quick filter chips (largest first).
  const chips = useMemo(() => {
    if (!stats.data) return [];
    return Object.entries(stats.data.by_extension)
      .sort((a, b) => b[1] - a[1])
      .slice(0, MAX_CHIPS)
      .map(([ext, count]) => ({ ext: ext || "unknown", count }));
  }, [stats.data]);

  function setExt(ext: string) {
    const next = new URLSearchParams(params);
    if (ext && ext !== activeExt) next.set("ext", ext);
    else next.delete("ext");
    setParams(next, { replace: true });
  }

  // Open the in-app confirm dialog (names the exact path + which copy promotes).
  function requestDelete(file: FileRecord) {
    setPendingDelete(file);
  }

  // Runs after the confirm modal has successfully deleted the file (the modal owns
  // the API call and any error banner). Closes the modal, refreshes stats + table,
  // and closes the preview if it was open on the deleted file.
  function handleDeleted(file: FileRecord) {
    setPendingDelete(null);
    setPreview((p) => (p && p.id === file.id ? null : p));
    setVersion((v) => v + 1);
    stats.refresh();
  }

  return (
    <div className="space-y-4">
      {chips.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <Chip active={activeExt === ""} onClick={() => setExt("")}>
            All types
          </Chip>
          {chips.map(({ ext, count }) => (
            <Chip key={ext} active={activeExt === ext} onClick={() => setExt(ext)}>
              <span className="font-mono">{ext}</span>
              <span className="text-muted">{count.toLocaleString()}</span>
            </Chip>
          ))}
        </div>
      )}

      <FileTable onPreview={setPreview} version={version} onDelete={requestDelete} />
      <PreviewModal file={preview} onClose={() => setPreview(null)} onDelete={requestDelete} onSelectFile={setPreview} />
      <ConfirmDeleteModal file={pendingDelete} onClose={() => setPendingDelete(null)} onDeleted={handleDeleted} />
    </div>
  );
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
        active ? "border-s1 bg-s1/12 text-s1" : "border-hairline bg-surface text-ink-2 hover:bg-surface-2"
      }`}
    >
      {children}
    </button>
  );
}

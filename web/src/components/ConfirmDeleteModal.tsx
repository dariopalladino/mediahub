import { useEffect, useRef, useState } from "react";
import { api, type DeletePreview, type FileRecord } from "../api";
import { IconCloud, IconDrive, IconSpinner, IconTrash } from "../icons";

interface Props {
  file: FileRecord | null;
  onClose: () => void;
  /** Called after a successful delete so the parent can refresh (stats, table) and close. */
  onDeleted: (file: FileRecord) => void;
}

/**
 * In-app confirmation for a destructive delete. Replaces window.confirm so the
 * dialog can name the exact path and — when the file is a duplicate group's
 * canonical — which copy will be promoted. The promotion detail comes from the
 * token-protected /delete-preview endpoint (same select_canonical call as the
 * real delete), so it can't drift from what actually happens.
 * The modal also performs the delete itself and surfaces any failure as an inline
 * error banner (replacing window.alert), keeping focus in-app: the user can read
 * the reason and retry or cancel without leaving the dialog.
 */
export function ConfirmDeleteModal({ file, onClose, onDeleted }: Props) {
  const [preview, setPreview] = useState<DeletePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  // Inline error from a failed delete (replaces window.alert; keeps focus in-app).
  const [deleteError, setDeleteError] = useState<string | null>(null);
  // True while the delete request is in flight (disables buttons, shows a spinner).
  const [busy, setBusy] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);

  // Close on Escape (but not while a delete is in flight).
  useEffect(() => {
    if (!file) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !busy) onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [file, onClose, busy]);

  // (Re)load the promotion preview and clear any stale error/busy state whenever a
  // different file is opened.
  useEffect(() => {
    if (!file) return;
    let live = true;
    setPreview(null);
    setPreviewError(null);
    setDeleteError(null);
    setBusy(false);
    api
      .deletePreview(file.id)
      .then((p) => { if (live) setPreview(p); })
      .catch((e: unknown) => { if (live) setPreviewError(e instanceof Error ? e.message : "Failed to load delete details"); });
    return () => { live = false; };
  }, [file]);

  // Focus Cancel by default: a destructive dialog should not be triggered by Enter.
  useEffect(() => {
    if (file) cancelRef.current?.focus();
  }, [file]);

  if (!file) return null;

  const remote = file.path_type === "remote";
  const where = remote ? "the NAS (SMB)" : "this machine";

  async function confirm() {
    if (!file || busy) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await api.deleteFile(file.id);
      onDeleted(file); // parent closes the modal + refreshes stats/table
    } catch (e: unknown) {
      setDeleteError(e instanceof Error ? e.message : "unknown error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="confirm-delete-title">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={() => { if (!busy) onClose(); }} aria-hidden="true" />

      <div className="relative w-full max-w-lg overflow-hidden rounded-2xl border border-hairline bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-start gap-3 border-b border-hairline p-4">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-s8/12 text-s8">
            <IconTrash width={20} height={20} />
          </span>
          <div className="min-w-0 flex-1">
            <h2 id="confirm-delete-title" className="text-base font-semibold text-ink">
              Delete file?
            </h2>
            <p className="mt-0.5 truncate text-xs text-muted" title={file.path}>
              {file.filename}
            </p>
          </div>
        </div>

        {/* Body */}
        <div className="space-y-3 p-4 text-sm">
          {/* Exact path */}
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted">Location</p>
            <div className="mt-1 flex items-center gap-2 rounded-lg border border-hairline bg-surface-2/60 px-3 py-2">
              {remote ? <IconCloud width={18} height={18} className="shrink-0 text-s1" /> : <IconDrive width={18} height={18} className="shrink-0 text-s3" />}
              <code className="min-w-0 flex-1 break-all font-mono text-xs text-ink" title={file.path}>
                {file.path}
              </code>
            </div>
          </div>

          {/* What happens */}
          <p className="text-ink-2">
            This permanently deletes the file from <span className="font-medium text-ink">{where}</span> and removes it
            from MediaHub's index. <span className="font-medium text-s8">This cannot be undone.</span>
          </p>

          {/* Promotion detail (canonical only) */}
          {previewError ? (
            <p className="rounded-lg border border-hairline bg-surface-2/60 px-3 py-2 text-xs text-muted">
              Couldn't load duplicate details ({previewError}). The delete will still proceed.
            </p>
          ) : preview === null ? (
            <p className="flex items-center gap-2 text-xs text-muted">
              <IconSpinner width={14} height={14} /> Loading duplicate details…
            </p>
          ) : preview.is_canonical && preview.promoted ? (
            <div className="rounded-lg border border-s4/40 bg-s4/10 px-3 py-2.5">
              <p className="text-xs font-semibold text-s4">This is the canonical copy</p>
              <p className="mt-1 text-xs text-ink-2">
                Deleting it promotes the next in-line copy to become the new original:
              </p>
              <code className="mt-1.5 block break-all font-mono text-xs text-ink" title={preview.promoted.path}>
                {preview.promoted.filename}
              </code>
            </div>
          ) : preview.remaining > 0 ? (
            <p className="rounded-lg border border-hairline bg-surface-2/60 px-3 py-2 text-xs text-muted">
              {preview.remaining} other copy{preview.remaining === 1 ? "" : "ies"} of this content will remain.
            </p>
          ) : null}

          {/* Inline error from a failed delete (replaces window.alert) */}
          {deleteError && (
            <div className="rounded-lg border border-s8/40 bg-s8/10 px-3 py-2.5" role="alert">
              <p className="text-xs font-semibold text-s8">Couldn't delete this file</p>
              <p className="mt-1 break-all text-xs text-ink-2">{deleteError}</p>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-end gap-2 border-t border-hairline p-4">
          <button ref={cancelRef} onClick={onClose} disabled={busy} className="btn-ghost disabled:cursor-not-allowed disabled:opacity-50">
            Cancel
          </button>
          <button
            onClick={confirm}
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded-lg bg-s8 px-3 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {busy ? <IconSpinner width={16} height={16} /> : <IconTrash width={16} height={16} />}
            {busy ? "Deleting…" : "Delete file"}
          </button>
        </div>
      </div>
    </div>
  );
}

import { useEffect, useRef, useState } from "react";
import { api, type DeletePreview, type FileRecord } from "../api";
import { IconCloud, IconDrive, IconSpinner, IconTrash } from "../icons";

interface Props {
  file: FileRecord | null;
  onClose: () => void;
  onDeleted: (file: FileRecord) => void;
}

/**
 * Native <dialog> confirmation for destructive file deletion.
 * Fetches /api/file/{id}/delete-preview to warn about canonical promotion.
 */
export function ConfirmDeleteModal({ file, onClose, onDeleted }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  const [preview, setPreview] = useState<DeletePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (file && !dialog.open) {
      dialog.showModal();
      cancelRef.current?.focus();
    } else if (!file && dialog.open) {
      dialog.close();
    }
  }, [file]);

  useEffect(() => {
    if (!file) return;
    let live = true;
    setPreview(null);
    setPreviewError(null);
    setDeleteError(null);
    setBusy(false);
    api
      .deletePreview(file.id)
      .then((p) => {
        if (live) setPreview(p);
      })
      .catch((e: unknown) => {
        if (live) setPreviewError(e instanceof Error ? e.message : "Failed to load delete details");
      });
    return () => {
      live = false;
    };
  }, [file]);

  async function confirm() {
    if (!file || busy) return;
    setBusy(true);
    setDeleteError(null);
    try {
      await api.deleteFile(file.id);
      onDeleted(file);
    } catch (e: unknown) {
      setDeleteError(e instanceof Error ? e.message : "Unknown error");
    } finally {
      setBusy(false);
    }
  }

  const remote = file?.path_type === "remote";
  const where = remote ? "the NAS (SMB)" : "this machine";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="confirm-delete-title"
      onCancel={(e) => {
        if (busy) e.preventDefault();
        else onClose();
      }}
      onClose={() => {
        if (!busy) onClose();
      }}
      className="m-auto w-[min(92vw,32rem)] overflow-hidden rounded-2xl border border-hairline bg-surface p-0 text-ink shadow-elevated"
    >
      {file && (
        <div>
          <div className="flex items-start gap-3 border-b border-hairline px-5 py-4">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-surface-tint text-brand">
              <IconTrash width={20} height={20} />
            </span>
            <div className="min-w-0 flex-1">
              <h1 id="confirm-delete-title" className="text-base font-bold text-ink">
                Permanently delete file?
              </h1>
              <p className="mt-0.5 truncate text-xs text-muted" title={file.filename}>
                {file.filename}
              </p>
            </div>
          </div>

          <div className="space-y-3.5 px-5 py-4 text-sm">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-muted">Location</p>
              <div className="mt-1.5 flex items-center gap-2 rounded-xl border border-hairline bg-page px-3 py-2">
                {remote ? (
                  <IconCloud width={17} height={17} className="shrink-0 text-brand" />
                ) : (
                  <IconDrive width={17} height={17} className="shrink-0 text-ink-2" />
                )}
                <code className="min-w-0 flex-1 break-all font-mono text-xs text-ink">
                  {file.path}
                </code>
              </div>
            </div>

            <p className="text-ink-2">
              This permanently deletes the file from{" "}
              <strong className="font-semibold text-ink">{where}</strong> and removes it from
              MediaHub's index.{" "}
              <strong className="font-semibold text-brand">This cannot be undone.</strong>
            </p>

            {previewError ? (
              <p className="rounded-xl border border-hairline bg-page px-3 py-2 text-xs text-muted">
                Couldn't load duplicate details ({previewError}).
              </p>
            ) : preview === null ? (
              <p className="flex items-center gap-2 text-xs text-muted">
                <IconSpinner width={14} height={14} /> Checking duplicate status…
              </p>
            ) : preview.is_canonical && preview.promoted ? (
              <div className="rounded-xl border border-s4/40 bg-s4/10 px-3.5 py-2.5">
                <p className="text-xs font-bold text-s4">Canonical copy</p>
                <p className="mt-1 text-xs text-ink-2">
                  Deleting it promotes the next in-line copy to become the new original:
                </p>
                <code
                  className="mt-1.5 block break-all font-mono text-xs text-ink"
                  title={preview.promoted.path}
                >
                  {preview.promoted.filename}
                </code>
              </div>
            ) : preview.remaining > 0 ? (
              <p className="rounded-xl border border-hairline bg-page px-3 py-2 text-xs text-muted">
                {preview.remaining} other {preview.remaining === 1 ? "copy" : "copies"} of this
                content will remain.
              </p>
            ) : null}

            {deleteError && (
              <div
                role="alert"
                className="rounded-xl border border-brand/30 bg-surface-tint px-3.5 py-2.5"
              >
                <p className="text-xs font-bold text-brand">Couldn't delete this file</p>
                <p className="mt-1 break-all text-xs text-ink-2">{deleteError}</p>
              </div>
            )}
          </div>

          <div className="flex items-center justify-end gap-2.5 border-t border-hairline bg-page/60 px-5 py-3.5">
            <button
              ref={cancelRef}
              type="button"
              autoFocus
              onClick={onClose}
              disabled={busy}
              className="btn-ghost"
            >
              Cancel
            </button>
            <button type="button" onClick={confirm} disabled={busy} className="btn-danger">
              {busy ? <IconSpinner width={16} height={16} /> : <IconTrash width={16} height={16} />}
              {busy ? "Deleting…" : "Delete file"}
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
}

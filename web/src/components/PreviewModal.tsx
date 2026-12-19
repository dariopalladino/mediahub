import { useEffect, useRef, useState } from "react";
import { api, contentUrl, previewKind, type FileRecord } from "../api";
import { extLabel, formatBytes, formatDate } from "../format";
import {
  IconAudio,
  IconCheck,
  IconClose,
  IconCopy,
  IconDoc,
  IconDownload,
  IconExternal,
  IconImage,
  IconTrash,
  IconVideo,
} from "../icons";

interface Props {
  file: FileRecord | null;
  onClose: () => void;
  onDelete?: (file: FileRecord) => void;
  onSelectFile?: (file: FileRecord) => void;
}

export function PreviewModal({ file, onClose, onDelete, onSelectFile }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const pressedOutsideRef = useRef(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (file && !dialog.open) {
      dialog.showModal();
    } else if (!file && dialog.open) {
      dialog.close();
    }
  }, [file]);

  function isOutsideDialog(e: React.PointerEvent<HTMLDialogElement>): boolean {
    const dialog = dialogRef.current;
    if (!dialog) return false;
    const r = dialog.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  }

  const kind = file ? previewKind(file.extension) : "download";
  const url = file ? contentUrl(file.id) : "";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="preview-dialog-title"
      onClose={onClose}
      onPointerDown={(e) => {
        pressedOutsideRef.current = isOutsideDialog(e);
      }}
      onPointerUp={(e) => {
        if (pressedOutsideRef.current && isOutsideDialog(e)) {
          onClose();
        }
        pressedOutsideRef.current = false;
      }}
      className="m-auto max-h-[90dvh] w-[min(94vw,56rem)] overflow-hidden rounded-2xl border border-hairline bg-surface p-0 text-ink shadow-elevated"
    >
      {file && (
        <div className="flex max-h-[90dvh] flex-col">
          {/* Header */}
          <div className="flex items-start gap-3 border-b border-hairline px-5 py-4">
            <KindIcon kind={kind} />
            <div className="min-w-0 flex-1">
              <h1
                id="preview-dialog-title"
                className="truncate text-base font-bold tracking-tight text-ink"
                title={file.filename}
              >
                {file.filename}
              </h1>
              <p className="mt-0.5 truncate font-mono text-xs text-muted" title={file.path}>
                {file.path}
              </p>
            </div>
            <button
              type="button"
              onClick={onClose}
              autoFocus
              aria-label="Close preview"
              className="rounded-xl p-2 text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
            >
              <IconClose width={18} height={18} />
            </button>
          </div>

          {/* Media body */}
          <div className="min-h-0 flex-1 overflow-auto bg-page">
            <PreviewBody file={file} kind={kind} url={url} />
          </div>

          {/* Footer: metadata + actions + duplicates */}
          <div className="border-t border-hairline bg-surface px-5 py-4">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-xs sm:grid-cols-4">
              <Meta label="Size" value={formatBytes(file.size_bytes)} />
              <Meta label="Type" value={extLabel(file.extension)} />
              <Meta label="Location" value={file.path_type === "remote" ? "SMB (remote)" : "Local"} />
              <Meta label="Modified" value={formatDate(file.modified_at)} />
            </dl>

            {file.tags && file.tags.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {file.tags.map((t) => (
                  <span
                    key={t}
                    className="rounded-full border border-hairline bg-page px-2.5 py-0.5 text-[11px] font-medium text-ink-2"
                  >
                    #{t}
                  </span>
                ))}
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2">
              {kind === "download" ? (
                <a href={url} download={file.filename} className="btn-primary">
                  <IconDownload width={16} height={16} /> Download file
                </a>
              ) : (
                <a href={url} target="_blank" rel="noreferrer" className="btn-primary">
                  <IconExternal width={16} height={16} /> Open in new tab
                </a>
              )}
              <CopyButton text={file.path} />
              {onDelete && (
                <button
                  type="button"
                  onClick={() => onDelete(file)}
                  className="btn-ghost ml-auto border-brand/25 text-brand hover:bg-surface-tint hover:text-brand"
                >
                  <IconTrash width={16} height={16} /> Delete file
                </button>
              )}
            </div>

            {kind === "download" && (
              <p className="mt-2.5 text-xs text-muted">
                This file type can't be previewed in the browser — download it to open locally.
              </p>
            )}

            {(file.duplicate_count ?? 0) > 0 && (
              <DuplicatesSection file={file} onSelectFile={onSelectFile} />
            )}
          </div>
        </div>
      )}
    </dialog>
  );
}

function PreviewBody({
  file,
  kind,
  url,
}: {
  file: FileRecord;
  kind: ReturnType<typeof previewKind>;
  url: string;
}) {
  const [failed, setFailed] = useState(false);

  useEffect(() => setFailed(false), [file.id]);

  if (failed) {
    return (
      <div className="flex min-h-[240px] flex-col items-center justify-center gap-3 p-8 text-center">
        <p className="text-sm font-medium text-brand">Couldn't load this file's content.</p>
        <a href={url} download={file.filename} className="btn-primary">
          <IconDownload width={16} height={16} /> Download instead
        </a>
      </div>
    );
  }

  switch (kind) {
    case "image":
      return (
        <div className="flex min-h-[260px] items-center justify-center p-4">
          <img
            src={url}
            alt={file.filename}
            className="max-h-[56dvh] max-w-full rounded-xl object-contain shadow-sm"
            onError={() => setFailed(true)}
          />
        </div>
      );
    case "video":
      return (
        <div className="flex min-h-[260px] items-center justify-center bg-black p-2">
          <video
            src={url}
            controls
            className="max-h-[56dvh] w-full"
            onError={() => setFailed(true)}
          />
        </div>
      );
    case "audio":
      return (
        <div className="flex min-h-[220px] flex-col items-center justify-center gap-5 p-8">
          <span className="flex h-16 w-16 items-center justify-center rounded-2xl bg-surface-tint text-brand">
            <IconAudio width={32} height={32} />
          </span>
          <audio src={url} controls className="w-full max-w-md" onError={() => setFailed(true)} />
        </div>
      );
    case "pdf":
      return (
        <iframe
          src={url}
          title={file.filename}
          className="h-[58dvh] w-full border-0 bg-white"
          onError={() => setFailed(true)}
        />
      );
    default:
      return (
        <div className="flex min-h-[220px] flex-col items-center justify-center gap-3 p-8 text-center">
          <span className="flex h-16 w-16 items-center justify-center rounded-2xl border border-hairline bg-surface text-muted">
            <IconDoc width={28} height={28} />
          </span>
          <p className="text-sm text-ink-2">
            No in-browser preview for <span className="font-mono font-semibold">.{extLabel(file.extension)}</span> files.
          </p>
        </div>
      );
  }
}

function KindIcon({ kind }: { kind: ReturnType<typeof previewKind> }) {
  const cls = "flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border";
  switch (kind) {
    case "image":
      return (
        <span className={`${cls} border-brand/20 bg-surface-tint text-brand`}>
          <IconImage width={18} height={18} />
        </span>
      );
    case "video":
      return (
        <span className={`${cls} border-brand/20 bg-surface-tint text-brand`}>
          <IconVideo width={18} height={18} />
        </span>
      );
    case "audio":
      return (
        <span className={`${cls} border-hairline bg-page text-ink-2`}>
          <IconAudio width={18} height={18} />
        </span>
      );
    case "pdf":
      return (
        <span className={`${cls} border-brand/20 bg-surface-tint text-brand`}>
          <IconDoc width={18} height={18} />
        </span>
      );
    default:
      return (
        <span className={`${cls} border-hairline bg-page text-muted`}>
          <IconDoc width={18} height={18} />
        </span>
      );
  }
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="mt-0.5 font-semibold text-ink">{value}</dd>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      /* clipboard unavailable */
    }
  }
  return (
    <button type="button" onClick={copy} className="btn-ghost">
      {copied ? <IconCheck width={16} height={16} className="text-s6" /> : <IconCopy width={16} height={16} />}
      {copied ? "Copied path" : "Copy path"}
    </button>
  );
}

function DuplicatesSection({
  file,
  onSelectFile,
}: {
  file: FileRecord;
  onSelectFile?: (f: FileRecord) => void;
}) {
  const [dups, setDups] = useState<FileRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setDups(null);
    setError(null);
    api
      .duplicates(file.id)
      .then((r) => {
        if (live) setDups(r.items);
      })
      .catch((e: unknown) => {
        if (live) setError(e instanceof Error ? e.message : "Failed to load duplicates");
      });
    return () => {
      live = false;
    };
  }, [file.id]);

  return (
    <div className="mt-4 border-t border-hairline pt-3.5">
      <h2 className="text-xs font-bold uppercase tracking-wider text-muted">
        Duplicate copies ({file.duplicate_count})
      </h2>
      {error ? (
        <p className="mt-2 text-xs text-brand">{error}</p>
      ) : dups === null ? (
        <p className="mt-2 text-xs text-muted">Loading duplicates…</p>
      ) : dups.length === 0 ? (
        <p className="mt-2 text-xs text-muted">No other indexed files share this content.</p>
      ) : (
        <ul className="mt-2 max-h-40 space-y-1.5 overflow-auto pr-1">
          {dups.map((d) => (
            <li key={d.id}>
              <button
                type="button"
                onClick={() => onSelectFile?.(d)}
                disabled={!onSelectFile}
                className="flex w-full items-center gap-2.5 rounded-xl border border-hairline bg-page px-3 py-2 text-left transition-colors hover:border-brand/30 hover:bg-surface-tint/40 disabled:cursor-default"
                title={d.path}
              >
                <span className="shrink-0 rounded-md bg-brand px-1.5 py-0.5 text-[10px] font-bold uppercase text-white">
                  dup
                </span>
                <span className="min-w-0 flex-1 truncate text-xs font-medium text-ink" title={d.path}>
                  {d.path}
                </span>
                <span className="shrink-0 text-xs tabular-nums text-muted">
                  {formatBytes(d.size_bytes)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

import { useEffect, useState } from "react";
import { api, contentUrl, previewKind, type FileRecord } from "../api";
import { formatBytes, formatDate, extLabel } from "../format";
import { IconAudio, IconClose, IconCopy, IconDoc, IconDownload, IconExternal, IconImage, IconTrash, IconVideo } from "../icons";

interface Props {
  file: FileRecord | null;
  onClose: () => void;
  /** When provided, a Delete button appears (parent performs the API call). */
  onDelete?: (file: FileRecord) => void;
  /** Clicking a duplicate opens it in the preview (parent swaps `file`). */
  onSelectFile?: (file: FileRecord) => void;
}

export function PreviewModal({ file, onClose, onDelete, onSelectFile }: Props) {
  // Close on Escape.
  useEffect(() => {
    if (!file) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [file, onClose]);

  if (!file) return null;

  const kind = previewKind(file.extension);
  const url = contentUrl(file.id);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />

      <div className="relative flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-hairline bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex items-start gap-3 border-b border-hairline p-4">
          <KindIcon kind={kind} />
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-base font-semibold text-ink" title={file.path}>
              {file.filename}
            </h2>
            <p className="truncate text-xs text-muted" title={file.path}>
              {file.path}
            </p>
          </div>
          <button onClick={onClose} className="rounded-lg p-2 text-ink-2 hover:bg-surface-2" aria-label="Close preview">
            <IconClose />
          </button>
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 overflow-auto bg-surface-2/40">
          <PreviewBody file={file} kind={kind} url={url} />
        </div>

        {/* Footer: metadata + actions */}
        <div className="border-t border-hairline p-4">
          <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 text-xs sm:grid-cols-4">
            <Meta label="Size" value={formatBytes(file.size_bytes)} />
            <Meta label="Type" value={extLabel(file.extension)} />
            <Meta label="Location" value={file.path_type === "remote" ? "SMB (remote)" : "Local"} />
            <Meta label="Modified" value={formatDate(file.modified_at)} />
          </dl>

          <div className="mt-3 flex flex-wrap items-center gap-2">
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
              <button onClick={() => onDelete(file)} className="btn-ghost ml-auto text-s8 hover:bg-s8/12">
                <IconTrash width={16} height={16} /> Delete file
              </button>
            )}
          </div>

          {kind === "download" && (
            <p className="mt-2 text-xs text-muted">
              This file type can't be previewed in the browser — download it to open with your default app.
            </p>
          )}

          {(file.duplicate_count ?? 0) > 0 && (
            <DuplicatesSection file={file} onSelectFile={onSelectFile} />
          )}
        </div>
      </div>
    </div>
  );
}

function PreviewBody({ file, kind, url }: { file: FileRecord; kind: ReturnType<typeof previewKind>; url: string }) {
  const [failed, setFailed] = useState(false);

  // Reset the error state when a different file is opened.
  useEffect(() => setFailed(false), [file.id]);

  if (failed) {
    return (
      <div className="flex h-full min-h-[240px] flex-col items-center justify-center gap-3 p-8 text-center">
        <p className="text-sm text-s8">Couldn't load this file's content.</p>
        <a href={url} download={file.filename} className="btn-primary">
          <IconDownload width={16} height={16} /> Download instead
        </a>
      </div>
    );
  }

  switch (kind) {
    case "image":
      return (
        <div className="flex min-h-[240px] items-center justify-center p-4">
          <img src={url} alt={file.filename} className="max-h-[60vh] max-w-full rounded-lg object-contain" onError={() => setFailed(true)} />
        </div>
      );
    case "video":
      return (
        <div className="flex min-h-[240px] items-center justify-center bg-black p-2">
          <video src={url} controls className="max-h-[60vh] w-full" onError={() => setFailed(true)} />
        </div>
      );
    case "audio":
      return (
        <div className="flex min-h-[240px] flex-col items-center justify-center gap-6 p-8">
          <span className="flex h-20 w-20 items-center justify-center rounded-full bg-s3/15 text-s3">
            <IconAudio width={40} height={40} />
          </span>
          <audio src={url} controls className="w-full max-w-md" onError={() => setFailed(true)} />
        </div>
      );
    case "pdf":
      return (
        <iframe src={url} title={file.filename} className="h-[60vh] w-full border-0 bg-white" onError={() => setFailed(true)} />
      );
    default:
      return (
        <div className="flex min-h-[240px] flex-col items-center justify-center gap-3 p-8 text-center">
          <span className="flex h-16 w-16 items-center justify-center rounded-full bg-surface-2 text-muted">
            <IconDoc width={30} height={30} />
          </span>
          <p className="text-sm text-ink-2">No in-browser preview for .{extLabel(file.extension)} files.</p>
        </div>
      );
  }
}

function KindIcon({ kind }: { kind: ReturnType<typeof previewKind> }) {
  const cls = "flex h-10 w-10 shrink-0 items-center justify-center rounded-lg";
  switch (kind) {
    case "image":
      return <span className={`${cls} bg-s3/15 text-s3`}><IconImage /></span>;
    case "video":
      return <span className={`${cls} bg-s1/15 text-s1`}><IconVideo /></span>;
    case "audio":
      return <span className={`${cls} bg-s3/15 text-s3`}><IconAudio /></span>;
    case "pdf":
      return <span className={`${cls} bg-s8/15 text-s8`}><IconDoc /></span>;
    default:
      return <span className={`${cls} bg-surface-2 text-muted`}><IconDoc /></span>;
  }
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="mt-0.5 font-medium text-ink">{value}</dd>
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable */
    }
  }
  return (
    <button onClick={copy} className="btn-ghost">
      <IconCopy width={16} height={16} /> {copied ? "Copied" : "Copy path"}
    </button>
  );
}

/** The other indexed files sharing this file's content hash, as a clickable list. */
function DuplicatesSection({ file, onSelectFile }: { file: FileRecord; onSelectFile?: (f: FileRecord) => void }) {
  const [dups, setDups] = useState<FileRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // (Re)load whenever a different file is shown.
  useEffect(() => {
    let live = true;
    setDups(null);
    setError(null);
    api
      .duplicates(file.id)
      .then((r) => { if (live) setDups(r.items); })
      .catch((e: unknown) => { if (live) setError(e instanceof Error ? e.message : "Failed to load duplicates"); });
    return () => { live = false; };
  }, [file.id]);

  return (
    <div className="mt-4 border-t border-hairline pt-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
        Duplicates ({file.duplicate_count})
      </h3>
      {error ? (
        <p className="mt-2 text-xs text-s8">{error}</p>
      ) : dups === null ? (
        <p className="mt-2 text-xs text-muted">Loading duplicates…</p>
      ) : dups.length === 0 ? (
        <p className="mt-2 text-xs text-muted">No other indexed files share this content.</p>
      ) : (
        <ul className="mt-2 max-h-48 space-y-1 overflow-auto pr-1">
          {dups.map((d) => (
            <li key={d.id}>
              <button
                onClick={() => onSelectFile?.(d)}
                disabled={!onSelectFile}
                className="flex w-full items-center gap-2 rounded-lg border border-hairline bg-surface px-2.5 py-1.5 text-left transition-colors hover:bg-surface-2 disabled:cursor-default"
                title={d.path}
              >
                <span className="shrink-0 rounded bg-s8/12 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-s8">dup</span>
                <span className="min-w-0 flex-1 truncate text-sm text-ink" title={d.path}>{d.filename}</span>
                <span className="shrink-0 text-xs tabular-nums text-muted">{formatBytes(d.size_bytes)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

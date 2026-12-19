import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api, getJobToken, type ActivityItem } from "../api";
import { formatRelative } from "../format";
import { useThemeCtx } from "../theme-context";
import {
  IconBell,
  IconLock,
  IconMenu,
  IconMoon,
  IconSearch,
  IconSun,
  IconUnlock,
} from "../icons";

interface Props {
  mobileOpen: boolean;
  onOpenMobile: () => void;
}

const PAGE_TITLES: Record<string, string> = {
  "/": "Overview",
  "/files": "Files",
  "/knowledge": "Knowledge Base",
  "/operations": "Operations",
  "/activity": "Activity",
};

export function Header({ mobileOpen, onOpenMobile }: Props) {
  const navigate = useNavigate();
  const location = useLocation();
  const { theme, toggle } = useThemeCtx();

  const [q, setQ] = useState("");
  const searchInputRef = useRef<HTMLInputElement>(null);

  const [items, setItems] = useState<ActivityItem[]>([]);
  const [openNotif, setOpenNotif] = useState(false);
  const notifRef = useRef<HTMLDivElement>(null);

  const hasToken = Boolean(getJobToken());

  useEffect(() => {
    api.activity(8).then((r) => setItems(r.items)).catch(() => {});
  }, [location.pathname]);

  // Press '/' outside an input to focus global search.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (
        e.key === "/" &&
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        document.activeElement?.tagName !== "INPUT" &&
        document.activeElement?.tagName !== "TEXTAREA"
      ) {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  // Close notifications popover on outside click or Escape.
  useEffect(() => {
    if (!openNotif) return;
    function onDoc(e: MouseEvent) {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) {
        setOpenNotif(false);
      }
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpenNotif(false);
    }
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      document.removeEventListener("keydown", onKey);
    };
  }, [openNotif]);

  function submitSearch(e: FormEvent) {
    e.preventDefault();
    const term = q.trim();
    navigate(term ? `/files?q=${encodeURIComponent(term)}` : "/files");
  }

  const pageTitle = PAGE_TITLES[location.pathname] ?? "Overview";

  return (
    <header className="sticky top-0 z-20 flex h-16 shrink-0 items-center gap-3 border-b border-hairline bg-surface/90 px-4 backdrop-blur-md sm:px-6">
      <button
        type="button"
        onClick={onOpenMobile}
        aria-label="Open navigation menu"
        aria-controls="mobile-nav-drawer"
        aria-expanded={mobileOpen}
        className="rounded-xl p-2 text-ink-2 hover:bg-surface-2 hover:text-ink lg:hidden"
      >
        <IconMenu width={20} height={20} />
      </button>

      <h1 className="hidden text-base font-bold tracking-tight text-ink sm:block lg:min-w-[140px]">
        {pageTitle}
      </h1>

      {/* Global file search */}
      <form onSubmit={submitSearch} className="relative flex-1 max-w-lg">
        <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted">
          <IconSearch width={16} height={16} />
        </span>
        <input
          ref={searchInputRef}
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search files by name or path…"
          aria-label="Search files"
          className="w-full rounded-xl border border-hairline bg-page py-1.5 pl-9 pr-10 text-sm text-ink placeholder:text-muted transition-colors focus:border-brand focus:bg-surface focus:outline-none focus:ring-2 focus:ring-brand/15"
        />
        <kbd
          aria-hidden="true"
          className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded border border-hairline bg-surface px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted sm:inline-block"
        >
          /
        </kbd>
      </form>

      <div className="ml-auto flex items-center gap-1.5">
        {/* Token mode indicator */}
        <Link
          to="/operations"
          title={hasToken ? "API token configured — operations unlocked" : "Read-only mode — click to configure API token"}
          className={`hidden items-center gap-1.5 rounded-xl border px-2.5 py-1.5 text-xs font-medium transition-colors sm:inline-flex ${
            hasToken
              ? "border-s6/30 bg-s6/10 text-s6 hover:bg-s6/15"
              : "border-hairline bg-page text-muted hover:bg-surface-2 hover:text-ink"
          }`}
        >
          {hasToken ? <IconUnlock width={14} height={14} /> : <IconLock width={14} height={14} />}
          <span>{hasToken ? "Unlocked" : "Read-only"}</span>
        </Link>

        {/* Theme toggle */}
        <button
          type="button"
          onClick={toggle}
          className="rounded-xl p-2 text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
          aria-label={theme === "dark" ? "Switch to light red and white theme" : "Switch to dark theme"}
          title={theme === "dark" ? "Light mode" : "Dark mode"}
        >
          {theme === "dark" ? <IconSun width={18} height={18} /> : <IconMoon width={18} height={18} />}
        </button>

        {/* Recent scans popover */}
        <div className="relative" ref={notifRef}>
          <button
            type="button"
            onClick={() => setOpenNotif((v) => !v)}
            className="relative rounded-xl p-2 text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink"
            aria-label="Recent scan activity"
            aria-expanded={openNotif}
          >
            <IconBell width={18} height={18} />
            {items.length > 0 && (
              <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-brand ring-2 ring-surface" />
            )}
          </button>

          {openNotif && (
            <div className="absolute right-0 mt-2 w-80 overflow-hidden rounded-2xl border border-hairline bg-surface shadow-elevated">
              <div className="flex items-center justify-between border-b border-hairline px-4 py-2.5">
                <span className="text-xs font-semibold uppercase tracking-wider text-muted">
                  Recent scans
                </span>
                <Link
                  to="/activity"
                  onClick={() => setOpenNotif(false)}
                  className="text-xs font-semibold text-brand hover:underline"
                >
                  View all
                </Link>
              </div>
              <ul className="max-h-72 divide-y divide-hairline/60 overflow-y-auto">
                {items.length === 0 && (
                  <li className="px-4 py-6 text-center text-sm text-muted">No scan activity yet</li>
                )}
                {items.map((it) => (
                  <li key={it.id} className="flex items-start gap-3 px-4 py-2.5 hover:bg-page">
                    <span
                      className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                        (it.errors_count ?? 0) > 0 ? "bg-brand" : "bg-s6"
                      }`}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium text-ink">Scan run #{it.id}</div>
                      <div className="truncate text-xs text-muted">
                        {it.files_scanned != null ? `${it.files_scanned.toLocaleString()} files · ` : ""}
                        {formatRelative(it.started_at)}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

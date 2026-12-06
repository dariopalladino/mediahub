import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, type ActivityItem } from "../api";
import { formatRelative } from "../format";
import { useThemeCtx } from "../theme-context";
import { IconBell, IconMenu, IconMoon, IconSearch, IconSun } from "../icons";

interface Props {
  onMenu: () => void;
}

export function Header({ onMenu }: Props) {
  const navigate = useNavigate();
  const { theme, toggle } = useThemeCtx();
  const [q, setQ] = useState("");

  // Notifications are the recent scan runs — there is no separate notification
  // store, so we surface activity here (honest to the data we actually have).
  const [items, setItems] = useState<ActivityItem[]>([]);
  const [openNotif, setOpenNotif] = useState(false);
  const notifRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.activity(8).then((r) => setItems(r.items)).catch(() => {});
  }, []);

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) setOpenNotif(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  function submitSearch(e: FormEvent) {
    e.preventDefault();
    const term = q.trim();
    navigate(term ? `/files?q=${encodeURIComponent(term)}` : "/files");
  }

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-hairline bg-surface/85 px-4 backdrop-blur sm:px-6">
      <button
        onClick={onMenu}
        className="rounded-lg p-2 text-ink-2 hover:bg-surface-2 lg:hidden"
        aria-label="Open navigation"
      >
        <IconMenu />
      </button>

      {/* Global search */}
      <form onSubmit={submitSearch} className="relative flex-1 max-w-xl">
        <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted">
          <IconSearch width={18} height={18} />
        </span>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search files by name or path…"
          className="w-full rounded-lg border border-hairline bg-surface-2/60 py-2 pl-9 pr-3 text-sm text-ink placeholder:text-muted focus:border-s1/50 focus:outline-none focus:ring-2 focus:ring-s1/20"
        />
      </form>

      <div className="ml-auto flex items-center gap-1.5">
        {/* Theme toggle */}
        <button
          onClick={toggle}
          className="rounded-lg p-2 text-ink-2 hover:bg-surface-2"
          aria-label="Toggle theme"
          title={theme === "dark" ? "Switch to light" : "Switch to dark"}
        >
          {theme === "dark" ? <IconSun /> : <IconMoon />}
        </button>

        {/* Notifications */}
        <div className="relative" ref={notifRef}>
          <button
            onClick={() => setOpenNotif((v) => !v)}
            className="relative rounded-lg p-2 text-ink-2 hover:bg-surface-2"
            aria-label="Notifications"
          >
            <IconBell />
            {items.length > 0 && (
              <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-s8 ring-2 ring-surface" />
            )}
          </button>

          {openNotif && (
            <div className="absolute right-0 mt-2 w-80 overflow-hidden rounded-xl border border-hairline bg-surface shadow-lg">
              <div className="border-b border-hairline px-4 py-2.5 text-xs font-semibold uppercase tracking-wide text-muted">
                Recent scans
              </div>
              <ul className="max-h-80 overflow-y-auto">
                {items.length === 0 && (
                  <li className="px-4 py-6 text-center text-sm text-muted">No scan activity yet</li>
                )}
                {items.map((it) => (
                  <li key={it.id} className="flex items-start gap-3 px-4 py-2.5 hover:bg-surface-2/60">
                    <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-s3" />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm text-ink">Scan run #{it.id}</div>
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

        {/* Profile */}
        <button className="ml-1 flex items-center gap-2 rounded-lg p-1.5 pr-3 hover:bg-surface-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-full bg-s1/15 text-sm font-semibold text-s1">
            D
          </span>
          <span className="hidden text-left sm:block">
            <span className="block text-sm font-medium leading-tight text-ink">Dario</span>
            <span className="block text-[11px] leading-tight text-muted">owner</span>
          </span>
        </button>
      </div>
    </header>
  );
}

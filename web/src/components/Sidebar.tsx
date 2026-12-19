import { useEffect, useRef } from "react";
import { NavLink } from "react-router-dom";
import { api, type Health } from "../api";
import { useAsync } from "../useAsync";
import {
  IconActivity,
  IconClose,
  IconFiles,
  IconGrid,
  IconKnowledge,
  IconLogo,
  IconScan,
} from "../icons";

const NAV_ITEMS = [
  { to: "/", label: "Overview", desc: "Library summary", icon: IconGrid, end: true },
  { to: "/files", label: "Files", desc: "Browse & preview", icon: IconFiles, end: false },
  { to: "/knowledge", label: "Knowledge", desc: "Semantic insights", icon: IconKnowledge, end: false },
  { to: "/operations", label: "Operations", desc: "Scan & dedupe", icon: IconScan, end: false },
  { to: "/activity", label: "Activity", desc: "Scan history", icon: IconActivity, end: false },
];

interface Props {
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

function SidebarContent({
  health,
  onNavigate,
  showClose,
}: {
  health: Health | null;
  onNavigate?: () => void;
  showClose?: boolean;
}) {
  return (
    <div className="flex h-full flex-col bg-surface">
      {/* Brand header */}
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-hairline px-5">
        <NavLink to="/" onClick={onNavigate} className="flex items-center gap-3 rounded-lg focus-visible:outline-none">
          <IconLogo width={34} height={34} />
          <div className="leading-tight">
            <div className="text-base font-bold tracking-tight text-ink">
              Media<span className="text-brand">Hub</span>
            </div>
            <div className="text-[11px] font-medium text-muted">Local Media Index</div>
          </div>
        </NavLink>

        {showClose && (
          <button
            type="button"
            onClick={onNavigate}
            aria-label="Close navigation menu"
            className="rounded-lg p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink"
          >
            <IconClose width={20} height={20} />
          </button>
        )}
      </div>

      {/* Primary navigation */}
      <nav aria-label="Primary" className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        <div className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
          Workspace
        </div>
        {NAV_ITEMS.map(({ to, label, desc, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={onNavigate}
            className={({ isActive }) =>
              `group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors ${
                isActive
                  ? "bg-surface-tint font-semibold text-brand"
                  : "font-medium text-ink-2 hover:bg-surface-2/80 hover:text-ink"
              }`
            }
          >
            {({ isActive }) => (
              <>
                {isActive && (
                  <span
                    aria-hidden="true"
                    className="absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-brand"
                  />
                )}
                <span
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg transition-colors ${
                    isActive
                      ? "bg-brand text-white shadow-sm"
                      : "bg-surface-2/80 text-muted group-hover:bg-surface-2 group-hover:text-ink"
                  }`}
                >
                  <Icon width={17} height={17} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{label}</span>
                  <span className={`block truncate text-[11px] ${isActive ? "text-brand/80" : "text-muted"}`}>
                    {desc}
                  </span>
                </span>
              </>
            )}
          </NavLink>
        ))}
      </nav>

      {/* Index health footer */}
      <div className="shrink-0 border-t border-hairline p-4">
        <div className="rounded-xl border border-hairline bg-page p-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink">
            <span
              className={`h-2 w-2 rounded-full ${
                health?.status === "ok" ? "bg-s6" : "bg-brand animate-pulse"
              }`}
            />
            <span>{health?.status === "ok" ? "Index Connected" : "Connecting…"}</span>
          </div>
          {health?.db_path && (
            <p className="mt-1 truncate font-mono text-[11px] text-muted" title={health.db_path}>
              {health.db_path}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

export function Sidebar({ mobileOpen, onCloseMobile }: Props) {
  const health = useAsync(() => api.health(), []);
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (mobileOpen && !dialog.open) {
      dialog.showModal();
    } else if (!mobileOpen && dialog.open) {
      dialog.close();
    }
  }, [mobileOpen]);

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-hairline bg-surface lg:block">
        <SidebarContent health={health.data} />
      </aside>

      {/* Mobile native modal drawer */}
      <dialog
        ref={dialogRef}
        id="mobile-nav-drawer"
        aria-label="Navigation menu"
        onClose={onCloseMobile}
        onClick={(e) => {
          // Click on backdrop closes the drawer
          if (e.target === dialogRef.current) onCloseMobile();
        }}
        className="m-0 h-dvh max-h-dvh w-72 max-w-[85vw] border-r border-hairline bg-surface p-0 text-ink shadow-elevated lg:hidden"
      >
        <SidebarContent health={health.data} onNavigate={onCloseMobile} showClose />
      </dialog>
    </>
  );
}

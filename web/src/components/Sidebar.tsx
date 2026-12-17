import { NavLink } from "react-router-dom";
import { IconActivity, IconFiles, IconGrid, IconKnowledge, IconLogo, IconScan } from "../icons";

const NAV = [
  { to: "/", label: "Overview", icon: IconGrid, end: true },
  { to: "/files", label: "Files", icon: IconFiles, end: false },
  { to: "/knowledge", label: "Knowledge", icon: IconKnowledge, end: false },
  { to: "/operations", label: "Operations", icon: IconScan, end: false },
  { to: "/activity", label: "Activity", icon: IconActivity, end: false },
];

interface Props {
  open: boolean; // mobile drawer state
  onClose: () => void;
}

export function Sidebar({ open, onClose }: Props) {
  return (
    <>
      {/* Mobile scrim */}
      <div
        className={`fixed inset-0 z-30 bg-black/40 transition-opacity lg:hidden ${
          open ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={onClose}
        aria-hidden="true"
      />

      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-hairline bg-surface transition-transform duration-200 lg:static lg:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex h-32 items-center gap-2.5 border-b border-hairline px-5">
          <span className="text-s1">
            <IconLogo className="logo-container" width={96} height={96} />
          </span>
          <div className="leading-tight">
            <div className="text-[15px] font-semibold tracking-tight text-ink">MediaHub</div>
            <div className="text-[11px] text-muted">CRM</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={onClose}
              className={({ isActive }) =>
                `group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-surface-2 text-ink"
                    : "text-ink-2 hover:bg-surface-2/60 hover:text-ink"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <span className={isActive ? "text-s1" : "text-muted group-hover:text-ink-2"}>
                    <Icon />
                  </span>
                  {label}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="border-t border-hairline p-4 text-[11px] leading-relaxed text-muted">
          <div className="font-medium text-ink-2">mediactl</div>
          media index · local-first
        </div>
      </aside>
    </>
  );
}

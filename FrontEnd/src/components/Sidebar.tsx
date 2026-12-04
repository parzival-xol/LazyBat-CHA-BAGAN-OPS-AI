import { Activity, History, Leaf, Siren } from "lucide-react";
import { NavLink } from "react-router-dom";
import { cn } from "./ui";
import { SidebarTrees } from "./SidebarTrees";

const navItems = [
  { to: "/incidents", label: "Incidents", icon: Siren },
  { to: "/history", label: "History", icon: History },
  { to: "/health", label: "Health", icon: Activity },
];

export function Sidebar() {
  return (
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 flex-col border-r border-line bg-canvas text-ink lg:flex">
      <NavLink
        to="/incidents"
        className="flex h-14 items-center gap-2 border-b border-line px-5"
      >
        <span className="grid h-8 w-8 place-items-center rounded-control bg-primary text-on-primary">
          <Leaf size={18} aria-hidden="true" />
        </span>
        <div className="leading-tight">
          <p className="text-sm font-semibold">Cha-Bagan</p>
          <p className="text-[11px] text-muted">Ops AI</p>
        </div>
      </NavLink>

      <nav className="flex flex-col gap-1 p-3" aria-label="Main">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2 rounded-control px-3 py-2 text-sm transition-colors",
                  isActive
                    ? "bg-surface font-medium text-ink"
                    : "text-muted hover:bg-surface hover:text-ink"
                )
              }
            >
              {({ isActive }) => (
                <>
                  <Icon
                    size={15}
                    aria-hidden="true"
                    className={isActive ? "text-primary" : undefined}
                  />
                  {item.label}
                </>
              )}
            </NavLink>
          );
        })}
      </nav>

      <div className="mt-auto border-t border-line/60 px-3 pb-4 pt-4">
        <SidebarTrees />
      </div>
    </aside>
  );
}

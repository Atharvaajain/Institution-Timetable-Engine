import clsx from "clsx";
import { BookOpen, Building2, CalendarDays, CalendarRange, Clock3, DoorOpen, FolderTree, GraduationCap, KeyRound, LayoutDashboard, Layers, LogOut, Moon, Sun, UserCog, Users, Wand2, Link2, Siren, Bell, CalendarClock, Contact, Plane, SlidersHorizontal, Shapes, Sparkles, MessageSquareText, PieChart } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth, type Role } from "../lib/auth";
import { NotificationBell } from "../pages/Notifications";
import { useTerm } from "../lib/term";
import { useTheme } from "../lib/theme";

type NavItem = { to: string; label: string; icon: typeof LayoutDashboard; roles: Role[]; group: string };
const A: Role[] = ["ADMIN"];
export const NAV: NavItem[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, roles: ["ADMIN", "FACULTY", "STUDENT"], group: "" },
  { to: "/timetables", label: "Timetables", icon: CalendarDays, roles: A, group: "Scheduling" },
  { to: "/generate", label: "Generate", icon: Wand2, roles: A, group: "Scheduling" },
  { to: "/substitutions", label: "Substitutions", icon: Siren, roles: A, group: "Scheduling" },
  { to: "/my/timetable", label: "My timetable", icon: CalendarClock, roles: ["FACULTY", "STUDENT"], group: "" },
  { to: "/my/availability", label: "Availability", icon: SlidersHorizontal, roles: ["FACULTY"], group: "" },
  { to: "/my/leave", label: "Leave", icon: Plane, roles: ["FACULTY"], group: "" },
  { to: "/my/electives", label: "Electives", icon: Shapes, roles: ["STUDENT"], group: "" },
  { to: "/directory", label: "Directory", icon: Contact, roles: ["FACULTY", "STUDENT"], group: "" },
  { to: "/notifications", label: "Notifications", icon: Bell, roles: ["ADMIN", "FACULTY", "STUDENT"], group: "" },
  { to: "/profile", label: "Profile", icon: UserCog, roles: ["ADMIN", "FACULTY", "STUDENT"], group: "" },
  { to: "/reports", label: "Reports", icon: PieChart, roles: A, group: "Scheduling" },
  { to: "/ask", label: "Ask", icon: MessageSquareText, roles: ["ADMIN", "FACULTY", "STUDENT"], group: "" },
  { to: "/assistant", label: "AI setup assistant", icon: Sparkles, roles: A, group: "Setup" },
  { to: "/terms", label: "Terms", icon: CalendarRange, roles: A, group: "Setup" },
  { to: "/shifts", label: "Shifts & periods", icon: Clock3, roles: A, group: "Setup" },
  { to: "/departments", label: "Departments", icon: Building2, roles: A, group: "Setup" },
  { to: "/programs", label: "Programs", icon: FolderTree, roles: A, group: "Setup" },
  { to: "/rooms", label: "Rooms", icon: DoorOpen, roles: A, group: "Setup" },
  { to: "/faculty", label: "Faculty", icon: Users, roles: A, group: "Setup" },
  { to: "/courses", label: "Courses", icon: BookOpen, roles: A, group: "Setup" },
  { to: "/batches", label: "Batches", icon: GraduationCap, roles: A, group: "Setup" },
  { to: "/electives", label: "Electives", icon: Layers, roles: A, group: "Setup" },
  { to: "/assignments", label: "Assignments", icon: Link2, roles: A, group: "Setup" },
  { to: "/calendar", label: "Calendar", icon: CalendarRange, roles: A, group: "Setup" },
  { to: "/invitations", label: "Invitations", icon: KeyRound, roles: A, group: "Access" },
  { to: "/users", label: "Users", icon: UserCog, roles: A, group: "Access" },
];

export default function AppShell() {
  const { user, logout } = useAuth();
  const { dark, toggle } = useTheme();
  const [open, setOpen] = useState(false);
  const { terms, term, setTermId } = useTerm();
  const items = NAV.filter((n) => user && n.roles.includes(user.role));
  const groups = [...new Set(items.map((i) => i.group))];
  return (
    <div className="flex min-h-screen">
      <aside
        className={clsx(
          "fixed inset-y-0 left-0 z-30 w-64 border-r border-border bg-surface p-4 transition-transform md:static md:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="mb-8 flex items-center gap-2 px-2">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-primary text-primary-fg">
            <CalendarDays size={18} />
          </div>
          <div>
            <div className="text-sm font-semibold">Timetable Engine</div>
            <div className="truncate text-xs text-muted">{user?.institution?.name}</div>
          </div>
        </div>
        <nav className="space-y-4 overflow-y-auto pb-6" style={{ maxHeight: "calc(100vh - 110px)" }}>
          {groups.map((g) => (
          <div key={g} className="space-y-1">
          {g && <div className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted">{g}</div>}
          {items.filter((i) => i.group === g).map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              onClick={() => setOpen(false)}
              className={({ isActive }) =>
                clsx(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
                  isActive ? "bg-primary/10 text-primary" : "text-muted hover:bg-surface-2 hover:text-fg",
                )
              }
            >
              <Icon size={18} /> {label}
            </NavLink>
          ))}
          </div>
          ))}
        </nav>
      </aside>
      {open && <div className="fixed inset-0 z-20 bg-black/40 md:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-16 items-center gap-1 border-b border-border bg-surface/80 px-3 backdrop-blur sm:gap-3 md:px-8">
          <button className="rounded-lg p-2 hover:bg-surface-2 md:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            ☰
          </button>
          <div className="flex-1" />
          {terms.length > 0 && (
            <select aria-label="Academic term" value={term?.id ?? ""} onChange={(e) => setTermId(e.target.value)}
              className="w-28 min-w-0 rounded-lg border border-border bg-surface px-2 py-1.5 text-sm sm:w-auto sm:max-w-64">
              {terms.map((t) => <option key={t.id} value={t.id}>{t.is_current ? "● " : ""}{t.name}</option>)}
            </select>
          )}
          <NotificationBell />
          <button onClick={toggle} className="rounded-lg p-2 text-muted hover:bg-surface-2" aria-label="Toggle theme">
            {dark ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <NavLink to="/profile" className="hidden rounded-lg px-2 py-1 text-right hover:bg-surface-2 sm:block" title="Profile and password">
            <div className="text-sm font-medium">{user?.full_name || user?.email}</div>
            <div className="text-xs text-muted">{user?.role}</div>
          </NavLink>
          <button onClick={logout} className="rounded-lg p-2 text-muted hover:bg-surface-2" aria-label="Sign out">
            <LogOut size={18} />
          </button>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 p-4 md:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}

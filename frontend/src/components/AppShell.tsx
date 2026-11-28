import clsx from "clsx";
import { BookOpen, Building2, CalendarDays, DoorOpen, GraduationCap, LayoutDashboard, LogOut, Moon, Sun, Users, Wand2 } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth, type Role } from "../lib/auth";
import { useTheme } from "../lib/theme";

const NAV: { to: string; label: string; icon: typeof LayoutDashboard; roles: Role[] }[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, roles: ["ADMIN", "FACULTY", "STUDENT"] },
  { to: "/timetables", label: "Timetables", icon: CalendarDays, roles: ["ADMIN", "FACULTY", "STUDENT"] },
  { to: "/generate", label: "Generate", icon: Wand2, roles: ["ADMIN"] },
  { to: "/departments", label: "Departments", icon: Building2, roles: ["ADMIN"] },
  { to: "/batches", label: "Batches", icon: GraduationCap, roles: ["ADMIN"] },
  { to: "/faculty", label: "Faculty", icon: Users, roles: ["ADMIN"] },
  { to: "/rooms", label: "Rooms", icon: DoorOpen, roles: ["ADMIN"] },
  { to: "/courses", label: "Courses", icon: BookOpen, roles: ["ADMIN"] },
];

export default function AppShell() {
  const { user, logout } = useAuth();
  const { dark, toggle } = useTheme();
  const [open, setOpen] = useState(false);
  const items = NAV.filter((n) => user && n.roles.includes(user.role));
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
        <nav className="space-y-1">
          {items.map(({ to, label, icon: Icon }) => (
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
        </nav>
      </aside>
      {open && <div className="fixed inset-0 z-20 bg-black/40 md:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-16 items-center gap-3 border-b border-border bg-surface/80 px-4 backdrop-blur md:px-8">
          <button className="rounded-lg p-2 hover:bg-surface-2 md:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            ☰
          </button>
          <div className="flex-1" />
          <button onClick={toggle} className="rounded-lg p-2 text-muted hover:bg-surface-2" aria-label="Toggle theme">
            {dark ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          <div className="hidden text-right sm:block">
            <div className="text-sm font-medium">{user?.full_name || user?.email}</div>
            <div className="text-xs text-muted">{user?.role}</div>
          </div>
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

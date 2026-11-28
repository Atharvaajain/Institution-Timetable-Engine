import { useQuery } from "@tanstack/react-query";
import { BookOpen, CalendarCheck, DoorOpen, GraduationCap, Users } from "lucide-react";
import { Badge, Card, Stat } from "../components/ui";
import { api, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";

type Term = { id: string; name: string; start_date: string; end_date: string; is_current: boolean };
type Summary = { batches: number; subgroups: number; assignments: number; weekly_sessions: number; shifts: number };
type Job = { id: string; status: string; created_at: string; result: { stats?: { wall_time?: number } } };

const count = (path: string) => api<Page<unknown>>(`${path}?page_size=1`).then((p) => p.count);

export default function Dashboard() {
  const { user } = useAuth();
  const isAdmin = user?.role === "ADMIN";
  const terms = useQuery({ queryKey: ["terms"], queryFn: () => api<Page<Term>>("/terms/") });
  const term = terms.data?.results.find((t) => t.is_current) ?? terms.data?.results[0];
  const summary = useQuery({ queryKey: ["summary", term?.id], enabled: !!term, queryFn: () => api<Summary>(`/terms/${term!.id}/summary/`) });
  const counts = useQuery({
    queryKey: ["counts"],
    queryFn: async () => ({ faculty: await count("/faculty/"), rooms: await count("/rooms/"), courses: await count("/courses/") }),
  });
  const jobs = useQuery({ queryKey: ["jobs"], enabled: isAdmin, queryFn: () => api<Page<Job>>("/generation-jobs/?page_size=5") });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Welcome back{user?.full_name ? `, ${user.full_name.split(" ")[0]}` : ""}</h1>
        <p className="text-sm text-muted">
          {term ? <>Current term: <span className="font-medium text-fg">{term.name}</span> ({term.start_date} → {term.end_date})</> : "No academic term configured yet."}
        </p>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Batches" value={summary.data?.batches ?? "—"} hint={summary.data ? `${summary.data.subgroups} lab groups` : undefined} icon={<GraduationCap size={18} />} />
        <Stat label="Faculty" value={counts.data?.faculty ?? "—"} icon={<Users size={18} />} />
        <Stat label="Rooms & labs" value={counts.data?.rooms ?? "—"} icon={<DoorOpen size={18} />} />
        <Stat label="Weekly sessions" value={summary.data?.weekly_sessions ?? "—"} hint={summary.data ? `${summary.data.assignments} assignments · ${counts.data?.courses ?? "…"} courses` : undefined} icon={<BookOpen size={18} />} />
      </div>
      {isAdmin && (
        <Card title="Recent generation runs" action={<CalendarCheck size={16} className="text-muted" />}>
          {jobs.data?.results.length ? (
            <ul className="divide-y divide-border">
              {jobs.data.results.map((j) => (
                <li key={j.id} className="flex items-center justify-between py-2 text-sm">
                  <span className="text-muted">{new Date(j.created_at).toLocaleString()}</span>
                  <span className="flex items-center gap-3">
                    {j.result?.stats?.wall_time !== undefined && <span className="text-xs text-muted">{j.result.stats.wall_time}s</span>}
                    <Badge tone={j.status === "SUCCEEDED" ? "success" : ["QUEUED", "RUNNING"].includes(j.status) ? "warning" : "danger"}>{j.status}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">No timetable has been generated yet.</p>
          )}
        </Card>
      )}
    </div>
  );
}

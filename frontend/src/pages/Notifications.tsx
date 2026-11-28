import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, CheckCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge, Button, Empty, PageHeader, Spinner } from "../components/ui";
import { api, type Page } from "../lib/api";
import type { Row } from "../components/ResourcePage";

export function NotificationBell() {
  const q = useQuery({ queryKey: ["unread"], queryFn: () => api<{ count: number }>("/notifications/unread-count/"), refetchInterval: 60_000 });
  return (
    <Link to="/notifications" className="relative rounded-lg p-2 text-muted hover:bg-surface-2" aria-label="Notifications">
      <Bell size={18} />
      {!!q.data?.count && <span className="absolute -right-0.5 -top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-danger px-1 text-[10px] font-semibold text-white">{q.data.count}</span>}
    </Link>
  );
}

export default function Notifications() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["/notifications/"], queryFn: () => api<Page<Row>>("/notifications/?page_size=100") });
  const done = () => { qc.invalidateQueries({ queryKey: ["/notifications/"] }); qc.invalidateQueries({ queryKey: ["unread"] }); };
  const readAll = useMutation({ mutationFn: () => api("/notifications/read-all/", { method: "POST" }), onSuccess: done });
  const read = useMutation({ mutationFn: (id: string) => api(`/notifications/${id}/read/`, { method: "POST" }), onSuccess: done });
  return (
    <div>
      <PageHeader title="Notifications" description="Timetable changes, substitutions and leave decisions."
        actions={<Button variant="ghost" onClick={() => readAll.mutate()}><CheckCheck size={16} /> Mark all read</Button>} />
      {q.isLoading ? <Spinner /> : !q.data?.results.length ? <Empty title="You're all caught up" /> : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-surface">
          {q.data.results.map((n) => (
            <li key={n.id} className={`flex gap-3 p-4 ${n.read_at ? "opacity-70" : ""}`}>
              <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-primary"}`} />
              <div className="flex-1">
                <div className="flex flex-wrap items-center gap-2 text-sm font-medium">{n.title} <Badge>{n.kind.replace("_", " ").toLowerCase()}</Badge></div>
                {n.body && <p className="mt-0.5 text-sm text-muted">{n.body}</p>}
                <p className="mt-1 text-xs text-muted">{new Date(n.created_at).toLocaleString()}</p>
              </div>
              {!n.read_at && <button className="text-xs text-primary" onClick={() => read.mutate(n.id)}>Mark read</button>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

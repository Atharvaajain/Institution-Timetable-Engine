import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, CalendarClock, ChevronLeft, ChevronRight, Clock4, Send } from "lucide-react";
import { useState } from "react";
import type { Row } from "../components/ResourcePage";
import DownloadButton from "../components/DownloadButton";
import { SessionLine, StatusBadge } from "../components/SessionDetails";
import TimetableGrid, { type Entry } from "../components/TimetableGrid";
import { Alert, Badge, Button, Card, Empty, errorText, Input, Modal, PageHeader, Spinner, Stat } from "../components/ui";
import { useToast } from "../components/Toast";
import { api, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useList } from "../lib/term";
import { DAY_NAMES, fmtMin } from "../lib/theme";
import { AvailabilityEditor } from "./resources";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const monday = (d: Date) => { const x = new Date(d); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; };

function SessionModal({ s, onClose }: { s: Entry; onClose: () => void }) {
  const fac = useList<Row>("/faculty/");
  const rooms = useList<Row>("/rooms/");
  const room = (rooms.data ?? []).find((r) => r.id === s.room);
  return (
    <Modal title={`${s.course_code} · ${s.course_name}`} onClose={onClose}>
      <dl className="space-y-2 text-sm">
        <div className="flex items-center gap-2">{s.date} · {fmtMin(s.start_min)}–{fmtMin(s.end_min)} <StatusBadge status={s.status} /></div>
        {s.note && <Alert tone="warning">{s.note}</Alert>}
        <div><dt className="text-xs text-muted">Room</dt><dd>{room ? `${room.code} · ${room.name}${room.building ? `, ${room.building}` : ""}${room.floor ? `, floor ${room.floor}` : ""}` : s.room_code ?? "—"}</dd></div>
        <div><dt className="text-xs text-muted">Faculty</dt>{s.faculty.map((f) => { const x = (fac.data ?? []).find((y) => y.id === f.id); return <dd key={f.id}>{f.name}{x?.email ? ` · ${x.email}` : ""}</dd>; })}</div>
        <div><dt className="text-xs text-muted">Batches</dt><dd>{s.batches.map((b) => b.name).join(", ")}</dd></div>
      </dl>
    </Modal>
  );
}

function CalendarSubscribe() {
  const [url, setUrl] = useState("");
  const m = useMutation({ mutationFn: () => api<{ path: string }>("/me/calendar-token/", { method: "POST" }), onSuccess: (d) => setUrl(`${window.location.origin}${d.path}`) });
  return url ? (
    <div className="flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs">
      <span className="max-w-72 truncate font-mono">{url}</span>
      <button className="text-primary" onClick={() => navigator.clipboard?.writeText(url)}>Copy</button>
    </div>
  ) : <Button variant="ghost" className="border border-border" onClick={() => m.mutate()} title="Private link for Google/Apple/Outlook calendar; creating a new one disables the old link">Subscribe in calendar app</Button>;
}

export function MySchedule() {
  const [start, setStart] = useState(() => monday(new Date()));
  const [open, setOpen] = useState<Entry | null>(null);
  const end = new Date(start); end.setDate(end.getDate() + 6);
  const q = useQuery({ queryKey: ["me-schedule", iso(start)], queryFn: () => api<{ sessions: Entry[]; holidays: Row[]; detail?: string }>(`/me/schedule/?from=${iso(start)}&to=${iso(end)}`) });
  const shift = (days: number) => setStart((s) => { const x = new Date(s); x.setDate(x.getDate() + days); return x; });
  const days = Array.from({ length: 7 }, (_, i) => { const d = new Date(start); d.setDate(d.getDate() + i); return d; });
  const sessions = q.data?.sessions ?? [];
  const holidays = new Map((q.data?.holidays ?? []).map((h) => [h.date, h.name]));
  const rows = days.filter((d) => d.getDay() !== 0 || sessions.some((s) => s.date === iso(d)))
    .map((d) => ({ key: iso(d), label: `${DAY_NAMES[d.getDay() || 7]} ${d.getDate()}`, sublabel: holidays.get(iso(d)) ?? (iso(d) === iso(new Date()) ? "Today" : undefined) }));
  return (
    <div>
      <PageHeader title="My timetable" description="Your actual schedule, including substitutions, room changes and holidays."
        actions={<>
          <Button variant="ghost" onClick={() => shift(-7)} aria-label="Previous week"><ChevronLeft size={16} /></Button>
          <Button variant="ghost" onClick={() => setStart(monday(new Date()))}>This week</Button>
          <Button variant="ghost" onClick={() => shift(7)} aria-label="Next week"><ChevronRight size={16} /></Button>
          <DownloadButton path={`/exports/schedule.ics?from=${iso(start)}`} name="timetable.ics" label=".ics" />
          <CalendarSubscribe />
        </>} />
      <p className="mb-3 text-sm text-muted">{iso(start)} → {iso(end)}</p>
      {q.isLoading ? <Spinner /> : q.error ? <Alert>{errorText(q.error)}</Alert> : q.data?.detail ? <Alert tone="warning">{q.data.detail}</Alert> : !sessions.length ? (
        <Empty title="No classes this week">Nothing is published for this week yet.</Empty>
      ) : (
        <TimetableGrid rows={rows} entries={sessions} rowOf={(e) => e.date!} onSelect={setOpen}
          meta={(e) => `${e.room_code ?? "—"} · ${e.faculty.map((f) => f.name.replace(/^Dr\. /, "")).join(", ")}`} />
      )}
      {open && <SessionModal s={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

export function PortalHome() {
  const { user } = useAuth();
  const q = useQuery({ queryKey: ["me-summary"], queryFn: () => api<Row>("/me/summary/"), refetchInterval: 120_000 });
  const [open, setOpen] = useState<Entry | null>(null);
  if (q.isLoading) return <Spinner />;
  if (q.error) return <Alert>{errorText(q.error)}</Alert>;
  const d = q.data!;
  const next: Entry | null = d.next;
  const isFaculty = user?.role === "FACULTY";
  const changes: Entry[] = isFaculty ? d.upcoming_substitutions ?? [] : d.changes ?? [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Hello{user?.full_name ? `, ${user.full_name.split(" ")[0]}` : ""}</h1>
        <p className="text-sm text-muted">{new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</p>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Stat label="Classes today" value={(d.today as Entry[]).filter((s) => !["CANCELLED", "MOVED_AWAY", "COVERED"].includes(s.status ?? "")).length} icon={<CalendarClock size={18} />} />
        <Stat label={isFaculty ? "Periods this week" : "Upcoming changes"} value={isFaculty ? d.week_load?.periods ?? 0 : changes.length}
          hint={isFaculty ? `${d.week_load?.substitutions ?? 0} substitution(s) · ${d.pending_leaves ?? 0} leave request(s) pending` : undefined} icon={<Clock4 size={18} />} />
        <Stat label="Unread notifications" value={d.unread} icon={<BellRing size={18} />} />
      </div>
      {next && (
        <Card title="Next class">
          <SessionLine s={next} onClick={() => setOpen(next)} />
        </Card>
      )}
      <Card title="Today">
        {!(d.today as Entry[]).length ? <p className="text-sm text-muted">No classes today.</p> : (
          <div className="space-y-2">{(d.today as Entry[]).map((s) => <SessionLine key={(s as Row).key} s={s} onClick={() => setOpen(s)} />)}</div>
        )}
      </Card>
      {isFaculty && d.week_load && Object.keys(d.week_load.by_day).length > 0 && (
        <Card title="Teaching load this week (periods)">
          <div className="flex items-end gap-3">
            {Object.entries(d.week_load.by_day as Record<string, number>).map(([day, n]) => (
              <div key={day} className="flex flex-1 flex-col items-center gap-1 text-xs">
                <span className="tabular-nums">{n}</span>
                <div className="w-full rounded-t bg-primary/70" style={{ height: `${Math.max(6, n * 16)}px` }} />
                <span className="text-muted">{DAY_NAMES[new Date(day + "T00:00").getDay() || 7]}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
      {changes.length > 0 && (
        <Card title={isFaculty ? "Classes you are covering" : "Changes in the next two weeks"}>
          <div className="space-y-2">{changes.map((s) => <SessionLine key={(s as Row).key} s={s} onClick={() => setOpen(s)} />)}</div>
        </Card>
      )}
      {open && <SessionModal s={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

export function MyLeave() {
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: ["/leave-requests/"], queryFn: () => api<Page<Row>>("/leave-requests/?page_size=100").then((p) => p.results) });
  const [f, setF] = useState({ start_date: iso(new Date()), end_date: iso(new Date()), reason: "" });
  const create = useMutation({ mutationFn: () => api("/leave-requests/", { method: "POST", json: f }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["/leave-requests/"] }); toast("Leave request sent to your coordinator."); setF({ ...f, reason: "" }); } });
  const cancel = useMutation({ mutationFn: (id: string) => api(`/leave-requests/${id}/cancel/`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["/leave-requests/"] }); toast("Leave request cancelled."); }, onError: (e) => toast(errorText(e), "error") });
  const tone = (s: string) => (s === "APPROVED" ? "success" : s === "PENDING" ? "warning" : s === "REJECTED" ? "danger" : "neutral");
  return (
    <div>
      <PageHeader title="Leave requests" description="Your coordinator reviews requests and arranges cover for your classes." />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Request leave">
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
            <Input label="From" type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} required />
            <Input label="To" type="date" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} required />
            <Input label="Reason" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} required />
            <Button type="submit" className="w-full" disabled={create.isPending}><Send size={14} /> Submit request</Button>
            {create.error && <Alert>{errorText(create.error)}</Alert>}
          </form>
        </Card>
        <div className="lg:col-span-2">
          {list.isLoading ? <Spinner /> : !(list.data ?? []).length ? <Empty title="No leave requests yet" /> : (
            <ul className="divide-y divide-border rounded-xl border border-border bg-surface">
              {list.data!.map((l) => (
                <li key={l.id} className="flex items-center gap-3 p-4 text-sm">
                  <div className="flex-1">
                    <div className="font-medium">{l.start_date} → {l.end_date}</div>
                    <div className="text-xs text-muted">{l.reason}{l.review_note ? ` · Coordinator: ${l.review_note}` : ""}</div>
                  </div>
                  <Badge tone={tone(l.status)}>{l.status}</Badge>
                  {["PENDING", "APPROVED"].includes(l.status) && l.end_date >= iso(new Date()) && <Button variant="ghost" onClick={() => cancel.mutate(l.id)}>Cancel</Button>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

export function MyAvailability() {
  const { user } = useAuth();
  return (
    <div>
      <PageHeader title="Availability & preferences" description="Used by the timetable generator: unavailable times are never scheduled; preferences are optimised." />
      {user?.faculty_id ? <Card><AvailabilityEditor facultyId={user.faculty_id} /></Card> : <Alert tone="warning">Your account is not linked to a faculty record.</Alert>}
    </div>
  );
}

export function Electives() {
  const q = useQuery({ queryKey: ["me-electives"], queryFn: () => api<Row[]>("/me/electives/") });
  return (
    <div>
      <PageHeader title="Electives" description="Options in each group run at the same time; you attend the one you enrolled in." />
      {q.isLoading ? <Spinner /> : !(q.data ?? []).length ? <Empty title="No electives for your batch" /> : (
        <div className="grid gap-4 md:grid-cols-2">
          {q.data!.map((g) => (
            <Card key={g.id} title={g.name}>
              <ul className="space-y-2 text-sm">
                {g.options.map((o: Row) => (
                  <li key={o.course_code} className="rounded-lg border border-border p-3">
                    <div className="font-medium">{o.course_code} · {o.course_name}</div>
                    <div className="text-xs text-muted">{o.faculty.join(", ")} · {o.sessions_per_week} session(s)/week</div>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

export function Directory() {
  const fac = useList<Row>("/faculty/", { is_active: "true" });
  const rooms = useList<Row>("/rooms/", { is_active: "true" });
  const [tab, setTab] = useState<"faculty" | "rooms">("faculty");
  return (
    <div>
      <PageHeader title="Directory" description="Faculty contacts and classroom locations." />
      <div className="mb-4 flex gap-1 rounded-lg border border-border bg-surface p-1 sm:w-64">
        {(["faculty", "rooms"] as const).map((t) => <button key={t} onClick={() => setTab(t)} className={`flex-1 rounded-md px-3 py-1.5 text-sm capitalize ${tab === t ? "bg-primary text-primary-fg" : "text-muted"}`}>{t}</button>)}
      </div>
      {(tab === "faculty" ? fac : rooms).isLoading ? <Spinner /> : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <tbody className="divide-y divide-border">
              {tab === "faculty" ? (fac.data ?? []).map((f) => (
                <tr key={f.id}><td className="px-4 py-2.5 font-medium">{f.full_name}</td><td className="px-4 text-muted">{f.designation}</td><td className="px-4">{f.email || "—"}</td></tr>
              )) : (rooms.data ?? []).map((r) => (
                <tr key={r.id}><td className="px-4 py-2.5 font-medium">{r.code}</td><td className="px-4">{r.name}</td><td className="px-4 text-muted">{[r.building, r.floor && `floor ${r.floor}`].filter(Boolean).join(", ")}</td><td className="px-4"><Badge>{r.room_type}</Badge></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

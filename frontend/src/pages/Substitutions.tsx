import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarX2, Check, UserPlus, X } from "lucide-react";
import { useState } from "react";
import type { Row } from "../components/ResourcePage";
import { SessionLine, StatusBadge } from "../components/SessionDetails";
import TimetableGrid, { type Entry } from "../components/TimetableGrid";
import { Alert, Badge, Button, Card, Empty, errorText, Input, Modal, PageHeader, Select, Spinner } from "../components/ui";
import { useToast } from "../components/Toast";
import { api, type Page } from "../lib/api";
import { useList } from "../lib/term";
import { fmtMin } from "../lib/theme";

const today = () => new Date().toISOString().slice(0, 10);
type Session = Entry & { key: string; entry: string; date: string; override: string | null; resolved?: boolean };

function useInvalidate() {
  const qc = useQueryClient();
  return () => ["affected", "/overrides/", "effective", "/leave-requests/"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
}

function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const data = (error as { data?: Row }).data;
  return <Alert>{String(data?.detail ?? errorText(error))}{data?.violations?.length > 0 && <ul className="mt-1 list-disc pl-4">{data!.violations.map((v: string, i: number) => <li key={i}>{v}</li>)}</ul>}</Alert>;
}

export function ResolveDialog({ s, leave, onClose }: { s: Session; leave?: string; onClose: () => void }) {
  const [tab, setTab] = useState<"substitute" | "room" | "move" | "cancel">("substitute");
  const [target, setTarget] = useState(s.date);
  const [reason, setReason] = useState(leave ? "Faculty absent" : "");
  const invalidate = useInvalidate();
  const toast = useToast();
  const q = (tool: string, extra = "") => api<Row>(`/substitutions/${tool}/?entry=${s.entry}&date=${s.date}${extra}`);
  const sugg = useQuery({ queryKey: ["suggest", s.key], enabled: tab === "substitute", queryFn: () => q("suggest") });
  const rooms = useQuery({ queryKey: ["free-rooms", s.key], enabled: tab === "room", queryFn: () => q("free-rooms") as unknown as Promise<Row[]> });
  const slots = useQuery({ queryKey: ["free-slots", s.key, target], enabled: tab === "move" && !!target, queryFn: () => q("free-slots", `&target_date=${target}`) as unknown as Promise<Row[]>, retry: false });
  const create = useMutation({
    mutationFn: (body: Row) => api("/overrides/", { method: "POST", json: { entry: s.entry, date: s.date, reason, leave, ...body } }),
    onSuccess: (_d, body) => { invalidate(); toast(`${s.course_code} on ${s.date}: ${{ SUBSTITUTE: "substitute assigned", ROOM_CHANGE: "room changed", MOVE: "rescheduled", CANCEL: "cancelled" }[body.kind as string]}. Students and faculty were notified.`); onClose(); },
  });
  return (
    <Modal title={`${s.course_code} · ${s.date} ${fmtMin(s.start_min)}–${fmtMin(s.end_min)}`} onClose={onClose} wide>
      <div className="space-y-4">
        <p className="text-sm text-muted">{s.course_name} for {s.batches.map((b) => b.name).join(", ")} in {s.room_code ?? "—"}, taught by {s.faculty.map((f) => f.name).join(", ")}.
          Changes apply to this date only; the published timetable is not modified.</p>
        <div className="flex flex-wrap gap-1 rounded-lg border border-border p-1">
          {(["substitute", "room", "move", "cancel"] as const).map((t) => (
            <button key={t} onClick={() => setTab(t)} className={`flex-1 rounded-md px-3 py-1.5 text-sm capitalize ${tab === t ? "bg-primary text-primary-fg" : "text-muted"}`}>{t === "room" ? "Change room" : t === "move" ? "Reschedule" : t}</button>
          ))}
        </div>
        <Input label="Reason (sent to students and faculty)" value={reason} onChange={(e) => setReason(e.target.value)} />
        {tab === "substitute" && (sugg.isLoading ? <Spinner label="Ranking available faculty…" /> : sugg.error ? <ErrorBox error={sugg.error} /> : (
          <ul className="max-h-96 space-y-2 overflow-y-auto">
            {(sugg.data?.candidates ?? []).map((c: Row) => (
              <li key={c.faculty} className={`flex items-center gap-3 rounded-lg border border-border p-3 text-sm ${c.eligible ? "" : "opacity-60"}`}>
                <div className="flex-1">
                  <div className="font-medium">{c.name} <span className="text-xs text-muted">{c.designation}</span></div>
                  <div className="text-xs text-muted">{c.reasons.join(" · ")}</div>
                  {c.blockers.length > 0 && <div className="text-xs text-danger">Not available: {c.blockers.join(", ")}</div>}
                </div>
                {c.eligible && <Badge tone="success">score {c.score}</Badge>}
                <Button disabled={!c.eligible || create.isPending} onClick={() => create.mutate({ kind: "SUBSTITUTE", substitute_faculty: c.faculty })}><UserPlus size={14} /> Assign</Button>
              </li>
            ))}
          </ul>
        ))}
        {tab === "room" && (rooms.isLoading ? <Spinner /> : rooms.error ? <ErrorBox error={rooms.error} /> : !(rooms.data ?? []).length ? <Empty title="No suitable room is free at this time" /> : (
          <ul className="grid gap-2 sm:grid-cols-2">
            {rooms.data!.map((r) => (
              <li key={r.id}><button className="w-full rounded-lg border border-border p-3 text-left text-sm hover:bg-surface-2" onClick={() => create.mutate({ kind: "ROOM_CHANGE", new_room: r.id })}>
                <div className="font-medium">{r.code}</div><div className="text-xs text-muted">{r.name} · {r.building} · {r.capacity} seats</div></button></li>
            ))}
          </ul>
        ))}
        {tab === "move" && (
          <div className="space-y-3">
            <Input label="Move to date" type="date" value={target} min={today()} onChange={(e) => setTarget(e.target.value)} />
            {slots.isLoading ? <Spinner label="Checking batch, faculty and room availability…" /> : slots.error ? <ErrorBox error={slots.error} /> : !(slots.data ?? []).length ? <Empty title="No clash-free slot on this date" /> : (
              <div className="flex flex-wrap gap-2">
                {slots.data!.map((x) => (
                  <Button key={x.start_min} variant="ghost" className="border border-border" onClick={() => create.mutate({ kind: "MOVE", new_date: target, new_start_min: x.start_min, new_room: x.room?.id })}>
                    {x.label}{x.room ? ` · ${x.room.code}` : ""}
                  </Button>
                ))}
              </div>
            )}
          </div>
        )}
        {tab === "cancel" && <Button variant="danger" disabled={create.isPending} onClick={() => create.mutate({ kind: "CANCEL" })}><CalendarX2 size={14} /> Cancel this class on {s.date}</Button>}
        <ErrorBox error={create.error} />
      </div>
    </Modal>
  );
}

function AbsenceForm() {
  const faculty = useList<Row>("/faculty/", { is_active: "true" });
  const [f, setF] = useState({ faculty: "", start_date: today(), end_date: today(), from: "", to: "", reason: "" });
  const invalidate = useInvalidate();
  const toast = useToast();
  const toMin = (t: string) => (t ? Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5)) : null);
  const m = useMutation({
    mutationFn: () => api("/leave-requests/", { method: "POST", json: { faculty: f.faculty, start_date: f.start_date, end_date: f.end_date,
      start_min: toMin(f.from), end_min: toMin(f.to), reason: f.reason } }),
    onSuccess: () => { invalidate(); toast("Absence recorded. Select it to see the affected classes."); setF({ ...f, faculty: "", reason: "" }); },
  });
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
      <Select label="Absent faculty member" value={f.faculty} onChange={(e) => setF({ ...f, faculty: e.target.value })} required>
        <option value="">Choose…</option>
        {(faculty.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.full_name}</option>)}
      </Select>
      <div className="grid grid-cols-2 gap-2">
        <Input label="From" type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} required />
        <Input label="To" type="date" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} required />
        <Input label="Start time (partial day)" type="time" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />
        <Input label="End time" type="time" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />
      </div>
      <Input label="Reason" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
      <Button type="submit" disabled={m.isPending} className="w-full">Record absence</Button>
      <ErrorBox error={m.error} />
    </form>
  );
}

export default function Substitutions() {
  const [date, setDate] = useState(today());
  const [leave, setLeave] = useState<Row | null>(null);
  const [resolving, setResolving] = useState<Session | null>(null);
  const invalidate = useInvalidate();
  const toast = useToast();
  const leaves = useQuery({ queryKey: ["/leave-requests/"], queryFn: () => api<Page<Row>>("/leave-requests/?page_size=50").then((p) => p.results) });
  const affected = useQuery({ queryKey: ["affected", leave?.id], enabled: !!leave, queryFn: () => api<Session[]>(`/leave-requests/${leave!.id}/affected/`) });
  const overrides = useQuery({ queryKey: ["/overrides/", date], queryFn: () => api<Page<Row>>(`/overrides/?status=ACTIVE&date__gte=${date}&page_size=100`).then((p) => p.results) });
  const day = useQuery({ queryKey: ["effective", date], queryFn: () => api<{ sessions: Session[]; holidays: Row[] }>(`/effective-schedule/?from=${date}&to=${date}`) });
  const rooms = useList<Row>("/rooms/");
  const review = useMutation({ mutationFn: ({ id, ok }: { id: string; ok: boolean }) => api(`/leave-requests/${id}/${ok ? "approve" : "reject"}/`, { method: "POST" }),
    onSuccess: (_d, { ok }) => { invalidate(); toast(ok ? "Leave approved." : "Leave rejected."); } });
  const revoke = useMutation({ mutationFn: (id: string) => api(`/overrides/${id}/revoke/`, { method: "POST" }),
    onSuccess: () => { invalidate(); toast("Change revoked; the class is back to the regular timetable."); }, onError: (e) => toast(errorText(e), "error") });
  const pending = (leaves.data ?? []).filter((l) => l.status === "PENDING");
  const approved = (leaves.data ?? []).filter((l) => l.status === "APPROVED" && l.end_date >= today());
  const daySessions = day.data?.sessions ?? [];
  const roomRows = [...new Set(daySessions.map((s) => s.room ?? "none"))].map((id) => ({ key: id, label: (rooms.data ?? []).find((r) => r.id === id)?.code ?? "No room" }))
    .sort((a, b) => a.label.localeCompare(b.label));
  return (
    <div className="space-y-6">
      <PageHeader title="Substitutions" description="Handle absences day by day. Every change is validated and is specific to one date." />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6">
          <Card title="Record an emergency absence"><AbsenceForm /></Card>
          <Card title={`Leave requests (${pending.length} pending)`}>
            {leaves.isLoading ? <Spinner /> : (
              <ul className="space-y-2 text-sm">
                {pending.map((l) => (
                  <li key={l.id} className="rounded-lg border border-border p-3">
                    <div className="font-medium">{l.faculty_name}</div>
                    <div className="text-xs text-muted">{l.start_date} → {l.end_date}{l.start_min != null ? ` · ${fmtMin(l.start_min)}–${fmtMin(l.end_min)}` : ""} · {l.reason}</div>
                    <div className="mt-2 flex gap-2">
                      <Button onClick={() => review.mutate({ id: l.id, ok: true })}><Check size={14} /> Approve</Button>
                      <Button variant="ghost" onClick={() => review.mutate({ id: l.id, ok: false })}><X size={14} /> Reject</Button>
                    </div>
                  </li>
                ))}
                {approved.map((l) => (
                  <li key={l.id}>
                    <button onClick={() => setLeave(l)} className={`w-full rounded-lg border p-3 text-left hover:bg-surface-2 ${leave?.id === l.id ? "border-primary" : "border-border"}`}>
                      <div className="flex items-center justify-between font-medium">{l.faculty_name} <Badge tone="warning">{l.source === "EMERGENCY" ? "Absent" : "On leave"}</Badge></div>
                      <div className="text-xs text-muted">{l.start_date} → {l.end_date} · {l.reason}</div>
                    </button>
                  </li>
                ))}
                {!pending.length && !approved.length && <li className="text-muted">No current absences.</li>}
              </ul>
            )}
            <ErrorBox error={review.error} />
          </Card>
        </div>
        <div className="min-w-0 space-y-6 lg:col-span-2">
          {leave && (
            <Card title={`Classes affected by ${leave.faculty_name}'s absence`}>
              {affected.isLoading ? <Spinner /> : !(affected.data ?? []).length ? <Empty title="No classes are affected" /> : (
                <ul className="space-y-2">
                  {affected.data!.map((s) => (
                    <li key={s.key} className="flex items-center gap-2">
                      <div className="flex-1"><SessionLine s={s} /></div>
                      {s.resolved ? <Badge tone="success">Handled</Badge> : <Button onClick={() => setResolving(s)}>Resolve</Button>}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
          <Card title="Day overview" action={<input type="date" className="rounded-lg border border-border bg-surface px-2 py-1 text-sm" value={date} onChange={(e) => setDate(e.target.value)} />}>
            {day.isLoading ? <Spinner /> : day.data?.holidays.length ? <Alert tone="warning">Holiday: {day.data.holidays[0].name}</Alert> : !daySessions.length ? (
              <Empty title="No classes on this date">Nothing is published for this date, or it is outside the term.</Empty>
            ) : (
              <>
                <p className="mb-2 text-xs text-muted">Click any class to substitute, change room, reschedule or cancel it for this date.</p>
                <TimetableGrid rows={roomRows} entries={daySessions} rowOf={(e) => e.room ?? "none"}
                  meta={(e) => `${e.batches.map((b) => b.name).join(", ")} · ${e.faculty.map((f) => f.name).join(", ")}`}
                  onSelect={(e) => {
                    const s = e as Session;
                    if (s.override || s.id.endsWith(":moved")) toast(`${s.course_code} already has a change on ${s.date}. Revoke it under "Active changes" to change it again.`, "error");
                    else setResolving(s);
                  }} />
              </>
            )}
          </Card>
          <Card title="Active changes from this date">
            {overrides.isLoading ? <Spinner /> : !(overrides.data ?? []).length ? <p className="text-sm text-muted">None.</p> : (
              <ul className="divide-y divide-border text-sm">
                {overrides.data!.map((o) => (
                  <li key={o.id} className="flex items-center gap-3 py-2">
                    <StatusBadge status={{ SUBSTITUTE: "SUBSTITUTED", ROOM_CHANGE: "ROOM_CHANGED", MOVE: "MOVED", CANCEL: "CANCELLED" }[o.kind as string]} />
                    <span className="flex-1">{o.label} · {o.date}{o.substitute_name ? ` → ${o.substitute_name}` : ""}{o.room_code ? ` → ${o.room_code}` : ""}
                      {o.new_date ? ` → ${o.new_date} ${fmtMin(o.new_start_min)}` : ""} {o.reason && <span className="text-muted">· {o.reason}</span>}</span>
                    <Button variant="ghost" onClick={() => revoke.mutate(o.id)}>Revoke</Button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
      {resolving && <ResolveDialog s={resolving} leave={leave?.id} onClose={() => setResolving(null)} />}
    </div>
  );
}

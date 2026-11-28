import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clock, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import ResourcePage, { type ResourceConfig, type Row } from "../components/ResourcePage";
import { Alert, Badge, Button, errorText, Modal, Select, Spinner } from "../components/ui";
import { useToast } from "../components/Toast";
import { api } from "../lib/api";
import { useList } from "../lib/term";
import { DAY_NAMES, fmtMin } from "../lib/theme";

const opt = (...xs: string[]) => xs.map((x) => ({ value: x, label: x.charAt(0) + x.slice(1).toLowerCase().replace(/_/g, " ") }));
const ROOM_TYPES = opt("LECTURE", "LAB", "SEMINAR", "TUTORIAL");
const yes = (v: unknown) => (v ? <Badge tone="success">Active</Badge> : <Badge>Inactive</Badge>);
const days = (d: number[] = []) => d.map((x) => DAY_NAMES[x]).join(" ");

export const terms: ResourceConfig = {
  title: "Terms", description: "Academic terms. Shifts, batches and timetables belong to a term.", path: "/terms/",
  fields: [{ name: "name", label: "Name", required: true }, { name: "start_date", label: "Start date", type: "date", required: true },
    { name: "end_date", label: "End date", type: "date", required: true }, { name: "is_current", label: "Current term", type: "checkbox" }],
  columns: [{ label: "Name", render: (r) => r.name }, { label: "Dates", render: (r) => `${r.start_date} → ${r.end_date}` },
    { label: "", render: (r) => r.is_current && <Badge tone="success">Current</Badge> }],
};

export const departments: ResourceConfig = {
  title: "Departments", description: "Department hierarchy (schools contain departments).", path: "/departments/",
  fields: [{ name: "name", label: "Name", required: true }, { name: "code", label: "Code", required: true },
    { name: "parent", label: "Parent department", type: "ref", ref: "/departments/" }],
  columns: [{ label: "Code", render: (r) => r.code }, { label: "Name", render: (r) => r.name },
    { label: "Parent", render: (r, l) => (r.parent ? l("/departments/", r.parent) : "—") }],
};

export const programs: ResourceConfig = {
  title: "Programs", path: "/programs/",
  fields: [{ name: "department", label: "Department", type: "ref", ref: "/departments/", required: true },
    { name: "name", label: "Name", required: true }, { name: "code", label: "Code", required: true },
    { name: "duration_semesters", label: "Semesters", type: "number" }],
  defaults: { duration_semesters: 8 },
  columns: [{ label: "Code", render: (r) => r.code }, { label: "Name", render: (r) => r.name },
    { label: "Department", render: (r, l) => l("/departments/", r.department) }],
};

export const rooms: ResourceConfig = {
  title: "Rooms", description: "Classrooms, laboratories and halls with capacity and features.", path: "/rooms/",
  fields: [{ name: "code", label: "Code", required: true }, { name: "name", label: "Name", required: true },
    { name: "building", label: "Building" }, { name: "floor", label: "Floor" },
    { name: "room_type", label: "Type", type: "select", options: ROOM_TYPES, required: true },
    { name: "capacity", label: "Capacity", type: "number", required: true },
    { name: "features", label: "Features", type: "tags", placeholder: "projector, computers" },
    { name: "department", label: "Owning department", type: "ref", ref: "/departments/" }, { name: "is_active", label: "Active", type: "checkbox" }],
  defaults: { room_type: "LECTURE", is_active: true, features: [] },
  rowActions: (r) => <RoomClosuresButton row={r} />,
  columns: [{ label: "Code", render: (r) => <span className="font-medium">{r.code}</span> }, { label: "Name", render: (r) => r.name },
    { label: "Type", render: (r) => <Badge>{r.room_type}</Badge> }, { label: "Capacity", render: (r) => r.capacity },
    { label: "Features", render: (r) => r.features.join(", ") || "—" }, { label: "Status", render: (r) => yes(r.is_active) }],
};

export const courses: ResourceConfig = {
  title: "Courses", path: "/courses/",
  fields: [{ name: "code", label: "Code", required: true }, { name: "name", label: "Name", required: true },
    { name: "department", label: "Department", type: "ref", ref: "/departments/" }, { name: "credits", label: "Credits", type: "number" },
    { name: "lecture_hours", label: "Lecture hours (L)", type: "number" }, { name: "tutorial_hours", label: "Tutorial hours (T)", type: "number" },
    { name: "lab_hours", label: "Lab hours (P)", type: "number" }, { name: "is_active", label: "Active", type: "checkbox" }],
  defaults: { credits: 3, lecture_hours: 3, tutorial_hours: 0, lab_hours: 0, is_active: true },
  columns: [{ label: "Code", render: (r) => <span className="font-medium">{r.code}</span> }, { label: "Name", render: (r) => r.name },
    { label: "L-T-P", render: (r) => `${r.lecture_hours}-${r.tutorial_hours}-${r.lab_hours}` }, { label: "Credits", render: (r) => r.credits },
    { label: "Status", render: (r) => yes(r.is_active) }],
};

export function AvailabilityEditor({ facultyId }: { facultyId: string }) {
  const list = useList<Row>("/faculty-availability/", { faculty: facultyId });
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ weekday: "1", start: "09:00", end: "12:00", kind: "UNAVAILABLE", note: "" });
  const toMin = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  const refresh = () => qc.invalidateQueries({ queryKey: ["/faculty-availability/"] });
  const add = useMutation({
    mutationFn: () => api("/faculty-availability/", { method: "POST", json: { faculty: facultyId, weekday: Number(form.weekday),
      start_min: toMin(form.start), end_min: toMin(form.end), kind: form.kind, note: form.note } }),
    onSuccess: () => { refresh(); toast("Availability rule added."); },
  });
  const del = useMutation({ mutationFn: (id: string) => api(`/faculty-availability/${id}/`, { method: "DELETE" }), onSuccess: () => { refresh(); toast("Rule removed."); } });
  const tone = { UNAVAILABLE: "danger", AVOID: "warning", PREFERRED: "success" } as const;
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">Times are clock times, so they apply across every shift this person teaches in.
        Unavailable is a hard rule; prefer-not and preferred are optimised.</p>
      {list.isLoading ? <Spinner /> : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {(list.data ?? []).length === 0 && <li className="p-3 text-sm text-muted">No availability rules — available whenever the shift runs.</li>}
          {(list.data ?? []).map((a) => (
            <li key={a.id} className="flex items-center justify-between p-3 text-sm">
              <span>{DAY_NAMES[a.weekday]} {fmtMin(a.start_min)}–{fmtMin(a.end_min)} {a.note && <span className="text-muted">· {a.note}</span>}</span>
              <span className="flex items-center gap-2">
                <Badge tone={tone[a.kind as keyof typeof tone]}>{a.kind}</Badge>
                <button className="text-danger" onClick={() => del.mutate(a.id)} aria-label="Remove">✕</button>
              </span>
            </li>
          ))}
        </ul>
      )}
      <form className="grid grid-cols-2 gap-2 sm:grid-cols-5" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
        <Select value={form.weekday} onChange={(e) => setForm({ ...form, weekday: e.target.value })}>
          {[1, 2, 3, 4, 5, 6, 7].map((d) => <option key={d} value={d}>{DAY_NAMES[d]}</option>)}
        </Select>
        <input type="time" className="rounded-lg border border-border bg-surface px-2 text-sm" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
        <input type="time" className="rounded-lg border border-border bg-surface px-2 text-sm" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        <Select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
          <option value="UNAVAILABLE">Unavailable</option><option value="AVOID">Prefer not</option><option value="PREFERRED">Preferred</option>
        </Select>
        <Button type="submit" disabled={add.isPending}>Add</Button>
      </form>
      {(add.error || del.error) && <Alert>{errorText(add.error || del.error)}</Alert>}
    </div>
  );
}

export function RoomClosures({ roomId }: { roomId: string }) {
  const list = useList<Row>("/room-unavailability/", { room: roomId });
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ weekday: "1", start: "08:00", end: "17:00", note: "" });
  const toMin = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  const refresh = () => qc.invalidateQueries({ queryKey: ["/room-unavailability/"] });
  const add = useMutation({
    mutationFn: () => api("/room-unavailability/", { method: "POST", json: { room: roomId, weekday: Number(form.weekday),
      start_min: toMin(form.start), end_min: toMin(form.end), note: form.note } }),
    onSuccess: () => { refresh(); toast("Room closure added. Regenerate or validate timetables to apply it."); },
  });
  const del = useMutation({ mutationFn: (id: string) => api(`/room-unavailability/${id}/`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast("Closure removed."); } });
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">Weekly times this room cannot be used (maintenance, reserved hours). The generator never schedules
        classes then, editing and substitutions will not offer the room, and validation flags existing classes.</p>
      {list.isLoading ? <Spinner /> : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {(list.data ?? []).length === 0 && <li className="p-3 text-sm text-muted">Always available while classes run.</li>}
          {(list.data ?? []).map((a) => (
            <li key={a.id} className="flex items-center justify-between p-3 text-sm">
              <span>{DAY_NAMES[a.weekday]} {fmtMin(a.start_min)}–{fmtMin(a.end_min)} {a.note && <span className="text-muted">· {a.note}</span>}</span>
              <button className="text-danger" onClick={() => del.mutate(a.id)} aria-label="Remove">✕</button>
            </li>
          ))}
        </ul>
      )}
      <form className="grid grid-cols-2 gap-2 sm:grid-cols-5" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
        <Select value={form.weekday} onChange={(e) => setForm({ ...form, weekday: e.target.value })} aria-label="Day">
          {[1, 2, 3, 4, 5, 6, 7].map((d) => <option key={d} value={d}>{DAY_NAMES[d]}</option>)}
        </Select>
        <input type="time" aria-label="From" className="rounded-lg border border-border bg-surface px-2 text-sm" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
        <input type="time" aria-label="To" className="rounded-lg border border-border bg-surface px-2 text-sm" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} />
        <input aria-label="Reason" placeholder="Reason" className="rounded-lg border border-border bg-surface px-2 text-sm" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        <Button type="submit" disabled={add.isPending}>Add</Button>
      </form>
      {(add.error || del.error) && <Alert>{errorText(add.error || del.error)}</Alert>}
    </div>
  );
}

function RoomClosuresButton({ row }: { row: Row }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-fg" aria-label="Unavailable times" title="Unavailable times" onClick={() => setOpen(true)}>
        <Clock size={15} />
      </button>
      {open && <Modal title={`Unavailable times · ${row.code}`} onClose={() => setOpen(false)}><RoomClosures roomId={row.id} /></Modal>}
    </>
  );
}

function AvailabilityButton({ row }: { row: Row }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-fg" aria-label="Availability" title="Availability" onClick={() => setOpen(true)}>
        <Clock size={15} />
      </button>
      {open && <Modal title={`Availability · ${row.full_name}`} onClose={() => setOpen(false)}><AvailabilityEditor facultyId={row.id} /></Modal>}
    </>
  );
}

export const faculty: ResourceConfig = {
  title: "Faculty", path: "/faculty/",
  fields: [{ name: "employee_code", label: "Employee code", required: true }, { name: "full_name", label: "Full name", required: true },
    { name: "email", label: "Email", type: "email" }, { name: "phone", label: "Phone" },
    { name: "department", label: "Department", type: "ref", ref: "/departments/" }, { name: "designation", label: "Designation" },
    { name: "max_periods_per_day", label: "Max periods / day", type: "number" }, { name: "max_periods_per_week", label: "Max periods / week", type: "number" },
    { name: "max_consecutive", label: "Preferred max consecutive", type: "number" },
    { name: "qualified_courses", label: "Qualified to teach (used for substitutions)", type: "refs", ref: "/courses/" },
    { name: "is_active", label: "Active", type: "checkbox" }],
  defaults: { is_active: true, qualified_courses: [] },
  rowActions: (r) => <AvailabilityButton row={r} />,
  columns: [{ label: "Code", render: (r) => r.employee_code }, { label: "Name", render: (r) => <span className="font-medium">{r.full_name}</span> },
    { label: "Department", render: (r, l) => (r.department ? l("/departments/", r.department) : "—") },
    { label: "Limits", render: (r) => `${r.max_periods_per_day ?? "–"}/day · ${r.max_periods_per_week ?? "–"}/wk` },
    { label: "Account", render: (r) => (r.has_account ? <Badge tone="success">Linked</Badge> : <Badge>None</Badge>) },
    { label: "Status", render: (r) => yes(r.is_active) }],
};

function ShiftPreview({ values }: { values: Row }) {
  const [debounced, setDebounced] = useState(values);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(values), 400);
    return () => clearTimeout(t);
  }, [values]);
  const body = { name: debounced.name || "Preview", start_time: debounced.start_time, period_minutes: debounced.period_minutes,
    periods_per_day: debounced.periods_per_day, working_days: debounced.working_days, breaks: debounced.breaks ?? [], day_periods: debounced.day_periods ?? {} };
  const q = useQuery({ queryKey: ["shift-preview", body], enabled: !!(body.start_time && body.period_minutes && body.periods_per_day && body.working_days?.length),
    queryFn: () => api<{ slots: { day: number; day_name: string; slots: Row[] }[] }>("/shifts/preview/", { method: "POST", json: body }), retry: false });
  if (q.error) return <Alert tone="warning">{errorText(q.error)}</Alert>;
  const first = q.data?.slots[0];
  if (!first) return null;
  return (
    <div className="rounded-lg border border-border bg-surface-2 p-3">
      <div className="mb-2 text-xs font-medium uppercase text-muted">Computed timings ({first.day_name})</div>
      <div className="flex flex-wrap gap-1.5">
        {first.slots.map((s, i) => (
          <span key={i} className={`rounded-md px-2 py-1 text-xs ${s.kind === "BREAK" ? "bg-warning/15 text-warning" : "bg-surface"}`}>
            {s.label} {s.start_text}–{s.end_text}
          </span>
        ))}
      </div>
    </div>
  );
}

export const shifts: ResourceConfig = {
  title: "Shifts", description: "Scheduling policy: working days, periods, breaks. Times are calculated automatically.", path: "/shifts/", termScoped: true,
  fields: [{ name: "name", label: "Name", required: true }, { name: "start_time", label: "Start time", type: "time", required: true },
    { name: "period_minutes", label: "Period length (minutes)", type: "number", required: true },
    { name: "periods_per_day", label: "Periods per day", type: "number", required: true },
    { name: "lab_block_periods", label: "Default lab block (periods)", type: "number" },
    { name: "working_days", label: "Working days", type: "weekdays", required: true }, { name: "breaks", label: "Breaks (incl. lunch)", type: "breaks" }],
  defaults: { start_time: "09:00", period_minutes: 50, periods_per_day: 7, lab_block_periods: 2, working_days: [1, 2, 3, 4, 5], breaks: [{ after_period: 4, minutes: 45, label: "Lunch" }] },
  formExtra: (v) => <ShiftPreview values={v} />,
  columns: [{ label: "Name", render: (r) => <span className="font-medium">{r.name}</span> }, { label: "Days", render: (r) => days(r.working_days) },
    { label: "Periods", render: (r) => `${r.periods_per_day} × ${r.period_minutes} min` },
    { label: "Day span", render: (r) => { const s = r.slots[0]?.slots ?? []; return s.length ? `${s[0].start_text}–${s[s.length - 1].end_text}` : "—"; } },
    { label: "Breaks", render: (r) => r.breaks.map((b: Row) => `${b.label} after P${b.after_period}`).join(", ") || "—" }],
};

export const batches: ResourceConfig = {
  title: "Batches", description: "Batches/sections and their lab sub-groups. Students are linked to batches.", path: "/batches/", termScoped: true,
  fields: [{ name: "name", label: "Name", required: true }, { name: "code", label: "Code", required: true },
    { name: "parent", label: "Parent batch (for sub-groups)", type: "ref", ref: "/batches/", refFilter: (o, v) => !o.parent && o.id !== v.id },
    { name: "shift", label: "Shift", type: "ref", ref: "/shifts/", show: (v) => !v.parent, required: true },
    { name: "program", label: "Program", type: "ref", ref: "/programs/" }, { name: "department", label: "Department", type: "ref", ref: "/departments/" },
    { name: "semester", label: "Semester", type: "number" }, { name: "section", label: "Section" },
    { name: "strength", label: "Students", type: "number", required: true },
    { name: "home_room", label: "Home room (lectures)", type: "ref", ref: "/rooms/", show: (v) => !v.parent }],
  columns: [{ label: "Code", render: (r) => <span className="font-medium">{r.code}</span> },
    { label: "Name", render: (r) => (r.parent ? <span className="pl-4 text-muted">↳ {r.name}</span> : r.name) },
    { label: "Shift", render: (r, l) => l("/shifts/", r.effective_shift) }, { label: "Students", render: (r) => r.strength },
    { label: "Home room", render: (r, l) => (r.home_room ? l("/rooms/", r.home_room) : "—") }],
};

export const electives: ResourceConfig = {
  title: "Elective groups", description: "Options linked to a group run in parallel for the participating batches.", path: "/elective-groups/", termScoped: true,
  fields: [{ name: "name", label: "Name", required: true },
    { name: "batches", label: "Participating batches", type: "refs", ref: "/batches/", refFilter: (o) => !o.parent }],
  defaults: { batches: [] },
  columns: [{ label: "Name", render: (r) => <span className="font-medium">{r.name}</span> },
    { label: "Batches", render: (r, l) => r.batches.map((b: string) => l("/batches/", b)).join(", ") }],
};

export const assignments: ResourceConfig = {
  title: "Course assignments", description: "Who teaches which course to which batches, and how often.", path: "/assignments/", termScoped: true,
  fields: [{ name: "course", label: "Course", type: "ref", ref: "/courses/", required: true },
    { name: "kind", label: "Type", type: "select", options: opt("LECTURE", "TUTORIAL", "LAB"), required: true },
    { name: "batches", label: "Batches (several = combined class)", type: "refs", ref: "/batches/" },
    { name: "faculty", label: "Faculty (several = team teaching)", type: "refs", ref: "/faculty/", refFilter: (o) => o.is_active },
    { name: "sessions_per_week", label: "Sessions per week", type: "number", required: true },
    { name: "periods_per_session", label: "Periods per session (lab block)", type: "number", required: true },
    { name: "room_type", label: "Room type", type: "select", options: ROOM_TYPES },
    { name: "required_features", label: "Required room features", type: "tags" },
    { name: "fixed_room", label: "Fixed room", type: "ref", ref: "/rooms/" },
    { name: "elective_group", label: "Elective group", type: "ref", ref: "/elective-groups/" },
    { name: "student_count", label: "Enrolment (electives/combined)", type: "number" },
    { name: "max_per_day", label: "Max sessions per day", type: "number" }, { name: "is_active", label: "Active", type: "checkbox" }],
  defaults: { kind: "LECTURE", sessions_per_week: 3, periods_per_session: 1, room_type: "LECTURE", max_per_day: 1, is_active: true, batches: [], faculty: [], required_features: [] },
  columns: [{ label: "Course", render: (r) => <span className="font-medium">{r.label}</span> },
    { label: "Batches", render: (r, l) => r.batches.map((b: string) => l("/batches/", b)).join(", ") },
    { label: "Faculty", render: (r, l) => r.faculty.map((f: string) => l("/faculty/", f)).join(", ") || <Badge tone="danger">None</Badge> },
    { label: "Load", render: (r) => `${r.sessions_per_week} × ${r.periods_per_session}P` },
    { label: "Elective", render: (r, l) => (r.elective_group ? l("/elective-groups/", r.elective_group) : "—") },
    { label: "Status", render: (r) => yes(r.is_active) }],
};

export const calendar: ResourceConfig = {
  title: "Academic calendar", description: "Holidays and day-order swaps (e.g. Saturday follows Monday's timetable).", path: "/calendar-exceptions/", termScoped: true,
  fields: [{ name: "date", label: "Date", type: "date", required: true },
    { name: "kind", label: "Type", type: "select", options: [{ value: "HOLIDAY", label: "Holiday" }, { value: "FOLLOWS_WEEKDAY", label: "Follows another weekday" }], required: true },
    { name: "follows_weekday", label: "Follow timetable of", type: "select", options: [1, 2, 3, 4, 5, 6, 7].map((d) => ({ value: String(d), label: DAY_NAMES[d] })), show: (v) => v.kind === "FOLLOWS_WEEKDAY" },
    { name: "name", label: "Description" }],
  defaults: { kind: "HOLIDAY" },
  columns: [{ label: "Date", render: (r) => r.date }, { label: "Type", render: (r) => (r.kind === "HOLIDAY" ? <Badge tone="warning">Holiday</Badge> : `Follows ${DAY_NAMES[r.follows_weekday]}`) },
    { label: "Description", render: (r) => r.name || "—" }],
};

function InviteCode({ row }: { row: Row }) {
  return (
    <div className="space-y-3">
      <p className="text-sm">Share this code with the {row.role.toLowerCase()}. It is shown <strong>only once</strong>.</p>
      <div className="flex items-center justify-between rounded-lg bg-surface-2 p-4 font-mono text-lg tracking-widest">
        {row.code}
        <button onClick={() => navigator.clipboard?.writeText(row.code)} className="text-muted hover:text-fg" aria-label="Copy"><Copy size={16} /></button>
      </div>
      <p className="text-xs text-muted">Expires {new Date(row.expires_at).toLocaleString()} · up to {row.max_uses} use(s). Sign-up page: /register</p>
    </div>
  );
}

function RevokeButton({ row }: { row: Row }) {
  const qc = useQueryClient();
  const toast = useToast();
  const m = useMutation({ mutationFn: () => api(`/invitations/${row.id}/revoke/`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["/invitations/"] }); toast("Invitation revoked."); } });
  return row.is_usable ? <Button variant="ghost" onClick={() => m.mutate()} disabled={m.isPending}>Revoke</Button> : null;
}

export const invitations: ResourceConfig = {
  title: "Invitations", description: "Invitation codes are the only way to join this institution.", path: "/invitations/",
  canEdit: false, canDelete: false, createLabel: "New invitation",
  fields: [{ name: "role", label: "Role", type: "select", options: opt("STUDENT", "FACULTY", "ADMIN"), required: true },
    { name: "batch", label: "Batch", type: "ref", ref: "/batches/", show: (v) => v.role === "STUDENT", required: true },
    { name: "faculty", label: "Faculty record", type: "ref", ref: "/faculty/", show: (v) => v.role === "FACULTY", refFilter: (o) => !o.has_account, required: true },
    { name: "max_uses", label: "Maximum uses", type: "number", show: (v) => v.role !== "FACULTY" }, { name: "note", label: "Note" }],
  defaults: { role: "STUDENT", max_uses: 60 },
  onCreated: (r) => <InviteCode row={r} />,
  rowActions: (r) => <RevokeButton row={r} />,
  columns: [{ label: "Role", render: (r) => <Badge>{r.role}</Badge> }, { label: "Code", render: (r) => <span className="font-mono">…{r.code_hint}</span> },
    { label: "For", render: (r, l) => (r.batch ? l("/batches/", r.batch) : r.faculty ? l("/faculty/", r.faculty) : "—") },
    { label: "Uses", render: (r) => `${r.uses}/${r.max_uses}` }, { label: "Expires", render: (r) => new Date(r.expires_at).toLocaleDateString() },
    { label: "Status", render: (r) => (r.is_usable ? <Badge tone="success">Usable</Badge> : <Badge>Closed</Badge>) }],
};

export const users: ResourceConfig = {
  title: "Users", description: "Changing a role or deactivating signs the user out everywhere.", path: "/users/",
  canCreate: false, canDelete: false,
  fields: [{ name: "full_name", label: "Full name" }, { name: "role", label: "Role", type: "select", options: opt("ADMIN", "FACULTY", "STUDENT") },
    { name: "batch", label: "Batch", type: "ref", ref: "/batches/", show: (v) => v.role === "STUDENT" }, { name: "is_active", label: "Active", type: "checkbox" }],
  columns: [{ label: "Email", render: (r) => r.email }, { label: "Name", render: (r) => r.full_name }, { label: "Role", render: (r) => <Badge>{r.role}</Badge> },
    { label: "Last login", render: (r) => (r.last_login ? new Date(r.last_login).toLocaleString() : "Never") }, { label: "Status", render: (r) => yes(r.is_active) }],
};

export const RESOURCES = { terms, departments, programs, rooms, courses, faculty, shifts, batches, electives, assignments, calendar, invitations, users };
export default function Resource({ name }: { name: keyof typeof RESOURCES }) {
  return <ResourcePage key={name} config={RESOURCES[name]} />;
}

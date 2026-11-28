import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Lock, Redo2, RefreshCw, ShieldCheck, Undo2, Unlock } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import type { Row } from "../components/ResourcePage";
import DownloadButton from "../components/DownloadButton";
import TimetableGrid, { type Entry, type GridRow, type Target } from "../components/TimetableGrid";
import { Alert, Badge, Button, Card, errorText, Select, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useList } from "../lib/term";
import { DAY_NAMES, fmtMin } from "../lib/theme";
import { statusTone } from "./Timetables";

type Mode = "batch" | "faculty" | "room" | "day";
type Op = Record<string, unknown>;
type Cmd = { label: string; ops: Op[]; inverse: Op[] };
const WEEK = [1, 2, 3, 4, 5, 6];

export function useViewRows(entries: Entry[], mode: Mode, sel: string, lists: { batches: Row[]; shifts: Row[]; rooms: Row[] }) {
  return useMemo(() => {
    const dayRows = (days: number[]): GridRow[] => days.map((d) => ({ key: String(d), label: DAY_NAMES[d] }));
    const used = [...new Set(entries.map((e) => e.weekday))];
    const days = [...new Set([...WEEK.slice(0, 5), ...used])].sort();
    if (mode === "batch") {
      const b = lists.batches.find((x) => x.id === sel);
      const ids = new Set([sel, ...lists.batches.filter((x) => x.parent === sel).map((x) => x.id), ...(b?.parent ? [b.parent] : [])]);
      const shift = lists.shifts.find((s) => s.id === b?.effective_shift);
      const rows: GridRow[] = shift
        ? shift.slots.map((d: Row) => ({ key: String(d.day), label: d.day_name, slots: d.slots }))
        : dayRows(days);
      return { rows, list: entries.filter((e) => e.batches.some((x) => ids.has(x.id))), rowOf: (e: Entry) => String(e.weekday) };
    }
    if (mode === "faculty")
      return { rows: dayRows(days), list: entries.filter((e) => e.faculty.some((f) => f.id === sel)), rowOf: (e: Entry) => String(e.weekday) };
    if (mode === "room") return { rows: dayRows(days), list: entries.filter((e) => e.room === sel), rowOf: (e: Entry) => String(e.weekday) };
    const list = entries.filter((e) => String(e.weekday) === sel);
    const roomIds = [...new Set(list.map((e) => e.room ?? "none"))];
    const rows = roomIds
      .map((id) => ({ key: id, label: lists.rooms.find((r) => r.id === id)?.code ?? "No room", sublabel: lists.rooms.find((r) => r.id === id)?.room_type }))
      .sort((a, b) => a.label.localeCompare(b.label));
    return { rows, list, rowOf: (e: Entry) => e.room ?? "none" };
  }, [entries, mode, sel, lists]);
}

export const metaFor = (mode: Mode) => (e: Entry) =>
  mode === "batch" ? `${e.room_code ?? "—"} · ${e.faculty.map((f) => f.name.replace(/^Dr\. /, "")).join(", ")}`
    : mode === "faculty" ? `${e.room_code ?? "—"} · ${e.batches.map((b) => b.name).join(", ")}`
      : `${e.batches.map((b) => b.name).join(", ")} · ${e.faculty.map((f) => f.name.replace(/^Dr\. /, "")).join(", ")}`;

export default function TimetableView() {
  const { id } = useParams();
  const { user } = useAuth();
  const qc = useQueryClient();
  const version = useQuery({ queryKey: ["version", id], queryFn: () => api<Row>(`/versions/${id}/`) });
  const timetable = useQuery({ queryKey: ["timetable", version.data?.timetable], enabled: !!version.data, queryFn: () => api<Row>(`/timetables/${version.data!.timetable}/`) });
  const termId = timetable.data?.term;
  const entries = useQuery({ queryKey: ["entries", id, version.data?.revision], enabled: !!version.data, queryFn: () => api<Entry[]>(`/versions/${id}/entries/`) });
  const batches = useList<Row>("/batches/", { term: termId }, !!termId);
  const shifts = useList<Row>("/shifts/", { term: termId }, !!termId);
  const faculty = useList<Row>("/faculty/");
  const rooms = useList<Row>("/rooms/");
  const [mode, setMode] = useState<Mode>("batch");
  const [sel, setSel] = useState("");
  const [targets, setTargets] = useState<Target[]>([]);
  const [selected, setSelected] = useState<Entry | null>(null);
  const [history, setHistory] = useState<{ undo: Cmd[]; redo: Cmd[] }>({ undo: [], redo: [] });
  const [message, setMessage] = useState<{ tone: "danger" | "success" | "warning"; text: string; details?: string[] } | null>(null);
  const [focus, setFocus] = useState<Set<string>>(new Set());

  const isAdmin = user?.role === "ADMIN";
  const editable = isAdmin && version.data?.status === "DRAFT";
  const lists = useMemo(() => ({ batches: batches.data ?? [], shifts: shifts.data ?? [], rooms: rooms.data ?? [] }), [batches.data, shifts.data, rooms.data]);
  const options = mode === "batch" ? lists.batches.map((b) => ({ id: b.id, label: b.parent ? `  ↳ ${b.name}` : b.name }))
    : mode === "faculty" ? (faculty.data ?? []).map((f) => ({ id: f.id, label: f.full_name }))
      : mode === "room" ? lists.rooms.map((r) => ({ id: r.id, label: `${r.code} · ${r.name}` }))
        : [1, 2, 3, 4, 5, 6, 7].map((d) => ({ id: String(d), label: DAY_NAMES[d] }));
  useEffect(() => {
    if (!options.some((o) => o.id === sel) && options.length) setSel(mode === "batch" ? (lists.batches.find((b) => !b.parent)?.id ?? options[0].id) : options[0].id);
  }, [mode, options, sel, lists.batches]);
  const view = useViewRows(entries.data ?? [], mode, sel, lists);

  const violations: Row[] = version.data?.validation?.violations ?? [];
  const flags = useMemo(() => {
    const m = new Map<string, "HARD" | "SOFT">();
    for (const v of violations) for (const s of v.session_ids ?? []) if (v.severity === "HARD" || !m.has(s)) m.set(s, v.severity === "HARD" ? "HARD" : "SOFT");
    for (const s of focus) m.set(s, "HARD");
    return m;
  }, [violations, focus]);

  const send = useMutation({
    mutationFn: (ops: Op[]) => api<Row>(`/versions/${id}/changesets/`, { method: "POST", json: { ops, base_revision: version.data!.revision } }),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["version", id] });

  const run = useCallback(async (cmd: Cmd, kind: "do" | "undo" | "redo" = "do") => {
    setMessage(null);
    try {
      await send.mutateAsync(kind === "undo" ? cmd.inverse : cmd.ops);
      setHistory((h) => kind === "undo" ? { undo: h.undo.slice(0, -1), redo: [...h.redo, cmd] }
        : kind === "redo" ? { undo: [...h.undo, cmd], redo: h.redo.slice(0, -1) } : { undo: [...h.undo, cmd], redo: [] });
      setMessage({ tone: "success", text: `${kind === "undo" ? "Undid" : kind === "redo" ? "Redid" : "Saved"}: ${cmd.label}` });
      setSelected(null);
      await refresh();
    } catch (e) {
      const data = (e as { data?: Row }).data;
      setMessage({ tone: "danger", text: errorText(e) === "[object Object]" ? "Change rejected." : String(data?.detail ?? errorText(e)),
        details: (data?.new_violations ?? []).map((v: Row) => v.message) });
      if (data?.revision !== undefined && data.revision !== version.data?.revision) refresh();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [send, version.data?.revision]);

  const undo = () => history.undo.length && run(history.undo[history.undo.length - 1], "undo");
  const redo = () => history.redo.length && run(history.redo[history.redo.length - 1], "redo");
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "z" || !editable) return;
      e.preventDefault();
      if (e.shiftKey) redo();
      else undo();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const onDragStart = async (e: Entry) => {
    setTargets([]);
    try {
      const data = await api<{ targets: Target[] }>(`/versions/${id}/drop-targets/?entry=${e.id}`);
      setTargets(data.targets);
    } catch (err) {
      setMessage({ tone: "danger", text: errorText(err) });
    }
  };
  const onDrop = (e: Entry, t: Target) => {
    setTargets([]);
    if (!t || t.current) return;
    const back = { op: "move", entry: e.id, weekday: e.weekday, start_min: e.start_min, room: e.room };
    const where = `${DAY_NAMES[t.weekday]} ${fmtMin(t.start_min)}`;
    if (t.status === "ok" || t.status === "warning") run({ label: `move ${e.course_code} to ${where}`, ops: [{ op: "move", entry: e.id, weekday: t.weekday, start_min: t.start_min }], inverse: [back] });
    else if (t.status === "room" && t.suggested_room)
      run({ label: `move ${e.course_code} to ${where} in ${t.suggested_room.code}`, ops: [{ op: "move", entry: e.id, weekday: t.weekday, start_min: t.start_min, room: t.suggested_room.id }], inverse: [back] });
    else if (t.occupants.length === 1)
      run({ label: `swap ${e.course_code}`, ops: [{ op: "swap", a: e.id, b: t.occupants[0] }], inverse: [{ op: "swap", a: e.id, b: t.occupants[0] }] });
    else setMessage({ tone: "danger", text: `Cannot move ${e.course_code} to ${where}.`, details: t.reasons });
  };

  const validate = useMutation({ mutationFn: () => api(`/versions/${id}/validate/`, { method: "POST" }), onSuccess: refresh });
  const freeRooms = useQuery({
    queryKey: ["free-rooms", id, selected?.id, version.data?.revision], enabled: !!selected && editable,
    queryFn: () => api<Row[]>(`/versions/${id}/free-rooms/?entry=${selected!.id}&weekday=${selected!.weekday}&start_min=${selected!.start_min}&end_min=${selected!.end_min}`),
  });

  if (version.isLoading || entries.isLoading) return <Spinner />;
  if (version.error) return <Alert>{errorText(version.error)}</Alert>;
  const v = version.data!;
  const counts = v.validation?.counts ?? {};
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/timetables" className="rounded-lg p-2 text-muted hover:bg-surface-2" aria-label="Back"><ArrowLeft size={18} /></Link>
        <h1 className="text-xl font-semibold">Version {v.number}</h1>
        <Badge tone={statusTone(v.status)}>{v.status}</Badge>
        {counts.HARD ? <Badge tone="danger">{counts.HARD} clashes</Badge> : <Badge tone="success">No clashes</Badge>}
        {counts.INCOMPLETE > 0 && <Badge tone="warning">{counts.INCOMPLETE} unscheduled</Badge>}
        <div className="flex-1" />
        {editable && (
          <>
            <Button variant="ghost" onClick={undo} disabled={!history.undo.length || send.isPending} title="Undo (Ctrl+Z)"><Undo2 size={16} /></Button>
            <Button variant="ghost" onClick={redo} disabled={!history.redo.length || send.isPending} title="Redo (Ctrl+Shift+Z)"><Redo2 size={16} /></Button>
          </>
        )}
        {isAdmin && <Button variant="ghost" onClick={() => validate.mutate()} disabled={validate.isPending}><ShieldCheck size={16} /> Validate</Button>}
        <Button variant="ghost" onClick={() => entries.refetch()}><RefreshCw size={16} /></Button>
      </div>
      {!editable && isAdmin && v.status !== "DRAFT" && <Alert tone="warning">This version is {v.status.toLowerCase()} and cannot change. Clone it from the Timetables page to edit.</Alert>}
      {editable && <p className="text-xs text-muted">Drag a class to move it: green = free, amber = allowed but against a preference, purple = moves to a free room, red = clash (dropping on a single clashing class swaps them). Every change is validated on the server.</p>}
      {message && (
        <Alert tone={message.tone}>
          {message.text}
          {message.details && message.details.length > 0 && <ul className="mt-1 list-disc pl-4">{message.details.slice(0, 6).map((d, i) => <li key={i}>{d}</li>)}</ul>}
        </Alert>
      )}
      <div className="flex flex-wrap gap-2">
        <div className="flex rounded-lg border border-border bg-surface p-1">
          {(["batch", "faculty", "room", "day"] as Mode[]).map((m) => (
            <button key={m} onClick={() => setMode(m)} className={`rounded-md px-3 py-1.5 text-sm capitalize ${mode === m ? "bg-primary text-primary-fg" : "text-muted hover:text-fg"}`}>{m}</button>
          ))}
        </div>
        <div className="w-full max-w-sm">
          <Select value={sel} onChange={(e) => setSel(e.target.value)} aria-label="Select">
            {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </Select>
        </div>
        {mode !== "day" && sel && (
          <>
            <DownloadButton path={`/exports/timetable/?version=${id}&${mode}=${sel}`} name="timetable.pdf" label="PDF" />
            <DownloadButton path={`/exports/timetable/?version=${id}&${mode}=${sel}&as=xlsx`} name="timetable.xlsx" label="Excel" />
          </>
        )}
      </div>
      <div className="grid gap-4 xl:grid-cols-[1fr_300px]">
        <TimetableGrid rows={view.rows} entries={view.list} rowOf={view.rowOf} meta={metaFor(mode)} editable={editable && mode !== "day"}
          targets={mode === "day" ? [] : targets} selectedId={selected?.id} flags={flags} onSelect={setSelected} onDragStart={onDragStart} onDrop={onDrop} />
        <div className="min-w-0 space-y-4">
          {selected && (
            <Card title={selected.course_code} action={<button className="text-muted" onClick={() => setSelected(null)}>✕</button>}>
              <dl className="space-y-1.5 text-sm">
                <div>{selected.course_name} · {selected.kind.toLowerCase()}</div>
                <div className="text-muted">{DAY_NAMES[selected.weekday]} {fmtMin(selected.start_min)}–{fmtMin(selected.end_min)}</div>
                <div><span className="text-muted">Room:</span> {selected.room_code ?? "—"}</div>
                <div><span className="text-muted">Faculty:</span> {selected.faculty.map((f) => f.name).join(", ")}</div>
                <div><span className="text-muted">Batches:</span> {selected.batches.map((b) => b.name).join(", ")}</div>
              </dl>
              {editable && (
                <div className="mt-4 space-y-3 border-t border-border pt-3">
                  <Button variant="ghost" onClick={() => run({ label: `${selected.is_locked ? "unlock" : "lock"} ${selected.course_code}`,
                    ops: [{ op: "lock", entry: selected.id, locked: !selected.is_locked }], inverse: [{ op: "lock", entry: selected.id, locked: selected.is_locked }] })}>
                    {selected.is_locked ? <><Unlock size={14} /> Unlock</> : <><Lock size={14} /> Lock (keep on regenerate)</>}
                  </Button>
                  <Select label="Move to free room" value="" onChange={(e) => e.target.value && run({ label: `room change for ${selected.course_code}`,
                    ops: [{ op: "room", entry: selected.id, room: e.target.value }], inverse: [{ op: "room", entry: selected.id, room: selected.room }] })}>
                    <option value="">{freeRooms.isLoading ? "Loading…" : `${freeRooms.data?.length ?? 0} suitable rooms free`}</option>
                    {(freeRooms.data ?? []).map((r) => <option key={r.id} value={r.id}>{r.code} ({r.capacity})</option>)}
                  </Select>
                </div>
              )}
            </Card>
          )}
          <Card title={`Validation (${violations.length})`}>
            {violations.length === 0 ? <p className="text-sm text-muted">No issues.</p> : (
              <ul className="max-h-[480px] space-y-2 overflow-y-auto text-xs">
                {violations.map((x, i) => (
                  <li key={i}>
                    <button className="w-full rounded-md border border-border p-2 text-left hover:bg-surface-2" onClick={() => setFocus(new Set(x.session_ids))}>
                      <Badge tone={x.severity === "HARD" ? "danger" : x.severity === "INCOMPLETE" ? "warning" : "neutral"}>{x.severity}</Badge>
                      <div className="mt-1">{x.message}</div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}

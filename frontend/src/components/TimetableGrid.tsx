import { DndContext, PointerSensor, pointerWithin, useDraggable, useDroppable, useSensor, useSensors, type DragEndEvent, type DragStartEvent } from "@dnd-kit/core";
import clsx from "clsx";
import { Lock } from "lucide-react";
import type { CSSProperties } from "react";
import { fmtMin } from "../lib/theme";

export type Entry = {
  id: string;
  assignment?: string;
  course: string;
  course_code: string;
  course_name: string;
  kind: string;
  label: string;
  elective_group: string | null;
  room: string | null;
  room_code: string | null;
  weekday: number;
  start_min: number;
  end_min: number;
  first_period?: number | null;
  period_count?: number;
  is_locked: boolean;
  batches: { id: string; name: string }[];
  faculty: { id: string; name: string }[];
  date?: string;
  status?: string;
  note?: string;
};
export type Slot = { kind: "PERIOD" | "BREAK"; start: number; end: number; label: string };
export type GridRow = { key: string; label: string; sublabel?: string; slots?: Slot[] };
export type Target = { weekday: number; start_min: number; end_min: number; status: "ok" | "warning" | "room" | "blocked"; reasons: string[];
  suggested_room: { id: string; code: string } | null; occupants: string[]; current: boolean };

const hue = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const ROW_H = 68;

function lanes(items: Entry[]) {
  const ends: number[] = [];
  const lane = new Map<string, number>();
  for (const e of [...items].sort((a, b) => a.start_min - b.start_min || a.end_min - b.end_min)) {
    let i = ends.findIndex((end) => end <= e.start_min);
    if (i < 0) i = ends.push(0) - 1;
    ends[i] = e.end_min;
    lane.set(e.id, i);
  }
  return { lane, count: Math.max(1, ends.length) };
}

function Card({ e, style, meta, editable, selected, flagged, onSelect }: { e: Entry; style: CSSProperties; meta: string; editable: boolean; selected: boolean; flagged?: "HARD" | "SOFT"; onSelect?: (e: Entry) => void }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({ id: e.id, data: e, disabled: !editable || e.is_locked });
  const h = hue(e.course);
  const muted = e.status === "CANCELLED" || e.status === "MOVED_AWAY";
  const draggable = editable && !e.is_locked;
  return (
    <button
      ref={setNodeRef}
      {...(draggable ? attributes : {})}
      {...(draggable ? listeners : {})}
      type="button"
      onClick={() => onSelect?.(e)}
      title={`${e.course_name} (${e.kind.toLowerCase()})\n${fmtMin(e.start_min)}–${fmtMin(e.end_min)} · ${e.room_code ?? "no room"}\n${e.faculty.map((f) => f.name).join(", ")}\n${e.batches.map((b) => b.name).join(", ")}${e.note ? `\n${e.note}` : ""}`}
      style={{ ...style, "--h": h, transform: transform ? `translate(${transform.x}px, ${transform.y}px)` : undefined } as CSSProperties}
      className={clsx(
        "absolute overflow-hidden rounded-md border px-1.5 py-1 text-left text-[11px] leading-tight shadow-sm transition-shadow",
        "border-[hsl(var(--h)_55%_75%)] bg-[hsl(var(--h)_75%_93%)] text-[hsl(var(--h)_45%_22%)]",
        "dark:border-[hsl(var(--h)_35%_38%)] dark:bg-[hsl(var(--h)_35%_20%)] dark:text-[hsl(var(--h)_70%_88%)]",
        editable && !e.is_locked && "cursor-grab active:cursor-grabbing",
        isDragging && "z-40 opacity-80 shadow-lg",
        selected && "ring-2 ring-primary",
        flagged === "HARD" && "ring-2 ring-danger",
        flagged === "SOFT" && !selected && "ring-1 ring-warning",
        muted && "line-through opacity-50",
        e.status && e.status !== "CANCELLED" && "outline-2 outline-dashed outline-accent",
      )}
    >
      <div className="flex items-center gap-1 font-semibold">
        {e.is_locked && <Lock size={10} />}
        <span className="truncate">{e.course_code}</span>
        <span className="ml-auto shrink-0 opacity-70">{e.kind === "LAB" ? "Lab" : e.kind === "TUTORIAL" ? "Tut" : ""}</span>
      </div>
      <div className="truncate opacity-80">{meta}</div>
      <div className="truncate opacity-70">{fmtMin(e.start_min)}–{fmtMin(e.end_min)}</div>
    </button>
  );
}

function Zone({ t, style }: { t: Target; style: CSSProperties }) {
  const { setNodeRef, isOver } = useDroppable({ id: `t-${t.weekday}-${t.start_min}`, data: t });
  return (
    <div ref={setNodeRef} style={style} title={t.reasons.join("\n") || "Available"}
      className={clsx("absolute z-30 rounded-md border-2 border-dashed transition",
        t.current && "border-primary/60 bg-primary/10",
        !t.current && t.status === "ok" && "border-success/70 bg-success/15",
        !t.current && t.status === "warning" && "border-warning/70 bg-warning/15",
        !t.current && t.status === "room" && "border-accent/70 bg-accent/15",
        !t.current && t.status === "blocked" && "border-danger/40 bg-danger/10",
        isOver && "scale-[1.02] border-solid")} />
  );
}

export default function TimetableGrid({ rows, entries, rowOf, meta, editable = false, targets = [], selectedId, flags, onSelect, onDragStart, onDrop }: {
  rows: GridRow[];
  entries: Entry[];
  rowOf: (e: Entry) => string;
  meta: (e: Entry) => string;
  editable?: boolean;
  targets?: Target[];
  selectedId?: string | null;
  flags?: Map<string, "HARD" | "SOFT">;
  onSelect?: (e: Entry) => void;
  onDragStart?: (e: Entry) => void;
  onDrop?: (e: Entry, t: Target) => void;
}) {
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const times = [...entries.flatMap((e) => [e.start_min, e.end_min]), ...rows.flatMap((r) => (r.slots ?? []).flatMap((s) => [s.start, s.end]))];
  const min = Math.floor((times.length ? Math.min(...times) : 480) / 60) * 60;
  const max = Math.ceil((times.length ? Math.max(...times) : 1020) / 60) * 60;
  const pct = (m: number) => `${((m - min) / (max - min)) * 100}%`;
  const span = (a: number, b: number) => ({ left: pct(a), width: `calc(${((b - a) / (max - min)) * 100}% - 3px)` });
  const hours = Array.from({ length: (max - min) / 60 + 1 }, (_, i) => min + i * 60);

  const start = (ev: DragStartEvent) => onDragStart?.(ev.active.data.current as Entry);
  const end = (ev: DragEndEvent) => {
    if (ev.over && onDrop) onDrop(ev.active.data.current as Entry, ev.over.data.current as Target);
  };

  return (
    <DndContext sensors={sensors} collisionDetection={pointerWithin} onDragStart={start} onDragEnd={end}>
      <div className="min-w-0 overflow-x-auto rounded-xl border border-border bg-surface">
        <div className="min-w-[880px]">
          <div className="flex border-b border-border bg-surface-2 text-[11px] text-muted">
            <div className="w-28 shrink-0 px-3 py-2 font-medium">&nbsp;</div>
            <div className="relative h-8 flex-1">
              {hours.map((h) => <span key={h} className="absolute top-2 -translate-x-1/2" style={{ left: pct(h) }}>{fmtMin(h)}</span>)}
            </div>
          </div>
          {rows.map((row) => {
            const items = entries.filter((e) => rowOf(e) === row.key);
            const { lane, count } = lanes(items);
            const rowTargets = targets.filter((t) => String(t.weekday) === row.key).sort((a, b) => a.start_min - b.start_min);
            return (
              <div key={row.key} className="flex border-b border-border last:border-0">
                <div className="w-28 shrink-0 px-3 py-2 text-sm font-medium">
                  {row.label}
                  {row.sublabel && <div className="text-[11px] font-normal text-muted">{row.sublabel}</div>}
                </div>
                <div className="relative flex-1" style={{ height: count * ROW_H + 8 }}>
                  {hours.map((h) => <div key={h} className="absolute inset-y-0 border-l border-border/60" style={{ left: pct(h) }} />)}
                  {(row.slots ?? []).map((s, i) => (
                    <div key={i} style={{ left: pct(s.start), width: pct(min + s.end - s.start) }}
                      className={clsx("absolute inset-y-0", s.kind === "BREAK" ? "bg-[repeating-linear-gradient(45deg,transparent,transparent_6px,var(--border)_6px,var(--border)_7px)]" : "border-r border-dashed border-border/70")}>
                      <span className="absolute bottom-0.5 left-1 text-[9px] text-muted">{s.label}</span>
                    </div>
                  ))}
                  {rowTargets.map((t, i) => {
                    const next = rowTargets[i + 1];
                    const stop = next && next.start_min < t.end_min ? next.start_min : t.end_min;
                    return <Zone key={`${t.weekday}-${t.start_min}`} t={t} style={{ ...span(t.start_min, stop), top: 2, bottom: 2 }} />;
                  })}
                  {items.map((e) => (
                    <Card key={e.id} e={e} meta={meta(e)} editable={editable} selected={selectedId === e.id} flagged={flags?.get(e.id)} onSelect={onSelect}
                      style={{ ...span(e.start_min, e.end_min), top: 4 + (lane.get(e.id) ?? 0) * ROW_H, height: ROW_H - 6 }} />
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </DndContext>
  );
}

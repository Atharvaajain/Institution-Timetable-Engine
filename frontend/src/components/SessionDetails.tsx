import { Badge } from "./ui";
import type { Entry } from "./TimetableGrid";
import { DAY_NAMES, fmtMin } from "../lib/theme";

export const STATUS_LABEL: Record<string, { text: string; tone: "warning" | "danger" | "success" | "neutral" }> = {
  SUBSTITUTED: { text: "Substitute", tone: "warning" },
  COVERED: { text: "Covered by colleague", tone: "neutral" },
  ROOM_CHANGED: { text: "Room changed", tone: "warning" },
  MOVED: { text: "Rescheduled", tone: "warning" },
  MOVED_AWAY: { text: "Moved", tone: "neutral" },
  CANCELLED: { text: "Cancelled", tone: "danger" },
};

export function StatusBadge({ status }: { status?: string | null }) {
  if (!status) return null;
  const s = STATUS_LABEL[status] ?? { text: status, tone: "neutral" as const };
  return <Badge tone={s.tone}>{s.text}</Badge>;
}

export function SessionLine({ s, onClick }: { s: Entry; onClick?: () => void }) {
  return (
    <button onClick={onClick} className="flex w-full items-center gap-3 rounded-lg border border-border p-3 text-left text-sm hover:bg-surface-2">
      <div className="w-24 shrink-0 tabular-nums">
        <div className="font-semibold">{fmtMin(s.start_min)}</div>
        <div className="text-xs text-muted">{fmtMin(s.end_min)}</div>
      </div>
      <div className="min-w-0 flex-1">
        <div className={`truncate font-medium ${s.status === "CANCELLED" || s.status === "MOVED_AWAY" ? "line-through opacity-60" : ""}`}>
          {s.course_code} · {s.course_name}
        </div>
        <div className="truncate text-xs text-muted">
          {s.date ? `${DAY_NAMES[new Date(s.date + "T00:00").getDay() || 7]} ${s.date} · ` : ""}{s.room_code ?? "No room"} · {s.faculty.map((f) => f.name).join(", ")} · {s.batches.map((b) => b.name).join(", ")}
        </div>
        {s.note && <div className="truncate text-xs text-accent">{s.note}</div>}
      </div>
      <StatusBadge status={s.status} />
    </button>
  );
}

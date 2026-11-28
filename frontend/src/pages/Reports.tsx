import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import DownloadButton from "../components/DownloadButton";
import type { Row } from "../components/ResourcePage";
import { Alert, Badge, Card, errorText, PageHeader, Select, Spinner, Stat } from "../components/ui";
import { api } from "../lib/api";
import { useList, useTerm } from "../lib/term";
import { BarChart3, DoorOpen, ShieldCheck, Users } from "lucide-react";

function Bar({ value, max = 100, tone = "bg-primary" }: { value: number; max?: number; tone?: string }) {
  return <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2"><div className={`h-full ${tone}`} style={{ width: `${Math.min(100, (value / (max || 1)) * 100)}%` }} /></div>;
}

export default function Reports() {
  const { term } = useTerm();
  const versions = useList<Row>("/versions/", { timetable__term: term?.id }, !!term);
  const [version, setVersion] = useState("");
  const qs = version ? `?version=${version}` : "";
  const get = (kind: string) => () => api<Row>(`/reports/${kind}/${qs}`);
  const rooms = useQuery({ queryKey: ["report", "room", version], queryFn: get("room-utilization"), retry: false });
  const fac = useQuery({ queryKey: ["report", "fac", version], queryFn: get("faculty-workload"), retry: false });
  const comp = useQuery({ queryKey: ["report", "comp", version], queryFn: get("compliance"), retry: false });
  const maxPeriods = Math.max(1, ...(fac.data?.rows ?? []).map((r: Row) => r.periods));
  return (
    <div className="space-y-6">
      <PageHeader title="Reports" description="Room utilisation, faculty workload and rule compliance for a timetable version."
        actions={<Select value={version} onChange={(e) => setVersion(e.target.value)} aria-label="Version">
          <option value="">Live timetable (today)</option>
          {(versions.data ?? []).map((v) => <option key={v.id} value={v.id}>v{v.number} · {v.status.toLowerCase()}</option>)}
        </Select>} />
      {rooms.error && <Alert tone="warning">{errorText(rooms.error)}</Alert>}
      {comp.data && (
        <div className="grid gap-4 sm:grid-cols-4">
          <Stat label="Average room use" value={`${rooms.data?.average_utilization ?? 0}%`} icon={<DoorOpen size={18} />} hint={`${rooms.data?.available_hours_per_room ?? 0} teachable hours/room/week`} />
          <Stat label="Avg. faculty load" value={`${fac.data?.average_periods ?? 0}`} icon={<Users size={18} />} hint="periods per week" />
          <Stat label="Student gaps" value={comp.data.metrics.student_gaps} icon={<BarChart3 size={18} />} hint="idle periods between classes" />
          <Stat label="Compliance" value={comp.data.is_valid ? "No clashes" : "Clashes"} icon={<ShieldCheck size={18} />}
            hint={comp.data.integrity_hash_matches === null ? "draft" : comp.data.integrity_hash_matches ? "published data intact" : "integrity mismatch"} />
        </div>
      )}
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Room utilisation" action={<DownloadButton path={`/reports/room-utilization/?as=xlsx${version ? `&version=${version}` : ""}`} name="room-utilization.xlsx" label="Excel" />}>
          {rooms.isLoading ? <Spinner /> : (
            <ul className="max-h-[460px] space-y-2 overflow-y-auto text-sm">
              {(rooms.data?.rows ?? []).map((r: Row) => (
                <li key={r.room} className="grid grid-cols-[90px_1fr_60px] items-center gap-3">
                  <span className="font-medium">{r.room}<span className="block text-[11px] font-normal text-muted">{r.type.toLowerCase()} · {r.capacity}</span></span>
                  <Bar value={r.utilization} tone={r.utilization > 85 ? "bg-danger" : r.utilization < 20 ? "bg-warning" : "bg-primary"} />
                  <span className="text-right tabular-nums">{r.utilization}%</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Faculty workload" action={<DownloadButton path={`/reports/faculty-workload/?as=xlsx${version ? `&version=${version}` : ""}`} name="faculty-workload.xlsx" label="Excel" />}>
          {fac.isLoading ? <Spinner /> : (
            <ul className="max-h-[460px] space-y-2 overflow-y-auto text-sm">
              {(fac.data?.rows ?? []).map((r: Row) => (
                <li key={r.code} className="grid grid-cols-[1fr_120px_40px] items-center gap-3">
                  <span className="truncate">{r.faculty} {r.flags.map((f: string) => <Badge key={f} tone={f === "no classes" ? "neutral" : "danger"}>{f}</Badge>)}
                    <span className="block text-[11px] text-muted">peak {r.peak_day}/day · {r.substitutions_30d} subs · {r.absences_30d} absences (30d)</span></span>
                  <Bar value={r.periods} max={maxPeriods} />
                  <span className="text-right tabular-nums">{r.periods}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title="Rule compliance">
        {comp.isLoading ? <Spinner /> : comp.data && (
          comp.data.rules.length === 0 ? <Alert tone="success">Every hard and soft rule is satisfied.</Alert> : (
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-muted"><tr><th className="py-2">Rule</th><th>Severity</th><th>Count</th><th>Examples</th></tr></thead>
              <tbody className="divide-y divide-border">
                {comp.data.rules.map((r: Row) => (
                  <tr key={r.code}><td className="py-2 font-mono text-xs">{r.code}</td><td><Badge tone={r.severity === "HARD" ? "danger" : r.severity === "INCOMPLETE" ? "warning" : "neutral"}>{r.severity}</Badge></td>
                    <td>{r.count}</td><td className="text-xs text-muted">{r.examples.join(" · ")}</td></tr>
                ))}
              </tbody>
            </table>
          )
        )}
      </Card>
    </div>
  );
}

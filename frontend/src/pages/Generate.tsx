import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Play, ShieldCheck, Square, XCircle } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { Row } from "../components/ResourcePage";
import { Alert, Badge, Button, Card, Empty, errorText, PageHeader, Select, Spinner } from "../components/ui";
import { useToast } from "../components/Toast";
import { api, type Page } from "../lib/api";
import { useList, useTerm } from "../lib/term";

type Issue = { code: string; severity: string; message: string; hint: string };
type Preflight = { ok: boolean; issues: Issue[]; stats: Record<string, number> };
const RUNNING = ["QUEUED", "RUNNING"];

export function IssueList({ issues }: { issues: Issue[] }) {
  if (!issues.length) return <Alert tone="success">No blocking problems found.</Alert>;
  return (
    <ul className="space-y-2">
      {issues.map((i, n) => (
        <li key={n} className="rounded-lg border border-border p-3 text-sm">
          <div className="flex items-start gap-2">
            <Badge tone={i.severity === "ERROR" ? "danger" : "warning"}>{i.severity}</Badge>
            <span>{i.message}</span>
          </div>
          {i.hint && <div className="mt-1 pl-1 text-xs text-muted">Fix: {i.hint}</div>}
        </li>
      ))}
    </ul>
  );
}

function JobDetail({ job }: { job: Row }) {
  const qc = useQueryClient();
  const cancel = useMutation({ mutationFn: () => api(`/generation-jobs/${job.id}/cancel/`, { method: "POST" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["/generation-jobs/"] }) });
  const running = RUNNING.includes(job.status);
  const p = job.progress ?? {};
  const limit = job.params?.time_limit_s ?? 60;
  const elapsed = job.started_at ? Math.min(limit, (Date.now() - new Date(job.started_at).getTime()) / 1000) : 0;
  const metrics = job.result?.metrics ?? {};
  return (
    <Card title="Run details" action={<Badge tone={job.status === "SUCCEEDED" ? "success" : running ? "warning" : "danger"}>{job.status}</Badge>}>
      {running && (
        <div className="space-y-3">
          <div className="h-2 overflow-hidden rounded-full bg-surface-2">
            <div className="h-full bg-primary transition-all" style={{ width: `${Math.max(4, (elapsed / limit) * 100)}%` }} />
          </div>
          <div className="grid grid-cols-3 gap-2 text-sm">
            <div><div className="text-xs text-muted">Solutions found</div>{p.solutions ?? 0}</div>
            <div><div className="text-xs text-muted">Best penalty</div>{p.objective ?? "—"}</div>
            <div><div className="text-xs text-muted">Lower bound</div>{p.bound ?? "—"}</div>
          </div>
          <Button variant="danger" onClick={() => cancel.mutate()} disabled={job.cancel_requested}><Square size={14} /> {job.cancel_requested ? "Stopping…" : "Stop"}</Button>
        </div>
      )}
      {job.status === "SUCCEEDED" && (
        <div className="space-y-3">
          <Alert tone="success">Timetable generated and verified by the independent validator — no clashes.</Alert>
          <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            <div><dt className="text-xs text-muted">Solver</dt><dd>{job.result.solver_status}</dd></div>
            <div><dt className="text-xs text-muted">Time</dt><dd>{job.result.stats?.wall_time}s</dd></div>
            <div><dt className="text-xs text-muted">Student gaps</dt><dd>{metrics.student_gaps}</dd></div>
            <div><dt className="text-xs text-muted">Preference misses</dt><dd>{metrics.faculty_avoid_hits}</dd></div>
          </dl>
          <Link to={`/timetables/${job.result_version}`}><Button><CheckCircle2 size={16} /> Open draft</Button></Link>
        </div>
      )}
      {job.status === "PREFLIGHT_FAILED" && <IssueList issues={(job.preflight?.issues ?? []).filter((i: Issue) => i.severity === "ERROR")} />}
      {job.status === "INFEASIBLE" && (
        <div className="space-y-2">
          <Alert>No clash-free timetable exists with the current data.</Alert>
          <ul className="list-disc space-y-1 pl-5 text-sm">{(job.diagnosis ?? []).map((d: string, i: number) => <li key={i}>{d}</li>)}</ul>
        </div>
      )}
      {["TIMEOUT", "CANCELLED", "FAILED"].includes(job.status) && (
        <Alert tone="warning">{job.error || (job.status === "TIMEOUT" ? "No timetable found within the time limit. Increase the limit or relax constraints." : "The run was stopped.")}</Alert>
      )}
    </Card>
  );
}

export default function Generate() {
  const { term } = useTerm();
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({ weights: "balanced", time_limit_s: 60, base_version: "" });
  const [selected, setSelected] = useState<string | null>(null);
  const versions = useList<Row>("/versions/", { timetable__term: term?.id }, !!term);
  const jobs = useQuery({
    queryKey: ["/generation-jobs/", term?.id],
    enabled: !!term,
    queryFn: () => api<Page<Row>>(`/generation-jobs/?term=${term!.id}&page_size=10`).then((p) => p.results),
    refetchInterval: (q) => ((q.state.data ?? []).some((j) => RUNNING.includes(j.status)) ? 1500 : false),
  });
  const preflight = useMutation({ mutationFn: () => api<Preflight>("/preflight/", { method: "POST", json: { term: term!.id, weights: form.weights } }) });
  const start = useMutation({
    mutationFn: () => api<Row>("/generation-jobs/", { method: "POST", json: { term: term!.id, weights: form.weights, time_limit_s: form.time_limit_s, base_version: form.base_version || null } }),
    onSuccess: (j) => { setSelected(j.id); toast("Generation started."); qc.invalidateQueries({ queryKey: ["/generation-jobs/"] }); qc.invalidateQueries({ queryKey: ["/versions/"] }); },
  });
  if (!term) return <Empty title="No academic term">Create a term and its data first.</Empty>;
  const current = jobs.data?.find((j) => j.id === selected) ?? jobs.data?.[0];
  return (
    <div>
      <PageHeader title="Generate timetable" description={`CP-SAT optimisation for ${term.name}. Locked classes of the base version are kept.`} />
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-1">
          <Card title="Settings">
            <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); start.mutate(); }}>
              <Select label="Optimise for" value={form.weights} onChange={(e) => setForm({ ...form, weights: e.target.value })}>
                <option value="balanced">Balanced</option><option value="student">Students (fewer gaps)</option><option value="faculty">Faculty preferences</option>
              </Select>
              <Select label="Time limit" value={form.time_limit_s} onChange={(e) => setForm({ ...form, time_limit_s: Number(e.target.value) })}>
                {[30, 60, 120, 300, 600].map((s) => <option key={s} value={s}>{s < 60 ? `${s} seconds` : `${s / 60} minute${s > 60 ? "s" : ""}`}</option>)}
              </Select>
              <Select label="Base version (keeps locks, used as a starting point)" value={form.base_version} onChange={(e) => setForm({ ...form, base_version: e.target.value })}>
                <option value="">Start fresh</option>
                {(versions.data ?? []).map((v) => <option key={v.id} value={v.id}>v{v.number} · {v.status.toLowerCase()}</option>)}
              </Select>
              <div className="flex gap-2">
                <Button type="button" variant="ghost" onClick={() => preflight.mutate()} disabled={preflight.isPending}><ShieldCheck size={16} /> Check data</Button>
                <Button type="submit" disabled={start.isPending}><Play size={16} /> Generate</Button>
              </div>
              {start.error && <Alert>{errorText(start.error)}</Alert>}
            </form>
          </Card>
          {(preflight.data || preflight.isPending || preflight.error) && (
            <Card title="Preflight check" action={preflight.data && (preflight.data.ok ? <CheckCircle2 className="text-success" size={18} /> : <XCircle className="text-danger" size={18} />)}>
              {preflight.isPending ? <Spinner /> : preflight.error ? <Alert>{errorText(preflight.error)}</Alert> : (
                <div className="space-y-3">
                  <p className="text-xs text-muted">{preflight.data!.stats.sessions} sessions · {preflight.data!.stats.periods} periods · {preflight.data!.stats.batches} groups · {preflight.data!.stats.rooms} rooms</p>
                  <IssueList issues={preflight.data!.issues} />
                </div>
              )}
            </Card>
          )}
        </div>
        <div className="min-w-0 space-y-6 lg:col-span-2">
          {current ? <JobDetail job={current} /> : <Empty title="No runs yet">Check your data, then generate.</Empty>}
          <Card title="Recent runs">
            {jobs.isLoading ? <Spinner /> : (
              <ul className="divide-y divide-border">
                {(jobs.data ?? []).map((j) => (
                  <li key={j.id}>
                    <button onClick={() => setSelected(j.id)} className={`flex w-full items-center justify-between px-2 py-2 text-left text-sm hover:bg-surface-2 ${current?.id === j.id ? "bg-surface-2" : ""}`}>
                      <span>{new Date(j.created_at).toLocaleString()} · {j.params?.weights}</span>
                      <Badge tone={j.status === "SUCCEEDED" ? "success" : RUNNING.includes(j.status) ? "warning" : "danger"}>{j.status}</Badge>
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

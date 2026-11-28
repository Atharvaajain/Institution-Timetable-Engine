import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, CalendarCheck, Copy, Eye, GitCompare, Send, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import type { Row } from "../components/ResourcePage";
import { Alert, Badge, Button, Card, Empty, errorText, Input, Modal, PageHeader, Spinner } from "../components/ui";
import { useToast } from "../components/Toast";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useList, useTerm } from "../lib/term";
import { DAY_NAMES, fmtMin } from "../lib/theme";

export const statusTone = (s: string) => (s === "PUBLISHED" ? "success" : s === "DRAFT" ? "warning" : "neutral");

function PublishDialog({ version, onClose }: { version: Row; onClose: () => void }) {
  const { term } = useTerm();
  const qc = useQueryClient();
  const toast = useToast();
  const today = new Date().toISOString().slice(0, 10);
  const [date, setDate] = useState(term && today < term.start_date ? term.start_date : today);
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: () => api(`/versions/${version.id}/publish/`, { method: "POST", json: { effective_from: date, note } }),
    onSuccess: () => { qc.invalidateQueries(); toast(`Version ${version.number} is live from ${date}.`); onClose(); },
  });
  const report = (m.error as { data?: Row })?.data;
  return (
    <Modal title={`${version.status === "PUBLISHED" ? "Re-activate" : "Publish"} version ${version.number}`} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <p className="text-sm text-muted">
          {version.status === "PUBLISHED" ? "Rolls the institution back to this version from the chosen date. The version itself is unchanged."
            : "Publishing freezes this version permanently. Students and faculty see it from the effective date."}
        </p>
        <Input label="Effective from" type="date" value={date} min={term?.start_date} max={term?.end_date} onChange={(e) => setDate(e.target.value)} required />
        <Input label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        {m.error && (
          <Alert>
            {errorText(m.error)}
            {report?.violations && (
              <ul className="mt-2 list-disc pl-4">{(report.violations as Row[]).filter((v) => v.severity !== "SOFT").slice(0, 8).map((v, i) => <li key={i}>{v.message}</li>)}</ul>
            )}
          </Alert>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={m.isPending}><Send size={14} /> {m.isPending ? "Validating…" : "Publish"}</Button>
        </div>
      </form>
    </Modal>
  );
}

function DiffDialog({ version, onClose }: { version: Row; onClose: () => void }) {
  const q = useQuery({ queryKey: ["diff", version.id], queryFn: () => api<{ changes: Row[] }>(`/versions/${version.id}/diff/`) });
  const slot = (s: Row | null) => (s ? `${DAY_NAMES[s.weekday]} ${fmtMin(s.start_min)}–${fmtMin(s.end_min)} · ${s.room ?? "no room"} · ${s.faculty}` : "—");
  return (
    <Modal title={`Changes in v${version.number} compared with its parent`} onClose={onClose} wide>
      {q.isLoading ? <Spinner /> : q.error ? <Alert>{errorText(q.error)}</Alert> : q.data!.changes.length === 0 ? <p className="text-sm text-muted">No differences.</p> : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-muted"><tr><th className="py-2">Class</th><th>Before</th><th>After</th></tr></thead>
          <tbody className="divide-y divide-border">
            {q.data!.changes.map((c, i) => (
              <tr key={i}>
                <td className="py-2 pr-3 font-medium">{c.label} <Badge tone={c.type === "added" ? "success" : c.type === "removed" ? "danger" : "warning"}>{c.type}</Badge></td>
                <td className="pr-3 text-muted">{slot(c.before)}</td><td>{slot(c.after)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Modal>
  );
}

export default function Timetables() {
  const { term } = useTerm();
  const { user } = useAuth();
  const isAdmin = user?.role === "ADMIN";
  const qc = useQueryClient();
  const nav = useNavigate();
  const toast = useToast();
  const versions = useList<Row>("/versions/", { timetable__term: term?.id }, !!term);
  const active = useQuery({ queryKey: ["/publications/", "active"], queryFn: () => api<Row[]>("/publications/active/") });
  const pubs = useList<Row>("/publications/", {});
  const [dialog, setDialog] = useState<{ kind: "publish" | "diff"; version: Row } | null>(null);
  const act = useMutation({
    mutationFn: ({ v, action }: { v: Row; action: "clone" | "archive" | "delete" | "validate" }) =>
      action === "delete" ? api(`/versions/${v.id}/`, { method: "DELETE" }) : api<Row>(`/versions/${v.id}/${action}/`, { method: "POST" }),
    onSuccess: (data, { v, action }) => {
      qc.invalidateQueries({ queryKey: ["/versions/"] });
      toast({ clone: `Draft created from v${v.number}.`, archive: `v${v.number} archived.`, delete: `Draft v${v.number} deleted.`,
        validate: `v${v.number} validated.` }[action]);
      if (action === "clone" && data) nav(`/timetables/${(data as Row).id}`);
    },
  });
  const activeIds = new Set((active.data ?? []).map((p) => String(p.version)));
  if (!term) return <Empty title="No academic term">Create a term first.</Empty>;
  return (
    <div>
      <PageHeader title="Timetables" description={`Versions for ${term.name}. Published versions are permanent; edit by cloning into a draft.`}
        actions={isAdmin && <Link to="/generate"><Button>Generate new</Button></Link>} />
      {act.error && <div className="mb-4"><Alert>{errorText(act.error)}</Alert></div>}
      {active.data && active.data.length > 0 && (
        <div className="mb-6 grid gap-4 sm:grid-cols-2">
          {active.data.map((p) => (
            <Card key={p.id} className="border-success/40">
              <div className="flex items-center gap-3">
                <CalendarCheck className="text-success" />
                <div className="flex-1">
                  <div className="text-sm font-semibold">{p.timetable_name} · v{p.version_number} is live</div>
                  <div className="text-xs text-muted">Effective from {p.effective_from}</div>
                </div>
                <Link to={`/timetables/${p.version}`}><Button variant="ghost"><Eye size={16} /> View</Button></Link>
              </div>
            </Card>
          ))}
        </div>
      )}
      {versions.isLoading ? <Spinner /> : !(versions.data ?? []).length ? (
        <Empty title="No timetable versions yet">{isAdmin ? "Generate one from the Generate page." : "Nothing has been published yet."}</Empty>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-surface-2 text-xs uppercase text-muted">
              <tr><th className="px-4 py-3">Version</th><th>Status</th><th>Source</th><th>Classes</th><th>Validation</th><th>Created</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {versions.data!.map((v) => {
                const c = v.validation?.counts ?? {};
                return (
                  <tr key={v.id}>
                    <td className="px-4 py-3 font-medium">v{v.number} {activeIds.has(String(v.id)) && <Badge tone="success">Live</Badge>}
                      <div className="text-xs font-normal text-muted">{v.notes}</div></td>
                    <td><Badge tone={statusTone(v.status)}>{v.status}</Badge></td>
                    <td className="text-muted">{v.source.toLowerCase()}</td>
                    <td>{v.entry_count}</td>
                    <td>{c.HARD ? <Badge tone="danger">{c.HARD} clashes</Badge> : c.INCOMPLETE ? <Badge tone="warning">{c.INCOMPLETE} unscheduled</Badge> : <Badge tone="success">Clean</Badge>}</td>
                    <td className="text-muted">{new Date(v.created_at).toLocaleString()}</td>
                    <td className="whitespace-nowrap px-4 text-right">
                      <Link to={`/timetables/${v.id}`} className="inline-block rounded p-1.5 text-muted hover:bg-surface-2" title="Open"><Eye size={16} /></Link>
                      {isAdmin && (
                        <>
                          {v.parent && <button className="rounded p-1.5 text-muted hover:bg-surface-2" title="Compare with parent" onClick={() => setDialog({ kind: "diff", version: v })}><GitCompare size={16} /></button>}
                          <button className="rounded p-1.5 text-muted hover:bg-surface-2" title="Clone into a new draft" onClick={() => act.mutate({ v, action: "clone" })}><Copy size={16} /></button>
                          {v.status !== "ARCHIVED" && <button className="rounded p-1.5 text-primary hover:bg-surface-2" title={v.status === "PUBLISHED" ? "Re-activate (rollback)" : "Publish"} onClick={() => setDialog({ kind: "publish", version: v })}><Send size={16} /></button>}
                          {v.status === "DRAFT" && (
                            <>
                              <button className="rounded p-1.5 text-muted hover:bg-surface-2" title="Archive" onClick={() => act.mutate({ v, action: "archive" })}><Archive size={16} /></button>
                              <button className="rounded p-1.5 text-muted hover:bg-danger/10 hover:text-danger" title="Delete draft"
                                onClick={() => confirm(`Delete draft v${v.number}?`) && act.mutate({ v, action: "delete" })}><Trash2 size={16} /></button>
                            </>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {(pubs.data ?? []).length > 0 && (
        <Card title="Publication history" className="mt-6">
          <ul className="divide-y divide-border text-sm">
            {pubs.data!.map((p) => (
              <li key={p.id} className="flex justify-between py-2">
                <span>v{p.version_number} effective {p.effective_from} {p.note && <span className="text-muted">· {p.note}</span>}</span>
                <span className="text-muted">{p.published_by_email} · {new Date(p.created_at).toLocaleString()}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {dialog?.kind === "publish" && <PublishDialog version={dialog.version} onClose={() => setDialog(null)} />}
      {dialog?.kind === "diff" && <DiffDialog version={dialog.version} onClose={() => setDialog(null)} />}
    </div>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Sparkles, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import type { Row } from "../components/ResourcePage";
import { Alert, Badge, Button, Card, errorText, Modal, PageHeader, Spinner } from "../components/ui";
import { useToast } from "../components/Toast";
import { api, type Page } from "../lib/api";
import { useTerm } from "../lib/term";

const SECTIONS = ["departments", "programs", "rooms", "faculty", "courses", "shifts", "batches", "assignments"];
const EXAMPLE = "We are a small engineering college. Departments: Computer Science (CSE) and Electronics (ECE). " +
  "Rooms LH-1 to LH-4 hold 60 students each, and two computer labs CL-1 and CL-2 hold 30 each. " +
  "Classes run Monday to Friday from 09:00 with seven 50-minute periods and a 45-minute lunch after period 4. " +
  "CSE semester 3 has 60 students split into two lab groups. Dr. Rao (E01) teaches Data Structures (CS301, 3 lectures a week) and its lab.";

function Proposal({ draft }: { draft: Row }) {
  const v = draft.validation ?? {};
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {SECTIONS.map((s) => (
          <div key={s} className="rounded-lg border border-border p-3 text-sm">
            <div className="text-xs capitalize text-muted">{s}</div>
            <div className="font-semibold">{(draft.proposal?.[s] ?? []).length}</div>
            <div className="text-[11px] text-muted">{v.created?.[s] ?? 0} new · {v.reused?.[s] ?? 0} existing</div>
          </div>
        ))}
      </div>
      {v.errors?.length > 0 ? (
        <Alert>
          <div className="font-medium">{v.errors.length} problem(s) must be fixed before saving:</div>
          <ul className="mt-1 list-disc pl-5">
            {v.errors.slice(0, 20).map((e: Row, i: number) => (
              <li key={i}><span className="capitalize">{e.section}</span> “{String(e.item)}”: {Object.entries(e.errors).map(([k, m]) => `${k}: ${[m].flat().join(" ")}`).join("; ")}</li>
            ))}
          </ul>
        </Alert>
      ) : <Alert tone="success">The proposal passes the same validation as manual data entry.</Alert>}
    </div>
  );
}

export default function Assistant() {
  const { term } = useTerm();
  const qc = useQueryClient();
  const toast = useToast();
  const status = useQuery({ queryKey: ["ai-status"], queryFn: () => api<Row>("/ai/status/") });
  const drafts = useQuery({ queryKey: ["/ai/setup-drafts/"], queryFn: () => api<Page<Row>>("/ai/setup-drafts/?page_size=20").then((p) => p.results) });
  const [prompt, setPrompt] = useState("");
  const [draft, setDraft] = useState<Row | null>(null);
  const [json, setJson] = useState("");
  const [jsonError, setJsonError] = useState("");
  const [confirming, setConfirming] = useState(false);
  useEffect(() => setJson(draft ? JSON.stringify(draft.proposal, null, 2) : ""), [draft]);
  const refresh = (d: Row) => { setDraft(d); qc.invalidateQueries({ queryKey: ["/ai/setup-drafts/"] }); };
  const create = useMutation({ mutationFn: (body: Row) => api<Row>("/ai/setup-drafts/", { method: "POST", json: { term: term?.id, ...body } }), onSuccess: refresh });
  const revalidate = useMutation({ mutationFn: (proposal: unknown) => api<Row>(`/ai/setup-drafts/${draft!.id}/`, { method: "PATCH", json: { proposal, term: term?.id } }), onSuccess: refresh });
  const confirm = useMutation({ mutationFn: () => api<Row>(`/ai/setup-drafts/${draft!.id}/confirm/`, { method: "POST", json: { confirm: true } }),
    onSuccess: (d) => { setConfirming(false); refresh(d); qc.invalidateQueries(); toast("Records saved."); } });
  const discard = useMutation({ mutationFn: () => api<Row>(`/ai/setup-drafts/${draft!.id}/discard/`, { method: "POST" }), onSuccess: refresh });
  const parsed = (text = json) => { try { setJsonError(""); return JSON.parse(text); } catch (e) { setJsonError(`Not valid JSON: ${String(e)}`); return null; } };
  const configured = status.data?.configured;
  return (
    <div className="space-y-6">
      <PageHeader title="AI setup assistant" description="Describe your institution in plain language. You review everything; nothing is saved until you confirm." />
      {status.isLoading ? <Spinner /> : !configured && (
        <Alert tone="warning">No AI provider is configured on this server. You can still paste or edit a JSON proposal below and validate it the same way, or use the setup screens.</Alert>
      )}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-2">
          <Card title="1 · Describe" action={<Badge>{term?.name ?? "No term selected"}</Badge>}>
            <textarea className="h-36 w-full rounded-lg border border-border bg-surface p-3 text-sm" placeholder={EXAMPLE} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            <div className="mt-3 flex flex-wrap gap-2">
              <Button disabled={!configured || create.isPending || prompt.trim().length < 10} onClick={() => create.mutate({ prompt })}>
                <Sparkles size={16} /> {create.isPending ? "Reading your description…" : "Generate proposal"}
              </Button>
              <Button variant="ghost" onClick={() => setPrompt(EXAMPLE)}>Use example</Button>
              <Button variant="ghost" disabled={create.isPending} onClick={() => { const p = parsed(prompt); if (p) create.mutate({ proposal: p, prompt: "" }); }}>Validate pasted JSON</Button>
            </div>
            {jsonError && !draft && <div className="mt-3"><Alert>{jsonError}</Alert></div>}
            {create.error && <div className="mt-3"><Alert>{errorText(create.error)}</Alert></div>}
          </Card>
          {draft && (
            <Card title={`2 · Review proposal (${draft.status.toLowerCase()})`} action={<span className="text-xs text-muted">from {draft.provider}</span>}>
              <Proposal draft={draft} />
              {draft.status === "DRAFT" && (
                <>
                  <label className="mt-4 block text-sm font-medium">Edit the proposal (JSON)</label>
                  <textarea className="mt-1 h-72 w-full rounded-lg border border-border bg-surface p-3 font-mono text-xs" value={json} onChange={(e) => setJson(e.target.value)} />
                  {jsonError && <Alert>{jsonError}</Alert>}
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button variant="ghost" onClick={() => { const p = parsed(); if (p) revalidate.mutate(p); }} disabled={revalidate.isPending}>Re-validate edits</Button>
                    <Button onClick={() => setConfirming(true)} disabled={!draft.validation?.ok}><CheckCircle2 size={16} /> Confirm and save…</Button>
                    <Button variant="ghost" onClick={() => discard.mutate()}><Trash2 size={14} /> Discard</Button>
                  </div>
                </>
              )}
              {draft.status === "APPLIED" && <Alert tone="success">Saved: {Object.entries(draft.applied_summary?.created ?? {}).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(", ") || "no new records"}.</Alert>}
              {(revalidate.error || confirm.error) && <Alert>{errorText(revalidate.error || confirm.error)}</Alert>}
            </Card>
          )}
        </div>
        <Card title="Previous proposals">
          {drafts.isLoading ? <Spinner /> : (
            <ul className="space-y-2 text-sm">
              {(drafts.data ?? []).map((d) => (
                <li key={d.id}><button onClick={() => setDraft(d)} className={`w-full rounded-lg border p-2 text-left hover:bg-surface-2 ${draft?.id === d.id ? "border-primary" : "border-border"}`}>
                  <div className="flex justify-between"><span>{new Date(d.created_at).toLocaleString()}</span><Badge tone={d.status === "APPLIED" ? "success" : d.status === "DRAFT" ? "warning" : "neutral"}>{d.status}</Badge></div>
                  <div className="truncate text-xs text-muted">{d.prompt || "Pasted JSON"}</div>
                </button></li>
              ))}
              {!(drafts.data ?? []).length && <li className="text-muted">None yet.</li>}
            </ul>
          )}
        </Card>
      </div>
      {confirming && draft && (
        <Modal title="Save these records?" onClose={() => setConfirming(false)}>
          <p className="text-sm">This creates the new departments, rooms, faculty, courses, shifts, batches and assignments listed in the proposal for <strong>{term?.name}</strong>. Existing records with the same codes are reused, never overwritten. Timetables are not changed.</p>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setConfirming(false)}>Cancel</Button>
            <Button onClick={() => confirm.mutate()} disabled={confirm.isPending}>{confirm.isPending ? "Saving…" : "Yes, save them"}</Button>
          </div>
        </Modal>
      )}
    </div>
  );
}

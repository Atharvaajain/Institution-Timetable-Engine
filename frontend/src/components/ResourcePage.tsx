import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { api, type Page } from "../lib/api";
import { useList, useTerm } from "../lib/term";
import { DAY_NAMES, fmtMin } from "../lib/theme";
import { useToast } from "./Toast";
import { Alert, Button, Empty, errorText, fieldErrors, Input, Modal, PageHeader, Select, Spinner } from "./ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
export type Row = Record<string, any>;
export type Field = {
  name: string;
  label: string;
  type?: "text" | "number" | "email" | "select" | "ref" | "refs" | "checkbox" | "tags" | "weekdays" | "time" | "date" | "minutes" | "breaks";
  options?: { value: string; label: string }[];
  ref?: string;
  refFilter?: (o: Row, values: Row) => boolean;
  required?: boolean;
  help?: string;
  show?: (values: Row) => boolean;
  placeholder?: string;
};
export type Lookup = (path: string, id: unknown) => string;
export type ResourceConfig = {
  title: string;
  description?: string;
  path: string;
  termScoped?: boolean;
  fields: Field[];
  columns: { label: string; render: (row: Row, lookup: Lookup) => ReactNode }[];
  defaults?: Row;
  filterParams?: Record<string, string>;
  canCreate?: boolean;
  canEdit?: boolean;
  canDelete?: boolean;
  rowActions?: (row: Row) => ReactNode;
  formExtra?: (values: Row) => ReactNode;
  createLabel?: string;
  onCreated?: (row: Row) => ReactNode;
};

export const labelOf = (o: Row | undefined) =>
  o ? String(o.code && o.name ? `${o.code} · ${o.name}` : (o.full_name ?? o.name ?? o.code ?? o.email ?? o.id)) : "—";

export function useLookups(paths: string[], term?: string) {
  const unique = [...new Set(paths)];
  const results = useQueries({
    queries: unique.map((p) => ({
      queryKey: [p, { term: TERM_SCOPED.has(p) ? term : undefined }],
      queryFn: () =>
        api<Page<Row>>(`${p}?page_size=1000${TERM_SCOPED.has(p) && term ? `&term=${term}` : ""}`).then((r) => r.results),
    })),
  });
  const maps = useMemo(() => {
    const m: Record<string, { list: Row[]; byId: Map<string, Row> }> = {};
    unique.forEach((p, i) => {
      const list = results[i].data ?? [];
      m[p] = { list, byId: new Map(list.map((o) => [String(o.id), o])) };
    });
    return m;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [results.map((r) => r.dataUpdatedAt).join()]);
  const lookup: Lookup = (path, id) => (id == null ? "—" : labelOf(maps[path]?.byId.get(String(id))));
  return { maps, lookup };
}

const TERM_SCOPED = new Set(["/shifts/", "/batches/", "/elective-groups/", "/assignments/", "/calendar-exceptions/"]);

function FieldInput({ f, value, set, maps, values, error }: { f: Field; value: any; set: (v: any) => void; maps: ReturnType<typeof useLookups>["maps"]; values: Row; error?: string }) {
  const t = f.type ?? "text";
  const options = f.ref ? (maps[f.ref]?.list ?? []).filter((o) => !f.refFilter || f.refFilter(o, values)) : [];
  const wrap = (el: ReactNode) => (
    <label className="block space-y-1.5">
      <span className="text-sm font-medium">{f.label}{f.required && <span className="text-danger"> *</span>}</span>
      {el}
      {f.help && <span className="block text-xs text-muted">{f.help}</span>}
      {error && <span className="block text-xs text-danger">{error}</span>}
    </label>
  );
  if (t === "checkbox")
    return (
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={!!value} onChange={(e) => set(e.target.checked)} /> {f.label}
      </label>
    );
  if (t === "select" || t === "ref")
    return wrap(
      <Select value={value ?? ""} onChange={(e) => set(e.target.value || null)} required={f.required}>
        <option value="">—</option>
        {(f.options ?? options.map((o) => ({ value: String(o.id), label: labelOf(o) }))).map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </Select>,
    );
  if (t === "refs") {
    const sel = new Set<string>((value ?? []).map(String));
    return wrap(
      <div className="max-h-44 space-y-1 overflow-y-auto rounded-lg border border-border p-2">
        {options.length === 0 && <span className="text-xs text-muted">No options available.</span>}
        {options.map((o) => (
          <label key={o.id} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={sel.has(String(o.id))}
              onChange={(e) => set(e.target.checked ? [...sel, String(o.id)] : [...sel].filter((x) => x !== String(o.id)))} />
            {labelOf(o)}
          </label>
        ))}
      </div>,
    );
  }
  if (t === "weekdays") {
    const days: number[] = value ?? [];
    return wrap(
      <div className="flex flex-wrap gap-1">
        {[1, 2, 3, 4, 5, 6, 7].map((d) => (
          <button type="button" key={d} onClick={() => set(days.includes(d) ? days.filter((x) => x !== d) : [...days, d].sort())}
            className={`rounded-md border px-2.5 py-1 text-xs ${days.includes(d) ? "border-primary bg-primary text-primary-fg" : "border-border"}`}>
            {DAY_NAMES[d]}
          </button>
        ))}
      </div>,
    );
  }
  if (t === "tags")
    return wrap(
      <input className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm" placeholder={f.placeholder ?? "comma separated"}
        value={(value ?? []).join(", ")} onChange={(e) => set(e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} />,
    );
  if (t === "minutes")
    return wrap(
      <input type="time" className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm" required={f.required}
        value={value == null ? "" : fmtMin(value)} onChange={(e) => {
          const [h, m] = e.target.value.split(":").map(Number);
          set(Number.isFinite(h) ? h * 60 + (m || 0) : null);
        }} />,
    );
  if (t === "breaks") {
    const rows: Row[] = value ?? [];
    const upd = (i: number, k: string, v: any) => set(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
    return wrap(
      <div className="space-y-2">
        {rows.map((r, i) => (
          <div key={i} className="flex items-center gap-2 text-sm">
            <span className="text-muted">after P</span>
            <input type="number" min={1} className="w-16 rounded border border-border bg-surface px-2 py-1" value={r.after_period}
              onChange={(e) => upd(i, "after_period", Number(e.target.value))} />
            <input type="number" min={1} className="w-20 rounded border border-border bg-surface px-2 py-1" value={r.minutes}
              onChange={(e) => upd(i, "minutes", Number(e.target.value))} />
            <span className="text-muted">min</span>
            <input className="flex-1 rounded border border-border bg-surface px-2 py-1" value={r.label ?? ""} placeholder="Lunch"
              onChange={(e) => upd(i, "label", e.target.value)} />
            <button type="button" className="text-danger" onClick={() => set(rows.filter((_, j) => j !== i))}>✕</button>
          </div>
        ))}
        <Button type="button" variant="ghost" onClick={() => set([...rows, { after_period: 1, minutes: 15, label: "Break" }])}>
          <Plus size={14} /> Add break
        </Button>
      </div>,
    );
  }
  return (
    <Input label={f.label + (f.required ? " *" : "")} type={t} value={value ?? ""} required={f.required} placeholder={f.placeholder}
      error={error} step={t === "number" ? "any" : undefined}
      onChange={(e) => set(t === "number" ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value)} />
  );
}

export function ResourceForm({ config, initial, onSaved, onCancel }: { config: ResourceConfig; initial: Row; onSaved: (r: Row) => void; onCancel: () => void }) {
  const { term } = useTerm();
  const { maps } = useLookups(config.fields.flatMap((f) => (f.ref ? [f.ref] : [])), term?.id);
  const [values, setValues] = useState<Row>(initial);
  const qc = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => {
      const body: Row = {};
      for (const f of config.fields) {
        if (f.show && !f.show(values)) continue;
        const isText = !f.type || f.type === "text" || f.type === "email";
        // Empty text stays "" (text columns are NOT NULL); empty choices, numbers and dates are sent as null.
        body[f.name] = values[f.name] === "" && !isText ? null : values[f.name];
      }
      if (config.termScoped && term) body.term = values.term ?? term.id;
      return initial.id
        ? api<Row>(`${config.path}${initial.id}/`, { method: "PATCH", json: body })
        : api<Row>(config.path, { method: "POST", json: body });
    },
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: [config.path] });
      toast(initial.id ? "Changes saved." : `${config.title.replace(/s$/, "")} created.`);
      onSaved(r);
    },
  });
  const errs = save.error ? fieldErrors(save.error) : {};
  const general = errs.non_field_errors ?? errs.detail ?? (save.error && !Object.keys(errs).some((k) => config.fields.some((f) => f.name === k)) ? errorText(save.error) : "");
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <div className="grid gap-4 sm:grid-cols-2">
        {config.fields.filter((f) => !f.show || f.show(values)).map((f) => (
          <div key={f.name} className={["refs", "breaks", "tags", "weekdays"].includes(f.type ?? "") ? "sm:col-span-2" : ""}>
            <FieldInput f={f} value={values[f.name]} values={values} maps={maps} error={errs[f.name]}
              set={(v) => setValues((s) => ({ ...s, [f.name]: v }))} />
          </div>
        ))}
      </div>
      {config.formExtra?.(values)}
      {general && <Alert>{general}</Alert>}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
      </div>
    </form>
  );
}

export default function ResourcePage({ config }: { config: ResourceConfig }) {
  const { term } = useTerm();
  const params = { ...(config.termScoped ? { term: term?.id } : {}), ...config.filterParams };
  const list = useList<Row>(config.path, params, !config.termScoped || !!term);
  const refPaths = config.fields.flatMap((f) => (f.ref ? [f.ref] : []));
  const { lookup } = useLookups(refPaths, term?.id);
  const [editing, setEditing] = useState<Row | null>(null);
  const [created, setCreated] = useState<ReactNode>(null);
  const [q, setQ] = useState("");
  const qc = useQueryClient();
  const toast = useToast();
  const del = useMutation({
    mutationFn: (id: string) => api(`${config.path}${id}/`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [config.path] }); toast("Deleted."); },
    onError: (e) => toast(errorText(e), "error"),
  });
  const rows = (list.data ?? []).filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase()));
  return (
    <div>
      <PageHeader title={config.title} description={config.description}
        actions={config.canCreate !== false && (
          <Button onClick={() => setEditing({ ...(config.defaults ?? {}) })} disabled={config.termScoped && !term}>
            <Plus size={16} /> {config.createLabel ?? "Add"}
          </Button>
        )} />
      {config.termScoped && !term && <Alert tone="warning">Create an academic term first (Terms page).</Alert>}
      <div className="mb-3 flex items-center gap-2 rounded-lg border border-border bg-surface px-3">
        <Search size={16} className="text-muted" />
        <input className="w-full bg-transparent py-2 text-sm outline-none" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {del.error && <div className="mb-3"><Alert>{errorText(del.error)}</Alert></div>}
      {list.isLoading ? <Spinner /> : list.error ? <Alert>{errorText(list.error)}</Alert> : rows.length === 0 ? (
        <Empty title={`No ${config.title.toLowerCase()} yet`}>Use “{config.createLabel ?? "Add"}” to create one.</Empty>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-border bg-surface-2 text-xs uppercase tracking-wide text-muted">
              <tr>
                {config.columns.map((c) => <th key={c.label} className="px-4 py-3 font-medium">{c.label}</th>)}
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((r) => (
                <tr key={r.id} className="hover:bg-surface-2/50">
                  {config.columns.map((c) => <td key={c.label} className="px-4 py-2.5">{c.render(r, lookup)}</td>)}
                  <td className="whitespace-nowrap px-4 py-2.5 text-right">
                    {config.rowActions?.(r)}
                    {config.canEdit !== false && (
                      <button className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-fg" aria-label="Edit" onClick={() => setEditing(r)}>
                        <Pencil size={15} />
                      </button>
                    )}
                    {config.canDelete !== false && (
                      <button className="rounded p-1.5 text-muted hover:bg-danger/10 hover:text-danger" aria-label="Delete"
                        onClick={() => confirm("Delete this record? This cannot be undone.") && del.mutate(r.id)}>
                        <Trash2 size={15} />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && (
        <Modal title={`${editing.id ? "Edit" : "New"} ${config.title.replace(/s$/, "").toLowerCase()}`} onClose={() => setEditing(null)} wide>
          <ResourceForm config={config} initial={editing} onCancel={() => setEditing(null)}
            onSaved={(r) => { setEditing(null); if (!editing.id && config.onCreated) setCreated(config.onCreated(r)); }} />
        </Modal>
      )}
      {created && <Modal title="Created" onClose={() => setCreated(null)}>{created}</Modal>}
    </div>
  );
}

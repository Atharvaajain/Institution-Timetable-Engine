import type React from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bot, Search, Send } from "lucide-react";
import { useState } from "react";
import type { Row } from "../components/ResourcePage";
import { Alert, Badge, Button, Card, errorText, Input, PageHeader, Select, Spinner } from "../components/ui";
import { api } from "../lib/api";

type Msg = { role: "user" | "assistant"; content: string; tools?: Row[] };
const today = () => new Date().toISOString().slice(0, 10);

function Result({ data }: { data: Row }) {
  const list: Row[] | undefined = data.free_rooms ?? data.classes ?? data.changes ?? data.teaching ?? data.matches;
  return (
    <div className="space-y-2 text-sm">
      {data.faculty && data.on_leave !== undefined && (
        <p>{data.faculty} on {data.date}: {data.on_leave ? <Badge tone="danger">On leave</Badge> : <Badge tone="success">Not on leave</Badge>}
          {data.unavailable?.length > 0 && <> · unavailable {data.unavailable.join(", ")}</>}</p>
      )}
      {!list?.length ? <p className="text-muted">Nothing found.</p> : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {list.slice(0, 50).map((r, i) => (
            <li key={i} className="px-3 py-2">{typeof r === "string" ? r : Object.entries(r).filter(([, v]) => v !== null && v !== "").map(([k, v]) => (
              <span key={k} className="mr-3"><span className="text-muted">{k}:</span> {Array.isArray(v) ? v.join(", ") : String(v)}</span>
            ))}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function QuickAnswers() {
  const [tool, setTool] = useState("free_rooms");
  const [f, setF] = useState<Row>({ date: today(), start_time: "10:00", end_time: "11:00", min_capacity: "", room_type: "", faculty: "", batch: "", room: "", date_from: today(), date_to: today() });
  const run = useMutation({ mutationFn: () => api<Row>(`/ai/tools/${tool}/`, { method: "POST", json: f }) });
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <Card title="Quick answers" action={<span className="text-xs text-muted">no AI needed</span>}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run.mutate(); }}>
        <Select value={tool} onChange={(e) => { setTool(e.target.value); run.reset(); }}>
          <option value="free_rooms">Which rooms are free?</option>
          <option value="faculty_availability">Is a faculty member available?</option>
          <option value="schedule">Show a timetable</option>
          <option value="substitutions">Substitutions & changes</option>
        </Select>
        {tool === "free_rooms" && (<div className="grid grid-cols-2 gap-2">
          <Input label="Date" type="date" value={f.date} onChange={set("date")} />
          <Select label="Type" value={f.room_type} onChange={set("room_type")}><option value="">Any</option><option>LECTURE</option><option>LAB</option><option>SEMINAR</option></Select>
          <Input label="From" type="time" value={f.start_time} onChange={set("start_time")} />
          <Input label="To" type="time" value={f.end_time} onChange={set("end_time")} />
          <Input label="Min. seats" type="number" value={f.min_capacity} onChange={set("min_capacity")} />
        </div>)}
        {tool === "faculty_availability" && (<div className="grid grid-cols-2 gap-2">
          <Input label="Faculty name" value={f.faculty} onChange={set("faculty")} required /><Input label="Date" type="date" value={f.date} onChange={set("date")} /></div>)}
        {tool === "schedule" && (<div className="grid grid-cols-2 gap-2">
          <Input label="Batch name or code" value={f.batch} onChange={set("batch")} /><Input label="…or faculty name" value={f.faculty} onChange={set("faculty")} />
          <Input label="…or room code" value={f.room} onChange={set("room")} /><span />
          <Input label="From" type="date" value={f.date_from} onChange={set("date_from")} /><Input label="To" type="date" value={f.date_to} onChange={set("date_to")} /></div>)}
        {tool === "substitutions" && (<div className="grid grid-cols-2 gap-2">
          <Input label="From" type="date" value={f.date_from} onChange={set("date_from")} /><Input label="To" type="date" value={f.date_to} onChange={set("date_to")} /></div>)}
        <Button type="submit" disabled={run.isPending}><Search size={14} /> Look up</Button>
      </form>
      <div className="mt-4">{run.isPending ? <Spinner /> : run.error ? <Alert>{errorText(run.error)}</Alert> : run.data && <Result data={run.data} />}</div>
    </Card>
  );
}

export default function Ask() {
  const status = useQuery({ queryKey: ["ai-status"], queryFn: () => api<Row>("/ai/status/") });
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const chat = useMutation({
    mutationFn: (question: string) => api<Row>("/ai/chat/", { method: "POST", json: { question, history: msgs.map(({ role, content }) => ({ role, content })) } }),
    onSuccess: (d) => setMsgs((m) => [...m, { role: "assistant", content: d.answer, tools: d.tool_calls }]),
  });
  const ask = (e: React.FormEvent) => {
    e.preventDefault();
    if (!q.trim()) return;
    setMsgs((m) => [...m, { role: "user", content: q }]);
    chat.mutate(q);
    setQ("");
  };
  const configured = status.data?.configured;
  return (
    <div>
      <PageHeader title="Ask the timetable" description="Questions about schedules, free rooms, faculty availability and substitutions. Answers come from read-only lookups." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Assistant" action={configured ? <Badge tone="success">{status.data?.provider}</Badge> : <Badge>offline</Badge>}>
          {!status.isLoading && !configured && <div className="mb-3"><Alert tone="warning">The AI assistant is not configured on this server. Use quick answers — they give the same facts.</Alert></div>}
          <div className="mb-3 max-h-[440px] min-h-40 space-y-3 overflow-y-auto">
            {msgs.length === 0 && <p className="text-sm text-muted">Try: “Which labs are free tomorrow 2–4 pm?” or “When does my next Data Structures class meet?”</p>}
            {msgs.map((m, i) => (
              <div key={i} className={`flex gap-2 ${m.role === "user" ? "justify-end" : ""}`}>
                {m.role === "assistant" && <Bot size={18} className="mt-1 shrink-0 text-primary" />}
                <div className={`max-w-[85%] whitespace-pre-wrap rounded-xl px-3 py-2 text-sm ${m.role === "user" ? "bg-primary text-primary-fg" : "bg-surface-2"}`}>
                  {m.content}
                  {m.tools && m.tools.length > 0 && <div className="mt-1 text-[11px] opacity-70">looked up: {m.tools.map((t) => t.tool).join(", ")}</div>}
                </div>
              </div>
            ))}
            {chat.isPending && <Spinner label="Looking it up…" />}
            {chat.error && <Alert>{errorText(chat.error)}</Alert>}
          </div>
          <form onSubmit={ask} className="flex gap-2">
            <input className="flex-1 rounded-lg border border-border bg-surface px-3 py-2 text-sm" placeholder={configured ? "Ask a question…" : "Assistant unavailable"}
              disabled={!configured} value={q} onChange={(e) => setQ(e.target.value)} maxLength={1000} />
            <Button type="submit" disabled={!configured || chat.isPending} aria-label="Send"><Send size={16} /></Button>
          </form>
        </Card>
        <QuickAnswers />
      </div>
    </div>
  );
}

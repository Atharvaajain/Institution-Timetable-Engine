import { CalendarDays } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import { Button, errorText, Input } from "../components/ui";
import { useAuth } from "../lib/auth";

export default function Login({ mode = "login" }: { mode?: "login" | "register" }) {
  const { user, login, register } = useAuth();
  const [form, setForm] = useState({ email: "", password: "", code: "", full_name: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "login") await login(form.email, form.password);
      else await register(form);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen place-items-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <div className="mb-4 grid h-12 w-12 place-items-center rounded-xl bg-primary text-primary-fg">
            <CalendarDays />
          </div>
          <h1 className="text-xl font-semibold">{mode === "login" ? "Sign in to Timetable Engine" : "Join your institution"}</h1>
          <p className="mt-1 text-sm text-muted">
            {mode === "login" ? "Smart, clash-free scheduling for your campus." : "Use the invitation code from your coordinator."}
          </p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-xl border border-border bg-surface p-6 shadow-sm">
          {mode === "register" && (
            <>
              <Input label="Invitation code" value={form.code} onChange={set("code")} placeholder="ABCD-EFGH-JKLM" required />
              <Input label="Full name" value={form.full_name} onChange={set("full_name")} required />
            </>
          )}
          <Input label="Email" type="email" autoComplete="email" value={form.email} onChange={set("email")} required />
          <Input label="Password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"}
            value={form.password} onChange={set("password")} required />
          {error && <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">{error}</p>}
          <Button type="submit" disabled={busy} className="w-full">
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </Button>
        </form>
        <p className="mt-4 text-center text-sm text-muted">
          {mode === "login" ? <>Have an invitation code? <Link className="text-primary" to="/register">Create an account</Link></>
            : <>Already registered? <Link className="text-primary" to="/login">Sign in</Link></>}
        </p>
      </div>
    </div>
  );
}

import { useState, type FormEvent } from "react";
import { useToast } from "../components/Toast";
import { Alert, Button, Card, fieldErrors, Input, PageHeader } from "../components/ui";
import { useAuth } from "../lib/auth";

export default function Profile() {
  const { user, changePassword } = useAuth();
  const toast = useToast();
  const [f, setF] = useState({ current: "", next: "", confirm: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (f.next !== f.confirm) return setErrors({ confirm: "The new passwords do not match." });
    setBusy(true);
    setErrors({});
    try {
      await changePassword(f.current, f.next);
      setF({ current: "", next: "", confirm: "" });
      toast("Password changed. Other devices have been signed out.");
    } catch (err) {
      const fe = fieldErrors(err);
      setErrors(Object.keys(fe).length ? fe : { non_field_errors: "Could not change the password." });
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="max-w-xl space-y-6">
      <PageHeader title="Profile" />
      <Card title="Account">
        <dl className="grid grid-cols-[110px_1fr] gap-y-2 text-sm">
          <dt className="text-muted">Name</dt><dd>{user?.full_name || "—"}</dd>
          <dt className="text-muted">Email</dt><dd>{user?.email}</dd>
          <dt className="text-muted">Role</dt><dd>{user?.role}</dd>
          <dt className="text-muted">Institution</dt><dd>{user?.institution?.name}</dd>
        </dl>
      </Card>
      <Card title="Change password">
        <form className="space-y-3" onSubmit={submit}>
          <Input label="Current password" type="password" autoComplete="current-password" value={f.current} required
            onChange={(e) => setF({ ...f, current: e.target.value })} error={errors.current_password} />
          <Input label="New password" type="password" autoComplete="new-password" value={f.next} required minLength={8}
            onChange={(e) => setF({ ...f, next: e.target.value })} error={errors.new_password} />
          <Input label="Repeat new password" type="password" autoComplete="new-password" value={f.confirm} required
            onChange={(e) => setF({ ...f, confirm: e.target.value })} error={errors.confirm} />
          {(errors.non_field_errors || errors.detail) && <Alert>{errors.non_field_errors || errors.detail}</Alert>}
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : "Change password"}</Button>
        </form>
      </Card>
    </div>
  );
}

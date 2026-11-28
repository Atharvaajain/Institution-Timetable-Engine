import { Download } from "lucide-react";
import { useState } from "react";
import { download } from "../lib/api";
import { Button, errorText } from "./ui";

export default function DownloadButton({ path, name, label }: { path: string; name: string; label: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <span className="inline-flex items-center gap-2">
      <Button variant="ghost" className="border border-border" disabled={busy} title={error || undefined}
        onClick={async () => { setBusy(true); setError(""); try { await download(path, name); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } }}>
        <Download size={14} /> {busy ? "Preparing…" : label}
      </Button>
      {error && <span className="text-xs text-danger">{error}</span>}
    </span>
  );
}

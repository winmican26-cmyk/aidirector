"use client";

import * as React from "react";
import { Code2, Copy, Check, Key, Plus, ShieldAlert, Trash2 } from "lucide-react";
import { TopBar } from "@/components/layout/TopBar";
import { Surface } from "@/design-system/Surface";
import { Badge } from "@/design-system/Badge";
import { Button } from "@/design-system/Button";
import { useApiKeys } from "@/hooks/useApiKeys";
import { useApi } from "@/lib/api/runtime";
import { cn } from "@/lib/cn";
import { toast } from "@/stores/toast-store";
import type { ApiKeyCreated } from "@/lib/api/types";

export default function DevelopersPage() {
  const { keys, loading, error, create, revoke } = useApiKeys();
  const { baseUrl } = useApi();
  const [showCreate, setShowCreate] = React.useState(false);
  const [justCreated, setJustCreated] = React.useState<ApiKeyCreated | null>(null);
  const [revoking, setRevoking] = React.useState<string | null>(null);

  const activeKeys = keys.filter((k) => !k.revoked_at);
  const exampleKey = justCreated?.key ?? "aid_live_YOUR_API_KEY";

  const handleRevoke = async (id: string, name: string) => {
    setRevoking(id);
    try {
      await revoke(id);
      toast.success("Key revoked", `"${name}" can no longer authenticate.`);
    } catch (e) {
      toast.error("Could not revoke key", e instanceof Error ? e.message : "Please try again.");
    } finally {
      setRevoking(null);
    }
  };

  return (
    <>
      <TopBar
        title="Developers"
        subtitle="API keys for external tools — upload, poll jobs, and pull clips without a browser session"
        trailing={
          <Button size="sm" onClick={() => setShowCreate(true)}>
            <Plus className="h-3.5 w-3.5 mr-1.5" />
            Create new key
          </Button>
        }
      />

      <div className="px-6 lg:px-8 py-6 max-w-3xl space-y-6">
        {showCreate && (
          <CreateKeyForm
            create={create}
            onCreated={(k) => {
              setJustCreated(k);
              setShowCreate(false);
            }}
            onCancel={() => setShowCreate(false)}
          />
        )}

        {justCreated && (
          <RevealKeyCard created={justCreated} onDismiss={() => setJustCreated(null)} />
        )}

        {/* ── Existing keys ── */}
        <Surface variant="card" className="p-6">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-semibold">API keys</h2>
            <Badge tone="muted">{activeKeys.length} active</Badge>
          </div>

          {loading && (
            <p className="text-sm text-[color:var(--color-text-tertiary)] py-6 text-center">
              Loading…
            </p>
          )}
          {error && (
            <p className="text-sm text-[color:var(--color-accent-red)] py-6 text-center">
              {error}
            </p>
          )}
          {!loading && !error && keys.length === 0 && (
            <div className="text-center py-10">
              <Key className="mx-auto h-8 w-8 text-[color:var(--color-text-tertiary)] mb-3" strokeWidth={1.5} />
              <p className="text-sm text-[color:var(--color-text-secondary)]">No API keys yet</p>
              <p className="text-xs text-[color:var(--color-text-tertiary)] mt-1">
                Create one to authenticate external tools against the AI Director API.
              </p>
            </div>
          )}

          {keys.length > 0 && (
            <div className="divide-y divide-[color:var(--color-border-soft)]">
              {keys.map((k) => (
                <div key={k.id} className="flex items-center justify-between gap-4 py-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium truncate">{k.name}</span>
                      {k.revoked_at ? (
                        <Badge tone="muted">Revoked</Badge>
                      ) : (
                        <Badge tone="accent">Active</Badge>
                      )}
                    </div>
                    <p className="mt-0.5 font-mono text-xs text-[color:var(--color-text-tertiary)]">
                      {k.key_prefix}
                      {"•".repeat(8)}
                    </p>
                    <p className="mt-1 text-[10px] text-[color:var(--color-text-tertiary)]">
                      Created {new Date(k.created_at).toLocaleDateString()}
                      {" · "}
                      {k.last_used_at
                        ? `Last used ${new Date(k.last_used_at).toLocaleDateString()}`
                        : "Never used"}
                    </p>
                  </div>
                  {!k.revoked_at && (
                    <button
                      onClick={() => handleRevoke(k.id, k.name)}
                      disabled={revoking === k.id}
                      className="shrink-0 p-2 rounded-lg text-[color:var(--color-text-tertiary)] hover:text-[color:var(--color-accent-red)] hover:bg-[color:var(--color-accent-red)]/10 transition-colors disabled:opacity-50"
                      title="Revoke key"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </Surface>

        {/* ── Quick start ── */}
        <Surface variant="card" className="p-6">
          <div className="flex items-center gap-2 mb-3">
            <Code2 className="h-4 w-4 text-[color:var(--color-text-tertiary)]" />
            <h2 className="text-base font-semibold">Quick start</h2>
          </div>
          <p className="text-sm text-[color:var(--color-text-secondary)] mb-4">
            Pass your key the same way you'd pass a browser session token —
            as a bearer token. Read-only job and clip status endpoints
            accept it:
          </p>
          <CodeBlock
            code={`curl "${baseUrl || "https://api.aidirector.example.com"}/api/v1/jobs" \\\n  -H "Authorization: Bearer ${exampleKey}"`}
          />
          <p className="text-xs text-[color:var(--color-text-tertiary)] mt-3">
            Also available: <code className="text-[color:var(--color-text-secondary)]">GET /api/v1/jobs/{"{id}"}</code>{" "}
            and <code className="text-[color:var(--color-text-secondary)]">GET /api/v1/jobs/{"{id}"}/view</code>{" "}
            (the full clip/render status for one job). Write and billing
            endpoints still require a signed-in browser session.
          </p>
        </Surface>
      </div>
    </>
  );
}

// ── Create form ──────────────────────────────────────────────────────────

function CreateKeyForm({
  create,
  onCreated,
  onCancel,
}: {
  create: (name: string) => Promise<ApiKeyCreated>;
  onCreated: (key: ApiKeyCreated) => void;
  onCancel: () => void;
}) {
  const [name, setName] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    try {
      const created = await create(name.trim());
      onCreated(created);
      setName("");
    } catch (e) {
      toast.error("Could not create key", e instanceof Error ? e.message : "Please try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Surface variant="card" className="p-6">
      <h2 className="text-base font-semibold mb-4">New API key</h2>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-[color:var(--color-text-secondary)] uppercase tracking-wider">
            Name
          </label>
          <input
            autoFocus
            className="w-full rounded-lg bg-[color:var(--color-surface-2)] border border-[color:var(--color-border-soft)] px-3 py-2 text-sm placeholder:text-[color:var(--color-text-tertiary)] focus:outline-none focus:ring-1 focus:ring-[color:var(--color-accent-green)] transition-colors"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. CI pipeline"
            required
          />
        </div>
        <div className="flex gap-3">
          <Button type="submit" disabled={saving || !name.trim()}>
            {saving ? "Creating…" : "Create key"}
          </Button>
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Surface>
  );
}

// ── One-time reveal ──────────────────────────────────────────────────────

function RevealKeyCard({
  created,
  onDismiss,
}: {
  created: ApiKeyCreated;
  onDismiss: () => void;
}) {
  const [copied, setCopied] = React.useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(created.key);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error("Could not copy", "Select and copy the key manually.");
    }
  };

  return (
    <Surface
      variant="elevated"
      className="p-6 border-[color:var(--color-accent-gold)]/40"
    >
      <div className="flex items-start gap-3">
        <ShieldAlert className="h-5 w-5 shrink-0 text-[color:var(--color-accent-gold)] mt-0.5" />
        <div className="flex-1 min-w-0">
          <h2 className="text-base font-semibold">"{created.name}" was created</h2>
          <p className="text-sm text-[color:var(--color-text-secondary)] mt-1">
            Copy this key now — for your security, it won't be shown again.
            If you lose it, you'll need to revoke it and create a new one.
          </p>
          <CodeBlock code={created.key} onCopy={handleCopy} copied={copied} />
          <Button size="sm" variant="ghost" className="mt-3" onClick={onDismiss}>
            I've copied it — dismiss
          </Button>
        </div>
      </div>
    </Surface>
  );
}

// ── Small helpers ──────────────────────────────────────────────────────────

function CodeBlock({
  code,
  onCopy,
  copied,
}: {
  code: string;
  onCopy?: () => void;
  copied?: boolean;
}) {
  const [localCopied, setLocalCopied] = React.useState(false);
  const isCopied = copied ?? localCopied;

  const handleClick = async () => {
    if (onCopy) {
      onCopy();
      return;
    }
    try {
      await navigator.clipboard.writeText(code);
      setLocalCopied(true);
      setTimeout(() => setLocalCopied(false), 2000);
    } catch {
      toast.error("Could not copy", "Select and copy the text manually.");
    }
  };

  return (
    <div className="relative mt-2 group">
      <pre className="rounded-lg bg-[color:var(--color-surface-0)] border border-[color:var(--color-border-soft)] px-4 py-3 text-xs font-mono overflow-x-auto whitespace-pre-wrap break-all text-[color:var(--color-text-primary)]">
        {code}
      </pre>
      <button
        onClick={handleClick}
        className={cn(
          "absolute top-2 right-2 p-1.5 rounded-md bg-[color:var(--color-surface-2)] border border-[color:var(--color-border-soft)] text-[color:var(--color-text-tertiary)] hover:text-[color:var(--color-text-primary)] transition-colors",
        )}
        title="Copy to clipboard"
      >
        {isCopied ? (
          <Check className="h-3.5 w-3.5 text-[color:var(--color-accent-green)]" />
        ) : (
          <Copy className="h-3.5 w-3.5" />
        )}
      </button>
    </div>
  );
}

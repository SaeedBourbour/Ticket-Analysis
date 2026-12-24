"use client";

import { FormEvent, useEffect, useState } from "react";
import { Save, PlugZap } from "lucide-react";
import { useAdminText } from "./useAdminText";

type AdForm = {
  enabled: boolean;
  mockMode: boolean;
  url: string;
  baseDn: string;
  domain: string;
  bindDn: string;
  bindPassword: string;
  searchFilter: string;
  adminGroup: string;
};

const empty: AdForm = {
  enabled: true,
  mockMode: true,
  url: "",
  baseDn: "",
  domain: "",
  bindDn: "",
  bindPassword: "",
  searchFilter: "(sAMAccountName={username})",
  adminGroup: "PortalAdmins",
};

export function DirectoryManager() {
  const text = useAdminText();
  const [form, setForm] = useState<AdForm>(empty);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => {
    fetch("/api/admin/directory")
      .then((r) => r.json())
      .then((data) => {
        if (data.config) setForm({ ...empty, ...data.config });
      })
      .catch(() => setMsg(text.error));
  }, [text.error]);

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const res = await fetch("/api/admin/directory", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(form),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      setForm({ ...form, ...data.config });
      setMsg(text.saved);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  async function onTest() {
    setBusy(true);
    setMsg("");
    try {
      const res = await fetch("/api/admin/directory", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "test", ...form }),
      });
      const data = await res.json();
      setMsg(data.message || (data.ok ? "OK" : text.error));
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSave} className="glass space-y-4 rounded-2xl p-5">
      <h2 className="text-lg font-semibold">{text.directoryFormTitle}</h2>
      <p className="text-sm text-[var(--ink-muted)]">{text.directoryFormHint}</p>

      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          {text.adEnabled}
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={form.mockMode}
            onChange={(e) => setForm({ ...form, mockMode: e.target.checked })}
          />
          {text.adMockMode}
        </label>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        {(
          [
            ["url", text.adUrl],
            ["baseDn", text.adBaseDn],
            ["domain", text.adDomain],
            ["bindDn", text.adBindDn],
            ["searchFilter", text.adSearchFilter],
            ["adminGroup", text.adAdminGroup],
          ] as const
        ).map(([key, label]) => (
          <div key={key} className={key === "url" || key === "baseDn" ? "sm:col-span-2" : ""}>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{label}</label>
            <input
              className="input-field"
              dir="ltr"
              value={form[key]}
              onChange={(e) => setForm({ ...form, [key]: e.target.value })}
            />
          </div>
        ))}
        <div className="sm:col-span-2">
          <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.adBindPassword}</label>
          <input
            className="input-field"
            dir="ltr"
            type="password"
            value={form.bindPassword}
            onChange={(e) => setForm({ ...form, bindPassword: e.target.value })}
            placeholder="********"
          />
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        <button className="btn-primary" type="submit" disabled={busy}>
          <Save size={16} />
          {text.save}
        </button>
        <button className="btn-ghost" type="button" onClick={onTest} disabled={busy}>
          <PlugZap size={16} />
          {text.testConnection}
        </button>
        {msg && <span className="text-sm text-[var(--ink-muted)]">{msg}</span>}
      </div>
    </form>
  );
}

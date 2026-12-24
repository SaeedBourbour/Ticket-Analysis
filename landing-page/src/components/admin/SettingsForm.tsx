"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { Save } from "lucide-react";
import { useAdminText } from "./useAdminText";

export function SettingsForm({ initial }: { initial: Record<string, string> }) {
  const router = useRouter();
  const [settings, setSettings] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const text = useAdminText();

  function set(key: string, value: string) {
    setSettings((prev) => ({ ...prev, [key]: value }));
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const res = await fetch("/api/admin/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ settings }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      setSettings(data.settings);
      setMsg(text.settingsSaved);
      router.refresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  const fields: { key: string; label: string; multiline?: boolean }[] = [
    { key: "brandName", label: text.brandName },
    { key: "brandTagline", label: text.tagline },
    { key: "heroTitle", label: text.heroTitle },
    { key: "heroSubtitle", label: text.heroSubtitle, multiline: true },
    { key: "footerText", label: text.footer },
    { key: "primaryColor", label: text.primaryColor },
    { key: "accentColor", label: text.accentColor },
  ];

  return (
    <form onSubmit={onSubmit} className="glass space-y-4 rounded-2xl p-5">
      <h2 className="text-lg font-semibold">{text.customize}</h2>
      <div className="grid gap-3">
        {fields.map((f) => (
          <div key={f.key}>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">
              {f.label}
            </label>
            {f.multiline ? (
              <textarea
                className="input-field min-h-[80px]"
                value={settings[f.key] || ""}
                onChange={(e) => set(f.key, e.target.value)}
              />
            ) : (
              <input
                className="input-field"
                value={settings[f.key] || ""}
                onChange={(e) => set(f.key, e.target.value)}
              />
            )}
          </div>
        ))}
        <div className="flex flex-wrap gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={settings.showTiles !== "false"}
              onChange={(e) => set("showTiles", e.target.checked ? "true" : "false")}
            />
            {text.showTiles}
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={settings.showDashboards !== "false"}
              onChange={(e) =>
                set("showDashboards", e.target.checked ? "true" : "false")
              }
            />
            {text.showDashboards}
          </label>
        </div>
      </div>
      <div className="flex items-center gap-3">
        <button className="btn-primary" type="submit" disabled={busy}>
          <Save size={16} />
          {text.saveSettings}
        </button>
        {msg && <span className="text-sm text-[var(--ink-muted)]">{msg}</span>}
      </div>
    </form>
  );
}

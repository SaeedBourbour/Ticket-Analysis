"use client";

import { FormEvent, useEffect, useState } from "react";
import { Play, Save } from "lucide-react";
import { useAdminText } from "./useAdminText";
import { useLanguage } from "@/components/LanguageProvider";

type MetricBinding = {
  key: string;
  title?: string;
  apiSlug?: string | null;
  path?: string | null;
  formula?: string | null;
  unit?: string | null;
  fallback?: unknown;
  raw?: boolean;
};

type ApiOpt = { slug: string; name: string };

const KEY_LABELS: Record<string, { fa: string; en: string }> = {
  state_of_risk: { fa: "وضعیت ریسک", en: "Risk state" },
  state_of_projects: { fa: "وضعیت پروژه‌ها", en: "Projects state" },
  physical_servers: { fa: "سرورهای فیزیکی (لیست)", en: "Physical servers (list)" },
  virtual_machines: { fa: "ماشین‌های مجازی (لیست)", en: "Virtual machines (list)" },
  tickets: { fa: "تیکت‌ها (لیست)", en: "Tickets (list)" },
  total_tasks: { fa: "تعداد تسک‌های در حال اجرا", en: "Running tasks count" },
  total_tickets: { fa: "تیکت‌های ایجادشده", en: "Created tickets count" },
  total_pending: { fa: "تیکت‌های در انتظار", en: "Pending tickets count" },
};

export function DashboardMetricsManager() {
  const text = useAdminText();
  const { lang } = useLanguage();
  const [metrics, setMetrics] = useState<MetricBinding[]>([]);
  const [apis, setApis] = useState<ApiOpt[]>([]);
  const [help, setHelp] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [previews, setPreviews] = useState<Record<string, string>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const res = await fetch("/api/admin/dashboard-metrics");
      if (!res.ok) return;
      const data = await res.json();
      if (cancelled) return;
      setMetrics(data.metrics || []);
      setApis(data.apis || []);
      setHelp((lang === "en" ? data.formulaHelp?.en : data.formulaHelp?.fa) || []);
    })();
    return () => {
      cancelled = true;
    };
  }, [lang]);

  function update(key: string, patch: Partial<MetricBinding>) {
    setMetrics((prev) => prev.map((m) => (m.key === key ? { ...m, ...patch } : m)));
  }

  async function onSave(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const res = await fetch("/api/admin/dashboard-metrics", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ metrics }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      setMsg(text.saved);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  async function previewOne(m: MetricBinding) {
    if (!m.apiSlug) {
      setPreviews((p) => ({ ...p, [m.key]: text.needApi }));
      return;
    }
    const res = await fetch("/api/admin/dashboard-metrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        apiSlug: m.apiSlug,
        path: m.path,
        formula: m.formula,
        unit: m.unit,
      }),
    });
    const data = await res.json();
    setPreviews((p) => ({
      ...p,
      [m.key]: data.ok ? String(data.display) : data.error || text.error,
    }));
  }

  return (
    <form onSubmit={onSave} className="glass space-y-4 rounded-2xl p-5">
      <div>
        <h2 className="text-lg font-semibold">{text.metricsTitle}</h2>
        <p className="text-sm text-[var(--ink-muted)]">{text.metricsSubtitle}</p>
      </div>

      {help.length > 0 && (
        <div className="rounded-xl border border-[var(--border)] bg-black/5 p-3 text-xs dark:bg-white/5">
          <div className="mb-1 font-semibold">{text.formulaHelp}</div>
          <ul className="list-inside list-disc space-y-0.5 opacity-80">
            {help.map((line) => (
              <li key={line} dir="ltr" className="text-left">
                {line}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-4">
        {metrics.map((m) => {
          const label = KEY_LABELS[m.key]?.[lang === "en" ? "en" : "fa"] || m.title || m.key;
          return (
            <div key={m.key} className="rounded-xl border border-[var(--border)] p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-semibold">{label}</div>
                  <div className="text-[10px] opacity-60" dir="ltr">
                    {m.key}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => previewOne(m)}
                >
                  <Play size={14} />
                  {text.preview}
                </button>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.apiSlug}</label>
                  <select
                    className="input-field"
                    value={m.apiSlug || ""}
                    onChange={(e) => update(m.key, { apiSlug: e.target.value || null })}
                  >
                    <option value="">{text.noApi}</option>
                    {apis.map((a) => (
                      <option key={a.slug} value={a.slug}>
                        {a.name} ({a.slug})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.jsonPath}</label>
                  <input
                    className="input-field"
                    dir="ltr"
                    placeholder="physical_servers"
                    value={m.path || ""}
                    onChange={(e) => update(m.key, { path: e.target.value })}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.formula}</label>
                  <input
                    className="input-field"
                    dir="ltr"
                    placeholder="value | count(list) | used/total*100"
                    value={m.formula || ""}
                    onChange={(e) => update(m.key, { formula: e.target.value })}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.unit}</label>
                  <input
                    className="input-field"
                    dir="ltr"
                    value={m.unit || ""}
                    onChange={(e) => update(m.key, { unit: e.target.value })}
                  />
                </div>
              </div>
              {previews[m.key] && (
                <p className="mt-2 text-xs text-[var(--brand)]" dir="ltr">
                  {text.preview}: {previews[m.key]}
                </p>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button className="btn-primary" type="submit" disabled={busy}>
          <Save size={16} />
          {text.saveMetrics}
        </button>
        {msg && <span className="text-sm text-[var(--ink-muted)]">{msg}</span>}
      </div>
    </form>
  );
}

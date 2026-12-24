"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Trash2, Save, Play } from "lucide-react";
import type { DashboardWidget } from "@prisma/client";
import { useAdminText } from "./useAdminText";

type WidgetForm = {
  title: string;
  type: string;
  configText: string;
  apiSlug: string;
  path: string;
  formula: string;
  unit: string;
  label: string;
  sortOrder: number;
  isVisible: boolean;
  roles: string;
};

type ApiOpt = { slug: string; name: string };

const empty: WidgetForm = {
  title: "",
  type: "api",
  configText: "{}",
  apiSlug: "",
  path: "",
  formula: "value",
  unit: "",
  label: "",
  sortOrder: 0,
  isVisible: true,
  roles: "all",
};

function buildConfig(form: WidgetForm) {
  let extra: Record<string, unknown> = {};
  try {
    extra = JSON.parse(form.configText || "{}");
  } catch {
    throw new Error("INVALID_CONFIG");
  }
  return {
    ...extra,
    path: form.path || undefined,
    formula: form.formula || "value",
    unit: form.unit || undefined,
    label: form.label || undefined,
  };
}

export function WidgetsManager({ initial }: { initial: DashboardWidget[] }) {
  const router = useRouter();
  const [widgets, setWidgets] = useState(initial);
  const [apis, setApis] = useState<ApiOpt[]>([]);
  const [form, setForm] = useState<WidgetForm>(empty);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [preview, setPreview] = useState("");
  const text = useAdminText();

  useEffect(() => {
    fetch("/api/admin/apis")
      .then((r) => r.json())
      .then((data) => {
        const list = (data.apis || data || []) as Array<{ slug: string; name: string; isActive?: boolean }>;
        setApis(
          (Array.isArray(list) ? list : [])
            .filter((a) => a && a.slug && a.isActive !== false)
            .map((a) => ({ slug: a.slug, name: a.name || a.slug }))
        );
      })
      .catch(() => setApis([]));
  }, []);

  function startEdit(w: DashboardWidget) {
    setEditingId(w.id);
    let cfg: Record<string, unknown> = {};
    try {
      cfg = JSON.parse(w.configJson || "{}");
    } catch {
      cfg = {};
    }
    const { path, formula, unit, label, ...rest } = cfg as Record<string, string>;
    setForm({
      title: w.title,
      type: w.type,
      configText: JSON.stringify(rest, null, 2),
      apiSlug: w.apiSlug || "",
      path: path || "",
      formula: formula || "value",
      unit: unit || "",
      label: label || "",
      sortOrder: w.sortOrder,
      isVisible: w.isVisible,
      roles: w.roles,
    });
    setPreview("");
  }

  function reset() {
    setEditingId(null);
    setForm(empty);
    setPreview("");
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const config = buildConfig(form);
      const payload = {
        title: form.title,
        type: form.type,
        config,
        apiSlug: form.apiSlug || null,
        sortOrder: form.sortOrder,
        isVisible: form.isVisible,
        roles: form.roles,
      };
      const res = await fetch(
        editingId ? `/api/admin/widgets/${editingId}` : "/api/admin/widgets",
        {
          method: editingId ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      if (editingId) {
        setWidgets((prev) =>
          prev.map((w) => (w.id === editingId ? data.widget : w))
        );
      } else {
        setWidgets((prev) =>
          [...prev, data.widget].sort((a, b) => a.sortOrder - b.sortOrder)
        );
      }
      reset();
      setMsg(text.saved);
      router.refresh();
    } catch (err) {
      setMsg(
        err instanceof Error
          ? err.message === "INVALID_CONFIG"
            ? text.invalidConfig
            : err.message
          : text.error
      );
    } finally {
      setBusy(false);
    }
  }

  async function onPreview() {
    if (!form.apiSlug) {
      setPreview(text.needApi);
      return;
    }
    const res = await fetch("/api/admin/widgets/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        apiSlug: form.apiSlug,
        path: form.path,
        formula: form.formula,
        unit: form.unit,
      }),
    });
    const data = await res.json();
    setPreview(data.ok ? String(data.display) : data.error || text.error);
  }

  async function onDelete(id: string) {
    if (!confirm(text.confirmDeleteWidget)) return;
    const res = await fetch(`/api/admin/widgets/${id}`, { method: "DELETE" });
    if (res.ok) {
      setWidgets((prev) => prev.filter((w) => w.id !== id));
      if (editingId === id) reset();
      router.refresh();
    }
  }

  return (
    <div className="space-y-6">
      <form onSubmit={onSubmit} className="glass space-y-4 rounded-2xl p-5">
        <h2 className="text-lg font-semibold">
          {editingId ? text.editWidget : text.addWidget}
        </h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.title}</label>
            <input
              className="input-field"
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              required
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.type}</label>
            <select
              className="input-field"
              value={form.type}
              onChange={(e) => setForm({ ...form, type: e.target.value })}
            >
              <option value="stat">{text.typeStat}</option>
              <option value="list">{text.typeList}</option>
              <option value="chart">{text.typeChart}</option>
              <option value="api">{text.typeApi}</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.apiSlug}</label>
            <select
              className="input-field"
              value={form.apiSlug}
              onChange={(e) => setForm({ ...form, apiSlug: e.target.value })}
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
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.order}</label>
            <input
              className="input-field"
              type="number"
              value={form.sortOrder}
              onChange={(e) =>
                setForm({ ...form, sortOrder: Number(e.target.value) })
              }
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.jsonPath}</label>
            <input
              className="input-field"
              dir="ltr"
              placeholder="data.items"
              value={form.path}
              onChange={(e) => setForm({ ...form, path: e.target.value })}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.formula}</label>
            <input
              className="input-field"
              dir="ltr"
              placeholder="value | count(list) | used/total*100"
              value={form.formula}
              onChange={(e) => setForm({ ...form, formula: e.target.value })}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.unit}</label>
            <input
              className="input-field"
              dir="ltr"
              value={form.unit}
              onChange={(e) => setForm({ ...form, unit: e.target.value })}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.label || "Label"}</label>
            <input
              className="input-field"
              value={form.label}
              onChange={(e) => setForm({ ...form, label: e.target.value })}
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">
              {text.config}
            </label>
            <textarea
              className="input-field min-h-[80px] font-mono text-xs"
              dir="ltr"
              value={form.configText}
              onChange={(e) => setForm({ ...form, configText: e.target.value })}
            />
          </div>
        </div>
        <div className="flex flex-wrap gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.isVisible}
              onChange={(e) => setForm({ ...form, isVisible: e.target.checked })}
            />
            {text.show}
          </label>
          <select
            className="input-field w-auto"
            value={form.roles}
            onChange={(e) => setForm({ ...form, roles: e.target.value })}
          >
            <option value="all">{text.roleAll}</option>
            <option value="admin">{text.roleAdmin}</option>
            <option value="user">{text.roleUser}</option>
          </select>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" type="submit" disabled={busy}>
            {editingId ? <Save size={16} /> : <Plus size={16} />}
            {editingId ? text.save : text.add}
          </button>
          <button className="btn-ghost" type="button" onClick={onPreview}>
            <Play size={16} />
            {text.preview}
          </button>
          {editingId && (
            <button className="btn-ghost" type="button" onClick={reset}>
              {text.cancel}
            </button>
          )}
          {(msg || preview) && (
            <span className="text-sm text-[var(--ink-muted)]" dir="ltr">
              {preview || msg}
            </span>
          )}
        </div>
      </form>

      <div className="glass rounded-2xl p-5">
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.title}</th>
                <th>{text.type}</th>
                <th>{text.apiSlug}</th>
                <th>{text.order}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {widgets.map((w) => (
                <tr key={w.id}>
                  <td>
                    <button
                      type="button"
                      className="text-[var(--brand)] hover:underline"
                      onClick={() => startEdit(w)}
                    >
                      {w.title}
                    </button>
                  </td>
                  <td>{w.type}</td>
                  <td dir="ltr">{w.apiSlug || "—"}</td>
                  <td>{w.sortOrder}</td>
                  <td>
                    <button
                      className="btn-danger"
                      type="button"
                      onClick={() => onDelete(w.id)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
              {!widgets.length && (
                <tr>
                  <td colSpan={5} className="text-center text-[var(--ink-muted)]">
                    {text.noWidgets}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

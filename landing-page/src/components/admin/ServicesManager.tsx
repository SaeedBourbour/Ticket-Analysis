"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Trash2, Save } from "lucide-react";
import type { PortalService } from "@prisma/client";
import { useAdminText } from "./useAdminText";

type ServiceForm = {
  code: string;
  title: string;
  categoryKey: string;
  description: string;
  url: string;
  authMode: "app_login" | "portal_sso";
  icon: string;
  color: string;
  sortOrder: number;
  isVisible: boolean;
};

const empty: ServiceForm = {
  code: "",
  title: "",
  categoryKey: "cat_ticketing",
  description: "",
  url: "#",
  authMode: "app_login",
  icon: "/icons/svc-sdm.png",
  color: "blue",
  sortOrder: 0,
  isVisible: true,
};

export function ServicesManager({ initial }: { initial: PortalService[] }) {
  const router = useRouter();
  const text = useAdminText();
  const [items, setItems] = useState(initial);
  const [form, setForm] = useState<ServiceForm>(empty);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  function startEdit(item: PortalService) {
    setEditingId(item.id);
    setForm({
      code: item.code,
      title: item.title,
      categoryKey: item.categoryKey,
      description: item.description || "",
      url: item.url,
      authMode:
        (item as PortalService & { authMode?: string }).authMode === "portal_sso"
          ? "portal_sso"
          : "app_login",
      icon: item.icon,
      color: item.color,
      sortOrder: item.sortOrder,
      isVisible: item.isVisible,
    });
  }

  function reset() {
    setEditingId(null);
    setForm(empty);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const res = await fetch(
        editingId ? `/api/admin/services/${editingId}` : "/api/admin/services",
        {
          method: editingId ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(form),
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      if (editingId) {
        setItems((prev) => prev.map((s) => (s.id === editingId ? data.service : s)));
      } else {
        setItems((prev) => [...prev, data.service].sort((a, b) => a.sortOrder - b.sortOrder));
      }
      reset();
      setMsg(text.saved);
      router.refresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(id: string) {
    if (!confirm(text.confirmDeleteService)) return;
    const res = await fetch(`/api/admin/services/${id}`, { method: "DELETE" });
    if (res.ok) {
      setItems((prev) => prev.filter((s) => s.id !== id));
      if (editingId === id) reset();
      router.refresh();
    }
  }

  return (
    <div className="space-y-6">
      <form onSubmit={onSubmit} className="glass space-y-4 rounded-2xl p-5">
        <h2 className="text-lg font-semibold">
          {editingId ? text.editService : text.addService}
        </h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.code}</label>
            <input className="input-field" dir="ltr" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} required />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.title}</label>
            <input className="input-field" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.category}</label>
            <select className="input-field" value={form.categoryKey} onChange={(e) => setForm({ ...form, categoryKey: e.target.value })}>
              <option value="cat_ticketing">Ticketing</option>
              <option value="cat_allocation">Allocation</option>
              <option value="cat_monitoring">Monitoring</option>
              <option value="cat_catalog">Catalog</option>
              <option value="cat_analytics">Analytics</option>
              <option value="cat_facilities">Facilities</option>
              <option value="cat_tracking">Tracking</option>
              <option value="cat_workflow">Workflow</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.order}</label>
            <input className="input-field" type="number" value={form.sortOrder} onChange={(e) => setForm({ ...form, sortOrder: Number(e.target.value) })} />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.path}</label>
            <input
              className="input-field"
              dir="ltr"
              placeholder="/app/services  or  /reports"
              value={form.url}
              onChange={(e) => setForm({ ...form, url: e.target.value })}
            />
            <p className="mt-1 text-[11px] leading-relaxed text-[var(--ink-muted)]" dir="ltr">
              MCatalog = <code>/app/services/</code> (IIS → :8081) · Power BI = <code>/reports</code> ·
              never use https://ics-reports.mci.ir/... for these two
            </p>
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.authMode}</label>
            <select
              className="input-field"
              value={form.authMode}
              onChange={(e) =>
                setForm({
                  ...form,
                  authMode: e.target.value === "portal_sso" ? "portal_sso" : "app_login",
                })
              }
            >
              <option value="app_login">{text.authModeAppLogin}</option>
              <option value="portal_sso">{text.authModePortalSso}</option>
            </select>
            <p className="mt-1 text-[11px] leading-relaxed text-[var(--ink-muted)]">
              {text.authModeHint}
            </p>
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.icon}</label>
            <input className="input-field" dir="ltr" value={form.icon} onChange={(e) => setForm({ ...form, icon: e.target.value })} />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.description}</label>
            <input className="input-field" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.isVisible} onChange={(e) => setForm({ ...form, isVisible: e.target.checked })} />
          {text.visible}
        </label>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" type="submit" disabled={busy}>
            {editingId ? <Save size={16} /> : <Plus size={16} />}
            {editingId ? text.save : text.add}
          </button>
          {editingId && (
            <button className="btn-ghost" type="button" onClick={reset}>
              {text.cancel}
            </button>
          )}
          {msg && <span className="text-sm text-[var(--ink-muted)]">{msg}</span>}
        </div>
      </form>

      <div className="glass rounded-2xl p-5">
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.code}</th>
                <th>{text.title}</th>
                <th>{text.path}</th>
                <th>{text.order}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td dir="ltr">{item.code}</td>
                  <td>
                    <button type="button" className="text-[var(--brand)] hover:underline" onClick={() => startEdit(item)}>
                      {item.title}
                    </button>
                  </td>
                  <td dir="ltr" className="max-w-[180px] truncate text-xs">{item.url}</td>
                  <td>{item.sortOrder}</td>
                  <td>
                    <button className="btn-danger" type="button" onClick={() => onDelete(item.id)}>
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
              {!items.length && (
                <tr>
                  <td colSpan={5} className="text-center text-[var(--ink-muted)]">
                    {text.noServices}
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

"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Trash2, Save } from "lucide-react";
import { ICON_OPTIONS } from "@/lib/icons";
import type { PortalTile } from "@prisma/client";
import { useAdminText } from "./useAdminText";

type TileForm = {
  id?: string;
  title: string;
  description: string;
  href: string;
  icon: string;
  color: string;
  sortOrder: number;
  isVisible: boolean;
  openInNew: boolean;
  roles: string;
};

const empty: TileForm = {
  title: "",
  description: "",
  href: "",
  icon: "LayoutGrid",
  color: "#14b8a6",
  sortOrder: 0,
  isVisible: true,
  openInNew: false,
  roles: "all",
};

export function TilesManager({ initial }: { initial: PortalTile[] }) {
  const router = useRouter();
  const [tiles, setTiles] = useState(initial);
  const [form, setForm] = useState<TileForm>(empty);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const text = useAdminText();

  function startEdit(tile: PortalTile) {
    setEditingId(tile.id);
    setForm({
      id: tile.id,
      title: tile.title,
      description: tile.description || "",
      href: tile.href,
      icon: tile.icon,
      color: tile.color,
      sortOrder: tile.sortOrder,
      isVisible: tile.isVisible,
      openInNew: tile.openInNew,
      roles: tile.roles,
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
      const payload = { ...form };
      const res = await fetch(
        editingId ? `/api/admin/tiles/${editingId}` : "/api/admin/tiles",
        {
          method: editingId ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      if (editingId) {
        setTiles((prev) => prev.map((t) => (t.id === editingId ? data.tile : t)));
      } else {
        setTiles((prev) => [...prev, data.tile].sort((a, b) => a.sortOrder - b.sortOrder));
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
    if (!confirm(text.confirmDeleteTile)) return;
    setBusy(true);
    try {
      const res = await fetch(`/api/admin/tiles/${id}`, { method: "DELETE" });
      if (!res.ok) throw new Error(text.deleteFailed);
      setTiles((prev) => prev.filter((t) => t.id !== id));
      if (editingId === id) reset();
      router.refresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <form onSubmit={onSubmit} className="glass space-y-4 rounded-2xl p-5">
        <h2 className="text-lg font-semibold">
          {editingId ? text.editTile : text.addTile}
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
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.path}</label>
            <input
              className="input-field"
              dir="ltr"
              value={form.href}
              onChange={(e) => setForm({ ...form, href: e.target.value })}
              placeholder="/path or https://..."
              required
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.description}</label>
            <input
              className="input-field"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.icon}</label>
            <select
              className="input-field"
              value={form.icon}
              onChange={(e) => setForm({ ...form, icon: e.target.value })}
            >
              {ICON_OPTIONS.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.color}</label>
            <input
              className="input-field"
              type="color"
              value={form.color}
              onChange={(e) => setForm({ ...form, color: e.target.value })}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.order}</label>
            <input
              className="input-field"
              type="number"
              value={form.sortOrder}
              onChange={(e) => setForm({ ...form, sortOrder: Number(e.target.value) })}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.roles}</label>
            <select
              className="input-field"
              value={form.roles}
              onChange={(e) => setForm({ ...form, roles: e.target.value })}
            >
              <option value="all">{text.roleAll}</option>
              <option value="admin">{text.roleAdmin}</option>
              <option value="user">{text.roleUser}</option>
            </select>
          </div>
        </div>
        <div className="flex flex-wrap gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.isVisible}
              onChange={(e) => setForm({ ...form, isVisible: e.target.checked })}
            />
            {text.visible}
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.openInNew}
              onChange={(e) => setForm({ ...form, openInNew: e.target.checked })}
            />
            {text.openNew}
          </label>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" type="submit" disabled={busy}>
            {editingId ? <Save size={16} /> : <Plus size={16} />}
            {editingId ? text.saveChanges : text.add}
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
        <h2 className="mb-4 text-lg font-semibold">{text.currentTiles}</h2>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.title}</th>
                <th>{text.path}</th>
                <th>{text.icon}</th>
                <th>{text.order}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {tiles.map((t) => (
                <tr key={t.id}>
                  <td>
                    <button
                      type="button"
                      className="text-[var(--brand)] hover:underline"
                      onClick={() => startEdit(t)}
                    >
                      {t.title}
                    </button>
                    {!t.isVisible && (
                      <span className="mr-2 text-xs text-[var(--ink-muted)]">{text.hidden}</span>
                    )}
                  </td>
                  <td dir="ltr" className="max-w-[180px] truncate text-xs">
                    {t.href}
                  </td>
                  <td>{t.icon}</td>
                  <td>{t.sortOrder}</td>
                  <td>
                    <button
                      className="btn-danger"
                      type="button"
                      onClick={() => onDelete(t.id)}
                      disabled={busy}
                    >
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
              {!tiles.length && (
                <tr>
                  <td colSpan={5} className="text-center text-[var(--ink-muted)]">
                    {text.noTiles}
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

"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { Plus, Trash2, Search } from "lucide-react";
import { useAdminText } from "./useAdminText";

type CatalogItem = { key: string; label: string; type: string };
type Grant = {
  id: string;
  resourceType: string;
  resourceKey: string;
  principalType: string;
  principal: string;
  allow: boolean;
};

export function AccessManager() {
  const text = useAdminText();
  const [grants, setGrants] = useState<Grant[]>([]);
  const [catalog, setCatalog] = useState<Record<string, CatalogItem[]>>({});
  const [resourceType, setResourceType] = useState("service");
  const [resourceKey, setResourceKey] = useState("");
  const [principalType, setPrincipalType] = useState("user");
  const [principal, setPrincipal] = useState("");
  const [query, setQuery] = useState("");
  const [suggestions, setSuggestions] = useState<{ label: string; value: string }[]>([]);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    const res = await fetch("/api/admin/access");
    const data = await res.json();
    setGrants(data.grants || []);
    setCatalog(data.catalog || {});
  }

  useEffect(() => {
    load().catch(() => setMsg(text.error));
  }, [text.error]);

  const options = useMemo(() => {
    const map: Record<string, CatalogItem[]> = {
      service: catalog.services || [],
      tile: catalog.tiles || [],
      api: catalog.apis || [],
      widget: catalog.widgets || [],
      nav: catalog.nav || [],
    };
    return map[resourceType] || [];
  }, [catalog, resourceType]);

  useEffect(() => {
    if (!resourceKey && options[0]) setResourceKey(options[0].key);
  }, [options, resourceKey]);

  useEffect(() => {
    if (principalType === "everyone") {
      setSuggestions([]);
      return;
    }
    const timer = setTimeout(async () => {
      if (!query.trim()) {
        setSuggestions([]);
        return;
      }
      const endpoint =
        principalType === "group"
          ? `/api/admin/directory/groups?q=${encodeURIComponent(query)}`
          : `/api/admin/directory/users?q=${encodeURIComponent(query)}`;
      const res = await fetch(endpoint);
      const data = await res.json();
      if (principalType === "group") {
        setSuggestions(
          (data.groups || []).map((g: { name: string; dn: string }) => ({
            label: `${g.name} (${g.dn})`,
            value: g.name,
          }))
        );
      } else {
        setSuggestions(
          (data.users || []).map((u: { username: string; displayName: string }) => ({
            label: `${u.displayName} (@${u.username})`,
            value: u.username,
          }))
        );
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [query, principalType]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const payload = {
        resourceType,
        resourceKey,
        principalType,
        principal: principalType === "everyone" ? "*" : principal,
      };
      const res = await fetch("/api/admin/access", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      setGrants((prev) => {
        const others = prev.filter((g) => g.id !== data.grant.id);
        return [...others, data.grant];
      });
      setPrincipal("");
      setQuery("");
      setMsg(text.saved);
      await load();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : text.error);
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(id: string) {
    if (!confirm(text.confirmDeleteGrant)) return;
    const res = await fetch(`/api/admin/access/${id}`, { method: "DELETE" });
    if (res.ok) setGrants((prev) => prev.filter((g) => g.id !== id));
  }

  return (
    <div className="space-y-6">
      <form onSubmit={onSubmit} className="glass space-y-4 rounded-2xl p-5">
        <h2 className="text-lg font-semibold">{text.accessFormTitle}</h2>
        <p className="text-sm text-[var(--ink-muted)]">{text.accessFormHint}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.resourceType}</label>
            <select
              className="input-field"
              value={resourceType}
              onChange={(e) => {
                setResourceType(e.target.value);
                setResourceKey("");
              }}
            >
              <option value="service">{text.resourceService}</option>
              <option value="tile">{text.resourceTile}</option>
              <option value="api">{text.resourceApi}</option>
              <option value="widget">{text.resourceWidget}</option>
              <option value="nav">{text.resourceNav}</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.resource}</label>
            <select
              className="input-field"
              value={resourceKey}
              onChange={(e) => setResourceKey(e.target.value)}
              required
            >
              {options.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label} ({item.key})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.principalType}</label>
            <select
              className="input-field"
              value={principalType}
              onChange={(e) => {
                setPrincipalType(e.target.value);
                setPrincipal("");
                setQuery("");
              }}
            >
              <option value="user">{text.principalUser}</option>
              <option value="group">{text.principalGroup}</option>
              <option value="everyone">{text.principalEveryone}</option>
            </select>
          </div>
          {principalType !== "everyone" && (
            <div>
              <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.principal}</label>
              <div className="relative">
                <input
                  className="input-field"
                  dir="ltr"
                  value={principal || query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    setPrincipal(e.target.value);
                  }}
                  placeholder={text.searchDirectory}
                  required
                />
                <Search size={14} className="pointer-events-none absolute left-3 top-3.5 opacity-50" />
              </div>
              {!!suggestions.length && (
                <div className="mt-2 max-h-40 overflow-auto rounded-xl border border-[var(--border)] bg-[var(--surface)]">
                  {suggestions.map((item) => (
                    <button
                      key={item.value}
                      type="button"
                      className="block w-full px-3 py-2 text-left text-xs hover:bg-[var(--brand-soft)]"
                      onClick={() => {
                        setPrincipal(item.value);
                        setQuery(item.value);
                        setSuggestions([]);
                      }}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" type="submit" disabled={busy}>
            <Plus size={16} />
            {text.addGrant}
          </button>
          {msg && <span className="text-sm text-[var(--ink-muted)]">{msg}</span>}
        </div>
      </form>

      <div className="glass rounded-2xl p-5">
        <h2 className="mb-4 text-lg font-semibold">{text.currentGrants}</h2>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.resourceType}</th>
                <th>{text.resource}</th>
                <th>{text.principalType}</th>
                <th>{text.principal}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {grants.map((grant) => (
                <tr key={grant.id}>
                  <td>{grant.resourceType}</td>
                  <td dir="ltr">{grant.resourceKey}</td>
                  <td>{grant.principalType}</td>
                  <td dir="ltr">{grant.principal}</td>
                  <td>
                    <button className="btn-danger" type="button" onClick={() => onDelete(grant.id)}>
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
              {!grants.length && (
                <tr>
                  <td colSpan={5} className="text-center text-[var(--ink-muted)]">
                    {text.noGrants}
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

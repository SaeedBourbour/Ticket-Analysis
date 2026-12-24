"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Trash2, Save, Play } from "lucide-react";
import type { ApiEndpoint } from "@prisma/client";
import { useAdminText } from "./useAdminText";

type ApiForm = {
  name: string;
  slug: string;
  baseUrl: string;
  method: string;
  authType: string;
  description: string;
  isActive: boolean;
  timeoutMs: number;
  headersText: string;
  authToken: string;
  authUsername: string;
  authPassword: string;
  apiKey: string;
  apiKeyHeader: string;
};

const empty: ApiForm = {
  name: "",
  slug: "",
  baseUrl: "",
  method: "GET",
  authType: "none",
  description: "",
  isActive: true,
  timeoutMs: 15000,
  headersText: "{}",
  authToken: "",
  authUsername: "",
  authPassword: "",
  apiKey: "",
  apiKeyHeader: "X-API-Key",
};

function toForm(api: ApiEndpoint): ApiForm {
  let headers = "{}";
  try {
    headers = JSON.stringify(JSON.parse(api.headersJson || "{}"), null, 2);
  } catch {
    headers = api.headersJson || "{}";
  }
  let auth: Record<string, string> = {};
  try {
    auth = JSON.parse(api.authConfig || "{}");
  } catch {
    auth = {};
  }
  return {
    name: api.name,
    slug: api.slug,
    baseUrl: api.baseUrl,
    method: api.method,
    authType: api.authType,
    description: api.description || "",
    isActive: api.isActive,
    timeoutMs: api.timeoutMs,
    headersText: headers,
    authToken: auth.token || "",
    authUsername: auth.username || "",
    authPassword: auth.password || "",
    apiKey: auth.apiKey || "",
    apiKeyHeader: auth.headerName || "X-API-Key",
  };
}

function buildPayload(form: ApiForm) {
  let headers = {};
  try {
    headers = JSON.parse(form.headersText || "{}");
  } catch {
    throw new Error("INVALID_HEADERS");
  }
  const authConfig: Record<string, string> = {};
  if (form.authType === "bearer") authConfig.token = form.authToken;
  if (form.authType === "basic") {
    authConfig.username = form.authUsername;
    authConfig.password = form.authPassword;
  }
  if (form.authType === "apiKey") {
    authConfig.apiKey = form.apiKey;
    authConfig.headerName = form.apiKeyHeader;
  }
  return {
    name: form.name,
    slug: form.slug,
    baseUrl: form.baseUrl,
    method: form.method,
    authType: form.authType,
    description: form.description,
    isActive: form.isActive,
    timeoutMs: form.timeoutMs,
    headers,
    authConfig,
  };
}

export function ApisManager({ initial }: { initial: ApiEndpoint[] }) {
  const router = useRouter();
  const [apis, setApis] = useState(initial);
  const [form, setForm] = useState<ApiForm>(empty);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [testResult, setTestResult] = useState("");
  const text = useAdminText();

  function reset() {
    setEditingId(null);
    setForm(empty);
    setTestResult("");
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg("");
    try {
      const payload = buildPayload(form);
      const res = await fetch(
        editingId ? `/api/admin/apis/${editingId}` : "/api/admin/apis",
        {
          method: editingId ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || text.error);
      if (editingId) {
        setApis((prev) => prev.map((a) => (a.id === editingId ? data.api : a)));
      } else {
        setApis((prev) => [...prev, data.api]);
      }
      reset();
      setMsg(text.saved);
      router.refresh();
    } catch (err) {
      setMsg(
        err instanceof Error
          ? err.message === "INVALID_HEADERS"
            ? text.invalidHeaders
            : err.message
          : text.error
      );
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(id: string) {
    if (!confirm(text.confirmDeleteApi)) return;
    const res = await fetch(`/api/admin/apis/${id}`, { method: "DELETE" });
    if (res.ok) {
      setApis((prev) => prev.filter((a) => a.id !== id));
      if (editingId === id) reset();
      router.refresh();
    }
  }

  async function testCall(slug: string) {
    setTestResult(text.testing);
    const res = await fetch(`/api/proxy/${slug}`);
    const data = await res.json();
    setTestResult(JSON.stringify(data, null, 2));
  }

  return (
    <div className="space-y-6">
      <form onSubmit={onSubmit} className="glass space-y-4 rounded-2xl p-5">
        <h2 className="text-lg font-semibold">
          {editingId ? text.editApi : text.addApi}
        </h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">{text.name}</label>
            <input
              className="input-field"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              required
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">Slug</label>
            <input
              className="input-field"
              dir="ltr"
              value={form.slug}
              onChange={(e) => setForm({ ...form, slug: e.target.value })}
              placeholder="hr-status"
              required
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">Base URL</label>
            <input
              className="input-field"
              dir="ltr"
              value={form.baseUrl}
              onChange={(e) => setForm({ ...form, baseUrl: e.target.value })}
              placeholder="https://api.example.com/v1/status"
              required
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">Method</label>
            <select
              className="input-field"
              value={form.method}
              onChange={(e) => setForm({ ...form, method: e.target.value })}
            >
              {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">Auth</label>
            <select
              className="input-field"
              value={form.authType}
              onChange={(e) => setForm({ ...form, authType: e.target.value })}
            >
              <option value="none">None</option>
              <option value="bearer">Bearer Token</option>
              <option value="basic">Basic</option>
              <option value="apiKey">API Key</option>
            </select>
          </div>
          {form.authType === "bearer" && (
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs text-[var(--ink-muted)]">Token</label>
              <input
                className="input-field"
                dir="ltr"
                value={form.authToken}
                onChange={(e) => setForm({ ...form, authToken: e.target.value })}
              />
            </div>
          )}
          {form.authType === "basic" && (
            <>
              <div>
                <label className="mb-1 block text-xs text-[var(--ink-muted)]">Username</label>
                <input
                  className="input-field"
                  dir="ltr"
                  value={form.authUsername}
                  onChange={(e) => setForm({ ...form, authUsername: e.target.value })}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--ink-muted)]">Password</label>
                <input
                  className="input-field"
                  dir="ltr"
                  type="password"
                  value={form.authPassword}
                  onChange={(e) => setForm({ ...form, authPassword: e.target.value })}
                />
              </div>
            </>
          )}
          {form.authType === "apiKey" && (
            <>
              <div>
                <label className="mb-1 block text-xs text-[var(--ink-muted)]">Header</label>
                <input
                  className="input-field"
                  dir="ltr"
                  value={form.apiKeyHeader}
                  onChange={(e) => setForm({ ...form, apiKeyHeader: e.target.value })}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--ink-muted)]">API Key</label>
                <input
                  className="input-field"
                  dir="ltr"
                  value={form.apiKey}
                  onChange={(e) => setForm({ ...form, apiKey: e.target.value })}
                />
              </div>
            </>
          )}
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-[var(--ink-muted)]">
              {text.headers}
            </label>
            <textarea
              className="input-field min-h-[80px] font-mono text-xs"
              dir="ltr"
              value={form.headersText}
              onChange={(e) => setForm({ ...form, headersText: e.target.value })}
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
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={form.isActive}
            onChange={(e) => setForm({ ...form, isActive: e.target.checked })}
          />
          {text.active}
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
        <h2 className="mb-4 text-lg font-semibold">{text.definedApis}</h2>
        <p className="mb-4 text-xs text-[var(--ink-muted)]">
          {text.proxyHint} <code dir="ltr">/api/proxy/&#123;slug&#125;</code>
        </p>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.name}</th>
                <th>Slug</th>
                <th>Method</th>
                <th>{text.status}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {apis.map((a) => (
                <tr key={a.id}>
                  <td>
                    <button
                      type="button"
                      className="text-[var(--brand)] hover:underline"
                      onClick={() => {
                        setEditingId(a.id);
                        setForm(toForm(a));
                      }}
                    >
                      {a.name}
                    </button>
                  </td>
                  <td dir="ltr">{a.slug}</td>
                  <td dir="ltr">{a.method}</td>
                  <td>{a.isActive ? text.active : text.inactive}</td>
                  <td className="whitespace-nowrap">
                    <button
                      className="btn-ghost ml-1"
                      type="button"
                      onClick={() => testCall(a.slug)}
                      title={text.test}
                    >
                      <Play size={14} />
                    </button>
                    <button
                      className="btn-danger"
                      type="button"
                      onClick={() => onDelete(a.id)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </td>
                </tr>
              ))}
              {!apis.length && (
                <tr>
                  <td colSpan={5} className="text-center text-[var(--ink-muted)]">
                    {text.noApis}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {testResult && (
          <pre
            className="mt-4 max-h-64 overflow-auto rounded-xl bg-black/30 p-3 text-xs"
            dir="ltr"
          >
            {testResult}
          </pre>
        )}
      </div>
    </div>
  );
}

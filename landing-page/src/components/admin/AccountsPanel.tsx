"use client";

import { FormEvent, useEffect, useState } from "react";
import { useAdminText } from "./useAdminText";

type Account = {
  username: string;
  displayName: string | null;
  email: string | null;
  authSource: string;
  hasPassword: boolean;
  isAdmin: boolean;
  isActive: boolean;
  disabledReason: string | null;
  failedLogins: number;
  lockedUntil: string | null;
  lastLoginAt: string | null;
  sessions: number;
};

export function AccountsPanel() {
  const t = useAdminText();
  const [users, setUsers] = useState<Account[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [form, setForm] = useState({
    username: "",
    password: "",
    displayName: "",
    email: "",
    isAdmin: false,
  });

  async function load() {
    const res = await fetch("/api/admin/accounts");
    if (!res.ok) return;
    const data = await res.json();
    setUsers(data.users || []);
  }

  useEffect(() => {
    load();
  }, []);

  async function postAction(body: Record<string, unknown>) {
    setBusy(true);
    setMessage("");
    try {
      const res = await fetch("/api/admin/accounts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setMessage(data.error || t.accountsError);
        return;
      }
      setMessage(t.accountsSaved);
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    await postAction({
      action: "create",
      username: form.username,
      password: form.password,
      displayName: form.displayName,
      email: form.email,
      isAdmin: form.isAdmin,
    });
    setForm({ username: "", password: "", displayName: "", email: "", isAdmin: false });
  }

  async function resetPassword(username: string) {
    const password = window.prompt(t.resetPasswordPrompt);
    if (!password) return;
    await postAction({ action: "reset_password", username, password });
  }

  function authLabel(source: string, hasPassword: boolean) {
    if (source === "local") return t.authLocal;
    if (source === "both" || (source === "ad" && hasPassword)) return t.authBoth;
    return t.authAd;
  }

  return (
    <section className="space-y-4 rounded-2xl border border-white/10 bg-white/5 p-4">
      <div>
        <h2 className="text-lg font-semibold">{t.accountsTitle}</h2>
        <p className="mb-1 text-sm text-white/70">{t.accountsHint}</p>
        <p className="text-xs text-white/50">{t.accountsLocalHint}</p>
      </div>

      <form onSubmit={onCreate} className="grid gap-3 rounded-xl border border-white/10 bg-black/20 p-3 md:grid-cols-2">
        <h3 className="md:col-span-2 text-sm font-semibold text-sky-200">{t.createLocalUser}</h3>
        <label className="text-xs">
          <span className="mb-1 block opacity-80">{t.username}</span>
          <input
            required
            dir="ltr"
            className="w-full rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-sm"
            value={form.username}
            onChange={(e) => setForm((f) => ({ ...f, username: e.target.value }))}
            autoComplete="off"
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block opacity-80">{t.password}</span>
          <input
            required
            type="password"
            dir="ltr"
            minLength={8}
            className="w-full rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-sm"
            value={form.password}
            onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))}
            autoComplete="new-password"
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block opacity-80">{t.displayName}</span>
          <input
            className="w-full rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-sm"
            value={form.displayName}
            onChange={(e) => setForm((f) => ({ ...f, displayName: e.target.value }))}
          />
        </label>
        <label className="text-xs">
          <span className="mb-1 block opacity-80">{t.email}</span>
          <input
            type="email"
            dir="ltr"
            className="w-full rounded-lg border border-white/15 bg-white/10 px-3 py-2 text-sm"
            value={form.email}
            onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))}
          />
        </label>
        <label className="flex items-center gap-2 text-sm md:col-span-2">
          <input
            type="checkbox"
            checked={form.isAdmin}
            onChange={(e) => setForm((f) => ({ ...f, isAdmin: e.target.checked }))}
          />
          {t.grantAdmin}
        </label>
        <div className="md:col-span-2">
          <button
            type="submit"
            disabled={busy}
            className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-bold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {t.createUserBtn}
          </button>
          {message ? <span className="ms-3 text-xs text-amber-200">{message}</span> : null}
        </div>
      </form>

      {users.length === 0 ? (
        <p className="text-sm text-white/60">{t.noAccounts}</p>
      ) : (
        <div className="overflow-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="text-xs text-white/60">
              <tr className="border-b border-white/10 text-start">
                <th className="py-2 pe-3 font-medium">{t.displayName}</th>
                <th className="py-2 pe-3 font-medium">{t.username}</th>
                <th className="py-2 pe-3 font-medium">{t.authSource}</th>
                <th className="py-2 pe-3 font-medium">{t.status}</th>
                <th className="py-2 pe-3 font-medium">{t.accountRole}</th>
                <th className="py-2 pe-3 font-medium">{t.sessions}</th>
                <th className="py-2 font-medium">{t.actions}</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.username} className="border-t border-white/10 align-middle">
                  <td className="py-2 pe-3">{user.displayName || "—"}</td>
                  <td className="py-2 pe-3 font-mono text-xs" dir="ltr">
                    {user.username}
                  </td>
                  <td className="py-2 pe-3 text-white/80">
                    {authLabel(user.authSource, user.hasPassword)}
                  </td>
                  <td className="py-2 pe-3">
                    {user.isActive ? t.accountActive : user.disabledReason || t.accountDisabled}
                  </td>
                  <td className="py-2 pe-3">{user.isAdmin ? t.accountRoleAdmin : t.accountRoleUser}</td>
                  <td className="py-2 pe-3">{user.sessions}</td>
                  <td className="py-2">
                    <div className="flex flex-wrap gap-2">
                      {user.isActive ? (
                        <button
                          type="button"
                          className="text-rose-300 hover:underline"
                          disabled={busy}
                          onClick={() =>
                            postAction({ action: "disable", username: user.username })
                          }
                        >
                          {t.disableAccount}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="text-sky-300 hover:underline"
                          disabled={busy}
                          onClick={() =>
                            postAction({ action: "enable", username: user.username })
                          }
                        >
                          {t.enableAccount}
                        </button>
                      )}
                      <button
                        type="button"
                        className="text-amber-200 hover:underline"
                        disabled={busy}
                        onClick={() => resetPassword(user.username)}
                      >
                        {t.resetPassword}
                      </button>
                      <button
                        type="button"
                        className="text-emerald-200 hover:underline"
                        disabled={busy}
                        onClick={() =>
                          postAction({
                            action: "set_admin",
                            username: user.username,
                            isAdmin: !user.isAdmin,
                          })
                        }
                      >
                        {user.isAdmin ? t.revokeAdmin : t.grantAdmin}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

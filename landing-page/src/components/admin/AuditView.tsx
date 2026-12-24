"use client";

import { useLanguage } from "@/components/LanguageProvider";
import { useAdminText } from "./useAdminText";

type LogRow = {
  id: string;
  createdAt: string;
  username: string;
  action: string;
  ipAddress: string | null;
  success: boolean;
  detail: string | null;
};

export function AuditView({ logs }: { logs: LogRow[] }) {
  const text = useAdminText();
  const { lang } = useLanguage();
  const locale = lang === "fa" ? "fa-IR" : "en-US";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">{text.auditTitle}</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">{text.auditSubtitle}</p>
      </div>
      <div className="glass rounded-2xl p-5">
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.time}</th>
                <th>{text.user}</th>
                <th>{text.action}</th>
                <th>{text.ip}</th>
                <th>{text.result}</th>
                <th>{text.detail}</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => (
                <tr key={log.id}>
                  <td dir="ltr" className="whitespace-nowrap text-xs">
                    {new Date(log.createdAt).toLocaleString(locale)}
                  </td>
                  <td dir="ltr">{log.username}</td>
                  <td>{log.action}</td>
                  <td dir="ltr" className="text-xs">
                    {log.ipAddress || "—"}
                  </td>
                  <td>
                    <span className={log.success ? "text-[var(--ok)]" : "text-[var(--danger)]"}>
                      {log.success ? text.success : text.failed}
                    </span>
                  </td>
                  <td className="max-w-xs truncate text-[var(--ink-muted)]">{log.detail}</td>
                </tr>
              ))}
              {!logs.length && (
                <tr>
                  <td colSpan={6} className="text-center text-[var(--ink-muted)]">
                    {text.noLogs}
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

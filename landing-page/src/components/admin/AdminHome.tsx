"use client";

import { Boxes, Link2, ScrollText, Users } from "lucide-react";
import { useLanguage } from "@/components/LanguageProvider";
import { useAdminText } from "./useAdminText";

type LogRow = {
  id: string;
  createdAt: string;
  username: string;
  action: string;
  detail: string | null;
  success: boolean;
};

export function AdminHome({
  tileCount,
  apiCount,
  userCount,
  logs,
}: {
  tileCount: number;
  apiCount: number;
  userCount: number;
  logs: LogRow[];
}) {
  const text = useAdminText();
  const { lang } = useLanguage();
  const locale = lang === "fa" ? "fa-IR" : "en-US";
  const stats = [
    { label: text.statTiles, value: tileCount, icon: Boxes },
    { label: text.statApis, value: apiCount, icon: Link2 },
    { label: text.statUsers, value: userCount, icon: Users },
    { label: text.statEvents, value: logs.length, icon: ScrollText },
  ];

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold">{text.overviewTitle}</h1>
        <p className="mt-1 text-sm text-[var(--ink-muted)]">{text.overviewSubtitle}</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {stats.map((item) => {
          const Icon = item.icon;
          return (
            <div key={item.label} className="glass rounded-2xl p-5">
              <div className="mb-3 flex items-center justify-between text-[var(--ink-muted)]">
                <span className="text-sm">{item.label}</span>
                <Icon size={18} className="text-[var(--brand)]" />
              </div>
              <div className="text-3xl font-bold">{item.value}</div>
            </div>
          );
        })}
      </div>
      <div className="glass rounded-2xl p-5">
        <h2 className="mb-4 text-lg font-semibold">{text.recentLogs}</h2>
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>{text.time}</th>
                <th>{text.user}</th>
                <th>{text.action}</th>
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
                  <td>
                    <span className={log.success ? "text-[var(--ok)]" : "text-[var(--danger)]"}>
                      {log.action}
                    </span>
                  </td>
                  <td className="max-w-xs truncate text-[var(--ink-muted)]">{log.detail}</td>
                </tr>
              ))}
              {!logs.length && (
                <tr>
                  <td colSpan={4} className="text-center text-[var(--ink-muted)]">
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

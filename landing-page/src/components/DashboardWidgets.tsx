"use client";

import { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  Clock,
  ListChecks,
  TrendingUp,
} from "lucide-react";

type ResolvedWidget = {
  id: string;
  title: string;
  type: string;
  apiSlug: string | null;
  config: {
    label?: string;
    value?: string | number;
    unit?: string;
    hint?: string;
  };
  display: string | number | null;
  items: string[];
  error: string | null;
};

function StatCard({ w }: { w: ResolvedWidget }) {
  const value = w.display ?? w.config.value ?? "—";
  return (
    <div className="glass flex flex-col gap-3 rounded-2xl p-5">
      <div className="flex items-center justify-between text-[var(--ink-muted)]">
        <span className="text-sm">{w.title}</span>
        {w.apiSlug || w.type === "api" ? (
          <Activity size={18} className="text-[var(--ember)]" />
        ) : (
          <TrendingUp size={18} className="text-[var(--brand)]" />
        )}
      </div>
      {w.error ? (
        <p className="text-sm text-[var(--danger)]">{w.error}</p>
      ) : (
        <div className="text-3xl font-bold tracking-tight">{value}</div>
      )}
      {(w.config.label || w.config.hint) && (
        <p className="text-sm text-[var(--ink-muted)]">{w.config.label || w.config.hint}</p>
      )}
    </div>
  );
}

function ListCard({ w }: { w: ResolvedWidget }) {
  const items = w.items?.length ? w.items : [];
  return (
    <div className="glass flex flex-col gap-3 rounded-2xl p-5">
      <div className="flex items-center justify-between text-[var(--ink-muted)]">
        <span className="text-sm">{w.title}</span>
        <ListChecks size={18} className="text-[var(--ember-soft)]" />
      </div>
      {w.error && <p className="text-sm text-[var(--danger)]">{w.error}</p>}
      <ul className="space-y-2">
        {!items.length && !w.error && (
          <li className="text-sm text-[var(--ink-muted)]">موردی ثبت نشده</li>
        )}
        {items.map((item, idx) => (
          <li
            key={idx}
            className="flex items-center gap-2 border-b border-[var(--border)] pb-2 text-sm last:border-0"
          >
            <span className="h-1.5 w-1.5 rounded-full bg-[var(--brand)]" />
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ChartCard({ w }: { w: ResolvedWidget }) {
  return (
    <div className="glass flex flex-col gap-3 rounded-2xl p-5">
      <div className="flex items-center justify-between text-[var(--ink-muted)]">
        <span className="text-sm">{w.title}</span>
        <BarChart3 size={18} className="text-[var(--brand)]" />
      </div>
      <div className="text-2xl font-bold">{w.display ?? "—"}</div>
      {w.config.label && <p className="text-xs opacity-70">{w.config.label}</p>}
    </div>
  );
}

export function DashboardWidgets() {
  const [widgets, setWidgets] = useState<ResolvedWidget[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/portal/widgets")
      .then((r) => r.json())
      .then((data) => {
        if (!cancelled) setWidgets(Array.isArray(data.widgets) ? data.widgets : []);
      })
      .catch(() => {
        if (!cancelled) setWidgets([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <div className="glass rounded-2xl p-6 text-sm text-[var(--ink-muted)]">
        در حال بارگذاری ویجت‌ها...
      </div>
    );
  }

  if (!widgets.length) {
    return (
      <div className="glass rounded-2xl p-6 text-[var(--ink-muted)]">
        <div className="mb-2 flex items-center gap-2">
          <Clock size={18} />
          ویجت‌های داشبورد
        </div>
        هنوز ویجتی تعریف نشده. از پنل ادمین API و فرمول را تنظیم کنید.
      </div>
    );
  }

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {widgets.map((w) => {
        if (w.type === "list") return <ListCard key={w.id} w={w} />;
        if (w.type === "chart") return <ChartCard key={w.id} w={w} />;
        return <StatCard key={w.id} w={w} />;
      })}
    </div>
  );
}

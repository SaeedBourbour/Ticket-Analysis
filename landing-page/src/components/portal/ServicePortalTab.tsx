"use client";

import { useEffect, useState, type MouseEvent } from "react";
import { normalizeServiceUrl } from "@/lib/service-url";
// normalizeServiceUrl uses NEXT_PUBLIC_MCATALOG_ORIGIN for local Waitress links.
import type { PortalText } from "./translations";

const BADGE: Record<string, string> = {
  blue: "bg-blue-500/15 text-blue-600",
  indigo: "bg-indigo-500/15 text-indigo-600",
  teal: "bg-teal-500/15 text-teal-600",
  amber: "bg-amber-500/15 text-amber-600",
  purple: "bg-purple-500/15 text-purple-600",
  emerald: "bg-emerald-500/15 text-emerald-600",
  sky: "bg-sky-500/15 text-sky-600",
  rose: "bg-rose-500/15 text-rose-600",
};

type ServiceItem = {
  code: string;
  title: string;
  categoryKey: string;
  description: string | null;
  url: string;
  authMode?: string;
  icon: string;
  color: string;
  allowed: boolean;
};

export function ServicePortalTab({
  t,
  username,
}: {
  t: PortalText;
  username: string;
  permissions?: string[];
}) {
  const [services, setServices] = useState<ServiceItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/portal/services")
      .then((r) => r.json())
      .then((data) => {
        if (!cancelled) setServices(data.services || []);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function handleServiceClick(
    event: MouseEvent<HTMLAnchorElement>,
    portal: ServiceItem,
    isAllowed: boolean
  ) {
    if (!isAllowed) {
      event.preventDefault();
      alert(t.unauthorized_alert);
      return;
    }
    if (portal.url && portal.url !== "#") {
      event.preventDefault();
      // Same-server absolute hosts (ics-reports / infra-ics01) -> relative so clients
      // stay on whatever host they used (infra-ics01) instead of broken public DNS.
      let target = normalizeServiceUrl(portal.url.trim(), portal.code);
      const isAbsolute = /^https?:\/\//i.test(target);
      const isRootRelative = target.startsWith("/");
      if (!isAbsolute && !isRootRelative) {
        target = `/${target.replace(/^\.\//, "")}`;
      }
      // Default: open the app's own login. Only append token when admin enables portal_sso.
      // Fake sso_token was breaking MCatalog (502) while Power BI ignored the query string.
      const mode = (portal.authMode || "app_login").toLowerCase();
      if (mode === "portal_sso" || mode === "sso") {
        const joiner = target.includes("?") ? "&" : "?";
        target = `${target}${joiner}sso_token=valid_token_${encodeURIComponent(username)}`;
      }
      window.open(target, "_blank", "noopener,noreferrer");
    }
  }

  if (loading) {
    return <p className="text-sm opacity-70">...</p>;
  }

  return (
    <section className="space-y-4">
      <h2 className="mb-4 text-2xl font-extrabold">{t.sp_title}</h2>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {services.map((portal) => {
          const isAllowed = portal.allowed;
          const categoryMap: Record<string, string> = {
            cat_ticketing: t.cat_ticketing,
            cat_allocation: t.cat_allocation,
            cat_monitoring: t.cat_monitoring,
            cat_catalog: t.cat_catalog,
            cat_analytics: t.cat_analytics,
            cat_facilities: t.cat_facilities,
            cat_tracking: t.cat_tracking,
            cat_workflow: t.cat_workflow,
          };
          const category = categoryMap[portal.categoryKey] || portal.categoryKey;
          return (
            <div
              key={portal.code}
              className={`glass-card flex flex-col justify-between rounded-3xl p-5 ${
                isAllowed ? "" : "opacity-40 grayscale-[20%]"
              }`}
            >
              <div>
                <div className="mb-2 flex items-start justify-between">
                  <img
                    src={portal.icon}
                    alt=""
                    width={40}
                    height={40}
                    className="h-10 w-10 shrink-0 object-contain"
                  />
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        isAllowed
                          ? "bg-emerald-500/20 text-emerald-500"
                          : "bg-red-500/20 text-red-400"
                      }`}
                    >
                      {isAllowed ? `🔓 ${t.badge_unlocked}` : `🔒 ${t.badge_locked}`}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
                        BADGE[portal.color] || BADGE.blue
                      }`}
                    >
                      {category}
                    </span>
                  </div>
                </div>
                <h3 className="mb-1 text-base font-bold">{portal.title}</h3>
                <p className="mb-4 text-[11px] opacity-70">{portal.description}</p>
              </div>
              <a
                href={portal.url}
                onClick={(event) => handleServiceClick(event, portal, isAllowed)}
                className={`self-start rounded-xl px-3.5 py-1.5 text-xs font-semibold text-white transition ${
                  isAllowed
                    ? "bg-indigo-600 text-white hover:bg-indigo-700"
                    : "cursor-not-allowed bg-gray-700/50 !text-gray-300"
                }`}
              >
                {t.btn_open}
              </a>
            </div>
          );
        })}
      </div>
    </section>
  );
}

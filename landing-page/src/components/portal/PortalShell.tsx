"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { BrandLogo } from "@/components/BrandLogo";
import { useLanguage } from "@/components/LanguageProvider";
import { useTheme } from "@/components/ThemeProvider";
import { translations } from "./translations";
import { DashboardTab, type DashboardData } from "./DashboardTab";
import { DashboardWidgets } from "@/components/DashboardWidgets";
import { ServicePortalTab } from "./ServicePortalTab";
import { PowerBiTab, type ReportItem } from "./PowerBiTab";

const FALLBACK_DASHBOARD: DashboardData = {
  state_of_risk: "Normal",
  state_of_projects: "Active",
  physical_servers: [
    { server_name: "ESX-DC1-01", rack_location: "Rack A12", status: "Online", temperature: "24°C" },
    { server_name: "ESX-DC1-02", rack_location: "Rack A13", status: "Online", temperature: "26°C" },
    { server_name: "ESX-DC2-04", rack_location: "Rack B03", status: "Maintenance", temperature: "29°C" },
  ],
  virtual_machines: [
    { vm_name: "app-portal-01", ip_address: "10.20.1.15", status: "Running", cpu_usage: "32%" },
    { vm_name: "db-core-02", ip_address: "10.20.1.40", status: "Running", cpu_usage: "61%" },
    { vm_name: "mon-node-03", ip_address: "10.20.1.77", status: "Running", cpu_usage: "18%" },
  ],
  tickets: [
    { ticket_id: "INC-1042", title: "Disk alert on ESX-DC1-02", category: "Infrastructure", status: "In Progress", ticket_type: "running" },
    { ticket_id: "INC-1108", title: "VM CPU saturation", category: "Compute", status: "Active", ticket_type: "running" },
    { ticket_id: "REQ-2201", title: "New VM request", category: "Allocation", status: "Pending", ticket_type: "pending" },
    { ticket_id: "INC-0988", title: "VPN access", category: "Access", status: "Closed", ticket_type: "created" },
  ],
  total_tasks: 2,
  total_tickets: 1,
  total_pending: 1,
};

const FALLBACK_REPORTS: ReportItem[] = [
  {
    report_title: "Infrastructure Telemetry & Health",
    description: "Real-time performance metrics and server status.",
    report_url: "/app/",
  },
  {
    report_title: "Data Center Capacity",
    description: "Rack, power and cooling capacity overview.",
    report_url: "/app/services",
  },
];

export function PortalShell({
  username,
  displayName,
  isAdmin,
}: {
  username: string;
  displayName: string;
  isAdmin: boolean;
}) {
  const router = useRouter();
  const { theme, toggleTheme } = useTheme();
  const { lang, toggleLanguage } = useLanguage();
  const [activeTab, setActiveTab] = useState("dashboard");
  const [collapsed, setCollapsed] = useState(false);
  const [dashboard, setDashboard] = useState<DashboardData>(FALLBACK_DASHBOARD);
  const [reports, setReports] = useState<ReportItem[]>(FALLBACK_REPORTS);
  const [loggingOut, setLoggingOut] = useState(false);
  const [allowedNav, setAllowedNav] = useState<string[]>([
    "dashboard",
    "service-portal",
    "pb",
  ]);

  const t = translations[lang];

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const navRes = await fetch("/api/portal/nav");
        if (navRes.ok) {
          const data = await navRes.json();
          if (!cancelled && Array.isArray(data.nav) && data.nav.length) {
            setAllowedNav(data.nav);
            if (!data.nav.includes(activeTab)) {
              setActiveTab(data.nav[0]);
            }
          }
        }
      } catch {
        /* keep defaults */
      }

      try {
        const dashRes = await fetch("/api/portal/dashboard");
        if (dashRes.ok) {
          const payload = await dashRes.json();
          const data = payload.dashboard || payload;
          if (!cancelled) {
            setDashboard({
              ...FALLBACK_DASHBOARD,
              ...data,
              state_of_risk: (data.state_of_risk as string) || "Normal",
              state_of_projects: (data.state_of_projects as string) || "Active",
              physical_servers: Array.isArray(data.physical_servers)
                ? data.physical_servers
                : FALLBACK_DASHBOARD.physical_servers,
              virtual_machines: Array.isArray(data.virtual_machines)
                ? data.virtual_machines
                : FALLBACK_DASHBOARD.virtual_machines,
              tickets: Array.isArray(data.tickets) ? data.tickets : FALLBACK_DASHBOARD.tickets,
              total_tasks: data.total_tasks ?? FALLBACK_DASHBOARD.total_tasks,
              total_tickets: data.total_tickets ?? FALLBACK_DASHBOARD.total_tickets,
              total_pending: data.total_pending ?? FALLBACK_DASHBOARD.total_pending,
            });
          }
        }
      } catch {
        /* keep fallback until APIs are configured */
      }
      try {
        const pbRes = await fetch("/api/proxy/powerbi");
        if (pbRes.ok) {
          const result = await pbRes.json();
          const data = result.ok ? result.data : result;
          if (!cancelled && Array.isArray(data) && data.length) setReports(data);
        }
      } catch {
        /* keep fallback */
      }
    }
    load();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [username]);

  async function logout() {
    setLoggingOut(true);
    await fetch("/api/auth/logout", { method: "POST" });
    router.push("/login");
    router.refresh();
  }

  const SideIcon = ({ src }: { src: string }) => (
    <img src={src} alt="" width={22} height={22} className="h-[22px] w-[22px] shrink-0 object-contain" />
  );

  const navBtn = (id: string, iconSrc: string, label: string) => (
    <button
      type="button"
      onClick={() => setActiveTab(id)}
      title={label}
      className={`flex w-full cursor-pointer items-center gap-3.5 rounded-2xl px-4 py-3 font-medium transition ${
        collapsed ? "justify-center px-0" : ""
      } ${
        activeTab === id
          ? "bg-white/40 text-indigo-600 shadow-sm dark:bg-slate-700/50 dark:text-blue-400"
          : "text-current hover:bg-white/20"
      }`}
    >
      <SideIcon src={iconSrc} />
      {!collapsed && <span className="truncate">{label}</span>}
    </button>
  );

  return (
    <div className="relative z-10 flex h-screen overflow-hidden text-[var(--text-main)]">
      <aside
        className={`glass z-10 m-4 flex flex-col justify-between rounded-3xl p-6 transition-all duration-300 ${
          collapsed ? "w-24 p-4" : "w-72"
        }`}
      >
        <div>
          <div className={`mb-8 flex items-center px-1 ${collapsed ? "justify-center" : "justify-between"}`}>
            {!collapsed && (
              <BrandLogo href={null} height={42} priority className="max-w-[150px]" />
            )}
            <button
              type="button"
              onClick={() => setCollapsed((value) => !value)}
              className="flex cursor-pointer items-center justify-center rounded-xl bg-white/20 p-2 text-current shadow-sm transition hover:bg-white/40"
              title="Toggle Menu"
            >
              <svg className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" d="M4 6h16M4 12h16M4 18h7" />
              </svg>
            </button>
          </div>
          <nav className="space-y-2">
            {allowedNav.includes("dashboard") &&
              navBtn("dashboard", "/icons/nav-dashboard.png", t.nav_dashboard)}
            {allowedNav.includes("service-portal") &&
              navBtn("service-portal", "/icons/nav-portal.png", t.nav_service_portal)}
            {allowedNav.includes("pb") &&
              navBtn("pb", "/icons/nav-reports.png", t.nav_reports)}
            {isAdmin && (
              <Link
                href="/admin"
                className={`flex w-full items-center gap-3.5 rounded-2xl px-4 py-3 font-medium text-current transition hover:bg-white/20 ${
                  collapsed ? "justify-center px-0" : ""
                }`}
                title={t.nav_admin}
              >
                <SideIcon src="/icons/nav-admin.png" />
                {!collapsed && <span className="truncate">{t.nav_admin}</span>}
              </Link>
            )}
          </nav>
        </div>

        <div className="space-y-3">
          {!collapsed && (
            <div className="px-1 text-xs opacity-70">
              <div className="font-bold">{displayName}</div>
              <div dir="ltr">@{username}</div>
            </div>
          )}
          <div className={`grid gap-2 ${collapsed ? "grid-cols-1" : "grid-cols-2"}`}>
            <button
              type="button"
              onClick={toggleTheme}
              className="flex cursor-pointer items-center justify-center gap-1.5 rounded-xl bg-white/20 px-2 py-2.5 text-xs font-bold transition hover:bg-white/40"
            >
              <SideIcon src="/icons/nav-theme.png" />
              {!collapsed && <span>{theme === "dark" ? t.theme_light : t.theme_dark}</span>}
            </button>
            <button
              type="button"
              onClick={toggleLanguage}
              className="flex cursor-pointer items-center justify-center gap-1.5 rounded-xl bg-white/20 px-2 py-2.5 text-xs font-bold transition hover:bg-white/40"
            >
              <SideIcon src="/icons/nav-language.png" />
              {!collapsed && <span>{lang === "en" ? "FA" : "EN"}</span>}
            </button>
          </div>
          <button
            type="button"
            onClick={logout}
            disabled={loggingOut}
            title={t.menu_logout}
            className={`mt-auto flex w-full cursor-pointer items-center gap-3.5 rounded-2xl px-4 py-3 text-sm font-semibold text-red-400 transition hover:bg-red-500/15 ${
              collapsed ? "justify-center px-0" : ""
            }`}
          >
            <SideIcon src="/icons/nav-logout.png" />
            {!collapsed && <span className="truncate">{loggingOut ? "..." : t.menu_logout}</span>}
          </button>
        </div>
      </aside>

      <main className="relative z-10 m-4 flex flex-1 flex-col justify-between overflow-y-auto rounded-3xl p-8 glass">
        <div className="relative space-y-5">
          {activeTab === "dashboard" && (
            <div className="space-y-6">
              <DashboardTab dashboardData={dashboard} t={t} />
              <DashboardWidgets />
            </div>
          )}
          {activeTab === "service-portal" && (
            <ServicePortalTab t={t} username={username} />
          )}
          {activeTab === "pb" && <PowerBiTab reports={reports} t={t} lang={lang} />}
        </div>
        <div className="mt-4 border-t border-current/20 pt-3 text-center text-xs text-slate-400">
          {t.footer_text}
        </div>
      </main>
    </div>
  );
}

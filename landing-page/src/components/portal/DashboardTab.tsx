"use client";

import { useState } from "react";
import type { PortalText } from "./translations";

export type InventoryItem = {
  vm_name?: string;
  server_name?: string;
  ip_address?: string;
  rack_location?: string;
  status?: string;
  cpu_usage?: string;
  temperature?: string;
};

export type TicketItem = {
  ticket_id?: string;
  title?: string;
  category?: string;
  status?: string;
  ticket_type?: string;
};

export type DashboardData = {
  state_of_risk?: string | null;
  state_of_projects?: string | null;
  physical_servers?: InventoryItem[];
  virtual_machines?: InventoryItem[];
  tickets?: TicketItem[];
  total_tasks?: number | string;
  total_tickets?: number | string;
  total_pending?: number | string;
};

function DashIcon({ src, alt }: { src: string; alt: string }) {
  return (
    <img
      src={src}
      alt={alt}
      width={40}
      height={40}
      className="h-10 w-10 shrink-0 object-contain"
    />
  );
}

export function DashboardTab({
  dashboardData,
  t,
}: {
  dashboardData: DashboardData;
  t: PortalText;
}) {
  const [modalData, setModalData] = useState<InventoryItem[] | null>(null);
  const [modalTitle, setModalTitle] = useState("");
  const runningTickets =
    dashboardData.tickets?.filter((ticket) => ticket.ticket_type === "running") || [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-black">{t.dash_title}</h1>
        <p className="text-xs opacity-70">{t.dash_subtitle}</p>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="glass flex flex-col justify-between rounded-3xl border border-current/10 p-5 shadow-xl">
          <div className="flex items-start justify-between">
            <span className="text-xs font-bold opacity-70">{t.card_risk}</span>
                        <DashIcon src="/icons/risk.png" alt="" />
          </div>
          <div className="my-3">
            <p className="text-lg font-black text-emerald-500">
              {dashboardData.state_of_risk || "Normal"}
            </p>
            <span className="text-[10px] opacity-60">{t.card_risk_sub}</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
            <div className="h-full w-1/4 bg-emerald-500" />
          </div>
        </div>

        <div className="glass flex flex-col justify-between rounded-3xl border border-current/10 p-5 shadow-xl">
          <div className="flex items-start justify-between">
            <span className="text-xs font-bold opacity-70">{t.card_projects}</span>
                        <DashIcon src="/icons/projects.png" alt="" />
          </div>
          <div className="my-3">
            <p className="text-lg font-black text-indigo-500">
              {dashboardData.state_of_projects || "Active"}
            </p>
            <span className="text-[10px] opacity-60">{t.card_projects_sub}</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
            <div className="h-full w-3/4 bg-indigo-500" />
          </div>
        </div>

        <button
          type="button"
          onClick={() => {
            setModalTitle(t.card_tickets);
            setModalData(dashboardData.physical_servers || []);
          }}
          className="glass flex cursor-pointer flex-col justify-between rounded-3xl border border-current/10 p-5 text-start shadow-xl transition hover:scale-[1.02]"
        >
          <div className="flex items-start justify-between">
            <span className="text-xs font-bold opacity-70">{t.card_tickets}</span>
                        <DashIcon src="/icons/server.png" alt="" />
          </div>
          <div className="my-3">
            <p className="text-2xl font-black text-blue-500">
              {dashboardData.physical_servers?.length || 0} {t.servers_suffix}
            </p>
            <span className="text-[10px] opacity-60">{t.watch_PS} ➔</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
            <div className="h-full w-2/3 bg-blue-500" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            setModalTitle(t.card_tasks);
            setModalData(dashboardData.virtual_machines || []);
          }}
          className="glass flex cursor-pointer flex-col justify-between rounded-3xl border border-current/10 p-5 text-start shadow-xl transition hover:scale-[1.02]"
        >
          <div className="flex items-start justify-between">
            <span className="text-xs font-bold opacity-70">{t.card_tasks}</span>
            <DashIcon src="/icons/vm.png" alt="" />
          </div>
          <div className="my-3">
            <p className="text-2xl font-black text-amber-500">
              {dashboardData.virtual_machines?.length || 0} {t.vms_suffix}
            </p>
            <span className="text-[10px] opacity-60">{t.watch_VM} ➔</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
            <div className="h-full w-1/2 bg-amber-500" />
          </div>
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="glass space-y-4 rounded-3xl p-6">
          <h3 className="text-lg font-bold">{t.itsm_summary_title}</h3>
          <div className="flex items-center justify-between rounded-2xl border border-current/10 bg-white/10 p-4">
            <div>
              <p className="text-xs opacity-70">{t.running_tasks_label}</p>
              <p className="text-2xl font-black text-blue-500">
                {dashboardData.total_tasks || 0} {t.tasks_suffix}
              </p>
            </div>
            <DashIcon src="/icons/running.png" alt="" />
          </div>
          <div className="flex items-center justify-between rounded-2xl border border-current/10 bg-white/10 p-4">
            <div>
              <p className="text-xs opacity-70">{t.created_tickets_label}</p>
              <p className="text-2xl font-black text-indigo-500">
                {dashboardData.total_tickets || 0} {t.tickets_suffix}
              </p>
            </div>
                        <DashIcon src="/icons/created.png" alt="" />
          </div>
          <div className="flex items-center justify-between rounded-2xl border border-current/10 bg-white/10 p-4">
            <div>
              <p className="text-xs opacity-70">{t.pending_tickets_label}</p>
              <p className="text-2xl font-black text-amber-500">
                {dashboardData.total_pending || 0} {t.pending_suffix}
              </p>
            </div>
                        <DashIcon src="/icons/assigned.png" alt="" />
          </div>
        </div>

        <div className="glass rounded-3xl p-6 lg:col-span-2">
          <h3 className="mb-4 text-lg font-bold">{t.running_tickets_title}</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-start text-xs">
              <thead>
                <tr className="border-b border-current/20 opacity-70">
                  <th className="pb-3">{t.th_ticket_id}</th>
                  <th className="pb-3">{t.th_title}</th>
                  <th className="pb-3">{t.th_category}</th>
                  <th className="pb-3">{t.th_status}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-current/10">
                {runningTickets.length > 0 ? (
                  runningTickets.map((ticket, idx) => (
                    <tr key={idx} className="transition hover:bg-white/5">
                      <td className="py-3 font-bold text-indigo-400">{ticket.ticket_id}</td>
                      <td className="py-3 font-medium">{ticket.title}</td>
                      <td className="py-3 opacity-80">{ticket.category}</td>
                      <td className="py-3">
                        <span className="rounded-full bg-amber-500/20 px-3 py-1 text-[10px] font-bold text-amber-500">
                          {ticket.status}
                        </span>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4} className="py-4 text-center opacity-60">
                      {t.no_tickets}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {modalData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm">
          <div className="glass relative w-full max-w-2xl rounded-3xl border border-white/20 p-8 shadow-2xl">
            <h2 className="mb-4 text-xl font-black">{modalTitle}</h2>
            <div className="max-h-96 overflow-y-auto">
              <table className="w-full text-start text-xs">
                <thead>
                  <tr className="border-b border-white/20 opacity-70">
                    <th className="pb-2">{t.col_name}</th>
                    <th className="pb-2">{t.col_location}</th>
                    <th className="pb-2">{t.col_status}</th>
                    <th className="pb-2">{t.col_metrics}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/10">
                  {modalData.map((item, index) => (
                    <tr key={index}>
                      <td className="py-3 font-bold">{item.vm_name || item.server_name}</td>
                      <td className="py-3 opacity-80">{item.ip_address || item.rack_location}</td>
                      <td className="py-3 font-bold text-emerald-400">{item.status}</td>
                      <td className="py-3 opacity-90">{item.cpu_usage || item.temperature}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="mt-6 text-end">
              <button
                type="button"
                onClick={() => setModalData(null)}
                className="rounded-xl bg-rose-600 px-6 py-2 text-xs font-bold text-white transition hover:bg-rose-700"
              >
                {t.btn_close}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

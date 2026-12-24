"use client";

import type { Lang, PortalText } from "./translations";

export type ReportItem = {
  report_title: string;
  description: string;
  report_url: string;
};

export function PowerBiTab({
  reports,
  t,
  lang,
}: {
  reports: ReportItem[];
  t: PortalText;
  lang: Lang;
}) {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-black">{t.pb_title}</h1>
        <p className="mt-1 text-xs opacity-70">{t.pb_subtitle}</p>
      </div>
      <div className="glass rounded-3xl p-6 shadow-xl">
        <table className="w-full text-start text-xs">
          <thead>
            <tr className="border-b border-current/20 opacity-70">
              <th className="pb-3">{t.th_report_title}</th>
              <th className="pb-3">{t.th_description}</th>
              <th className={`pb-3 ${lang === "fa" ? "text-start" : "text-end"}`}>
                {t.th_action}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-current/10">
            {reports.length > 0 ? (
              reports.map((report) => (
                <tr key={report.report_url + report.report_title} className="transition hover:bg-white/5">
                  <td className="py-4 font-bold text-indigo-400">{report.report_title}</td>
                  <td className="py-4 opacity-80">{report.description}</td>
                  <td className="py-4">
                    <a
                      href={report.report_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-block rounded-xl bg-indigo-600 px-4 py-2 font-bold text-white shadow-md transition hover:bg-indigo-700"
                    >
                      {t.btn_open}
                    </a>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={3} className="py-6 text-center opacity-60">
                  {t.no_reports}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

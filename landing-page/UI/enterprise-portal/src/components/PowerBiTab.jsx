import React from 'react';

export default function PowerBiTab({ pbData, t ={}, currentLang = 'fa'  }) {

    const isFa = currentLang === 'fa';
    return (
        <div className="space-y-6">
            <div>
                <h1 className="text-2xl font-black">{t.pb_title || 'داشبوردها و گزارش‌های هوش تجاری'}</h1>
                <p className="text-xs opacity-70 mt-1">
                    {t.pb_subtitle || (isFa 
                        ? 'لیست گزارش‌ها و داشبوردهایی که به حساب کاربری شما اختصاص یافته است' 
                        : 'List of reports and dashboards assigned to your user account')}
                </p>           
            </div>

            <div className="glass p-6 rounded-3xl shadow-xl">
                <table className="w-full text-left text-xs">
                    <thead>
                        <tr className="border-b border-current/20 opacity-70">
                            <th className="pb-3">{t.th_report_title || 'عنوان گزارش'}</th>
                            <th className="pb-3">{t.th_description || 'توضیحات'}</th>
                            <th className={`pb-3 ${isFa ? 'text-left' : 'text-right'}`}>{t.th_action || (isFa ? 'عملیات' : 'Action')}</th>                        </tr>
                    </thead>
                    <tbody className="divide-y divide-current/10">
                        {pbData && pbData.length > 0 ? pbData.map((report, idx) => (
                            <tr key={idx} className="hover:bg-white/5 transition">
                                <td className="py-4 font-bold text-indigo-400">{report.report_title}</td>
                                <td className="py-4 opacity-80">{report.description}</td>
                                <td className="py-4 ">
                                    <a 
                                        href={report.report_url} 
                                        className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-bold transition shadow-md inline-block"
                                    >
                                        {t.btn_open || 'مشاهده گزارش ↗'}
                                    </a>
                                </td>
                            </tr>
                        )) : (
                            <tr>
                                <td colSpan="3" className="py-6 text-center opacity-60">هیچ گزارشی برای حساب کاربری شما یافت نشد.</td>
                            </tr>
                        )}
                    </tbody>
                </table>
            </div>
        </div>
    );
}
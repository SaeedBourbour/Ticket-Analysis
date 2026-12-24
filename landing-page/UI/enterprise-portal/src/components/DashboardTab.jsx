import React, { useState } from 'react';

export default function DashboardTab({ dashboardData, t }) {
    const [modalData, setModalData] = useState(null);
    const [modalTitle, setModalTitle] = useState('');

    const openModal = (title, data) => {
        setModalTitle(title);
        setModalData(data);
    };

    const closeModal = () => {
        setModalData(null);
    };

    const runningTickets = dashboardData.tickets?.filter(t => t.ticket_type === 'running') || [];

    return (
        <div className="space-y-6">
            <div>
                <h1 className="text-2xl font-black">{t.dash_title}</h1>
                <p className="text-xs opacity-70">{t.dash_subtitle}</p>
            </div>

            {/* بخش ۴ کارت اصلی بالا با گیج‌ها و متریک‌ها */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                
                {/* کارت ۱: وضعیت ریسک */}
                <div className="glass p-5 rounded-3xl shadow-xl border border-current/10 flex flex-col justify-between">
                    <div className="flex justify-between items-start">
                        <span className="text-xs font-bold opacity-70">{t.card_risk}</span>
                        <span className="text-xl">🛡️</span>
                    </div>
                    <div className="my-3">
                        <p className="text-lg font-black text-emerald-500">{dashboardData.state_of_risk || 'Normal'}</p>
                        <span className="text-[10px] opacity-60">{t.card_risk_sub}</span>
                    </div>
                    <div className="w-full bg-white/10 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-emerald-500 h-full w-1/4"></div>
                    </div>
                </div>

                {/* کارت ۲: وضعیت پروژه‌ها */}
                <div className="glass p-5 rounded-3xl shadow-xl border border-current/10 flex flex-col justify-between">
                    <div className="flex justify-between items-start">
                        <span className="text-xs font-bold opacity-70">{t.card_projects}</span>
                        <span className="text-xl">📊</span>
                    </div>
                    <div className="my-3">
                        <p className="text-lg font-black text-indigo-500">{dashboardData.state_of_projects || 'Active'}</p>
                        <span className="text-[10px] opacity-60">{t.card_projects_sub}</span>
                    </div>
                    <div className="w-full bg-white/10 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-indigo-500 h-full w-3/4"></div>
                    </div>
                </div>

                {/* کارت ۳: کل تیکت‌ها (قابل کلیک برای مودال سرورها/تیکت‌ها) */}
                <div 
                    onClick={() => openModal('Physical Servers Inventory', dashboardData.physical_servers)}
                    className="glass p-5 rounded-3xl cursor-pointer hover:scale-[1.02] transition shadow-xl border border-current/10 flex flex-col justify-between"
                >
                    <div className="flex justify-between items-start">
                        <span className="text-xs font-bold opacity-70">{t.card_tickets}</span>
                        <span className="text-xl">🖥️</span>
                    </div>
                    <div className="my-3">
                        <p className="text-2xl font-black text-blue-500">{dashboardData.physical_servers?.length || 0} Servers</p>
                        <span className="text-[10px] opacity-60">{t.watch_PS} ➔</span>
                    </div>
                    <div className="w-full bg-white/10 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-blue-500 h-full w-2/3"></div>
                    </div>
                </div>

                {/* کارت ۴: تسک‌های محول‌شده (قابل کلیک برای ماشین‌های مجازی) */}
                <div 
                    onClick={() => openModal('Virtual Machines Inventory', dashboardData.virtual_machines)}
                    className="glass p-5 rounded-3xl cursor-pointer hover:scale-[1.02] transition shadow-xl border border-current/10 flex flex-col justify-between"
                >
                    <div className="flex justify-between items-start">
                        <span className="text-xs font-bold opacity-70">{t.card_tasks}</span>
                        <span className="text-xl">⚡</span>
                    </div>
                    <div className="my-3">
                        <p className="text-2xl font-black text-amber-500">{dashboardData.virtual_machines?.length || 0} VMs Active</p>
                        <span className="text-[10px] opacity-60">{t.watch_VM}➔</span>
                    </div>
                    <div className="w-full bg-white/10 h-1.5 rounded-full overflow-hidden">
                        <div className="bg-amber-500 h-full w-1/2"></div>
                    </div>
                </div>
            </div>

            {/* بخش دوم: خلاصه ITSM و جدول تیکت‌های جاری */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                <div className="glass p-6 rounded-3xl space-y-4">
                    <h3 className="text-lg font-bold">{t.itsm_summary_title || 'ITSM Tickets Summary'}</h3>
                    
                    <div className="p-4 rounded-2xl bg-white/10 border border-current/10 flex justify-between items-center">
                        <div>
                            <p className="text-xs opacity-70">{t.running_tasks_label || 'Running Tickets (Active)'}</p>
                            <p className="text-2xl font-black text-blue-500">{dashboardData.total_tasks || 0} Tasks</p>
                        </div>
                        <span className="text-xl">⚡</span>
                    </div>

                    <div className="p-4 rounded-2xl bg-white/10 border border-current/10 flex justify-between items-center">
                        <div>
                            <p className="text-xs opacity-70">{t.created_tickets_label || 'Created by You'}</p>
                            <p className="text-2xl font-black text-indigo-500">{dashboardData.total_tickets || 0} Tickets</p>
                        </div>
                        <span className="text-xl">✍️</span>
                    </div>

                    <div className="p-4 rounded-2xl bg-white/10 border border-current/10 flex justify-between items-center">
                        <div>
                            <p className="text-xs opacity-70">{t.pending_tickets_label || 'Assigned in Your Box'}</p>
                            <p className="text-2xl font-black text-amber-500">{dashboardData.total_pending || 0} Pending</p>
                        </div>
                        <span className="text-xl">📥</span>
                    </div>
                </div>

                <div className="lg:col-span-2 glass p-6 rounded-3xl">
                    <h3 className="text-lg font-bold mb-4">{t.running_tickets_title || 'Your Current Running Tickets'}</h3>
                    <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs">
                            <thead>
                                <tr className="border-b border-current/20 opacity-70">
                                    <th className="pb-3">{t.th_ticket_id || 'Ticket ID'}</th>
                                    <th className="pb-3">{t.th_title || 'Title'}</th>
                                    <th className="pb-3">{t.th_category || 'Category'}</th>
                                    <th className="pb-3">{t.th_status || 'Status'}</th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-current/10">
                                {runningTickets.length > 0 ? runningTickets.map((ticket, idx) => (
                                    <tr key={idx} className="hover:bg-white/5 transition">
                                        <td className="py-3 font-bold text-indigo-400">{ticket.ticket_id}</td>
                                        <td className="py-3 font-medium">{ticket.title}</td>
                                        <td className="py-3 opacity-80">{ticket.category}</td>
                                        <td className="py-3">
                                            <span className="px-3 py-1 rounded-full text-[10px] font-bold bg-amber-500/20 text-amber-500">
                                                {ticket.status}
                                            </span>
                                        </td>
                                    </tr>
                                )) : (
                                    <tr>
                                        <td colSpan="4" className="py-4 text-center opacity-60">{t.no_tickets || 'تیکت فعالی وجود ندارد'}</td>
                                    </tr>
                                )}
                            </tbody>
                        </table>
                    </div>
                </div>
            </div>

            {/* مودال جزئیات */}
            {modalData && (
                <div className="fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
                    <div className="glass bg-slate-900/90 p-8 rounded-3xl w-full max-w-2xl shadow-2xl relative border border-white/20">
                        <h2 className="text-xl font-black mb-4">{modalTitle}</h2>
                        
                        <div className="max-h-96 overflow-y-auto">
                            <table className="w-full text-left text-xs">
                                <thead>
                                    <tr className="border-b border-white/20 opacity-70">
                                        <th className="pb-2">ID / Name</th>
                                        <th className="pb-2">IP / Location</th>
                                        <th className="pb-2">Status</th>
                                        <th className="pb-2">Metrics</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-white/10">
                                    {modalData.map((item, index) => (
                                        <tr key={index}>
                                            <td className="py-3 font-bold">{item.vm_name || item.server_name}</td>
                                            <td className="py-3 opacity-80">{item.ip_address || item.rack_location}</td>
                                            <td className="py-3 text-emerald-400 font-bold">{item.status}</td>
                                            <td className="py-3 opacity-90">{item.cpu_usage || item.temperature}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>

                        <div className="mt-6 text-right">
                            <button 
                                onClick={closeModal}
                                className="px-6 py-2 bg-rose-600 hover:bg-rose-700 text-white rounded-xl text-xs font-bold transition"
                            >
                                {t.btn_close || 'بستن'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
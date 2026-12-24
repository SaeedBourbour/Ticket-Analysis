import React from 'react';

export default function ServicePortalTab({ t, currentUser }) {
    const portals = [
        { title: 'SDM', code: 'SDM', category: 'Ticketing', icon: '🎫', color: 'blue', desc: t.desc_sdm, url: 'https://sdm.mci.ir/' },
        { title: 'IRM', code: 'IRM', category: 'Allocation', icon: '📊', color: 'indigo', desc: t.desc_irm, url: 'http://irm.mci.ir/' },
        { title: 'DCIM', code: 'DCIM', category: 'Monitoring', icon: '🖥️', color: 'teal', desc: t.desc_dcim, url: '#' },
        { title: 'MCatalog', code: 'MCatalog', category: 'Catalog', icon: '⚙️', color: 'amber', desc: t.desc_mcatalog, url: 'https://ics-reports.mci.ir/Reports/browse' },
        { title: 'POWER BI', code: 'POWER_BI', category: 'Analytics', icon: '📈', color: 'purple', desc: t.desc_powerbi, url: 'https://ics-reports.mci.ir/app/login/?next=/app/services/my-projects/' },
        { title: 'DC management', code: 'DC_MANAGEMENT', category: 'Facilities', icon: '🏢', color: 'emerald', desc: t.desc_dc, url: '#' },
        { title: 'Jira', code: 'JIRA', category: 'Tracking', icon: '🐞', color: 'sky', desc: t.desc_jira, url: '#' },
        { title: 'IProcess', code: 'IProcess', category: 'Workflow', icon: '📋', color: 'rose', desc: t.desc_iprocess, url: 'http://iprocess.mci.ir/' },
    ];

    const userPermissions = currentUser?.permissions || [];

    const handleServiceClick = (e, p) => {
        const isAllowed = userPermissions.includes(p.code);

        if (!isAllowed) {
            e.preventDefault();
            alert(t.unauthorized_alert || '❌ دسترسی غیرمجاز: شما به این سامانه دسترسی ندارید.');
            return;
        }

        if (p.url && p.url !== '#') {
            e.preventDefault();
            const ssoUrl = `${p.url}?sso_token=valid_token_${currentUser?.username || 'guest'}`;
            window.open(ssoUrl, '_blank');
        }
    };

    return (
        <section className="space-y-4">
            <h2 className="text-2xl font-extrabold mb-4">{t.sp_title}</h2>
            <div className="grid grid-cols-3 gap-4">
                {portals.map((p, idx) => {
                    const isAllowed = userPermissions.includes(p.code);

                    return (
                        <div 
                            key={idx} 
                            className={`glass-card p-5 rounded-3xl flex flex-col justify-between transition-all ${
                                !isAllowed ? 'opacity-40 grayscale-[20%]' : ''
                            }`}
                        >
                            <div>
                                <div className="flex justify-between items-start mb-2">
                                    <span className="text-2xl">{p.icon}</span>
                                    <div className="flex items-center gap-2">
                                        {!isAllowed && (
                                            <span className="text-[10px] bg-red-500/20 text-red-400 px-2 py-0.5 rounded-full font-bold">
                                                🔒 {t.badge_locked || 'Locked'}
                                            </span>
                                        )}
                                        {isAllowed && (
                                            <span className="text-[10px] bg-emerald-500/20 text-emerald-400 px-2 py-0.5 rounded-full font-bold">
                                                🔓 {t.badge_unlocked || 'Active'}
                                            </span>
                                        )}
                                        <span className={`text-[10px] uppercase tracking-wider font-bold bg-${p.color}-500/15 text-${p.color}-500 px-2.5 py-0.5 rounded-full`}>
                                            {p.category}
                                        </span>
                                    </div>
                                </div>
                                <h3 className="font-bold text-base mb-1">{p.title}</h3>
                                <p className="text-[11px] opacity-70 mb-4">{p.desc}</p>
                            </div>
                            <a 
                                href={p.url} 
                                onClick={(e) => handleServiceClick(e, p)}
                                target="_blank" 
                                rel="noopener noreferrer" 
                                className={`self-start px-3.5 py-1.5 rounded-xl text-xs font-semibold transition ${
                                    isAllowed 
                                        ? 'bg-indigo-600 hover:bg-indigo-700 text-white' 
                                        : 'bg-gray-700/50 text-gray-400 cursor-not-allowed'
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
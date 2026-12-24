import React from 'react';

export default function Sidebar({ 
    activeTab, 
    setActiveTab, 
    isCollapsed, 
    setIsCollapsed, 
    theme, 
    toggleTheme, 
    currentLang, 
    toggleLanguage, 
    selectedUser, 
    setSelectedUser, 
    t 
}) {
    return (
        <aside className={`glass m-4 rounded-3xl flex flex-col justify-between p-6 z-10 transition-all duration-300 ${isCollapsed ? 'w-24 p-4' : 'w-72'}`}>
            <div>
                <div className={`flex items-center justify-between mb-8 px-1 ${isCollapsed ? 'flex-col gap-4' : ''}`}>
                    {!isCollapsed ? (
                        <div className="flex items-center gap-3">
                            <img src="/assets/ICS Transparent White Logo.png" alt="Logo" width="130" className={theme === 'dark' ? 'hidden' : 'block'} />
                            <img src="/assets/ICS Transparent Black Logo.png" alt="Logo" width="130" className={theme === 'dark' ? 'block' : 'hidden'} />
                        </div>
                    ) : (
                        <span className="text-xl">🏢</span>
                    )}
                    <button 
                        onClick={() => setIsCollapsed(!isCollapsed)} 
                        className="p-2 rounded-xl bg-white/20 hover:bg-white/40 text-current transition shadow-sm flex items-center justify-center cursor-pointer" 
                        title="Toggle Menu"
                    >
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2" viewBox="0 0 24 24">
                            <path strokeLinecap="round" strokeLinejoin="round" d="M4 6h16M4 12h16M4 18h7"></path>
                        </svg>
                    </button>
                </div>

<nav className="space-y-2">
    <button 
        onClick={() => setActiveTab('dashboard')} 
        className={`w-full flex items-center gap-3.5 px-4 py-3 rounded-2xl font-medium transition cursor-pointer ${isCollapsed ? 'justify-center px-0' : ''} ${activeTab === 'dashboard' ? 'text-indigo-600 dark:text-blue-400 bg-white/40 dark:bg-slate-700/50 shadow-sm' : 'text-current hover:bg-white/20'}`}
        title={t.nav_dashboard}
    >
        <span className="text-lg shrink-0">📊</span> 
        {!isCollapsed && <span className="truncate">{t.nav_dashboard}</span>}
    </button>
    
    <button 
        onClick={() => setActiveTab('service-portal')} 
        className={`w-full flex items-center gap-3.5 px-4 py-3 rounded-2xl font-medium transition cursor-pointer ${isCollapsed ? 'justify-center px-0' : ''} ${activeTab === 'service-portal' ? 'text-indigo-600 dark:text-blue-400 bg-white/40 dark:bg-slate-700/50 shadow-sm' : 'text-current hover:bg-white/20'}`}
        title={t.nav_service_portal}
    >
        <span className="text-lg shrink-0">🎛️</span> 
        {!isCollapsed && <span className="truncate">{t.nav_service_portal}</span>}
    </button>
    
    <button 
        onClick={() => setActiveTab('pb')} 
        className={`w-full flex items-center gap-3.5 px-4 py-3 rounded-2xl font-medium transition cursor-pointer ${isCollapsed ? 'justify-center px-0' : ''} ${activeTab === 'pb' ? 'text-indigo-600 dark:text-blue-400 bg-white/40 dark:bg-slate-700/50 shadow-sm' : 'text-current hover:bg-white/20'}`}
        title={t.nav_reports}
    >
        <span className="text-lg shrink-0">📈</span> 
        {!isCollapsed && <span className="truncate">{t.nav_reports}</span>}
    </button>
</nav>
            </div>
            
            <div className="space-y-3">
                <div className={`grid ${isCollapsed ? 'grid-cols-1 gap-2' : 'grid-cols-2 gap-2'}`}>
                    <button onClick={toggleTheme} className="py-2.5 px-2 rounded-xl bg-white/20 hover:bg-white/40 dark:bg-slate-700/50 text-xs font-bold flex items-center justify-center gap-1.5 transition cursor-pointer">
                        <span>{theme === 'dark' ? '☀️' : '🌙'}</span> 
                        {!isCollapsed && <span>{theme === 'dark' ? 'Light' : 'Dark'}</span>}
                    </button>
                    <button onClick={toggleLanguage} className="py-2.5 px-2 rounded-xl bg-white/20 hover:bg-white/40 dark:bg-slate-700/50 text-xs font-bold flex items-center justify-center gap-1.5 transition cursor-pointer">
                        <span>🌐</span> 
                        {!isCollapsed && <span>{currentLang === 'en' ? 'FA' : 'EN'}</span>}
                    </button>
                </div>
{/* 

{/* آیتم تنظیمات پروفایل در سایدبار */}
{/* <button 
    onClick={() => setActiveTab('profile')}
    className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl transition font-semibold text-sm ${
        activeTab === 'profile' ? 'bg-indigo-600 text-white shadow-lg' : 'hover:bg-white/10 opacity-70 hover:opacity-100'
    }`}
>
    <span>⚙️</span>
    <span>{t.menu_profile || 'تنظیمات پروفایل'}</span>
</button> */}

{/* دکمه خروج در انتهای سایدبار */}
{/* دکمه خروج در انتهای سایدبار */}
<button 
    onClick={() => {
        localStorage.removeItem('sso_user');
        window.location.reload(); // بازنشانی صفحه و بازگشت به لاگین
    }}
    className={`w-full flex items-center gap-3.5 px-4 py-3 rounded-2xl transition font-semibold text-sm text-red-400 hover:bg-red-500/15 mt-auto cursor-pointer ${isCollapsed ? 'justify-center px-0' : ''}`}
    title={t.menu_logout || 'خروج'}
>
    <span className="text-lg shrink-0">🚪</span>
    {!isCollapsed && <span className="truncate">{t.menu_logout || 'خروج'}</span>}
</button>
  {/*              {!isCollapsed && (
                    <div className="glass p-3 rounded-2xl">
                        <label className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block mb-1 px-1">{t.sso_label}</label>
                        <select 
                            value={selectedUser} 
                            onChange={(e) => setSelectedUser(e.target.value)} 
                            style={{ backgroundColor: 'var(--select-bg)', color: 'var(--select-text)' }} 
                            className="w-full p-2 rounded-xl border border-current text-xs font-semibold focus:outline-none cursor-pointer"
                        >
                            <option value="Rebecca">Rebecca (Engineer)</option>
                            <option value="Alex">Alex (Engineer)</option>
                            <option value="Sarah">Sarah (Manager)</option>
                            <option value="Admin">Admin (Administrator)</option>
                        </select>
                    </div>
                )} */}
            </div>
        </aside>
    );
}   
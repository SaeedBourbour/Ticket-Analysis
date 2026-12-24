import React from 'react';

export default function ProfileSettingsTab({ t, currentUser, onLogout }) {
    return (
        <section className="space-y-6 max-w-2xl">
            <h2 className="text-2xl font-extrabold mb-4">{t.profile_title || 'تنظیمات پروفایل و حساب کاربری'}</h2>
            
            {/* کارت مشخصات اصلی */}
            <div className="glass-card p-6 rounded-3xl space-y-4">
                <div className="flex items-center gap-4">
                    <div className="w-16 h-16 rounded-2xl bg-indigo-600/30 flex items-center justify-center text-3xl font-bold text-indigo-400">
                        {currentUser?.full_name?.charAt(0) || 'U'}
                    </div>
                    <div>
                        <h3 className="text-xl font-bold">{currentUser?.full_name}</h3>
                        <p className="text-xs opacity-70">@{currentUser?.username}</p>
                    </div>
                </div>

                <div className="grid grid-cols-2 gap-4 pt-4 border-t border-white/10">
                    <div>
                        <span className="text-xs opacity-60 block">{t.role_label || 'نقش سازمانی (Role):'}</span>
                        <span className="text-sm font-semibold text-indigo-400">{currentUser?.role}</span>
                    </div>
                    <div>
                        <span className="text-xs opacity-60 block">{t.auth_status || 'وضعیت احراز هویت:'}</span>
                        <span className="text-sm font-semibold text-emerald-400">✅ فعال (SSO Token Valid)</span>
                    </div>
                </div>
            </div>

            {/* کارت دسترسی‌های فعال */}
            <div className="glass-card p-6 rounded-3xl space-y-3">
                <h4 className="font-bold text-base">{t.assigned_services || 'سامانه‌های مجاز شما:'}</h4>
                <div className="flex flex-wrap gap-2">
                    {currentUser?.permissions && currentUser.permissions.length > 0 ? (
                        currentUser.permissions.map((perm, idx) => (
                            <span key={idx} className="px-3 py-1 bg-indigo-500/20 text-indigo-300 rounded-xl text-xs font-semibold">
                                🚀 {perm}
                            </span>
                        ))
                    ) : (
                        <span className="text-xs text-red-400">هیچ دسترسی فعالی یافت نشد.</span>
                    )}
                </div>
            </div>

            {/* دکمه خروج سریع */}
            <div className="pt-2">
                <button 
                    onClick={onLogout}
                    className="px-6 py-3 bg-red-600/20 hover:bg-red-600/30 text-red-400 border border-red-500/30 rounded-2xl text-xs font-bold transition flex items-center gap-2 cursor-pointer"
                >
                    🚪 {t.logout_btn || 'خروج از حساب کاربری (Logout)'}
                </button>
            </div>
        </section>
    );
}
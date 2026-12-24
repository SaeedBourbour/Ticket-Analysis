import React, { useState } from 'react';

export default function Register({ onRegisterSuccess, t = {}, currentLang = 'fa', onToggleLang, onSwitchToLogin }) {
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [fullName, setFullName] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleRegister = async (e) => {
        e.preventDefault();
        setLoading(true);
        setError('');

        try {
            const response = await fetch('http://localhost:5000/api/register', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username, password, full_name: fullName })
            });
            
            const data = await response.json();

            if (response.ok && data.status === 'success') {
                alert(t.register_success || (currentLang === 'fa' ? '✅ ثبت‌نام با موفقیت انجام شد. اکنون وارد شوید.' : '✅ Registration successful. Please sign in.'));
                onSwitchToLogin();
            } else {
                setError(data.message || t.register_error || (currentLang === 'fa' ? 'خطا در ثبت‌نام اطلاعات' : 'Error registering information'));
            }
        } catch (err) {
            setError(t.server_error || (currentLang === 'fa' ? 'خطا در ارتباط با سرور بک‌اند.' : 'Error connecting to the backend server.'));
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="flex items-center justify-center min-h-screen relative" dir={currentLang === 'fa' ? 'rtl' : 'ltr'}>
            <button 
                type="button"
                onClick={onToggleLang}
                className="absolute top-6 left-6 px-4 py-2 rounded-xl glass text-xs font-bold transition hover:scale-105 cursor-pointer"
            >
                {currentLang === 'fa' ? 'English 🇺🇸' : 'فارسی 🇮🇷'}
            </button>

            <div className="glass p-8 rounded-3xl w-96 shadow-2xl">
                <div className="text-center mb-6">
                    <h2 className="text-2xl font-extrabold mb-1">
                        {t.register_title || (currentLang === 'fa' ? 'ثبت‌نام در پرتال' : 'Portal Registration')}
                    </h2>
                    <p className="text-xs opacity-70">
                        {t.register_subtitle || (currentLang === 'fa' ? 'ایجاد حساب کاربری سازمانی جدید' : 'Create a new corporate account')}
                    </p>
                </div>

                {error && (
                    <div className="mb-4 p-3 bg-red-500/20 border border-red-500 text-red-500 text-xs rounded-xl text-center font-medium">
                        {error}
                    </div>
                )}

                <form onSubmit={handleRegister} className="space-y-4">
                    <div>
                        <label className="block text-xs font-bold mb-1 opacity-80">
                            {t.fullname_label || (currentLang === 'fa' ? 'نام کامل (Full Name)' : 'Full Name')}
                        </label>
                        <input 
                            type="text" 
                            value={fullName}
                            onChange={(e) => setFullName(e.target.value)}
                            required
                            className="w-full p-3 rounded-xl bg-white/20 border border-current text-sm focus:outline-none"
                            placeholder={currentLang === 'fa' ? 'مثلاً Siavash Valizadeh' : 'e.g. Siavash Valizadeh'}
                        />
                    </div>
                    <div>
                        <label className="block text-xs font-bold mb-1 opacity-80">
                            {t.username_label || (currentLang === 'fa' ? 'نام کاربری (Username)' : 'Username')}
                        </label>
                        <input 
                            type="text" 
                            value={username}
                            onChange={(e) => setUsername(e.target.value)}
                            required
                            className="w-full p-3 rounded-xl bg-white/20 border border-current text-sm focus:outline-none"
                            placeholder={currentLang === 'fa' ? 'مثلاً s.valizadeh' : 'e.g. s.valizadeh'}
                        />
                    </div>
                    <div>
                        <label className="block text-xs font-bold mb-1 opacity-80">
                            {t.password_label || (currentLang === 'fa' ? 'رمز عبور (Password)' : 'Password')}
                        </label>
                        <input 
                            type="password" 
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            required
                            className="w-full p-3 rounded-xl bg-white/20 border border-current text-sm focus:outline-none"
                            placeholder="••••••••"
                        />
                    </div>
                    <button 
                        type="submit" 
                        disabled={loading}
                        className="w-full py-3 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl font-bold text-sm transition shadow-lg cursor-pointer disabled:opacity-50"
                    >
                        {loading ? (t.loading_register || (currentLang === 'fa' ? 'در حال ثبت‌نام...' : 'Registering...')) : (t.register_btn || (currentLang === 'fa' ? 'ثبت‌نام حساب سازمانی ➔' : 'Register Corporate Account ➔'))}
                    </button>
                </form>

                {onSwitchToLogin && (
                    <div className="mt-4 text-center">
                        <button 
                            type="button"
                            onClick={onSwitchToLogin}
                            className="text-xs text-indigo-400 hover:underline font-semibold cursor-pointer"
                        >
                            {t.goto_login || (currentLang === 'fa' ? 'حساب کاربری دارید؟ وارد شوید' : 'Already have an account? Sign in')}
                        </button>
                    </div>
                )}
            </div>
        </div>
    );
}
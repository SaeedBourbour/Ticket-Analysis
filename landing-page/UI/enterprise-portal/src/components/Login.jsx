import React, { useState } from 'react';

export default function Login({ onLoginSuccess, t = {}, currentLang = 'fa', onToggleLang, onSwitchToRegister }) {
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleLogin = async (e) => {
        e.preventDefault();
        setLoading(true);
        setError('');

        try {
            const response = await fetch('http://localhost:5000/api/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username, password })
            });
            
            const data = await response.json();

            if (response.ok && data.status === 'success') {
                localStorage.setItem('sso_user', JSON.stringify(data.user));
                onLoginSuccess(data.user);
            } else {
                setError(data.message || (currentLang === 'fa' ? 'نام کاربری یا رمز عبور اشتباه است.' : 'Invalid username or password.'));
            }
        } catch (err) {
            setError(currentLang === 'fa' ? 'خطا در ارتباط با سرور بک‌اند.' : 'Error connecting to the backend server.');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="flex items-center justify-center min-h-screen relative" dir={currentLang === 'fa' ? 'rtl' : 'ltr'}>
            {/* دکمه سوییچ زبان در گوشه صفحه */}
            <button 
                onClick={onToggleLang}
                className="absolute top-6 left-6 px-4 py-2 rounded-xl glass text-xs font-bold transition hover:scale-105 cursor-pointer"
            >
                {currentLang === 'fa' ? 'English 🇺🇸' : 'فارسی 🇮🇷'}
            </button>

            <div className="glass p-8 rounded-3xl w-96 shadow-2xl">
                <div className="text-center mb-6">
                    <h2 className="text-2xl font-extrabold mb-1">
                        {t.login_title || (currentLang === 'fa' ? 'پرتال جامع سازمانی' : 'Enterprise Portal')}
                    </h2>
                    <p className="text-xs opacity-70">
                        {t.login_subtitle || (currentLang === 'fa' ? 'لطفاً با حساب کاربری سازمانی خود وارد شوید' : 'Please sign in with your corporate account')}
                    </p>
                </div>

                {error && (
                    <div className="mb-4 p-3 bg-red-500/20 border border-red-500 text-red-500 text-xs rounded-xl text-center font-medium">
                        {error}
                    </div>
                )}

                <form onSubmit={handleLogin} className="space-y-4">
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
                        className="w-full py-3 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-bold text-sm transition shadow-lg cursor-pointer disabled:opacity-50"
                    >
                        {loading ? (t.loading_text || (currentLang === 'fa' ? 'در حال بررسی...' : 'Loading...')) : (t.login_btn || (currentLang === 'fa' ? 'ورود به پرتال ➔' : 'Sign In ➔'))}
                    </button>
                </form>

                {onSwitchToRegister && (
                    <div className="mt-4 text-center">
                        <button 
                            onClick={onSwitchToRegister}
                            className="text-xs text-indigo-400 hover:underline font-semibold cursor-pointer"
                        >
                            {t.goto_register || (currentLang === 'fa' ? 'حساب کاربری ندارید؟ ثبت‌نام کنید' : "Don't have an account? Register")}
                        </button>
                    </div>
                )}
            </div>
        </div>
    );
}
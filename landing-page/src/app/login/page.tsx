"use client";

import { FormEvent, Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { BrandLogo } from "@/components/BrandLogo";
import { useLanguage } from "@/components/LanguageProvider";
import { useTheme } from "@/components/ThemeProvider";
import { translations } from "@/components/portal/translations";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const next = searchParams.get("next") || "/";
  const { theme, toggleTheme } = useTheme();
  const { lang, toggleLanguage } = useLanguage();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const t = translations[lang];

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(
          data.error ||
            (lang === "fa"
              ? "نام کاربری یا رمز عبور اشتباه است."
              : "Invalid username or password.")
        );
        return;
      }
      router.push(next);
      router.refresh();
    } catch {
      setError(lang === "fa" ? "خطا در ارتباط با سرور." : "Error connecting to the server.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="relative z-10 flex min-h-screen items-center justify-center px-4">
      <div className="absolute left-6 top-6 flex gap-2">
        <button
          type="button"
          onClick={toggleTheme}
          suppressHydrationWarning
          className="glass cursor-pointer rounded-xl px-4 py-2 text-xs font-bold transition hover:scale-105"
        >
          {theme === "dark" ? `☀️ ${t.theme_light}` : `🌙 ${t.theme_dark}`}
        </button>
        <button
          type="button"
          onClick={toggleLanguage}
          suppressHydrationWarning
          className="glass cursor-pointer rounded-xl px-4 py-2 text-xs font-bold transition hover:scale-105"
        >
          {lang === "fa" ? "EN" : "FA"}
        </button>
      </div>

      <div className="glass w-full max-w-md rounded-3xl p-8 shadow-2xl">
        <div className="mb-6 text-center">
          <div className="mb-4 flex justify-center">
            <BrandLogo href={null} height={64} priority className="max-w-[240px]" />
          </div>
          <h2 className="mb-1 text-2xl font-extrabold">{t.login_title}</h2>
          <p className="text-xs opacity-70">{t.login_subtitle}</p>
        </div>

        {error && (
          <div className="mb-4 rounded-xl border border-red-500 bg-red-500/20 p-3 text-center text-xs font-medium text-red-500">
            {error}
          </div>
        )}

        <form onSubmit={onSubmit} className="space-y-4">
          <div>
            <label className="mb-1 block text-xs font-bold opacity-80">{t.username_label}</label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
              dir="ltr"
              className="w-full rounded-xl border border-current bg-white/20 p-3 text-sm focus:outline-none"
              placeholder="username"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-bold opacity-80">{t.password_label}</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              dir="ltr"
              className="w-full rounded-xl border border-current bg-white/20 p-3 text-sm focus:outline-none"
              placeholder="••••••••"
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="w-full cursor-pointer rounded-xl bg-indigo-600 py-3 text-sm font-bold text-white shadow-lg transition hover:bg-indigo-700 disabled:opacity-50"
          >
            {loading ? t.loading_text : t.login_btn}
          </button>
        </form>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="relative z-10 flex min-h-screen items-center justify-center">...</div>}>
      <LoginForm />
    </Suspense>
  );
}

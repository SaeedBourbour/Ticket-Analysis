"use client";

import { Moon, Sun } from "lucide-react";
import { useLanguage } from "./LanguageProvider";
import { useTheme } from "./ThemeProvider";
import { translations } from "./portal/translations";

export function ThemeToggle() {
  const { theme, toggleTheme, ready } = useTheme();
  const { lang } = useLanguage();
  const t = translations[lang];
  const label = theme === "dark" ? t.theme_light : t.theme_dark;

  return (
    <button
      type="button"
      className="btn-ghost"
      onClick={toggleTheme}
      aria-label={label}
      title={label}
    >
      {!ready || theme === "light" ? <Moon size={16} /> : <Sun size={16} />}
      <span className="hidden sm:inline">{label}</span>
    </button>
  );
}

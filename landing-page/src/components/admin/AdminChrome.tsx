"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BrandLogo } from "@/components/BrandLogo";
import { useLanguage } from "@/components/LanguageProvider";
import { ThemeToggle } from "@/components/ThemeToggle";
import {
  ArrowRight,
  Boxes,
  KeyRound,
  LayoutDashboard,
  Link2,
  Network,
  ScrollText,
  Settings2,
  ShoppingBag,
  SlidersHorizontal,
  type LucideIcon,
} from "lucide-react";
import { useAdminText } from "./useAdminText";
import type { AdminText } from "./copy";

const NAV: { href: string; key: keyof AdminText; icon: LucideIcon }[] = [
  { href: "/admin", key: "navOverview", icon: LayoutDashboard },
  { href: "/admin/services", key: "navServices", icon: ShoppingBag },
  { href: "/admin/tiles", key: "navTiles", icon: Boxes },
  { href: "/admin/apis", key: "navApis", icon: Link2 },
  { href: "/admin/widgets", key: "navWidgets", icon: SlidersHorizontal },
  { href: "/admin/directory", key: "navDirectory", icon: Network },
  { href: "/admin/access", key: "navAccess", icon: KeyRound },
  { href: "/admin/settings", key: "navSettings", icon: Settings2 },
  { href: "/admin/audit", key: "navAudit", icon: ScrollText },
];

export function AdminChrome({
  displayName,
  username,
  children,
}: {
  displayName: string;
  username: string;
  children: React.ReactNode;
}) {
  const text = useAdminText();
  const { lang, toggleLanguage } = useLanguage();
  const pathname = usePathname();

  return (
    <div className="relative z-10 min-h-screen">
      <header className="border-b border-[var(--border)] bg-[var(--surface)]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-4">
            <BrandLogo height={40} />
            <div className="hidden border-r border-[var(--border)] pr-4 sm:block" />
            <div className="hidden sm:block">
              <div className="text-sm font-bold text-[var(--brand-deep)]">{text.panel}</div>
              <div className="text-xs text-[var(--ink-muted)]">
                {displayName} (@{username})
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" className="btn-ghost" onClick={toggleLanguage}>
              {lang === "en" ? "FA" : "EN"}
            </button>
            <ThemeToggle />
            <Link href="/" className="btn-ghost">
              <ArrowRight size={16} />
              {text.back}
            </Link>
          </div>
        </div>
      </header>

      <div className="mx-auto grid max-w-6xl gap-6 px-4 py-8 lg:grid-cols-[240px_1fr]">
        <aside className="admin-nav h-fit space-y-2 lg:sticky lg:top-6">
          {NAV.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-2 rounded-xl border border-transparent px-3 py-2.5 text-sm transition hover:bg-[var(--brand-soft)] hover:text-[var(--brand-deep)] ${
                  active ? "active" : "text-[var(--ink-muted)]"
                }`}
              >
                <Icon size={16} />
                {text[item.key]}
              </Link>
            );
          })}
        </aside>
        <div className="min-w-0">{children}</div>
      </div>
    </div>
  );
}

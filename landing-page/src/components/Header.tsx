import Link from "next/link";
import { Settings } from "lucide-react";
import type { SessionPayload } from "@/lib/session";
import { LogoutButton } from "./LogoutButton";
import { BrandLogo } from "./BrandLogo";
import { ThemeToggle } from "./ThemeToggle";

export function Header({
  session,
}: {
  session: SessionPayload;
  brandName?: string;
}) {
  return (
    <header className="relative z-10 border-b border-[var(--border)] bg-[var(--surface)]/90 backdrop-blur-md">
      <div className="flex w-full items-center justify-between gap-4 px-6 py-3 sm:px-10 lg:px-16 xl:px-20">
        <div className="flex items-center gap-3">
          <BrandLogo height={44} priority />
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          <div className="hidden text-left sm:block" dir="ltr">
            <div className="text-sm font-medium text-[var(--ink)]">
              {session.displayName}
            </div>
            <div className="text-xs text-[var(--ink-muted)]">@{session.username}</div>
          </div>
          <ThemeToggle />
          {session.isAdmin && (
            <Link href="/admin" className="btn-ghost">
              <Settings size={16} />
              <span className="hidden sm:inline">پنل ادمین</span>
            </Link>
          )}
          <LogoutButton />
        </div>
      </div>
    </header>
  );
}

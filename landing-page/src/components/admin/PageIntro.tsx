"use client";

import type { AdminText } from "./copy";
import { useAdminText } from "./useAdminText";

export function PageIntro({
  title,
  subtitle,
}: {
  title: keyof AdminText;
  subtitle: keyof AdminText;
}) {
  const text = useAdminText();
  return (
    <div>
      <h1 className="text-2xl font-bold">{text[title]}</h1>
      <p className="mt-1 text-sm text-[var(--ink-muted)]">{text[subtitle]}</p>
    </div>
  );
}

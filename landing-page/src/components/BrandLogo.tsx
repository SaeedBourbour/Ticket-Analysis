"use client";

import Link from "next/link";

type BrandLogoProps = {
  /** Kept for callers; visibility is driven by html.dark from the boot script */
  variant?: "auto" | "light" | "dark";
  href?: string | null;
  className?: string;
  priority?: boolean;
  height?: number;
};

/**
 * Light UI → black logo; dark UI → white logo.
 * Both images are in the DOM; CSS picks the visible one from html.dark
 * so the brand appears even before React hydrates.
 */
export function BrandLogo({
  href = "/",
  className = "",
  priority = false,
  height = 48,
}: BrandLogoProps) {
  const width = Math.round(height * 3.2);
  const shared = `h-auto w-auto object-contain ${className}`;
  const style = { height, width: "auto" as const, maxWidth: "100%" };

  const img = (
    <span className="inline-flex items-center" style={{ height }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/logo-black.png"
        alt="Infrastructure & Cloud Services — همراه اول"
        width={width}
        height={height}
        decoding="async"
        {...(priority ? { fetchPriority: "high" as const } : {})}
        className={`${shared} brand-logo-on-light`}
        style={style}
      />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/logo-white.png"
        alt=""
        aria-hidden="true"
        width={width}
        height={height}
        decoding="async"
        {...(priority ? { fetchPriority: "high" as const } : {})}
        className={`${shared} brand-logo-on-dark`}
        style={style}
      />
    </span>
  );

  if (!href) return img;
  return (
    <Link href={href} className="inline-flex items-center" aria-label="صفحه اصلی ICS">
      {img}
    </Link>
  );
}

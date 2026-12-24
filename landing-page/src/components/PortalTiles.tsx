import Link from "next/link";
import type { CSSProperties } from "react";
import { ExternalLink } from "lucide-react";
import { resolveIcon } from "@/lib/icons";
import type { PortalTile } from "@prisma/client";

export function PortalTiles({ tiles }: { tiles: PortalTile[] }) {
  if (!tiles.length) {
    return (
      <p className="text-[var(--ink-muted)]">
        هنوز میان‌بری تعریف نشده است. ادمین می‌تواند از پنل مدیریت آن‌ها را اضافه کند.
      </p>
    );
  }

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {tiles.map((tile, i) => {
        const Icon = resolveIcon(tile.icon);
        const className = `tile-hover glass group relative flex flex-col gap-3 rounded-2xl p-5 fade-up`;
        const style = { animationDelay: `${0.05 * i}s` } as CSSProperties;

        const content = (
          <>
            <div className="flex items-start justify-between gap-3">
              <div
                className="flex h-12 w-12 items-center justify-center rounded-xl"
                style={{ background: `${tile.color}22`, color: tile.color }}
              >
                <Icon size={24} />
              </div>
              {tile.openInNew && (
                <ExternalLink
                  size={16}
                  className="text-[var(--ink-muted)] opacity-0 transition group-hover:opacity-100"
                />
              )}
            </div>
            <div>
              <h3 className="text-lg font-semibold">{tile.title}</h3>
              {tile.description && (
                <p className="mt-1 text-sm leading-6 text-[var(--ink-muted)]">
                  {tile.description}
                </p>
              )}
            </div>
          </>
        );

        if (tile.openInNew) {
          return (
            <a
              key={tile.id}
              href={tile.href}
              target="_blank"
              rel="noopener noreferrer"
              className={className}
              style={style}
            >
              {content}
            </a>
          );
        }

        return (
          <Link key={tile.id} href={tile.href} className={className} style={style}>
            {content}
          </Link>
        );
      })}
    </div>
  );
}

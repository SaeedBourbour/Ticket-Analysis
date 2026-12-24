import { NextResponse } from 'next/server';

/** Liveness for VIP / firewall probes on Landing :80 (no auth). */
export function GET() {
  return new NextResponse('ok', {
    status: 200,
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
      'X-Health-Check': 'landing',
    },
  });
}

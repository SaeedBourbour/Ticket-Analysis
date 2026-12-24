#!/usr/bin/env python
"""Waitress entrypoint — mcatalog / ServiceManager.

Ops requirement: listen on TCP 8081 (firewall opened for clients).
If 8081 is taken, run kill_port_8081.ps1 first (do not silently switch ports
unless PORT_AUTO=1).

  .\\start_mcatalog_8081.ps1
"""
from __future__ import annotations

import os
import socket
import sys


def _port_free(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        bind_host = '' if host in ('0.0.0.0', '::', '') else host
        sock.bind((bind_host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _fallback_ports(preferred: int) -> list[int]:
    alts = [preferred, 8090, 8088, 8082, 9001, 8000, 18080]
    out: list[int] = []
    for p in alts:
        if p not in out:
            out.append(p)
    return out


def main() -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    if base_dir not in sys.path:
        sys.path.insert(0, base_dir)

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')

    # mcatalog: default 8081 so clients hit the firewall-opened port.
    host = os.environ.get('HOST', '0.0.0.0').strip() or '0.0.0.0'
    preferred = int(os.environ.get('PORT', '8081'))
    auto = os.environ.get('PORT_AUTO', '0').strip().lower() in (
        '1', 'true', 'yes', 'on',
    )
    # More threads so a few slow TAN AJAX calls cannot exhaust the pool → IIS 502.
    threads = int(os.environ.get('WAITRESS_THREADS', '16'))
    channel_timeout = int(os.environ.get('WAITRESS_CHANNEL_TIMEOUT', '90'))

    ports = _fallback_ports(preferred) if auto else [preferred]

    from waitress import serve
    from ServiceManager.wsgi import application

    last_err: OSError | None = None
    for port in ports:
        if not _port_free(host, port):
            print(f'[skip] {host}:{port} not free')
            continue

        listen = f'{host}:{port}'
        print('')
        print('================================================')
        print('  mcatalog / ServiceManager (Waitress)')
        print(f'  Listen: {listen}')
        print('  Public path prefix: /app')
        print('================================================')
        print('')
        print('Smoke test:')
        print(f'  http://127.0.0.1:{port}/app/services/')
        if host in ('0.0.0.0', ''):
            print(f'  http://<server-ip>:{port}/app/services/')
        print('')
        if port != 8081:
            print(f'[INFO] Listening on {port} (set PORT=8081 for ops firewall port).')
            print('')

        try:
            serve(
                application,
                listen=listen,
                threads=threads,
                channel_timeout=channel_timeout,
                connection_limit=int(os.environ.get('WAITRESS_CONNECTION_LIMIT', '1000')),
                cleanup_interval=int(os.environ.get('WAITRESS_CLEANUP_INTERVAL', '30')),
                ident='mcatalog-ServiceManager',
            )
            return
        except KeyboardInterrupt:
            # Ctrl+C / Stop-Process — normal shutdown, not an application error.
            print('\n[INFO] Waitress stopped (KeyboardInterrupt).')
            return
        except OSError as exc:
            last_err = exc
            winerr = getattr(exc, 'winerror', None) or getattr(exc, 'errno', None)
            print(f'[ERROR] Bind failed on {listen} ({winerr}): {exc}')
            if not auto:
                print('')
                print('Port 8081 must be free for mcatalog. On the server run AS ADMIN:')
                print('  powershell -ExecutionPolicy Bypass -File .\\kill_port_8081.ps1')
                print('  .\\start_mcatalog_8081.ps1')
                print('')
                print('If PID is 4 (System), IIS holds the port — kill script removes the :8081 binding.')
                raise SystemExit(1) from exc
            print('       PORT_AUTO=1 → trying next port...')

    print('[ERROR] No port available.', 'last=', last_err)
    raise SystemExit(1)


if __name__ == '__main__':
    main()

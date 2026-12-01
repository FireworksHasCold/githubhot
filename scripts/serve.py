"""Serve the static app using only Python's standard library."""
import argparse
import errno
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False


def main():
    parser = argparse.ArgumentParser(description='GitHub Hot Daily 本地预览')
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--no-open', action='store_true')
    args = parser.parse_args()
    docs_dir = str(Path(__file__).resolve().parents[1] / 'docs')
    handler = partial(SimpleHTTPRequestHandler, directory=docs_dir)
    try:
        server = LocalServer(('127.0.0.1', args.port), handler)
    except OSError as exc:
        if exc.errno in (errno.EADDRINUSE, 10048):
            print(
                f'端口 {args.port} 已被占用。可能预览服务已在运行，可尝试访问 http://127.0.0.1:{args.port}/ '
                f'或改用其他端口：python scripts/serve.py --port {args.port + 1}',
                file=sys.stderr,
            )
            return 1
        raise
    with server:
        url = f'http://127.0.0.1:{args.port}/'
        print('本地预览：' + url, flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

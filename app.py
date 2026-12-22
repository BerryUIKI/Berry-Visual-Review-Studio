#!/usr/bin/env python3
"""Launch Berry Visual Review Studio against the local visual studio exports."""

from __future__ import annotations

import argparse
import os
import socket
import threading
import webbrowser
from pathlib import Path

from bvrs.server import VERSION, make_server

REPO_ROOT = Path(__file__).resolve().parent
WORKSPACE_ROOT = REPO_ROOT.parent
DEFAULT_EXPORTS = WORKSPACE_ROOT / "berry-ai-visual-studio" / "03-assets" / "exports"
DEFAULT_DATA = REPO_ROOT / ".local"


def _free_port(host: str, start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
            except OSError:
                continue
            return port
    return start


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Berry Visual Review Studio local server")
    parser.add_argument("--exports", default=os.environ.get("BVRS_EXPORTS", str(DEFAULT_EXPORTS)),
                        help="visual studio exports directory (default: sibling berry-ai-visual-studio exports)")
    parser.add_argument("--data-dir", default=os.environ.get("BVRS_DATA_DIR", str(DEFAULT_DATA)),
                        help="local state directory (ignored by Git)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-open", action="store_true", help="do not open the browser automatically")
    args = parser.parse_args(argv)

    exports = Path(args.exports)
    exports_available = exports.is_dir()

    port = args.port if args.port == 0 else _free_port(args.host, args.port)
    server = make_server(exports, args.data_dir, args.host, port)
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}/"
    print(f"Berry Visual Review Studio v{VERSION}")
    if exports_available:
        print(f"素材目录: {exports}")
    else:
        print(f"素材目录暂不存在: {exports}")
        print("等待模式：工作台仍可打开并接收待审提交；目录出现后点击 ↻ 重新扫描。")
    print(f"本地地址: {url}")
    print("按 Ctrl+C 停止。")
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
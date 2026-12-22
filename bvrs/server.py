"""HTTP server and JSON API for Berry Visual Review Studio."""

from __future__ import annotations

import json
import mimetypes
import re
from datetime import datetime
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .accounts import COOKIE_NAME, AccountError, AccountStore
from .library import resolve_media_path, scan_library
from .report import build_markdown, build_report
from .store import ReviewStore
from .submissions import SubmissionStore

VERSION = "0.2.0"
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
REPORT_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
MAX_BODY_BYTES = 1 << 20
MAX_SUBMISSION_BODY_BYTES = 96 * 1024 * 1024

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


class ReviewHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, exports_root, data_dir):
        self.exports_root = Path(exports_root).resolve()
        self.data_dir = Path(data_dir).resolve()
        self.reports_dir = self.data_dir / "reports"
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.submissions_dir = self.data_dir / "submissions"
        self.submissions = SubmissionStore(self.submissions_dir)
        self.accounts = AccountStore(self.data_dir)
        self.store = ReviewStore(self.data_dir / "review-state.json")
        super().__init__(server_address, ReviewHandler)

    def library(self):
        return scan_library(self.exports_root, self.submissions_dir)


class ReviewHandler(BaseHTTPRequestHandler):
    server_version = f"BerryVisualReviewStudio/{VERSION}"
    protocol_version = "HTTP/1.1"

    # -- response helpers -------------------------------------------------
    def _send_bytes(self, data: bytes, content_type: str, status: int = 200, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for name, value in extra_headers.items():
                self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_json(self, payload, status: int = 200, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send_bytes(body, "application/json; charset=utf-8", status, headers)

    def _send_error_json(self, status: int, message: str):
        self._send_json({"error": message}, status)

    def _read_json(self, max_bytes=MAX_BODY_BYTES):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("invalid Content-Length")
        if length <= 0:
            return {}
        if length > max_bytes:
            raise ValueError("request body too large")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("invalid JSON body")
        if not isinstance(payload, dict):
            raise ValueError("JSON body must be an object")
        return payload

    # -- auth helpers -----------------------------------------------------
    def _viewer(self):
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
        except CookieError:
            return None
        morsel = cookie.get(COOKIE_NAME)
        if not morsel:
            return None
        return self.server.accounts.account_for_token(morsel.value)

    def _session_payload(self, viewer):
        return {
            "authenticated": bool(viewer),
            "user": viewer,
            "hasAccounts": self.server.accounts.has_accounts(),
        }

    def _require_viewer(self):
        viewer = self._viewer()
        if not viewer:
            self._send_error_json(HTTPStatus.UNAUTHORIZED, "请先登录审阅账号")
        return viewer

    # -- HTTP verbs --------------------------------------------------------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path

        if route in ("/", "/index.html"):
            return self._serve_web_file("index.html")
        if route in ("/app.js", "/styles.css", "/favicon.svg"):
            return self._serve_web_file(route.lstrip("/"))
        if route == "/api/auth/session":
            return self._send_json(self._session_payload(self._viewer()))
        if route == "/api/library":
            try:
                return self._send_json(self.server.library())
            except FileNotFoundError as exc:
                return self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
        if route == "/api/submissions":
            return self._send_json({"submissions": self.server.submissions.list()})
        if route == "/api/state":
            return self._send_json(self.server.store.snapshot(self._viewer()))
        if route == "/api/report":
            query = parse_qs(parsed.query)
            fmt = (query.get("format") or ["json"])[0]
            download = (query.get("download") or ["0"])[0] in ("1", "true")
            try:
                library = self.server.library()
            except FileNotFoundError as exc:
                return self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
            report = build_report(library, self.server.store.report_snapshot())
            if fmt == "md":
                data = build_markdown(report).encode("utf-8")
                ctype = CONTENT_TYPES[".md"]
                name = "bvrs-review-report.md"
            else:
                data = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
                ctype = CONTENT_TYPES[".json"]
                name = "bvrs-review-report.json"
            headers = {"Cache-Control": "no-store"}
            if download:
                headers["Content-Disposition"] = f'attachment; filename="{name}"'
            return self._send_bytes(data, ctype, 200, headers)
        if route.startswith("/files/"):
            return self._serve_media(route[len("/files/"):])
        if route.startswith("/submission-files/"):
            return self._serve_submission_media(route[len("/submission-files/"):])
        if route.startswith("/reports/"):
            return self._serve_report_file(route[len("/reports/"):])
        return self._send_error_json(HTTPStatus.NOT_FOUND, "not found")

    def do_POST(self):
        route = urlparse(self.path).path
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if route.startswith("/api/") and content_type != "application/json":
            return self._send_error_json(HTTPStatus.BAD_REQUEST, "Content-Type must be application/json")
        limit = MAX_SUBMISSION_BODY_BYTES if route == "/api/submissions" else MAX_BODY_BYTES
        try:
            payload = self._read_json(limit)
        except ValueError as exc:
            return self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))

        if route == "/api/auth/register":
            try:
                account = self.server.accounts.register(
                    payload.get("username"),
                    payload.get("displayName"),
                    payload.get("password"),
                )
            except (AccountError, ValueError) as exc:
                return self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            token = self.server.accounts.issue_token(account["id"])
            extra = {"Set-Cookie": self.server.accounts.session_cookie(token)}
            return self._send_json(self._session_payload(account), 201, extra)

        if route == "/api/auth/login":
            account = self.server.accounts.authenticate(
                payload.get("username"),
                payload.get("password"),
            )
            if not account:
                return self._send_error_json(HTTPStatus.UNAUTHORIZED, "账号名或密码错误")
            token = self.server.accounts.issue_token(account["id"])
            extra = {"Set-Cookie": self.server.accounts.session_cookie(token)}
            return self._send_json(self._session_payload(account), 200, extra)

        if route == "/api/auth/logout":
            extra = {"Set-Cookie": self.server.accounts.clear_cookie()}
            return self._send_json(
                {"authenticated": False, "user": None, "hasAccounts": self.server.accounts.has_accounts()},
                200,
                extra,
            )

        if route == "/api/submissions":
            try:
                submission = self.server.submissions.create(payload)
                library = self.server.library()
            except ValueError as exc:
                return self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            set_id = f"submissions/{submission['id']}"
            review_set = next((s for s in library["sets"] if s["id"] == set_id), None)
            return self._send_json({"submission": submission, "set": review_set}, 201)

        if route.startswith("/api/review/"):
            viewer = self._require_viewer()
            if not viewer:
                return
            try:
                if route == "/api/review/note":
                    state = self.server.store.set_item_note(
                        payload.get("setId"),
                        payload.get("itemId"),
                        payload.get("body", ""),
                        viewer,
                    )
                    return self._send_json({"set": state})
                if route == "/api/review/annotation":
                    annotation = payload.get("annotation")
                    body = payload.get("body", payload.get("comment"))
                    result = self.server.store.add_annotation(
                        payload.get("setId"),
                        payload.get("itemId"),
                        body,
                        annotation,
                        viewer,
                    )
                    return self._send_json(result)
                if route == "/api/review/comment/delete":
                    state = self.server.store.delete_comment(payload.get("commentId"), viewer)
                    return self._send_json({"set": state})
                if route == "/api/review/discard":
                    state = self.server.store.discard_pending(payload.get("setId"), viewer)
                    return self._send_json({"set": state})
                if route == "/api/review/submit":
                    result = self.server.store.submit_review(
                        payload.get("setId"),
                        payload.get("event"),
                        payload.get("summary", ""),
                        viewer,
                    )
                    return self._send_json(result)
            except KeyError as exc:
                return self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
            except PermissionError as exc:
                return self._send_error_json(HTTPStatus.FORBIDDEN, str(exc))
            except (ValueError, TypeError) as exc:
                return self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return self._send_error_json(HTTPStatus.NOT_FOUND, "not found")

        if route == "/api/export":
            try:
                library = self.server.library()
            except FileNotFoundError as exc:
                return self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
            report = build_report(library, self.server.store.report_snapshot())
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            md = build_markdown(report)
            files = []
            for kind, suffix, content in (
                ("markdown", ".md", md),
                ("json", ".json", json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
            ):
                stem = f"review-{stamp}{suffix}"
                (self.server.reports_dir / stem).write_text(content, encoding="utf-8")
                (self.server.reports_dir / f"review-latest{suffix}").write_text(content, encoding="utf-8")
                files.append({"kind": kind, "name": stem, "url": f"/reports/{stem}"})
            return self._send_json(
                {
                    "generatedAt": report["generatedAt"],
                    "summary": report["summary"],
                    "files": files,
                    "latest": {
                        "markdown": "/reports/review-latest.md",
                        "json": "/reports/review-latest.json",
                    },
                    "markdown": md,
                }
            )

        return self._send_error_json(HTTPStatus.NOT_FOUND, "not found")

    # -- static / media ----------------------------------------------------
    def _serve_web_file(self, name: str):
        path = (WEB_DIR / name).resolve()
        try:
            path.relative_to(WEB_DIR.resolve())
        except ValueError:
            return self._send_error_json(HTTPStatus.NOT_FOUND, "not found")
        if not path.is_file():
            return self._send_error_json(HTTPStatus.NOT_FOUND, "not found")
        ctype = CONTENT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        headers = {"Cache-Control": "no-cache"}
        return self._send_bytes(path.read_bytes(), ctype, 200, headers)

    def _serve_media(self, encoded: str):
        relative = unquote(encoded)
        path = resolve_media_path(self.server.exports_root, relative)
        if path is None:
            return self._send_error_json(HTTPStatus.NOT_FOUND, "asset not found")
        ctype = CONTENT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        headers = {"Cache-Control": "private, max-age=30"}
        return self._send_bytes(path.read_bytes(), ctype, 200, headers)

    def _serve_submission_media(self, encoded: str):
        parts = encoded.split("/")
        if len(parts) != 2:
            return self._send_error_json(HTTPStatus.NOT_FOUND, "asset not found")
        submission_id, filename = unquote(parts[0]), unquote(parts[1])
        path = self.server.submissions.resolve_file(submission_id, filename)
        if path is None:
            return self._send_error_json(HTTPStatus.NOT_FOUND, "asset not found")
        ctype = CONTENT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        headers = {"Cache-Control": "private, max-age=30"}
        return self._send_bytes(path.read_bytes(), ctype, 200, headers)

    def _serve_report_file(self, encoded: str):
        name = unquote(encoded)
        if not REPORT_NAME.match(name):
            return self._send_error_json(HTTPStatus.NOT_FOUND, "report not found")
        path = (self.server.reports_dir / name).resolve()
        if path.parent != self.server.reports_dir.resolve() or not path.is_file():
            return self._send_error_json(HTTPStatus.NOT_FOUND, "report not found")
        ctype = CONTENT_TYPES.get(path.suffix.lower()) or "application/octet-stream"
        headers = {
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{name}"',
        }
        return self._send_bytes(path.read_bytes(), ctype, 200, headers)

    def log_message(self, format, *args):  # noqa: A002 - keep server output quiet
        pass


def make_server(exports_root, data_dir, host="127.0.0.1", port=8787) -> ReviewHTTPServer:
    return ReviewHTTPServer((host, port), exports_root, data_dir)

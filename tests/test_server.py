import base64
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen
from http.cookiejar import CookieJar

from bvrs.server import make_server


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.exports = root / "exports"
        self.data_dir = root / "data"
        folder = self.exports / "huayuqi" / "Demo-WeChat-v1"
        stickers = folder / "upload" / "stickers"
        stickers.mkdir(parents=True)
        (stickers / "01-第一张.png").write_bytes(b"fake-png-1")
        (stickers / "02-第二张.png").write_bytes(b"fake-png-2")
        (folder / "preview.png").write_bytes(b"preview")
        (folder / "upload" / "专辑文案.txt").write_text("文案", encoding="utf-8")

        self.server = make_server(self.exports, self.data_dir, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.cookies = CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.cookies.clear()
        self.tmp.cleanup()

    def request(self, path, method="GET", payload=None):
        data = None
        headers = {"Content-Type": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        req = Request(self.base + path, data=data, headers=headers, method=method)
        with self.opener.open(req) as res:
            return res.status, res.headers, res.read()

    def register(self, username="alice", display_name="小艾", password="secret123"):
        status, _, body = self.request(
            "/api/auth/register",
            "POST",
            {"username": username, "displayName": display_name, "password": password},
        )
        self.assertEqual(status, 201)
        return json.loads(body)

    def logout(self):
        self.request("/api/auth/logout", "POST", {})

    def login(self, username="alice", password="secret123"):
        status, _, body = self.request(
            "/api/auth/login",
            "POST",
            {"username": username, "password": password},
        )
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_library_media_state_and_auth_gate(self):
        status, _, body = self.request("/api/library")
        self.assertEqual(status, 200)
        library = json.loads(body)
        self.assertEqual(len(library["sets"]), 1)
        review_set = library["sets"][0]
        self.assertEqual(review_set["itemCount"], 2)
        item = review_set["items"][0]
        self.assertEqual(item["title"], "第一张")
        self.assertTrue(item["url"].startswith("/files/"))

        status, headers, body = self.request(item["url"])
        self.assertEqual(status, 200)
        self.assertEqual(body, b"fake-png-1")
        self.assertEqual(headers["Content-Type"], "image/png")

        with self.assertRaises(HTTPError) as ctx:
            self.request("/files/" + quote("../preview.png"))
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

        status, _, body = self.request("/api/auth/session")
        self.assertEqual(status, 200)
        session = json.loads(body)
        self.assertFalse(session["authenticated"])
        self.assertFalse(session["hasAccounts"])

        status, _, body = self.request("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"version": 2, "viewerId": None, "sets": {}})

        with self.assertRaises(HTTPError) as ctx:
            self.request(
                "/api/review/note",
                "POST",
                {"setId": review_set["id"], "itemId": "01", "body": "未登录"},
            )
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

    def test_register_review_submit_logout_and_report(self):
        session = self.register()
        self.assertTrue(session["authenticated"])
        self.assertEqual(session["user"]["displayName"], "小艾")

        status, _, body = self.request("/api/auth/session")
        self.assertTrue(json.loads(body)["authenticated"])

        set_id = "huayuqi/Demo-WeChat-v1"
        status, _, body = self.request(
            "/api/review/note",
            "POST",
            {"setId": set_id, "itemId": "01", "body": "手指多了一根"},
        )
        self.assertEqual(status, 200)
        state = json.loads(body)["set"]
        self.assertEqual(state["pendingReview"]["reviewer"]["displayName"], "小艾")

        status, _, body = self.request(
            "/api/review/annotation",
            "POST",
            {
                "setId": set_id,
                "itemId": "01",
                "body": "这里颜色偏暗",
                "annotation": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2, "shape": "rect"},
            },
        )
        self.assertEqual(status, 200)
        annotation = json.loads(body)["comment"]
        self.assertEqual(annotation["kind"], "annotation")

        status, _, body = self.request(
            "/api/review/submit",
            "POST",
            {"setId": set_id, "event": "REQUEST_CHANGES", "summary": "先改两处"},
        )
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["review"]["state"], "submitted")
        self.assertEqual(result["review"]["reviewer"]["username"], "alice")
        self.assertEqual(result["set"]["reviewState"], "changes")
        self.assertIsNone(result["set"]["pendingReview"])

        _, _, body = self.request("/api/state")
        state = json.loads(body)
        set_state = state["sets"][set_id]
        self.assertEqual(set_state["reviewState"], "changes")
        self.assertEqual(len(set_state["reviews"]), 1)
        self.assertIsNone(set_state["pendingReview"])

        _, _, body = self.request("/api/report?format=json")
        report = json.loads(body)
        self.assertEqual(report["schema"], 2)
        self.assertEqual(report["summary"]["changesSets"], 1)
        self.assertEqual(report["summary"]["reviews"], 1)
        self.assertEqual(report["summary"]["comments"], 2)
        self.assertEqual(report["summary"]["annotations"], 1)
        report_item = report["sets"][0]["items"][0]
        self.assertEqual(len(report_item["comments"]), 2)
        self.assertEqual(report["sets"][0]["latestReview"]["reviewer"]["displayName"], "小艾")

        _, _, body = self.request("/api/report?format=md")
        md = body.decode("utf-8")
        self.assertIn("## 待修改清单", md)
        self.assertIn("手指多了一根", md)
        self.assertIn("@alice", md)

        self.logout()
        _, _, body = self.request("/api/state")
        self.assertEqual(json.loads(body)["viewerId"], None)
        with self.assertRaises(HTTPError) as ctx:
            self.request("/api/review/note", "POST", {"setId": set_id, "itemId": "01", "body": "x"})
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        with self.assertRaises(HTTPError) as ctx:
            self.login("alice", "wrong-password")
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()
        self.login()

    def test_pending_review_isolation_and_discard(self):
        set_id = "huayuqi/Demo-WeChat-v1"
        self.register("alice", "小艾")
        _, _, body = self.request(
            "/api/review/annotation",
            "POST",
            {
                "setId": set_id,
                "itemId": "01",
                "body": "小艾的草稿批注",
                "annotation": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
            },
        )
        alice_comment_id = json.loads(body)["comment"]["id"]
        self.logout()

        self.register("bob", "小博")
        _, _, body = self.request("/api/state")
        bob_state = json.loads(body)["sets"].get(set_id)
        self.assertIsNone(bob_state)
        with self.assertRaises(HTTPError) as ctx:
            self.request("/api/review/comment/delete", "POST", {"commentId": alice_comment_id})
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

        self.request(
            "/api/review/note",
            "POST",
            {"setId": set_id, "itemId": "02", "body": "小博的草稿"},
        )
        _, _, body = self.request(
            "/api/review/submit",
            "POST",
            {"setId": set_id, "event": "COMMENT", "summary": "先记一条评论"},
        )
        self.assertEqual(json.loads(body)["set"]["reviewState"], "commented")
        self.logout()

        self.login("alice")
        _, _, body = self.request("/api/state")
        alice_state = json.loads(body)["sets"][set_id]
        self.assertIsNotNone(alice_state["pendingReview"])
        self.assertEqual(len(alice_state["reviews"]), 1)
        self.assertEqual(alice_state["reviews"][0]["reviewer"]["username"], "bob")
        # Alice cannot delete Bob's submitted comment.
        bob_comment_id = alice_state["reviews"][0]["comments"][0]["id"]
        with self.assertRaises(HTTPError) as ctx:
            self.request("/api/review/comment/delete", "POST", {"commentId": bob_comment_id})
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()
        self.request("/api/review/discard", "POST", {"setId": set_id})
        _, _, body = self.request("/api/state")
        self.assertIsNone(json.loads(body)["sets"][set_id]["pendingReview"])

    def test_submission_api_ingests_pending_images(self):
        png_bytes = b"fake-png-submission"
        payload = {
            "title": "AI 新表情包",
            "ip": "huayuqi",
            "description": "用于自动入库测试",
            "submitter": {"name": "Codex", "kind": "ai", "tool": "generator"},
            "files": [
                {"name": "01-第一张.png", "data": "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")},
                {"name": "02-第二张.png", "data": base64.b64encode(b"fake-png-2").decode("ascii")},
            ],
        }
        status, _, body = self.request("/api/submissions", "POST", payload)
        self.assertEqual(status, 201)
        result = json.loads(body)
        submission = result["submission"]
        review_set = result["set"]
        self.assertEqual(submission["submitter"]["kind"], "ai")
        self.assertEqual(review_set["ipLabel"], "待审提交")
        self.assertEqual(review_set["itemCount"], 2)
        self.assertEqual(review_set["submission"]["targetIpLabel"], "花雨琦")
        self.assertTrue(review_set["items"][0]["url"].startswith("/submission-files/"))

        status, headers, content = self.request(review_set["items"][0]["url"])
        self.assertEqual(status, 200)
        self.assertEqual(content, png_bytes)
        self.assertEqual(headers["Content-Type"], "image/png")

        _, _, body = self.request("/api/library")
        library = json.loads(body)
        submitted = [s for s in library["sets"] if s["id"].startswith("submissions/")]
        self.assertEqual(len(submitted), 1)
        self.assertEqual(library["ips"][0]["label"], "待审提交")

        _, _, body = self.request("/api/submissions")
        listed = json.loads(body)["submissions"]
        self.assertEqual(listed[0]["id"], submission["id"])

        with self.assertRaises(HTTPError) as ctx:
            self.request(
                "/api/submissions",
                "POST",
                {"title": "bad", "submitter": {"name": "x", "kind": "robot"}, "files": []},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

    def test_export_writes_reports(self):
        set_id = "huayuqi/Demo-WeChat-v1"
        self.register()
        self.request(
            "/api/review/note",
            "POST",
            {"setId": set_id, "itemId": "02", "body": "第二张要改"},
        )
        self.request(
            "/api/review/submit",
            "POST",
            {"setId": set_id, "event": "APPROVE", "summary": "整体通过"},
        )
        status, _, body = self.request("/api/export", "POST", {})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["summary"]["approvedSets"], 1)
        self.assertEqual(result["summary"]["comments"], 1)
        self.assertEqual(len(result["files"]), 2)
        self.assertIn("## 已通过", result["markdown"])
        for file in result["files"]:
            self.assertTrue((self.data_dir / "reports" / file["name"]).is_file())
            status, headers, content = self.request(file["url"])
            self.assertEqual(status, 200)
            self.assertIn("attachment", headers["Content-Disposition"])
            self.assertTrue(content)

    def test_server_starts_without_exports_and_picks_them_up_later(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exports = root / "missing-exports"
            data_dir = root / "data"
            server = make_server(exports, data_dir, "127.0.0.1", 0)
            base = f"http://127.0.0.1:{server.server_address[1]}"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(base + "/api/library") as res:
                    library = json.loads(res.read())
                self.assertFalse(library["exportsAvailable"])
                self.assertEqual(library["sets"], [])

                folder = exports / "huayuqi" / "Late-Set"
                stickers = folder / "upload" / "stickers"
                stickers.mkdir(parents=True)
                (stickers / "01-迟到素材.png").write_bytes(b"late-png")

                with urlopen(base + "/api/library") as res:
                    library = json.loads(res.read())
                self.assertTrue(library["exportsAvailable"])
                self.assertEqual(len(library["sets"]), 1)
                self.assertEqual(library["sets"][0]["name"], "Late-Set")

                with urlopen(base + "/api/report?format=json") as res:
                    report = json.loads(res.read())
                self.assertEqual(report["summary"]["sets"], 1)
                self.assertEqual(report["summary"]["unreviewedSets"], 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_bad_requests(self):
        self.register()
        with self.assertRaises(HTTPError) as ctx:
            self.request(
                "/api/review/submit",
                "POST",
                {"setId": "huayuqi/Demo-WeChat-v1", "event": "REJECT", "summary": "x"},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        with self.assertRaises(HTTPError) as ctx:
            self.request("/api/nope")
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

        req = Request(
            self.base + "/api/review/note",
            data=b"{not json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            self.opener.open(req)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        req = Request(
            self.base + "/api/review/note",
            data=b"{}",
            headers={"Content-Type": "text/plain"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            self.opener.open(req)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()


if __name__ == "__main__":
    unittest.main()

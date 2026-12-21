import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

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
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def request(self, path, method="GET", payload=None):
        data = None
        headers = {"Content-Type": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        req = Request(self.base + path, data=data, headers=headers, method=method)
        with urlopen(req) as res:
            return res.status, res.headers, res.read()

    def test_library_state_and_media(self):
        status, _, body = self.request("/api/library")
        self.assertEqual(status, 200)
        library = json.loads(body)
        self.assertEqual(len(library["sets"]), 1)
        review_set = library["sets"][0]
        self.assertEqual(review_set["itemCount"], 2)
        self.assertEqual(review_set["items"][0]["title"], "第一张")

        _, _, body = self.request("/api/state")
        self.assertEqual(json.loads(body), {"version": 1, "items": {}})

        rel = review_set["items"][0]["path"]
        status, headers, body = self.request("/files/" + quote(rel))
        self.assertEqual(status, 200)
        self.assertEqual(body, b"fake-png-1")
        self.assertEqual(headers["Content-Type"], "image/png")

        with self.assertRaises(HTTPError) as ctx:
            self.request("/files/" + quote("../preview.png"))
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

        status, _, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("Berry Visual Review Studio", body.decode("utf-8"))

    def test_review_item_and_annotation_flow(self):
        key = "huayuqi/Demo-WeChat-v1::01"
        status, _, body = self.request("/api/item", "POST", {"key": key, "status": "changes"})
        self.assertEqual(status, 200)
        item = json.loads(body)["item"]
        self.assertEqual(item["status"], "changes")
        self.assertEqual(item["history"][-1]["to"], "changes")

        _, _, body = self.request("/api/item", "POST", {"key": key, "note": "手指多了一根"})
        self.assertEqual(json.loads(body)["item"]["note"], "手指多了一根")

        _, _, body = self.request(
            "/api/item/annotation",
            "POST",
            {"key": key, "annotation": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2, "comment": "左手", "shape": "rect"}},
        )
        annotation = json.loads(body)["annotation"]
        self.assertEqual(annotation["comment"], "左手")

        with self.assertRaises(HTTPError) as ctx:
            self.request(
                "/api/item/annotation",
                "POST",
                {"key": key, "annotation": {"x": 0.9, "y": 0.2, "w": 0.3, "h": 0.2, "comment": "越界"}},
            )
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        _, _, body = self.request("/api/report?format=json")
        report = json.loads(body)
        self.assertEqual(report["summary"]["changes"], 1)
        self.assertEqual(report["summary"]["annotations"], 1)
        report_item = report["sets"][0]["items"][0]
        self.assertEqual(report_item["note"], "手指多了一根")
        self.assertEqual(len(report_item["annotations"]), 1)

        _, _, body = self.request("/api/report?format=md")
        md = body.decode("utf-8")
        self.assertIn("## 待修改清单", md)
        self.assertIn("手指多了一根", md)

        _, _, body = self.request(
            "/api/item/annotation/delete",
            "POST",
            {"key": key, "annotationId": annotation["id"]},
        )
        self.assertEqual(json.loads(body)["item"]["annotations"], [])

    def test_export_writes_reports(self):
        key = "huayuqi/Demo-WeChat-v1::02"
        self.request("/api/item", "POST", {"key": key, "status": "approved"})
        status, _, body = self.request("/api/export", "POST", {})
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["summary"]["approved"], 1)
        self.assertEqual(len(result["files"]), 2)
        self.assertIn("Berry Visual Review Studio", result["markdown"])
        for file in result["files"]:
            self.assertTrue((self.data_dir / "reports" / file["name"]).is_file())
            status, headers, content = self.request(file["url"])
            self.assertEqual(status, 200)
            self.assertIn("attachment", headers["Content-Disposition"])
            self.assertTrue(content)

    def test_bad_requests(self):
        with self.assertRaises(HTTPError) as ctx:
            self.request("/api/item", "POST", {"key": "x", "status": "nope"})
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        with self.assertRaises(HTTPError) as ctx:
            self.request("/api/nope")
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

        req = Request(self.base + "/api/item", data=b"{not json", headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()


if __name__ == "__main__":
    unittest.main()

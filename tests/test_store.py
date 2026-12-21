import tempfile
import unittest
from pathlib import Path

from bvrs.report import build_markdown, build_report
from bvrs.store import ReviewStore, default_item


class StoreTests(unittest.TestCase):
    def test_update_status_note_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            key = "huayuqi/Demo::01"
            self.assertEqual(store.get_item(key), default_item())

            item = store.update_item(key, status="approved")
            self.assertEqual(item["status"], "approved")
            self.assertEqual(len(item["history"]), 1)
            self.assertEqual(item["history"][0]["to"], "approved")
            self.assertTrue(item["updatedAt"])

            item = store.update_item(key, note="换个颜色")
            self.assertEqual(item["note"], "换个颜色")
            self.assertEqual(len(item["history"]), 1)

            item = store.update_item(key, status="changes")
            self.assertEqual([h["to"] for h in item["history"]], ["approved", "changes"])

            reloaded = ReviewStore(Path(tmp) / "state.json")
            self.assertEqual(reloaded.get_item(key)["status"], "changes")
            self.assertEqual(reloaded.get_item(key)["note"], "换个颜色")

    def test_invalid_status_and_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            with self.assertRaises(ValueError):
                store.update_item("k", status="bogus")
            with self.assertRaises(ValueError):
                store.update_item("k", note=123)
            with self.assertRaises(ValueError):
                store.update_item("", status="approved")

    def test_annotations(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            key = "huayuqi/Demo::01"
            result = store.add_annotation(key, 0.1, 0.2, 0.3, 0.1, "  左手指数量不对 ")
            annotation = result["annotation"]
            self.assertEqual(annotation["comment"], "左手指数量不对")
            self.assertEqual(len(annotation["id"]), 8)
            self.assertEqual(len(result["item"]["annotations"]), 1)

            for bad in [
                (0.9, 0.1, 0.2, 0.1, "x"),
                (-0.1, 0.1, 0.2, 0.1, "x"),
                (0.1, 0.1, 0, 0.1, "x"),
                (0.1, 0.1, 0.2, 0.1, "   "),
            ]:
                with self.assertRaises(ValueError):
                    store.add_annotation(key, *bad)
            with self.assertRaises(ValueError):
                store.add_annotation(key, 0.1, 0.1, 0.2, 0.1, "ok", shape="circle")

            remaining = store.delete_annotation(key, annotation["id"])
            self.assertEqual(remaining["annotations"], [])
            with self.assertRaises(KeyError):
                store.delete_annotation(key, annotation["id"])
            with self.assertRaises(KeyError):
                store.delete_annotation("unknown", "abc")


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.library = {
            "exportsRoot": "/tmp/exports",
            "ips": [{"key": "huayuqi", "label": "花雨琦"}],
            "sets": [
                {
                    "id": "huayuqi/Demo",
                    "ip": "huayuqi",
                    "ipLabel": "花雨琦",
                    "name": "Demo",
                    "revisionBase": "huayuqi/Demo",
                    "itemCount": 2,
                    "items": [
                        {"id": "01", "number": 1, "title": "第一张", "name": "01-第一张.png", "path": "huayuqi/Demo/upload/stickers/01-第一张.png", "sha256": "a" * 64},
                        {"id": "02", "number": 2, "title": "第二张", "name": "02-第二张.png", "path": "huayuqi/Demo/upload/stickers/02-第二张.png", "sha256": "b" * 64},
                    ],
                    "extras": [],
                    "caption": "",
                    "preview": None,
                    "related": [],
                }
            ],
        }
        self.state = {
            "items": {
                "huayuqi/Demo::01": {
                    "status": "changes",
                    "note": "手指多了一根",
                    "annotations": [
                        {"id": "abc12345", "shape": "rect", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.25, "comment": "这里", "createdAt": "2026-12-21T18:00:00+08:00"}
                    ],
                    "updatedAt": "2026-12-21T18:00:00+08:00",
                }
            }
        }

    def test_report_counts_and_content(self):
        report = build_report(self.library, self.state)
        self.assertEqual(report["summary"]["items"], 2)
        self.assertEqual(report["summary"]["changes"], 1)
        self.assertEqual(report["summary"]["unreviewed"], 1)
        self.assertEqual(report["summary"]["annotations"], 1)
        md = build_markdown(report)
        self.assertIn("## 待修改清单", md)
        self.assertIn("01 · 第一张", md)
        self.assertIn("手指多了一根", md)
        self.assertIn("批注（区域 x=10%, y=20%, w=30%, h=25%）：这里", md)
        self.assertIn("### 花雨琦 · Demo", md)
        self.assertNotIn("02 · 第二张", md)


if __name__ == "__main__":
    unittest.main()

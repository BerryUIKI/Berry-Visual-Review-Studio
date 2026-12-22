import tempfile
import unittest
from pathlib import Path

from bvrs.report import build_markdown, build_report
from bvrs.store import ReviewStore

ALICE = {"id": "usr-alice", "username": "alice", "displayName": "小艾"}
BOB = {"id": "usr-bob", "username": "bob", "displayName": "小博"}


class StoreTests(unittest.TestCase):
    def test_pending_note_annotation_and_submit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            set_id = "huayuqi/Demo"
            state = store.set_item_note(set_id, "01", "手指多了一根", ALICE)
            pending = state["pendingReview"]
            self.assertEqual(pending["reviewer"]["displayName"], "小艾")
            self.assertEqual(len(pending["comments"]), 1)

            state = store.set_item_note(set_id, "01", "左手手指数量不对", ALICE)
            pending = state["pendingReview"]
            self.assertEqual(len(pending["comments"]), 1)
            self.assertEqual(pending["comments"][0]["body"], "左手手指数量不对")

            result = store.add_annotation(
                set_id,
                "01",
                "这里颜色偏暗",
                {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.2},
                ALICE,
            )
            self.assertEqual(result["set"]["pendingReview"]["comments"][-1]["kind"], "annotation")
            comment_id = result["comment"]["id"]

            result = store.submit_review(set_id, "REQUEST_CHANGES", "先改这两处", ALICE)
            review = result["review"]
            self.assertEqual(review["state"], "submitted")
            self.assertEqual(review["event"], "REQUEST_CHANGES")
            self.assertEqual(review["reviewer"]["username"], "alice")
            self.assertTrue(review["submittedAt"])
            self.assertEqual(result["set"]["reviewState"], "changes")
            self.assertEqual(result["set"]["pendingReview"], None)
            self.assertEqual(len(result["set"]["reviews"]), 1)

            # Submitted comments are immutable and cannot be deleted.
            with self.assertRaises(ValueError):
                store.delete_comment(comment_id, ALICE)

            reloaded = ReviewStore(Path(tmp) / "state.json")
            persisted = reloaded.get_set_state(set_id, ALICE)
            self.assertEqual(persisted["reviewState"], "changes")
            self.assertEqual(len(persisted["reviews"]), 1)
            self.assertEqual(persisted["latestReview"]["summary"], "先改这两处")

    def test_pending_reviews_are_private_per_reviewer(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            set_id = "huayuqi/Demo"
            store.set_item_note(set_id, "01", "仅小艾可见", ALICE)

            alice_state = store.get_set_state(set_id, ALICE)
            bob_state = store.get_set_state(set_id, BOB)
            self.assertIsNotNone(alice_state["pendingReview"])
            self.assertIsNone(bob_state["pendingReview"])
            self.assertEqual(bob_state["reviews"], [])

            store.submit_review(set_id, "COMMENT", "公开评论", ALICE)
            bob_state = store.get_set_state(set_id, BOB)
            self.assertEqual(bob_state["reviewState"], "commented")
            self.assertEqual(bob_state["reviews"][0]["summary"], "公开评论")

            store.set_item_note(set_id, "01", "小博草稿", BOB)
            discarded = store.discard_pending(set_id, BOB)
            self.assertIsNone(discarded["pendingReview"])
            self.assertEqual(len(discarded["reviews"]), 1)

    def test_annotation_validation_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            set_id = "huayuqi/Demo"
            for bad in [
                {"x": 0.9, "y": 0.1, "w": 0.2, "h": 0.1},
                {"x": -0.1, "y": 0.1, "w": 0.2, "h": 0.1},
                {"x": 0.1, "y": 0.1, "w": 0, "h": 0.1},
            ]:
                with self.assertRaises(ValueError):
                    store.add_annotation(set_id, "01", "越界", bad, ALICE)
            with self.assertRaises(ValueError):
                store.add_annotation(set_id, "01", "   ", {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}, ALICE)
            with self.assertRaises(ValueError):
                store.add_annotation(
                    set_id,
                    "01",
                    "形状不支持",
                    {"shape": "circle", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1},
                    ALICE,
                )

            result = store.add_annotation(
                set_id,
                "01",
                "可删除草稿",
                {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1},
                ALICE,
            )
            comment_id = result["comment"]["id"]
            with self.assertRaises(KeyError):
                store.delete_comment(comment_id, BOB)
            deleted = store.delete_comment(comment_id, ALICE)
            self.assertIsNone(deleted["pendingReview"])
            with self.assertRaises(KeyError):
                store.delete_comment(comment_id, ALICE)

            result = store.add_annotation(
                set_id,
                "01",
                "提交后不可删",
                {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1},
                ALICE,
            )
            store.submit_review(set_id, "COMMENT", "已提交", ALICE)
            with self.assertRaises(PermissionError):
                store.delete_comment(result["comment"]["id"], BOB)
            with self.assertRaises(ValueError):
                store.delete_comment(result["comment"]["id"], ALICE)

    def test_submit_requires_body_or_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReviewStore(Path(tmp) / "state.json")
            with self.assertRaises(ValueError):
                store.submit_review("huayuqi/Demo", "APPROVE", "  ", ALICE)
            with self.assertRaises(ValueError):
                store.submit_review("huayuqi/Demo", "REJECT", "x", ALICE)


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
                    "previewUrl": None,
                    "related": [],
                    "submission": None,
                },
                {
                    "id": "submissions/20261222-140000-abc123",
                    "ip": "submissions",
                    "ipLabel": "待审提交",
                    "name": "新表情包",
                    "revisionBase": "submissions/20261222-140000-abc123",
                    "itemCount": 1,
                    "items": [
                        {"id": "01", "number": 1, "title": "待审图", "name": "01-待审图.png", "path": "submissions/20261222-140000-abc123/01-待审图.png", "sha256": "c" * 64},
                    ],
                    "extras": [],
                    "caption": "",
                    "preview": None,
                    "previewUrl": None,
                    "related": [],
                    "submission": {
                        "id": "20261222-140000-abc123",
                        "title": "新表情包",
                        "description": "",
                        "targetIp": "huayuqi",
                        "targetIpLabel": "花雨琦",
                        "submitter": {"name": "Generator", "kind": "ai", "tool": "Codex"},
                        "submittedAt": "2026-12-22T14:00:00+08:00",
                        "fileCount": 1,
                    },
                },
            ],
        }
        self.state = {
            "reviews": [
                {
                    "id": "rv-1",
                    "setId": "huayuqi/Demo",
                    "reviewer": ALICE,
                    "state": "submitted",
                    "event": "REQUEST_CHANGES",
                    "summary": "先修手指和颜色",
                    "createdAt": "2026-12-22T14:00:00+08:00",
                    "updatedAt": "2026-12-22T14:05:00+08:00",
                    "submittedAt": "2026-12-22T14:05:00+08:00",
                    "comments": [
                        {
                            "id": "cm-1",
                            "itemId": "01",
                            "kind": "note",
                            "body": "手指多了一根",
                            "annotation": None,
                            "createdAt": "2026-12-22T14:01:00+08:00",
                            "updatedAt": "2026-12-22T14:01:00+08:00",
                        },
                        {
                            "id": "cm-2",
                            "itemId": "01",
                            "kind": "annotation",
                            "body": "这里颜色偏暗",
                            "annotation": {"shape": "rect", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.25},
                            "createdAt": "2026-12-22T14:02:00+08:00",
                            "updatedAt": "2026-12-22T14:02:00+08:00",
                        },
                    ],
                }
            ]
        }

    def test_report_counts_and_content(self):
        report = build_report(self.library, self.state)
        self.assertEqual(report["schema"], 2)
        self.assertEqual(report["summary"]["items"], 3)
        self.assertEqual(report["summary"]["submissions"], 1)
        self.assertEqual(report["summary"]["changesSets"], 1)
        self.assertEqual(report["summary"]["unreviewedSets"], 1)
        self.assertEqual(report["summary"]["reviews"], 1)
        self.assertEqual(report["summary"]["comments"], 2)
        self.assertEqual(report["summary"]["annotations"], 1)
        self.assertEqual(report["summary"]["reviewers"], 1)
        demo = report["sets"][0]
        self.assertEqual(demo["reviewState"], "changes")
        self.assertEqual(len(demo["items"][0]["comments"]), 2)

        md = build_markdown(report)
        self.assertIn("## 待修改清单", md)
        self.assertIn("### 花雨琦 · Demo", md)
        self.assertIn("01 · 第一张", md)
        self.assertIn("手指多了一根", md)
        self.assertIn("圈选批注（区域 x=10%, y=20%, w=30%, h=25%）：这里颜色偏暗", md)
        self.assertIn("AI Generator", md)
        self.assertIn("## 未审", md)
        self.assertNotIn("02 · 第二张", md.split("## 审阅时间线")[0])


if __name__ == "__main__":
    unittest.main()

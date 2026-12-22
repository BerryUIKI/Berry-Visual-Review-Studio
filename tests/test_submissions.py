import base64
import tempfile
import unittest
from pathlib import Path

from bvrs.accounts import AccountError, AccountStore
from bvrs.library import scan_library, scan_submissions
from bvrs.submissions import SubmissionStore


class SubmissionTests(unittest.TestCase):
    def test_submission_is_saved_and_scanned_as_pending_set(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exports = root / "exports"
            (exports / "huayuqi").mkdir(parents=True)
            store = SubmissionStore(root / "submissions")
            data = base64.b64encode(b"png-bytes").decode("ascii")
            meta = store.create(
                {
                    "title": "新表情",
                    "ip": "dollarhua",
                    "description": "第一版",
                    "submitter": {"name": "真真", "kind": "human"},
                    "files": [
                        {"name": "../01-第一张.png", "data": "data:image/png;base64," + data},
                        {"name": "01-第一张.png", "data": data},
                    ],
                }
            )
            self.assertEqual(meta["targetIpLabel"], "花有财")
            self.assertEqual(len(meta["files"]), 2)
            self.assertTrue(meta["files"][0]["name"].startswith("01-第一张"))

            sets = scan_submissions(root / "submissions")
            self.assertEqual(len(sets), 1)
            review_set = sets[0]
            self.assertEqual(review_set["ipLabel"], "待审提交")
            self.assertEqual(review_set["itemCount"], 2)
            self.assertEqual(review_set["items"][0]["path"].split("/")[0], "submissions")
            self.assertTrue(review_set["items"][0]["url"].startswith("/submission-files/"))
            self.assertEqual(review_set["submission"]["submitter"]["kind"], "human")

            library = scan_library(exports, root / "submissions")
            self.assertEqual(library["ips"][0]["key"], "submissions")
            self.assertEqual(library["sets"][0]["id"], f"submissions/{meta['id']}")

            resolved = store.resolve_file(meta["id"], meta["files"][0]["name"])
            self.assertIsNotNone(resolved)
            self.assertEqual(resolved.read_bytes(), b"png-bytes")
            self.assertIsNone(store.resolve_file(meta["id"], "../submission.json"))
            self.assertIsNone(store.resolve_file("../" + meta["id"], meta["files"][0]["name"]))

    def test_submission_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SubmissionStore(tmp)
            with self.assertRaises(ValueError):
                store.create({"title": "x", "submitter": {"name": "x", "kind": "human"}, "files": []})
            with self.assertRaises(ValueError):
                store.create(
                    {
                        "title": "x",
                        "submitter": {"name": "x", "kind": "robot"},
                        "files": [{"name": "01.png", "data": base64.b64encode(b"x").decode()}],
                    }
                )
            with self.assertRaises(ValueError):
                store.create(
                    {
                        "title": "x",
                        "submitter": {"name": "x", "kind": "ai"},
                        "files": [{"name": "01.txt", "data": base64.b64encode(b"x").decode()}],
                    }
                )
            with self.assertRaises(ValueError):
                store.create(
                    {
                        "title": "x",
                        "submitter": {"name": "x", "kind": "ai"},
                        "files": [{"name": "01.png", "data": "not-base64!!!"}],
                    }
                )


    def test_scan_library_without_exports_keeps_pending_submissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exports = root / "missing-exports"
            store = SubmissionStore(root / "submissions")
            meta = store.create(
                {
                    "title": "无素材目录时的待审提交",
                    "submitter": {"name": "Agent", "kind": "ai"},
                    "files": [
                        {
                            "name": "01-test.png",
                            "data": base64.b64encode(b"fake-png").decode("ascii"),
                        }
                    ],
                }
            )
            library = scan_library(exports, root / "submissions")
            self.assertFalse(library["exportsAvailable"])
            self.assertEqual(library["exportsRoot"], str(exports.resolve()))
            self.assertEqual(len(library["sets"]), 1)
            self.assertEqual(library["sets"][0]["id"], f"submissions/{meta['id']}")
            self.assertEqual(library["ips"][0]["key"], "submissions")


class AccountTests(unittest.TestCase):
    def test_register_authenticate_and_signed_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            accounts = AccountStore(tmp)
            self.assertFalse(accounts.has_accounts())
            account = accounts.register("Alice", "小艾", "secret123")
            self.assertEqual(account["username"], "alice")
            self.assertTrue(accounts.has_accounts())
            self.assertIsNone(accounts.authenticate("alice", "wrong"))
            self.assertEqual(accounts.authenticate("ALICE", "secret123")["id"], account["id"])

            token = accounts.issue_token(account["id"])
            self.assertEqual(accounts.account_for_token(token)["id"], account["id"])
            self.assertIsNone(accounts.account_for_token(token + "x"))

            raw = (Path(tmp) / "accounts.json").read_text(encoding="utf-8")
            self.assertNotIn("secret123", raw)
            reloaded = AccountStore(tmp)
            self.assertEqual(reloaded.authenticate("alice", "secret123")["id"], account["id"])

            with self.assertRaises(AccountError):
                accounts.register("alice", "重复", "secret123")
            with self.assertRaises(AccountError):
                accounts.register("bob", "小博", "123")


if __name__ == "__main__":
    unittest.main()

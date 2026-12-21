import tempfile
import unittest
from pathlib import Path

from bvrs.library import parse_sticker, resolve_media_path, scan_library, scan_sticker_set


def make_set(exports, ip, name, stickers, caption="专辑文案内容", preview=True, source=True):
    folder = exports / ip / name
    stickers_dir = folder / "upload" / "stickers"
    stickers_dir.mkdir(parents=True, exist_ok=True)
    for filename, content in stickers.items():
        (stickers_dir / filename).write_bytes(content)
    (folder / "upload" / "专辑文案.txt").write_text(caption, encoding="utf-8")
    (folder / "upload" / "cover.png").write_bytes(b"cover")
    if preview:
        (folder / "preview.png").write_bytes(b"preview")
    if source:
        (folder / "source").mkdir(exist_ok=True)
        (folder / "source" / "0.png").write_bytes(b"source")
    return folder


class LibraryTests(unittest.TestCase):
    def test_parse_sticker(self):
        self.assertEqual(parse_sticker("01-有个需求"), (1, "01", "有个需求"))
        self.assertEqual(parse_sticker("12_ABC"), (12, "12", "ABC"))
        self.assertEqual(parse_sticker("03"), (3, "03", "03"))
        self.assertEqual(parse_sticker("solo"), (None, "solo", "solo"))

    def test_scan_library_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            exports = Path(tmp)
            make_set(exports, "huayuqi", "Huayuqi-WeChat-PM-v1", {
                "01-有个需求.png": b"a",
                "02-很简单.png": b"b",
                "._01-有个需求.png": b"junk",
                ".hidden.png": b"junk",
            })
            make_set(exports, "dollarhua", "DollarHua-WeChat-DESIGN-v1", {
                "01-包能做的.png": b"c",
            })
            make_set(exports, "dollarhua", "DollarHua-WeChat-DESIGN-v1-R2", {
                "01-包能做的.png": b"c2",
            })

            library = scan_library(exports)
            self.assertEqual([ip["label"] for ip in library["ips"]], ["花雨琦", "花有财"])
            self.assertEqual(len(library["sets"]), 3)

            by_id = {s["id"]: s for s in library["sets"]}
            pm = by_id["huayuqi/Huayuqi-WeChat-PM-v1"]
            self.assertEqual(pm["ipLabel"], "花雨琦")
            self.assertEqual(pm["itemCount"], 2)
            self.assertEqual([i["id"] for i in pm["items"]], ["01", "02"])
            self.assertEqual([i["title"] for i in pm["items"]], ["有个需求", "很简单"])
            self.assertEqual(pm["caption"], "专辑文案内容")
            self.assertEqual(pm["preview"], "huayuqi/Huayuqi-WeChat-PM-v1/preview.png")
            self.assertIn("source/0.png", [r["label"] for r in pm["related"]])
            self.assertNotIn("preview.png", [r["label"] for r in pm["related"]])
            self.assertEqual(len(pm["items"][0]["sha256"]), 64)

            r2 = by_id["dollarhua/DollarHua-WeChat-DESIGN-v1-R2"]
            self.assertEqual(r2["revisionBase"], "dollarhua/DollarHua-WeChat-DESIGN-v1")
            self.assertNotEqual(r2["items"][0]["sha256"], by_id["dollarhua/DollarHua-WeChat-DESIGN-v1"]["items"][0]["sha256"])

    def test_scan_skips_folders_without_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            exports = Path(tmp)
            (exports / "huayuqi" / "NotASet").mkdir(parents=True)
            (exports / "huayuqi" / "NotASet" / "image.png").write_bytes(b"x")
            self.assertEqual(scan_library(exports)["sets"], [])

    def test_scan_sticker_set_without_stickers_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            exports = Path(tmp)
            folder = exports / "huayuqi" / "Empty"
            (folder / "upload" / "stickers").mkdir(parents=True)
            self.assertIsNone(scan_sticker_set(exports, "huayuqi", folder))

    def test_resolve_media_path_blocks_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            exports = Path(tmp) / "exports"
            exports.mkdir()
            (exports / "ok.png").write_bytes(b"x")
            (Path(tmp) / "secret.png").write_bytes(b"x")
            self.assertEqual(resolve_media_path(exports, "ok.png"), (exports / "ok.png").resolve())
            self.assertIsNone(resolve_media_path(exports, "../secret.png"))
            self.assertIsNone(resolve_media_path(exports, "..\\secret.png"))
            self.assertIsNone(resolve_media_path(exports, str((Path(tmp) / "secret.png").resolve())))
            self.assertIsNone(resolve_media_path(exports, "missing.png"))
            (exports / "note.txt").write_text("x", encoding="utf-8")
            self.assertIsNone(resolve_media_path(exports, "note.txt"))


if __name__ == "__main__":
    unittest.main()

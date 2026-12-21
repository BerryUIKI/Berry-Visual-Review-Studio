"""Scan the visual studio export tree into reviewable collections."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

IP_LABELS = {
    "huayuqi": "花雨琦",
    "dollarhua": "花有财",
}
IP_ORDER = ("huayuqi", "dollarhua")


def _ip_sort_key(name: str):
    return (IP_ORDER.index(name) if name in IP_ORDER else len(IP_ORDER), IP_LABELS.get(name, name))

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_STICKER_STEM = re.compile(r"^(\d{1,3})[-_ ]?(.*)$")
_REVISION_SUFFIX = re.compile(r"-R\d+$")

_PREVIEW_CANDIDATES = ("preview.png", "preview.jpg", "full.png", "cover.png")
_RELATED_CANDIDATES = (
    "preview.png",
    "extras.png",
    "changes.png",
    "full.png",
    "dark.png",
    "check.png",
    "reference.png",
    "turnaround.png",
    "expressions.png",
)


def _natural_key(name: str):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _visible_files(folder: Path, suffixes=None):
    if not folder.is_dir():
        return []
    files = [
        p
        for p in folder.iterdir()
        if p.is_file()
        and not p.name.startswith(".")
        and (suffixes is None or p.suffix.lower() in suffixes)
    ]
    return sorted(files, key=lambda p: _natural_key(p.name))


def parse_sticker(stem: str):
    """Return (number, item_id, title) parsed from a sticker filename stem."""
    match = _STICKER_STEM.match(stem)
    if match:
        number = int(match.group(1))
        title = match.group(2).strip(" -_") or stem
        return number, f"{number:02d}", title
    return None, stem, stem


def revision_base(set_id: str) -> str:
    """Group revision sets: huayuqi/foo-R2 -> huayuqi/foo."""
    return _REVISION_SUFFIX.sub("", set_id)


def scan_sticker_set(exports_root: Path, ip_key: str, folder: Path):
    upload = folder / "upload"
    stickers_dir = upload / "stickers"
    if not stickers_dir.is_dir():
        return None

    items = []
    for path in _visible_files(stickers_dir, {".png"}):
        number, item_id, title = parse_sticker(path.stem)
        stat = path.stat()
        items.append(
            {
                "id": item_id,
                "number": number,
                "title": title,
                "name": path.name,
                "path": path.relative_to(exports_root).as_posix(),
                "sha256": _sha256(path),
                "bytes": stat.st_size,
            }
        )
    if not items:
        return None

    extras = []
    caption = ""
    for path in _visible_files(upload):
        extra = {
            "name": path.name,
            "path": path.relative_to(exports_root).as_posix(),
        }
        if path.suffix.lower() == ".txt":
            extra["kind"] = "text"
            try:
                extra["text"] = path.read_text(encoding="utf-8")
            except OSError:
                extra["text"] = ""
            if not caption:
                caption = extra["text"]
        elif path.suffix.lower() in IMAGE_SUFFIXES:
            extra["kind"] = "image"
        else:
            continue
        extras.append(extra)

    preview = None
    for name in _PREVIEW_CANDIDATES:
        candidate = folder / name
        if candidate.is_file():
            preview = candidate.relative_to(exports_root).as_posix()
            break

    related = []
    for name in _RELATED_CANDIDATES:
        candidate = folder / name
        if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES:
            if candidate.relative_to(exports_root).as_posix() == preview:
                continue
            related.append(
                {
                    "label": name,
                    "path": candidate.relative_to(exports_root).as_posix(),
                }
            )
    source_dir = folder / "source"
    for path in _visible_files(source_dir, IMAGE_SUFFIXES):
        related.append(
            {
                "label": f"source/{path.name}",
                "path": path.relative_to(exports_root).as_posix(),
            }
        )

    set_id = folder.relative_to(exports_root).as_posix()
    return {
        "id": set_id,
        "ip": ip_key,
        "ipLabel": IP_LABELS.get(ip_key, ip_key),
        "name": folder.name,
        "revisionBase": revision_base(set_id),
        "itemCount": len(items),
        "items": items,
        "extras": extras,
        "caption": caption,
        "preview": preview,
        "related": related,
    }


def scan_library(exports_root) -> dict:
    """Scan exports_root/<ip>/<set>/upload/stickers and return a library dict."""
    exports_root = Path(exports_root)
    if not exports_root.is_dir():
        raise FileNotFoundError(f"exports root not found: {exports_root}")

    sets = []
    ip_keys = []
    for ip_dir in sorted(
        (p for p in exports_root.iterdir() if p.is_dir() and not p.name.startswith(".")),
        key=lambda p: _ip_sort_key(p.name),
    ):
        ip_keys.append(ip_dir.name)
        for folder in sorted(
            (p for p in ip_dir.iterdir() if p.is_dir() and not p.name.startswith(".")),
            key=lambda p: _natural_key(p.name),
        ):
            scanned = scan_sticker_set(exports_root, ip_dir.name, folder)
            if scanned:
                sets.append(scanned)

    sets.sort(key=lambda s: (_ip_sort_key(s["ip"]), _natural_key(s["name"])))
    return {
        "exportsRoot": str(exports_root.resolve()),
        "ips": [{"key": key, "label": IP_LABELS.get(key, key)} for key in ip_keys],
        "sets": sets,
    }


def resolve_media_path(exports_root, relative: str):
    """Resolve a path under exports_root for image serving, rejecting escapes."""
    exports_root = Path(exports_root).resolve()
    if not relative or "\\" in relative:
        return None
    candidate = (exports_root / relative).resolve()
    try:
        candidate.relative_to(exports_root)
    except ValueError:
        return None
    if candidate.suffix.lower() not in IMAGE_SUFFIXES or not candidate.is_file():
        return None
    return candidate
"""Scan export trees and local review submissions into reviewable collections."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote

IP_LABELS = {
    "submissions": "待审提交",
    "huayuqi": "花雨琦",
    "dollarhua": "花有财",
}
IP_ORDER = ("submissions", "huayuqi", "dollarhua")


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


def _encoded_path(prefix: str, parts: list[str]) -> str:
    return prefix + "/".join(quote(str(part), safe="") for part in parts)


def _relative_url(relative: str) -> str:
    return _encoded_path("/files/", relative.split("/"))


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
        relative = path.relative_to(exports_root).as_posix()
        items.append(
            {
                "id": item_id,
                "number": number,
                "title": title,
                "name": path.name,
                "path": relative,
                "url": _relative_url(relative),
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
        extra["url"] = _relative_url(extra["path"])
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
    preview_url = None
    for name in _PREVIEW_CANDIDATES:
        candidate = folder / name
        if candidate.is_file():
            preview = candidate.relative_to(exports_root).as_posix()
            preview_url = _relative_url(preview)
            break

    related = []
    for name in _RELATED_CANDIDATES:
        candidate = folder / name
        if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES:
            relative = candidate.relative_to(exports_root).as_posix()
            if relative == preview:
                continue
            related.append(
                {
                    "label": name,
                    "path": relative,
                    "url": _relative_url(relative),
                }
            )
    source_dir = folder / "source"
    for path in _visible_files(source_dir, IMAGE_SUFFIXES):
        relative = path.relative_to(exports_root).as_posix()
        related.append(
            {
                "label": f"source/{path.name}",
                "path": relative,
                "url": _relative_url(relative),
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
        "previewUrl": preview_url,
        "related": related,
        "submission": None,
    }


def scan_submissions(submissions_root) -> list[dict]:
    """Scan local pending-review submissions into reviewable sets."""
    root = Path(submissions_root)
    if not root.is_dir():
        return []
    sets = []
    for folder in sorted(root.iterdir(), key=lambda p: p.name, reverse=True):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        meta_path = folder / "submission.json"
        if not meta_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(meta, dict) or not meta.get("id"):
            continue
        submission_id = str(meta["id"])
        files = meta.get("files") if isinstance(meta.get("files"), list) else []
        items = []
        used_ids = set()
        for entry in files:
            filename = entry.get("name") if isinstance(entry, dict) else None
            if not isinstance(filename, str) or Path(filename).suffix.lower() not in IMAGE_SUFFIXES:
                continue
            path = folder / filename
            if not path.is_file():
                continue
            stem = path.stem
            number, item_id, title = parse_sticker(stem)
            base_id = item_id
            suffix = 2
            while item_id in used_ids:
                item_id = f"{base_id}-{suffix}"
                suffix += 1
            used_ids.add(item_id)
            stat = path.stat()
            items.append(
                {
                    "id": item_id,
                    "number": number,
                    "title": title,
                    "name": filename,
                    "path": f"submissions/{submission_id}/{filename}",
                    "url": _encoded_path(
                        "/submission-files/",
                        [submission_id, filename],
                    ),
                    "sha256": _sha256(path),
                    "bytes": stat.st_size,
                }
            )
        if not items:
            continue
        submitter = meta.get("submitter") if isinstance(meta.get("submitter"), dict) else {}
        target_ip = str(meta.get("targetIp") or "other")
        target_label = str(meta.get("targetIpLabel") or IP_LABELS.get(target_ip, target_ip))
        set_id = f"submissions/{submission_id}"
        sets.append(
            {
                "id": set_id,
                "ip": "submissions",
                "ipLabel": IP_LABELS["submissions"],
                "name": str(meta.get("title") or submission_id),
                "revisionBase": set_id,
                "itemCount": len(items),
                "items": items,
                "extras": [],
                "caption": str(meta.get("description") or ""),
                "preview": None,
                "previewUrl": None,
                "related": [],
                "submission": {
                    "id": submission_id,
                    "title": str(meta.get("title") or submission_id),
                    "description": str(meta.get("description") or ""),
                    "targetIp": target_ip,
                    "targetIpLabel": target_label,
                    "submitter": {
                        "name": str(submitter.get("name") or "未知提交人"),
                        "kind": str(submitter.get("kind") or "human"),
                        "tool": str(submitter.get("tool") or ""),
                    },
                    "submittedAt": meta.get("submittedAt"),
                    "fileCount": len(items),
                },
            }
        )
    return sets


def scan_library(exports_root, submissions_root=None) -> dict:
    """Scan exports_root/<ip>/<set>/upload/stickers plus local submissions.

    A missing exports directory is a valid waiting mode: return local submissions
    and let the caller rescan after the directory appears.
    """
    exports_root = Path(exports_root)
    exports_available = exports_root.is_dir()

    sets = []
    ip_keys = []
    if exports_available:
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

    submission_sets = scan_submissions(submissions_root) if submissions_root else []
    sets.extend(submission_sets)
    sets.sort(key=lambda s: (_ip_sort_key(s["ip"]), _natural_key(s["name"])))

    ips = [{"key": key, "label": IP_LABELS.get(key, key)} for key in ip_keys]
    if submission_sets:
        ips.insert(0, {"key": "submissions", "label": IP_LABELS["submissions"]})
    return {
        "exportsRoot": str(exports_root.resolve()),
        "exportsAvailable": exports_available,
        "ips": ips,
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

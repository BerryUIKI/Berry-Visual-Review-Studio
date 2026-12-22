"""Accept image submissions from AI agents or human reviewers into local storage."""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from .library import IP_LABELS, IMAGE_SUFFIXES

SUBMITTER_KINDS = ("ai", "human")
MAX_FILES = 80
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_TITLE_CHARS = 120
MAX_DESCRIPTION_CHARS = 5000
MAX_NAME_CHARS = 80
_SAFE_FILENAME = re.compile(r"[^\w.\- ]+", re.UNICODE)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _clean_text(value, label: str, required=False, max_chars=500) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    text = value.strip()
    if required and not text:
        raise ValueError(f"{label} is required")
    if len(text) > max_chars:
        raise ValueError(f"{label} is too long")
    return text


def _detect_suffix(raw_name: str, data: bytes) -> str:
    name = Path(raw_name or "").name
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return suffix
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("only PNG, JPG, WEBP and GIF images are supported")


def _sanitize_filename(raw_name: str, suffix: str, used: set[str]) -> str:
    original = Path(raw_name or "").name
    stem = Path(original).stem if original else ""
    stem = _SAFE_FILENAME.sub("_", stem).strip(" ._") or "image"
    stem = stem[:60]
    candidate = f"{stem}{suffix}"
    index = 2
    while candidate.casefold() in used:
        candidate = f"{stem}-{index}{suffix}"
        index += 1
    used.add(candidate.casefold())
    return candidate


def _decode_file(item: dict) -> tuple[str, str, bytes]:
    if not isinstance(item, dict):
        raise ValueError("each file must be an object")
    raw_name = item.get("name") or item.get("filename") or "image.png"
    encoded = item.get("data")
    if encoded is None:
        encoded = item.get("dataUrl")
    if not isinstance(encoded, str) or not encoded.strip():
        raise ValueError("each file needs a base64 data field")
    encoded = encoded.strip()
    if encoded.startswith("data:"):
        if "," not in encoded:
            raise ValueError("invalid data URL")
        encoded = encoded.split(",", 1)[1]
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("invalid base64 image data")
    if not data:
        raise ValueError("image file is empty")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("an uploaded image is larger than 16 MB")
    suffix = _detect_suffix(raw_name, data)
    return raw_name, suffix, data


class SubmissionStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("submission body must be an object")
        title = _clean_text(payload.get("title"), "title", required=True, max_chars=MAX_TITLE_CHARS)
        description = _clean_text(
            payload.get("description"),
            "description",
            required=False,
            max_chars=MAX_DESCRIPTION_CHARS,
        )
        submitter_raw = payload.get("submitter") or {}
        if isinstance(submitter_raw, str):
            submitter_raw = {"name": submitter_raw, "kind": "human"}
        if not isinstance(submitter_raw, dict):
            raise ValueError("submitter must be an object")
        submitter_name = _clean_text(
            submitter_raw.get("name"),
            "submitter.name",
            required=True,
            max_chars=MAX_NAME_CHARS,
        )
        submitter_kind = str(submitter_raw.get("kind") or "").strip().lower()
        if submitter_kind not in SUBMITTER_KINDS:
            raise ValueError("submitter.kind must be ai or human")
        submitter_tool = _clean_text(
            submitter_raw.get("tool"),
            "submitter.tool",
            required=False,
            max_chars=MAX_NAME_CHARS,
        )

        target_ip = str(payload.get("ip") or payload.get("targetIp") or "other").strip().lower()
        if not target_ip:
            target_ip = "other"
        target_ip_label = IP_LABELS.get(target_ip, target_ip)
        if target_ip == "submissions":
            target_ip = "other"
            target_ip_label = "其他"

        files = payload.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError("at least one image file is required")
        if len(files) > MAX_FILES:
            raise ValueError(f"a submission can contain at most {MAX_FILES} images")

        decoded = []
        total = 0
        for item in files:
            raw_name, suffix, data = _decode_file(item)
            total += len(data)
            if total > MAX_TOTAL_BYTES:
                raise ValueError("submission images exceed the 64 MB total limit")
            decoded.append((raw_name, suffix, data))

        now = datetime.now().astimezone()
        submission_id = f"{now.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        final_dir = self.root / submission_id
        temp_dir = self.root / f".{submission_id}.tmp"
        if final_dir.exists() or temp_dir.exists():
            raise ValueError("submission id collision, please retry")
        temp_dir.mkdir(parents=True)
        used = set()
        stored_files = []
        try:
            for raw_name, suffix, data in decoded:
                filename = _sanitize_filename(raw_name, suffix, used)
                (temp_dir / filename).write_bytes(data)
                stored_files.append({"name": filename, "bytes": len(data)})
            metadata = {
                "version": 1,
                "id": submission_id,
                "title": title,
                "description": description,
                "targetIp": target_ip,
                "targetIpLabel": target_ip_label,
                "submitter": {
                    "name": submitter_name,
                    "kind": submitter_kind,
                    "tool": submitter_tool,
                },
                "submittedAt": now.isoformat(timespec="seconds"),
                "files": stored_files,
            }
            (temp_dir / "submission.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temp_dir, final_dir)
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise
        return metadata

    def list(self) -> list[dict]:
        items = []
        for folder in sorted(self.root.iterdir(), key=lambda p: p.name, reverse=True):
            if not folder.is_dir() or folder.name.startswith("."):
                continue
            meta_path = folder / "submission.json"
            if not meta_path.is_file():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(meta, dict) and meta.get("id"):
                items.append(meta)
        items.sort(key=lambda m: m.get("submittedAt") or "", reverse=True)
        return items

    def resolve_file(self, submission_id: str, filename: str):
        if not submission_id or not filename:
            return None
        if "/" in submission_id or "\\" in submission_id or submission_id.startswith("."):
            return None
        if "/" in filename or "\\" in filename or filename.startswith("."):
            return None
        if Path(filename).suffix.lower() not in IMAGE_SUFFIXES:
            return None
        root = self.root.resolve()
        candidate = (root / submission_id / filename).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return None
        return candidate if candidate.is_file() else None

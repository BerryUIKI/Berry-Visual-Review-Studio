"""Local JSON review-state store with append-only history per item."""

from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path

STATUSES = ("unreviewed", "approved", "changes", "rejected")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def default_item() -> dict:
    return {
        "status": "unreviewed",
        "note": "",
        "annotations": [],
        "history": [],
        "updatedAt": None,
    }


class ReviewStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict:
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
        else:
            data = {}
        if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
            data = {"version": 1, "items": {}}
        return data

    def _save(self) -> None:
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)

    def snapshot(self) -> dict:
        with self._lock:
            return {"version": 1, "items": copy.deepcopy(self._data["items"])}

    def get_item(self, key: str) -> dict:
        with self._lock:
            item = self._data["items"].get(key)
            return copy.deepcopy(item) if item else default_item()

    def update_item(self, key: str, status=None, note=None) -> dict:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("key is required")
        with self._lock:
            item = self._data["items"].setdefault(key, default_item())
            changed = False
            now = _now()
            if status is not None and status != item["status"]:
                if status not in STATUSES:
                    raise ValueError(f"invalid status: {status}")
                item["history"].append({"at": now, "from": item["status"], "to": status})
                item["status"] = status
                changed = True
            if note is not None and note != item["note"]:
                if not isinstance(note, str):
                    raise ValueError("note must be a string")
                item["note"] = note
                changed = True
            if changed:
                item["updatedAt"] = now
                self._save()
            return copy.deepcopy(item)

    def add_annotation(self, key: str, x, y, w, h, comment, shape="rect") -> dict:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("key is required")
        if shape != "rect":
            raise ValueError("only rect annotations are supported")
        try:
            x, y, w, h = (float(v) for v in (x, y, w, h))
        except (TypeError, ValueError):
            raise ValueError("annotation bounds must be numbers")
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            raise ValueError("annotation bounds out of range")
        if x + w > 1.0001 or y + h > 1.0001:
            raise ValueError("annotation bounds out of range")
        if not isinstance(comment, str) or not comment.strip():
            raise ValueError("comment is required")
        with self._lock:
            item = self._data["items"].setdefault(key, default_item())
            now = _now()
            annotation = {
                "id": uuid.uuid4().hex[:8],
                "shape": shape,
                "x": round(x, 4),
                "y": round(y, 4),
                "w": round(w, 4),
                "h": round(h, 4),
                "comment": comment.strip(),
                "createdAt": now,
            }
            item["annotations"].append(annotation)
            item["updatedAt"] = now
            self._save()
            return {"item": copy.deepcopy(item), "annotation": annotation}

    def delete_annotation(self, key: str, annotation_id: str) -> dict:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("key is required")
        with self._lock:
            item = self._data["items"].get(key)
            if not item:
                raise KeyError("item has no review state")
            remaining = [a for a in item["annotations"] if a["id"] != annotation_id]
            if len(remaining) == len(item["annotations"]):
                raise KeyError("annotation not found")
            item["annotations"] = remaining
            item["updatedAt"] = _now()
            self._save()
            return copy.deepcopy(item)
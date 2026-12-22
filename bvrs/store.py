"""Local review store with GitHub-style pending and submitted reviews."""

from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path

REVIEW_EVENTS = ("COMMENT", "APPROVE", "REQUEST_CHANGES")
REVIEW_STATE_BY_EVENT = {
    "COMMENT": "commented",
    "APPROVE": "approved",
    "REQUEST_CHANGES": "changes",
}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def _reviewer_snapshot(viewer: dict) -> dict:
    if not isinstance(viewer, dict) or not viewer.get("id"):
        raise ValueError("reviewer is required")
    return {
        "id": viewer["id"],
        "username": viewer.get("username") or viewer["id"],
        "displayName": viewer.get("displayName") or viewer.get("username") or viewer["id"],
    }


def _review_summary(review: dict) -> dict:
    return {
        "id": review["id"],
        "reviewer": copy.deepcopy(review["reviewer"]),
        "event": review["event"],
        "summary": review.get("summary", ""),
        "submittedAt": review.get("submittedAt"),
        "commentCount": len(review.get("comments", [])),
    }


def _validate_annotation(annotation) -> dict:
    if not isinstance(annotation, dict):
        raise ValueError("annotation object is required")
    if annotation.get("shape", "rect") != "rect":
        raise ValueError("only rect annotations are supported")
    try:
        x, y, w, h = (float(annotation.get(key)) for key in ("x", "y", "w", "h"))
    except (TypeError, ValueError):
        raise ValueError("annotation bounds must be numbers")
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
        raise ValueError("annotation bounds out of range")
    if x + w > 1.0001 or y + h > 1.0001:
        raise ValueError("annotation bounds out of range")
    return {
        "shape": "rect",
        "x": round(x, 4),
        "y": round(y, 4),
        "w": round(w, 4),
        "h": round(h, 4),
    }


class ReviewStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict:
        if not self.path.is_file():
            return {"version": 2, "reviews": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"version": 2, "reviews": []}
        if not isinstance(data, dict):
            return {"version": 2, "reviews": []}
        if isinstance(data.get("reviews"), list):
            data["version"] = 2
            return data
        # Preserve unknown v1 item state for recovery without treating it as v2 data.
        legacy_items = data.get("items") if isinstance(data.get("items"), dict) else {}
        return {"version": 2, "reviews": [], "legacy": {"items": legacy_items}}

    def _save(self) -> None:
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)

    @staticmethod
    def _validate_key(value, label: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} is required")
        return value.strip()

    def _pending_review(self, set_id: str, reviewer_id: str, create=False):
        for review in self._data["reviews"]:
            if (
                review.get("setId") == set_id
                and review.get("state") == "pending"
                and review.get("reviewer", {}).get("id") == reviewer_id
            ):
                return review
        if not create:
            return None
        review = {
            "id": _new_id("rv"),
            "setId": set_id,
            "reviewer": {"id": reviewer_id},
            "state": "pending",
            "event": None,
            "summary": "",
            "createdAt": _now(),
            "updatedAt": _now(),
            "submittedAt": None,
            "comments": [],
        }
        self._data["reviews"].append(review)
        return review

    def _find_review(self, review_id: str):
        for review in self._data["reviews"]:
            if review.get("id") == review_id:
                return review
        return None

    def _find_comment(self, comment_id: str):
        for review in self._data["reviews"]:
            for index, comment in enumerate(review.get("comments", [])):
                if comment.get("id") == comment_id:
                    return review, index, comment
        return None, None, None

    def _set_state_unlocked(self, set_id: str, viewer_id=None) -> dict:
        submitted = [
            copy.deepcopy(review)
            for review in self._data["reviews"]
            if review.get("setId") == set_id and review.get("state") == "submitted"
        ]
        submitted.sort(key=lambda r: (r.get("submittedAt") or "", r.get("createdAt") or "", r["id"]))
        latest = submitted[-1] if submitted else None
        pending = None
        if viewer_id:
            found = self._pending_review(set_id, viewer_id, create=False)
            if found:
                pending = copy.deepcopy(found)
        return {
            "setId": set_id,
            "reviewState": REVIEW_STATE_BY_EVENT.get(latest["event"], "commented") if latest else "unreviewed",
            "latestReview": _review_summary(latest) if latest else None,
            "reviews": submitted,
            "pendingReview": pending,
        }

    def get_set_state(self, set_id: str, viewer=None) -> dict:
        set_id = self._validate_key(set_id, "setId")
        with self._lock:
            viewer_id = viewer.get("id") if viewer else None
            return self._set_state_unlocked(set_id, viewer_id)

    def snapshot(self, viewer=None) -> dict:
        with self._lock:
            viewer_id = viewer.get("id") if viewer else None
            set_ids = {
                review.get("setId")
                for review in self._data["reviews"]
                if review.get("state") == "submitted"
                or (viewer_id and review.get("state") == "pending" and review.get("reviewer", {}).get("id") == viewer_id)
            }
            return {
                "version": 2,
                "viewerId": viewer_id,
                "sets": {
                    set_id: self._set_state_unlocked(set_id, viewer_id)
                    for set_id in sorted(x for x in set_ids if x)
                },
            }

    def report_snapshot(self) -> dict:
        with self._lock:
            reviews = [
                copy.deepcopy(review)
                for review in self._data["reviews"]
                if review.get("state") == "submitted"
            ]
        reviews.sort(key=lambda r: (r.get("submittedAt") or "", r.get("createdAt") or "", r["id"]))
        return {"reviews": reviews}

    def set_item_note(self, set_id: str, item_id: str, body: str, viewer: dict) -> dict:
        set_id = self._validate_key(set_id, "setId")
        item_id = self._validate_key(item_id, "itemId")
        if not isinstance(body, str):
            raise ValueError("body must be a string")
        body = body.strip()
        reviewer = _reviewer_snapshot(viewer)
        with self._lock:
            pending = self._pending_review(set_id, reviewer["id"], create=bool(body))
            if pending is None:
                return self._set_state_unlocked(set_id, reviewer["id"])
            pending["reviewer"] = reviewer
            existing = next(
                (
                    comment
                    for comment in pending["comments"]
                    if comment.get("itemId") == item_id and comment.get("kind") == "note"
                ),
                None,
            )
            now = _now()
            if body:
                if existing:
                    existing["body"] = body
                    existing["updatedAt"] = now
                else:
                    pending["comments"].append(
                        {
                            "id": _new_id("cm"),
                            "itemId": item_id,
                            "kind": "note",
                            "body": body,
                            "annotation": None,
                            "createdAt": now,
                            "updatedAt": now,
                        }
                    )
                pending["updatedAt"] = now
            elif existing:
                pending["comments"].remove(existing)
                pending["updatedAt"] = now
                if not pending["comments"] and not pending.get("summary", "").strip():
                    self._data["reviews"].remove(pending)
            else:
                return self._set_state_unlocked(set_id, reviewer["id"])
            self._save()
            return self._set_state_unlocked(set_id, reviewer["id"])

    def add_annotation(self, set_id: str, item_id: str, body: str, annotation, viewer: dict) -> dict:
        set_id = self._validate_key(set_id, "setId")
        item_id = self._validate_key(item_id, "itemId")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("comment is required")
        normalized = _validate_annotation(annotation)
        reviewer = _reviewer_snapshot(viewer)
        with self._lock:
            pending = self._pending_review(set_id, reviewer["id"], create=True)
            pending["reviewer"] = reviewer
            now = _now()
            comment = {
                "id": _new_id("cm"),
                "itemId": item_id,
                "kind": "annotation",
                "body": body.strip(),
                "annotation": normalized,
                "createdAt": now,
                "updatedAt": now,
            }
            pending["comments"].append(comment)
            pending["updatedAt"] = now
            self._save()
            return {
                "comment": copy.deepcopy(comment),
                "set": self._set_state_unlocked(set_id, reviewer["id"]),
            }

    def delete_comment(self, comment_id: str, viewer: dict) -> dict:
        comment_id = self._validate_key(comment_id, "commentId")
        reviewer = _reviewer_snapshot(viewer)
        with self._lock:
            review, index, comment = self._find_comment(comment_id)
            if not review or comment is None:
                raise KeyError("comment not found")
            if review.get("state") == "pending" and review.get("reviewer", {}).get("id") != reviewer["id"]:
                raise KeyError("comment not found")
            if review.get("reviewer", {}).get("id") != reviewer["id"]:
                raise PermissionError("only the review author can delete a comment")
            if review.get("state") != "pending":
                raise ValueError("submitted review comments cannot be deleted")
            set_id = review["setId"]
            review["comments"].pop(index)
            review["updatedAt"] = _now()
            if not review["comments"] and not review.get("summary", "").strip():
                self._data["reviews"].remove(review)
            self._save()
            return self._set_state_unlocked(set_id, reviewer["id"])

    def discard_pending(self, set_id: str, viewer: dict) -> dict:
        set_id = self._validate_key(set_id, "setId")
        reviewer = _reviewer_snapshot(viewer)
        with self._lock:
            pending = self._pending_review(set_id, reviewer["id"], create=False)
            if pending:
                self._data["reviews"].remove(pending)
                self._save()
            return self._set_state_unlocked(set_id, reviewer["id"])

    def submit_review(self, set_id: str, event: str, summary: str, viewer: dict) -> dict:
        set_id = self._validate_key(set_id, "setId")
        if event not in REVIEW_EVENTS:
            raise ValueError("event must be COMMENT, APPROVE or REQUEST_CHANGES")
        if not isinstance(summary, str):
            raise ValueError("summary must be a string")
        summary = summary.strip()
        reviewer = _reviewer_snapshot(viewer)
        with self._lock:
            pending = self._pending_review(set_id, reviewer["id"], create=True)
            pending["reviewer"] = reviewer
            if not summary and not pending["comments"]:
                raise ValueError("请填写审阅总结或添加至少一条图片意见")
            now = _now()
            pending["summary"] = summary
            pending["event"] = event
            pending["state"] = "submitted"
            pending["submittedAt"] = now
            pending["updatedAt"] = now
            self._save()
            return {
                "review": copy.deepcopy(pending),
                "set": self._set_state_unlocked(set_id, reviewer["id"]),
            }

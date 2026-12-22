"""Build structured review reports for humans and coding agents."""

from __future__ import annotations

import copy
from datetime import datetime

EVENT_LABELS = {
    "COMMENT": "评论",
    "APPROVE": "通过",
    "REQUEST_CHANGES": "请求修改",
}
REVIEW_STATE_LABELS = {
    "unreviewed": "待审",
    "commented": "已评论",
    "changes": "需修改",
    "approved": "已通过",
}
SUBMITTER_KIND_LABELS = {"ai": "AI", "human": "真人"}


def _event_state(review):
    if not review:
        return "unreviewed"
    return {
        "APPROVE": "approved",
        "REQUEST_CHANGES": "changes",
        "COMMENT": "commented",
    }.get(review.get("event"), "commented")


def _review_summary(review):
    if not review:
        return None
    return {
        "id": review["id"],
        "reviewer": copy.deepcopy(review.get("reviewer", {})),
        "event": review.get("event"),
        "summary": review.get("summary", ""),
        "submittedAt": review.get("submittedAt"),
        "commentCount": len(review.get("comments", [])),
    }


def _sorted_reviews(reviews):
    return sorted(
        reviews,
        key=lambda r: (r.get("submittedAt") or "", r.get("createdAt") or "", r.get("id") or ""),
    )


def build_report(library: dict, state: dict, generated_at=None) -> dict:
    if generated_at is None:
        generated_at = datetime.now().astimezone()
    generated = generated_at.isoformat(timespec="seconds")

    all_reviews = [
        copy.deepcopy(review)
        for review in state.get("reviews", [])
        if isinstance(review, dict) and review.get("state") == "submitted"
    ]
    all_reviews = _sorted_reviews(all_reviews)
    reviews_by_set = {}
    for review in all_reviews:
        reviews_by_set.setdefault(review.get("setId"), []).append(review)

    summary = {
        "sets": len(library.get("sets", [])),
        "items": 0,
        "submissions": 0,
        "approvedSets": 0,
        "changesSets": 0,
        "commentedSets": 0,
        "unreviewedSets": 0,
        "reviews": 0,
        "reviewers": 0,
        "comments": 0,
        "annotations": 0,
        "reviewerNames": [],
    }
    reviewer_names = []

    report_sets = []
    for review_set in library.get("sets", []):
        reviews = _sorted_reviews(reviews_by_set.get(review_set["id"], []))
        latest = reviews[-1] if reviews else None
        review_state = _event_state(latest)
        summary["items"] += len(review_set.get("items", []))
        summary["submissions"] += 1 if review_set.get("submission") else 0
        summary["reviews"] += len(reviews)
        summary[f"{review_state}Sets"] += 1

        item_comments = {item["id"]: [] for item in review_set.get("items", [])}
        for review in reviews:
            reviewer = review.get("reviewer") or {}
            reviewer_name = reviewer.get("displayName") or reviewer.get("username") or "未知审阅人"
            if reviewer_name not in reviewer_names:
                reviewer_names.append(reviewer_name)
            for comment in review.get("comments", []):
                item_id = comment.get("itemId")
                if item_id not in item_comments:
                    continue
                entry = {
                    "id": comment.get("id"),
                    "reviewId": review.get("id"),
                    "reviewEvent": review.get("event"),
                    "reviewer": copy.deepcopy(reviewer),
                    "submittedAt": review.get("submittedAt"),
                    "kind": comment.get("kind", "note"),
                    "body": comment.get("body", ""),
                    "annotation": copy.deepcopy(comment.get("annotation")),
                    "createdAt": comment.get("createdAt"),
                    "updatedAt": comment.get("updatedAt"),
                }
                item_comments[item_id].append(entry)
                summary["comments"] += 1
                if entry["annotation"]:
                    summary["annotations"] += 1

        items = []
        for item in review_set.get("items", []):
            comments = item_comments.get(item["id"], [])
            items.append(
                {
                    "id": item["id"],
                    "number": item.get("number"),
                    "title": item.get("title"),
                    "file": item.get("name"),
                    "path": item.get("path"),
                    "sha256": item.get("sha256"),
                    "comments": comments,
                    "annotations": [c["annotation"] for c in comments if c["annotation"]],
                }
            )

        report_sets.append(
            {
                "id": review_set["id"],
                "ip": review_set["ip"],
                "ipLabel": review_set["ipLabel"],
                "name": review_set["name"],
                "revisionBase": review_set.get("revisionBase"),
                "submission": copy.deepcopy(review_set.get("submission")),
                "reviewState": review_state,
                "latestReview": _review_summary(latest),
                "reviews": reviews,
                "items": items,
            }
        )

    summary["reviewers"] = len(reviewer_names)
    summary["reviewerNames"] = reviewer_names
    return {
        "tool": "Berry Visual Review Studio",
        "schema": 2,
        "generatedAt": generated,
        "summary": summary,
        "sets": report_sets,
    }


def _region_text(annotation: dict) -> str:
    pct = lambda value: round(float(value) * 100)
    return (
        f"x={pct(annotation['x'])}%, y={pct(annotation['y'])}%, "
        f"w={pct(annotation['w'])}%, h={pct(annotation['h'])}%"
    )


def _review_comments_lines(review: dict, review_set: dict) -> list[str]:
    item_lookup = {item["id"]: item for item in review_set.get("items", [])}
    grouped = {}
    order = []
    for comment in review.get("comments", []):
        item_id = comment.get("itemId")
        if item_id not in item_lookup:
            continue
        if item_id not in grouped:
            grouped[item_id] = []
            order.append(item_id)
        grouped[item_id].append(comment)
    lines = []
    for item_id in order:
        item = item_lookup[item_id]
        number = f"{item['number']:02d}" if item.get("number") is not None else item["id"]
        lines.append(f"- **{number} · {item.get('title') or item.get('file')}** (`{item.get('path')}`)")
        for comment in grouped[item_id]:
            body = (comment.get("body") or "").strip()
            annotation = comment.get("annotation")
            if annotation:
                lines.append(f"  - 圈选批注（区域 {_region_text(annotation)}）：{body}")
            else:
                lines.append(f"  - 图片意见：{body}")
    return lines


def _reviewer_text(review: dict) -> str:
    reviewer = review.get("reviewer") or {}
    display = reviewer.get("displayName") or reviewer.get("username") or "未知审阅人"
    username = reviewer.get("username")
    return f"{display} (@{username})" if username and username != display else display


def _submission_text(review_set: dict) -> str:
    submission = review_set.get("submission")
    if not submission:
        return ""
    submitter = submission.get("submitter") or {}
    kind = SUBMITTER_KIND_LABELS.get(submitter.get("kind"), submitter.get("kind") or "未知")
    name = submitter.get("name") or "未知提交人"
    tool = f" · {submitter.get('tool')}" if submitter.get("tool") else ""
    return (
        f"{kind} {name}{tool} · 目标 IP：{submission.get('targetIpLabel') or submission.get('targetIp') or '-'}"
        f" · {submission.get('submittedAt') or '-'}"
    )


def build_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# Berry Visual Review Studio · 审图报告",
        "",
        f"生成时间：{report['generatedAt']}",
        "",
        "## 汇总",
        "",
        "| 指标 | 数量 |",
        "| --- | ---: |",
        f"| 素材套 | {s['sets']} |",
        f"| 图片总数 | {s['items']} |",
        f"| 待审提交套数 | {s['submissions']} |",
        f"| 已通过套数 | {s['approvedSets']} |",
        f"| 请求修改套数 | {s['changesSets']} |",
        f"| 仅评论套数 | {s['commentedSets']} |",
        f"| 未审套数 | {s['unreviewedSets']} |",
        f"| 已提交审阅 | {s['reviews']} |",
        f"| 审阅人 | {s['reviewers']} |",
        f"| 图片意见 / 批注 | {s['comments']} / {s['annotations']} |",
        "",
        "## 各套状态",
        "",
        "| IP | 素材套 | 提交人 | 审阅状态 | 最新审阅人 | 审阅数 | 意见数 |",
        "| --- | --- | --- | --- | --- | ---: | ---: |",
    ]
    for review_set in report["sets"]:
        latest = review_set.get("latestReview") or {}
        latest_reviewer = latest.get("reviewer") or {}
        latest_name = latest_reviewer.get("displayName") or latest_reviewer.get("username") or "-"
        comment_count = sum(len(item.get("comments", [])) for item in review_set.get("items", []))
        submission = review_set.get("submission")
        submitter = "-"
        if submission:
            person = submission.get("submitter") or {}
            submitter = f"{SUBMITTER_KIND_LABELS.get(person.get('kind'), person.get('kind') or '未知')} {person.get('name') or '未知'}"
        lines.append(
            f"| {review_set['ipLabel']} | {review_set['name']} | {submitter} | "
            f"{REVIEW_STATE_LABELS.get(review_set['reviewState'], review_set['reviewState'])} | "
            f"{latest_name} | {len(review_set.get('reviews', []))} | {comment_count} |"
        )

    def section(title: str, predicate, include_comments=True):
        entries = []
        for review_set in report["sets"]:
            if not predicate(review_set):
                continue
            entries.append("")
            entries.append(f"### {review_set['ipLabel']} · {review_set['name']}")
            entries.append("")
            if review_set.get("submission"):
                entries.append(f"提交：{_submission_text(review_set)}")
                entries.append("")
            latest = review_set.get("latestReview")
            if latest:
                entries.append(
                    f"最新审阅：**{EVENT_LABELS.get(latest.get('event'), latest.get('event'))}** · "
                    f"{_reviewer_text(latest)} · {latest.get('submittedAt') or '-'}"
                )
                if latest.get("summary"):
                    entries.append("")
                    entries.append(f"> {latest['summary']}")
                if include_comments:
                    full_latest = review_set["reviews"][-1] if review_set.get("reviews") else None
                    detail_lines = _review_comments_lines(full_latest, review_set) if full_latest else []
                    if detail_lines:
                        entries.append("")
                        entries.extend(detail_lines)
                    else:
                        entries.append("")
                        entries.append("（该次审阅没有逐图意见。）")
            else:
                entries.append("尚无已提交的审阅。")
        if not entries:
            return [f"## {title}", "", "（无）", ""]
        return [f"## {title}"] + entries + [""]

    lines.append("")
    lines.extend(
        section(
            "待修改清单",
            lambda rs: (rs.get("latestReview") or {}).get("event") == "REQUEST_CHANGES",
        )
    )
    lines.extend(
        section(
            "已通过",
            lambda rs: (rs.get("latestReview") or {}).get("event") == "APPROVE",
        )
    )
    lines.extend(
        section(
            "仅评论 / 待确认",
            lambda rs: (rs.get("latestReview") or {}).get("event") == "COMMENT",
        )
    )
    lines.extend(
        section(
            "未审",
            lambda rs: not rs.get("latestReview"),
            include_comments=False,
        )
    )

    timeline = []
    for review_set in report["sets"]:
        if not review_set.get("reviews"):
            continue
        if timeline:
            timeline.append("")
        timeline.append(f"### {review_set['ipLabel']} · {review_set['name']}")
        timeline.append("")
        for review in review_set["reviews"]:
            event = EVENT_LABELS.get(review.get("event"), review.get("event"))
            summary_text = (review.get("summary") or "").strip() or "（无总结）"
            timeline.append(
                f"- **{event}** · {_reviewer_text(review)} · {review.get('submittedAt') or '-'} · "
                f"{len(review.get('comments', []))} 条意见 — {summary_text}"
            )
    lines.extend(["## 审阅时间线", ""])
    lines.extend(timeline or ["（尚无已提交审阅）"])
    lines.append("")

    if not any(rs.get("reviews") for rs in report["sets"]):
        lines.extend(["## 说明", "", "本次导出前尚未提交任何 GitHub 风格 Review。", ""])
    return "\n".join(lines).rstrip() + "\n"

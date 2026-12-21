"""Build structured review reports (JSON + Markdown) for humans and coding agents."""

from __future__ import annotations

from datetime import datetime

STATUS_LABELS = {
    "unreviewed": "未审",
    "approved": "已通过",
    "changes": "需修改",
    "rejected": "已淘汰",
}


def item_key(set_id: str, item_id: str) -> str:
    return f"{set_id}::{item_id}"


def _annot_summary(annotation: dict) -> str:
    pct = lambda v: round(float(v) * 100)
    region = f"x={pct(annotation['x'])}%, y={pct(annotation['y'])}%, w={pct(annotation['w'])}%, h={pct(annotation['h'])}%"
    return f"批注（区域 {region}）：{annotation['comment']}"


def build_report(library: dict, state: dict, generated_at=None) -> dict:
    if generated_at is None:
        generated_at = datetime.now().astimezone()
    generated = generated_at.isoformat(timespec="seconds")
    state_items = state.get("items", {})

    summary = {
        "sets": len(library["sets"]),
        "items": 0,
        "unreviewed": 0,
        "approved": 0,
        "changes": 0,
        "rejected": 0,
        "annotations": 0,
        "annotatedItems": 0,
    }
    report_sets = []
    for review_set in library["sets"]:
        counts = {"unreviewed": 0, "approved": 0, "changes": 0, "rejected": 0}
        items = []
        for item in review_set["items"]:
            key = item_key(review_set["id"], item["id"])
            stored = state_items.get(key, {})
            status = stored.get("status", "unreviewed")
            if status not in counts:
                status = "unreviewed"
            note = stored.get("note", "")
            annotations = stored.get("annotations", [])
            counts[status] += 1
            summary["items"] += 1
            summary[status] += 1
            summary["annotations"] += len(annotations)
            if annotations:
                summary["annotatedItems"] += 1
            items.append(
                {
                    "id": item["id"],
                    "number": item["number"],
                    "title": item["title"],
                    "file": item["name"],
                    "path": item["path"],
                    "sha256": item["sha256"],
                    "status": status,
                    "note": note,
                    "annotations": annotations,
                    "updatedAt": stored.get("updatedAt"),
                }
            )
        report_sets.append(
            {
                "id": review_set["id"],
                "ip": review_set["ip"],
                "ipLabel": review_set["ipLabel"],
                "name": review_set["name"],
                "counts": counts,
                "items": items,
            }
        )

    return {
        "tool": "Berry Visual Review Studio",
        "schema": 1,
        "generatedAt": generated,
        "summary": summary,
        "sets": report_sets,
    }


def _item_lines(items):
    lines = []
    for item in items:
        number = f"{item['number']:02d}" if item["number"] is not None else item["id"]
        lines.append(f"- **{number} · {item['title']}** (`{item['path']}`)")
        if item["note"].strip():
            lines.append(f"  - 修改意见：{item['note'].strip()}")
        for annotation in item["annotations"]:
            lines.append(f"  - {_annot_summary(annotation)}")
    return lines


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
        f"| 素材套数 | {s['sets']} |",
        f"| 图片总数 | {s['items']} |",
        f"| 已通过 | {s['approved']} |",
        f"| 需修改 | {s['changes']} |",
        f"| 已淘汰 | {s['rejected']} |",
        f"| 未审 | {s['unreviewed']} |",
        f"| 批注 | {s['annotations']} |",
        "",
        "## 各套进度",
        "",
        "| IP | 素材套 | 通过 | 需修改 | 淘汰 | 未审 | 批注 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    reviewed_any = False
    for review_set in report["sets"]:
        c = review_set["counts"]
        ann = sum(len(i["annotations"]) for i in review_set["items"])
        if c["approved"] or c["changes"] or c["rejected"] or ann:
            reviewed_any = True
        lines.append(
            f"| {review_set['ipLabel']} | {review_set['name']} | {c['approved']} | {c['changes']} | {c['rejected']} | {c['unreviewed']} | {ann} |"
        )

    def section(title: str, predicate):
        entries = []
        for review_set in report["sets"]:
            matched = [i for i in review_set["items"] if predicate(i)]
            if not matched:
                continue
            entries.append("")
            entries.append(f"### {review_set['ipLabel']} · {review_set['name']}")
            entries.append("")
            entries.extend(_item_lines(matched))
        if not entries:
            return [f"## {title}", "", "（无）", ""]
        return [f"## {title}"] + entries + [""]

    lines.append("")
    lines.extend(section("待修改清单", lambda i: i["status"] == "changes"))
    lines.extend(section("已通过", lambda i: i["status"] == "approved"))
    lines.extend(section("已淘汰", lambda i: i["status"] == "rejected"))
    lines.extend(
        section(
            "仅批注 / 备注（尚未标记状态）",
            lambda i: i["status"] == "unreviewed" and (i["note"].strip() or i["annotations"]),
        )
    )
    if not reviewed_any:
        lines.extend(["## 说明", "", "本次导出前尚未对任何图片进行审核标记。", ""])
    return "\n".join(lines).rstrip() + "\n"
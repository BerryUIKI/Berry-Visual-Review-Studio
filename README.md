# Berry Visual Review Studio

A local-first visual review workbench for the Berry character IP asset pipeline (Huayuqi / 花雨琦 and 花有财).

It reads the visual studio's exported sticker sets read-only, accepts new AI- or human-submitted image sets into a local pending queue, and lets logged-in reviewers leave GitHub-style review comments before submitting a signed review. Review state and exported reports stay under `.local/` and never enter Git.

Licensed under the Apache License 2.0. See [`LICENSE`](LICENSE).

## Quick start

```powershell
cd <path-to-Berry-Visual-Review-Studio>
python app.py
```

Or double-click `start.bat`. The browser opens `http://127.0.0.1:8787/` (a free local port is chosen automatically when 8787 is busy).

If the exports directory does not exist yet, the server still starts in waiting mode with an empty export library. Reviewer login, pending submissions, and review state remain available; after the exports directory appears, click the `↻` rescan button to pick it up without restarting the server.

Requires Python 3.9+ and uses the standard library only; there are no dependencies to install.

### Options

```powershell
python app.py --exports <exports directory> --data-dir <local state directory> --port 8787 --no-open
```

Defaults:

- `--exports`: `../berry-ai-visual-studio/03-assets/exports` (relative to the workspace container)
- `--data-dir`: `./.local` (ignored by Git)

## Review workflow

1. **Create or log in to a reviewer account.** Reviewer accounts are local to this device. Passwords are stored as PBKDF2-HMAC-SHA256 hashes in `.local/accounts.json`; session cookies are HMAC-signed and HTTP-only.
2. **Open a set or a pending submission.** A reviewer can write per-image notes and draw rectangular annotations. Draft comments are stored in that reviewer's pending review and are invisible to other reviewers.
3. **Submit the review GitHub-style.** Choose `评论` (`COMMENT`), `通过` (`APPROVE`), or `请求修改` (`REQUEST_CHANGES`), add a summary, and submit. The review becomes immutable, is signed with the reviewer account and timestamp, and appears in the set's review timeline.
4. **Export the report.** Click `导出审图报告` to write `review-<timestamp>.md` / `.json` plus `review-latest.*` under `.local/reports/`.
5. **Hand the JSON to Codex.** The report includes each set's latest review state, the signed review timeline, and per-image comments with normalized `0–1` annotation coordinates.

### Pending intake for AI or human submitters

Click `＋ 提交待审` in the top bar to drag in images from a human submitter or an AI agent. The form records:

- title and target IP
- submitter kind (`ai` or `human`) and name / tool
- optional description
- up to 80 PNG / JPG / WEBP / GIF images, up to 16 MB each and 64 MB total

Submitted files are stored at `.local/submissions/<submission-id>/` and automatically appear in the sidebar under `待审提交` with `待审` state. The same action is available through the HTTP API for automated agents.

## HTTP API

All state-changing API calls use `Content-Type: application/json` and are bound to `127.0.0.1` only. Reviewer mutations require the session cookie created by login or registration; submission intake does not require a reviewer account because the submitter identity is carried in the payload.

### Auth and library

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/auth/session` | Current logged-in user and whether local accounts exist |
| `POST` | `/api/auth/register` | Create a local reviewer account: `{username, displayName, password}` |
| `POST` | `/api/auth/login` | Log in with `{username, password}` |
| `POST` | `/api/auth/logout` | Clear the session cookie |
| `GET` | `/api/library` | Scan export sets and local pending submissions |
| `GET` | `/api/state` | Submitted reviews plus the current viewer's private pending reviews |
| `GET` | `/api/submissions` | List pending submission metadata |

### Submit content for review

`POST /api/submissions` accepts base64 image files in JSON. A data URL (`data:image/png;base64,...`) or raw base64 string is accepted in `files[].data`.

```json
{
  "title": "DollarHua 2026 New Year stickers",
  "ip": "dollarhua",
  "description": "First pass from the generator; check hands and text.",
  "submitter": {
    "name": "Generator Agent",
    "kind": "ai",
    "tool": "Codex"
  },
  "files": [
    {"name": "01-hello.png", "data": "iVBORw0KGgo..."},
    {"name": "02-bye.png", "data": "iVBORw0KGgo..."}
  ]
}
```

`submitter.kind` must be `ai` or `human`. `ip` may be `huayuqi`, `dollarhua`, or `other`. A successful response (`201`) contains the stored submission metadata and the scanned pending set, including the `/submission-files/<id>/<filename>` media URLs.

### GitHub-style review endpoints

| Method | Path | Body | Purpose |
| --- | --- | --- | --- |
| `POST` | `/api/review/note` | `{setId, itemId, body}` | Upsert the current draft's per-image note; an empty body removes it |
| `POST` | `/api/review/annotation` | `{setId, itemId, body, annotation: {x, y, w, h, shape}}` | Add a rectangular draft annotation (`shape` is `rect`, coordinates normalized to `0–1`) |
| `POST` | `/api/review/comment/delete` | `{commentId}` | Delete a comment from the current reviewer's pending draft |
| `POST` | `/api/review/discard` | `{setId}` | Discard the current reviewer's pending draft |
| `POST` | `/api/review/submit` | `{setId, event, summary}` | Submit the pending review with `event` = `COMMENT`, `APPROVE`, or `REQUEST_CHANGES` |
| `GET` | `/api/report?format=json\|md` | — | Render the current report without writing files |
| `POST` | `/api/export` | `{}` | Write timestamped `.md` and `.json` reports under `.local/reports/` |

Media routes:

- `GET /files/<export-relative-path>` serves images under the read-only exports root.
- `GET /submission-files/<submission-id>/<filename>` serves images under `.local/submissions/`.

## Report schema 2

Exported JSON is designed for coding agents as well as humans:

```json
{
  "tool": "Berry Visual Review Studio",
  "schema": 2,
  "generatedAt": "2026-12-22T14:20:00+08:00",
  "summary": {
    "sets": 3,
    "items": 49,
    "submissions": 1,
    "approvedSets": 0,
    "changesSets": 1,
    "commentedSets": 0,
    "unreviewedSets": 2,
    "reviews": 1,
    "reviewers": 1,
    "comments": 2,
    "annotations": 1
  },
  "sets": [
    {
      "id": "submissions/20261222-142000-abc123",
      "reviewState": "changes",
      "latestReview": {
        "id": "rv-1234567890",
        "reviewer": {"id": "usr-...", "username": "alice", "displayName": "小艾"},
        "event": "REQUEST_CHANGES",
        "summary": "Fix the hands first.",
        "submittedAt": "2026-12-22T14:18:00+08:00",
        "commentCount": 2
      },
      "reviews": [
        {
          "id": "rv-1234567890",
          "event": "REQUEST_CHANGES",
          "summary": "Fix the hands first.",
          "submittedAt": "2026-12-22T14:18:00+08:00"
        }
      ],
      "items": [
        {
          "id": "01",
          "title": "hello",
          "path": "submissions/20261222-142000-abc123/01-hello.png",
          "comments": [
            {
              "kind": "annotation",
              "body": "The hand has an extra finger.",
              "annotation": {"shape": "rect", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.25}
            }
          ]
        }
      ]
    }
  ]
}
```

`reviewState` is one of `unreviewed`, `commented`, `changes`, or `approved`, derived from the latest submitted review. Pending drafts are never included in exported reports.

## Features

- Scans `exports/<ip>/<set>/upload/stickers/*.png` when the exports tree is available; tolerates a missing exports directory for unattended waiting and later rescan.
- Adds local pending submissions from AI or human submitters into the same sidebar and review workspace.
- Reviewer login with local accounts, signed sessions, and signed review submissions.
- GitHub-style review drafting: private pending comments and annotations, then one signed `COMMENT` / `APPROVE` / `REQUEST_CHANGES` submission and timeline.
- Per-image notes and normalized rectangular annotations; submitted reviews are immutable.
- WeChat chat preview with light / dark themes at realistic sticker size.
- Version compare: matches `-R2` revisions with their base set and labels pairs `已修改` / `相同`.
- Related files: preview, extras, change sheet, and `source/` originals from export sets.
- Markdown and JSON report export plus copy-pending-list actions.

## Project layout

```text
app.py                 CLI entry point and local server launcher
bvrs/accounts.py       Local reviewer accounts, password hashing and signed sessions
bvrs/library.py        Scans exports and local submissions into a normalized library
bvrs/submissions.py    Validates and stores AI / human pending submissions
bvrs/store.py          Pending reviews, submitted reviews, comments and annotations
bvrs/report.py         Schema 2 JSON report and Markdown review report
bvrs/server.py         Local HTTP server and JSON API (bound to 127.0.0.1)
web/                   Single-page front end (no build step)
tests/                 Standard-library unittest suite
.local/                Runtime accounts, review state, submissions and reports (ignored by Git)
```

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Scope and roadmap

- Currently indexes WeChat sticker exports under `upload/stickers`; role sheets, turnarounds, comics and notebooks can be added as additional asset types later.
- The server binds to `127.0.0.1` only and has no multi-device sync; local accounts and sessions are device-local.
- GitHub-style status checks, CI workflows, and operations project registration are not included yet.
- This is an internal local tool, not part of the Omera product line.

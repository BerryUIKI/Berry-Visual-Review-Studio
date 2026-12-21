# Berry Visual Review Studio

A local-first visual review workbench for the Berry character IP asset pipeline (Huayuqi / 花雨琦 and 花有财).

It reads the visual studio's export tree read-only, lets the operator review every sticker one by one, and produces a structured report that a coding agent can execute against. It is an internal tool developed in its own repository, separate from the Omera product line.

Licensed under the Apache License 2.0. See [`LICENSE`](LICENSE).

## Quick start

```powershell
cd E:\work\Berry-Work\Berry-Workspace\berry-visual-review-studio
python app.py
```

or double-click `start.bat`. The browser opens `http://127.0.0.1:8787/` (a free port is chosen automatically when 8787 is busy).

Requires Python 3.9+ and uses the standard library only; no dependencies to install.

### Options

```powershell
python app.py --exports <exports directory> --data-dir <local state directory> --port 8787 --no-open
```

Defaults:

- `--exports`: `../berry-ai-visual-studio/03-assets/exports` (relative to this repository in the workspace container)
- `--data-dir`: `./.local` (ignored by Git)

## Features

- Scans `exports/<ip>/<set>/upload/stickers/*.png`; on the current visual studio tree that is 10 sets / 228 stickers (花雨琦 7 sets, 花有财 3 sets).
- Sidebar groups sets by IP with progress and counts; content area supports overview cards and filters (all / unreviewed / needs changes / approved / rejected / annotated).
- Per-sticker review: `A` approve, `R` needs changes, `X` reject, `U` reset to unreviewed, `←` / `→` previous / next, `Esc` close.
- Per-sticker revision notes with automatic saving.
- Localized annotations: press `C` (or click 圈选批注), drag a rectangle on the image, type the comment and press Enter. Coordinates are stored normalized to 0–1 of image width/height.
- WeChat chat preview with light / dark theme at realistic sticker size.
- Version compare: matches `-R2` revisions with their base set, shows pairs side by side and labels each pair `已修改` / `相同`.
- Related files: open the set preview, extras, change sheet and `source/` originals directly.
- Export review report: writes `review-<timestamp>.md` / `.json` into `.local/reports/` (plus `review-latest.*`), with download and copy-pending-list actions.

## Agent workflow

1. Review in Berry Visual Review Studio: set statuses, write notes and draw annotations.
2. Click 导出审图报告 and hand the Markdown or `.local/reports/review-latest.json` to Codex.
3. Codex reads `sets[].items[]` (`status`, `note`, `annotations` with normalized `x/y/w/h`) and produces the revised assets.
4. Export a new set, rescan in the workbench and review again; older revisions stay available for comparison.

## Project layout

```text
app.py                 CLI entry point and local server launcher
bvrs/library.py        Scans exports into a normalized library with SHA-256 hashes
bvrs/store.py          Local JSON review state (status, notes, annotations, history)
bvrs/report.py         Structured JSON report and Markdown review report
bvrs/server.py         Local HTTP server and JSON API (bound to 127.0.0.1)
web/                   Single-page front end (no build step)
tests/                 Standard-library unittest suite
.local/                Runtime state and exported reports (ignored by Git)
```

### API overview

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/library` | Scan exports and return sets and items |
| `GET` | `/api/state` | Return the saved review state |
| `POST` | `/api/item` | Update status and/or note for one item (`key = <setId>::<itemId>`) |
| `POST` | `/api/item/annotation` | Add a rectangle annotation |
| `POST` | `/api/item/annotation/delete` | Delete an annotation |
| `GET` | `/api/report?format=md\|json` | Render the report |
| `POST` | `/api/export` | Write report files to `.local/reports/` |
| `GET` | `/files/<relative path>` | Serve images under the exports root |

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Scope and roadmap

- Currently indexes WeChat sticker sets under `upload/stickers`. Character sheets, turnarounds, comics and notebooks can be added as additional asset types later.
- Binds to `127.0.0.1` only and has no authentication.
- The repository is not registered in `berry-operations/config/projects.json`.

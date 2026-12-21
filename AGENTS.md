# Berry Visual Review Studio

Internal local-first review workbench for the visual assets produced in `../berry-ai-visual-studio` (Huayuqi / 花雨琦 and 花有财 character IPs). It reads the visual studio's `03-assets/exports` tree read-only and stores review state locally.

## Rules

- Workspace authority and Git policy: read `../berry-operations/AGENTS.md`, `workflows/COLLABORATION.md` and `workflows/TASK_LIFECYCLE.md` when working across repositories.
- This is a separate internal tool, not a public product and not part of the Omera product line.
- The visual studio repository owns the source assets, production records and publishing decisions. This tool only indexes exported files; never edit or rebuild assets from here without the owning task.
- Review state, exported reports and test data live under `.local/` and are ignored by Git. Do not commit local device paths, secrets or generated reports.
- Runtime dependencies: Python standard library only. Do not add third-party Python packages without an owner decision.
- UI text is Simplified Chinese (the operator's working language); agent instructions and code-facing docs are English.
- Validate changes with `python -m unittest discover -s tests -v`. For UI changes, start the server and smoke-test in a real browser.

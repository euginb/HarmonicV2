---
name: gsk-task-continue
version: 1.0.0
description: Send a follow-up instruction to an existing task project — use this to
  edit, revise, extend, or converse with a task's deliverable (e.g. 'add a slide on
  pricing', 'shorten the intro') instead of `task create`, which mints and bills a
  brand-new task. Works for any task type (slides, docs, sheets, deep_research, website,
  super_agent, ...). The project must belong to you or be shared with you with edit
  (write) permission. Submits and returns immediately by default (poll `task status`);
  pass wait=true for the legacy blocking run.
metadata:
  category: general
  generated_by: genspark_tool_cli/generate_skills.py
  requires:
    bins:
    - gsk
  cliHelp: gsk task ask --help
---

# gsk-task-continue

**PREREQUISITE:** Read `../gsk-shared/SKILL.md` for auth, global flags, and security rules.

Send a follow-up instruction to an existing task project — use this to edit, revise, extend, or converse with a task's deliverable (e.g. 'add a slide on pricing', 'shorten the intro') instead of `task create`, which mints and bills a brand-new task. Works for any task type (slides, docs, sheets, deep_research, website, super_agent, ...). The project must belong to you or be shared with you with edit (write) permission. Submits and returns immediately by default (poll `task status`); pass wait=true for the legacy blocking run.

## Usage

```bash
gsk task ask [options]
```

## Flags

| Flag | Required | Description |
|------|----------|-------------|
| `<project_id>` (positional) | Yes | The task's project_id — from `gsk task status <run_id>` once an async submit started executing, or data.project_id of a blocking (--wait true) run. An async submit's run id (sb_task_run::…) also works once the run has a project. (string) |
| `-m`, `--message` | Yes | The follow-up instruction to send to the task agent — state concretely what to change, add, or redo. The agent already has the project's own history. (string) |
| `--file_urls` | No | Files for this follow-up (file-wrapper, http(s) or aidrive:// URLs; the CLI `--file` flag uploads local files into it). They ride on the follow-up message as attachments, exactly like `task create --file` — e.g. a new reference image for a Design revision. (array) |
| `--artifact_refs` | No | Downloadable artifact ids from `task artifacts` to attach to this turn. The caller must have read access to the source project. Export entries marked requires_export first and use file_urls for those. (array) |
| `--approve_spend` | No | Only for a video task that stopped holding paid generations for approval (`held_spend: true` in `task status` / `task info`), and only after the USER said yes to that price; never on your own judgment. Pass the `held_spend_quote` value shown with the price they approved: the held calls then run exactly as quoted, and the next video call dearer than a draft is held and quoted again. A quote that changed since (a different price or plan) is refused, so a yes never starts something the user did not see. Without it, `message` is an answer in words: the held calls are dropped and the agent prices its next ones again. (string) |
| `--wait` | No | Default false: the follow-up is SUBMITTED to the durable runtime and this call returns immediately with its run_id — poll `gsk task status <run_id>`. Pass true to block until the turn completes and get the full result inline (legacy behavior; can take minutes, so set your shell timeout to 1800000 ms). (boolean) |

## Local File Support

Parameters that accept URLs (`--file_urls`) also accept local file paths. The CLI automatically uploads local files before sending to the API.

## See Also

- [gsk-shared](../gsk-shared/SKILL.md) — Authentication and global flags

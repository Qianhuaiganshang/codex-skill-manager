# Codex Skill Manager

A local web UI for browsing, filtering, installing, and deleting Codex skills.

The app reads your local Codex skills directory, groups skills by their `SKILL.md`
metadata, and provides a small management page at `http://127.0.0.1:4876`.

## Features

- Browse user-installed skills from `~/.codex/skills`.
- Browse system skills from `~/.codex/skills/.system` as read-only.
- Auto-categorize skills from their names and descriptions.
- Search and filter by category or source.
- Permanently delete user-installed skills with a confirmation prompt.
- Install skills from GitHub by calling Codex's built-in `skill-installer`.

## Requirements

- Python 3.10 or newer.
- Codex installed with a local `~/.codex/skills` directory.
- For GitHub installs, Codex's built-in `skill-installer` skill must exist at
  `~/.codex/skills/.system/skill-installer`.

## Run

From this repository:

```powershell
python .\server.py
```

Then open:

```text
http://127.0.0.1:4876
```

On Windows, you can also use:

```powershell
.\start.ps1
```

If you are using Command Prompt, run:

```cmd
start.bat
```

To use another port:

```powershell
$env:SKILL_MANAGER_PORT = "4880"
python .\server.py
```

## Install From GitHub

Supported input formats:

```text
github.com/owner/repo/tree/main/path/to/skill
owner/repo:path/to/skill
owner/repo/path/to/skill
```

After installing a new skill, restart Codex so the current session can discover
it.

## Safety

Deletion is permanent. The UI requires typing `DELETE` before removing a
user-installed skill. System skills under `.system` are shown as read-only and
cannot be deleted from this tool.

## License

MIT

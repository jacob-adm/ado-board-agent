# ado-board-agent

[![Release](https://img.shields.io/github/v/release/jacob-adm/ado-board-agent?style=flat-square&color=0F6378&label=release)](https://github.com/jacob-adm/ado-board-agent/releases/latest) [![Python](https://img.shields.io/badge/python-%3E%3D3.9-0F6378?style=flat-square)](https://github.com/jacob-adm/ado-board-agent/blob/main/pyproject.toml) [![License](https://img.shields.io/badge/license-Apache--2.0-0F6378?style=flat-square)](https://github.com/jacob-adm/ado-board-agent#license) [![Tests](https://github.com/jacob-adm/ado-board-agent/actions/workflows/test.yml/badge.svg)](https://github.com/jacob-adm/ado-board-agent/actions/workflows/test.yml)

Runs any coding agent from Azure DevOps Boards cards, through the REST API.

Tag a card `ready`. The tool claims it, starts your agent in its own git worktree, runs your checks, and opens a pull request with the result written on the card. When the pull request is merged, it closes the card. It never merges.

A coding agent that works from a board has two problems that the board does not solve:

- **Two agents can take the same card.** In a small benchmark of another tool, two sessions that were given the same card both built it, in two of two tries. Here the second claim is refused before its agent starts.
- **"Done" is easy to write.** A card is closed only when its checks passed and its pull request is merged. In Azure Repos, the merged commit must also be the one that was checked.

The [benchmark](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/benchmark.md) was fixed before any tool was run. The [results](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/benchmark-results.md) say what it does not show.

If you can use GitHub Copilot, or want a platform for a team, see [Other tools](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/other-tools.md) first.

Early version. [Limitations and security](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/limitations-and-security.md) lists what was run on the real service and what was not. Not affiliated with or endorsed by Microsoft.

## Example output

Two agents claim one card at the same moment, each from its own clone:

<p align="center"><img src="https://raw.githubusercontent.com/jacob-adm/ado-board-agent/main/docs/screenshots/claim.svg" alt="Two ado-board-agent claim commands for card 1: the first claims it, the second answers that the card was changed by somebody else at the same moment and exits with status 3"></p>

The agent that has the card, up to the finished state:

<p align="center"><img src="https://raw.githubusercontent.com/jacob-adm/ado-board-agent/main/docs/screenshots/card.svg" alt="ado-board-agent run, report and finish: finish is refused with exit status 4 while the pull request is not merged, and closes the card after the merge"></p>

Both were recorded against the test server in this repository, with a scripted agent.

## Requirements

- Python 3.9 or later on macOS, Linux or Windows, and git. No other packages.
- An Azure DevOps project, and a personal access token with **Work Items: Read & write**. For code in Azure Repos, also **Code: Read & write**.
- A coding agent that reads its task from standard input, for example `claude -p` or `codex exec -`.

## Install

Into a virtual environment, from GitHub:

```sh
python3 -m venv .venv
.venv/bin/pip install git+https://github.com/jacob-adm/ado-board-agent
```

From a clone:

```sh
git clone https://github.com/jacob-adm/ado-board-agent
cd ado-board-agent
python3 -m venv .venv
.venv/bin/pip install .
```

The command is then `.venv/bin/ado-board-agent`. On Windows, write `python` for `python3` and `.venv\Scripts` for `.venv/bin`, here and below.

## How it works

1. **Claim.** The card moves to its first in-progress state and `ready` becomes `agent-working`. The update carries the revision that was read, so Azure DevOps refuses it if the card has changed since. Two agents cannot claim one card.
2. **Run.** Your agent starts in a new worktree beside the repository, with the card's text on standard input. The text is marked as written by other people. The tool removes its Azure DevOps token from the agent's environment.
3. **Report.** Your checks run on the agent's commit. If they pass, the branch is pushed, a pull request is opened, and the result goes on the card. If they fail, nothing is pushed.
4. **Finish.** The card moves to its finished state only when the pull request is merged. In Azure Repos, the merged commit must also be the one that passed the checks. If "Complete associated work items" is on when the pull request is completed, Azure DevOps closes the card itself. Run `finish` all the same: it makes the same checks, removes `agent-working` and adds the closing comment.

A card that cannot be finished goes back to its first state with the tag `agent-blocked` and the reason in a comment. States and card types are read from the project, not set by hand. The Agile process was used on the real service, Basic and Scrum only against the test server.

## Commands

```text
ado-board-agent next                              show the first ready card
ado-board-agent claim CARD                        take a ready card
ado-board-agent run CARD                          start your agent on a claimed card
ado-board-agent report CARD                       run the checks, push, open the pull request, write on the card
ado-board-agent finish CARD                       close the card once the pull request is merged
ado-board-agent watch [--once] [--interval N]     repeat all steps, one card at a time
```

All take `--json` and `--dry-run`. Exit status: 0 done, 1 error, 2 wrong usage, 3 nothing to claim, 4 card not finished. See [Commands](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/commands.md).

## Quick start

Put `.ado-board-agent.json` in the root of your repository:

```json
{
  "organization": "https://dev.azure.com/your-org",
  "project": "Your Project",
  "agent": ["claude", "-p", "--permission-mode", "acceptEdits"],
  "checks": [["python3", "-m", "unittest", "discover", "tests"]]
}
```

Then, in that repository, with the path of your virtual environment:

```sh
source /path/to/.venv/bin/activate
export ADO_TOKEN_FILE=~/.config/ado/token
ado-board-agent next
ado-board-agent watch --once --dry-run
ado-board-agent watch --once
```

In Windows PowerShell the first two lines are `C:\path\to\.venv\Scripts\Activate.ps1` and `$env:ADO_TOKEN_FILE = "C:\path\to\token"`.

For code on another host, add the commands that open a pull request and tell whether it is merged. For GitHub:

```json
  "open_pr": ["gh", "pr", "create", "--head", "{branch}", "--base", "{base}", "--title", "{title}", "--body-file", "-"],
  "merged": ["gh", "pr", "view", "{branch}", "--json", "mergedAt", "--jq", ".mergedAt // error(\"not merged\")"]
```

## Documentation

- [Commands](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/commands.md): what each command does, its output and exit status.
- [Settings](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/settings.md)
- [For coding agents](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/AGENTS.md): how an agent should use the commands.
- [Limitations and security](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/limitations-and-security.md)
- [Benchmark](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/benchmark.md) and [results](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/benchmark-results.md)
- [Other tools](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/other-tools.md): the alternatives, and when they are the better choice.
- [Contributing](https://github.com/jacob-adm/ado-board-agent/blob/main/CONTRIBUTING.md)
- [Reporting a vulnerability](https://github.com/jacob-adm/ado-board-agent/blob/main/SECURITY.md)

## License

Apache License 2.0; see [LICENSE](https://github.com/jacob-adm/ado-board-agent/blob/main/LICENSE).

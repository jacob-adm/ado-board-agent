# ado-board-agent

Run any coding agent from Azure DevOps Boards cards, through the REST API. Tag a card `ready`; the tool claims it, starts your agent in its own git worktree, runs your checks, and opens a pull request with the result written on the card. It never merges.

Not affiliated with or endorsed by Microsoft.

## Example output

```console
$ ado-board-agent claim 20
id: 20
title: Add count_words to textkit
claim: 54833b24
claimed: True

$ ado-board-agent claim 20     # a second agent, at the same moment
ado-board-agent: card 20 was changed by somebody else at the same moment: not claimed
```

## Requirements

- Python 3.9 or later on macOS or Linux, and git. No other packages.
- An Azure DevOps project, and a personal access token with **Work Items: Read & write**. For code in Azure Repos, also **Code: Read & write**.
- A coding agent that reads its task from standard input, for example `claude -p` or `codex exec -`.

## Install

```sh
git clone https://github.com/jacob-adm/ado-board-agent
python3 -m venv ado-board-agent/.venv
ado-board-agent/.venv/bin/pip install ./ado-board-agent
```

The command is then `ado-board-agent/.venv/bin/ado-board-agent`.

## How it works

1. **Claim.** The card moves to its first in-progress state and `ready` becomes `agent-working`. The update carries the revision that was read, so Azure DevOps refuses it if the card has changed since. Two agents cannot claim one card.
2. **Run.** Your agent starts in a new worktree beside the repository, with the card's text on standard input. The text is marked as written by other people. The tool removes its Azure DevOps token from the agent's environment.
3. **Report.** Your checks run on the agent's commit. If they pass, the branch is pushed, a pull request is opened, and the result goes on the card. If they fail, nothing is pushed.
4. **Finish.** The card moves to its finished state only when the pull request is merged. In Azure Repos, the merged commit must also be the one that passed the checks. If "Complete associated work items" is on when the pull request is completed, Azure DevOps closes the card itself. Run `finish` all the same: it makes the same checks, removes `agent-working` and adds the closing comment.

A card that cannot be finished goes back to its first state with the tag `agent-blocked` and the reason in a comment. States and card types are read from the project, so the Basic, Agile, Scrum and custom processes work without settings.

## Commands

| Command | What it does |
|---|---|
| `next` | Show the first ready card |
| `claim CARD` | Take a ready card |
| `run CARD` | Start your agent on a claimed card |
| `report CARD` | Run the checks, push, open the pull request, write the result on the card |
| `finish CARD` | Close the card once the pull request is merged |
| `watch [--once] [--interval SECONDS]` | Repeat all steps, one card at a time |

Every command takes `--json` and `--dry-run`. Exit codes: 0 done, 1 error, 2 wrong usage, 3 nothing to claim, 4 card not finished.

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

Then, in that repository:

```sh
export ADO_TOKEN_FILE=~/.config/ado/token
ado-board-agent next
ado-board-agent watch --once --dry-run
ado-board-agent watch --once
```

For code on another host, add the commands that open a pull request and tell whether it is merged. For GitHub:

```json
  "open_pr": ["gh", "pr", "create", "--head", "{branch}", "--base", "{base}", "--title", "{title}", "--body-file", "-"],
  "merged": ["sh", "-c", "test -n \"$(gh pr view '{branch}' --json mergedAt --jq '.mergedAt // empty')\""]
```

## Documentation

- [Settings](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/settings.md)
- [Limitations and security](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/limitations-and-security.md)
- [Benchmark](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/benchmark.md) and [results](https://github.com/jacob-adm/ado-board-agent/blob/main/docs/benchmark-results.md)

## License

[Apache License 2.0](https://github.com/jacob-adm/ado-board-agent/blob/main/LICENSE)

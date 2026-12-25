# Commands

Run every command inside the repository that has the `.ado-board-agent.json` file. See [Settings](settings.md).

| Command | Reads | Changes |
|---|---|---|
| `next` | Cards with the tag `ready` in a not-started state, highest first | Nothing |
| `claim CARD` | The card and its revision | The card moves to its first in-progress state, `ready` becomes `agent-working`, and a comment is added |
| `run CARD` | The card's text | A worktree and a branch beside the repository; your agent works there |
| `report CARD` | The agent's commit | Runs your checks, pushes the branch, opens the pull request, adds a comment to the card |
| `finish CARD` | The pull request | The card moves to its finished state, `agent-working` is removed, and a comment is added |
| `watch` | All of the above | One round finishes what is merged, then takes one ready card as far as a pull request |

`run`, `report` and `finish` work only in the clone that claimed the card.

`report` stops before the checks if the card's worktree has files that are not committed. New files that the checks create, such as caches and test reports, are deleted from that worktree when the checks have passed. Files that git ignores stay. If one cannot be deleted, the card is reported all the same, but delete it yourself before a second `report`.

## Options

| Option | Meaning |
|---|---|
| `--json` | Print one JSON object. For `watch` without `--once`, one object for each round |
| `--dry-run` | Print the changes and make none. No agent and no check is started |
| `--once` | `watch`: one round, then stop |
| `--interval SECONDS` | `watch`: pause between rounds, 60 by default and at least 5 |
| `--version` | Print the version |

## Exit status

| Status | Meaning |
|---|---|
| 0 | Done |
| 1 | Error: settings, token, network or git |
| 2 | Wrong usage |
| 3 | Nothing to claim, somebody else has the card, or the card is already finished |
| 4 | The card is not finished: the agent or a check failed, or the pull request is not merged |

With `--json`, an error is printed as `{"error": "...", "exit": 3}`. Wrong usage (status 2) is always plain text on standard error.

`watch` says on standard error when it has claimed a card, when the agent has ended and when the pull request is open. `watch --once` ends with status 0 also when a card was handed back. The reason is on the card.

## When a card cannot be finished

The card goes back to its first state with the tag `agent-blocked` and the reason in a comment when:

- the agent fails or changes nothing;
- a check fails, changes a committed file or makes a commit;
- the pull request was closed without merging (Azure Repos);
- the merged pull request has commits that the reported checks did not cover (Azure Repos).

To try again, answer the comment on the card, then replace `agent-blocked` with `ready`.

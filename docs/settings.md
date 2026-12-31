# Settings

`.ado-board-agent.json` in the root of the repository. An unknown name is an error.

| Name | Default | Meaning |
|---|---|---|
| `organization` | required | `https://dev.azure.com/your-org` |
| `project` | required | Project name |
| `base` | `main` | Branch the work starts from and the pull request goes to |
| `ready_tag` | `ready` | Tag that offers a card to agents |
| `claimed_tag` | `agent-working` | Tag of a claimed card |
| `blocked_tag` | `agent-blocked` | Tag of a card handed back to people |
| `agent` | none | Command that starts the agent, as a list of words. The task is on standard input |
| `agent_minutes` | 30 | Time limit for the agent |
| `checks` | none | List of commands that must exit 0 |
| `check_minutes` | 10 | Time limit for each check |
| `open_pr` | none | Command that opens a pull request and prints its address. Not used for Azure Repos |
| `merged` | none | Command that exits 0 when the pull request is merged. Not used for Azure Repos |

`open_pr` and `merged` may contain `{branch}`, `{base}`, `{title}` and `{commit}`. Do not put `{title}` inside a shell command: it is text from the card. On Windows, commands that end in `.cmd` or `.bat` run through a shell, so there the tool replaces the characters in the title that a shell could read as a command with spaces.

On Windows, a program is looked up on `PATH`, not in the current folder. For one in the repository, write its folder too, such as `.\check.cmd`.

The token comes from `ADO_TOKEN`, or from the file named by `ADO_TOKEN_FILE`.

The settings are read from the checkout where you run the command, not from the agent's worktree, so an agent cannot change its own checks there.

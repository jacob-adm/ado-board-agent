# Limitations and security

- **The agent is not in a sandbox.** It runs as your user and can read what you can read, including a token file. Run the tool in a container or as a separate user if people you do not trust can edit cards.
- **Card text is untrusted.** The task tells the agent so. That lowers the risk of hostile text; it does not remove it.
- Git hooks do not run when the tool pushes to Azure Repos over HTTPS, because they would see the token.
- **Checks prove what they test.** An agent can weaken the repository's own tests. Review the pull request.
- **A personal access token reaches every project it was made for.** The tool refuses cards of other projects, but a stolen token would not.
- **The end of the agent's answer is written on the card and in the pull request.** The tool removes its own token from it, and replaces the paths of the worktree, the repository and your home folder. It does not remove other secrets or private details.
- **On hosts other than Azure Repos**, `finish` trusts your `merged` command and does not compare commits.
- **A claim has no time limit.** If a machine stops during a card, remove `agent-working`, add `ready` and set the card back to its first state by hand.
- After an error, `watch` hands the card back with the reason. The single commands leave it claimed, so that you can fix the cause and repeat the step.
- Everything the agent leaves in its worktree is committed, except files that git ignores. If your agent runs tests itself, list caches such as `__pycache__` in `.gitignore`.
- A claimed card can be continued only from the clone that claimed it.
- `watch` works on one card at a time. For more, run it from several clones.
- **Cards that change the same lines conflict.** When one is merged, the other pull requests can no longer be merged as they are. Merge the base branch into the card's branch in the card's worktree, commit, and run `report` again: it repeats the checks and updates the same pull request. In Azure Repos, if the conflict is resolved elsewhere and the pull request is merged without a new `report`, `finish` does not accept the card. It goes back to its first state with the tag `agent-blocked`, also if Azure DevOps had already closed it.
- On hosts other than Azure Repos, a second `report` runs your `open_pr` command again. If that fails, as `gh pr create` does when the pull request already exists, the tool keeps the address from the first `report`.
- Worktrees and branches are left in place.
- When a command ends, or runs too long, the tool ends what it has left running. On macOS and Linux a process that has moved to a session of its own is not found. On Windows every process it has started is ended.
- At most 200 ready cards are looked at.

## What was tested on the real service

On Azure DevOps Services in December 2026, in one project with the Agile process:

- simultaneous claims of one card, from `claim` to one winner;
- cards from `claim` to a pull request in Azure Repos over HTTPS, with Claude Code and with a scripted agent;
- `finish` before and after the merge, also when Azure DevOps had already closed the card;
- cards in Azure DevOps with code in a private GitHub repository, with `gh`;
- a conflict after another merge, resolved and reported again, in Azure Repos and on GitHub.

Tested only against the test server in this repository:

- the Basic and Scrum processes;
- agents that run too long, and errors in the middle of a card.

Not tested in use:

- Windows with the real service or a real coding agent; there the tests run against the test server;
- Azure Repos over SSH; only the reading of its addresses is tested;
- Azure DevOps Server, custom processes, and coding agents other than Claude Code;
- `watch` over a long time on a real project.

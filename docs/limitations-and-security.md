# Limitations and security

- **The agent is not in a sandbox.** It runs as your user and can read what you can read, including a token file. Run the tool in a container or as a separate user if people you do not trust can edit cards.
- **Card text is untrusted.** The task tells the agent so. That lowers the risk of hostile text; it does not remove it.
- Git hooks do not run when the tool pushes to Azure Repos over HTTPS, because they would see the token.
- **Checks prove what they test.** An agent can weaken the repository's own tests. Review the pull request.
- **A personal access token reaches every project it was made for.** The tool refuses cards of other projects, but a stolen token would not.
- **The end of the agent's answer is written on the card and in the pull request.** The tool removes its own token from it, not other secrets.
- **On hosts other than Azure Repos**, `finish` trusts your `merged` command and does not compare commits.
- **A claim has no time limit.** If a machine stops during a card, remove `agent-working`, add `ready` and set the card back to its first state by hand.
- After an error, `watch` hands the card back with the reason. The single commands leave it claimed, so that you can fix the cause and repeat the step.
- A claimed card can be continued only from the clone that claimed it.
- `watch` works on one card at a time. For more, run it from several clones.
- Worktrees and branches are left in place.
- At most 200 ready cards are looked at. Windows is not supported.

# Other tools

Checked on 1 January 2027 from each project's documentation, and for codeably also its source. None of them was run for this page. They change often, so check their current documentation.

## Which one to use

- **Your code is on GitHub:** use [GitHub Copilot with Azure Boards](https://learn.microsoft.com/en-us/azure/devops/boards/github/work-item-integration-github-copilot). It is built in. You start it from the work item, it opens a draft pull request, and it shows its status on the card. It does not support Azure Repos.
- **Your code is in Azure Repos and you want Microsoft's own tool:** use the [GitHub Copilot app](https://devblogs.microsoft.com/devops/azure-devops-integration-with-the-github-copilot-app-public-preview/), in public preview since November 2026. It creates branches and opens pull requests in Azure Repos, and can run several sessions at once. [Microsoft says](https://devblogs.microsoft.com/devops/azure-devops-and-github-start-your-agentic-journey-where-you-are/) it can also find your work items and start a session from one.
- **You want a platform for a team:** use [codeably](https://github.com/codeably-ai/codeably) (MIT, earlier named Agent Smith). It takes work items from Azure Boards, works in sandboxes, runs your tests and opens pull requests in Azure Repos. It has a dashboard, works with several models, and also supports Jira, GitHub and GitLab. It runs on Docker Compose or Kubernetes, or as a command.
- **You want a small command that starts the coding agent you already use:** ado-board-agent.

## What ado-board-agent is for

It is a Python command without other packages and without a server. It starts any agent that reads its task from standard input, such as `claude -p`, in a git worktree on your machine.

Two rules are fixed:

- A second claim of the same card is refused before its agent starts. This is not unique: codeably also holds a lease for each run.
- A card is closed only when your checks passed and the pull request is merged. In Azure Repos, the merged commit must be the one that was checked. The tool never merges. The Copilot app can merge by itself if you turn on Agent Merge.

## What the others do better

- **Sandbox:** codeably runs each repository in a sandbox. Here the agent runs as your user.
- **Several cards at once:** the Copilot app and codeably do this. Here `watch` takes one card at a time in each clone.
- **More than one repository for a card:** codeably opens one linked pull request for each. Here a card belongs to one repository.
- **Maturity:** this is an early version, tried on one Azure DevOps project. See [Limitations and security](limitations-and-security.md).

## Measured

Only ivan-ado, another command-line tool, was compared by running it. See the [benchmark results](benchmark-results.md).

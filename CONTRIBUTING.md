# Contributing

## Tests

```sh
python3 -m unittest discover tests
```

No package is needed. The tests start a small Azure DevOps server on this machine and use real git repositories in temporary folders. No network is used.

## Changes

- Keep to the standard library.
- A claim must stay one request that Azure DevOps refuses when the card has changed.
- A card must never reach its finished state without passed checks and a merged pull request.
- Change the documentation in the same commit as the behaviour it describes.
- If the output of a command changes, run `python3 scripts/screenshots.py`.

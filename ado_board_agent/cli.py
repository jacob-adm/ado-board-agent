"""Command line. Exit codes: 0 done, 1 error, 2 wrong usage, 3 nothing to claim, 4 card not finished."""
import argparse
import json
import subprocess
import sys
import time

from . import __version__
from .api import ApiError, Boards, read_token
from .work import Stop, Worker, load_config, program

STEPS = {"claim": "take a ready card; fails if somebody else has it",
         "run": "start your coding agent on a claimed card, in its own worktree",
         "report": "run the checks, push the branch, open the pull request, write the result on the card",
         "finish": "move the card to its finished state once the checked commit is merged"}


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON object")
    common.add_argument("--dry-run", action="store_true", help="print the changes and make none")
    p = argparse.ArgumentParser(prog="ado-board-agent", description="Run any coding agent from Azure DevOps Boards cards.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("next", parents=[common], help="show the first ready card")
    for name, text in STEPS.items():
        sub.add_parser(name, parents=[common], help=text).add_argument("card", type=int)
    w = sub.add_parser("watch", parents=[common], help="repeat all steps for ready cards")
    w.add_argument("--once", action="store_true", help="one round, then stop")
    w.add_argument("--interval", type=int, default=60, metavar="SECONDS", help="pause between rounds (default 60)")
    return p


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):  # a title that the terminal cannot show must not stop the command
        sys.stdout.reconfigure(errors="backslashreplace")
    args = parser().parse_args(argv)
    log = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    try:
        top = subprocess.run([program("git"), "rev-parse", "--show-toplevel"], capture_output=True, encoding="utf-8", errors="replace")
        if top.returncode:
            raise Stop("run this inside a git repository")
        root = top.stdout.strip()
        config = load_config(root)
        boards = Boards(config["organization"], config["project"], read_token(), args.dry_run, log)
        worker = Worker(root, config, boards, args.dry_run, log)
        while args.command == "watch" and not args.once:
            try:
                show(worker.watch_once(), args.json)
            except ApiError as e:
                print(json.dumps({"error": str(e), "exit": 1}), flush=True) if args.json else log(str(e))
            time.sleep(max(args.interval, 5))
        if args.command == "watch":
            result = worker.watch_once()
        elif args.command == "next":
            result = worker.next()
        else:
            result = getattr(worker, args.command)(args.card)
    except (Stop, ApiError) as e:
        code = getattr(e, "code", 1)
        if args.json:
            print(json.dumps({"error": str(e), "exit": code}))
        else:
            log(f"ado-board-agent: {e}")
        return code
    except KeyboardInterrupt:
        return 130
    show(result, args.json)
    return 0


def show(result, as_json):
    print(json.dumps(result) if as_json else "\n".join(f"{k}: {v}" for k, v in result.items()), flush=True)

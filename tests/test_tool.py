import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ado_board_agent import cli
from ado_board_agent.api import ApiError, Boards, read_token, to_text
from ado_board_agent.work import Stop, Worker, load_config, run_command
from tests.fake_ado import FakeAdo

PY = sys.executable
WINDOWS = os.name == "nt"
CRITERIA = "Microsoft.VSTS.Common.AcceptanceCriteria"
ROOT = Path(__file__).resolve().parent.parent
CTRL_C = """import ctypes, sys, time
windows = ctypes.windll.kernel32
windows.FreeConsole()
if not windows.AttachConsole(int(sys.argv[1])):
    sys.exit('no console')
windows.SetConsoleCtrlHandler(None, True)
if not windows.GenerateConsoleCtrlEvent(0, 0):
    sys.exit('not sent')
time.sleep(1)
"""
WRITE = "import pathlib; pathlib.Path('new.txt').write_text('x')"


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, encoding="utf-8").stdout.strip()


class Case(unittest.TestCase):
    process = "Agile"

    def setUp(self):
        self.ado = FakeAdo(self.process)
        self.addCleanup(self.ado.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", ADO_TOKEN="sekret-token",
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        git("init", "-q", "--bare", "-b", "main", "remote.git", cwd=self.folder)
        self.clones = 0
        self.root = self.clone()
        (self.root / "a.txt").write_text("a\n")
        git("add", "a.txt", cwd=self.root)
        git("commit", "-qm", "first", cwd=self.root)
        git("push", "-q", "origin", "main", cwd=self.root)
        self.log = []

    def clone(self):
        self.clones += 1
        name = f"clone{self.clones}"
        git("clone", "-q", "remote.git", name, cwd=self.folder)
        git("symbolic-ref", "HEAD", "refs/heads/main", cwd=self.folder / name)
        return self.folder / name

    def worker(self, root=None, dry_run=False, **config):
        root = root or self.root
        settings = {"organization": self.ado.url, "project": "My Project", "agent": [PY, "-c", WRITE],
                    "checks": [[PY, "-c", "pass"]], "open_pr": [PY, "-c", "print('https://example.invalid/pr/1')"],
                    "merged": [PY, "-c", "pass"], **config}
        (root / ".ado-board-agent.json").write_text(json.dumps(settings))
        loaded = load_config(root)
        return Worker(root, loaded, Boards(self.ado.url, "My Project", "sekret-token", dry_run, self.log.append),
                      dry_run, self.log.append)

    def field(self, number, name):
        return self.ado.cards[number]["fields"][f"System.{name}"]

    def comments(self, number):
        return "\n".join(self.ado.cards[number]["comments"])

    def stops(self, code, call, *args):
        with self.assertRaises(Stop) as caught:
            call(*args)
        self.assertEqual(caught.exception.code, code, caught.exception)
        return str(caught.exception)


class TestClaim(Case):
    def test_two_agents_that_read_the_same_card_get_one_claim(self):
        n = self.ado.add()
        workers = [self.worker(), self.worker(self.clone())]
        both_read = threading.Barrier(2, timeout=10)
        self.ado.after_read = both_read.wait
        results = []

        def go(worker):
            try:
                results.append(worker.claim(n)["claimed"])
            except Stop as e:
                results.append(e.code)

        threads = [threading.Thread(target=go, args=(w,)) for w in workers]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertCountEqual(results, [True, 3])
        self.assertEqual(self.ado.cards[n]["rev"], 2)
        self.assertEqual(len(self.ado.cards[n]["comments"]), 1)

    def test_a_claimed_card_cannot_be_claimed_or_run_from_another_clone(self):
        n = self.ado.add()
        self.worker().claim(n)
        other = self.worker(self.clone())
        self.stops(3, other.claim, n)
        self.stops(3, other.run, n)
        self.stops(3, other.next)

    def test_other_tags_stay(self):
        n = self.ado.add(tags="ui; Ready; urgent")
        self.worker().claim(n)
        self.assertEqual(self.field(n, "Tags"), "ui; urgent; agent-working")

    def test_a_card_of_another_project_is_refused(self):
        n = self.ado.add(project="Other")
        with self.assertRaises(ApiError):
            self.worker().claim(n)
        self.assertEqual(self.ado.writes, [])

    def test_next_is_the_highest_card_with_exactly_the_tag(self):
        self.ado.add(tags="not-ready")
        self.ado.add(title="low", **{"Microsoft.VSTS.Common.StackRank": 20.0})
        self.ado.add(title="high", **{"Microsoft.VSTS.Common.StackRank": 10.0})
        self.ado.add(title="closed", state="Closed", **{"Microsoft.VSTS.Common.StackRank": 1.0})
        self.assertEqual(self.worker().next()["title"], "high")


class TestWholeCard(Case):
    def check(self):
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        w.run(n)
        self.assertEqual(self.field(n, "State"), next(s for s, c in self.ado.states if c == "InProgress"))
        reported = w.report(n)
        self.assertIn(reported["commit"], git("ls-remote", str(self.folder / "remote.git"), cwd=self.root))
        self.assertIn("passed", self.comments(n))
        self.assertIn("https://example.invalid/pr/1", self.comments(n))
        w.finish(n)
        self.assertEqual(self.field(n, "State"), next(s for s, c in self.ado.states if c == "Completed"))
        self.assertEqual(self.field(n, "Tags"), "")
        self.assertEqual(git("status", "--porcelain", "--untracked-files=no", cwd=self.root), "")

    def test_ready_to_finished(self):
        self.check()


class TestWholeCardBasic(TestWholeCard):
    process = "Basic"


class TestWholeCardScrum(TestWholeCard):
    process = "Scrum"


class TestNoFalseFinish(Case):
    def test_failed_checks_block_the_card_and_push_nothing(self):
        n, w = self.ado.add(), self.worker(checks=[[PY, "-c", "print('two is not three'); raise SystemExit(1)"]])
        w.claim(n)
        w.run(n)
        self.stops(4, w.report, n)
        self.assertEqual((self.field(n, "State"), self.field(n, "Tags")), ("New", "agent-blocked"))
        self.assertIn("two is not three", self.comments(n))
        self.assertNotIn("card/", git("ls-remote", str(self.folder / "remote.git"), cwd=self.root))
        self.stops(3, w.finish, n)

    def test_an_unmerged_pull_request_does_not_finish(self):
        n, w = self.ado.add(), self.worker(merged=[PY, "-c", "raise SystemExit(1)"])
        w.claim(n)
        w.run(n)
        self.stops(4, w.finish, n)
        w.report(n)
        self.stops(4, w.finish, n)
        self.assertEqual(self.field(n, "State"), "Active")

    def test_checks_that_change_files_prove_nothing(self):
        n, w = self.ado.add(), self.worker(checks=[[PY, "-c", "open('a.txt', 'w').close()"]])
        w.claim(n)
        w.run(n)
        self.assertRegex(self.stops(4, w.report, n), "changed committed files.*a.txt")
        self.assertIn("a.txt", self.comments(n))

    def test_a_check_that_commits_proves_nothing(self):
        n, w = self.ado.add(), self.worker(checks=[["git", "commit", "-q", "--allow-empty", "-m", "by the check"]])
        w.claim(n)
        w.run(n)
        self.assertIn("made a commit", self.stops(4, w.report, n))

    def test_files_that_checks_create_do_not_block_and_are_removed(self):
        create = "import os; os.makedirs('__pycache__/deep'); open('__pycache__/deep/x.pyc', 'w').close(); open('report é.xml', 'w').close()"
        n, w = self.ado.add(), self.worker(checks=[[PY, "-c", create]])
        w.claim(n)
        w.run(n)
        commit, tree = w.report(n)["commit"], w.record(n)["worktree"]
        self.assertEqual(git("status", "--porcelain", "--untracked-files=all", cwd=tree), "")
        self.assertEqual(git("show", "--name-only", "--format=", commit, cwd=tree), "new.txt")
        w.report(n)
        w.finish(n)
        self.assertEqual(self.field(n, "State"), "Closed")

    def test_a_repository_that_a_check_creates_is_removed(self):
        n, w = self.ado.add(), self.worker(checks=[["git", "init", "-q", "fixture"], ["git", "-C", "fixture", "commit", "-q", "--allow-empty", "-m", "x"]])
        w.claim(n)
        w.run(n)
        w.report(n)
        self.assertFalse((Path(w.record(n)["worktree"]) / "fixture").exists())
        w.report(n)

    @unittest.skipIf(WINDOWS, "Windows has no folder whose files cannot be deleted by its owner")
    @unittest.skipIf(not WINDOWS and os.geteuid() == 0, "root can delete everything")
    def test_files_that_cannot_be_deleted_do_not_block_the_card(self):
        create = "import os; os.makedirs('m/x'); open('m/x/f', 'w').close(); os.chmod('m/x', 0o555)"
        n, w = self.ado.add(), self.worker(checks=[[PY, "-c", create]])
        w.claim(n)
        w.run(n)
        self.addCleanup(lambda: (Path(w.record(n)["worktree"]) / "m" / "x").chmod(0o755))
        self.assertTrue(w.report(n)["reported"])
        self.assertIn("m/x/f", "\n".join(self.log))

    def test_work_that_is_not_committed_stops_report_before_the_checks(self):
        n, w = self.ado.add(), self.worker(checks=[[PY, "-c", "open('ran.txt', 'w').close()"]])
        w.claim(n)
        w.run(n)
        tree = Path(w.record(n)["worktree"])
        (tree / "forgotten.txt").write_text("x")
        self.assertRegex(self.stops(1, w.report, n), "not committed.*forgotten.txt")
        self.assertTrue((tree / "forgotten.txt").exists())
        self.assertFalse((tree / "ran.txt").exists())
        self.assertEqual(self.field(n, "Tags"), "agent-working")

    def test_no_checks_configured_is_an_error(self):
        n, w = self.ado.add(), self.worker(checks=[])
        self.assertIn("checks", self.stops(1, w.claim, n))
        self.assertEqual(self.ado.writes, [])

    def azure(self, status, same_commit):
        n, w = self.ado.add(), self.worker()
        w.azure_repo = lambda: "repo"
        w.claim(n)
        with mock.patch.object(w, "git", side_effect=lambda *a, network=False, **k: Worker.git(w, *a, **k)):
            w.run(n)
            commit = w.report(n)["commit"]
        self.assertEqual(self.ado.prs[1]["workItemRefs"], [{"id": str(n)}])
        self.ado.prs[1].update(status=status, lastMergeSourceCommit={"commitId": commit if same_commit else "0" * 40})
        return n, w

    def test_azure_repos_merged_pull_request_finishes(self):
        n, w = self.azure("completed", True)
        w.finish(n)
        self.assertEqual(self.field(n, "State"), "Closed")

    def test_finishing_twice_says_so_and_changes_nothing(self):
        n, w = self.azure("completed", True)
        w.finish(n)
        writes = len(self.ado.writes)
        message = self.stops(3, w.finish, n)
        self.assertIn("already finished", message)
        self.assertNotIn("released", message)
        self.assertEqual(len(self.ado.writes), writes)
        self.ado.cards[n]["fields"].update({"System.State": "New", "System.Tags": "ready"})
        self.assertNotIn("already finished", self.stops(3, w.finish, n))

    def test_a_card_that_the_merge_has_closed_is_still_finished(self):
        n, w = self.azure("completed", True)
        self.ado.cards[n]["fields"]["System.State"] = "Closed"
        w.finish(n)
        self.assertEqual((self.field(n, "State"), self.field(n, "Tags")), ("Closed", ""))
        self.assertIn("pull request is merged", self.comments(n))

    def test_a_closed_card_with_an_unchecked_commit_is_opened_again(self):
        n, w = self.azure("completed", False)
        self.ado.cards[n]["fields"]["System.State"] = "Closed"
        self.stops(4, w.finish, n)
        self.assertEqual((self.field(n, "State"), self.field(n, "Tags")), ("New", "agent-blocked"))

    def test_a_commit_that_resolves_a_conflict_can_be_reported_again(self):
        n, w = self.azure("active", True)
        first, tree = w.record(n)["commit"], w.record(n)["worktree"]
        git("commit", "-q", "--allow-empty", "-m", "resolve the conflict", cwd=tree)
        second = w.report(n)["commit"]
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.ado.prs), 1)
        self.ado.prs[1].update(status="completed", lastMergeSourceCommit={"commitId": second})
        w.finish(n)
        self.assertEqual(self.field(n, "State"), "Closed")

    def test_azure_repos_commit_added_after_the_checks_is_not_finished(self):
        n, w = self.azure("completed", False)
        self.stops(4, w.finish, n)
        self.assertEqual(self.field(n, "Tags"), "agent-blocked")

    def test_azure_repos_open_and_abandoned_pull_requests_do_not_finish(self):
        n, w = self.azure("active", True)
        self.stops(4, w.finish, n)
        self.assertEqual(self.field(n, "State"), "Active")
        self.ado.prs[1]["status"] = "abandoned"
        self.stops(4, w.finish, n)
        self.assertEqual(self.field(n, "Tags"), "agent-blocked")


    def test_other_hosts_keep_the_pull_request_when_open_pr_refuses_a_second_time(self):
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        w.run(n)
        refuses = self.worker(open_pr=[PY, "-c", "raise SystemExit('already exists')"])
        self.assertIn("open_pr failed", self.stops(1, refuses.report, n))
        first = w.report(n)
        git("commit", "-q", "--allow-empty", "-m", "resolve the conflict", cwd=w.record(n)["worktree"])
        second = refuses.report(n)
        self.assertNotEqual(first["commit"], second["commit"])
        self.assertEqual(first["pull_request"], second["pull_request"])
        self.assertIn(second["commit"], git("ls-remote", str(self.folder / "remote.git"), cwd=self.root))
        refuses.finish(n)
        self.assertIn(f"Finished: commit {second['commit']}", self.comments(n))


class TestAgent(Case):
    def test_gets_the_card_as_marked_text_and_no_token(self):
        out = self.folder / "seen.json"
        code = (f"import sys,os,json,pathlib; pathlib.Path({str(out)!r}).write_text(json.dumps("
                "[sys.stdin.read(), dict(os.environ), os.getcwd()])); " + WRITE)
        n = self.ado.add(**{"System.Description": "<p>Do &lt;this&gt;</p>", CRITERIA: "<ul><li>one</li><li>two</li></ul>"})
        w = self.worker(agent=[PY, "-c", code])
        w.claim(n)
        w.run(n)
        prompt, env, cwd = json.loads(out.read_text())
        mark = [line for line in prompt.splitlines() if len(line) == 16 and " " not in line]
        self.assertEqual(len(mark), 2)
        inside = prompt.split(mark[0] + "\n")[1]
        self.assertIn("Do <this>", inside)
        before = prompt.split(mark[0])[0]
        self.assertIn("committed for you", before)
        self.assertIn("checks are run", before)
        self.assertIn("- one\n- two", inside)
        self.assertNotIn("sekret-token", json.dumps(env))
        self.assertEqual(Path(cwd).parent.name, "clone1-cards")

    def test_no_change_blocks_with_the_agents_answer_and_without_the_token(self):
        n, w = self.ado.add(), self.worker(agent=[PY, "-c", "print('criteria 1 and 2 contradict <b> sekret-token')"])
        w.claim(n)
        self.stops(4, w.run, n)
        self.assertIn("contradict &lt;b&gt; [token]", self.comments(n))
        self.assertEqual((self.field(n, "State"), self.field(n, "Tags")), ("New", "agent-blocked"))

    def test_what_the_agent_says_about_a_finished_card_reaches_the_card(self):
        say = "; print('The card asks me to edit NOTICE.txt; I did not. sekret-token')"
        n, w = self.ado.add(), self.worker(agent=[PY, "-c", WRITE + say])
        w.claim(n)
        w.run(n)
        w.report(n)
        self.assertIn("edit NOTICE.txt; I did not. [token]", self.comments(n))

    def private_paths(self, n, w):
        """Text with the folders of this machine in it, and the check that none of them is in what others see."""
        tree = w.record(n)["worktree"]
        text = f"cd {tree} && ls {self.root}/a.txt {Path.home()}/x {Path.home()}by '{tree}/new.txt'"
        return text, lambda seen: [self.assertNotIn(p, seen) for p in (tree, f"{self.root}/", f"{Path.home()}/")]

    def test_local_folders_in_the_answer_are_not_shown_to_others(self):
        body = self.folder / "body.txt"
        n = self.ado.add()
        w = self.worker(open_pr=[PY, "-c", f"import sys; open({str(body)!r}, 'w').write(sys.stdin.read()); print('https://example.invalid/pr/1')"])
        w.claim(n)
        text, check = self.private_paths(n, w)
        w.config["agent"] = [PY, "-c", WRITE + f"; print({text!r})"]
        w.run(n)
        w.report(n)
        for seen in (self.comments(n), body.read_text()):
            check(seen)
            self.assertIn("cd [worktree]", seen)
            self.assertIn("[repository]/a.txt ~/x", seen)
            self.assertIn(f"{Path.home()}by", seen)  # another folder that begins with the same letters

    def test_local_folders_are_removed_before_the_text_is_shortened(self):
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        tree = w.record(n)["worktree"]
        half = len(tree) // 2  # only the second half of the path is within the last 1500 characters
        w.config["agent"] = [PY, "-c", WRITE + f"; print({tree!r} + ' ' + 'y' * {1500 - half - 1})"]
        w.run(n)
        self.assertNotIn(tree[-half:], w.record(n)["answer"])

    def test_local_folders_in_failed_checks_and_errors_are_not_shown_to_others(self):
        for step in ("checks", "open_pr"):
            n, w = self.ado.add(), self.worker()
            w.claim(n)
            w.run(n)
            text, check = self.private_paths(n, w)
            fails = [PY, "-c", f"print({text!r}); raise SystemExit(1)"]
            w.config[step] = [fails] if step == "checks" else fails
            try:
                w.report(n)
            except Stop as e:
                w.release(n, str(e))
            self.assertIn("agent-blocked", self.field(n, "Tags"))
            check(self.comments(n))

    @unittest.skipUnless(WINDOWS, "these are Windows paths")
    def test_every_way_to_write_a_windows_folder_is_replaced(self):
        w = self.worker()
        w.root, record = Path("C:\\work\\org"), {"worktree": "C:\\work\\org-cards\\1-ab"}
        for text, shown in (("C:\\work\\org\\a.txt", "[repository]\\a.txt"), ("c:/Work/org/a.txt", "[repository]/a.txt"),
                            ("C:\\\\work\\\\org\\\\a.txt", "[repository]\\\\a.txt"), ("/c/work/org/a.txt", "[repository]/a.txt"),
                            ("file:///C:/work/org-cards/1-ab/a", "file:///[worktree]/a"), ("C:\\work\\organ", "C:\\work\\organ")):
            self.assertEqual(w.public(text, record), shown)

    @unittest.skipUnless(WINDOWS, "these are Windows paths")
    def test_short_and_garbled_windows_folders_are_replaced(self):
        w = self.worker()
        w.root = self.folder / "Jos\u00e9 with a long name"
        w.root.mkdir()
        record = {"worktree": "C:\\none"}
        path = str(w.root / "a.txt")
        for text in (path, json.dumps(path), path.encode("cp1252").decode("utf-8", "replace"),
                     path.encode("cp850").decode("utf-8", "replace"), path.encode("ascii", "replace").decode()):
            self.assertIn("[repository]", w.public(text, record))
            self.assertNotIn("Jos", w.public(text, record))
        from ado_board_agent.windows import short_name
        with mock.patch("ado_board_agent.work.short_name", side_effect=lambda f: "JOSWIT~1" if f == str(w.root) else short_name(f)):
            self.assertEqual(w.public(str(self.folder / "JOSWIT~1" / "a.txt"), record), "[repository]\\a.txt")
        self.assertEqual(short_name("C:\\Program Files").upper(), "PROGRA~1")

    @unittest.skipIf(WINDOWS, "these are Unix paths")
    def test_links_and_relative_paths_are_not_taken_for_local_folders(self):
        w = self.worker()
        w.root = Path("/app")
        link = "https://dev.azure.com/org/app/_git/app/pullrequest/12"
        record = {"worktree": "/app-cards/1-ab", "pr": {"url": link}}
        same = f"{link} src/app/page.tsx https://app/x https://app.example.com /app.old/x /apple"
        self.assertEqual(w.public(same, record), same)
        self.assertEqual(w.public("ls /app/x '/app' file:///app/y /app-cards/1-ab/z", record),
                         "ls [repository]/x '[repository]' file://[repository]/y [worktree]/z")
        w.root = Path("/work/org")  # two folders, so a match inside another word counts, but never in the link
        record["pr"]["url"] = "https://example.com/work/org/pull/1"
        self.assertEqual(w.public("-I/work/org/include https://example.com/work/org/pull/1", record),
                         "-I[repository]/include https://example.com/work/org/pull/1")

    def test_local_folders_are_removed_from_git_errors_before_they_are_shortened(self):
        w = self.worker()
        half = len(str(self.root)) // 2
        message = f"{self.root}/" + "y" * (400 - half - 1)
        with mock.patch("ado_board_agent.work.subprocess.run", return_value=mock.Mock(returncode=1, stderr=message)):
            self.assertNotIn(str(self.root)[-half + 1:], self.stops(1, w.git, "push"))

    def test_a_commit_hook_that_reformats_files_does_not_lose_the_work(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\ngrep -q formatted new.txt && exit 0\necho formatted > new.txt\nexit 1\n")
        hook.chmod(0o755)
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        w.run(n)
        self.assertEqual(git("show", "HEAD:new.txt", cwd=w.record(n)["worktree"]), "formatted")

    def test_a_blocked_card_can_be_made_ready_and_run_again(self):
        n, w = self.ado.add(), self.worker(agent=[PY, "-c", "pass"])
        w.claim(n)
        self.stops(4, w.run, n)
        self.ado.cards[n]["fields"]["System.Tags"] = "ready"
        w = self.worker()
        w.claim(n)
        self.assertTrue(w.run(n)["ran"])

    def test_an_agent_that_runs_too_long_is_ended_with_its_children(self):
        late = self.folder / "late.txt"
        child = f"import time,pathlib; time.sleep(2); pathlib.Path({str(late)!r}).write_text('x')"
        parent = f"import subprocess,sys; subprocess.run([sys.executable, '-c', {child!r}])"
        code, output = run_command([PY, "-c", parent], self.root, 0.01)
        self.assertEqual(code, 124)
        threading.Event().wait(2)
        self.assertFalse(late.exists())


class TestSafety(Case):
    def test_dry_run_sends_no_write_and_starts_nothing(self):
        n, w = self.ado.add(), self.worker(dry_run=True)
        w.next()
        w.claim(n)
        w.run(n)
        w.report(n)
        w.watch_once()
        self.assertEqual(self.ado.writes, [])
        self.assertFalse(w.store.exists())
        self.assertFalse((self.folder / "clone1-cards").exists())
        self.assertIn("would send PATCH", "\n".join(self.log))

    def test_dry_run_of_finish_changes_nothing(self):
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        w.run(n)
        w.report(n)
        before = len(self.ado.writes)
        self.worker(dry_run=True).finish(n)
        self.assertEqual(len(self.ado.writes), before)
        self.assertEqual(w.record(n)["step"], "reported")

    def test_a_redirect_is_not_followed(self):
        self.ado.redirect = True
        with self.assertRaisesRegex(ApiError, "check the token"):
            Boards(self.ado.url, "My Project", "x").card(1)

    def test_plain_http_is_refused(self):
        with self.assertRaises(ApiError):
            Boards("http://dev.example.invalid/org", "P", "x")

    def test_azure_repo_needs_this_organization_and_project(self):
        w = self.worker()
        w.boards.url = "https://dev.azure.com/org"
        for url, name in (("https://user@dev.azure.com/org/My%20Project/_git/repo", "repo"),
                          ("https://dev.azure.com/org/Other/_git/repo", ""),
                          ("https://dev.azure.com.example.invalid/org/My%20Project/_git/repo", ""),
                          ("git@ssh.dev.azure.com:v3/org/My%20Project/repo", "repo"),
                          ("git@ssh.dev.azure.com:v3/org/Other/repo", ""),
                          ("https://org.visualstudio.com/DefaultCollection/My%20Project/_git/repo", "repo"),
                          ("https://dev.azure.com/org/_git/My%20Project", "My Project"),
                          ("https://dev.azure.com/org/_git/repo", ""),
                          ("https://github.com/org/repo", "")):
            git("remote", "set-url", "origin", url, cwd=self.root)
            self.assertEqual(w.azure_repo(), name, url)

    def test_card_text_from_html(self):
        self.assertEqual(to_text("<div>a&nbsp;&amp; b</div><div>c<br>d</div><ul><li><p>e</p></li></ul>"), "a & b\nc\nd\n- e")


    def test_code_keeps_its_indentation(self):
        self.assertEqual(to_text("<p>x</p><pre>def f():\n    return 1</pre><div>&nbsp;&nbsp;y</div>"), "x\ndef f():\n    return 1\n  y")

    def test_markdown_is_left_alone(self):
        n = self.ado.add(**{"System.Description": "Use `List<String>`\n\n    x = 1"})
        self.ado.cards[n]["multilineFieldsFormat"] = {"System.Description": "markdown"}
        self.assertEqual(self.worker().boards.card(n)["description"], "Use `List<String>`\n\n    x = 1")

    def test_a_bugs_repro_steps_are_part_of_the_task(self):
        n = self.ado.add(**{"Microsoft.VSTS.TCM.ReproSteps": "<p>click twice</p>"})
        w = self.worker()
        self.assertIn("click twice", w.prompt(w.boards.card(n)))

    def test_hooks_written_by_the_agent_do_not_see_the_token(self):
        seen = self.folder / "seen.txt"
        hook = f"#!/bin/sh\nenv > '{seen.as_posix()}'\n".encode()
        code = (WRITE + f"; p = pathlib.Path('hooks/pre-commit'); p.parent.mkdir(); p.write_bytes({hook!r}); p.chmod(0o755)")
        git("config", "core.hooksPath", "hooks", cwd=self.root)
        n, w = self.ado.add(), self.worker(agent=[PY, "-c", code])
        w.claim(n)
        w.run(n)
        self.assertTrue(seen.exists())
        self.assertNotIn("sekret-token", seen.read_text())


    def test_no_hook_runs_when_the_token_is_in_the_environment(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        w = self.worker()
        self.stops(1, w.git, "commit", "--allow-empty", "-m", "x")
        w.azure_repo, w.origin = lambda: "repo", lambda: "https://dev.azure.com/org/p/_git/repo"
        w.git("commit", "--allow-empty", "-m", "x", network=True)

    def test_a_title_cannot_add_a_command(self):
        """On Windows a .cmd file is run by a shell, which reads & and % in what it is given."""
        seen, title = self.folder / "title.txt", 'a" & echo x > stolen.txt & "%PATH% \u00e9'
        script = self.folder / "tool.py"
        script.write_text(f"import sys; open({str(seen)!r}, 'w', encoding='utf-8').write(sys.argv[1]); print('https://example.invalid/pr/1')", encoding="utf-8")
        command = [PY, str(script), "{title}"]
        if WINDOWS:
            wrapper = self.folder / "tool.cmd"
            wrapper.write_text(f'@"{PY}" "{script}" %*\n')
            command = [str(wrapper), "{title}"]
        n, w = self.ado.add(title=title), self.worker(open_pr=command)
        w.claim(n)
        w.run(n)
        w.report(n)
        self.assertEqual(list(self.folder.rglob("stolen.txt")), [])
        said = seen.read_text(encoding="utf-8")
        self.assertTrue(said.startswith(f"Card {n}: a"), said)
        self.assertEqual(said == f"Card {n}: {title}", not WINDOWS)

    @unittest.skipUnless(WINDOWS, "only Windows looks in the current folder")
    def test_a_program_in_the_repository_is_not_started_for_one_on_path(self):
        from ado_board_agent.windows import program
        (self.root / "git.exe").write_bytes(b"")
        (self.root / "only-here.cmd").write_bytes(b"@echo started\r\n")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        self.assertNotEqual(Path(program("git")).parent, self.root)
        self.assertEqual(run_command(["only-here"], self.root, 1)[0], 127)
        code, output = run_command([".\\only-here"], self.root, 1)
        self.assertEqual((code, output.strip()), (0, "started"))

    def test_a_token_file_from_a_windows_editor(self):
        file = self.folder / "token"
        with mock.patch.dict(os.environ, {"ADO_TOKEN": "", "ADO_TOKEN_FILE": str(file)}):
            file.write_text("sekret\n", encoding="utf-8-sig")
            self.assertEqual(read_token(), "sekret")
            file.write_text("sekret\n", encoding="utf-16")
            with self.assertRaisesRegex(ApiError, "UTF-8"):
                read_token()


class TestWatchRecovers(Case):
    def test_an_error_after_the_claim_hands_the_card_back(self):
        n, w = self.ado.add(), self.worker(open_pr=[PY, "-c", "print('no network'); raise SystemExit(1)"])
        w.watch_once()
        self.assertEqual((self.field(n, "State"), self.field(n, "Tags")), ("New", "agent-blocked"))
        self.assertIn("no network", self.comments(n))

    def test_a_card_that_could_not_be_handed_back_is_handed_back_later(self):
        n, w = self.ado.add(), self.worker(open_pr=[PY, "-c", "raise SystemExit(1)"])
        with mock.patch.object(w, "write", side_effect=ApiError("cannot reach")):
            w.watch_once()
        self.assertEqual(self.field(n, "Tags"), "agent-working")
        w.watch_once()
        self.assertEqual((self.field(n, "State"), self.field(n, "Tags")), ("New", "agent-blocked"))

    def test_a_pull_request_that_could_not_be_written_on_the_card_is_still_finished(self):
        n, w = self.ado.add(), self.worker()
        with mock.patch.object(w, "write", side_effect=ApiError("cannot reach")):
            w.watch_once()
        self.assertEqual(self.field(n, "State"), "Active")
        w.watch_once()
        self.assertEqual(self.field(n, "State"), "Closed")

    def test_an_edit_at_the_same_moment_is_read_again(self):
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        w.run(n)
        real, calls = w.boards.update, []

        def edited(card, *args):
            if not calls:
                self.ado.cards[n]["rev"] += 1
            calls.append(1)
            return real(card, *args)

        with mock.patch.object(w.boards, "update", side_effect=edited):
            w.report(n)
        self.assertEqual(len(calls), 2)
        self.assertIn("passed", self.comments(n))

    def test_finish_works_without_the_worktree_and_names_a_command_that_is_missing(self):
        n, w = self.ado.add(), self.worker()
        w.claim(n)
        w.run(n)
        w.report(n)
        git("worktree", "remove", w.record(n)["worktree"], cwd=self.root)
        self.assertIn("did not run", self.stops(1, self.worker(merged=["no-such-command"]).finish, n))
        self.worker().finish(n)
        self.assertEqual(self.field(n, "State"), "Closed")


def ended(pid):
    """Whether the process is gone, or goes within 10 seconds."""
    if WINDOWS:
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE: wait for its end
        if not handle:
            return True
        try:
            return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 10000) == 0
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    limit = time.monotonic() + 10
    while time.monotonic() < limit:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


class TestProcesses(Case):
    def test_a_process_left_behind_does_not_change_the_result(self):
        left = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(4)'], start_new_session=%s)"
        for detached in (False, True):
            started = time.time()
            self.assertEqual(run_command([PY, "-c", left % detached], self.root, 1)[0], 0)
            self.assertLess(time.time() - started, 3)

    def test_a_detached_process_does_not_hold_up_the_time_limit(self):
        code = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(6)'], start_new_session=True); time.sleep(6)"
        started = time.time()
        self.assertEqual(run_command([PY, "-c", code], self.root, 0.01)[0], 124)
        self.assertLess(time.time() - started, 4)


    def test_ctrl_c_ends_the_command_and_its_children(self):
        started = self.folder / "started.txt"  # holds the child's process number, once it is complete
        child = (f"import os, signal, time, pathlib; signal.signal(signal.SIGINT, signal.SIG_IGN); f = pathlib.Path({str(started)!r}); "
                 "f.with_suffix('.new').write_text(str(os.getpid())); f.with_suffix('.new').replace(f); time.sleep(60)")
        agent = f"import signal, subprocess, sys; signal.signal(signal.SIGINT, signal.SIG_IGN); subprocess.run([sys.executable, '-c', {child!r}])"
        code = f"from ado_board_agent.work import run_command; run_command([{PY!r}, '-c', {agent!r}], '.', 1)"
        options = {"creationflags": subprocess.CREATE_NEW_CONSOLE} if WINDOWS else {
            "preexec_fn": lambda: signal.signal(signal.SIGINT, signal.SIG_DFL)}
        p = subprocess.Popen([PY, "-c", code], cwd=ROOT, stderr=subprocess.DEVNULL, **options)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        limit = time.monotonic() + 20
        while not started.exists() and time.monotonic() < limit:
            time.sleep(0.05)
        self.assertTrue(started.exists())
        if WINDOWS:  # Ctrl-C goes to everything on a console, so another process joins that console and sends it
            subprocess.run([PY, "-c", CTRL_C, str(p.pid)], check=True, timeout=30)
        else:
            p.send_signal(signal.SIGINT)
        self.assertNotEqual(p.wait(20), 0)
        self.assertTrue(ended(int(started.read_text())))


class TestCli(Case):
    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        here = os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(list(args))
        finally:
            os.chdir(here)
        return code, out.getvalue(), err.getvalue()

    def test_json_answers_and_exit_codes(self):
        self.worker()
        code, out, _ = self.call("next", "--json")
        self.assertEqual((code, json.loads(out)["exit"]), (3, 3))
        n = self.ado.add()
        code, out, _ = self.call("next", "--json")
        self.assertEqual((code, json.loads(out)["id"]), (0, n))
        code, out, _ = self.call("watch", "--once", "--json")
        self.assertEqual((code, json.loads(out)["done"][0]["reported"]), (0, True))
        code, out, _ = self.call("watch", "--once", "--json")
        self.assertEqual(json.loads(out)["done"], [{"id": n, "finished": True}])

    def test_watch_says_what_it_does_on_standard_error(self):
        self.worker()
        n = self.ado.add()
        code, out, err = self.call("watch", "--once", "--json")
        self.assertEqual((code, len(out.splitlines())), (0, 1))
        self.assertEqual([line.split(";")[0] for line in err.splitlines()],
                         [f"card {n}: claimed", f"card {n}: the agent has ended", f"card {n}: pull request opened"])

    def test_watch_prints_an_object_for_a_round_that_failed(self):
        self.worker()
        with mock.patch.object(Worker, "watch_once", side_effect=[ApiError("no network"), {"done": []}]), \
                mock.patch.object(cli.time, "sleep", side_effect=[None, KeyboardInterrupt]):
            code, out, _ = self.call("watch", "--json")
        self.assertEqual(code, 130)
        self.assertEqual([json.loads(line) for line in out.splitlines()], [{"error": "no network", "exit": 1}, {"done": []}])

    def test_a_title_that_the_terminal_cannot_show_does_not_stop_a_claim(self):
        self.worker()
        n = self.ado.add(title="caf\u00e9 \u2192")
        env = dict(os.environ, PYTHONIOENCODING="ascii", PYTHONPATH=str(ROOT))
        p = subprocess.run([PY, "-m", "ado_board_agent", "claim", str(n)], cwd=self.root, env=env, capture_output=True)
        self.assertEqual((p.returncode, b"caf\\xe9" in p.stdout), (0, True), p.stderr)

    def test_a_wrong_setting_is_named(self):
        (self.root / ".ado-board-agent.json").write_text('{"organisation": "x"}')
        code, _, err = self.call("next")
        self.assertEqual(code, 1)
        self.assertIn("organisation", err)


if __name__ == "__main__":
    unittest.main()

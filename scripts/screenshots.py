#!/usr/bin/env python3
"""Write docs/screenshots/*.svg from real output of the command line.

The commands run against the small Azure DevOps server that the tests use, in temporary clones.
Nothing is sent to a real service.

    python3 scripts/screenshots.py
"""
import getpass
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.fake_ado import FakeAdo  # noqa: E402

CHAR_W, LINE_H, PAD, BAR = 8.8, 20, 18, 34
COLOURS = {"bg": "#0d1117", "bar": "#161b22", "fg": "#e6edf3", "prompt": "#7ee787", "dim": "#8b949e", "border": "#30363d"}
AGENT = ("import pathlib; pathlib.Path('words.py').write_text("
         "'def count_words(text):\\n    return len(text.split())\\n'); print('Added count_words.')")
CHECK = ["python3", "-c", "from words import count_words; assert count_words('a b') == 2"]


def render(title, lines):
    width = round(max(len(text) for _, text in lines) * CHAR_W + 2 * PAD)
    height = BAR + PAD + len(lines) * LINE_H + PAD // 2
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'role="img" aria-label="{escape(title)}">',
           f"<title>{escape(title)}</title>",
           f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" '
           f'fill="{COLOURS["bg"]}" stroke="{COLOURS["border"]}"/>',
           f'<path d="M0.5 {BAR}V8.5a8 8 0 0 1 8-8h{width - 17}a8 8 0 0 1 8 8V{BAR}z" fill="{COLOURS["bar"]}"/>']
    for i, colour in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        out.append(f'<circle cx="{PAD + i * 20}" cy="{BAR // 2}" r="6" fill="{colour}"/>')
    out.append(f'<text x="{width / 2}" y="{BAR // 2 + 4}" text-anchor="middle" fill="{COLOURS["dim"]}" '
               f'font-family="ui-sans-serif, system-ui, sans-serif" font-size="12">{escape(title)}</text>')
    out.append('<g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="14">')
    for n, (kind, text) in enumerate(lines):
        shown = escape(text).replace(" ", "\u00a0")  # an image viewer may collapse ordinary spaces
        out.append(f'<text x="{PAD}" y="{BAR + PAD + n * LINE_H + 10}" fill="{COLOURS[kind]}">{shown}</text>')
    return "\n".join(out + ["</g></svg>"]) + "\n"


def main():
    ado = FakeAdo()
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ADO_"))}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", ADO_TOKEN="demo", PYTHONPATH=str(ROOT),
                   PYTHONDONTWRITEBYTECODE="1", GIT_AUTHOR_NAME="Demo", GIT_AUTHOR_EMAIL="demo@example.com",
                   GIT_COMMITTER_NAME="Demo", GIT_COMMITTER_EMAIL="demo@example.com")

        def git(*args, cwd):
            subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

        def start(command, clone):
            return subprocess.Popen([sys.executable, "-m", "ado_board_agent", *command.split()], cwd=base / clone,
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        def shown(command, process, note=""):
            """The lines of one command as a terminal shows them, and its exit code."""
            output = process.communicate(timeout=60)[0]
            for private in (str(base), str(Path.home()), getpass.getuser(), ado.url):
                if private in output:
                    raise SystemExit(f"{command}: the output contains {private}")
            return [("prompt", f"$ ado-board-agent {command}{note}"), *(("fg", line) for line in output.splitlines()),
                    ("dim", f"# exit status {process.returncode}")], process.returncode

        def write(name, title, results, codes):
            if [code for _, code in results] != codes:
                raise SystemExit(f"{name}: expected the exit codes {codes}: {results}")
            lines = []
            for part, _ in results:
                lines += [("fg", ""), *part]
            (ROOT / "docs" / "screenshots" / f"{name}.svg").write_text(render(title, lines[1:]), encoding="utf-8")

        git("init", "-q", "--bare", "-b", "main", "remote.git", cwd=base)
        merged = base / "merged"
        for name in ("one", "two"):
            git("clone", "-q", "remote.git", name, cwd=base)
            git("symbolic-ref", "HEAD", "refs/heads/main", cwd=base / name)
            (base / name / ".ado-board-agent.json").write_text(json.dumps({
                "organization": ado.url, "project": "My Project", "agent": [sys.executable, "-c", AGENT],
                "checks": [CHECK], "open_pr": [sys.executable, "-c", "print('https://example.com/pull/12')"],
                "merged": ["test", "-e", str(merged)]}))
        git("commit", "-q", "--allow-empty", "-m", "First", cwd=base / "one")
        git("push", "-q", "origin", "main", cwd=base / "one")

        card = ado.add("Add count_words to textkit")
        both_have_read = threading.Barrier(2)
        ado.after_read = lambda: both_have_read.wait(30)
        pair = {clone: start(f"claim {card}", clone) for clone in ("one", "two")}
        results = {clone: shown(f"claim {card}", process) for clone, process in pair.items()}
        ado.after_read = None
        winner, other = sorted(results, key=lambda clone: results[clone][1])
        write("claim", "Two agents claim one card at the same moment", [results[winner], results[other]], [0, 3])

        results = [shown(c, start(c, winner)) for c in (f"run {card}", f"report {card}", f"finish {card}")]
        merged.touch()
        results.append(shown(f"finish {card}", start(f"finish {card}", winner), "   # after a person has merged it"))
        write("card", "One card, from the agent to finished", results, [0, 0, 4, 0])
    ado.close()


if __name__ == "__main__":
    main()

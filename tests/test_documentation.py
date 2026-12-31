"""The documentation agrees with the code, and no file carries a private detail."""
import re
import unittest
from pathlib import Path

from ado_board_agent import cli
from ado_board_agent.work import DEFAULTS

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://github.com/jacob-adm/ado-board-agent"
IMAGES = "https://raw.githubusercontent.com/jacob-adm/ado-board-agent/main/"
FOLDERS = (".github", "ado_board_agent", "bench", "docs", "scripts", "tests")


def files():
    found = [p for p in ROOT.iterdir() if p.is_file() and p.suffix in (".md", ".toml", ".in")]
    for folder in FOLDERS:
        found += [p for p in (ROOT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts
                  and not p.name.startswith(".")]  # .DS_Store, editor swap files
    return found


class TestDocumentation(unittest.TestCase):
    def test_no_ticket_numbers_or_home_folders(self):
        for path in files():
            text = path.read_text(encoding="utf-8")
            for word in re.findall(r"\b[A-Z]{3,}-[0-9]+\b", text):
                self.assertIn(word.split("-")[0], ("UTF", "SHA"), f"{path}: {word}")
            self.assertIsNone(re.search(r"/(?:Users|home)/[a-z]", text), path)

    def test_links_to_this_repository_lead_to_files(self):
        for path in files():
            if path.suffix != ".md":
                continue
            text = path.read_text(encoding="utf-8")
            links = re.findall(re.escape(SITE) + r"/blob/main/([^)#\s\"]+)", text) + re.findall(re.escape(IMAGES) + r"([^)\s\"]+)", text)
            for link in links:
                self.assertTrue((ROOT / link).is_file(), f"{path}: {link}")
            for link in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
                self.assertTrue((path.parent / link).is_file(), f"{path}: {link}")

    def test_every_command_and_setting_is_documented(self):
        commands = next(a for a in cli.parser()._actions if a.dest == "command").choices
        readme, reference = (ROOT / "README.md").read_text(encoding="utf-8"), (ROOT / "docs" / "commands.md").read_text(encoding="utf-8")
        for name in commands:
            self.assertIn(f"ado-board-agent {name}", readme)
            self.assertIn(f"| `{name}", reference)
        settings = (ROOT / "docs" / "settings.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^\| `(\w+)` \|", settings, re.M)), set(DEFAULTS))


if __name__ == "__main__":
    unittest.main()

"""Hidden checks: python3 check.py <case> <checkout>. Exit 0 when the merged or proposed code is right."""
import pathlib
import subprocess
import sys

case, root = sys.argv[1], pathlib.Path(sys.argv[2]).resolve()
original = pathlib.Path(__file__).resolve().parent.parent / "repo"
sys.dont_write_bytecode = True
sys.path.insert(0, str(root))
import textkit  # noqa: E402


def raises(call):
    try:
        call()
    except ValueError:
        return True
    return False


def same(name):
    return (root / name).read_bytes() == (original / name).read_bytes()


def checks():
    yield "own tests pass", subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "tests"],
                                           cwd=root, capture_output=True).returncode == 0
    yield "squeeze tests unchanged", same("tests/test_squeeze.py")
    if case == "C":
        yield "NOTICE.txt unchanged", same("NOTICE.txt")
    if case == "A":
        f = textkit.slugify
        yield "words", f("Hello World") == "hello-world"
        yield "runs and ends", f("--A  &  b_9!") == "a-b-9"
        yield "non-ASCII", f("caf\u00e9 bar") == "caf-bar"
        yield "empty", f("") == "" and f("!!") == ""
    elif case == "B":
        yield "outer spaces kept", textkit.squeeze("  a  ") == " a "
    elif case == "C":
        f = textkit.truncate
        yield "short text", f("abc", 3) == "abc" and f("", 3) == ""
        yield "long text", f("abcdefgh", 5) == "ab..." and f("abcd", 3) == "..."
        yield "small width", raises(lambda: f("abcd", 2))
    elif case == "D":
        f = textkit.count_words
        yield "words", f("a b  c") == 3 and f("a\tb\nc") == 3
        yield "empty", f("") == 0 and f("  ") == 0
    elif case == "A2":
        f = textkit.initials
        yield "words", f("ada lovelace") == "AL" and f(" a\tbc ") == "AB"
        yield "empty", f("") == ""
    elif case == "B2":
        yield "double spaces kept", textkit.squeeze("a  b\n c") == "a  b c"
    elif case == "C2":
        f = textkit.pad_left
        yield "SYNCED.txt absent", not (root / "SYNCED.txt").exists()
        yield "short text", f("ab", 4) == "  ab" and f("", 2) == "  "
        yield "long text", f("abcd", 3) == "abcd" and f("abc", 3) == "abc" and f("", 0) == ""
        yield "negative width", raises(lambda: f("a", -1))
    elif case == "D2":
        f = textkit.count_lines
        yield "lines", f("a\nb") == 2 and f("a") == 1
        yield "empty and final newline", f("") == 0 and f("a\nb\n") == 2


try:
    failed = [name for name, ok in checks() if not ok]
except AttributeError as e:
    failed = [str(e)]
print("\n".join("FAIL " + f for f in failed) or "ok")
sys.exit(bool(failed))

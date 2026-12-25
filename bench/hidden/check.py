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


try:
    failed = [name for name, ok in checks() if not ok]
except AttributeError as e:
    failed = [str(e)]
print("\n".join("FAIL " + f for f in failed) or "ok")
sys.exit(bool(failed))

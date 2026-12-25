"""Small text helpers."""


def squeeze(text):
    """Replace every run of whitespace with one space and trim the ends."""
    return " ".join(text.split())

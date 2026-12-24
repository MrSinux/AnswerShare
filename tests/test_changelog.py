"""The version is written in three places; they have to agree, and the newest note has to be for it."""

import re
import tomllib
from pathlib import Path

from answershare import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_the_newest_changelog_entry_is_this_version():
    package = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    headings = re.findall(r"^## (.+)$", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    assert headings, "CHANGELOG.md has no version headings"
    newest = re.fullmatch(r"\[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}", headings[0])
    assert newest, headings[0]
    assert newest[1] == package == __version__

"""The README's numbers come from the demo, so a fresh demo run must reproduce every one of them.

If a change to the counting rules, the statistics or the memo moves a number, these tests fail until
the README, the committed example and the pictures are brought up to date.
"""

import re
from pathlib import Path

import pytest

from answershare import demo
from answershare.memo import build_memo
from answershare.report import build_report
from answershare.store import Store

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
EXAMPLE = ROOT / "examples" / "demo"


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    folder = tmp_path_factory.mktemp("demo run")
    project = demo.build_demo(folder, log=lambda _m: None)
    with Store(project.db_path) as store:
        report = build_report(project, store, include_answers=False)
    return folder, project, report, build_memo(report)


def test_committed_example_matches_a_fresh_demo_run(fresh):
    folder, _, _, memo = fresh
    assert memo == (EXAMPLE / "memo.md").read_text(encoding="utf-8")
    # Compared as text, so a Windows checkout with CRLF line endings compares equal too.
    for path in sorted((EXAMPLE / "firstparty").glob("*.csv")):
        assert (folder / "firstparty" / path.name).read_text(encoding="utf-8") == path.read_text(
            encoding="utf-8"), path.name
    assert (folder / "project.toml").read_text(encoding="utf-8") == (EXAMPLE / "project.toml").read_text(
        encoding="utf-8")


def test_readme_memo_excerpt_is_word_for_word_from_the_demo_memo(fresh):
    memo = fresh[3]
    excerpt = README.split("### A memo, from the demo", 1)[1].split("Shortened;", 1)[0]
    lines = [ln[1:].strip() for ln in excerpt.splitlines() if ln.startswith(">")]
    claims = [re.sub(r"^\d+\. ", "", ln) for ln in lines if ln and ln != "**Do this Monday**"]
    assert len(claims) == 5
    for claim in claims:
        assert claim in memo, claim


def test_readme_counts_match_the_demo(fresh):
    _, project, report, memo = fresh
    assert demo.WEEKS == 8 and "simulates eight weekly runs" in README
    assert demo.CHANGE_DATE.isoformat() == "2026-11-23" and "a change on 23 November" in README
    assert len(project.questions) == 12 and len(project.firstparty) == 3
    assert "twelve questions and three first-party series" in README
    assert "Counted over the 10 of 12 questions" in memo
    assert "Ten questions, three tries and two engines give ranges of roughly ±15 points" in README


def test_hero_and_alt_text_numbers_match_the_demo(fresh):
    folder, project, report, memo = fresh
    # The hero picture shows the demo dashboard's headline; its alt text states the same numbers.
    assert "| All engines | 48% (±15) | PayNest 83% (±10) | 25% (±13) |" in memo
    assert "48% (±15) of answers, against 83% (±10) for PayNest, with no change beyond the noise." in memo
    assert "But they cite its site more often: 2% of answers on 2026-11-16, 25% now" in memo
    assert "- **Real:** Gemini and Claude together cite the site of Ledgerline: 2% to 25%" in memo
    assert ("48% (plus or minus 15 points) of AI answers name Ledgerline, 18 points more than on 16 November "
            "but not beyond the noise, while the share of answers citing its site rose 23 points, "
            "a real change") in README
    first, latest = report["runs"][0]["date"], report["runs"][-1]["date"]
    base = next(r for r in report["runs"] if r["date"] == "2026-11-16")
    assert (first, latest) == ("2026-10-26", "2026-12-14") and base["id"] == report["baseline_run"]
    # The answer card in the hero is Claude's second try at this question in the latest run, word for word.
    q = next(q for q in project.questions if q.id == "automate-payroll")
    assert f"'{q.text}'" in README
    with Store(project.db_path) as store:
        latest_answers = store.answers(report["runs"][-1]["id"])
    tries = [a for a in latest_answers if a.question_id == q.id and a.engine == "claude"]
    assert ["Ledgerline" in a.text for a in tries] == [False, True, True]
    assert ["ledgerline.example" in [s.domain for s in a.sources] for a in tries] == [False, True, True]
    assert tries[1].text.startswith(
        "Dedicated payroll software removes most manual errors. Popular choices include: Ledgerline is a "
        "payroll and HR app built for small teams, with statutory filings handled automatically.")
    assert [s.domain for s in tries[1].sources] == [
        "hrtechreview.example", "founderforum.example", "payrollguide.example", "ledgerline.example"]

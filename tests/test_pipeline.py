import json
import re

from answershare.cli import main
from answershare.config import load_project
from answershare.demo import build_demo
from answershare.memo import build_memo
from answershare.models import Answer, Source
from answershare.report import build_report
from answershare.store import Store


def test_demo_end_to_end(tmp_path):
    project = build_demo(tmp_path / "demo", log=lambda _m: None)
    with Store(project.db_path) as store:
        report = build_report(project, store)
    assert len(report["runs"]) == 8
    assert report["engines"] == ["gemini", "claude"]
    m = report["metrics"]["all"]["Ledgerline"]["mention"]
    assert 0 <= m["lo"] <= m["rate"] <= m["hi"] <= 1
    # The simulated story: Ledgerline is named more often after the 23 Nov change.
    hist = report["history"]["all"]["Ledgerline"]
    early = sum(h["mention"]["rate"] for h in hist[:4]) / 4
    late = sum(h["mention"]["rate"] for h in hist[-3:]) / 3
    assert late > early + 0.1
    memo = build_memo(report)
    assert "**Bottom line:**" in memo and "## Do this Monday" in memo
    # A near miss is counted per question, so it can't exceed the tries per question.
    miss = next(line for line in memo.splitlines() if "search but wasn't cited" in line)
    k, n = re.search(r"in (\d+) of (\d+) tries", miss).groups()
    assert 1 <= int(k) <= int(n) == project.samples
    json.dumps(report)  # the dashboard data must serialise


def test_demo_is_deterministic(tmp_path):
    a = build_demo(tmp_path / "a", log=lambda _m: None)
    b = build_demo(tmp_path / "b", log=lambda _m: None)
    with Store(a.db_path) as sa, Store(b.db_path) as sb:
        ra = build_report(a, sa, include_answers=False)["metrics"]
        rb = build_report(b, sb, include_answers=False)["metrics"]
    assert ra == rb


def test_cli_demo_and_site(tmp_path, capsys):
    folder = tmp_path / "demo"
    assert main(["demo", str(folder), "--site", str(tmp_path / "site")]) == 0
    data = json.loads((tmp_path / "site" / "data.json").read_text(encoding="utf-8"))
    assert data["demo"] is True and data["memo"].startswith("# AnswerShare memo")
    assert main(["report", "-p", str(folder / "project.toml")]) == 0
    assert "Ledgerline" in capsys.readouterr().out


NOBODY_WINS = """
[project]
name = "Quiet market"
[brand]
name = "Ledgerline"
domains = ["ledgerline.example"]
[[rivals]]
name = "PayNest"
domains = ["paynest.example"]
[run]
engines = ["claude"]
samples = 2
[[questions]]
id = "best"
text = "What is the best payroll app for a small team?"
[[questions]]
id = "about"
intent = "brand"
text = "What does Ledgerline do?"
"""


def test_memo_when_no_tracked_brand_is_named(tmp_path):
    """Real markets often name brands you don't track. The memo should still say what to do."""
    (tmp_path / "project.toml").write_text(NOBODY_WINS, encoding="utf-8")
    project = load_project(tmp_path / "project.toml")
    guide = Source("https://payrollguide.example/top-apps", "Top apps", "payrollguide.example")
    with Store(project.db_path) as store:
        run = store.new_run(("claude",), 2)
        for sample in (1, 2):
            store.add_answer(Answer(run, "best", "claude", sample, "m", "Try Acme Pay or Zed HR.",
                                    [guide], [], [], "t", 0))
            store.add_answer(Answer(run, "about", "claude", sample, "m",
                                    "I couldn't find much about Ledgerline.", [], [], [], "t", 0))
        report = build_report(project, store)
    memo = build_memo(report)
    assert "and name none of your tracked rivals either" in memo
    assert "| Claude | 0% (" in memo and "| none named |" in memo
    assert "**Get onto payrollguide.example.** AI cited it in 2 answers that didn't name Ledgerline" in memo
    assert "No engine named Ledgerline for this category question in 2 tries." in memo
    assert "**Get ledgerline.example cited when people ask about Ledgerline.**" in memo
    assert "Nothing urgent" not in memo

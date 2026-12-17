import json
import re

from answershare.cli import main
from answershare.demo import build_demo
from answershare.memo import build_memo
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
    miss = next(line for line in memo.splitlines() if "but didn't cite it" in line)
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

"""What a first-time visitor and an independent fact-check tripped over before the release."""

import io
import json

import pytest

from answershare import cli, credentials
from answershare.cli import main
from answershare.config import ConfigError, FirstPartySeries, load_project
from answershare.engines import EngineUnavailable, claude_cli
from answershare.firstparty import load_series
from answershare.memo import build_memo, firstparty_verdicts
from answershare.models import Answer, Question, Reply
from answershare.report import build_report
from answershare.store import Store

PROJECT = """
[brand]
name = "Acme"
domains = ["acme.example"]
[[rivals]]
name = "Bolt"
[run]
engines = ["claude"]
samples = 2
[[questions]]
id = "best"
text = "Which tool is best?"
[[questions]]
id = "cheap"
text = "Which tool is cheapest?"
"""


@pytest.fixture
def project_file(tmp_path):
    path = tmp_path / "answershare.toml"
    path.write_text(PROJECT, encoding="utf-8")
    return path


class FakeEngine:
    name, model, min_interval_s = "claude", "fake", 0.0

    def __init__(self, allowance=99, then=None):
        self.allowance, self.then = allowance, then or EngineUnavailable("usage limit reached")

    def check(self):
        return "fake"

    def ask(self, question):
        if self.allowance <= 0:
            raise self.then
        self.allowance -= 1
        return Reply(text="Acme and Bolt both work.", model="fake")


def use(monkeypatch, *engines):
    left = iter(engines)
    monkeypatch.setattr(cli, "make_engine", lambda name, options: next(left))


# --- misspelt settings are refused, never ignored -------------------------------------------------


@pytest.mark.parametrize("old, new, says", [
    ("samples = 2", "sampels = 5", 'unknown setting "sampels" under [run]. Did you mean "samples"?'),
    ("engines = [", "engine = [", 'unknown setting "engine" under [run]. Did you mean "engines"?'),
    ("[[rivals]]", "[[rival]]", 'setting "rival" at the top level. Did you mean [[rivals]]?'),
    ('domains = ["acme.example"]', 'domain = ["acme.example"]', 'unknown setting "domain" under [brand]'),
    ("[run]", "[engine.claude]\nmax_plan_utilization = 0.2\n[run]", 'Did you mean [engines]?'),
    ("[run]", "[engines.claud]\nmodel = \"x\"\n[run]", 'unknown setting "claud" under [engines]'),
    ('id = "cheap"', 'id = "cheap"\nintnet = "problem"', 'unknown setting "intnet" in [[questions]] #2'),
])
def test_a_misspelt_setting_is_named(project_file, capsys, old, new, says):
    project_file.write_text(PROJECT.replace(old, new, 1), encoding="utf-8")
    assert main(["check", "-p", str(project_file)]) == 2
    assert says in capsys.readouterr().err


def test_first_party_settings_are_checked_too(project_file):
    entry = '[[firstparty]]\nname="B"\nfile="b.csv"\ndate_column="D"\nvalue_column="V"\n'
    project_file.write_text(PROJECT + entry + 'engine_hint = "gemni"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="engine_hint must be gemini or claude"):
        load_project(project_file)
    project_file.write_text(PROJECT + entry + 'knd = "daily"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match='unknown setting "knd"'):
        load_project(project_file)


def test_leaving_the_engines_out_never_turns_on_the_one_that_bills(project_file):
    project_file.write_text(PROJECT.replace('engines = ["claude"]\n', ""), encoding="utf-8")
    assert load_project(project_file).engines == ("claude",)


def test_a_windows_path_gets_the_forward_slash_hint(project_file):
    project_file.write_text(PROJECT + '[[firstparty]]\nfile = "C:\\Users\\me\\b.csv"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="forward slashes"):
        load_project(project_file)


# --- the first steps --------------------------------------------------------------------------------


def test_every_command_before_init_points_to_init(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for command in ("check", "run", "report", "memo", "site"):
        assert main([command]) == 2
        assert "To make this one, run: uv run answershare init\n" in capsys.readouterr().err


def test_init_check_and_run_stop_on_the_starter_text(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_engine", lambda name, options: FakeEngine())
    path = tmp_path / "brands" / "acme" / "answershare.toml"  # init makes the folders
    assert main(["init", "-p", str(path)]) == 0
    assert f'uv run answershare check -p "{path}"' in capsys.readouterr().out
    assert main(["check", "-p", str(path)]) == 1
    out = capsys.readouterr().out
    assert 'the project name "My brand"' in out
    assert 'the brand name "My Brand"' in out and 'the question "What is the best ... for ...?"' in out
    assert main(["run", "-p", str(path), "--yes"]) == 2
    assert "put your own in first" in capsys.readouterr().err
    assert load_project(path).engines == ("claude",)  # the starter costs nothing extra


def test_check_reads_the_first_party_files(project_file, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_engine", lambda name, options: FakeEngine())
    project_file.write_text(PROJECT + """
[[firstparty]]
name = "Bing"
file = "exports/bing*.csv"
date_column = "Date"
value_column = "Citations"
""", encoding="utf-8")
    assert main(["check", "-p", str(project_file)]) == 1
    assert "Bing: not readable: no file matches exports/bing*.csv" in capsys.readouterr().out
    (project_file.parent / "exports").mkdir()
    (project_file.parent / "exports" / "bing-1.csv").write_text("Date,Citations\n2026-12-01,3\n",
                                                                encoding="utf-8")
    assert main(["check", "-p", str(project_file)]) == 0
    assert "Bing: read bing-1.csv, data to 2026-12-01" in capsys.readouterr().out


def test_a_folder_a_file_or_a_damaged_database_gets_a_message_not_a_traceback(project_file, tmp_path, capsys):
    assert main(["check", "-p", str(tmp_path)]) == 2
    assert "is a folder" in capsys.readouterr().err
    (tmp_path / "taken").write_text("x", encoding="utf-8")
    assert main(["demo", str(tmp_path / "taken")]) == 2
    assert "is a file" in capsys.readouterr().err
    data = tmp_path / "answershare-data"
    data.write_text("not a folder", encoding="utf-8")
    assert main(["report", "-p", str(project_file)]) == 2
    assert "Check data_dir" in capsys.readouterr().err
    data.unlink()
    data.mkdir()
    (data / "answershare.sqlite").write_bytes(b"this is not a database at all, just text" * 40)
    assert main(["report", "-p", str(project_file)]) == 2
    assert "Can't open the saved answers" in capsys.readouterr().err


def test_the_example_key_is_not_a_key(monkeypatch):
    monkeypatch.setattr(credentials, "_windows_generic_credential", lambda _target: None)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", credentials.PLACEHOLDER)
    assert credentials.gemini_key() is None
    assert "still holds the example text" in credentials.missing_gemini_key_message()


def test_a_wrong_claude_path_is_named(monkeypatch):
    monkeypatch.setenv("ANSWERSHARE_CLAUDE_BIN", "/nope/claude")
    with pytest.raises(EngineUnavailable, match="ANSWERSHARE_CLAUDE_BIN points to /nope/claude"):
        claude_cli.find_claude_binary()


# --- runs that stop part-way ------------------------------------------------------------------------


def test_a_complete_run_has_nothing_to_resume(project_file, monkeypatch, capsys):
    use(monkeypatch, FakeEngine())
    assert main(["run", "-p", str(project_file), "--yes", "--engines", "Claude"]) == 0  # any case
    assert "To ask only the rest" not in capsys.readouterr().out
    assert main(["run", "-p", str(project_file), "--resume", "1"]) == 0
    assert "already has every answer" in capsys.readouterr().out


def test_ctrl_c_prints_the_command_that_finishes_the_run(project_file, monkeypatch, capsys):
    use(monkeypatch, FakeEngine(3, then=KeyboardInterrupt()))
    assert main(["run", "-p", str(project_file), "--yes"]) == 130
    out = capsys.readouterr().out
    assert "Run 1 has 3 of 4 answers" in out and f'run -p "{project_file}" --resume 1' in out


def test_a_run_with_no_answers_says_so(project_file, monkeypatch, capsys):
    use(monkeypatch, FakeEngine(0))
    assert main(["run", "-p", str(project_file), "--yes"]) == 1
    assert "Run 1 has 0 of 4 answers" in capsys.readouterr().out


def test_an_engine_that_fell_short_is_named_in_the_memo_and_the_report(project_file, monkeypatch, capsys):
    text = PROJECT.replace('["claude"]', '["gemini", "claude"]')
    project_file.write_text(text, encoding="utf-8")
    use(monkeypatch, FakeEngine(), FakeEngine(1))
    main(["run", "-p", str(project_file), "--yes", "--label", "after the pricing page"])
    capsys.readouterr()
    project = load_project(project_file)
    with Store(project.db_path) as store:
        report = build_report(project, store)
    assert report["runs"][-1]["missing"] == {"claude": [1, 4]}
    memo = build_memo(report)
    assert "Claude answered 1 of 4 tries" in memo and "counts for less" in memo
    assert "(after the pricing page)" in memo  # --label shows up where the run is read
    assert "0 headline comparisons" not in memo  # nothing to compare on a first run
    main(["report", "-p", str(project_file)])
    out = capsys.readouterr().out
    assert "(after the pricing page)" in out and "Claude answered 1 of 4 tries" in out


# --- the Claude sign-in when it can't be read beforehand ----------------------------------------------


@pytest.mark.parametrize("reported, stops", [(None, True), ("ANTHROPIC_API_KEY", True), ("none", False)])
def test_an_unread_sign_in_must_show_up_in_the_first_answer(monkeypatch, reported, stops):
    init = {"type": "system", "subtype": "init", "model": "m"}
    if reported:
        init["apiKeySource"] = reported
    lines = "\n".join(map(json.dumps, (init, {"type": "result", "result": "Acme."})))

    class Done:
        stdout, stderr, returncode = lines, "", 0

    calls = []
    engine = claude_cli.ClaudeCodeEngine(binary="claude")
    monkeypatch.setattr(engine, "_auth_status", lambda _binary: None)
    engine.check()
    monkeypatch.setattr(claude_cli.subprocess, "run", lambda *a, **k: calls.append(1) or Done())
    question = Question("q", "Which tool is best?", "category")
    if not stops:
        assert engine.ask(question).text == "Acme."
        return
    for _ in range(3):
        with pytest.raises(EngineUnavailable):
            engine.ask(question)
    assert len(calls) == 1  # one call at most


# --- first-party verdicts need exports about four weeks apart -------------------------------------------


@pytest.mark.parametrize("earlier, verdict", [
    ("2026-12-07", "7 days older"), ("2026-03-14", "275 days older"), ("2026-11-16", None),
])
def test_exports_that_are_not_four_weeks_apart_get_no_verdict(tmp_path, earlier, verdict):
    text = PROJECT + """
[[firstparty]]
name = "GA4"
file = "ga4.csv"
date_column = "Day"
value_column = "Sessions"
kind = "snapshot"
"""
    (tmp_path / "ga4.csv").write_text(f"Day,Sessions\n{earlier},5\n2026-12-14,20\n", encoding="utf-8")
    path = tmp_path / "answershare.toml"
    path.write_text(text, encoding="utf-8")
    project = load_project(path)
    with Store(project.db_path) as store:
        for day, said in (("2026-11-16", "Bolt"), ("2026-12-14", "Acme")):
            run = store.new_run(("claude",), 2, started_at=f"{day}T09:00:00+00:00")
            for q in ("best", "cheap"):
                for s in (1, 2):
                    store.add_answer(Answer(run, q, "claude", s, "m", said, [], [], [], day, 1))
        check = firstparty_verdicts(build_report(project, store))[0]
    if verdict:
        assert check["code"] == "unknown" and verdict in check["verdict"]
    else:
        assert check["code"] != "unknown"


def test_the_snapshot_closest_to_four_weeks_back_is_used(tmp_path):
    (tmp_path / "g.csv").write_text("Day,N\n2026-11-10,1\n2026-11-16,2\n2026-11-23,3\n2026-12-14,9\n",
                                    encoding="utf-8")
    s = load_series(FirstPartySeries("G", "g.csv", "Day", "N", kind="snapshot"), tmp_path)
    assert s.previous_through == "2026-11-16"


# --- a second fresh pair of eyes: questions added later, part runs, a second brand ----------------


THIRD = '[[questions]]\nid = "fast"\ntext = "Which tool is fastest?"\n'


def report_of(path):
    project = load_project(path)
    with Store(project.db_path) as store:
        return build_report(project, store)


def test_a_question_added_later_leaves_earlier_runs_complete(project_file, monkeypatch, capsys):
    use(monkeypatch, FakeEngine(), FakeEngine())
    assert main(["run", "-y", "-p", str(project_file)]) == 0
    project_file.write_text(PROJECT + THIRD, encoding="utf-8")
    capsys.readouterr()
    assert main(["report", "-p", str(project_file)]) == 0
    out = capsys.readouterr().out
    assert "isn't complete" not in out
    assert "This run asked 2 of the 3 questions in the project file" in out
    assert main(["run", "-y", "-p", str(project_file), "--resume", "1"]) == 0
    assert "already has every answer" in capsys.readouterr().out  # the new question isn't put into it
    assert main(["run", "-y", "-p", str(project_file)]) == 0
    runs = report_of(project_file)["runs"]
    assert [(r["questions"], r["missing"]) for r in runs] == [(2, {}), (3, {})]


def test_only_the_questions_asked_are_counted(project_file, monkeypatch):
    use(monkeypatch, FakeEngine())
    assert main(["run", "-y", "-p", str(project_file), "--questions", "best"]) == 0
    report = report_of(project_file)
    acme = report["metrics"]["all"]["Acme"]
    assert (acme["questions"], acme["asked"]) == (1, 1)
    memo = build_memo(report)
    assert "Counted over the 1 of 1 questions that don't name Acme" in memo
    assert "This run asked 1 of the 2 questions in the project file, so its numbers rest on those" in memo


def test_the_resume_hint_names_the_right_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "brands" / "acme").mkdir(parents=True)
    (tmp_path / "brands" / "acme" / "answershare.toml").write_text(PROJECT, encoding="utf-8")
    use(monkeypatch, FakeEngine(allowance=3))
    assert main(["run", "-y", "-p", "brands/acme/answershare.toml"]) == 0
    capsys.readouterr()
    assert main(["report", "-p", "brands/acme/answershare.toml"]) == 0
    assert ('To ask only the rest, run: uv run answershare run -p "brands/acme/answershare.toml" --resume 1'
            in capsys.readouterr().out)
    # The memo and dashboard may be shared, so they carry no path and no half of a command.
    memo = build_memo(report_of("brands/acme/answershare.toml"))
    assert "`uv run answershare report` prints the command that asks the rest." in memo
    assert "--resume" not in memo and "brands/acme" not in memo


def test_the_hint_for_a_missing_file_makes_that_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["check", "-p", "brands/nope/answershare.toml"]) == 2
    assert 'run: uv run answershare init -p "brands/nope/answershare.toml"' in capsys.readouterr().err


def test_a_hinted_engine_that_was_not_asked_gives_no_verdict():
    series = {"name": "Google AI impressions", "kind": "daily", "error": None, "engine_hint": "gemini",
              "last": 100, "previous": 101, "change": -0.01, "through": "2026-12-14", "points": [],
              "previous_through": "2026-11-16"}
    flat = {"real": False, "diff": 0.0}
    report = {"project": {"brand": {"name": "Acme"}}, "engines": ["claude"], "baseline_run": 1,
              "runs": [{"date": "2026-11-16"}, {"date": "2026-12-14"}], "firstparty": [series],
              "changes_baseline": {"all": {"Acme": {"mention": flat, "citation": flat}}}}
    [found] = firstparty_verdicts(report)
    assert found["code"] == "unknown"
    assert "Gemini, which gave no answers in the latest run" in found["verdict"]


@pytest.mark.parametrize("old, new, says", [
    ('name = "Bolt"', 'name = "Bolt', "A closing quote is probably missing there"),
    ('id = "best"', 'id = "best', "A closing quote is probably missing there"),
    ('[[questions]]\nid = "cheap"', '[questions]\nid = "cheap"', "double brackets, like [[questions]]"),
    ('engines = ["claude"]', "engines = []", "[run] engines is empty. Name at least one of: gemini, claude"),
])
def test_common_slips_get_the_right_advice(project_file, old, new, says):
    project_file.write_text(PROJECT.replace(old, new), encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        load_project(project_file)
    assert says in str(e.value) and "backslash" not in str(e.value)


def test_naming_no_engine_or_no_question_is_refused(project_file, capsys):
    assert main(["run", "-p", str(project_file), "--engines", ","]) == 2
    assert "--engines names no engine" in capsys.readouterr().err
    assert main(["run", "-p", str(project_file), "--questions", ","]) == 2
    assert "--questions names no question" in capsys.readouterr().err


def test_a_label_given_while_resuming_is_kept(project_file, monkeypatch):
    use(monkeypatch, FakeEngine(allowance=1), FakeEngine())
    assert main(["run", "-y", "-p", str(project_file)]) == 0
    assert main(["run", "-y", "-p", str(project_file), "--resume", "1", "--label", "second go"]) == 0
    assert report_of(project_file)["runs"][0]["label"] == "second go"


def test_two_runs_on_one_day_are_told_apart(project_file, monkeypatch):
    use(monkeypatch, FakeEngine(), FakeEngine())
    for _ in range(2):
        assert main(["run", "-y", "-p", str(project_file), "--samples", "1"]) == 0
    memo = build_memo(report_of(project_file))
    assert "(run 1)**" in memo and "1 tries" not in memo


SPEC = {"name": "Bing", "file": "bing.csv", "date_column": "Date", "value_column": "Citations"}


@pytest.mark.parametrize("days, through", [
    (("12/1/2026 12:00:00 AM", "12/13/2026 12:00:00 AM"), "2026-12-13"),
    (("01.12.2026", "13.12.2026"), "2026-12-13"),
    (("01-Dec-2026", "13-Dec-2026"), "2026-12-13"),
])
def test_more_date_layouts_are_read(tmp_path, days, through):
    rows = "".join(f"{d},4\n" for d in days)
    (tmp_path / "bing.csv").write_text(f"Date,Citations\n{rows}", encoding="utf-8")
    found = load_series(FirstPartySeries(**SPEC), tmp_path)
    assert (found.error, found.through, found.note) == (None, through, "")


def test_dates_that_read_both_ways_are_pointed_out(tmp_path):
    (tmp_path / "bing.csv").write_text("Date,Citations\n11/09/2026,4\n12/07/2026,5\n", encoding="utf-8")
    found = load_series(FirstPartySeries(**SPEC, kind="snapshot"), tmp_path)
    assert found.through == "2026-09-11"
    assert "read day first, so the last is 11 Sep 2026" in found.note


@pytest.mark.parametrize("change, says", [
    ({"date_column": "Day"}, "bing.csv has no column Day. Its columns: Date, Site, Citations"),
    ({"where": (("Sites", "a"),)}, "bing.csv has no column Sites. Its columns: Date, Site, Citations"),
    ({"where": (("Site", "b"),)}, 'no row in bing.csv has Site = "b"'),
    ({"value_column": "Site"}, 'no numbers in the column Site of bing.csv (for example "a")'),
])
def test_a_file_that_cannot_be_used_says_why(tmp_path, change, says):
    (tmp_path / "bing.csv").write_text("Date,Site,Citations\n2026-12-13,a,4\n", encoding="utf-8")
    assert load_series(FirstPartySeries(**{**SPEC, **change}), tmp_path).error == says


def test_signs_a_windows_pipe_would_garble_are_written_plainly(project_file, monkeypatch, capsys):
    use(monkeypatch, FakeEngine())
    assert main(["run", "-y", "-p", str(project_file)]) == 0
    capsys.readouterr()
    monkeypatch.setattr(cli.sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert main(["memo", "-p", str(project_file)]) == 0
    cli.sys.stdout.flush()
    raw = cli.sys.stdout.buffer.getvalue()
    assert raw.isascii() and b"answers - Claude" in raw

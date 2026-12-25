"""Ordinary situations that used to crash or print a misleading number: no runs yet, an edited
question list, runs with different engines, odd URLs and files, stale exports, bad output paths."""

import json
import sqlite3
from types import SimpleNamespace as NS

import pytest

from answershare import __version__, cli
from answershare.cli import main
from answershare.config import ConfigError, FirstPartySeries, load_project
from answershare.detect import host_of
from answershare.engines import claude_cli, gemini
from answershare.firstparty import load_series
from answershare.memo import build_memo, firstparty_verdicts, pm
from answershare.models import Answer, Question, Reply, Source
from answershare.report import build_report
from answershare.store import Store

QUESTION_IDS = [f"q{i}" for i in range(6)]
PROJECT = """
[brand]
name = "Acme"
domains = ["acme.example"]
[[rivals]]
name = "Bolt"
[run]
engines = ["gemini", "claude"]
samples = 5
""" + "".join(f'[[questions]]\nid = "{q}"\ntext = "Which tool is best for job {q}?"\n' for q in QUESTION_IDS)


@pytest.fixture
def project_file(tmp_path):
    path = tmp_path / "answershare.toml"
    path.write_text(PROJECT, encoding="utf-8")
    return path


def add_run(store, day, rates, questions=QUESTION_IDS, samples=5):
    """A run on `day` where each engine names Acme in the given share of its answers."""
    run_id = store.new_run(tuple(rates), samples, started_at=f"{day}T09:00:00+00:00")
    for engine, share in rates.items():
        cells = [(q, s) for q in questions for s in range(1, samples + 1)]
        named = round(share * len(cells))
        for i, (q, s) in enumerate(cells):
            # Spread the hits evenly over the questions instead of filling the first ones.
            hit = (i * named) // len(cells) != ((i + 1) * named) // len(cells)
            text = "Acme is a good pick." if hit else "Bolt is a good pick."
            store.add_answer(Answer(run_id, q, engine, s, "fake", text, [], [], [],
                                    f"{day}T09:00:00+00:00", 1))
    return run_id


# --- 1. before the first run ----------------------------------------------------------------


def test_memo_and_site_before_the_first_run_say_so(project_file, tmp_path, capsys):
    assert main(["memo", "-p", str(project_file)]) == 1
    assert f'No runs yet. First run: uv run answershare run -p "{project_file}"' in capsys.readouterr().out
    assert main(["site", "-p", str(project_file), "-o", str(tmp_path / "site")]) == 0
    assert "No runs yet" in capsys.readouterr().out
    data = json.loads((tmp_path / "site" / "data.json").read_text(encoding="utf-8"))
    assert data["empty"] is True and "No runs yet" in data["memo"]  # app.js shows its empty state
    assert (tmp_path / "site" / "index.html").exists()


def test_a_run_where_every_engine_stopped_at_once_counts_as_no_runs(project_file, capsys):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        store.new_run(("claude",), 3)
        assert "No runs yet" in build_memo(build_report(project, store))
    assert main(["memo", "-p", str(project_file)]) == 1


# --- 2. a question removed or renamed after a run ---------------------------------------------


def test_removing_a_question_after_a_run_keeps_every_output_working(project_file, tmp_path, capsys):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-12-01", {"claude": 0.5})
    text = project_file.read_text(encoding="utf-8")
    cut = '[[questions]]\nid = "q5"\ntext = "Which tool is best for job q5?"\n'
    project_file.write_text(text.replace(cut, "").replace('id = "q4"', 'id = "renamed"'), encoding="utf-8")
    assert main(["report", "-p", str(project_file)]) == 0
    assert "20 answers" in capsys.readouterr().out  # q0 to q3 still count, 5 tries each
    assert main(["memo", "-p", str(project_file)]) == 0
    assert main(["site", "-p", str(project_file), "-o", str(tmp_path / "site")]) == 0
    data = json.loads((tmp_path / "site" / "data.json").read_text(encoding="utf-8"))
    assert {a["question"] for a in data["answers"]} == {"q0", "q1", "q2", "q3"}
    assert next(r for r in data["matrix"] if r["id"] == "renamed")["engines"] == {}


# --- 3. runs that used different engines ------------------------------------------------------


def test_a_run_with_fewer_engines_is_compared_like_for_like(project_file):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-12-01", {"gemini": 0.9, "claude": 0.1})
        add_run(store, "2026-12-08", {"claude": 0.1})
        report = build_report(project, store)
    together = report["changes"]["all"]["Acme"]["mention"]
    alone = report["changes"]["claude"]["Acme"]["mention"]
    assert together["engines"] == ["claude"]
    assert (together["before"], together["after"]) == (alone["before"], alone["after"]) == (0.1, 0.1)
    assert not together["real"]
    memo = build_memo(report)
    assert "less often" not in memo and "50%" not in memo  # not "fell from 50% to 10%"
    assert "Claude together" not in memo  # one line for Claude, not a second "all" one
    assert "90% to 90%" not in memo and "Nothing moved beyond the noise." in memo  # that isn't a move
    # The all-engines line means the latest run's engines: both runs have a Claude-only point.
    assert [h["mention"]["rate"] for h in report["history"]["all"]["Acme"]] == [0.1, 0.1]
    assert report["history_skipped"] == []


def test_a_real_change_on_shared_engines_names_them_in_the_bottom_line(project_file):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-12-01", {"claude": 0.0})
        add_run(store, "2026-12-08", {"gemini": 0.5, "claude": 1.0})
        report = build_report(project, store)
    together = report["changes"]["all"]["Acme"]["mention"]
    assert together["engines"] == ["claude"] and together["real"]
    assert (together["before"], together["after"]) == (0.0, 1.0)
    bottom = next(ln for ln in build_memo(report).splitlines() if ln.startswith("**Bottom line:**"))
    assert "Claude's answers name Acme more often: 0% of answers on 2026-12-01, 100% now" in bottom
    assert "Only Claude can be compared with that run" in bottom and "Acme is named in 75%" in bottom
    # The earlier run has no Gemini answers, so it has no point on the all-engines line.
    assert [h["date"] for h in report["history"]["all"]["Acme"]] == ["2026-12-08"]
    assert report["history_skipped"] == [{"run": 1, "date": "2026-12-01", "engines": ["claude"]}]
    assert len(report["history"]["claude"]["Acme"]) == 2


def test_an_engine_that_stopped_part_way_is_compared_on_the_questions_it_answered(project_file):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-12-01", {"gemini": 0.9, "claude": 0.1})
        run_id = add_run(store, "2026-12-08", {"claude": 0.1})
        for s in range(1, 6):  # Gemini answered one question, then hit its quota
            hit = "Acme is a good pick." if s < 5 else "Bolt is a good pick."
            store.add_answer(Answer(run_id, "q0", "gemini", s, "fake", hit, [], [], [], "2026-12-08", 1))
        report = build_report(project, store)
    together = report["changes"]["all"]["Acme"]["mention"]
    assert together["engines"] == ["gemini", "claude"]
    # Before, over the same pairs: Claude on six questions (3 of 30) plus Gemini on q0 only.
    assert together["after"] == pytest.approx(7 / 35)
    assert together["before"] < 0.25 and not together["real"]


def test_an_engine_that_stopped_part_way_through_its_tries_weighs_the_same_in_both_runs(project_file):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        first = add_run(store, "2026-12-01", {"gemini": 0.9, "claude": 0.1})
        said = {(a.question_id, a.sample): a.text for a in store.answers(first) if a.engine == "gemini"}
        run_id = add_run(store, "2026-12-08", {"claude": 0.1})
        # Gemini goes round the questions once, starts the second round, then hits its quota,
        # answering those tries just as it did the week before.
        for q, s in [(q, s) for s in (1, 2) for q in QUESTION_IDS][:10]:
            store.add_answer(Answer(run_id, q, "gemini", s, "fake", said[q, s], [], [], [], "2026-12-08", 1))
        report = build_report(project, store)
    together = report["changes"]["all"]["Acme"]["mention"]
    # Both runs are cut to the same 10 Gemini tries and 30 Claude tries, so nothing moved,
    # although Gemini (which names Acme 90% of the time) answered a third as often.
    assert together["after"] == pytest.approx(together["before"])
    assert not together["real"] and not together["clear_of_zero"]
    assert "less often" not in build_memo(report)


# --- 6. odd URLs --------------------------------------------------------------------------------


def test_a_bracketed_placeholder_url_is_not_a_source_and_not_a_crash():
    assert host_of("https://[your-store].myshopify.com/admin") == ""
    links = claude_cli.cited_links("Go to https://[your-store].myshopify.com/admin then https://bolt.example/x")
    assert "bolt.example" in [s.domain for s in links]


def test_a_domain_written_with_a_port_still_matches(tmp_path):
    path = tmp_path / "answershare.toml"
    path.write_text(PROJECT.replace('"acme.example"', '"https://www.Acme.example:8443/shop"'),
                    encoding="utf-8")
    project = load_project(path)
    assert project.brand.domains == ("acme.example",)
    assert host_of("https://acme.example:8443/pricing") == "acme.example"
    with Store(project.db_path) as store:
        run_id = store.new_run(("claude",), 1)
        store.add_answer(Answer(run_id, "q0", "claude", 1, "m", "Try it.",
                                [Source("https://acme.example:8443/pricing")], [], [], "2026-12-01", 1))
        report = build_report(project, store)
    assert report["metrics"]["all"]["Acme"]["citation"]["k"] == 1


# --- 7. --resume remembers --questions --------------------------------------------------------


class FakeEngine:
    name = "claude"
    model = "fake"
    min_interval_s = 0.0

    def __init__(self, allowance):
        self.allowance = allowance
        self.asked = []

    def check(self):
        return "fake"

    def ask(self, question):
        if self.allowance <= 0:
            raise cli.EngineUnavailable("usage limit reached")
        self.allowance -= 1
        self.asked.append(question.id)
        return Reply(text="Acme and Bolt both work.", model="fake")


def test_resume_asks_only_the_questions_the_run_started_with(project_file, monkeypatch, capsys):
    engines = iter([FakeEngine(3), FakeEngine(100), FakeEngine(100)])
    made = []
    monkeypatch.setattr(cli, "make_engine", lambda name, options: made.append(next(engines)) or made[-1])
    monkeypatch.setattr("time.sleep", lambda _s: None)
    base = ["run", "-p", str(project_file), "--engines", "claude", "--yes"]
    assert main([*base, "--questions", "q0,q1", "--samples", "2"]) == 0
    assert f'uv run answershare run -p "{project_file}" --resume 1' in capsys.readouterr().out
    assert main([*base, "--resume", "1"]) == 0
    out = capsys.readouterr().out
    assert "2 questions x 2 tries, run 1 resumed" in out
    assert "Claude: 1 call (" in out  # only what is missing is counted, not all four
    assert sorted(made[1].asked) == ["q1"]  # the one cell the first pass missed, not q2 to q5
    project = load_project(project_file)
    with Store(project.db_path) as store:
        assert store.run(1).questions == ("q0", "q1")
        assert {a.question_id for a in store.answers(1)} == {"q0", "q1"}
    assert main([*base, "--resume", "1", "--questions", "q3"]) == 2
    assert "was started with these questions: q0, q1" in capsys.readouterr().err


def test_a_database_from_before_runs_remembered_their_questions_still_opens(tmp_path):
    path = tmp_path / "old.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, "
               "engines TEXT NOT NULL, samples INTEGER NOT NULL, label TEXT NOT NULL DEFAULT '')")
    db.execute("INSERT INTO runs (started_at, engines, samples) "
               "VALUES ('2026-12-01T00:00:00+00:00', 'claude', 3)")
    db.commit()
    db.close()
    with Store(path) as store:
        assert store.run(1).questions == ()  # NULL is read as the questions with stored answers
        assert store.run(store.new_run(("claude",), 3, questions=("q0",))).questions == ("q0",)


# --- 8. "about four weeks back" must be about four weeks back --------------------------------


def test_no_four_week_comparison_when_no_run_is_about_four_weeks_back(project_file):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        for day in ("2026-12-01", "2026-12-03", "2026-12-05"):
            add_run(store, day, {"claude": 0.5})
        report = build_report(project, store)
        assert report["baseline_run"] is None and report["changes_baseline"] == {}
        memo = build_memo(report)
        assert memo.count("**Since ") == 1 and "**Since 2026-12-03**" in memo
        add_run(store, "2026-12-31", {"claude": 0.5})  # 30, 28 and 26 days after the first three
        assert build_report(project, store)["baseline_run"] == 2  # 28 days back beats 30 and 26


def test_when_the_run_before_is_the_four_week_one_it_is_compared_once(project_file):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-11-03", {"claude": 0.0})
        add_run(store, "2026-12-01", {"claude": 1.0})
        report = build_report(project, store)
    assert report["baseline_run"] == report["previous_run"] == 1
    assert report["comparisons"]["headline"] == 2  # named and cited, not each counted twice
    memo = build_memo(report)
    assert memo.count("**Since 2026-11-03**") == 1
    assert "name Acme more often: 0% of answers on 2026-11-03, 100% now" in memo


# --- 9. a stale first-party export -------------------------------------------------------------


def test_a_stale_export_is_dated_and_not_given_a_verdict(project_file, tmp_path):
    project_file.write_text(PROJECT + '[[firstparty]]\nname = "Bing"\nfile = "bing.csv"\n'
                            'date_column = "Date"\nvalue_column = "Citations"\n', encoding="utf-8")
    rows = [f"2025-{m:02d}-{d:02d},{2 if m == 3 else 1}" for m in (1, 2, 3) for d in range(1, 29)]
    (tmp_path / "bing.csv").write_text("Date,Citations\n" + "\n".join(rows) + "\n", encoding="utf-8")
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-11-03", {"claude": 0.0})
        add_run(store, "2026-12-01", {"claude": 1.0})
        report = build_report(project, store)
    check = firstparty_verdicts(report)[0]
    assert check["code"] == "stale" and check["window"] == "28 days to 2025-03-28"
    line = next(ln for ln in build_memo(report).splitlines() if ln.startswith("- **Bing:**"))
    assert line == ("- **Bing:** 56 in the 28 days to 2025-03-28. This data ends 613 days before the latest "
                    "run (2026-12-01), so it isn't compared with the probes. Export it again.")


def test_no_first_party_verdict_without_a_run_about_four_weeks_back(project_file, tmp_path):
    project_file.write_text(PROJECT + '[[firstparty]]\nname = "Bing"\nfile = "bing.csv"\n'
                            'date_column = "Date"\nvalue_column = "Citations"\n', encoding="utf-8")
    days = [f"2026-{m:02d}-{d:02d}" for m, last in ((10, 31), (11, 30), (12, 7)) for d in range(1, last + 1)]
    rows = [f"{d},{3 if d >= '2026-11-10' else 1}" for d in days]
    (tmp_path / "bing.csv").write_text("Date,Citations\n" + "\n".join(rows) + "\n", encoding="utf-8")
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-12-01", {"claude": 0.0})
        add_run(store, "2026-12-08", {"claude": 1.0})  # a week later: no run 21 to 35 days back
        report = build_report(project, store)
    check = firstparty_verdicts(report)[0]
    assert report["baseline_run"] is None and check["change"] > 0.10
    assert check["code"] == "unknown"
    assert check["verdict"].startswith("No run sits about four weeks before the latest one")


# --- 10. "±" never implies a share below 0% or above 100% ---------------------------------------


@pytest.mark.parametrize(
    ("rate", "text"),
    [
        ({"rate": 0.48, "lo": 0.33, "hi": 0.63}, "48% (±15)"),
        ({"rate": 0.13, "lo": 0.0, "hi": 0.30}, "13% (0% to 30%)"),
        ({"rate": 0.89, "lo": 0.72, "hi": 0.96}, "89% (72% to 96%)"),
        ({"rate": 0.0, "lo": 0.0, "hi": 0.0}, "0% (±0)"),
    ],
)
def test_plus_minus_gives_way_to_the_range_when_it_would_leave_0_to_100(rate, text):
    assert pm(rate) == text


# --- 11 to 13. project files as people really save them ---------------------------------------


def test_a_project_file_saved_with_a_byte_order_mark_loads(tmp_path):
    path = tmp_path / "answershare.toml"
    path.write_bytes(b"\xef\xbb\xbf" + PROJECT.encode("utf-8"))
    assert load_project(path).brand.name == "Acme"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('name = "Acme"', 'name = "Acme"\naliases = ["-"]', 'the alias "-" has no letters or numbers'),
        ('name = "Acme"', 'name = "--"', 'the name "--" has no letters or numbers'),
        ('"acme.example"', '"https://"', "isn't a site address"),
    ],
)
def test_names_aliases_and_domains_that_reduce_to_nothing_are_refused(tmp_path, old, new, message):
    path = tmp_path / "answershare.toml"
    path.write_text(PROJECT.replace(old, new), encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_project(path)


def daily(file):
    return FirstPartySeries(name="AI visits", file=file, date_column="Date", value_column="Visits")


def test_square_brackets_in_the_project_folder_do_not_hide_first_party_files(tmp_path):
    root = tmp_path / "fp [2026]"
    root.mkdir()
    (root / "visits-a.csv").write_text("Date,Visits\n2026-12-01,3\n", encoding="utf-8")
    (root / "visits-b.csv").write_text("Date,Visits\n2026-12-02,4\n", encoding="utf-8")
    result = load_series(daily("visits-*.csv"), root)
    assert result.error is None and result.through == "2026-12-02"  # the last by name


# --- 15. the sign-in message says what happens next ---------------------------------------------


def test_unreadable_sign_in_status_says_the_run_starts_and_the_first_answer_is_checked(monkeypatch):
    engine = claude_cli.ClaudeCodeEngine()
    monkeypatch.setattr(engine, "_bin", lambda: "claude")
    monkeypatch.setattr(engine, "_auth_status", lambda _binary: None)
    message = engine.check()
    assert "a run will start, the first answer is checked instead" in message
    assert "Claude stops there unless it shows a plan sign-in" in message


# --- 17. output paths that can't be written -----------------------------------------------------


def test_bad_output_paths_get_a_message_and_exit_code_2(project_file, tmp_path, capsys):
    project = load_project(project_file)
    with Store(project.db_path) as store:
        add_run(store, "2026-12-01", {"claude": 0.5})
    assert main(["memo", "-p", str(project_file), "-o", str(tmp_path / "missing" / "m.md")]) == 2
    assert "doesn't exist" in capsys.readouterr().err
    assert main(["memo", "-p", str(project_file), "-o", str(tmp_path)]) == 2
    assert "Couldn't write the memo" in capsys.readouterr().err
    assert main(["site", "-p", str(project_file), "-o", str(project_file)]) == 2
    assert "is a file. --out needs a folder" in capsys.readouterr().err


# --- smaller things -----------------------------------------------------------------------------


def test_semicolon_and_tab_separated_exports_are_read(tmp_path):
    (tmp_path / "semi.csv").write_text("Date;Visits\n2026-12-01;3\n2026-12-02;4\n", encoding="utf-8")
    (tmp_path / "tab.csv").write_text("Date\tVisits\n2026-12-01\t3\n2026-12-02\t5\n", encoding="utf-8")
    assert load_series(daily("semi.csv"), tmp_path).last == 7
    assert load_series(daily("tab.csv"), tmp_path).last == 8


def test_a_total_row_is_skipped_but_other_unreadable_dates_are_still_reported(tmp_path):
    (tmp_path / "total.csv").write_text("Date,Visits\n2026-12-01,3\n2026-12-02,4\nTotal,7\n",
                                        encoding="utf-8")
    result = load_series(daily("total.csv"), tmp_path)
    assert result.error is None and result.last == 7
    (tmp_path / "odd.csv").write_text("Date,Visits\n2026-12-01,3\nlast week,4\n", encoding="utf-8")
    assert "1 of 2 dates" in load_series(daily("odd.csv"), tmp_path).error


def test_gemini_defaults_to_flash_lite_and_names_its_version(monkeypatch):
    assert gemini.DEFAULT_MODEL == "gemini-3.5-flash-lite"
    seen = {}

    class Opener:
        def open(self, req, timeout):
            seen["agent"] = req.get_header("User-agent")

    monkeypatch.setattr(gemini.urllib.request, "build_opener", lambda *_a: Opener())
    gemini.resolve_redirect("https://vertexaisearch.cloud.google.com/grounding-api-redirect/x")
    assert seen["agent"] == f"AnswerShare/{__version__}"


@pytest.mark.parametrize("candidate", [
    NS(finish_reason="STOP"),  # no grounding_metadata attribute at all
    NS(grounding_metadata=None, finish_reason="STOP"),
    NS(grounding_metadata=NS(grounding_chunks=None, web_search_queries=None), finish_reason="STOP"),
])
def test_a_gemini_answer_without_grounding_counts_as_no_citations(candidate):
    pytest.importorskip("google.genai")
    engine = gemini.GeminiEngine(resolve_sources=False)
    response = NS(text="Bolt is popular.", candidates=[candidate], model_version="gemini-test",
                  usage_metadata=None)
    engine._client = NS(models=NS(generate_content=lambda **kw: response))
    reply = engine.ask(Question("q", "Which tool?"))
    assert reply.text == "Bolt is popular." and reply.sources == [] and reply.search_queries == []
    assert reply.raw["grounded"] is False


def test_run_without_anyone_to_answer_go_ahead_asks_nothing(project_file, monkeypatch, capsys):
    def no_input(prompt=""):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_input)
    monkeypatch.setattr(cli, "_engines", lambda project, names: (["claude"], []))
    called = []
    monkeypatch.setattr(cli, "run_questions", lambda *a, **k: called.append(1))
    assert main(["run", "-p", str(project_file)]) == 1
    assert not called
    assert "nothing was asked. Add --yes" in capsys.readouterr().out


def _gemini_error(code, message, details=()):
    from google.genai import errors
    return errors.APIError(code, {"error": {"code": code, "message": message, "details": list(details)}})


def test_a_zero_gemini_quota_stops_at_once_with_the_reason(monkeypatch):
    pytest.importorskip("google.genai")
    from answershare.engines.base import EngineUnavailable
    slept = []
    monkeypatch.setattr(gemini.time, "sleep", slept.append)
    engine = gemini.GeminiEngine(model="gemini-3.5-flash-lite", resolve_sources=False)
    quota = {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
             "violations": [{"quotaMetric": "generativelanguage.googleapis.com/search_grounding_requests",
                             "quotaValue": "0"}]}

    def refuse(**kw):
        raise _gemini_error(429, "You exceeded your current quota.", [quota])
    engine._client = NS(models=NS(generate_content=refuse))
    with pytest.raises(EngineUnavailable, match=r"grounding_requests is 0\)\. That needs billing on the key"):
        engine.ask(Question("q", "Which tool?"))
    assert slept == []  # no point waiting for a quota of zero


def test_a_model_closed_to_new_keys_says_so(monkeypatch):
    pytest.importorskip("google.genai")
    from answershare.engines.base import EngineUnavailable
    engine = gemini.GeminiEngine(model="gemini-2.5-flash-lite", resolve_sources=False)

    def gone(**kw):
        raise _gemini_error(404, "This model models/gemini-2.5-flash-lite is no longer available to new "
                                 "users. Please update your code. We recommend you to use another API.")
    engine._client = NS(models=NS(generate_content=gone))
    with pytest.raises(EngineUnavailable, match="can't use gemini-2.5-flash-lite with this key: This model"):
        engine.ask(Question("q", "Which tool?"))


def test_a_gemini_project_without_credits_stops_with_the_reason():
    pytest.importorskip("google.genai")
    from answershare.engines.base import EngineUnavailable
    engine = gemini.GeminiEngine(resolve_sources=False)

    def unpaid(**kw):
        raise _gemini_error(402, "Your prepayment credits are depleted.")
    engine._client = NS(models=NS(generate_content=unpaid))
    with pytest.raises(EngineUnavailable, match="refused the call for payment"):
        engine.ask(Question("q", "Which tool?"))


def test_a_quota_refusal_that_outlasts_the_retries_stops_the_engine(monkeypatch):
    pytest.importorskip("google.genai")
    from answershare.engines.base import EngineUnavailable
    slept = []
    monkeypatch.setattr(gemini.time, "sleep", slept.append)
    engine = gemini.GeminiEngine(resolve_sources=False)

    def busy(**kw):
        raise _gemini_error(429, "You exceeded your current quota, please check your plan and billing "
                                 "details. For more information on this error, see the docs.")
    engine._client = NS(models=NS(generate_content=busy))
    with pytest.raises(EngineUnavailable, match=r"still refused for quota after \d tries \(You exceeded"):
        engine.ask(Question("q", "Which tool?"))
    assert slept and all(x > 0 for x in slept)


def test_a_used_up_daily_gemini_quota_stops_at_once_and_points_to_resume(monkeypatch):
    pytest.importorskip("google.genai")
    from answershare.engines.base import EngineUnavailable
    slept = []
    monkeypatch.setattr(gemini.time, "sleep", slept.append)
    engine = gemini.GeminiEngine(resolve_sources=False)

    def spent(**kw):
        raise _gemini_error(429, "Quota exceeded for metric: GenerateRequestsPerDayPerProjectPerModel.")
    engine._client = NS(models=NS(generate_content=spent))
    with pytest.raises(EngineUnavailable, match="daily quota is used up; finish tomorrow with --resume"):
        engine.ask(Question("q", "Which tool?"))
    assert slept == []

"""Wrong input gets a clear message, odd files still read, and many comparisons don't invent changes."""

import random

import pytest

from answershare import stats
from answershare.cli import main
from answershare.config import ConfigError, FirstPartySeries, load_project
from answershare.demo import NotADemoFolder, build_demo
from answershare.engines import EngineUnavailable, make_engine
from answershare.firstparty import load_series

BASE = """
[brand]
name = "Ledgerline"
{brand_extra}
[[questions]]
id = "best"
text = "What is the best payroll app?"
{extra}
"""


def write(tmp_path, brand_extra="", extra=""):
    path = tmp_path / "answershare.toml"
    path.write_text(BASE.format(brand_extra=brand_extra, extra=extra), encoding="utf-8")
    return path


# --- statistics ---------------------------------------------------------------------------


def test_benjamini_hochberg_known_example():
    p = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216]
    assert stats.benjamini_hochberg(p, q=0.05) == [True, True] + [False] * 8


def test_newcombe_p_agrees_with_the_95_percent_interval():
    for k1, n1, k2, n2 in [(3, 30, 12, 30), (9, 30, 14, 30), (0, 20, 5, 20), (10, 30, 10, 30)]:
        lo, hi = stats._newcombe(k1, n1, k2, n2)
        assert (stats._newcombe_p(k1, n1, k2, n2) < 0.05) == (lo > 0 or hi < 0)


def test_noise_alone_is_rarely_called_real_across_many_comparisons():
    """Sixty comparisons of identical rates, repeated: with the correction, almost never a 'real'."""
    rng = random.Random(5)
    false_calls = 0
    for _ in range(20):
        ps = []
        for _ in range(60):
            before = {f"q{i}": (sum(rng.random() < 0.5 for _ in range(3)), 3) for i in range(10)}
            after = {f"q{i}": (sum(rng.random() < 0.5 for _ in range(3)), 3) for i in range(10)}
            ps.append(stats.change(before, after, iters=200).p)
        false_calls += any(stats.benjamini_hochberg(ps))
    assert false_calls <= 2  # at most about 5% of reports may show one


# --- project file ---------------------------------------------------------------------------


def test_a_single_alias_or_domain_string_is_one_item_not_letters(tmp_path):
    project = load_project(write(tmp_path, 'aliases = "Ledger Line"\ndomains = "ledgerline.example"'))
    assert project.brand.aliases == ("Ledger Line",)
    assert project.brand.domains == ("ledgerline.example",)


@pytest.mark.parametrize(
    ("brand_extra", "extra", "message"),
    [
        ("", "[run]\nsamples = \"three\"", "samples must be a whole number"),
        ("", "[run]\nsamples = 0", "samples must be a whole number"),
        ("aliases = [1, 2]", "", "aliases must be a list of text"),
        ("", "[[firstparty]]\nname = \"x\"\nfile = \"x.csv\"\ndate_column = \"d\"\nvalue_column = \"v\"\n"
             "where = \"Source\"", "where must be a table"),
        ("", "[engines]\ngemini = 3", "[engines.gemini] must be a table"),
        ("", "[broken", "isn't valid TOML"),
    ],
)
def test_bad_project_files_get_a_message_not_a_traceback(tmp_path, brand_extra, extra, message):
    with pytest.raises(ConfigError, match=message.replace("[", r"\[").replace("]", r"\]")):
        load_project(write(tmp_path, brand_extra, extra))


def test_project_must_be_a_table(tmp_path):
    path = tmp_path / "answershare.toml"
    path.write_text('project = "x"\n' + BASE.format(brand_extra="", extra=""), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"\[project\] must be a table"):
        load_project(path)


def test_questions_written_as_a_table_are_explained(tmp_path):
    path = tmp_path / "answershare.toml"
    path.write_text('[brand]\nname = "A"\n[questions]\nid = "q"\ntext = "Q?"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match=r"\[\[questions\]\]"):
        load_project(path)


def test_cli_reports_a_broken_project_file(tmp_path, capsys):
    assert main(["report", "-p", str(write(tmp_path, extra="[broken"))]) == 2
    assert "isn't valid TOML" in capsys.readouterr().err


# --- engine settings ----------------------------------------------------------------------


@pytest.mark.parametrize("value", [80, 0, -0.5])
def test_plan_guard_must_be_a_share(value):
    with pytest.raises(EngineUnavailable, match="between 0 and 1"):
        make_engine("claude", {"max_plan_utilization": value})


# --- first-party files ----------------------------------------------------------------------


def series(file, kind="daily"):
    return FirstPartySeries(name="AI visits", file=file, date_column="Date", value_column="Visits",
                            kind=kind)


def test_utf16_exports_with_comment_lines_and_us_dates_are_read(tmp_path):
    rows = "".join(f"{12 if d > 9 else 11}/{d if d > 9 else d + 20}/2026,{d}\n" for d in range(1, 20))
    text = "# GA4 export\n# Property: demo\n\nDate,Visits\n" + rows
    (tmp_path / "ga4.csv").write_bytes(text.encode("utf-16"))
    result = load_series(series("ga4.csv"), tmp_path)
    # Month-first dates (12/19/2026); the 28 days to 19 Dec leave out 21 Nov, the first row.
    assert result.error is None and result.through == "2026-12-19" and result.last == sum(range(2, 20))


def test_mixed_date_layouts_are_reported_not_dropped(tmp_path):
    (tmp_path / "mixed.csv").write_text("Date,Visits\n2026-12-01,3\n02/12/2026,4\n2026-12-03,5\n",
                                        encoding="utf-8")
    result = load_series(series("mixed.csv"), tmp_path)
    assert "1 of 3 dates" in result.error and "02/12/2026" in result.error


def test_not_a_number_values_are_ignored(tmp_path):
    (tmp_path / "nan.csv").write_text("Date,Visits\n2026-12-01,nan\n2026-12-02,4\n", encoding="utf-8")
    assert load_series(series("nan.csv"), tmp_path).last == 4


def test_a_broken_first_party_file_shows_in_the_memo(tmp_path, capsys):
    path = write(tmp_path, extra="[[firstparty]]\nname = \"Bing\"\nfile = \"bing.csv\"\n"
                                 "date_column = \"Date\"\nvalue_column = \"Citations\"")
    (tmp_path / "bing.csv").write_text("Day,Clicks\n2026-12-01,3\n", encoding="utf-8")
    from answershare.memo import build_memo
    from answershare.models import Answer
    from answershare.report import build_report
    from answershare.store import Store

    project = load_project(path)
    with Store(project.db_path) as store:
        run_id = store.new_run(("claude",), 1)
        store.add_answer(Answer(run_id, "best", "claude", 1, "m", "PayNest is good.", [], [], [],
                                "2026-12-14T00:00:00+00:00", 1))
        memo = build_memo(build_report(project, store, include_answers=False))
    assert "**Bing:** couldn't read the file. bing.csv has no column" in memo


# --- the demo never touches someone else's folder --------------------------------------------


def test_demo_refuses_a_folder_that_holds_a_real_project(tmp_path):
    path = write(tmp_path)
    (tmp_path / "answershare-data").mkdir()
    (tmp_path / "answershare-data" / "keep.txt").write_text("real answers", encoding="utf-8")
    with pytest.raises(NotADemoFolder):
        build_demo(tmp_path, log=lambda _m: None)
    assert (tmp_path / "answershare-data" / "keep.txt").exists()
    assert path.read_text(encoding="utf-8").startswith("\n[brand]")


def test_demo_refuses_a_non_empty_folder_and_the_cli_says_so(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    assert main(["demo", str(tmp_path)]) == 2
    assert "isn't empty" in capsys.readouterr().err
    assert sorted(p.name for p in tmp_path.iterdir()) == ["notes.txt"]


def test_demo_can_rebuild_its_own_folder(tmp_path):
    build_demo(tmp_path / "demo", log=lambda _m: None)
    build_demo(tmp_path / "demo", log=lambda _m: None)

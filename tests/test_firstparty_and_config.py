from datetime import date, timedelta

import pytest

from answershare.config import ConfigError, FirstPartySeries, load_project
from answershare.firstparty import load_series
from answershare.report import unprompted_map

DEMO = "src/answershare/templates/demo_project.toml"


def write_daily(path, days, value):
    start = date(2026, 1, 1)
    rows = ["Date,Citations"] + [f"{start + timedelta(d)},{value}" for d in range(days)]
    path.write_text("\n".join(rows), encoding="utf-8")


def test_daily_series_sums_28_day_windows(tmp_path):
    write_daily(tmp_path / "bing.csv", 60, 2)
    s = load_series(FirstPartySeries("Bing", "bing.csv", "Date", "Citations"), tmp_path)
    assert s.last == 56 and s.previous == 56 and s.change == 0


def test_snapshot_series_and_filter(tmp_path):
    (tmp_path / "h.csv").write_text(
        "Run date,Domain,Sessions\n2026-01-01,a.example,5\n2026-01-01,b.example,9\n2026-01-08,a.example,8\n",
        encoding="utf-8")
    spec = FirstPartySeries("GA4", "h.csv", "Run date", "Sessions", kind="snapshot",
                            where=(("Domain", "a.example"),))
    s = load_series(spec, tmp_path)
    assert (s.last, s.previous) == (8, 5)  # under four weeks of history: the export before


def test_snapshot_compares_with_the_export_four_weeks_back(tmp_path):
    rows = ["Run date,Sessions"] + [f"2026-01-{d:02d},{v}" for d, v in
                                    ((1, 10), (8, 11), (15, 12), (22, 13), (29, 20))]
    (tmp_path / "h.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    s = load_series(FirstPartySeries("GA4", "h.csv", "Run date", "Sessions", kind="snapshot"), tmp_path)
    assert (s.last, s.previous, s.previous_through) == (20, 10, "2026-01-01")


def test_newest_file_wins_and_missing_columns_are_reported(tmp_path):
    write_daily(tmp_path / "x-2026-01-01.csv", 30, 1)
    (tmp_path / "x-2026-02-01.csv").write_text("Day,Other\n", encoding="utf-8")
    s = load_series(FirstPartySeries("X", "x-*.csv", "Date", "Citations"), tmp_path)
    assert s.error and "no column" in s.error


def test_demo_project_loads_and_unprompted_rule():
    p = load_project(DEMO)
    free = unprompted_map(p)
    assert "Ledgerline" not in free["ledgerline-review"]
    assert "PayNest" not in free["paynest-alternatives"]
    assert "Ledgerline" in free["best-payroll-sme"]


def test_bad_project_files(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text('[brand]\nname="A"\n[[questions]]\nid="x"\ntext="?"\n'
                 '[[questions]]\nid="x"\ntext="??"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="duplicate"):
        load_project(f)
    f.write_text('[brand]\nname="A"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="at least one"):
        load_project(f)

"""Running, stopping and resuming, and the command line's checks on what it is asked to do."""

import pytest

from answershare.cli import main
from answershare.config import load_project
from answershare.engines import EngineUnavailable, make_engine
from answershare.models import Reply
from answershare.runner import run
from answershare.store import Store

PROJECT = """
[project]
name = "Resume test"
[brand]
name = "Ledgerline"
domains = ["ledgerline.example"]
[[rivals]]
name = "PayNest"
[run]
engines = ["claude"]
samples = 2
[[questions]]
id = "best"
text = "What is the best payroll app for a small team?"
[[questions]]
id = "cheap"
text = "What is the cheapest payroll app?"
[[questions]]
id = "switch"
text = "We use spreadsheets for payroll. What should we move to?"
"""


class FakeEngine:
    """Answers until its allowance runs out, then reports a limit, like a real engine."""

    name = "claude"
    model = "fake"
    min_interval_s = 0.0

    def __init__(self, allowance: int):
        self.allowance = allowance
        self.asked = []

    def check(self) -> str:
        return "fake"

    def ask(self, question) -> Reply:
        if self.allowance <= 0:
            raise EngineUnavailable("usage limit reached")
        self.allowance -= 1
        self.asked.append(question.id)
        return Reply(text="Ledgerline and PayNest both work.", model="fake")


@pytest.fixture
def project_file(tmp_path):
    path = tmp_path / "my project" / "answershare.toml"
    path.parent.mkdir()
    path.write_text(PROJECT, encoding="utf-8")
    return path


@pytest.fixture
def project(project_file):
    return load_project(project_file)


def test_a_stopped_run_resumes_without_asking_twice(project):
    quiet = {"sleep": lambda _s: None, "log": lambda _m: None}
    with Store(project.db_path) as store:
        first = FakeEngine(allowance=4)
        run_id = run(project, store, {"claude": first}, **quiet)
        assert len(store.answers(run_id)) == 4
        second = FakeEngine(allowance=100)
        assert run(project, store, {"claude": second}, resume_run_id=run_id, **quiet) == run_id
        answers = store.answers(run_id)
    assert len(answers) == 3 * 2
    assert len({(a.question_id, a.engine, a.sample) for a in answers}) == 6
    assert len(second.asked) == 2  # only the two that the first pass missed


def test_resume_keeps_the_tries_the_run_started_with(project, project_file, capsys):
    with Store(project.db_path) as store:
        run_id = run(project, store, {"claude": FakeEngine(allowance=1)}, samples=3,
                     sleep=lambda _s: None, log=lambda _m: None)
    code = main(["run", "-p", str(project_file), "--resume", str(run_id), "--samples", "2", "--yes"])
    assert code == 2
    assert "started with 3 tries" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--samples", "0"], "--samples must be 1 or more"),
        (["--samples", "-2"], "--samples must be 1 or more"),
        (["--questions", "best,nope"], "Unknown question id: nope"),
        (["--resume", "99"], "There is no run 99 to resume"),
    ],
)
def test_run_refuses_bad_arguments_before_asking_anything(project_file, capsys, args, message):
    assert main(["run", "-p", str(project_file), "--yes", *args]) == 2
    assert message in capsys.readouterr().err


def test_unknown_engine_setting_is_reported_not_a_crash():
    with pytest.raises(EngineUnavailable, match=r"unknown setting modle under \[engines.gemini\]"):
        make_engine("gemini", {"modle": "gemini-2.5-flash-lite"})

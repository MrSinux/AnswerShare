import json
import subprocess

import pytest

from answershare.engines.base import EngineUnavailable
from answershare.engines.claude_cli import ClaudeCodeEngine, cited_links, parse_stream
from answershare.models import Question

ANSWER = (
    "Ledgerline and PayNest are both popular.\n\nSources:\n"
    "- [Best payroll apps](https://hrtechreview.example/best)\n"
    "- [PayNest pricing](https://paynest.example/pricing)"
)


def stream(api_key_source="none", utilization=0.2, overage=False, is_error=False):
    links = [{"title": "Best payroll apps", "url": "https://hrtechreview.example/best"},
             {"title": "Ledgerline", "url": "https://ledgerline.example/"}]
    events = [
        {"type": "system", "subtype": "init", "model": "claude-test", "apiKeySource": api_key_source},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "WebSearch", "input": {"query": "best payroll app"}}]}},
        {"type": "rate_limit_event", "rate_limit_info": {
            "isUsingOverage": overage,
            "unifiedWindows": {"seven_day": {"utilization": utilization}}}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content":
            'Web search results for query: "best payroll app"\n\nLinks: ' + json.dumps(links)}]}},
        {"type": "result", "subtype": "success", "is_error": is_error, "result": ANSWER,
         "total_cost_usd": 0.01},
    ]
    return "\n".join(json.dumps(e) for e in events)


def test_parse_stream_reads_everything():
    out = parse_stream(stream().splitlines())
    assert out["text"] == ANSWER
    assert out["model"] == "claude-test"
    assert out["queries"] == ["best payroll app"]
    assert [s.domain for s in out["retrieved"]] == ["hrtechreview.example", "ledgerline.example"]
    assert out["utilization"] == 0.2


def test_cited_links_are_the_links_in_the_answer():
    links = cited_links(ANSWER)
    assert [s.domain for s in links] == ["hrtechreview.example", "paynest.example"]
    assert links[0].title == "Best payroll apps"


@pytest.fixture
def fake_run(monkeypatch):
    calls = {}

    def install(stdout):
        def run(cmd, **kwargs):
            calls["cmd"], calls["kwargs"] = cmd, kwargs
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")
        monkeypatch.setattr(subprocess, "run", run)
        return calls

    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-key")
    return install


def engine():
    return ClaudeCodeEngine(binary="claude")


def test_ask_is_locked_down(fake_run):
    calls = fake_run(stream())
    reply = engine().ask(Question("q", "Which payroll app?"))
    cmd = calls["cmd"]
    assert "--safe-mode" in cmd and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--tools") + 1] == "WebSearch"
    assert calls["kwargs"]["input"] == "Which payroll app?"
    assert "ANTHROPIC_API_KEY" not in calls["kwargs"]["env"]
    assert [s.domain for s in reply.sources] == ["hrtechreview.example", "paynest.example"]


def test_refuses_api_key_billing(fake_run):
    fake_run(stream(api_key_source="ANTHROPIC_API_KEY"))
    with pytest.raises(EngineUnavailable):
        engine().ask(Question("q", "x"))


def test_stops_when_plan_usage_is_high(fake_run):
    fake_run(stream(utilization=0.85))
    e = engine()
    e.ask(Question("q", "x"))  # this answer is kept
    with pytest.raises(EngineUnavailable):
        e.ask(Question("q", "x"))


def test_stops_on_paid_overage(fake_run):
    fake_run(stream(overage=True))
    e = engine()
    e.ask(Question("q", "x"))
    with pytest.raises(EngineUnavailable):
        e.ask(Question("q", "x"))


def fake_status(monkeypatch, stdout):
    def run(cmd, **kwargs):
        assert cmd[1:] == ["auth", "status", "--json"]
        assert "ANTHROPIC_API_KEY" not in kwargs["env"]
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-key")


def test_check_refuses_a_sign_in_that_bills_per_call_before_any_question(monkeypatch):
    fake_status(monkeypatch, '{"loggedIn": true, "authMethod": "apiKey", "apiProvider": "firstParty"}')
    with pytest.raises(EngineUnavailable, match="billed per call"):
        engine().check()


def test_check_passes_on_a_plan_sign_in(monkeypatch):
    fake_status(monkeypatch, 'Warning: renew soon\n{"loggedIn": true, "authMethod": "claude.ai", '
                             '"apiProvider": "firstParty", "subscriptionType": "pro"}')
    assert "signed in to a pro plan" in engine().check()


def test_check_falls_back_when_claude_code_cannot_report(monkeypatch):
    fake_status(monkeypatch, "error: unknown command 'auth'")
    assert "first answer is checked instead" in engine().check()

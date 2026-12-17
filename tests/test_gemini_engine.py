from types import SimpleNamespace as NS

import pytest

pytest.importorskip("google.genai")

from answershare.engines.gemini import GeminiEngine  # noqa: E402
from answershare.models import Question  # noqa: E402


def fake_response():
    web = NS(uri="https://vertexaisearch.cloud.google.com/grounding-api-redirect/x",
             title="hrtechreview.example", domain="hrtechreview.example")
    web2 = NS(uri="https://vertexaisearch.cloud.google.com/grounding-api-redirect/y",
              title="PayNest pricing", domain=None)
    gm = NS(grounding_chunks=[NS(web=web), NS(web=web2)], web_search_queries=["payroll app"])
    cand = NS(grounding_metadata=gm, finish_reason="STOP")
    return NS(text="PayNest is popular.", candidates=[cand], model_version="gemini-test",
              usage_metadata=NS(prompt_token_count=10, candidates_token_count=20))


def test_reads_grounding_sources():
    e = GeminiEngine(resolve_sources=False)
    e._client = NS(models=NS(generate_content=lambda **kw: fake_response()))
    reply = e.ask(Question("q", "Which payroll app?"))
    assert reply.text == "PayNest is popular."
    assert reply.model == "gemini-test"
    assert reply.search_queries == ["payroll app"]
    assert reply.sources[0].domain == "hrtechreview.example"
    assert reply.raw["grounded"] is True

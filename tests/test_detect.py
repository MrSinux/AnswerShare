from answershare.detect import (
    host_of,
    matches_domain,
    mention_offsets,
    score_answer,
    term_pattern,
    visible_text,
)
from answershare.models import Answer, Brand, Source

LEDGER = Brand("Ledgerline", ("Ledger Line",), ("ledgerline.example",))
PAYNEST = Brand("PayNest", (), ("paynest.example",))
MAPLE = Brand("Maple Den", (), ("mapleden.example",))


def answer(text, sources=(), retrieved=()):
    return Answer(1, "q1", "gemini", 1, "m", text, list(sources), list(retrieved), [], "t", 0)


def test_whole_words_only():
    p = term_pattern("Maple Den")
    assert p.search("Try the maple den tonight")
    assert p.search("Maple-Den is open")
    assert p.search("MapleDen's menu")
    assert not p.search("mapledental clinic")
    assert not p.search("the maple denim jacket")


def test_possessive_and_case():
    assert term_pattern("PayNest").search("PAYNEST's pricing")


def test_urls_are_not_mentions():
    text = "See [this guide](https://ledgerline.example/compare) and https://paynest.example/x"
    vt = visible_text(text)
    assert "ledgerline" not in vt.lower()
    assert "paynest" not in vt.lower()
    assert "this guide" in vt


def test_link_labels_are_mentions():
    offsets = mention_offsets("Read [PayNest pricing](https://paynest.example/p).", (PAYNEST,))
    assert "PayNest" in offsets


def test_longer_name_wins_overlap():
    short = Brand("Nest")
    long = Brand("Nest Payroll")
    offsets = mention_offsets("Nest Payroll runs payroll.", (short, long))
    assert offsets == {"Nest Payroll": 0}
    offsets = mention_offsets("Nest Payroll and Nest are different.", (short, long))
    assert set(offsets) == {"Nest", "Nest Payroll"}


def test_domain_matching():
    assert host_of("https://www.Ledgerline.example/a?b") == "ledgerline.example"
    assert matches_domain("blog.ledgerline.example", ("ledgerline.example",))
    assert not matches_domain("notledgerline.example", ("ledgerline.example",))


def test_score_answer_positions_and_citations():
    a = answer(
        "PayNest is popular. Ledger Line is newer.",
        sources=[Source("https://paynest.example/pricing", "", "paynest.example")],
        retrieved=[Source("https://ledgerline.example/compare", "", "ledgerline.example")],
    )
    hits = score_answer(a, (LEDGER, PAYNEST, MAPLE))
    assert hits["PayNest"].position == 1 and hits["PayNest"].cited
    assert hits["Ledgerline"].position == 2 and not hits["Ledgerline"].cited
    assert hits["Ledgerline"].retrieved
    assert not hits["Maple Den"].mentioned and hits["Maple Den"].position is None


def test_gemini_style_source_uses_domain_field():
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc"
    a = answer("Ledgerline.", sources=[Source(redirect, "ledgerline.example", "ledgerline.example")])
    assert score_answer(a, (LEDGER,))["Ledgerline"].cited

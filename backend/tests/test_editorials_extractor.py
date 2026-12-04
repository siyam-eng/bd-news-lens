"""Tests for editorial text extraction, Unicode BMP normalization, and BCS theme tagging."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bdnews.editorials import extractor
from bdnews.editorials.config import load_editorials_config
from bdnews.editorials.tagger import tag_editorial

REPO_ROOT = Path(__file__).resolve().parents[2]
EDITORIALS_YAML = REPO_ROOT / "config" / "editorials.yaml"


def test_normalize_strips_astral_preserves_bangla_zwj_zwnj() -> None:
    raw = "বাংলাদেশ\u200dের র\u200c্যাংকিং 🚀 and 𝐌ath GDP growth."
    cleaned = extractor.normalize_paragraph(raw)

    assert "\U0001f680" not in cleaned
    assert "\U0001d40c" not in cleaned
    assert "\u200d" in cleaned
    assert "\u200c" in cleaned
    # Every surviving character must be in the BMP so Python len() == JS UTF-16 length.
    assert all(ord(ch) <= 0xFFFF for ch in cleaned)
    assert len(cleaned.encode("utf-16-le")) // 2 == len(cleaned)


def test_split_into_paragraphs_fallback_and_boilerplate_filter() -> None:
    text = (
        "Share this article on Facebook\n"
        "First substantive policy paragraph on Bangladesh LDC graduation.\n"
        "Follow us on Twitter\n"
        "Second substantive paragraph examining export diversification and RMG.\n"
        "Read more: Related story"
    )
    paras = extractor.split_into_paragraphs(text)
    assert paras == [
        "First substantive policy paragraph on Bangladesh LDC graduation.",
        "Second substantive paragraph examining export diversification and RMG.",
    ]


def test_detect_editorial_language() -> None:
    assert extractor.detect_editorial_language("অর্থনীতি ও বাজেট নিয়ে বিশ্লেষণ") == "bn"
    assert extractor.detect_editorial_language("Bangladesh macroeconomic outlook 2026") == "en"


def test_extract_editorial_document_handles_dict_object_and_bs_fallback(
    monkeypatch,
) -> None:
    @dataclass
    class FakeDoc:
        title: str
        author: str
        date: str
        text: str
        description: str
        sitename: str

    sample_text = (
        "Bangladesh faces structural inflation pressures alongside external debt obligations.\n\n"
        "Policy coordination between fiscal authorities and Bangladesh Bank remains critical."
    )
    monkeypatch.setattr(
        extractor.trafilatura,
        "bare_extraction",
        lambda *args, **kwargs: FakeDoc(
            title="Stabilising the Macroeconomy",
            author="A. Rahman",
            date="2026-12-01",
            text=sample_text,
            description="",
            sitename="The Daily Star",
        ),
    )

    doc = extractor.extract_editorial_document("<html><body></body></html>", url="https://x.test/1")
    assert doc.title == "Stabilising the Macroeconomy"
    assert doc.author == "A. Rahman"
    assert len(doc.paragraphs) == 2
    assert doc.word_count == 19
    assert doc.reading_time_min == 1
    assert doc.published_at.year == 2026
    assert doc.sitename == "The Daily Star"

    # When trafilatura returns None, BeautifulSoup fallback extracts <article p>.
    monkeypatch.setattr(extractor.trafilatura, "bare_extraction", lambda *a, **kw: None)
    html = """
    <html>
      <head>
        <meta property="og:title" content="Delta Plan Resilience" />
        <meta name="author" content="S. Khatun" />
      </head>
      <body>
        <article>
          <p>Climate adaptation in coastal Bangladesh requires sustained investment in
          embankments and salinity-tolerant crops across vulnerable polders.</p>
          <p>Renewable energy transition and solar irrigation can reduce fossil fuel
          imports over the coming decade.</p>
        </article>
      </body>
    </html>
    """
    bs_doc = extractor.extract_editorial_document(html, url="https://x.test/2")
    assert bs_doc.title == "Delta Plan Resilience"
    assert bs_doc.author == "S. Khatun"
    assert len(bs_doc.paragraphs) == 2
    assert bs_doc.word_count > 25


def test_tagger_whole_word_and_scoring_rules() -> None:
    cfg = load_editorials_config(EDITORIALS_YAML)

    # Whole-word boundaries: "said", "under", "bridge", "scope" must NOT match AI/UN/BRI/COP.
    unrelated = tag_editorial(
        "He said under the bridge in scope",
        "Officials said they remain under pressure regarding the bridge and project scope.",
        cfg.themes,
    )
    assert unrelated == []

    # Title hit weighs 3; body hits weigh 1 capped at 3 per keyword; max_themes = 2.
    tagged = tag_editorial(
        "AI governance and inflation outlook",
        (
            "Artificial intelligence and AI regulation affect youth and digital literacy. "
            "Meanwhile Bangladesh Bank addresses inflation, GDP growth, and RMG exports. "
            "Climate change and solar energy remain secondary points."
        ),
        cfg.themes,
    )
    assert len(tagged) == 2
    assert set(tagged) == {"social_youth_digital", "economy_ldc"}

    # Fallback to score >= 2 when no theme reaches 3.
    fallback_tagged = tag_editorial(
        "A general reflection",
        "Discuss climate change and biodiversity in coastal regions.",
        cfg.themes,
    )
    assert fallback_tagged == ["climate_environment"]


def test_strip_markdown_block_and_bs_markdown_fallback(monkeypatch) -> None:
    assert (
        extractor.strip_markdown_block("## Key **Policy** & *Monetary* `snake_case` Findings")
        == "Key Policy & Monetary snake_case Findings"
    )
    assert extractor.strip_markdown_block("> ***Urgent*** reform needed") == "Urgent reform needed"

    monkeypatch.setattr(extractor.trafilatura, "bare_extraction", lambda *a, **kw: None)
    html = """
    <html>
      <head><title>Banking Analysis</title></head>
      <body>
        <article>
          <h2>Structural Challenges</h2>
          <p>The <strong>central bank</strong> must enforce <em>strict</em> rules.</p>
          <blockquote>Transparency builds market confidence.</blockquote>
        </article>
      </body>
    </html>
    """
    doc = extractor.extract_editorial_document(html, url="https://x.test/md")
    assert doc.paragraphs == [
        "## Structural Challenges",
        "The **central bank** must enforce *strict* rules.",
        "> Transparency builds market confidence.",
    ]
    # Word count and summary use clean plain text without Markdown syntax
    assert doc.word_count == 13
    assert "**" not in doc.summary
    assert "##" not in doc.summary


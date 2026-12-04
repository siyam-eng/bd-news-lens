"""Tests for hybrid BCS editorial grading, author profiling, caching, and cooldown cascade."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from bdnews.editorials.grader import (
    BatchEditorialGradeResponse,
    LLMGradeItem,
    extract_author_profile,
    grade_editorial_heuristic,
    grade_editorials_with_llm,
)
from bdnews.editorials.storage import EditorialStore


class _FakeModelsAPI:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def generate_content(self, *, model: str, contents: str, config: object) -> object:
        self.calls.append((model, contents))
        if not self._responses:
            raise RuntimeError("No more fake responses")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeGenAIClient:
    def __init__(self, responses: list[object]) -> None:
        self.models = _FakeModelsAPI(responses)


class _FakeParsedResp:
    def __init__(self, parsed: BatchEditorialGradeResponse) -> None:
        self.parsed = parsed


class _FakeTextResp:
    def __init__(self, text: str) -> None:
        self.parsed = None
        self.text = text


def test_extract_author_profile_classifies_bios_and_desks() -> None:
    atype1, bio1 = extract_author_profile(
        None,
        "daily_star_editorial",
        "The Daily Star (Editorial)",
        ["We urge the Bangladesh Bank to tighten supervision."],
    )
    assert atype1 == "editorial_board"
    assert bio1 is not None and "Editorial Board" in bio1

    atype2, bio2 = extract_author_profile(
        None,
        "dhaka_tribune_opinion",
        "Dhaka Tribune (Opinion)",
        [
            "Ganges water sharing requires cooperative basin governance.",
            (
                "Dr Kawser Ahmed is Executive Director of the Conflict Research Institute "
                "and an adjunct professor of political science."
            ),
        ],
    )
    assert atype2 == "academic_economist"
    assert bio2 is not None and "Executive Director" in bio2

    atype3, bio3 = extract_author_profile(
        "Tariq Karim",
        "south_asian_voices",
        "South Asian Voices",
        [
            "Bay of Bengal connectivity shapes Indo-Pacific diplomacy.",
            "Tariq Karim is a former ambassador and senior fellow focusing on South Asia.",
        ],
    )
    assert atype3 == "diplomat_practitioner"
    assert bio3 is not None and "ambassador" in bio3.lower()


def test_heuristic_grading_ranks_high_yield_bd_and_global_over_niche_local() -> None:
    bd_banking = grade_editorial_heuristic(
        title="Bangladesh Bank reform and LDC graduation: tackling 12% NPLs",
        paragraphs=[
            "Bangladesh's LDC graduation in 2026 demands urgent banking governance reforms.",
            (
                "According to the World Bank and IMF reports, non-performing loans "
                "crossed 12 percent of total credit while inflation hit 9.8%."
            ),
            (
                "However, structural bottlenecks in export diversification beyond RMG "
                "constrain foreign reserve growth."
            ),
            (
                "Policymakers must strengthen central bank autonomy, enforce institutional "
                "accountability, and align fiscal policy."
            ),
            (
                "Long-term sustainable growth depends on transparent asset quality reviews "
                "and trade competitiveness."
            ),
        ],
        source_id="daily_star_views",
        source_name="The Daily Star (Views)",
        scope="bangladesh",
        author="Dr. Zahid Hussain",
        word_count=920,
        themes=["economy_ldc", "governance_democracy"],
    )
    assert bd_banking.total_score >= 75
    assert bd_banking.priority_tier in {"must_read", "high_value"}
    assert bd_banking.bd_relevance >= 75
    assert bd_banking.analytical_mode == "data_policy"
    assert "bd_affairs" in bd_banking.bcs_papers
    assert "essay" in bd_banking.bcs_papers

    intl_on_bd = grade_editorial_heuristic(
        title="Bay of Bengal geopolitics and Bangladesh's Indo-Pacific balancing act",
        paragraphs=[
            (
                "As US-China strategic rivalry intensifies across the Indo-Pacific, "
                "Bangladesh occupies a pivotal maritime position in the Bay of Bengal."
            ),
            (
                "Connectivity under China's BRI alongside Quad infrastructure initiatives "
                "creates both trade opportunities and diplomatic trade-offs for Dhaka."
            ),
            (
                "Multilateral diplomacy with ASEAN, India, and the United Nations remains "
                "central to Rohingya repatriation and regional stability."
            ),
            (
                "Policy analysts recommend hedging strategies grounded in economic "
                "diplomacy and UNCLOS maritime rights."
            ),
            "The author is a senior research fellow at a regional security institute.",
        ],
        source_id="lowy_interpreter",
        source_name="Lowy Institute — The Interpreter",
        scope="international",
        author="Hely Desai",
        word_count=950,
        themes=["geopolitics_ir"],
    )
    assert intl_on_bd.bd_relevance >= 55
    assert intl_on_bd.global_influence >= 65
    assert intl_on_bd.total_score >= 70
    assert "ir_empirical" in intl_on_bd.bcs_papers

    niche_local = grade_editorial_heuristic(
        title="Why Spain's municipal coalition talks stalled in Madrid",
        paragraphs=[
            (
                "Regional party leaders in Madrid argued over municipal council seats "
                "after Sunday's local vote."
            ),
            "Voters seemed tired of partisan bickering inside city hall.",
        ],
        source_id="aljazeera_opinion",
        source_name="Al Jazeera (Opinion)",
        scope="international",
        author="Carlos Ruiz",
        word_count=220,
        themes=[],
    )
    assert niche_local.total_score < bd_banking.total_score
    assert niche_local.total_score < intl_on_bd.total_score
    assert niche_local.priority_tier in {"skim_later", "worth_reading"}


def test_llm_grading_cascade_cooldown_plain_fallback_and_cache(tmp_path: Path) -> None:
    db_path = tmp_path / "editorials.db"
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)

    with EditorialStore(db_path) as store:
        aid1, _ = store.insert_scraped_article(
            article_id="art_1",
            source_id="daily_star_views",
            source_name="The Daily Star (Views)",
            scope="bangladesh",
            language="en",
            url="https://example.org/bd-1",
            title="Monetary Policy and Inflation Control in Bangladesh",
            author="Dr. Ahsan Mansur",
            published_at=now,
            fetched_at=now,
            word_count=850,
            reading_time_min=4,
            summary="Bangladesh Bank policy rate decisions.",
            paragraphs=[
                "Bangladesh Bank tightened monetary policy to curb 9.8 percent inflation.",
                "Dr. Ahsan Mansur is an economist and policy researcher.",
            ],
            themes=["economy_ldc"],
        )
        aid2, _ = store.insert_scraped_article(
            article_id="art_2",
            source_id="lowy_interpreter",
            source_name="Lowy Institute",
            scope="international",
            language="en",
            url="https://example.org/intl-2",
            title="Paraguay's Municipal Council Election",
            author="Local Writer",
            published_at=now - timedelta(hours=1),
            fetched_at=now,
            word_count=320,
            reading_time_min=2,
            summary="Local race in Asuncion.",
            paragraphs=["Local politicians campaigned for municipal office."],
            themes=[],
        )

        # First model hits 429; second hits unsupported structured output -> plain JSON succeeds!
        rate_limit_err = RuntimeError("429 RESOURCE_EXHAUSTED retryDelay: '90s'")
        unsupported_json_err = RuntimeError(
            "400 INVALID_ARGUMENT: response_schema is not supported"
        )
        plain_json = (
            '{"items": ['
            '{"article_id": "art_1", "bd_relevance": 95, "global_influence": 48, '
            '"analytical_depth_score": 26, "author_authority_score": 14, "essay_craft_score": 18, '
            '"author_type": "academic_economist", '
            '"author_bio": "Economist and policy researcher", '
            '"analytical_mode": "data_policy", "bcs_papers": ["essay", "bd_affairs"], '
            '"verdict": "Essential data-backed analysis of Bangladesh monetary policy."},'
            '{"article_id": "art_2", "bd_relevance": 5, "global_influence": 20, '
            '"analytical_depth_score": 10, "author_authority_score": 7, "essay_craft_score": 9, '
            '"author_type": "contributor", "author_bio": null, '
            '"analytical_mode": "critical_opinion", "bcs_papers": ["essay"], '
            '"verdict": "Narrow local foreign election with minimal BCS exam overlap."}'
            "]}"
        )
        client = _FakeGenAIClient(
            [rate_limit_err, unsupported_json_err, _FakeTextResp(plain_json)]
        )

        res1 = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemini-4-neon", "gemma-4-31b-it"],
            client=client,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert res1.graded_count == 2
        assert res1.model_used == "gemma-4-31b-it"
        assert "gemini-4-neon" in store.get_active_model_cooldowns(now_utc=now)

        # Re-running without force_regrade should hit 0 API calls (permanent cache)
        res2 = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemini-4-neon", "gemma-4-31b-it"],
            client=client,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert res2.graded_count == 0
        assert res2.api_calls_made == 0
        assert res2.skipped_cached == 2

        d1 = store.get_article(aid1)
        d2 = store.get_article(aid2)
        assert d1 is not None and d1.grade is not None
        assert d1.grade.grading_source == "llm"
        assert d1.grade.grading_model == "gemma-4-31b-it"
        assert d1.grade.priority_tier == "must_read"
        assert d1.grade.total_score >= 80
        assert d2 is not None and d2.grade is not None
        assert d2.grade.priority_tier == "skim_later"

        # Verify sorting & filtering by priority / author_type / bcs_paper / analytical_mode
        total_must, must_items = store.list_articles(priority="must_read", sort="score")
        assert total_must == 1
        assert must_items[0].id == aid1

        total_bd, bd_sorted = store.list_articles(
            author_type="academic_economist",
            analytical_mode="data_policy",
            bcs_paper="bd_affairs",
            sort="bd_relevance",
        )
        assert total_bd == 1
        assert bd_sorted[0].id == aid1

        # Verify structured response parsing too when force_regrade=True
        structured_item = BatchEditorialGradeResponse(
            items=[
                LLMGradeItem(
                    article_id=aid1,
                    bd_relevance=90,
                    global_influence=50,
                    analytical_depth_score=25,
                    author_authority_score=14,
                    essay_craft_score=17,
                    author_type="academic_economist",
                    author_bio="Economist",
                    analytical_mode="data_policy",
                    bcs_papers=["essay", "bd_affairs"],
                    verdict="Updated structured grade.",
                ),
                LLMGradeItem(
                    article_id=aid2,
                    bd_relevance=5,
                    global_influence=20,
                    analytical_depth_score=10,
                    author_authority_score=7,
                    essay_craft_score=9,
                    author_type="contributor",
                    author_bio=None,
                    analytical_mode="critical_opinion",
                    bcs_papers=["essay"],
                    verdict="Still low relevance.",
                ),
            ]
        )
        client2 = _FakeGenAIClient([_FakeParsedResp(structured_item)])
        res3 = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemma-4-31b-it"],
            force_regrade=True,
            client=client2,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert res3.graded_count == 2
        assert store.get_article(aid1).grade.verdict == "Updated structured grade."  # type: ignore[union-attr]

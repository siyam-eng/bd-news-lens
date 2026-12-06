"""Tests for hybrid BCS editorial grading, author profiling, caching, and cooldown cascade."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fake_transport import FakeModelError, FakeModelTransport

from bdnews.editorials.grader import (
    BatchEditorialGradeResponse,
    LLMGradeItem,
    extract_author_profile,
    grade_editorial_heuristic,
    grade_editorials_with_llm,
)
from bdnews.editorials.storage import EditorialStore
from bdnews.pipeline import genai_client as genai_client_mod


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
        rate_limit_err = FakeModelError("429 RESOURCE_EXHAUSTED retryDelay: '90s'", code=429)
        unsupported_json_err = FakeModelError(
            "400 INVALID_ARGUMENT: response_schema is not supported", code=400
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
        transport = FakeModelTransport(
            generate_responses=[rate_limit_err, unsupported_json_err, plain_json]
        )

        res1 = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemini-4-neon", "gemma-4-31b-it"],
            transport=transport,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert res1.graded_count == 2
        assert res1.model_used == "gemma-4-31b-it"
        assert store.is_model_in_cooldown("gemini-4-neon", now_utc=now) is True
        assert "gemini-4-neon" in store.get_active_cooldowns(now_utc=now)

        # Re-running without force_regrade should hit 0 API calls (permanent cache)
        res2 = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemini-4-neon", "gemma-4-31b-it"],
            transport=transport,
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
        transport2 = FakeModelTransport(generate_responses=[structured_item])
        res3 = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemma-4-31b-it"],
            force_regrade=True,
            transport=transport2,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert res3.graded_count == 2
        assert store.get_article(aid1).grade.verdict == "Updated structured grade."  # type: ignore[union-attr]


def test_grade_editorials_empty_batch_sets_cooldown_and_preserves_remaining_batches(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "editorials.db"
    now = datetime(2026, 12, 4, 11, 0, tzinfo=UTC)

    with EditorialStore(db_path) as store:
        for i in range(4):
            store.insert_scraped_article(
                article_id=f"art_{i}",
                source_id="daily_star_views",
                source_name="The Daily Star",
                scope="bangladesh",
                language="en",
                url=f"https://example.org/empty-batch-{i}",
                title=f"Bangladesh Reform Editorial {i}",
                author="Editorial Board",
                published_at=now - timedelta(minutes=i),
                fetched_at=now,
                word_count=500,
                reading_time_min=3,
                summary="Reform summary.",
                paragraphs=["Bangladesh economic reform requires strong institutions."],
                themes=["economy_ldc"],
            )

        def _handler(model: str, contents: str, _cfg: Any) -> BatchEditorialGradeResponse:
            if model == "gemini-4-neon":
                return BatchEditorialGradeResponse(
                    items=[
                        LLMGradeItem(
                            article_id="wrong_id",
                            bd_relevance=80,
                            global_influence=50,
                            analytical_depth_score=20,
                            author_authority_score=10,
                            essay_craft_score=15,
                            author_type="editorial_board",
                            analytical_mode="institutional_editorial",
                            bcs_papers=["essay"],
                            verdict="Mismatched id.",
                        )
                    ]
                )
            ids = [
                line.removeprefix("=== ARTICLE ").removesuffix(" ===").strip()
                for line in contents.splitlines()
                if line.startswith("=== ARTICLE ")
            ]
            return BatchEditorialGradeResponse(
                items=[
                    LLMGradeItem(
                        article_id=aid,
                        bd_relevance=85,
                        global_influence=55,
                        analytical_depth_score=22,
                        author_authority_score=12,
                        essay_craft_score=16,
                        author_type="editorial_board",
                        analytical_mode="institutional_editorial",
                        bcs_papers=["essay", "bd_affairs"],
                        verdict=f"Graded {aid}.",
                    )
                    for aid in ids
                ]
            )

        transport = FakeModelTransport(generate_handler=_handler)
        summary = grade_editorials_with_llm(
            store,
            api_key="test-key",
            models=["gemini-4-neon", "gemini-4-hydrogen"],
            batch_size=2,
            transport=transport,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )

        # First model fails batch 0 with empty_batch, breaks before batch 1,
        # and second model grades all 4 articles across both batches.
        assert summary.graded_count == 4
        assert summary.model_used == "gemini-4-hydrogen"
        assert summary.api_calls_made == 3  # 1 empty on neon + 2 batches on hydrogen
        assert [m for m, _, _ in transport.generate_calls] == [
            "gemini-4-neon",
            "gemini-4-hydrogen",
            "gemini-4-hydrogen",
        ]
        cooldowns = store.get_active_cooldowns(now_utc=now)
        assert "gemini-4-neon" in cooldowns
        assert cooldowns["gemini-4-neon"][1] == "empty_batch"


def test_grade_editorials_routes_through_create_genai_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "editorials.db"
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    captured: dict[str, Any] = {}
    real_factory = genai_client_mod.create_genai_client

    def _wrapped_create_genai_client(
        config: Any = None, *, api_key: str | None = None, timeout_seconds: int = 60
    ) -> Any:
        real_client = real_factory(config, api_key=api_key, timeout_seconds=timeout_seconds)
        captured["timeout"] = real_client._api_client._http_options.timeout
        captured["attempts"] = real_client._api_client._http_options.retry_options.attempts
        captured["api_key"] = api_key
        captured["models"] = FakeModelTransport(
            generate_responses=[
                BatchEditorialGradeResponse(
                    items=[
                        LLMGradeItem(
                            article_id="art_client",
                            bd_relevance=88,
                            global_influence=60,
                            analytical_depth_score=24,
                            author_authority_score=13,
                            essay_craft_score=16,
                            author_type="editorial_board",
                            analytical_mode="institutional_editorial",
                            bcs_papers=["essay", "bd_affairs"],
                            verdict="Routed via create_genai_client.",
                        )
                    ]
                )
            ]
        )
        return type("_ClientStub", (), {"models": captured["models"]})()

    monkeypatch.setattr(genai_client_mod, "create_genai_client", _wrapped_create_genai_client)

    with EditorialStore(db_path) as store:
        store.insert_scraped_article(
            article_id="art_client",
            source_id="daily_star_views",
            source_name="The Daily Star",
            scope="bangladesh",
            language="en",
            url="https://example.org/client-check",
            title="Bangladesh Infrastructure Policy",
            author="Editorial Board",
            published_at=now,
            fetched_at=now,
            word_count=450,
            reading_time_min=2,
            summary="Summary.",
            paragraphs=["Bangladesh infrastructure investment requires governance."],
            themes=["economy_ldc"],
        )

        summary = grade_editorials_with_llm(
            store,
            api_key="secret-demo-key",
            models=["gemini-4-neon"],
            timeout_seconds=33,
            retry_delays=(),
            inter_batch_delay_s=0.0,
            now_utc=now,
        )
        assert summary.graded_count == 1
        assert captured["api_key"] == "secret-demo-key"
        assert captured["timeout"] == 33000
        assert captured["attempts"] == 1

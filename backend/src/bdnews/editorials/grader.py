"""Hybrid editorial grading: deterministic BCS rubric baseline + cached Gemini cascade."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from bdnews.config import DEFAULT_ANALYSIS_MODELS
from bdnews.editorials.config import EditorialScope
from bdnews.editorials.models import (
    AnalyticalMode,
    AuthorType,
    BcsPaperFit,
    EditorialArticleDetail,
    EditorialGrade,
    PriorityTier,
)
from bdnews.pipeline.genai_client import classify_error_cooldown

if TYPE_CHECKING:
    from bdnews.editorials.storage import EditorialStore

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.DOTALL)

_VALID_AUTHOR_TYPES: set[str] = {
    "editorial_board",
    "academic_economist",
    "think_tank_analyst",
    "diplomat_practitioner",
    "journalist_columnist",
    "contributor",
}
_VALID_ANALYTICAL_MODES: set[str] = {
    "data_policy",
    "geopolitical_brief",
    "institutional_editorial",
    "conceptual_explainer",
    "critical_opinion",
}
_VALID_BCS_PAPERS: set[str] = {
    "essay",
    "bd_affairs",
    "ir_conceptual",
    "ir_empirical",
    "ir_policy_brief",
}

_THINK_TANK_SOURCE_IDS = {
    "lowy_interpreter",
    "south_asian_voices",
    "crisis_group",
    "atlantic_council",
}

_BIO_SKIP_PREFIX_RE = re.compile(
    r"^(?:disclaimer:|follow\s+the\s+daily\s+star|to\s+contribute|image\s*\d*:|photo:|"
    r"editor's\s+note:|the\s+views\s+expressed\s+in\s+this\s+article\s+are\s+those)",
    re.IGNORECASE,
)

_DIPLOMAT_RE = re.compile(
    r"\b(?:ambassador|envoy|foreign\s+minister|former\s+minister|state\s+minister|"
    r"secretary(?:\s+general)?|governor|deputy\s+governor|central\s+bank|chief\s+justice|"
    r"justice|high\s+commissioner|commissioner|policymaker|civil\s+servant|bureaucrat|"
    r"major\s+general|brigadier|air\s+commodore|rear\s+admiral|un\s+official|"
    r"cabinet\s+secretary|retired\s+diplomat)\b",
    re.IGNORECASE,
)
_ACADEMIC_RE = re.compile(
    r"\b(?:professor|prof\.|ph\.?d\.?|dr\.|economist|lecturer|academic|university|"
    r"faculty|scholar|dean|chair\s+of|researcher\s+at|department\s+of|"
    r"bids|cpd|sanem|pri|biiss)\b",
    re.IGNORECASE,
)
_THINK_TANK_RE = re.compile(
    r"\b(?:senior\s+fellow|research\s+fellow|nonresident\s+fellow|policy\s+fellow|"
    r"research\s+director|executive\s+director|program\s+director|policy\s+analyst|"
    r"strategic\s+analyst|think\s+tank|research\s+institute|stimson|lowy|crisis\s+group|"
    r"atlantic\s+council|brookings|carnegie|chatham\s+house|cfr)\b",
    re.IGNORECASE,
)
_JOURNALIST_RE = re.compile(
    r"\b(?:columnist|correspondent|senior\s+editor|associate\s+editor|journalist|"
    r"staff\s+writer|bureau\s+chief|editorial\s+writer|features\s+editor)\b",
    re.IGNORECASE,
)
_BIO_SENTENCE_RE = re.compile(
    r"(?:\b(?:is|was|serves\s+as|works\s+as|teaches\s+at)\s+(?:a|an|the)?\s*"
    r"(?:professor|fellow|director|ambassador|economist|analyst|researcher|columnist|"
    r"journalist|lecturer|scholar|chair|executive|senior|former|retired|specialist|consultant)\b|"
    r"^\s*(?:dr\.|prof\.|ambassador|justice)\s)",
    re.IGNORECASE,
)

# --- Heuristic Relevance & Depth Regexes ---
_BD_DIRECT_RE = re.compile(
    r"\b(?:bangladesh|bangladeshi|dhaka|chattogram|chittagong|khulna|rajshahi|sylhet|"
    r"padma\s+bridge|payra|matarbari|rooppur|sundarbans|rohingya|cox'?s\s+bazar|"
    r"bangladesh\s+bank|bbs|nbr|bsec|beza|bepza|rmg|garment|apparel|ldc\s+graduation|"
    r"delta\s+plan|liberation\s+war|1971|language\s+movement|1952|bnp|awami\s+league|"
    r"interim\s+government|july\s+uprising|teesta|farakka|st\.?\s*martin|cht|"
    r"chittagong\s+hill\s+tracts|bimstec|bay\s+of\s+bengal|taka|crore|lakh)\b",
    re.IGNORECASE,
)
_SOUTH_ASIA_RE = re.compile(
    r"\b(?:south\s+asia|saarc|india|new\s+delhi|myanmar|arakan|rakhine|pakistan|"
    r"sri\s+lanka|nepal|bhutan|indian\s+ocean|bengal|assam|west\s+bengal|kolkata)\b",
    re.IGNORECASE,
)
_GLOBAL_STRATEGIC_RE = re.compile(
    r"\b(?:us-china|united\s+states|washington|beijing|china|indo-pacific|quad|bri|"
    r"belt\s+and\s+road|united\s+nations|security\s+council|veto|wto|imf|world\s+bank|"
    r"adb|cop\d*|ipcc|loss\s+and\s+damage|climate\s+finance|climate\s+change|"
    r"tariff|trade\s+war|supply\s+chain|global\s+economy|monetary\s+policy|inflation|"
    r"sovereign\s+debt|sanctions|nato|european\s+union|g20|brics|asean|middle\s+east|"
    r"iran|israel|gaza|palestine|ukraine|russia|nuclear|maritime|unclos|"
    r"artificial\s+intelligence|ai\s+governance|semiconductor|energy\s+transition|"
    r"renewable\s+energy|refugee|migration|multilateral|geopolitic|hegemony|"
    r"soft\s+power|diplomacy|foreign\s+policy|global\s+south)\b",
    re.IGNORECASE,
)
_LOCAL_FOREIGN_POLITICS_RE = re.compile(
    r"\b(?:paraguay|taiwan|argentina|falklands|spain|vox|madrid|congressional|"
    r"democrats|republicans|house\s+minority|senate|mayor|municipal|provincial|"
    r"far-right\s+in\s+spain|midterm)\b",
    re.IGNORECASE,
)
_EMPIRICAL_DATA_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*%|\b\d+(?:\.\d+)?\s*(?:percent|per\s+cent|billion|million|trillion|crore|lakh|bps)\b|"
    r"[$€£৳]\s*\d+|\b(?:gdp|cpi|npl|fdi|remittance|reserve|deficit|surplus|yield|index)\b)",
    re.IGNORECASE,
)
_INSTITUTIONAL_CITE_RE = re.compile(
    r"\b(?:world\s+bank|imf|adb|united\s+nations|undp|unhcr|who|ipcc|cop\d+|wto|ilo|"
    r"unesco|unclos|bangladesh\s+bank|bbs|cpd|bids|transparency\s+international|"
    r"constitution|article\s+\d+|amendment|ordinance|act\b|accord|treaty|convention|"
    r"charter|report|survey|committee|commission|white\s+paper)\b",
    re.IGNORECASE,
)
_ANALYTICAL_REASONING_RE = re.compile(
    r"\b(?:however|nevertheless|conversely|whereas|consequently|therefore|moreover|"
    r"structural|empirical|trade-?off|bottleneck|fiscal|monetary|institutional|"
    r"governance|accountability|transparency|reform|recommend|strategy|framework|"
    r"long-term|sustainable|capacity|constraint|incentive|mechanism|implication)\b",
    re.IGNORECASE,
)
_POLICY_ACTION_RE = re.compile(
    r"\b(?:should|must|recommend|policy|roadmap|action\s+plan|strategy|reform|"
    r"bilateral|multilateral|diplomatic|negotiate|repatriation|diversif)\b",
    re.IGNORECASE,
)
_CONCEPTUAL_RE = re.compile(
    r"\b(?:concept|theory|framework|doctrine|definition|sovereignty|soft\s+power|"
    r"fragile\s+state|hegemony|constitutional|jurisprudence|historical|evolution|"
    r"philosoph|ethics|meaning\s+of)\b",
    re.IGNORECASE,
)


def _clamp(val: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(val)))


def priority_tier_for_score(total_score: int) -> PriorityTier:
    """Map 0-100 marks into BCS reading queue priority labels."""
    if total_score >= 80:
        return "must_read"
    if total_score >= 65:
        return "high_value"
    if total_score >= 45:
        return "worth_reading"
    return "skim_later"


def _compute_relevance_score(bd_relevance: int, global_influence: int) -> int:
    blended = 0.72 * max(bd_relevance, global_influence) + 0.28 * min(
        bd_relevance, global_influence
    )
    return _clamp(round(35 * blended / 100), 0, 35)


def extract_author_profile(
    author: str | None,
    source_id: str,
    source_name: str,
    paragraphs: Sequence[str],
) -> tuple[AuthorType, str | None]:
    """Infer writer authority category and optional bio snippet from byline & trailing text."""
    clean_author = (author or "").strip()
    lower_source = f"{source_id} {source_name}".lower()

    is_editorial_desk = not clean_author or "editorial" in clean_author.lower()
    if (
        source_id in {"daily_star_editorial", "new_age_editorial"}
        or ("editorial" in lower_source and is_editorial_desk)
    ):
        return ("editorial_board", f"{source_name} Editorial Board")

    candidate_sentences: list[str] = []
    if paragraphs:
        probe_paras = [*paragraphs[-2:], paragraphs[0]]
        for para in probe_paras:
            if _BIO_SKIP_PREFIX_RE.match(para.strip()):
                continue
            for sent in re.split(r"(?<=[.!?])\s+", para.strip()):
                sent_clean = sent.strip()
                if 18 <= len(sent_clean) <= 280 and not _BIO_SKIP_PREFIX_RE.match(sent_clean):
                    candidate_sentences.append(sent_clean)

    bio_text: str | None = None
    for sent in candidate_sentences:
        has_author_cred = bool(
            clean_author
            and clean_author.split()[0].lower() in sent.lower()
            and (
                _ACADEMIC_RE.search(sent)
                or _THINK_TANK_RE.search(sent)
                or _DIPLOMAT_RE.search(sent)
            )
        )
        if _BIO_SENTENCE_RE.search(sent) or has_author_cred:
            bio_text = sent[:137].rstrip() + "..." if len(sent) > 140 else sent
            break

    combined = " ".join(part for part in (clean_author, bio_text or "") if part)

    if _DIPLOMAT_RE.search(combined):
        return ("diplomat_practitioner", bio_text)
    if _ACADEMIC_RE.search(combined):
        return ("academic_economist", bio_text)
    if _THINK_TANK_RE.search(combined):
        return ("think_tank_analyst", bio_text)
    if _JOURNALIST_RE.search(combined):
        return ("journalist_columnist", bio_text)

    # Source-level priors when byline lacks explicit credentials
    if source_id == "the_conversation":
        return ("academic_economist", bio_text or "Academic contributor (The Conversation)")
    if source_id in _THINK_TANK_SOURCE_IDS:
        return ("think_tank_analyst", bio_text)

    return ("contributor", bio_text)


def _infer_analytical_mode(
    *,
    author_type: AuthorType,
    data_hits: int,
    cite_hits: int,
    global_hits: int,
    conceptual_hits: int,
    themes: Sequence[str],
    bd_relevance: int,
    global_influence: int,
) -> AnalyticalMode:
    if author_type == "editorial_board":
        return "institutional_editorial"
    if (
        data_hits >= 5
        or (data_hits >= 3 and cite_hits >= 2)
        or ("economy_ldc" in themes and data_hits >= 3)
    ):
        return "data_policy"
    if (
        "geopolitics_ir" in themes
        or (global_influence >= 58 and global_hits >= 4)
        or (author_type == "think_tank_analyst" and global_hits >= 3)
    ):
        return "geopolitical_brief"
    if conceptual_hits >= 3 or ("history_culture" in themes and bd_relevance >= 40):
        return "conceptual_explainer"
    return "critical_opinion"


def _infer_bcs_papers(
    *,
    bd_relevance: int,
    global_influence: int,
    essay_craft_score: int,
    analytical_mode: AnalyticalMode,
    themes: Sequence[str],
    policy_hits: int,
    conceptual_hits: int,
) -> list[BcsPaperFit]:
    papers: list[BcsPaperFit] = []
    if essay_craft_score >= 13 or any(
        t in themes
        for t in (
            "economy_ldc",
            "governance_democracy",
            "climate_environment",
            "social_youth_digital",
            "history_culture",
        )
    ):
        papers.append("essay")
    if bd_relevance >= 52:
        papers.append("bd_affairs")
    if global_influence >= 55 or "geopolitics_ir" in themes:
        papers.append("ir_empirical")
    if (
        (analytical_mode == "geopolitical_brief" or "geopolitics_ir" in themes)
        and (policy_hits >= 3 or bd_relevance >= 45)
    ):
        papers.append("ir_policy_brief")
    if conceptual_hits >= 3 or analytical_mode == "conceptual_explainer":
        papers.append("ir_conceptual")
    if not papers:
        papers.append("essay")
    return papers[:3]


def _build_heuristic_verdict(
    *,
    priority_tier: PriorityTier,
    bd_relevance: int,
    global_influence: int,
    analytical_depth_score: int,
    author_type: AuthorType,
    bcs_papers: Sequence[BcsPaperFit],
) -> str:
    reasons: list[str] = []
    if bd_relevance >= 70 and global_influence >= 60:
        reasons.append("High Bangladesh policy & global strategic overlap")
    elif bd_relevance >= 65:
        reasons.append("Strong Bangladesh policy relevance")
    elif global_influence >= 68:
        reasons.append("Major global geopolitical or economic significance")
    elif priority_tier == "skim_later":
        reasons.append("Limited direct overlap with Bangladesh or core global BCS themes")
    else:
        reasons.append("Moderate thematic relevance")

    if analytical_depth_score >= 21:
        reasons.append("backed by solid empirical data & institutional citations")
    elif author_type in {"academic_economist", "think_tank_analyst", "diplomat_practitioner"}:
        reasons.append("expert analytical perspective")
    elif author_type == "editorial_board":
        reasons.append("concise institutional editorial stance")

    paper_label = {
        "essay": "Essays",
        "bd_affairs": "BD Affairs",
        "ir_empirical": "IR Empirical",
        "ir_policy_brief": "Policy Brief",
        "ir_conceptual": "IR Concepts",
    }
    fit_txt = ", ".join(paper_label[p] for p in bcs_papers[:2])
    return f"{'; '.join(reasons)} (useful for {fit_txt})."


def grade_editorial_heuristic(
    *,
    title: str,
    paragraphs: Sequence[str],
    source_id: str,
    source_name: str,
    scope: EditorialScope,
    author: str | None,
    word_count: int,
    themes: Sequence[str],
    now_utc: datetime | None = None,
) -> EditorialGrade:
    """Compute an explainable offline BCS grade (0-100) from text, metadata, and author bio."""
    timestamp = now_utc or datetime.now(UTC)
    body_text = "\n".join(paragraphs)
    full_text = f"{title}\n{body_text}"

    author_type, author_bio = extract_author_profile(author, source_id, source_name, paragraphs)

    # 1. Bangladesh Relevance (0-100)
    bd_title_hits = len(_BD_DIRECT_RE.findall(title))
    bd_body_hits = len(_BD_DIRECT_RE.findall(body_text))
    sa_hits = len(_SOUTH_ASIA_RE.findall(full_text))

    bd_score = 42 if scope == "bangladesh" else 6
    bd_score += min(28, bd_title_hits * 16)
    bd_score += min(32, bd_body_hits * 6)
    bd_score += min(12, sa_hits * 3)
    if scope == "international" and bd_body_hits + bd_title_hits >= 2:
        bd_score += 12  # International outlet focusing on Bangladesh = high exam value
    if scope == "bangladesh" and themes:
        bd_score += 4
    bd_relevance = _clamp(bd_score, 0, 100)

    # 2. Global Influence (0-100)
    global_title_hits = len(_GLOBAL_STRATEGIC_RE.findall(title))
    global_body_hits = len(_GLOBAL_STRATEGIC_RE.findall(body_text))
    local_foreign_hits = len(_LOCAL_FOREIGN_POLITICS_RE.findall(full_text))

    global_score = 22 if scope == "international" else 14
    global_score += min(30, global_title_hits * 15)
    global_score += min(38, global_body_hits * 5)
    if "geopolitics_ir" in themes or "climate_environment" in themes:
        global_score += 8
    if (
        scope == "international"
        and local_foreign_hits >= 2
        and global_title_hits == 0
        and global_body_hits <= 3
        and bd_body_hits == 0
    ):
        global_score = min(global_score, 40)
    global_influence = _clamp(global_score, 0, 100)

    relevance_score = _compute_relevance_score(bd_relevance, global_influence)

    # 3. Analytical Depth & Evidence (0-30)
    data_hits = len(_EMPIRICAL_DATA_RE.findall(full_text))
    cite_hits = len(_INSTITUTIONAL_CITE_RE.findall(full_text))
    reason_hits = len(_ANALYTICAL_REASONING_RE.findall(full_text))
    policy_hits = len(_POLICY_ACTION_RE.findall(full_text))
    conceptual_hits = len(_CONCEPTUAL_RE.findall(full_text))

    if word_count < 300:
        length_pts = 3
    elif word_count < 550:
        length_pts = 6
    elif word_count <= 1900:
        length_pts = 8
    else:
        length_pts = 7

    depth_raw = (
        length_pts
        + min(8, data_hits * 2)
        + min(7, cite_hits * 2)
        + min(7, reason_hits)
    )
    analytical_depth_score = _clamp(depth_raw, 0, 30)

    # 4. Author Authority & Voice (0-15)
    author_base = {
        "diplomat_practitioner": 14,
        "academic_economist": 13,
        "editorial_board": 13,
        "think_tank_analyst": 13,
        "journalist_columnist": 10,
        "contributor": 8,
    }[author_type]
    if author_bio and author_base < 15:
        author_base += 1
    author_authority_score = _clamp(author_base, 0, 15)

    # 5. BCS Essay & Craft Utility (0-20)
    para_count = len(paragraphs)
    para_pts = 5 if 5 <= para_count <= 22 else (3 if para_count >= 3 else 1)
    tokens = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", body_text)]
    if tokens:
        ttr = len(set(tokens)) / len(tokens)
        vocab_pts = 6 if ttr >= 0.46 else (4 if ttr >= 0.36 else 2)
    else:
        vocab_pts = 3
    theme_pts = min(4, len(themes) * 2)
    balance_pts = min(
        5,
        (1 if reason_hits >= 3 else 0)
        + (2 if policy_hits >= 2 else 0)
        + (2 if len(title) >= 24 else 1),
    )
    essay_craft_score = _clamp(para_pts + vocab_pts + theme_pts + balance_pts, 0, 20)

    total_score = (
        relevance_score
        + analytical_depth_score
        + author_authority_score
        + essay_craft_score
    )
    priority_tier = priority_tier_for_score(total_score)

    analytical_mode = _infer_analytical_mode(
        author_type=author_type,
        data_hits=data_hits,
        cite_hits=cite_hits,
        global_hits=global_title_hits + global_body_hits,
        conceptual_hits=conceptual_hits,
        themes=themes,
        bd_relevance=bd_relevance,
        global_influence=global_influence,
    )
    bcs_papers = _infer_bcs_papers(
        bd_relevance=bd_relevance,
        global_influence=global_influence,
        essay_craft_score=essay_craft_score,
        analytical_mode=analytical_mode,
        themes=themes,
        policy_hits=policy_hits,
        conceptual_hits=conceptual_hits,
    )
    verdict = _build_heuristic_verdict(
        priority_tier=priority_tier,
        bd_relevance=bd_relevance,
        global_influence=global_influence,
        analytical_depth_score=analytical_depth_score,
        author_type=author_type,
        bcs_papers=bcs_papers,
    )

    return EditorialGrade(
        total_score=total_score,
        priority_tier=priority_tier,
        relevance_score=relevance_score,
        bd_relevance=bd_relevance,
        global_influence=global_influence,
        analytical_depth_score=analytical_depth_score,
        author_authority_score=author_authority_score,
        essay_craft_score=essay_craft_score,
        author_type=author_type,
        author_bio=author_bio,
        analytical_mode=analytical_mode,
        bcs_papers=bcs_papers,
        verdict=verdict,
        grading_source="heuristic",
        grading_model=None,
        graded_at=timestamp,
    )


# --- Batched Gemini / Gemma Deep Grading ---

_LLM_SYSTEM_INSTRUCTION = (
    "You are a senior BCS (Bangladesh Civil Service) Written Examination chief examiner "
    "and policy editor.\n"
    "Grade each editorial/opinion article strictly on its value for preparing:\n"
    "- 50-mark Bangla & English Analytical Essays\n"
    "- Bangladesh Affairs (history, constitution, economy, LDC graduation, mega-projects, "
    "climate, governance)\n"
    "- International Affairs (Part A conceptual, Part B empirical geopolitics, "
    "Part C policy briefs)\n\n"
    "Scoring Rubric (strict integer bounds):\n"
    "1. bd_relevance (0-100): Direct relevance to Bangladesh's economy, governance, society, "
    "climate, or foreign policy (80-100 if squarely on BD policy/economy or an international "
    "analysis focusing on BD/South Asia/Bay of Bengal; 0-25 if unrelated).\n"
    "2. global_influence (0-100): Systemic global strategic weight (US-China, Indo-Pacific, "
    "UN/IMF/WTO/COP, global macroeconomics, major geopolitical conflicts). Give LOW marks "
    "(10-40) to parochial domestic politics of distant countries (e.g., local European/Latin "
    "American party disputes with no wider global impact).\n"
    "3. analytical_depth_score (0-30): Empirical data, statistics, institutional/treaty "
    "citations, multi-causal reasoning, counterarguments, and concrete policy recommendations "
    "vs. thin polemics.\n"
    "4. author_authority_score (0-15): Writer credibility inferred from byline, bio snippet, "
    "and institutional voice (diplomats, economists, academics, think-tank fellows, "
    "editorial boards score 12-15; general commentators 7-11).\n"
    "5. essay_craft_score (0-20): Thesis clarity, logical progression, formal register, "
    "high-utility vocabulary, and reusable arguments for a 1000-word BCS essay.\n\n"
    "Also classify:\n"
    "- author_type: one of editorial_board | academic_economist | think_tank_analyst | "
    "diplomat_practitioner | journalist_columnist | contributor\n"
    "- author_bio: concise <= 120 char credential extracted from the text if present, else null\n"
    "- analytical_mode: one of data_policy | geopolitical_brief | institutional_editorial | "
    "conceptual_explainer | critical_opinion\n"
    "- bcs_papers: 1-3 applicable items from "
    "[essay, bd_affairs, ir_conceptual, ir_empirical, ir_policy_brief]\n"
    "- verdict: ONE crisp sentence (<= 160 chars) stating why a BCS candidate should read "
    "this now or skim later.\n\n"
    "Return one item per input article_id with the exact matching article_id."
)

_PLAIN_JSON_GUIDE = (
    "Return ONLY valid raw JSON (no markdown fences) matching this exact structure:\n"
    '{"items": [{"article_id": "...", "bd_relevance": 70, "global_influence": 60, '
    '"analytical_depth_score": 22, "author_authority_score": 12, "essay_craft_score": 15, '
    '"author_type": "academic_economist", "author_bio": null, '
    '"analytical_mode": "data_policy", "bcs_papers": ["essay", "bd_affairs"], '
    '"verdict": "..."}]}'
)


class LLMGradeItem(BaseModel):
    """Structured grade item returned by Gemini/Gemma for one editorial."""

    article_id: str
    bd_relevance: int = Field(ge=0, le=100)
    global_influence: int = Field(ge=0, le=100)
    analytical_depth_score: int = Field(ge=0, le=30)
    author_authority_score: int = Field(ge=0, le=15)
    essay_craft_score: int = Field(ge=0, le=20)
    author_type: str
    author_bio: str | None = None
    analytical_mode: str
    bcs_papers: list[str] = Field(default_factory=list)
    verdict: str = ""


class BatchEditorialGradeResponse(BaseModel):
    """Batch response wrapper from Gemini/Gemma."""

    items: list[LLMGradeItem]


@dataclass
class LLMGradingSummary:
    """Summary telemetry from a batched editorial grading pass."""

    graded_count: int
    skipped_cached: int
    api_calls_made: int
    model_used: str | None


def _build_llm_grade_prompt(batch: Sequence[EditorialArticleDetail]) -> str:
    blocks: list[str] = []
    for art in batch:
        _, fallback_bio = extract_author_profile(
            art.author, art.source_id, art.source_name, art.paragraphs
        )
        body = "\n\n".join(art.paragraphs)
        if len(body) > 2100:
            excerpt = f"{body[:1550]}\n[...]\n{body[-500:]}"
        else:
            excerpt = body
        lines = [
            f"=== ARTICLE {art.id} ===",
            (
                f"Source: {art.source_name} "
                f"(id={art.source_id}, scope={art.scope}, words={art.word_count})"
            ),
            f"Author: {art.author or 'Unknown'} | Bio hint: {fallback_bio or 'None'}",
            f"BCS Themes: {', '.join(art.themes) or 'None'}",
            f"Title: {art.title}",
            f"Excerpt:\n{excerpt}",
        ]
        blocks.append("\n".join(lines))
    return (
        "Grade each editorial below for BCS Written Exam preparation and return JSON.\n\n"
        + "\n\n".join(blocks)
    )


def _is_fast_fail_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in {404, 429, 503, 504}:
        return True
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in (
            "429",
            "resource_exhausted",
            "rate limit",
            "quota",
            "503",
            "unavailable",
            "504",
            "deadline_exceeded",
            "404",
            "not_found",
            "is no longer available",
        )
    )


def _is_unsupported_structured_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = str(exc).lower()
    is_400 = code == 400 or "400" in msg or "invalid_argument" in msg
    return is_400 and any(
        kw in msg
        for kw in (
            "system",
            "developer instruction",
            "response_mime_type",
            "response_schema",
            "json mode",
            "structured",
        )
    )


def _extract_json_text(raw: str) -> str:
    cleaned = _FENCE_RE.sub("", raw.strip()).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _parse_batch_response(response: Any, model: str) -> list[LLMGradeItem]:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, BatchEditorialGradeResponse):
        return parsed.items
    if isinstance(parsed, dict):
        return BatchEditorialGradeResponse.model_validate(parsed).items
    text = getattr(response, "text", None)
    if not text:
        raise ValueError(f"Empty response from model {model}")
    return BatchEditorialGradeResponse.model_validate_json(_extract_json_text(text)).items


def _call_grade_batch_with_retries(
    client: Any,
    model: str,
    batch: Sequence[EditorialArticleDetail],
    retry_delays: tuple[float, ...],
) -> list[LLMGradeItem]:
    prompt = _build_llm_grade_prompt(batch)
    structured_cfg = types.GenerateContentConfig(
        system_instruction=_LLM_SYSTEM_INSTRUCTION,
        temperature=0.2,
        response_mime_type="application/json",
        response_schema=BatchEditorialGradeResponse,
    )

    last_exc: Exception | None = None
    for attempt in range(len(retry_delays) + 1):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=structured_cfg,
            )
            return _parse_batch_response(response, model)
        except Exception as exc:
            last_exc = exc
            if _is_unsupported_structured_error(exc):
                plain_prompt = f"{_LLM_SYSTEM_INSTRUCTION}\n\n{_PLAIN_JSON_GUIDE}\n\n{prompt}"
                plain_cfg = types.GenerateContentConfig(temperature=0.2)
                plain_resp = client.models.generate_content(
                    model=model,
                    contents=plain_prompt,
                    config=plain_cfg,
                )
                return _parse_batch_response(plain_resp, model)

            if _is_fast_fail_error(exc) or attempt >= len(retry_delays):
                raise
            delay = retry_delays[attempt]
            if delay > 0:
                time.sleep(delay)

    assert last_exc is not None
    raise last_exc


def _normalize_llm_item(
    item: LLMGradeItem,
    article: EditorialArticleDetail,
    model: str,
    now_utc: datetime,
) -> EditorialGrade:
    bd_rel = _clamp(item.bd_relevance, 0, 100)
    gl_inf = _clamp(item.global_influence, 0, 100)
    rel = _compute_relevance_score(bd_rel, gl_inf)
    depth = _clamp(item.analytical_depth_score, 0, 30)
    auth_score = _clamp(item.author_authority_score, 0, 15)
    craft = _clamp(item.essay_craft_score, 0, 20)
    total = rel + depth + auth_score + craft

    fallback_author_type, fallback_bio = extract_author_profile(
        article.author, article.source_id, article.source_name, article.paragraphs
    )
    author_type: AuthorType = (
        item.author_type  # type: ignore[assignment]
        if item.author_type in _VALID_AUTHOR_TYPES
        else fallback_author_type
    )
    author_bio = (item.author_bio or "").strip() or fallback_bio
    if author_bio and len(author_bio) > 140:
        author_bio = author_bio[:137].rstrip() + "..."

    analytical_mode: AnalyticalMode = (
        item.analytical_mode  # type: ignore[assignment]
        if item.analytical_mode in _VALID_ANALYTICAL_MODES
        else "critical_opinion"
    )
    raw_papers = [p for p in item.bcs_papers if p in _VALID_BCS_PAPERS]
    bcs_papers: list[BcsPaperFit] = (
        raw_papers[:3]  # type: ignore[assignment]
        if raw_papers
        else _infer_bcs_papers(
            bd_relevance=bd_rel,
            global_influence=gl_inf,
            essay_craft_score=craft,
            analytical_mode=analytical_mode,
            themes=article.themes,
            policy_hits=2,
            conceptual_hits=1,
        )
    )
    verdict = (item.verdict or "").strip()[:180]
    if not verdict:
        verdict = _build_heuristic_verdict(
            priority_tier=priority_tier_for_score(total),
            bd_relevance=bd_rel,
            global_influence=gl_inf,
            analytical_depth_score=depth,
            author_type=author_type,
            bcs_papers=bcs_papers,
        )

    return EditorialGrade(
        total_score=total,
        priority_tier=priority_tier_for_score(total),
        relevance_score=rel,
        bd_relevance=bd_rel,
        global_influence=gl_inf,
        analytical_depth_score=depth,
        author_authority_score=auth_score,
        essay_craft_score=craft,
        author_type=author_type,
        author_bio=author_bio,
        analytical_mode=analytical_mode,
        bcs_papers=bcs_papers,
        verdict=verdict,
        grading_source="llm",
        grading_model=model,
        graded_at=now_utc,
    )


def grade_editorials_with_llm(
    store: EditorialStore,
    *,
    api_key: str | None,
    models: Sequence[str] | None = None,
    timeout_seconds: int = 60,
    batch_size: int = 8,
    max_articles: int = 120,
    force_regrade: bool = False,
    client: Any = None,
    retry_delays: tuple[float, ...] = (1.0,),
    inter_batch_delay_s: float = 0.3,
    now_utc: datetime | None = None,
) -> LLMGradingSummary:
    """Upgrade ungraded (or all, when force_regrade=True) editorials using Gemini/Gemma cascade."""
    ref_utc = now_utc or datetime.now(UTC)
    store.ensure_heuristic_grades()

    if not api_key and client is None:
        return LLMGradingSummary(
            graded_count=0, skipped_cached=0, api_calls_made=0, model_used=None
        )

    candidates = store.list_articles_for_llm_grading(
        limit=max_articles, force_regrade=force_regrade
    )
    if not candidates:
        llm_count, _ = store.get_grading_stats()
        return LLMGradingSummary(
            graded_count=0, skipped_cached=llm_count, api_calls_made=0, model_used=None
        )

    active_client = client
    if active_client is None:
        active_client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=timeout_seconds * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    model_cascade = list(models) if models else list(DEFAULT_ANALYSIS_MODELS)
    cooldowns = store.get_active_model_cooldowns(now_utc=ref_utc)
    remaining = list(candidates)
    total_graded = 0
    total_api_calls = 0
    model_used: str | None = None

    for model in model_cascade:
        if not remaining:
            break
        if model in cooldowns:
            continue

        still_remaining: list[EditorialArticleDetail] = []
        for idx in range(0, len(remaining), batch_size):
            if idx > 0 and inter_batch_delay_s > 0:
                time.sleep(inter_batch_delay_s)

            batch = remaining[idx : idx + batch_size]
            try:
                items = _call_grade_batch_with_retries(
                    active_client, model, batch, retry_delays
                )
                total_api_calls += 1
            except Exception as exc:
                delta, reason = classify_error_cooldown(exc)
                store.set_model_cooldown(model, ref_utc + delta, reason, now_utc=ref_utc)
                still_remaining.extend(remaining[idx:])
                break

            items_by_id = {item.article_id: item for item in items}
            for art in batch:
                item = items_by_id.get(art.id)
                if item is None:
                    still_remaining.append(art)
                    continue
                grade = _normalize_llm_item(item, art, model, ref_utc)
                store.upsert_grade(art.id, grade)
                total_graded += 1
                model_used = model

        remaining = still_remaining

    llm_count, _ = store.get_grading_stats()
    return LLMGradingSummary(
        graded_count=total_graded,
        skipped_cached=max(0, llm_count - total_graded),
        api_calls_made=total_api_calls,
        model_used=model_used,
    )

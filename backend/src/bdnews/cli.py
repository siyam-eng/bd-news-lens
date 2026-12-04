"""Command-line interface for BD News Lens."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from bdnews import __version__
from bdnews.config import DEFAULT_ANALYSIS_MODELS, load_config
from bdnews.editorials.config import load_editorials_config
from bdnews.editorials.fetcher import fetch_all_editorial_sources
from bdnews.editorials.grader import grade_editorials_with_llm
from bdnews.editorials.storage import EditorialStore
from bdnews.ingest.fetcher import ingest_all_sources
from bdnews.pipeline.runner import run_pipeline
from bdnews.server import create_app
from bdnews.storage import NewsStore

app = typer.Typer(
    name="bdnews",
    help="BD News Lens — Bangladesh bilingual multi-perspective news aggregator.",
    no_args_is_help=True,
)
sources_app = typer.Typer(help="Inspect and validate configured Bangladesh news portals.")
editorials_app = typer.Typer(help="Fetch and inspect BCS editorial and opinion sources.")
app.add_typer(sources_app, name="sources")
app.add_typer(editorials_app, name="editorials")

_CONSOLE = Console()


@app.callback()
def main() -> None:
    """BD News Lens command-line interface."""


@app.command()
def version() -> None:
    """Print the installed bdnews version."""
    typer.echo(f"bdnews {__version__}")


@app.command()
def run(
    config: Annotated[Path, typer.Option("--config", help="Path to sources.yaml")] = Path(
        "config/sources.yaml"
    ),
    db: Annotated[Path, typer.Option("--db", help="Path to SQLite database")] = Path(
        "data/news.db"
    ),
    export: Annotated[
        Path, typer.Option("--export", help="Output directory for digest.json")
    ] = Path("web/public/data"),
    no_llm: Annotated[
        bool,
        typer.Option("--no-llm", help="Run without Gemini API calls (TF-IDF + native headlines)"),
    ] = False,
) -> None:
    """Ingest portals, cluster stories, rank importance, analyze framing, and export digest.json."""

    def _on_stage(stage: str, detail: str | None) -> None:
        if stage != "idle":
            msg = f"[cyan][{stage}][/cyan] {detail}" if detail else f"[cyan][{stage}][/cyan]"
            _CONSOLE.print(msg)

    digest = run_pipeline(
        config_path=config,
        db_path=db,
        export_dir=export,
        no_llm=no_llm,
        stage_callback=_on_stage,
    )
    _CONSOLE.print(
        f"[green]Exported[/green] {digest.stats.stories_total} stories "
        f"({digest.stats.blindspots_count} blindspots, "
        f"{digest.stats.sources_synced}/{digest.stats.sources_total} portals synced, "
        f"llm_mode={digest.llm_mode}) -> {export / 'digest.json'}"
    )


@app.command()
def serve(
    config: Annotated[Path, typer.Option("--config", help="Path to sources.yaml")] = Path(
        "config/sources.yaml"
    ),
    db: Annotated[Path, typer.Option("--db", help="Path to SQLite database")] = Path(
        "data/news.db"
    ),
    export: Annotated[
        Path, typer.Option("--export", help="Directory containing digest.json")
    ] = Path("web/public/data"),
    static_dir: Annotated[
        Path, typer.Option("--static-dir", help="Built Svelte frontend directory")
    ] = Path("web/dist"),
    host: Annotated[
        str, typer.Option("--host", help="Bind host (default 127.0.0.1)")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Bind port")] = 8000,
    auto_refresh_minutes: Annotated[
        int,
        typer.Option(
            "--auto-refresh-minutes",
            help="Optional background refresh interval (0 disables)",
        ),
    ] = 0,
    editorials_config: Annotated[
        Path | None,
        typer.Option(
            "--editorials-config",
            help="Path to editorials.yaml (defaults to sibling of --config)",
        ),
    ] = None,
    editorials_db: Annotated[
        Path | None,
        typer.Option(
            "--editorials-db",
            help="Path to editorials SQLite DB (defaults to sibling of --db)",
        ),
    ] = None,
) -> None:
    """Serve the local BD News Lens dashboard with live /api/refresh support."""
    env_file = config.resolve().parent.parent / ".env"
    if env_file.is_file():
        load_dotenv(dotenv_path=env_file, override=False)

    fastapi_app = create_app(
        config_path=config,
        db_path=db,
        export_dir=export,
        static_dir=static_dir,
        auto_refresh_minutes=auto_refresh_minutes or None,
        editorials_config_path=editorials_config,
        editorials_db_path=editorials_db,
    )
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


@sources_app.command("check")
def sources_check(
    config: Annotated[Path, typer.Option("--config", help="Path to sources.yaml")] = Path(
        "config/sources.yaml"
    ),
    db: Annotated[Path, typer.Option("--db", help="SQLite DB for HTTP validators")] = Path(
        "data/news.db"
    ),
) -> None:
    """Dry-check live reachability and article extraction counts for every configured portal."""
    cfg = load_config(config)

    async def _check() -> list[tuple[str, str, str, int, int, str]]:
        with NewsStore(db) as store:
            _, records = await ingest_all_sources(
                cfg, store, run_id="dry-check", polite_delay_s=0.2, persist=False
            )
        rows = []
        by_id = cfg.sources_by_id
        for rec in records:
            src = by_id[rec.source_id]
            rows.append(
                (
                    src.id,
                    src.language,
                    rec.status,
                    rec.articles_found,
                    rec.latency_ms,
                    rec.error_message or "",
                )
            )
        return rows

    rows = asyncio.run(_check())
    table = Table(title="BD News Lens Portal Check")
    table.add_column("Source ID")
    table.add_column("Lang")
    table.add_column("Status")
    table.add_column("Found", justify="right")
    table.add_column("Latency (ms)", justify="right")
    table.add_column("Notes")

    for sid, lang, status, found, latency, note in rows:
        table.add_row(sid, lang, status, str(found), str(latency), note[:70])

    _CONSOLE.print(table)


def _render_editorials_table(
    title: str, cfg_sources: dict[str, object], records: list[object]
) -> None:
    table = Table(title=title)
    table.add_column("Source ID")
    table.add_column("Scope")
    table.add_column("Kind")
    table.add_column("Status")
    table.add_column("Found", justify="right")
    table.add_column("New", justify="right")
    table.add_column("Latency (ms)", justify="right")
    table.add_column("Notes")

    for rec in records:
        src = cfg_sources[rec.source_id]  # type: ignore[attr-defined]
        table.add_row(
            src.id,  # type: ignore[attr-defined]
            src.scope,  # type: ignore[attr-defined]
            src.kind,  # type: ignore[attr-defined]
            rec.status,  # type: ignore[attr-defined]
            str(rec.articles_found),  # type: ignore[attr-defined]
            str(rec.new_articles),  # type: ignore[attr-defined]
            str(rec.latency_ms),  # type: ignore[attr-defined]
            (rec.error_message or "")[:70],  # type: ignore[attr-defined]
        )

    _CONSOLE.print(table)


def _load_env_near(path: Path) -> None:
    resolved = path.resolve()
    for parent in (resolved.parent, resolved.parent.parent):
        candidate = parent / ".env"
        if candidate.is_file():
            load_dotenv(dotenv_path=candidate, override=False)
            return


def _resolve_llm_cascade(
    sources_config: Path | None,
) -> tuple[str | None, list[str], int]:
    import os

    if sources_config is not None and sources_config.is_file():
        app_cfg = load_config(sources_config)
        api_key = None if app_cfg.llm.no_llm else app_cfg.llm.api_key
        return (api_key, list(app_cfg.llm.analysis_models), app_cfg.llm.timeout_seconds)
    raw_key = os.getenv("GEMINI_API_KEY", "").strip() or None
    return (raw_key, list(DEFAULT_ANALYSIS_MODELS), 60)


@editorials_app.command("fetch")
def editorials_fetch(
    config: Annotated[
        Path, typer.Option("--config", help="Path to editorials.yaml")
    ] = Path("config/editorials.yaml"),
    db: Annotated[
        Path, typer.Option("--db", help="Path to editorials SQLite database")
    ] = Path("data/editorials.db"),
    sources_config: Annotated[
        Path | None,
        typer.Option("--sources-config", help="Optional sources.yaml for Gemini model cascade"),
    ] = None,
    no_llm: Annotated[
        bool,
        typer.Option("--no-llm", help="Skip Gemini deep grading (use heuristic grades only)"),
    ] = False,
) -> None:
    """Fetch, extract, tag, grade, and persist full-text editorials into SQLite."""
    _load_env_near(config)
    cfg = load_editorials_config(config)

    async def _run():
        with EditorialStore(db) as store:
            records = await fetch_all_editorial_sources(cfg, store, persist=True)
            if not no_llm:
                sibling_sources = sources_config or (config.parent / "sources.yaml")
                api_key, models, timeout_s = _resolve_llm_cascade(
                    sibling_sources if sibling_sources.is_file() else None
                )
                if api_key:
                    grade_editorials_with_llm(
                        store,
                        api_key=api_key,
                        models=models,
                        timeout_seconds=timeout_s,
                        max_articles=60,
                    )
            return records

    records = asyncio.run(_run())
    _render_editorials_table("BCS Editorial Fetch Summary", cfg.sources_by_id, records)


@editorials_app.command("grade")
def editorials_grade(
    db: Annotated[
        Path, typer.Option("--db", help="Path to editorials SQLite database")
    ] = Path("data/editorials.db"),
    sources_config: Annotated[
        Path | None,
        typer.Option("--sources-config", help="Optional sources.yaml for Gemini model cascade"),
    ] = None,
    no_llm: Annotated[
        bool,
        typer.Option("--no-llm", help="Run offline heuristic grading only"),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Re-grade editorials already graded by Gemini"),
    ] = False,
    max_articles: Annotated[
        int,
        typer.Option("--max-articles", help="Maximum editorials to deep-grade with AI"),
    ] = 120,
) -> None:
    """Grade editorials for BCS priority (0-100), relevance, author voice, and depth."""
    _load_env_near(db)
    with EditorialStore(db) as store:
        backfilled = store.ensure_heuristic_grades()
        summary = None
        if not no_llm:
            effective_sources = sources_config
            if effective_sources is None:
                candidate = db.resolve().parent.parent / "config" / "sources.yaml"
                if candidate.is_file():
                    effective_sources = candidate
            api_key, models, timeout_s = _resolve_llm_cascade(effective_sources)
            if api_key:
                summary = grade_editorials_with_llm(
                    store,
                    api_key=api_key,
                    models=models,
                    timeout_seconds=timeout_s,
                    max_articles=max_articles,
                    force_regrade=force,
                )
            else:
                _CONSOLE.print(
                    "[yellow]GEMINI_API_KEY not found; "
                    "applied offline heuristic grades only.[/yellow]"
                )

        llm_cnt, total_cnt = store.get_grading_stats()
        _, top_articles = store.list_articles(sort="score", limit=200)

    tier_counts = {"must_read": 0, "high_value": 0, "worth_reading": 0, "skim_later": 0}
    for art in top_articles:
        if art.grade is not None:
            tier_counts[art.grade.priority_tier] += 1

    ai_summary_txt = (
        f", newly_graded={summary.graded_count}, model={summary.model_used}, "
        f"calls={summary.api_calls_made}"
        if summary is not None
        else ""
    )
    _CONSOLE.print(
        f"[green]Graded {total_cnt} editorials[/green] "
        f"(backfilled={backfilled}, ai_graded={llm_cnt}/{total_cnt}{ai_summary_txt})"
    )
    _CONSOLE.print(
        f"Tiers -> Must Read: [bold green]{tier_counts['must_read']}[/bold green] | "
        f"High Value: [cyan]{tier_counts['high_value']}[/cyan] | "
        f"Worth Reading: [yellow]{tier_counts['worth_reading']}[/yellow] | "
        f"Skim Later: [dim]{tier_counts['skim_later']}[/dim]"
    )

    top_table = Table(title="Top 5 BCS-Ranked Editorials")
    top_table.add_column("Score", justify="right")
    top_table.add_column("Tier")
    top_table.add_column("BD/Glob", justify="center")
    top_table.add_column("Source")
    top_table.add_column("Author Type")
    top_table.add_column("Title")
    for art in top_articles[:5]:
        g = art.grade
        if g is None:
            continue
        top_table.add_row(
            f"{g.total_score}/100",
            g.priority_tier,
            f"{g.bd_relevance}/{g.global_influence}",
            art.source_name,
            g.author_type,
            art.title[:60],
        )
    _CONSOLE.print(top_table)


@editorials_app.command("check")
def editorials_check(
    config: Annotated[
        Path, typer.Option("--config", help="Path to editorials.yaml")
    ] = Path("config/editorials.yaml"),
    db: Annotated[
        Path, typer.Option("--db", help="Optional SQLite DB path (unused in dry-check)")
    ] = Path("data/editorials.db"),
) -> None:
    """Dry-check live reachability and article extraction counts for editorial sources."""
    _ = db
    cfg = load_editorials_config(config)

    async def _check():
        return await fetch_all_editorial_sources(
            cfg, None, run_id="dry-check", polite_delay_s=0.2, persist=False
        )

    records = asyncio.run(_check())
    _render_editorials_table("BCS Editorial Source Check", cfg.sources_by_id, records)


if __name__ == "__main__":
    app()

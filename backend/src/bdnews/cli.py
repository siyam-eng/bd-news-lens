"""Command-line interface for BD News Lens."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from bdnews import __version__
from bdnews.config import load_config
from bdnews.db import (
    import_sqlite_to_postgres,
    load_project_env,
    resolve_database_urls,
    verify_postgres_schema,
)
from bdnews.editorials.config import load_editorials_config
from bdnews.editorials.fetcher import fetch_all_editorial_sources
from bdnews.editorials.grader import grade_editorials_with_llm
from bdnews.editorials.storage import EDITORIAL_TABLE_SPECS, EditorialStore
from bdnews.ingest.fetcher import ingest_all_sources
from bdnews.pipeline.genai_client import (
    CompositeCooldownStore,
    CooldownStore,
    LazySqliteCooldownStore,
    resolve_llm_settings,
)
from bdnews.pipeline.runner import run_pipeline
from bdnews.server import create_app
from bdnews.storage import NEWS_TABLE_SPECS, NewsStore

app = typer.Typer(
    name="bdnews",
    help="BD News Lens — Bangladesh bilingual multi-perspective news aggregator.",
    no_args_is_help=True,
)
sources_app = typer.Typer(help="Inspect and validate configured Bangladesh news portals.")
editorials_app = typer.Typer(help="Fetch and inspect BCS editorial and opinion sources.")
db_app = typer.Typer(help="Manage Neon Postgres schema migrations and SQLite data imports.")
app.add_typer(sources_app, name="sources")
app.add_typer(editorials_app, name="editorials")
app.add_typer(db_app, name="db")

_CONSOLE = Console()


def _resolve_cli_db_urls(use_sqlite: bool) -> tuple[str | None, str | None]:
    if use_sqlite:
        return (None, None)
    return resolve_database_urls()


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
    use_sqlite: Annotated[
        bool,
        typer.Option("--sqlite", help="Force local SQLite even when DATABASE_URL is set"),
    ] = False,
) -> None:
    """Ingest portals, cluster stories, rank importance, analyze framing, and export digest.json."""
    load_project_env(config)
    database_url, unpooled_url = _resolve_cli_db_urls(use_sqlite)

    def _on_stage(stage: str, detail: str | None) -> None:
        if stage != "idle":
            msg = f"[cyan][{stage}][/cyan] {detail}" if detail else f"[cyan][{stage}][/cyan]"
            _CONSOLE.print(msg)

    sibling_editorials_db = db.parent / "editorials.db"
    digest = run_pipeline(
        config_path=config,
        db_path=db,
        export_dir=export,
        no_llm=no_llm,
        stage_callback=_on_stage,
        editorials_db_path=(
            sibling_editorials_db
            if database_url is None and sibling_editorials_db.is_file()
            else None
        ),
        database_url=database_url,
        unpooled_url=unpooled_url,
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
    use_sqlite: Annotated[
        bool,
        typer.Option("--sqlite", help="Force local SQLite even when DATABASE_URL is set"),
    ] = False,
) -> None:
    """Serve the local BD News Lens dashboard with live /api/refresh support."""
    load_project_env(config)
    database_url, unpooled_url = _resolve_cli_db_urls(use_sqlite)
    if database_url:
        _CONSOLE.print("[cyan]Database backend:[/cyan] Neon Postgres (pooled)")
    else:
        _CONSOLE.print(f"[cyan]Database backend:[/cyan] SQLite ({db})")

    fastapi_app = create_app(
        config_path=config,
        db_path=db,
        export_dir=export,
        static_dir=static_dir,
        auto_refresh_minutes=auto_refresh_minutes or None,
        editorials_config_path=editorials_config,
        editorials_db_path=editorials_db,
        database_url=database_url,
        unpooled_url=unpooled_url,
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
    use_sqlite: Annotated[
        bool,
        typer.Option("--sqlite", help="Force local SQLite even when DATABASE_URL is set"),
    ] = False,
) -> None:
    """Dry-check live reachability and article extraction counts for every configured portal."""
    load_project_env(config)
    database_url, unpooled_url = _resolve_cli_db_urls(use_sqlite)
    cfg = load_config(config)

    async def _check() -> list[tuple[str, str, str, int, int, str]]:
        with NewsStore(db, database_url=database_url, unpooled_url=unpooled_url) as store:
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


def _cli_editorial_cooldown_store(store: EditorialStore, db_path: Path) -> CooldownStore:
    if store.backend != "sqlite":
        return store
    sibling_news = db_path.parent / "news.db"
    if sibling_news != db_path and sibling_news.is_file():
        return CompositeCooldownStore(
            [store, LazySqliteCooldownStore(sibling_news, create_on_write=False)]
        )
    return store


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
    use_sqlite: Annotated[
        bool,
        typer.Option("--sqlite", help="Force local SQLite even when DATABASE_URL is set"),
    ] = False,
) -> None:
    """Fetch, extract, tag, grade, and persist full-text editorials into the database."""
    load_project_env(config)
    database_url, unpooled_url = _resolve_cli_db_urls(use_sqlite)
    cfg = load_editorials_config(config)

    async def _run():
        with EditorialStore(
            db, database_url=database_url, unpooled_url=unpooled_url
        ) as store:
            records = await fetch_all_editorial_sources(cfg, store, persist=True)
            if not no_llm:
                sibling_sources = sources_config or (config.parent / "sources.yaml")
                api_key, models, timeout_s = resolve_llm_settings(
                    sibling_sources if sibling_sources.is_file() else None
                )
                if api_key:
                    grade_editorials_with_llm(
                        store,
                        api_key=api_key,
                        models=models,
                        timeout_seconds=timeout_s,
                        max_articles=60,
                        cooldown_store=_cli_editorial_cooldown_store(store, db),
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
    use_sqlite: Annotated[
        bool,
        typer.Option("--sqlite", help="Force local SQLite even when DATABASE_URL is set"),
    ] = False,
) -> None:
    """Grade editorials for BCS priority (0-100), relevance, author voice, and depth."""
    load_project_env(db)
    database_url, unpooled_url = _resolve_cli_db_urls(use_sqlite)
    with EditorialStore(
        db, database_url=database_url, unpooled_url=unpooled_url
    ) as store:
        backfilled = store.ensure_heuristic_grades()
        summary = None
        if not no_llm:
            effective_sources = sources_config
            if effective_sources is None:
                candidate = db.resolve().parent.parent / "config" / "sources.yaml"
                if candidate.is_file():
                    effective_sources = candidate
            api_key, models, timeout_s = resolve_llm_settings(effective_sources)
            if api_key:
                summary = grade_editorials_with_llm(
                    store,
                    api_key=api_key,
                    models=models,
                    timeout_seconds=timeout_s,
                    max_articles=max_articles,
                    force_regrade=force,
                    cooldown_store=_cli_editorial_cooldown_store(store, db),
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


def _require_postgres_urls() -> tuple[str, str]:
    database_url, unpooled_url = resolve_database_urls()
    if not database_url or not unpooled_url:
        _CONSOLE.print(
            "[red]DATABASE_URL / DATABASE_URL_UNPOOLED is not set in environment or .env.[/red]"
        )
        raise typer.Exit(code=1)
    return (database_url, unpooled_url)


@db_app.command("migrate")
def db_migrate(
    if_configured: Annotated[
        bool,
        typer.Option(
            "--if-configured",
            help="Exit 0 without error when DATABASE_URL is not set",
        ),
    ] = False,
) -> None:
    """Initialize all Neon Postgres tables & indexes over the direct connection."""
    load_project_env()
    if if_configured:
        database_url, unpooled_url = resolve_database_urls()
        if not database_url or not unpooled_url:
            _CONSOLE.print(
                "[dim]DATABASE_URL is not set; skipping Postgres migration "
                "(SQLite fallback active).[/dim]"
            )
            return
    else:
        database_url, unpooled_url = _require_postgres_urls()

    with (
        NewsStore(database_url=database_url, unpooled_url=unpooled_url) as news_store,
        EditorialStore(database_url=database_url, unpooled_url=unpooled_url) as ed_store,
    ):
        news_ok = news_store.ping()
        ed_ok = ed_store.ping()
        if not (news_ok and ed_ok):
            _CONSOLE.print("[red]Postgres health check failed after schema initialization.[/red]")
            raise typer.Exit(code=1)

    table = Table(title="Neon Postgres Schema & Row Counts")
    table.add_column("Table")
    table.add_column("Rows", justify="right")

    for name, cnt in verify_postgres_schema(
        unpooled_url,
        (*NEWS_TABLE_SPECS, *EDITORIAL_TABLE_SPECS),
    ):
        table.add_row(name, str(cnt))

    _CONSOLE.print("[green]Neon Postgres schema verified (pooled + direct healthy).[/green]")
    _CONSOLE.print(table)


@db_app.command("import-sqlite")
def db_import_sqlite(
    news_db: Annotated[Path, typer.Option("--news-db", help="Source SQLite news DB")] = Path(
        "data/news.db"
    ),
    editorials_db: Annotated[
        Path, typer.Option("--editorials-db", help="Source SQLite editorials DB")
    ] = Path("data/editorials.db"),
) -> None:
    """Idempotently copy existing local SQLite news & editorial data into Neon Postgres."""
    load_project_env(news_db)
    database_url, unpooled_url = _require_postgres_urls()

    with (
        NewsStore(database_url=database_url, unpooled_url=unpooled_url),
        EditorialStore(database_url=database_url, unpooled_url=unpooled_url),
    ):
        pass

    results = import_sqlite_to_postgres(
        unpooled_url,
        [(news_db, NEWS_TABLE_SPECS), (editorials_db, EDITORIAL_TABLE_SPECS)],
    )

    table = Table(title="SQLite -> Neon Postgres Import Summary")
    table.add_column("Table")
    table.add_column("Inserted", justify="right")
    table.add_column("Total in Postgres", justify="right")
    for table_name, ins, total in results:
        table.add_row(table_name, str(ins), str(total))
    _CONSOLE.print(table)


@db_app.command("claim-legacy")
def db_claim_legacy(
    email: Annotated[
        str,
        typer.Option(
            "--email",
            help="Account email to receive unclaimed legacy annotations and study state",
        ),
    ],
    editorials_db: Annotated[
        Path,
        typer.Option(
            "--editorials-db",
            help="SQLite editorials DB path (when DATABASE_URL is unset)",
        ),
    ] = Path("data/editorials.db"),
) -> None:
    """Assign any unclaimed pre-multi-user legacy study state & annotations to an existing user."""
    load_project_env(editorials_db)
    database_url, unpooled_url = resolve_database_urls()
    with EditorialStore(
        editorials_db, database_url=database_url, unpooled_url=unpooled_url
    ) as store:
        profile = store.get_user_by_email(email)
        if profile is None:
            _CONSOLE.print(
                f"[red]No user profile found for email {email!r}. "
                "Sign in at least once first so the profile exists.[/red]"
            )
            raise typer.Exit(code=1)
        counts = store.claim_legacy_data(profile.user_id)
    _CONSOLE.print(
        f"[green]Claimed legacy data for {profile.email}: "
        f"{counts['annotations']} annotations, {counts['study_states']} study states.[/green]"
    )


if __name__ == "__main__":
    app()

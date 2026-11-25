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
from bdnews.config import load_config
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
app.add_typer(sources_app, name="sources")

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


if __name__ == "__main__":
    app()

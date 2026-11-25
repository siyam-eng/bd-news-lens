"""Command-line interface for BD News Lens."""

from __future__ import annotations

import typer

from bdnews import __version__

app = typer.Typer(
    name="bdnews",
    help="BD News Lens — Bangladesh bilingual multi-perspective news aggregator.",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """BD News Lens command-line interface."""


@app.command()
def version() -> None:
    """Print the installed bdnews version."""
    typer.echo(f"bdnews {__version__}")


if __name__ == "__main__":
    app()

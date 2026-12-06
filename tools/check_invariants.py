"""Deterministic repository invariant checks for CI and local verification."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _strip_comments_and_blanks(text: str) -> list[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def check_no_svelte_raw_html(errors: list[str]) -> None:
    web_src = ROOT / "web" / "src"
    for ext in ("*.svelte", "*.ts", "*.js"):
        for path in sorted(web_src.rglob(ext)):
            content = path.read_text(encoding="utf-8")
            for idx, line in enumerate(content.splitlines(), start=1):
                if "{@html" in line:
                    rel = path.relative_to(ROOT)
                    errors.append(f"Forbidden Svelte {{@html}} found in {rel}:{idx}")


def check_requirements_sync(errors: list[str]) -> None:
    req_path = ROOT / "requirements.txt"
    if not req_path.is_file():
        errors.append("Missing root requirements.txt")
        return

    actual_raw = req_path.read_text(encoding="utf-8")
    actual_lines = _strip_comments_and_blanks(actual_raw)

    if any(line == "-e ./backend" or line.startswith("-e ./backend ") for line in actual_lines):
        errors.append("requirements.txt must use non-editable './backend', not '-e ./backend'")
    if "./backend" not in actual_lines:
        errors.append("requirements.txt must end with non-editable './backend'")

    proc = subprocess.run(
        [
            "uv",
            "--directory",
            str(ROOT / "backend"),
            "export",
            "--frozen",
            "--no-dev",
            "--no-hashes",
            "--no-emit-project",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        errors.append(f"uv export failed ({proc.returncode}): {proc.stderr.strip()}")
        return

    expected_lines = _strip_comments_and_blanks(proc.stdout) + ["./backend"]
    if actual_lines != expected_lines:
        errors.append(
            "requirements.txt is out of sync with backend/uv.lock; "
            "re-export with `uv --directory backend export --frozen --no-dev "
            "--no-hashes --no-emit-project --output-file ../requirements.txt` "
            "and append `./backend`"
        )


def check_slugignore_safety(errors: list[str]) -> None:
    slugignore = ROOT / ".slugignore"
    if not slugignore.is_file():
        return
    lines = _strip_comments_and_blanks(slugignore.read_text(encoding="utf-8"))
    for line in lines:
        normalized = line.strip("/")
        if normalized in {"web/src", "backend/src", "web", "backend"}:
            errors.append(f".slugignore must not exclude build-required path '{line}'")


def check_procfile_single_worker(errors: list[str]) -> None:
    procfile = ROOT / "Procfile"
    if not procfile.is_file():
        errors.append("Missing Procfile")
        return
    for line in procfile.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("web:"):
            if "--workers 1" not in stripped:
                errors.append("Procfile 'web:' process must explicitly include '--workers 1'")
            return
    errors.append("Procfile is missing a 'web:' process line")


def main() -> int:
    errors: list[str] = []
    check_no_svelte_raw_html(errors)
    check_requirements_sync(errors)
    check_slugignore_safety(errors)
    check_procfile_single_worker(errors)

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    print("All repository invariants passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Generate release notes from git history between two tags.

    python scripts/release_notes.py v0.6.0 v0.7.0
    python scripts/release_notes.py v0.6.0 HEAD --output notes.md

Reads `git log --oneline <from>..<to>` and groups the subjects by Conventional
Commit type. Git is only ever read: no commit, tag, push or checkout is run.

Anything that does not parse as a Conventional Commit is kept under "Other
changes" rather than dropped, so a release note is never quietly incomplete.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# <type>(<optional scope>)<optional !>: <subject>
_CONVENTIONAL = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?:\s*(?P<subject>.+)$"
)
_LOG_LINE = re.compile(r"^(?P<sha>[0-9a-f]{7,40})\s+(?P<message>.*)$")

SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Features", ("feat",)),
    ("Fixes", ("fix",)),
    ("Performance", ("perf",)),
    ("Refactoring", ("refactor",)),
    ("Documentation", ("docs",)),
    ("Tests", ("test", "tests")),
    ("Build and CI", ("build", "ci", "chore", "style", "revert")),
)


@dataclass(frozen=True)
class Commit:
    sha: str
    type: str
    scope: str
    breaking: bool
    subject: str

    def bullet(self) -> str:
        prefix = f"**{self.scope}:** " if self.scope else ""
        suffix = f" ({self.sha})" if self.sha else ""
        return f"- {prefix}{self.subject}{suffix}"


def parse_log(lines: list[str]) -> list[Commit]:
    """Turn `git log --oneline` output into commits. Pure; no git involved."""
    commits: list[Commit] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        matched = _LOG_LINE.match(line)
        if matched is None:
            commits.append(Commit(sha="", type="", scope="", breaking=False,
                                  subject=line))
            continue
        sha = matched.group("sha")
        message = matched.group("message").strip()
        conventional = _CONVENTIONAL.match(message)
        if conventional is None:
            commits.append(Commit(sha=sha, type="", scope="", breaking=False,
                                  subject=message))
            continue
        commits.append(Commit(
            sha=sha,
            type=conventional.group("type"),
            scope=conventional.group("scope") or "",
            breaking=conventional.group("bang") == "!",
            subject=conventional.group("subject").strip(),
        ))
    return commits


def group_commits(commits: list[Commit]) -> list[tuple[str, list[Commit]]]:
    """Group into rendered sections, in a fixed order, skipping empty ones."""
    known: set[str] = {t for _, types in SECTIONS for t in types}
    grouped: list[tuple[str, list[Commit]]] = []

    breaking = [c for c in commits if c.breaking]
    if breaking:
        grouped.append(("Breaking changes", breaking))

    for heading, types in SECTIONS:
        members = [c for c in commits if c.type in types and not c.breaking]
        if members:
            grouped.append((heading, members))

    other = [c for c in commits if c.type not in known and not c.breaking]
    if other:
        grouped.append(("Other changes", other))
    return grouped


def render(from_ref: str, to_ref: str, commits: list[Commit]) -> str:
    """Render the markdown release note."""
    lines = [f"# {to_ref}", "", f"{len(commits)} commits since {from_ref}.", ""]
    grouped = group_commits(commits)
    if not grouped:
        lines.append("No commits in this range.")
        return "\n".join(lines) + "\n"

    for heading, members in grouped:
        lines.append(f"## {heading}")
        lines.append("")
        if heading == "Breaking changes":
            lines.append(
                "A dedup key change belongs here even when no symbol moved: "
                "customers' stored keys stop matching and the next call "
                "re-executes the action. See docs/api-freeze.md."
            )
            lines.append("")
        lines.extend(c.bullet() for c in members)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def read_git_log(from_ref: str, to_ref: str, repo: Path) -> list[str]:
    """Run the one read-only git command this script needs."""
    command = ["git", "log", "--oneline", "--no-decorate", f"{from_ref}..{to_ref}"]
    # encoding is explicit: text=True decodes with the locale encoding, which
    # mangles a non-ASCII commit subject on a cp1252 console.
    completed = subprocess.run(
        command, cwd=str(repo), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip()
        raise SystemExit(
            f"git log failed for {from_ref}..{to_ref} in {repo}: "
            f"{message or 'no output'}"
        )
    return completed.stdout.splitlines()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="release_notes",
        description="Group commits between two refs by Conventional Commit type.",
    )
    parser.add_argument("from_ref", help="older tag or ref, exclusive")
    parser.add_argument("to_ref", nargs="?", default="HEAD",
                        help="newer tag or ref, inclusive (default: HEAD)")
    parser.add_argument("--repo", default=".", help="repository directory")
    parser.add_argument("--log-file",
                        help="read 'git log --oneline' output from this file "
                             "instead of running git")
    parser.add_argument("--output", help="write to this file instead of stdout")
    args = parser.parse_args(argv)

    if args.log_file:
        lines = Path(args.log_file).read_text(encoding="utf-8").splitlines()
    else:
        lines = read_git_log(args.from_ref, args.to_ref, Path(args.repo))

    text = render(args.from_ref, args.to_ref, parse_log(lines))

    if args.output:
        Path(args.output).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {args.output}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

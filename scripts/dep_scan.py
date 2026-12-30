"""Check installed packages against the OSV API. Stdlib only.

    python scripts/dep_scan.py                  # AgentGuard's own closure (default)
    python scripts/dep_scan.py --scope all      # closure + the rest of the environment
    python scripts/dep_scan.py --details --json

**Two populations, reported separately.** AgentGuard's core declares no runtime
dependencies, so a scan of every installed distribution says nothing about
AgentGuard — on a normal machine it flags `pip`, `setuptools` and whatever else
happens to be in the interpreter. Printing that total as one number reads as
"AgentGuard is vulnerable" when the core's own answer is zero. So the report
always separates:

  * **AgentGuard closure** — what `pyproject.toml` declares (core `dependencies`
    plus the extras that are actually installed), followed transitively through
    installed metadata. This is what the exit code tracks by default.
  * **Rest of the environment** — everything else the interpreter can see.
    Labelled as the environment, never as AgentGuard.

Exit codes are three, not two, because "no advisories" and "could not ask" are
different facts and conflating them is how a broken scanner reports a clean bill
of health:

    0  CLEAN        — every package in scope was checked and none matched
    1  ADVISORIES   — at least one package in scope matched
    2  UNKNOWN      — the check could not be completed; nothing is asserted

Any transport error, non-200, unparseable body, result/query count mismatch, or
unfollowed page token is UNKNOWN. This tool never prints "no vulnerabilities"
unless it actually received an answer for every query it sent.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_VULN_URL = "https://api.osv.dev/v1/vulns/"
ECOSYSTEM = "PyPI"
BATCH_SIZE = 100

CLEAN = 0
ADVISORIES = 1
UNKNOWN = 2

_NORMALIZE = re.compile(r"[-_.]+")

# "psycopg[binary]>=3.1", "redis >=5.0", "PyYAML>=6.0 ; extra == \'policy\'" -> name.
_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

REPO_ROOT = Path(__file__).resolve().parent.parent


def normalize(name: str) -> str:
    return _NORMALIZE.sub("-", name).lower()


def requirement_name(requirement: str) -> str:
    match = _REQ_NAME.match(requirement)
    return normalize(match.group(1)) if match else ""


class CouldNotCheck(Exception):
    """The scan did not complete. Callers must report UNKNOWN, never CLEAN."""


@dataclass(frozen=True)
class Package:
    name: str
    version: str


@dataclass
class Finding:
    package: Package
    advisory_ids: list[str] = field(default_factory=list)
    summaries: dict[str, str] = field(default_factory=dict)
    severities: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Declared:
    """What pyproject.toml says AgentGuard needs, before asking what is installed."""

    core: tuple[str, ...]
    extras: dict[str, tuple[str, ...]]


def read_declared(pyproject: Path | None = None) -> Declared:
    """Read `dependencies` and `optional-dependencies`. Never hardcodes the extras."""
    try:
        import tomllib
    except ImportError as exc:
        # tomllib is 3.11+; AgentGuard supports 3.10. Without it the closure is
        # unknowable, and unknowable is not empty.
        raise CouldNotCheck(
            "reading pyproject.toml needs tomllib (Python 3.11+); on 3.10 the "
            "declared dependency closure cannot be determined"
        ) from exc
    path = pyproject or (REPO_ROOT / "pyproject.toml")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CouldNotCheck(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise CouldNotCheck(f"{path} is not valid TOML: {exc}") from exc
    project = data.get("project")
    if not isinstance(project, dict):
        raise CouldNotCheck(f"{path} has no [project] table")
    core = tuple(
        requirement_name(r) for r in project.get("dependencies", []) if requirement_name(r)
    )
    raw_extras = project.get("optional-dependencies", {})
    if not isinstance(raw_extras, dict):
        raise CouldNotCheck(f"{path} has a malformed [project.optional-dependencies]")
    extras = {
        str(name): tuple(requirement_name(r) for r in reqs if requirement_name(r))
        for name, reqs in raw_extras.items()
    }
    return Declared(core=core, extras=extras)


def _direct_requirements(name: str) -> list[str]:
    """Requirements of an installed dist, excluding ones gated behind an extra."""
    try:
        requires = metadata.requires(name) or []
    except metadata.PackageNotFoundError:
        return []
    out: list[str] = []
    for raw in requires:
        if "extra ==" in raw:
            continue
        resolved = requirement_name(raw)
        if resolved:
            out.append(resolved)
    return out


def resolve_closure(roots: Sequence[str], installed: Sequence[Package]) -> frozenset[str]:
    """Transitive closure of `roots` through installed metadata. Absent roots drop out."""
    present = {p.name for p in installed}
    seen: set[str] = set()
    queue = [normalize(r) for r in roots]
    while queue:
        name = queue.pop()
        if name in seen or name not in present:
            continue
        seen.add(name)
        queue.extend(_direct_requirements(name))
    return frozenset(seen)


@dataclass(frozen=True)
class Scope:
    """Which installed packages belong to AgentGuard and which merely share the interpreter."""

    closure: frozenset[str]
    extras_installed: tuple[str, ...]
    extras_absent: tuple[str, ...]
    extras_tooling: tuple[str, ...]
    core_declares_nothing: bool


def agentguard_scope(
    installed: Sequence[Package],
    declared: Declared,
    *,
    tooling_extras: Sequence[str] = ("dev",),
) -> Scope:
    """Closure of core plus installed runtime extras. Tooling extras are held out.

    `dev` pulls in pytest, ruff and mypy, which ship with nobody's deployment. Which
    extras count as tooling is a caller's choice (--dev-extra), not a fact readable
    from pyproject.toml, so it is named rather than inferred.
    """
    present = {p.name for p in installed}
    held_out = {normalize(e) for e in tooling_extras}
    roots = list(declared.core)
    installed_extras: list[str] = []
    absent_extras: list[str] = []
    tooling: list[str] = []
    for extra, requirements in sorted(declared.extras.items()):
        if not requirements:
            continue
        if normalize(extra) in held_out:
            tooling.append(extra)
            continue
        if all(r in present for r in requirements):
            installed_extras.append(extra)
            roots.extend(requirements)
        else:
            absent_extras.append(extra)
    return Scope(
        closure=resolve_closure(roots, installed),
        extras_installed=tuple(installed_extras),
        extras_absent=tuple(absent_extras),
        extras_tooling=tuple(tooling),
        core_declares_nothing=not declared.core,
    )


def installed_packages() -> list[Package]:
    seen: dict[tuple[str, str], Package] = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name") or ""
        version = dist.version or ""
        if not name or not version:
            continue
        pkg = Package(normalize(name), version)
        seen[(pkg.name, pkg.version)] = pkg
    return sorted(seen.values(), key=lambda p: (p.name, p.version))


def _post_json(url: str, payload: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 0)
            if status != 200:
                raise CouldNotCheck(f"OSV returned HTTP {status} for {url}")
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise CouldNotCheck(f"OSV returned HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise CouldNotCheck(f"OSV unreachable at {url}: {exc.reason}") from exc
    except (OSError, TimeoutError) as exc:
        raise CouldNotCheck(f"OSV request failed: {exc!r}") from exc
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise CouldNotCheck(f"OSV returned a body that is not JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise CouldNotCheck("OSV returned a body that is not a JSON object")
    return parsed


def _get_json(url: str, *, timeout: float) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            if getattr(response, "status", 0) != 200:
                raise CouldNotCheck(f"OSV returned HTTP {response.status} for {url}")
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise CouldNotCheck(f"OSV returned HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise CouldNotCheck(f"OSV unreachable at {url}: {exc.reason}") from exc
    except (OSError, TimeoutError) as exc:
        raise CouldNotCheck(f"OSV request failed: {exc!r}") from exc
    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise CouldNotCheck(f"OSV returned a body that is not JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise CouldNotCheck("OSV returned a body that is not a JSON object")
    return parsed


def _chunks(items: Sequence[Package], size: int) -> Iterator[Sequence[Package]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _ids_from_result(result: Any) -> list[str]:
    if not isinstance(result, dict):
        raise CouldNotCheck("OSV batch result entry is not an object")
    if result.get("next_page_token"):
        # Paging means OSV truncated the vuln list for this package. Reporting
        # the first page as the whole answer would understate the finding.
        raise CouldNotCheck(
            "OSV returned a next_page_token; this scanner does not page, "
            "so the advisory list would be incomplete"
        )
    vulns = result.get("vulns", [])
    if vulns in (None, []):
        return []
    if not isinstance(vulns, list):
        raise CouldNotCheck("OSV batch result `vulns` is not a list")
    ids: list[str] = []
    for vuln in vulns:
        if not isinstance(vuln, dict) or not vuln.get("id"):
            raise CouldNotCheck("OSV advisory entry carries no id")
        ids.append(str(vuln["id"]))
    return ids


def query_osv(
    packages: Sequence[Package], *, timeout: float = 30.0, url: str = OSV_BATCH_URL
) -> dict[Package, list[str]]:
    """Raises CouldNotCheck unless every package came back with an answer."""
    answers: dict[Package, list[str]] = {}
    for batch in _chunks(packages, BATCH_SIZE):
        payload = {
            "queries": [
                {"package": {"name": p.name, "ecosystem": ECOSYSTEM}, "version": p.version}
                for p in batch
            ]
        }
        body = _post_json(url, payload, timeout=timeout)
        results = body.get("results")
        if not isinstance(results, list):
            raise CouldNotCheck("OSV response carries no `results` array")
        if len(results) != len(batch):
            raise CouldNotCheck(
                f"OSV answered {len(results)} of {len(batch)} queries; "
                "an unanswered package is not a clean package"
            )
        for pkg, result in zip(batch, results):
            answers[pkg] = _ids_from_result(result)
    if len(answers) != len(packages):
        raise CouldNotCheck("OSV did not answer every package")
    return answers


def _severity_of(detail: dict[str, Any]) -> str:
    for entry in detail.get("severity", []) or []:
        if isinstance(entry, dict) and entry.get("score"):
            return f"{entry.get('type', '?')} {entry['score']}"
    affected = detail.get("database_specific", {})
    if isinstance(affected, dict) and affected.get("severity"):
        return str(affected["severity"])
    return ""


def enrich(findings: list[Finding], *, timeout: float = 30.0) -> None:
    """Fetch per-advisory detail. A failure here is still CouldNotCheck."""
    cache: dict[str, dict[str, Any]] = {}
    for finding in findings:
        for advisory_id in finding.advisory_ids:
            if advisory_id not in cache:
                cache[advisory_id] = _get_json(OSV_VULN_URL + advisory_id, timeout=timeout)
            detail = cache[advisory_id]
            summary = str(detail.get("summary", "") or detail.get("details", "") or "").strip()
            finding.summaries[advisory_id] = summary.splitlines()[0][:200] if summary else ""
            finding.severities[advisory_id] = _severity_of(detail)


def _plural(count: int, singular: str = "package", plural: str = "") -> str:
    return f"{count} {singular}" if count == 1 else f"{count} {plural or singular + 's'}"


def _print_findings(findings: list[Finding], *, indent: str, out: Any) -> None:
    for finding in sorted(findings, key=lambda f: f.package.name):
        print(f"{indent}{finding.package.name} {finding.package.version}", file=out)
        for advisory_id in finding.advisory_ids:
            severity = finding.severities.get(advisory_id, "")
            summary = finding.summaries.get(advisory_id, "")
            tail = " ".join(part for part in (severity, summary) if part)
            print(f"{indent}  - {advisory_id}{(': ' + tail) if tail else ''}", file=out)


def _report_text(
    own: list[Finding],
    other: list[Finding],
    *,
    scope: Scope,
    own_checked: int,
    other_checked: int,
    selected: str,
    out: Any,
) -> None:
    own_advisories = sum(len(f.advisory_ids) for f in own)
    if scope.core_declares_nothing and own_checked == 0:
        headline = (
            "AgentGuard: CLEAN - the core declares no runtime dependencies and no "
            "installed extra pulls any in, so its dependency closure is empty"
        )
    elif own:
        headline = (
            f"AgentGuard: ADVISORIES - {len(own)} of {_plural(own_checked)} in its "
            f"dependency closure matched "
            f"{_plural(own_advisories, 'OSV advisory', 'OSV advisories')}"
        )
    else:
        headline = (
            f"AgentGuard: CLEAN - checked {_plural(own_checked)} in its dependency "
            "closure; none matched"
        )
    print(headline, file=out)
    if scope.core_declares_nothing:
        print("  core `dependencies` in pyproject.toml: none", file=out)
    print(
        "  extras installed and in scope: "
        + (", ".join(scope.extras_installed) or "none"),
        file=out,
    )
    if scope.extras_absent:
        print(
            "  extras declared but not installed (NOT checked, not a clean result "
            "for them): " + ", ".join(scope.extras_absent),
            file=out,
        )
    if scope.extras_tooling:
        print(
            "  extras held out as build/test tooling, not runtime: "
            + ", ".join(scope.extras_tooling),
            file=out,
        )
    if own:
        print(file=out)
        _print_findings(own, indent="  ", out=out)

    if selected == "all":
        other_advisories = sum(len(f.advisory_ids) for f in other)
        print(file=out)
        if other:
            print(
                f"Rest of the environment (NOT AgentGuard): {len(other)} of "
                f"{_plural(other_checked)} matched "
                f"{_plural(other_advisories, 'OSV advisory', 'OSV advisories')}",
                file=out,
            )
            print(
                "  These share the interpreter. AgentGuard does not require them "
                "and they say nothing about it.",
                file=out,
            )
            print(file=out)
            _print_findings(other, indent="  ", out=out)
        else:
            print(
                f"Rest of the environment (NOT AgentGuard): checked "
                f"{_plural(other_checked)}; none matched",
                file=out,
            )

    if own or (selected == "all" and other):
        print(
            "\n  Advisory ids above come verbatim from api.osv.dev. "
            "Look each one up before acting on it.",
            file=out,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check installed packages against OSV")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--url", default=OSV_BATCH_URL, help="Override the OSV batch endpoint")
    parser.add_argument("--details", action="store_true", help="Fetch summary and severity")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--pyproject", help="Path to pyproject.toml (default: repo root)")
    parser.add_argument(
        "--dev-extra",
        action="append",
        default=None,
        metavar="EXTRA",
        help="Extra to hold out as build/test tooling. Repeatable. Default: dev.",
    )
    parser.add_argument(
        "--scope",
        choices=("agentguard", "all"),
        default="agentguard",
        help="Which population the exit code tracks. Default: agentguard's own.",
    )
    args = parser.parse_args(argv)

    packages = installed_packages()
    if not packages:
        print("UNKNOWN - no installed distributions were visible to importlib.metadata",
              file=sys.stderr)
        return UNKNOWN

    try:
        declared = read_declared(Path(args.pyproject) if args.pyproject else None)
        scope = agentguard_scope(
            packages, declared, tooling_extras=args.dev_extra or ("dev",)
        )
        own_packages = [p for p in packages if p.name in scope.closure]
        other_packages = [p for p in packages if p.name not in scope.closure]
        to_query = packages if args.scope == "all" else own_packages
        answers = query_osv(to_query, timeout=args.timeout, url=args.url) if to_query else {}
        findings = [
            Finding(package=pkg, advisory_ids=ids) for pkg, ids in answers.items() if ids
        ]
        if args.details and findings:
            enrich(findings, timeout=args.timeout)
    except CouldNotCheck as exc:
        payload = {
            "status": "could_not_check",
            "reason": str(exc),
            "packages_examined": len(packages),
        }
        if args.as_json:
            json.dump(payload, sys.stdout, indent=2)
            sys.stdout.write("\n")
        else:
            print(f"COULD NOT CHECK - {exc}", file=sys.stderr)
            print(
                "  No claim is made about these packages. This is NOT a clean result.",
                file=sys.stderr,
            )
        return UNKNOWN

    own = [f for f in findings if f.package.name in scope.closure]
    other = [f for f in findings if f.package.name not in scope.closure]
    selected = own if args.scope == "agentguard" else findings

    if args.as_json:
        json.dump(
            {
                "status": "advisories" if selected else "clean",
                "scope": args.scope,
                "agentguard": {
                    "core_dependencies": list(declared.core),
                    "extras_installed": list(scope.extras_installed),
                    "extras_declared_but_absent": list(scope.extras_absent),
                    "extras_held_out_as_tooling": list(scope.extras_tooling),
                    "packages_checked": len(own_packages),
                    "findings": _findings_json(own),
                },
                "environment": {
                    "packages_checked": len(other_packages) if args.scope == "all" else 0,
                    "scanned": args.scope == "all",
                    "findings": _findings_json(other),
                },
            },
            sys.stdout,
            indent=2,
        )
        sys.stdout.write("\n")
    else:
        _report_text(
            own,
            other,
            scope=scope,
            own_checked=len(own_packages),
            other_checked=len(other_packages),
            selected=args.scope,
            out=sys.stdout,
        )
    return ADVISORIES if selected else CLEAN


def _findings_json(findings: list[Finding]) -> list[dict[str, Any]]:
    return [
        {
            "name": f.package.name,
            "version": f.package.version,
            "advisories": [
                {
                    "id": advisory_id,
                    "severity": f.severities.get(advisory_id, ""),
                    "summary": f.summaries.get(advisory_id, ""),
                }
                for advisory_id in f.advisory_ids
            ],
        }
        for f in sorted(findings, key=lambda f: f.package.name)
    ]


if __name__ == "__main__":
    raise SystemExit(main())

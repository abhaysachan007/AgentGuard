"""Emit a CycloneDX 1.5 SBOM of the installed environment. Stdlib only.

    python scripts/sbom.py --output sbom.json

The SBOM describes the environment this runs in, not AgentGuard's declared
dependency set. AgentGuard's core has none; everything listed here is whatever
the interpreter can see, which is what a scanner actually needs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
import uuid
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

SPEC_VERSION = "1.5"
BOM_FORMAT = "CycloneDX"

# PEP 503 normalization — "Flask", "flask" and "FLASK" are one package to PyPI
# and to OSV, so an SBOM that lists them separately produces duplicate findings.
_NORMALIZE = re.compile(r"[-_.]+")


def normalize(name: str) -> str:
    return _NORMALIZE.sub("-", name).lower()


def purl(name: str, version: str) -> str:
    return f"pkg:pypi/{normalize(name)}@{version}"


def _license_entries(dist: metadata.Distribution) -> list[dict[str, Any]]:
    declared = dist.metadata.get("License", "") or ""
    classifiers = [
        value.split("::")[-1].strip()
        for key, value in dist.metadata.items()
        if key == "Classifier" and value.startswith("License ::")
    ]
    names = [n for n in ([declared.strip()] + classifiers) if n and n.upper() != "UNKNOWN"]
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append({"license": {"name": name}})
    return out


def _external_references(dist: metadata.Distribution) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    seen: set[str] = set()
    home = (dist.metadata.get("Home-page", "") or "").strip()
    candidates = [("website", home)]
    for raw in dist.metadata.get_all("Project-URL") or []:
        _, _, url = str(raw).partition(",")
        candidates.append(("other", url.strip()))
    for kind, url in candidates:
        if url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            refs.append({"type": kind, "url": url})
    return refs


def _record_digest(dist: metadata.Distribution) -> list[dict[str, str]]:
    """SHA-256 of the dist-info RECORD, reported as a property, never as `hashes`.

    CycloneDX `hashes` means the digest of the component artifact itself. This is
    a digest of the install manifest, so putting it there would read as provenance
    the SBOM cannot vouch for.
    """
    try:
        record = dist.read_text("RECORD")
    except (OSError, UnicodeDecodeError):
        return []
    if not record:
        return []
    digest = hashlib.sha256(record.encode("utf-8")).hexdigest()
    return [{"name": "agentguard:dist-info-record-sha256", "value": digest}]


def iter_components(distributions: Iterable[metadata.Distribution]) -> Iterator[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    for dist in distributions:
        name = dist.metadata.get("Name") or ""
        version = dist.version or ""
        if not name or not version:
            continue
        identity = (normalize(name), version)
        if identity in seen:
            continue
        seen.add(identity)
        component: dict[str, Any] = {
            "type": "library",
            "bom-ref": purl(name, version),
            "name": normalize(name),
            "version": version,
            "purl": purl(name, version),
            "scope": "required",
        }
        description = (dist.metadata.get("Summary") or "").strip()
        if description:
            component["description"] = description
        author = (dist.metadata.get("Author") or "").strip()
        if author:
            component["author"] = author
        for field, value in (
            ("licenses", _license_entries(dist)),
            ("externalReferences", _external_references(dist)),
            ("properties", _record_digest(dist)),
        ):
            if value:
                component[field] = value
        yield component


def build_sbom(
    *, serial: str | None = None, timestamp: str | None = None
) -> dict[str, Any]:
    components = sorted(
        iter_components(metadata.distributions()), key=lambda c: (c["name"], c["version"])
    )
    return {
        "bomFormat": BOM_FORMAT,
        "specVersion": SPEC_VERSION,
        "serialNumber": serial or f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": timestamp
            or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": {
                "components": [
                    {"type": "application", "name": "agentguard-sbom", "version": "0.9.0"}
                ]
            },
            "component": {
                "type": "application",
                "bom-ref": "pkg:pypi/agentguard",
                "name": "agentguard",
                "version": _self_version(),
            },
            "properties": [
                {"name": "python:version", "value": platform.python_version()},
                {"name": "python:implementation", "value": platform.python_implementation()},
                {"name": "python:platform", "value": platform.platform()},
            ],
        },
        "components": components,
    }


def _self_version() -> str:
    try:
        return metadata.version("agentguard")
    except metadata.PackageNotFoundError:
        return "0.0.0+local"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CycloneDX SBOM of the installed environment")
    parser.add_argument("--output", "-o", help="Write here instead of stdout")
    parser.add_argument("--indent", type=int, default=2)
    args = parser.parse_args(argv)

    sbom = build_sbom()
    text = json.dumps(sbom, indent=args.indent, sort_keys=False) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(
            f"wrote {args.output}: {len(sbom['components'])} components, "
            f"CycloneDX {SPEC_VERSION}",
            file=sys.stderr,
        )
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

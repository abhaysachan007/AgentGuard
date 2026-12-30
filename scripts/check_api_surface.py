"""Compare the live public API surface against the committed snapshot.

Exits non-zero when a symbol in the frozen surface was removed, changed kind,
lost a public method, or had a signature changed in a way that breaks a caller.
Additions always pass: adding is not breaking.

    python scripts/check_api_surface.py                 # check
    python scripts/check_api_surface.py --update        # approve the current surface

The approval path is deliberately explicit. Regenerating the snapshot is how a
maintainer says "yes, this break is intended and the changelog records it".
"""
from __future__ import annotations

import argparse
import dataclasses
import enum
import importlib
import inspect
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT = REPO_ROOT / "docs" / "api-surface.json"
SNAPSHOT_SCHEMA = 1

_PRIMITIVES = (str, int, float, bool, bytes, type(None))


def _default_repr(value: Any) -> str:
    """Stable text for a parameter default.

    Only primitives and containers of primitives get a real repr. Anything else
    would embed a memory address, which would make the snapshot churn on every
    run, so it is recorded as an opaque marker instead.
    """
    if isinstance(value, _PRIMITIVES):
        return repr(value)
    if isinstance(value, (tuple, list, frozenset, set)) and all(
            isinstance(v, _PRIMITIVES) for v in value):
        return repr(value)
    if isinstance(value, dict) and all(
            isinstance(k, _PRIMITIVES) and isinstance(v, _PRIMITIVES)
            for k, v in value.items()):
        return repr(value)
    if isinstance(value, enum.Enum):
        return f"{type(value).__name__}.{value.name}"
    return "<non-primitive>"


def _signature(obj: Any) -> list[dict[str, str]] | None:
    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return None
    params: list[dict[str, str]] = []
    for name, param in sig.parameters.items():
        if name == "self":
            continue
        entry: dict[str, str] = {"name": name, "kind": param.kind.name,
                                 "position": str(len(params))}
        if param.default is not inspect.Parameter.empty:
            entry["default"] = _default_repr(param.default)
        params.append(entry)
    return params


def _own_members(cls: type) -> set[str]:
    """Names defined by agentguard's own classes in the MRO.

    Inherited stdlib members are excluded deliberately. `Status` subclasses
    `str`, so recording everything `inspect.getmembers` returns would snapshot
    the whole string API and make the file churn with the interpreter version.
    """
    names: set[str] = set()
    for base in cls.__mro__:
        if not getattr(base, "__module__", "").startswith("agentguard"):
            continue
        names |= set(vars(base))
    return names


def _public_methods(cls: type) -> dict[str, list[dict[str, str]] | None]:
    own = _own_members(cls)
    out: dict[str, list[dict[str, str]] | None] = {}
    for name, member in inspect.getmembers(cls):
        if name not in own:
            continue
        if name.startswith("_") and name != "__init__":
            continue
        if isinstance(member, property):
            out[name] = None
            continue
        if not callable(member):
            continue
        out[name] = _signature(member)
    return out


def describe(name: str, obj: Any) -> dict[str, Any]:
    if inspect.isclass(obj):
        entry: dict[str, Any] = {
            "kind": "class",
            "bases": [b.__name__ for b in obj.__bases__],
            "methods": _public_methods(obj),
        }
        if issubclass(obj, enum.Enum):
            entry["enum_members"] = {m.name: _default_repr(m.value) for m in obj}
        if dataclasses.is_dataclass(obj):
            # Declaration order, not sorted: a dataclass is constructed
            # positionally, so the order is part of the contract. The generated
            # __init__'s recorded parameter positions are what enforce it.
            entry["dataclass_fields"] = [f.name for f in dataclasses.fields(obj)]
        return entry
    if inspect.isfunction(obj) or inspect.isbuiltin(obj):
        return {"kind": "function", "params": _signature(obj)}
    return {"kind": type(obj).__name__}


def build_surface(module_name: str = "agentguard") -> dict[str, Any]:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    module = importlib.import_module(module_name)
    exported: list[str] = sorted(module.__all__)
    symbols = {name: describe(name, getattr(module, name)) for name in exported}
    return {
        "schema": SNAPSHOT_SCHEMA,
        "module": module_name,
        "version": str(getattr(module, "__version__", "")),
        "all": exported,
        "symbols": symbols,
    }


def _param_map(params: Any) -> dict[str, dict[str, str]]:
    if not isinstance(params, list):
        return {}
    return {p["name"]: p for p in params}


def _compare_params(where: str, old: Any, new: Any, out: list[str]) -> None:
    if old is None or new is None:
        return
    old_map, new_map = _param_map(old), _param_map(new)
    for pname, pold in old_map.items():
        pnew = new_map.get(pname)
        if pnew is None:
            out.append(f"{where}: parameter {pname!r} removed")
            continue
        if pold["kind"] != pnew["kind"]:
            out.append(
                f"{where}: parameter {pname!r} changed kind "
                f"{pold['kind']} -> {pnew['kind']}"
            )
        elif (pold["kind"] in ("POSITIONAL_ONLY", "POSITIONAL_OR_KEYWORD")
                and pold.get("position") != pnew.get("position")):
            # Only positional parameters care about order; reordering
            # keyword-only ones cannot break a caller.
            out.append(
                f"{where}: parameter {pname!r} moved from position "
                f"{pold.get('position')} to {pnew.get('position')}"
            )
        if "default" in pold and "default" not in pnew:
            out.append(f"{where}: parameter {pname!r} lost its default")
        elif pold.get("default") != pnew.get("default") and "default" in pold:
            out.append(
                f"{where}: parameter {pname!r} default changed "
                f"{pold['default']} -> {pnew['default']}"
            )
    for pname, pnew in new_map.items():
        if pname in old_map:
            continue
        if "default" not in pnew and pnew["kind"] not in ("VAR_POSITIONAL", "VAR_KEYWORD"):
            out.append(f"{where}: required parameter {pname!r} added")


def _compare_symbol(name: str, old: dict[str, Any], new: dict[str, Any],
                    out: list[str]) -> None:
    if old.get("kind") != new.get("kind"):
        out.append(f"{name}: kind changed {old.get('kind')} -> {new.get('kind')}")
        return

    if old["kind"] == "function":
        _compare_params(name, old.get("params"), new.get("params"), out)
        return

    if old["kind"] != "class":
        return

    for base in old.get("bases", []):
        if base not in new.get("bases", []):
            out.append(f"{name}: base class {base!r} removed")

    old_methods: dict[str, Any] = old.get("methods", {})
    new_methods: dict[str, Any] = new.get("methods", {})
    for mname, mold in old_methods.items():
        if mname not in new_methods:
            out.append(f"{name}.{mname}: removed")
            continue
        _compare_params(f"{name}.{mname}", mold, new_methods[mname], out)

    for member, value in old.get("enum_members", {}).items():
        new_members: dict[str, str] = new.get("enum_members", {})
        if member not in new_members:
            out.append(f"{name}.{member}: enum member removed")
        elif new_members[member] != value:
            out.append(
                f"{name}.{member}: enum value changed {value} -> {new_members[member]}"
            )

    for field in old.get("dataclass_fields", []):
        if field not in new.get("dataclass_fields", []):
            out.append(f"{name}: dataclass field {field!r} removed")


def compare(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Return one line per breaking difference. Empty means compatible."""
    breaks: list[str] = []
    if old.get("schema") != new.get("schema"):
        breaks.append(
            f"snapshot schema changed {old.get('schema')} -> {new.get('schema')}"
        )
        return breaks

    old_symbols: dict[str, Any] = old.get("symbols", {})
    new_symbols: dict[str, Any] = new.get("symbols", {})
    for name in old.get("all", []):
        if name not in new.get("all", []):
            breaks.append(f"{name}: removed from __all__")
            continue
        _compare_symbol(name, old_symbols[name], new_symbols[name], breaks)
    return breaks


def write_snapshot(path: Path, surface: dict[str, Any]) -> None:
    text = json.dumps(surface, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_api_surface",
        description="Fail when the public API surface breaks its snapshot.",
    )
    parser.add_argument("--snapshot", default=str(DEFAULT_SNAPSHOT),
                        help="path to the committed snapshot JSON")
    parser.add_argument("--module", default="agentguard",
                        help="module whose __all__ defines the surface")
    parser.add_argument("--update", action="store_true",
                        help="overwrite the snapshot with the live surface")
    args = parser.parse_args(argv)

    snapshot_path = Path(args.snapshot)
    live = build_surface(args.module)

    if args.update:
        write_snapshot(snapshot_path, live)
        print(f"wrote {snapshot_path} ({len(live['all'])} exported symbols)")
        return 0

    if not snapshot_path.exists():
        print(f"no snapshot at {snapshot_path}; run with --update to create it",
              file=sys.stderr)
        return 2

    try:
        recorded: dict[str, Any] = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"{snapshot_path} is not valid JSON: {exc}", file=sys.stderr)
        return 2

    breaks = compare(recorded, live)
    added = [n for n in live["all"] if n not in recorded.get("all", [])]

    if breaks:
        print(f"BREAKING: {len(breaks)} change(s) against {snapshot_path}")
        for line in breaks:
            print(f"  - {line}")
        print("\nIf these breaks are intended: record them in CHANGELOG.md under")
        print("Breaking, bump the major version, then re-run with --update.")
        return 1

    summary = f"OK - {len(live['all'])} exported symbols, surface compatible"
    if added:
        summary += f" ({len(added)} added: {', '.join(added)})"
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

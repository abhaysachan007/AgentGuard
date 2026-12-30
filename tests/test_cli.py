"""The verify CLI must exit non-zero on a tampered trail."""
from __future__ import annotations

import json

from agentguard.audit_v1 import HashChainSink
from agentguard.cli import main


def _trail(tmp_path, n=4):
    s = HashChainSink(tmp_path / "trail.jsonl")
    for i in range(n):
        s.append("executed", {"action_type": "charge_card", "key": f"k{i}"})
    return s.path


def test_verify_exits_zero_on_intact_chain(tmp_path, capsys):
    assert main(["verify", str(_trail(tmp_path))]) == 0
    assert "chain intact" in capsys.readouterr().out


def test_verify_exits_one_on_tampered_chain(tmp_path, capsys):
    p = _trail(tmp_path)
    lines = p.read_text(encoding="utf-8").strip().split("\n")
    bad = json.loads(lines[1])
    bad["action_type"] = "send_email"
    lines[1] = json.dumps(bad, sort_keys=True, separators=(",", ":"))
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert main(["verify", str(p)]) == 1
    assert "BROKEN" in capsys.readouterr().out


def test_verify_exits_two_on_missing_file(tmp_path):
    assert main(["verify", str(tmp_path / "nope.jsonl")]) == 2


def test_verify_json_output_is_parseable(tmp_path, capsys):
    main(["verify", str(_trail(tmp_path)), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True and payload["entries"] == 4


def test_show_filters_by_action_type(tmp_path, capsys):
    s = HashChainSink(tmp_path / "t.jsonl")
    s.append("executed", {"action_type": "charge_card", "key": "k1"})
    s.append("executed", {"action_type": "send_email", "key": "k2"})
    main(["show", str(s.path), "--action-type", "send_email"])
    out = capsys.readouterr().out
    assert "send_email" in out and "charge_card" not in out


def test_show_strips_terminal_escapes_from_a_hostile_trail(tmp_path, capsys) -> None:
    """A trail is attacker-influenced; action_type must not drive the terminal."""
    from agentguard import cli
    from agentguard.audit_v1 import HashChainSink

    trail = tmp_path / "t.jsonl"
    sink = HashChainSink(str(trail))
    sink.append("executed", {"action_type": "\x1b[2J\x1b[31mFAKE\x1b[0m", "key": "k" * 20})

    assert cli.main(["show", str(trail)]) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out, "raw ANSI escape reached the terminal"
    assert "\x7f" not in out

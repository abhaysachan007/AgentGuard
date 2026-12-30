"""Package the launch kit as a single .docx you can carry on your phone.

Produces D:/AgentGuard_Launch_Kit.docx from the markdown files in
docs/launch/. Uses the `docx` npm package via a Python-free shim? No — we
write directly via python-docx when available, else emit a concatenated
Markdown + HTML page that Word opens cleanly.

Run:   python scripts/build_launch_kit.py
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    ("Launch day — hour-by-hour checklist", "docs/launch/launch-day-checklist.md"),
    ("Post 01 — Our agent charged the card twice", "docs/launch/post-01-flight-booked-twice.md"),
    ("Post 02 — Why byte hashing fails", "docs/launch/post-02-why-byte-hashing-fails.md"),
    ("GIF recording script", "docs/launch/gif-script.md"),
    ("LangChain cookbook PR body", "docs/launch/pr-langchain-cookbook.md"),
    ("CrewAI tools PR body", "docs/launch/pr-crewai-tools.md"),
]
OUTPUT_DOCX = Path("D:/AgentGuard_Launch_Kit.docx")
OUTPUT_FALLBACK_HTML = ROOT / "docs" / "launch" / "AgentGuard_Launch_Kit.html"


def _build_docx() -> bool:
    try:
        from docx import Document  # type: ignore
        from docx.shared import Pt
    except ImportError:
        return False
    doc = Document()
    doc.add_heading("AgentGuard — Launch Kit", level=0)
    for i, (heading, rel_path) in enumerate(SOURCES):
        if i > 0:
            doc.add_page_break()
        doc.add_heading(heading, level=1)
        content = (ROOT / rel_path).read_text(encoding="utf-8")
        for line in content.splitlines():
            if line.startswith("### "):
                doc.add_heading(line[4:], level=3)
            elif line.startswith("## "):
                doc.add_heading(line[3:], level=2)
            elif line.startswith("# "):
                doc.add_heading(line[2:], level=1)
            elif line.startswith("```"):
                continue
            else:
                p = doc.add_paragraph(line)
                for r in p.runs: r.font.size = Pt(10)
    OUTPUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT_DOCX)
    print(f"Wrote {OUTPUT_DOCX}")
    return True


def _build_html() -> None:
    parts = ['<!doctype html><meta charset="utf-8">']
    parts.append("<title>AgentGuard Launch Kit</title>")
    parts.append("<body style='font-family:system-ui;max-width:780px;margin:2em auto;line-height:1.5'>")
    parts.append("<h1>AgentGuard — Launch Kit</h1>")
    for heading, rel_path in SOURCES:
        parts.append(f"<hr><h2>{heading}</h2>")
        content = (ROOT / rel_path).read_text(encoding="utf-8")
        parts.append("<pre style='white-space:pre-wrap'>" + content.replace("<", "&lt;") + "</pre>")
    parts.append("</body>")
    OUTPUT_FALLBACK_HTML.write_text("\n".join(parts), encoding="utf-8")
    print(f"python-docx not installed — wrote {OUTPUT_FALLBACK_HTML} instead.")
    print("Open it in Word, File > Save As > .docx.")


if __name__ == "__main__":
    if not _build_docx():
        _build_html()

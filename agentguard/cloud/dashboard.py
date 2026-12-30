"""Read-only HTML status view. Server-rendered, no JS, no CDN, no writes."""
from __future__ import annotations

import html
from collections.abc import Mapping

from agentguard.cloud.metering import EVENTS

_STYLE = """
body { font: 14px/1.5 system-ui, sans-serif; margin: 2rem; color: #111; }
h1 { font-size: 1.25rem; margin: 0 0 .25rem; }
p.meta { color: #666; margin: 0 0 1.5rem; }
table { border-collapse: collapse; min-width: 32rem; }
th, td { border: 1px solid #ddd; padding: .4rem .75rem; text-align: left; }
th { background: #f6f6f6; }
td.n { text-align: right; font-variant-numeric: tabular-nums; }
tfoot td { font-weight: 600; background: #fafafa; }
"""


def render_dashboard(
    rows: Mapping[str, Mapping[str, int]],
    *,
    viewer: str,
    admin: bool,
) -> str:
    """Renders only the tenants the caller is entitled to see; escapes every value."""
    scope = "all tenants" if admin else "your tenant only"
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>AgentGuard Cloud status</title>",
        f"<style>{_STYLE}</style></head><body>",
        "<h1>AgentGuard Cloud status</h1>",
        (
            f'<p class="meta">Signed in as <strong>{html.escape(viewer)}</strong>'
            f" &middot; showing {html.escape(scope)}</p>"
        ),
        "<table><thead><tr><th>Tenant</th>",
    ]
    parts.extend(f"<th>{html.escape(event.title())}</th>" for event in EVENTS)
    parts.append("</tr></thead><tbody>")

    totals = dict.fromkeys(EVENTS, 0)
    for tenant_id in sorted(rows):
        counts = rows[tenant_id]
        parts.append(f"<tr><td>{html.escape(tenant_id)}</td>")
        for event in EVENTS:
            value = int(counts.get(event, 0))
            totals[event] += value
            parts.append(f'<td class="n">{value}</td>')
        parts.append("</tr>")

    if not rows:
        parts.append(
            f'<tr><td colspan="{len(EVENTS) + 1}">No usage recorded yet.</td></tr>'
        )
    parts.append("</tbody><tfoot><tr><td>Total</td>")
    parts.extend(f'<td class="n">{totals[event]}</td>' for event in EVENTS)
    parts.append("</tr></tfoot></table></body></html>")
    return "".join(parts)

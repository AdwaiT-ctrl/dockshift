"""Draw a self-contained GitHub preview from the first recorded dispatch."""

import json
import math
from datetime import datetime
from html import escape
from pathlib import Path
from textwrap import shorten

base = Path(__file__).resolve().parents[1] / "docs"
case = json.loads((base / "shift.json").read_bytes())
rows = {s["id"]: s for s in case["stations"]}
moves = case["plan"]["moves"]
segments = [
    """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1140 464" width="1140" height="464" role="img" aria-labelledby="title">
<title id="title">DockShift replay in Dublin. Orange dots indicate risk of empty stations and blue dots indicate risk of full stations. Green arrows show transfer assignments.</title>
<rect width="1140" height="464" rx="18" fill="#102e2c"/>
<rect x="680" width="460" height="464" fill="#183d37" rx="18"/>
<g font-family="Arial, sans-serif" fill="#effcf5">"""
]


def label(x, y, value, size=16, fill="#effcf5", weight=400):
    segments.append(
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}">{escape(str(value))}</text>'
    )


def dot(x, y, r, c):
    segments.append(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" fill="{c}" stroke="#102e2c" stroke-width="1.5"/>'
    )


def scale(key):
    v = [s[key] for s in rows.values()]
    return (max(v) + min(v)) / 2, max(v) - min(v)


lon, w = scale("lon")
lat, h = scale("lat")
zoom = min(585 / (w * 0.597), 300 / h)


def xy(s):
    return 335 + (s["lon"] - lon) * 0.597 * zoom, 229 - (s["lat"] - lat) * zoom


lime = "#c8f66e"
muted = "#bad6ce"
date = datetime.fromisoformat(case["tick"])
label(32, 40, "DUBLIN   /   STATION RISK", 16, muted, 700)
label(422, 40, date.strftime("%d %b %Y    ·    %H:%M UTC"), 16, muted)
for x in range(37, 661, 54):
    segments.append(f'<path d="M{x} 62v335" stroke="#20443f"/>')
for y in range(67, 400, 54):
    segments.append(f'<path d="M30 {y}h620" stroke="#20443f"/>')
for s in rows.values():
    risk = max(s["empty"], s["full"])
    dot(
        *xy(s),
        4.8 + 3 * risk,
        "#81a39f" if risk < 0.20 else "#ff9871" if s["empty"] > s["full"] else "#6ccbf4",
    )

label(708, 43, "Transfer list", 26, "#ffffff", 700)
label(
    708,
    70,
    f"{len(moves)} crews   /   {sum(m['bikes'] for m in moves)} bikes   /   one-hour horizon",
    16,
    muted,
)
for i, m in enumerate(moves):
    a, b = rows[m["from_id"]], rows[m["to_id"]]
    x, y = xy(a)
    u, v = xy(b)
    angle = math.degrees(math.atan2(v - y, u - x))
    segments.append(
        f'<path d="M{x:.1f} {y:.1f}L{u:.1f} {v:.1f}" stroke="{lime}" stroke-width="3.5"/>'
    )
    segments.append(
        f'<path d="M0 0L-14 6L-14 -6Z" fill="{lime}" transform="translate({u:.1f} {v:.1f}) rotate({angle:.2f})"/>'
    )
    dot(x, y, 11, lime)
    label(round(x) - 4, round(y) + 5, i + 1, 14, "#102e2c", 700)
    line = 116 + 76 * i
    label(708, line, f"0{i + 1}", 16, lime, 700)
    label(749, line, shorten(a["name"].title(), width=27), 17, "#ffffff", 700)
    label(749, line + 25, "→  " + shorten(b["name"].title(), width=30), 16, muted)
    label(1026, line, f"{m['bikes']} bikes", 16, lime, 700)
    label(1026, line + 25, f"{m['km']:.2f} km", 15, muted)
    segments.append(f'<path d="M708 {line + 43}h398" stroke="#32554f"/>')
for x, c, t in [
    (37, "#81a39f", "Low risk"),
    (167, "#ff9871", "Empty risk"),
    (311, "#6ccbf4", "Full risk"),
    (440, lime, "Suggested move"),
]:
    dot(x, 430, 6, c)
    label(x + 14, 435, t, 15, muted)
label(708, 433, "Source · Smart Dublin / JCDecaux · CC BY", 15, muted)
segments.append("</g></svg>")
(base / "dispatch.svg").write_text("\n".join(segments) + "\n")

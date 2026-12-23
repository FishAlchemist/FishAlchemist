#!/usr/bin/env python3
"""Generate modular Astral Archive themed SVG cards (420px wide for desktop 2x2 & mobile 1-col).

Cards emitted per theme (`dark` / `light`):
  - card-overview-{theme}.svg   : Title, rotating astrolabe, 2x2 stat medallions
  - card-heatmap-{theme}.svg    : 26-week contribution heatmap with month labels
  - card-languages-{theme}.svg  : Top 4 languages + 'Other' bucket
  - card-activity-{theme}.svg   : Recent 28-day public activity list

Timestamps use UTC+0. Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import pathlib
import urllib.error
import urllib.request
from typing import Any

USER = os.environ.get("METRICS_USER", "FishAlchemist")

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_start": "#090c17",
        "bg_end": "#13172c",
        "gold": "#d8ba7d",
        "gold_soft": "#9e8452",
        "gold_dim": "#594b33",
        "silver": "#c9d0ed",
        "text_primary": "#eef0fb",
        "text_secondary": "#a9b0d1",
        "text_muted": "#7d85a8",
        "violet": "#a78bfa",
        "sapphire": "#6da0ff",
        "star_core": "#ffffff",
        "heat_0": "#1a2038",
        "heat_1": "#2e3d73",
        "heat_2": "#4f62b5",
        "heat_3": "#8670d9",
        "heat_4": "#d8ba7d",
        "grid_line": "#2b3254",
        "bar_bg": "#1e2340",
        "glow_opacity": "0.22",
    },
    "light": {
        "bg_start": "#faf9fd",
        "bg_end": "#eeebf7",
        "gold": "#9a7635",
        "gold_soft": "#b69658",
        "gold_dim": "#cbb588",
        "silver": "#5f688a",
        "text_primary": "#1d2134",
        "text_secondary": "#4f5678",
        "text_muted": "#7e85a6",
        "violet": "#6d4cc9",
        "sapphire": "#3a66cc",
        "star_core": "#4c3299",
        "heat_0": "#e9e6f4",
        "heat_1": "#c5cef0",
        "heat_2": "#8fa0e0",
        "heat_3": "#7f63cf",
        "heat_4": "#b58b35",
        "grid_line": "#d5cfe6",
        "bar_bg": "#e6e2f2",
        "glow_opacity": "0.14",
    },
}

LANG_COLORS = ["#a78bfa", "#6da0ff", "#d8ba7d", "#7bc9e3", "#8e99c2"]
CARD_W = 420


def _headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "AstralArchive-Metrics/6.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github_get(url: str, token: str | None) -> Any:
    req = urllib.request.Request(url, headers=_headers(token))
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def github_graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={**_headers(token), "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if data.get("errors"):
            raise RuntimeError(f"GraphQL errors: {data['errors']}")
        return data["data"]


def aggregate_languages(lang_counts: dict[str, int], max_rows: int = 5) -> list[dict[str, Any]]:
    if not lang_counts:
        return []
    total = sum(lang_counts.values())
    if total <= 0:
        return []
    sorted_items = sorted(lang_counts.items(), key=lambda x: (-x[1], x[0]))
    if len(sorted_items) > max_rows:
        kept = sorted_items[: max_rows - 1]
        other_count = sum(c for _, c in sorted_items[max_rows - 1 :])
        kept.append(("Other", other_count))
    else:
        kept = sorted_items
    return [
        {"name": name, "count": count, "pct": round(count * 100.0 / total, 1)}
        for name, count in kept
    ]


def fetch_contributions_graphql(user: str, token: str) -> tuple[int, list[dict[str, Any]]]:
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    data = github_graphql(query, {"login": user}, token)
    cal = data["user"]["contributionsCollection"]["contributionCalendar"]
    return int(cal["totalContributions"]), cal["weeks"][-26:]


def build_weeks_from_events(events: list[dict[str, Any]]) -> tuple[int, list[dict[str, Any]]]:
    counts: dict[str, int] = {}
    for ev in events:
        created = ev.get("created_at", "")
        if len(created) >= 10:
            day = created[:10]
            counts[day] = counts.get(day, 0) + 1

    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=26 * 7 - 1)
    start -= dt.timedelta(days=(start.weekday() + 1) % 7)

    weeks: list[dict[str, Any]] = []
    cur = start
    while cur <= today:
        days = []
        for _ in range(7):
            key = cur.isoformat()
            days.append({"date": key, "contributionCount": counts.get(key, 0)})
            cur += dt.timedelta(days=1)
        weeks.append({"contributionDays": days})
    return sum(counts.values()), weeks[-26:]


def summarize_events(events: list[dict[str, Any]], limit: int = 5) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=28)
    for ev in events:
        if len(items) >= limit:
            break
        created_raw = ev.get("created_at", "")
        if created_raw:
            try:
                ev_dt = dt.datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                if ev_dt < cutoff:
                    continue
            except ValueError:
                pass
        ev_type = ev.get("type", "")
        repo = ev.get("repo", {}).get("name", "")
        short_repo = repo.split("/", 1)[-1] if "/" in repo else repo
        payload = ev.get("payload", {})
        date_label = created_raw[5:10] if len(created_raw) >= 10 else ""

        if ev_type == "PushEvent":
            n = payload.get("size") or len(payload.get("commits", [])) or 1
            glyph = "✦"
            label = f"Pushed {n} commit{'s' if n != 1 else ''}"
        elif ev_type == "PullRequestEvent":
            action = payload.get("action", "updated").capitalize()
            glyph = "◈"
            label = f"{action} PR #{payload.get('number', '')}"
        elif ev_type == "IssuesEvent":
            action = payload.get("action", "updated").capitalize()
            glyph = "◇"
            label = f"{action} issue #{payload.get('issue', {}).get('number', '')}"
        elif ev_type == "CreateEvent":
            glyph = "✧"
            label = f"Created {payload.get('ref_type', 'repo')}"
        elif ev_type == "WatchEvent":
            glyph = "★"
            label = "Starred"
        elif ev_type == "ForkEvent":
            glyph = "⑂"
            label = "Forked"
        elif ev_type == "ReleaseEvent":
            tag = payload.get("release", {}).get("tag_name", "")
            glyph = "◆"
            label = f"Released {tag}".strip()
        else:
            continue

        items.append({"glyph": glyph, "label": label, "repo": short_repo, "date": date_label})
    return items


def fetch_github_data(user: str, token: str | None) -> dict[str, Any]:
    profile = github_get(f"https://api.github.com/users/{user}", token)
    repos = github_get(
        f"https://api.github.com/users/{user}/repos?per_page=100&type=owner&sort=updated",
        token,
    )
    events = github_get(f"https://api.github.com/users/{user}/events/public?per_page=60", token)

    non_fork_repos = [r for r in repos if not r.get("fork")]
    stars = sum(int(r.get("stargazers_count", 0)) for r in repos)

    lang_counts: dict[str, int] = {}
    for r in non_fork_repos:
        lang = r.get("language")
        if lang:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1

    total_contrib = 0
    weeks: list[dict[str, Any]] = []
    used_graphql = False
    if token:
        try:
            total_contrib, weeks = fetch_contributions_graphql(user, token)
            used_graphql = True
        except (urllib.error.URLError, RuntimeError, KeyError):
            total_contrib, weeks = build_weeks_from_events(events)
    else:
        total_contrib, weeks = build_weeks_from_events(events)

    return {
        "login": profile.get("login", user),
        "public_repos": int(profile.get("public_repos", len(repos))),
        "followers": int(profile.get("followers", 0)),
        "stars": stars,
        "contributions": total_contrib,
        "contributions_is_graphql": used_graphql,
        "languages": aggregate_languages(lang_counts, max_rows=5),
        "weeks": weeks[-26:],
        "activities": summarize_events(events, limit=5),
        "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC+0"),
    }


def demo_data(user: str) -> dict[str, Any]:
    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=26 * 7 - 1)
    start -= dt.timedelta(days=(start.weekday() + 1) % 7)
    weeks = []
    cur = start
    seed = 0
    while cur <= today:
        days = []
        for _ in range(7):
            val = (seed * 7 + cur.day * 3) % 13
            count = 0 if val < 5 else (val - 4)
            days.append({"date": cur.isoformat(), "contributionCount": count})
            cur += dt.timedelta(days=1)
            seed += 1
        weeks.append({"contributionDays": days})
    return {
        "login": user,
        "public_repos": 12,
        "followers": 8,
        "stars": 24,
        "contributions": 186,
        "contributions_is_graphql": True,
        "languages": aggregate_languages(
            {"Python": 5, "TypeScript": 3, "C#": 2, "Shell": 1, "HTML": 1, "CSS": 1},
            max_rows=5,
        ),
        "weeks": weeks[-26:],
        "activities": [
            {"glyph": "✦", "label": "Pushed 2 commits", "repo": "FishAlchemist", "date": "12-23"},
            {"glyph": "◈", "label": "Opened PR #4", "repo": "astral-notes", "date": "12-20"},
            {"glyph": "✧", "label": "Created branch", "repo": "FishAlchemist", "date": "12-18"},
            {"glyph": "★", "label": "Starred", "repo": "metrics", "date": "12-14"},
            {"glyph": "◇", "label": "Closed issue #1", "repo": "FishAlchemist", "date": "12-10"},
        ],
        "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC+0"),
    }


def star_path(cx: float, cy: float, outer: float, inner: float) -> str:
    pts = [
        (cx, cy - outer),
        (cx + inner, cy - inner),
        (cx + outer, cy),
        (cx + inner, cy + inner),
        (cx, cy + outer),
        (cx - inner, cy + inner),
        (cx - outer, cy),
        (cx - inner, cy - inner),
    ]
    return "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts) + " Z"


def filigree_corner(x: float, y: float, sx: int, sy: int, color: str) -> str:
    return (
        f'<g transform="translate({x},{y}) scale({sx},{sy})" '
        f'fill="none" stroke="{color}" stroke-width="1.0" stroke-linecap="round">'
        f'<path d="M 0 22 C 0 9, 5 3, 16 0 L 28 0"/>'
        f'<circle cx="11.5" cy="11.5" r="1.2" fill="{color}" stroke="none"/>'
        f"</g>"
    )


def heat_color(count: int, t: dict[str, str]) -> str:
    if count <= 0:
        return t["heat_0"]
    if count <= 2:
        return t["heat_1"]
    if count <= 4:
        return t["heat_2"]
    if count <= 7:
        return t["heat_3"]
    return t["heat_4"]


def wrap_card(w: int, h: int, label: str, t: dict[str, str], body: str, extra_css: str = "") -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(label)}">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['bg_start']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}"/>
    </linearGradient>
    <radialGradient id="cornerGlow" cx="88%" cy="14%" r="55%">
      <stop offset="0%" stop-color="{t['violet']}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="shimmerGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t['gold']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t['star_core']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{t['gold']}" stop-opacity="0"/>
    </linearGradient>
    <filter id="starGlow" x="-60%" y="-60%" width="220%" height="220%">
      <feGaussianBlur stdDeviation="2.2" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>

  <style>
    .eyebrow {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 9.5px;
      font-weight: 600;
      letter-spacing: 0.2em;
    }}
    .hero {{
      font-family: Georgia, "Times New Roman", "Noto Serif", serif;
      font-size: 27px;
      font-weight: 700;
      letter-spacing: 0.03em;
    }}
    .section {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 12.5px;
      font-weight: 600;
      letter-spacing: 0.1em;
      text-transform: uppercase;
    }}
    .stat-val {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 16.5px;
      font-weight: 700;
    }}
    .stat-label {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 10.5px;
      font-weight: 600;
      letter-spacing: 0.1em;
    }}
    .stat-sub {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 9px;
      letter-spacing: 0.06em;
    }}
    .row-text {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 12.8px;
    }}
    .row-repo {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11px;
    }}
    .row-mono {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11.2px;
    }}
    .month-label {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 9.8px;
    }}
    .footer {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 9.5px;
      letter-spacing: 0.05em;
    }}
    @keyframes spinCW {{
      from {{ transform: rotate(0deg); }}
      to {{ transform: rotate(360deg); }}
    }}
    @keyframes spinCCW {{
      from {{ transform: rotate(360deg); }}
      to {{ transform: rotate(0deg); }}
    }}
    @keyframes twinkle {{
      0%, 100% {{ opacity: 0.3; }}
      50% {{ opacity: 1; }}
    }}
    @keyframes cellPulse {{
      0%, 100% {{ opacity: 0.82; }}
      50% {{ opacity: 1; }}
    }}
    @keyframes glintSweep {{
      0% {{ transform: translateX(-140px); opacity: 0; }}
      20% {{ opacity: 0.9; }}
      80% {{ opacity: 0.9; }}
      100% {{ transform: translateX(400px); opacity: 0; }}
    }}
    .twinkle {{ animation: twinkle 4.0s ease-in-out infinite; }}
    .cell-pulse {{ animation: cellPulse 3.4s ease-in-out infinite; }}
    .glint {{ animation: glintSweep 6.8s ease-in-out infinite; }}
    .orbit-cw {{ animation: spinCW 46s linear infinite; }}
    {extra_css}
    @media (prefers-reduced-motion: reduce) {{
      .twinkle, .cell-pulse, .glint, .orbit-cw, .astro-cw, .astro-ccw {{
        animation: none !important;
      }}
    }}
  </style>

  <rect width="{w}" height="{h}" rx="14" fill="url(#bgGrad)"/>
  <rect width="{w}" height="{h}" rx="14" fill="url(#cornerGlow)"/>
  <rect x="8" y="8" width="{w - 16}" height="{h - 16}" rx="9" fill="none" stroke="{t['gold']}" stroke-width="0.9" opacity="0.5"/>
  {filigree_corner(8, 8, 1, 1, t['gold'])}
  {filigree_corner(w - 8, 8, -1, 1, t['gold'])}
  {filigree_corner(8, h - 8, 1, -1, t['gold'])}
  {filigree_corner(w - 8, h - 8, -1, -1, t['gold'])}
  {body}
</svg>
"""


def render_overview_card(data: dict[str, Any], theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = CARD_W, 240
    ax, ay = 352, 54

    ticks = []
    for i in range(16):
        rad = math.radians(i * 22.5 - 90)
        r_in = 25 if i % 2 == 0 else 28
        ticks.append(
            f'<line x1="{ax + math.cos(rad)*r_in:.1f}" y1="{ay + math.sin(rad)*r_in:.1f}" '
            f'x2="{ax + math.cos(rad)*32:.1f}" y2="{ay + math.sin(rad)*32:.1f}" '
            f'stroke="{t["gold"]}" stroke-width="0.85" opacity="0.72"/>'
        )
    astrolabe = (
        f'<g>'
        f'<circle cx="{ax}" cy="{ay}" r="34" fill="none" stroke="{t["gold"]}" stroke-width="1.2"/>'
        f'<g class="astro-ccw"><circle cx="{ax}" cy="{ay}" r="25" fill="none" stroke="{t["gold_soft"]}" stroke-width="0.7" stroke-dasharray="3 3"/></g>'
        f'{"".join(ticks)}'
        f'<g class="astro-cw">'
        f'<circle cx="{ax}" cy="{ay}" r="18" fill="none" stroke="{t["violet"]}" stroke-width="0.8" stroke-dasharray="2 3"/>'
        f'<circle cx="{ax}" cy="{ay - 18}" r="2" fill="{t["gold"]}"/>'
        f"</g>"
        f'<ellipse cx="{ax}" cy="{ay}" rx="42" ry="11" transform="rotate(-22 {ax} {ay})" fill="none" stroke="{t["gold"]}" stroke-width="0.8" opacity="0.6"/>'
        f'<path class="twinkle" d="{star_path(ax, ay, 7.2, 1.9)}" fill="{t["star_core"]}" filter="url(#starGlow)"/>'
        f"</g>"
    )

    contrib_label = "CONTRIBUTIONS" if data.get("contributions_is_graphql") else "RECENT EVENTS"
    contrib_sub = "LAST YEAR" if data.get("contributions_is_graphql") else "PUBLIC FEED"
    items = [
        ("REPOS", "PUBLIC", str(data["public_repos"]), t["sapphire"], 58, 134),
        ("STARS", "TOTAL", str(data["stars"]), t["gold"], 238, 134),
        ("FOLLOWERS", "ACCOUNT", str(data["followers"]), t["violet"], 58, 198),
        (contrib_label, contrib_sub, str(data["contributions"]), t["silver"], 238, 198),
    ]
    medallions = []
    for idx, (lbl, sub, val, col, cx, cy) in enumerate(items):
        r = 22
        medallions.append(
            f'<g transform="translate({cx},{cy})">'
            f'<g class="orbit-cw" style="animation-delay:{idx * 0.8:.1f}s">'
            f'<circle r="{r + 4}" fill="none" stroke="{t["gold_dim"]}" stroke-width="0.7" stroke-dasharray="2 3" opacity="0.75"/>'
            f"</g>"
            f'<circle r="{r}" fill="{t["bg_start"]}" fill-opacity="0.75" stroke="{col}" stroke-width="1.3"/>'
            f'<text y="5.5" class="stat-val" text-anchor="middle" fill="{t["text_primary"]}">{html.escape(val)}</text>'
            f'<text x="34" y="-3" class="stat-label" fill="{t["gold"]}">{html.escape(lbl)}</text>'
            f'<text x="34" y="10" class="stat-sub" fill="{t["text_muted"]}">{html.escape(sub)}</text>'
            f"</g>"
        )

    body = f"""
  <g transform="translate(26, 44)">
    <text x="0" y="0" class="eyebrow" fill="{t['gold']}">✦  ASTRAL ARCHIVE</text>
    <text x="0" y="30" class="hero" fill="{t['text_primary']}">{html.escape(data['login'])}</text>
  </g>
  {astrolabe}
  <clipPath id="divClip"><rect x="26" y="94" width="{w - 52}" height="4"/></clipPath>
  <line x1="26" y1="96" x2="{w - 26}" y2="96" stroke="{t['gold']}" stroke-width="0.7" opacity="0.45"/>
  <g clip-path="url(#divClip)"><rect class="glint" x="26" y="95" width="110" height="2" fill="url(#shimmerGrad)"/></g>
  {"".join(medallions)}
"""
    extra_css = (
        f".astro-cw {{ transform-origin: {ax}px {ay}px; animation: spinCW 50s linear infinite; }}"
        f".astro-ccw {{ transform-origin: {ax}px {ay}px; animation: spinCCW 80s linear infinite; }}"
    )
    return wrap_card(w, h, f"Overview for {data['login']}", t, body, extra_css)


def render_heatmap_card(data: dict[str, Any], theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = CARD_W, 240
    cols = data["weeks"][-26:]
    cell = 11
    gap = 3
    grid_w = len(cols) * (cell + gap) - gap
    grid_x = (w - grid_w) / 2.0
    grid_y = 86.0

    month_labels: list[str] = []
    last_month = ""
    for wi, week in enumerate(cols):
        days = week.get("contributionDays", [])
        if not days:
            continue
        date_str = days[0].get("date", "")
        if len(date_str) >= 7:
            ym = date_str[:7]
            if ym != last_month:
                try:
                    m_name = dt.date.fromisoformat(date_str).strftime("%b")
                except ValueError:
                    m_name = ym[5:7]
                mx = grid_x + wi * (cell + gap)
                month_labels.append(
                    f'<text x="{mx:.1f}" y="{grid_y - 10:.1f}" class="month-label" fill="{t["text_muted"]}">{m_name}</text>'
                )
                last_month = ym

    cells = []
    for wi, week in enumerate(cols):
        days = week.get("contributionDays", [])
        for di, day in enumerate(days[:7]):
            count = int(day.get("contributionCount", 0))
            cx = grid_x + wi * (cell + gap)
            cy = grid_y + di * (cell + gap)
            color = heat_color(count, t)
            title = html.escape(f"{day.get('date', '')}: {count}")
            if count >= 8:
                delay = f"{((wi + di) % 6) * 0.6:.1f}s"
                cells.append(
                    f'<rect class="cell-pulse" style="animation-delay:{delay}" '
                    f'x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="2.5" fill="{color}">'
                    f"<title>{title}</title></rect>"
                )
            else:
                cells.append(
                    f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="2.5" fill="{color}">'
                    f"<title>{title}</title></rect>"
                )

    legend_colors = [t["heat_0"], t["heat_1"], t["heat_2"], t["heat_3"], t["heat_4"]]
    legend = "".join(
        f'<rect x="{w - 118 + i * 12:.1f}" y="27" width="9" height="9" rx="2" fill="{c}"/>'
        for i, c in enumerate(legend_colors)
    )
    title = "Contributions · 26W" if data.get("contributions_is_graphql") else "Public Activity · 26W"

    body = f"""
  <text x="26" y="36" class="section" fill="{t['gold']}">✦  {html.escape(title)}</text>
  <text x="{w - 125}" y="35" class="stat-sub" text-anchor="end" fill="{t['text_muted']}">LESS</text>
  {legend}
  <text x="{w - 26}" y="35" class="stat-sub" text-anchor="end" fill="{t['text_muted']}">MORE</text>
  <line x1="26" y1="48" x2="{w - 26}" y2="48" stroke="{t['grid_line']}" stroke-width="0.8"/>
  {"".join(month_labels)}
  {"".join(cells)}
  <text x="{w / 2}" y="216" class="footer" text-anchor="middle" fill="{t['text_muted']}">UPDATED {html.escape(data['updated_at'])}  ·  PUBLIC DATA</text>
"""
    return wrap_card(w, h, title, t, body)


def render_languages_card(data: dict[str, Any], theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = CARD_W, 214
    items = data["languages"][:5] if data["languages"] else [{"name": "None", "pct": 0.0}]
    rows = []
    for i, lang in enumerate(items):
        ry = 68 + i * 28
        col = LANG_COLORS[i % len(LANG_COLORS)]
        bar_x, bar_w = 130, 184
        fill_w = max(4.0, bar_w * min(100.0, float(lang["pct"])) / 100.0) if lang["pct"] > 0 else 0
        name = str(lang["name"])
        if len(name) > 12:
            name = name[:11] + "…"
        rows.append(
            f'<g transform="translate(26, {ry})">'
            f'<path d="{star_path(4, 5, 4.2, 1.2)}" fill="{col}"/>'
            f'<text x="16" y="9" class="row-text" fill="{t["text_primary"]}">{html.escape(name)}</text>'
            f'<rect x="{bar_x}" y="1.5" width="{bar_w}" height="8" rx="4" fill="{t["bar_bg"]}"/>'
            f'<rect x="{bar_x}" y="1.5" width="{fill_w:.1f}" height="8" rx="4" fill="{col}"/>'
            f'<circle class="twinkle" style="animation-delay:{i * 0.5:.1f}s" cx="{bar_x + fill_w:.1f}" cy="5.5" r="2.7" fill="{t["star_core"]}"/>'
            f'<text x="{w - 52}" y="9" class="row-mono" text-anchor="end" fill="{t["text_secondary"]}">{lang["pct"]:.1f}%</text>'
            f"</g>"
        )

    body = f"""
  <text x="26" y="36" class="section" fill="{t['gold']}">◈  Languages</text>
  <line x1="26" y1="48" x2="{w - 26}" y2="48" stroke="{t['grid_line']}" stroke-width="0.8"/>
  {"".join(rows)}
"""
    return wrap_card(w, h, "Languages", t, body)


def render_activity_card(data: dict[str, Any], theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = CARD_W, 214
    activities = data.get("activities", [])
    rows = []
    if not activities:
        rows.append(
            f'<text x="26" y="82" class="row-text" fill="{t["text_muted"]}">No public activity in the last 28 days.</text>'
        )
    else:
        for i, act in enumerate(activities[:5]):
            ry = 68 + i * 28
            label = act["label"]
            if len(label) > 22:
                label = label[:21] + "…"
            repo = act["repo"]
            if len(repo) > 15:
                repo = repo[:14] + "…"
            rows.append(
                f'<g transform="translate(26, {ry})">'
                f'<text x="0" y="9" class="row-text" fill="{t["gold"]}">{html.escape(act["glyph"])}</text>'
                f'<text x="16" y="9" class="row-text" fill="{t["text_primary"]}">{html.escape(label)}</text>'
                f'<text x="{w - 98}" y="9" class="row-repo" text-anchor="end" fill="{t["violet"]}">{html.escape(repo)}</text>'
                f'<text x="{w - 52}" y="9" class="row-mono" text-anchor="end" fill="{t["text_muted"]}">{html.escape(act["date"])}</text>'
                f"</g>"
            )

    body = f"""
  <text x="26" y="36" class="section" fill="{t['gold']}">✧  Recent Activity · 28 Days</text>
  <line x1="26" y1="48" x2="{w - 26}" y2="48" stroke="{t['grid_line']}" stroke-width="0.8"/>
  {"".join(rows)}
"""
    return wrap_card(w, h, "Recent Activity", t, body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate modular Astral Archive SVG cards.")
    parser.add_argument("--user", default=USER, help="GitHub username")
    parser.add_argument("--out-dir", default="dist", help="Output directory for SVG files")
    parser.add_argument("--demo", action="store_true", help="Render using sample data without network")
    args = parser.parse_args()

    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("METRICS_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    data = demo_data(args.user) if args.demo else fetch_github_data(args.user, token)

    renderers = {
        "overview": render_overview_card,
        "heatmap": render_heatmap_card,
        "languages": render_languages_card,
        "activity": render_activity_card,
    }
    for card_name, fn in renderers.items():
        for theme_name in ("dark", "light"):
            target = out_dir / f"card-{card_name}-{theme_name}.svg"
            target.write_text(fn(data, theme_name), encoding="utf-8")
            print(f"Generated {target}")


if __name__ == "__main__":
    main()

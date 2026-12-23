#!/usr/bin/env python3
"""Generate Astral Archive themed SVG metrics (v5).

Balanced, readable layout with understated labels, clean aligned heatmap grid,
proper 'Other' language aggregation (always sums to ~100%), UTC+0 timestamps,
honest stat medallions (no fake progress arcs), and smooth CSS animations.
Uses only the Python standard library.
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
        "bg_start": "#080a13",
        "bg_mid": "#0e1224",
        "bg_end": "#14182e",
        "panel_fill": "#12162a",
        "panel_opacity": "0.84",
        "gold": "#d8ba7d",
        "gold_soft": "#9e8452",
        "gold_dim": "#594b33",
        "silver": "#c9d0ed",
        "text_primary": "#eef0fb",
        "text_secondary": "#a9b0d1",
        "text_muted": "#727a9e",
        "violet": "#a78bfa",
        "sapphire": "#6da0ff",
        "star_core": "#ffffff",
        "petal": "#b9a7f2",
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
        "bg_start": "#f9f8fd",
        "bg_mid": "#f2effa",
        "bg_end": "#e9e5f5",
        "panel_fill": "#ffffff",
        "panel_opacity": "0.88",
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
        "petal": "#9f8ad9",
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


def _headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "AstralArchive-Metrics/5.0",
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
    """Aggregate language counts into at most `max_rows` items, folding tail into 'Other'."""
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
            {
                "Python": 5,
                "TypeScript": 3,
                "C#": 2,
                "Shell": 1,
                "HTML": 1,
                "CSS": 1,
                "Dockerfile": 1,
            },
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
        f'fill="none" stroke="{color}" stroke-width="1.05" stroke-linecap="round">'
        f'<path d="M 0 30 C 0 12, 7 4, 22 0 L 40 0"/>'
        f'<path d="M 0 19 C 7 19, 12 12, 12 0"/>'
        f'<circle cx="16.5" cy="16.5" r="1.5" fill="{color}" stroke="none"/>'
        f"</g>"
    )


def build_header_astrolabe(cx: float, cy: float, t: dict[str, str]) -> str:
    ticks = []
    for i in range(24):
        rad = math.radians(i * 15 - 90)
        r_in = 34 if i % 3 == 0 else 38
        ticks.append(
            f'<line x1="{cx + math.cos(rad)*r_in:.1f}" y1="{cy + math.sin(rad)*r_in:.1f}" '
            f'x2="{cx + math.cos(rad)*42:.1f}" y2="{cy + math.sin(rad)*42:.1f}" '
            f'stroke="{t["gold"]}" stroke-width="{"1.0" if i % 3 == 0 else "0.6"}" opacity="0.72"/>'
        )
    return (
        f'<g>'
        f'<circle cx="{cx}" cy="{cy}" r="45" fill="{t["panel_fill"]}" fill-opacity="0.45" stroke="{t["gold"]}" stroke-width="1.3"/>'
        f'<g class="ring-reverse">'
        f'<circle cx="{cx}" cy="{cy}" r="33" fill="none" stroke="{t["gold_soft"]}" stroke-width="0.75" stroke-dasharray="4 3" opacity="0.82"/>'
        f"</g>"
        f'{"".join(ticks)}'
        f'<g class="astrolabe-spin">'
        f'<circle cx="{cx}" cy="{cy}" r="24" fill="none" stroke="{t["violet"]}" stroke-width="0.85" stroke-dasharray="2 4" opacity="0.82"/>'
        f'<line x1="{cx - 32}" y1="{cy}" x2="{cx + 32}" y2="{cy}" stroke="{t["gold"]}" stroke-width="0.6" opacity="0.5"/>'
        f'<line x1="{cx}" y1="{cy - 32}" x2="{cx}" y2="{cy + 32}" stroke="{t["gold"]}" stroke-width="0.6" opacity="0.5"/>'
        f'<circle cx="{cx}" cy="{cy - 24}" r="2.3" fill="{t["gold"]}"/>'
        f'<circle cx="{cx + 24}" cy="{cy}" r="1.7" fill="{t["sapphire"]}"/>'
        f"</g>"
        f'<ellipse cx="{cx}" cy="{cy}" rx="56" ry="15" transform="rotate(-22 {cx} {cy})" fill="none" stroke="{t["gold"]}" stroke-width="0.9" opacity="0.65"/>'
        f'<ellipse cx="{cx}" cy="{cy}" rx="48" ry="12" transform="rotate(28 {cx} {cy})" fill="none" stroke="{t["silver"]}" stroke-width="0.7" opacity="0.45"/>'
        f'<path class="pulse-star" d="{star_path(cx, cy, 8.8, 2.2)}" fill="{t["star_core"]}" filter="url(#starGlow)"/>'
        f"</g>"
    )


def build_stat_medallion(
    cx: float, cy: float, label: str, sublabel: str, value: str, accent: str, idx: int, t: dict[str, str]
) -> str:
    r = 27
    delay = f"{idx * 0.7:.1f}s"
    return (
        f'<g transform="translate({cx:.1f}, {cy:.1f})">'
        f'<g class="medallion-orbit" style="animation-delay:{delay}">'
        f'<circle r="{r + 5}" fill="none" stroke="{t["gold_dim"]}" stroke-width="0.75" stroke-dasharray="2 4" opacity="0.72"/>'
        f"</g>"
        f'<circle r="{r}" fill="{t["bg_mid"]}" fill-opacity="0.74" stroke="{accent}" stroke-width="1.35" stroke-opacity="0.88"/>'
        f'<line x1="0" y1="{-r - 2}" x2="0" y2="{-r + 3}" stroke="{t["gold"]}" stroke-width="1"/>'
        f'<line x1="0" y1="{r - 3}" x2="0" y2="{r + 2}" stroke="{t["gold"]}" stroke-width="1"/>'
        f'<line x1="{-r - 2}" y1="0" x2="{-r + 3}" y2="0" stroke="{t["gold"]}" stroke-width="1"/>'
        f'<line x1="{r - 3}" y1="0" x2="{r + 2}" y2="0" stroke="{t["gold"]}" stroke-width="1"/>'
        f'<text y="5" class="gauge-val" text-anchor="middle" fill="{t["text_primary"]}">{html.escape(value)}</text>'
        f'<text x="42" y="-3" class="gauge-label" fill="{t["gold"]}">{html.escape(label)}</text>'
        f'<text x="42" y="11" class="gauge-sub" fill="{t["text_muted"]}">{html.escape(sublabel)}</text>'
        f"</g>"
    )


def build_languages_panel(x: float, y: float, w: float, h: float, langs: list[dict[str, Any]], t: dict[str, str]) -> str:
    rows = []
    items = langs[:5] if langs else [{"name": "None", "pct": 0.0}]
    for i, lang in enumerate(items):
        ry = 56 + i * 28
        col = LANG_COLORS[i % len(LANG_COLORS)]
        bar_w = 180
        fill_w = max(4.0, bar_w * min(100.0, float(lang["pct"])) / 100.0) if lang["pct"] > 0 else 0
        bar_x = 120
        name = str(lang["name"])
        if len(name) > 12:
            name = name[:11] + "…"
        rows.append(
            f'<g transform="translate(20, {ry})">'
            f'<path d="{star_path(4, 5, 4.2, 1.2)}" fill="{col}"/>'
            f'<text x="15" y="9" class="row-text" fill="{t["text_primary"]}">{html.escape(name)}</text>'
            f'<rect x="{bar_x}" y="1.5" width="{bar_w}" height="7" rx="3.5" fill="{t["bar_bg"]}"/>'
            f'<rect class="bar-glow" style="animation-delay:{i * 0.45:.2f}s" x="{bar_x}" y="1.5" width="{fill_w:.1f}" height="7" rx="3.5" fill="{col}"/>'
            f'<circle class="twinkle" style="animation-delay:{i * 0.5:.2f}s" cx="{bar_x + fill_w:.1f}" cy="5" r="2.6" fill="{t["star_core"]}"/>'
            f'<text x="{w - 40:.1f}" y="9" class="row-mono" text-anchor="end" fill="{t["text_secondary"]}">{lang["pct"]:.1f}%</text>'
            f"</g>"
        )
    return (
        f'<g transform="translate({x:.1f}, {y:.1f})">'
        f'<rect width="{w:.1f}" height="{h:.1f}" rx="10" fill="{t["panel_fill"]}" fill-opacity="{t["panel_opacity"]}" stroke="{t["gold_soft"]}" stroke-width="0.9" stroke-opacity="0.62"/>'
        f'<text x="20" y="28" class="section" fill="{t["gold"]}">◈  Languages</text>'
        f'<line x1="20" y1="38" x2="{w - 20:.1f}" y2="38" stroke="{t["grid_line"]}" stroke-width="0.8"/>'
        f'{"".join(rows)}'
        f"</g>"
    )


def build_activities_panel(x: float, y: float, w: float, h: float, activities: list[dict[str, str]], t: dict[str, str]) -> str:
    rows = []
    if not activities:
        rows.append(
            f'<text x="20" y="64" class="row-text" fill="{t["text_muted"]}">No public activity in the last 28 days.</text>'
        )
    else:
        for i, act in enumerate(activities[:5]):
            ry = 56 + i * 28
            label = act["label"]
            if len(label) > 21:
                label = label[:20] + "…"
            repo = act["repo"]
            if len(repo) > 15:
                repo = repo[:14] + "…"
            rows.append(
                f'<g transform="translate(20, {ry})">'
                f'<text x="0" y="9" class="glyph" fill="{t["gold"]}">{html.escape(act["glyph"])}</text>'
                f'<text x="16" y="9" class="row-text" fill="{t["text_primary"]}">{html.escape(label)}</text>'
                f'<text x="{w - 86:.1f}" y="9" class="row-repo" text-anchor="end" fill="{t["violet"]}">{html.escape(repo)}</text>'
                f'<text x="{w - 40:.1f}" y="9" class="row-mono" text-anchor="end" fill="{t["text_muted"]}">{html.escape(act["date"])}</text>'
                f"</g>"
            )
    return (
        f'<g transform="translate({x:.1f}, {y:.1f})">'
        f'<rect width="{w:.1f}" height="{h:.1f}" rx="10" fill="{t["panel_fill"]}" fill-opacity="{t["panel_opacity"]}" stroke="{t["gold_soft"]}" stroke-width="0.9" stroke-opacity="0.62"/>'
        f'<text x="20" y="28" class="section" fill="{t["gold"]}">✧  Recent Activity · 28 Days</text>'
        f'<line x1="20" y1="38" x2="{w - 20:.1f}" y2="38" stroke="{t["grid_line"]}" stroke-width="0.8"/>'
        f'{"".join(rows)}'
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


def build_heatmap_panel(
    x: float, y: float, w: float, h: float, weeks: list[dict[str, Any]], is_graphql: bool, t: dict[str, str]
) -> str:
    """Clean, strictly aligned 26-week contribution heatmap with month labels & subtle peak pulse."""
    cols = weeks[-26:]
    cell = 15
    gap = 6
    grid_w = len(cols) * (cell + gap) - gap
    grid_x = (w - grid_w) / 2.0
    grid_y = 64.0

    # Month labels placed cleanly above the first week of each month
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

    cells_svg: list[str] = []
    for wi, week in enumerate(cols):
        days = week.get("contributionDays", [])
        for di, day in enumerate(days[:7]):
            count = int(day.get("contributionCount", 0))
            date_str = day.get("date", "")
            cx = grid_x + wi * (cell + gap)
            cy = grid_y + di * (cell + gap)
            color = heat_color(count, t)
            title = html.escape(f"{date_str}: {count}")
            if count >= 8:
                delay = f"{((wi + di) % 6) * 0.6:.1f}s"
                cells_svg.append(
                    f'<rect class="cell-pulse" style="animation-delay:{delay}" '
                    f'x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="3.5" fill="{color}">'
                    f"<title>{title}</title></rect>"
                )
            else:
                cells_svg.append(
                    f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell}" height="{cell}" rx="3.5" fill="{color}">'
                    f"<title>{title}</title></rect>"
                )

    legend_colors = [t["heat_0"], t["heat_1"], t["heat_2"], t["heat_3"], t["heat_4"]]
    legend_svg = "".join(
        f'<rect x="{w - 134 + i * 14:.1f}" y="19" width="10" height="10" rx="2.5" fill="{c}"/>'
        for i, c in enumerate(legend_colors)
    )
    title = "Contributions · Last 26 Weeks" if is_graphql else "Public Activity · Last 26 Weeks"

    return (
        f'<g transform="translate({x:.1f}, {y:.1f})">'
        f'<rect width="{w:.1f}" height="{h:.1f}" rx="10" fill="{t["panel_fill"]}" fill-opacity="{t["panel_opacity"]}" stroke="{t["gold_soft"]}" stroke-width="0.9" stroke-opacity="0.62"/>'
        f'<text x="20" y="28" class="section" fill="{t["gold"]}">✦  {html.escape(title)}</text>'
        f'<text x="{w - 142:.1f}" y="28" class="row-mono" text-anchor="end" fill="{t["text_muted"]}">LESS</text>'
        f'{legend_svg}'
        f'<text x="{w - 20:.1f}" y="28" class="row-mono" text-anchor="end" fill="{t["text_muted"]}">MORE</text>'
        f'<line x1="20" y1="38" x2="{w - 20:.1f}" y2="38" stroke="{t["grid_line"]}" stroke-width="0.8"/>'
        f'{"".join(month_labels)}'
        f'{"".join(cells_svg)}'
        f"</g>"
    )


def render_svg(data: dict[str, Any], theme_name: str) -> str:
    t = THEMES[theme_name]
    w, h = 860, 682

    ambient_stars = [
        (64, 42, 4.8, 1.2, "0.2s"),
        (690, 38, 3.6, 0.9, "1.3s"),
        (824, 96, 3.2, 0.8, "2.1s"),
        (56, 646, 4.0, 1.0, "0.7s"),
        (808, 644, 4.4, 1.1, "1.8s"),
        (430, 26, 3.0, 0.7, "0.9s"),
    ]
    star_svgs = "".join(
        f'<path class="twinkle" style="animation-delay:{d}" d="{star_path(sx, sy, o, inn)}" fill="{t["gold"]}"/>'
        for sx, sy, o, inn, d in ambient_stars
    )
    petals = [
        (34, 212, -25, 0.95, "0s"),
        (826, 336, 32, 0.9, "2.5s"),
        (32, 520, 18, 0.8, "5.0s"),
    ]
    petal_svgs = "".join(
        f'<g class="petal-drift" style="animation-delay:{d}">'
        f'<path transform="translate({px},{py}) rotate({rot}) scale({sc})" '
        f'd="M 0 -7 C 5 -2, 5 4, 0 8 C -5 4, -5 -2, 0 -7 Z" fill="{t["petal"]}" opacity="0.52"/>'
        f"</g>"
        for px, py, rot, sc, d in petals
    )

    contrib_label = "CONTRIBUTIONS" if data.get("contributions_is_graphql") else "RECENT EVENTS"
    contrib_sub = "LAST YEAR" if data.get("contributions_is_graphql") else "PUBLIC FEED"
    stat_defs = [
        ("REPOS", "PUBLIC", str(data["public_repos"]), t["sapphire"]),
        ("STARS", "TOTAL", str(data["stars"]), t["gold"]),
        ("FOLLOWERS", "FOLLOWERS", str(data["followers"]), t["violet"]),
        (contrib_label, contrib_sub, str(data["contributions"]), t["silver"]),
    ]
    medallions_svg = "".join(
        build_stat_medallion(84 + i * 194, 166, lbl, sub, val, col, i, t)
        for i, (lbl, sub, val, col) in enumerate(stat_defs)
    )

    header_emblem = build_header_astrolabe(760, 74, t)
    langs_panel = build_languages_panel(40, 218, 382, 190, data["languages"], t)
    acts_panel = build_activities_panel(438, 218, 382, 190, data.get("activities", []), t)
    heatmap_panel = build_heatmap_panel(
        40, 422, 780, 224, data["weeks"], bool(data.get("contributions_is_graphql")), t
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="Profile metrics for {html.escape(data['login'])}">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['bg_start']}"/>
      <stop offset="52%" stop-color="{t['bg_mid']}"/>
      <stop offset="100%" stop-color="{t['bg_end']}"/>
    </linearGradient>
    <radialGradient id="topGlow" cx="86%" cy="12%" r="42%">
      <stop offset="0%" stop-color="{t['violet']}" stop-opacity="{t['glow_opacity']}"/>
      <stop offset="55%" stop-color="{t['gold']}" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="{t['bg_end']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="botGlow" cx="18%" cy="88%" r="40%">
      <stop offset="0%" stop-color="{t['sapphire']}" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="{t['bg_end']}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="shimmerGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t['gold']}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t['star_core']}" stop-opacity="0.9"/>
      <stop offset="100%" stop-color="{t['gold']}" stop-opacity="0"/>
    </linearGradient>
    <filter id="starGlow" x="-60%" y="-60%" width="220%" height="220%">
      <feGaussianBlur stdDeviation="2.6" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>

  <style>
    .eyebrow {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.22em;
    }}
    .hero {{
      font-family: Georgia, "Times New Roman", "Noto Serif", serif;
      font-size: 31px;
      font-weight: 700;
      letter-spacing: 0.04em;
    }}
    .section {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.1em;
      text-transform: uppercase;
    }}
    .gauge-val {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 15.5px;
      font-weight: 700;
    }}
    .gauge-label {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 10px;
      font-weight: 600;
      letter-spacing: 0.11em;
    }}
    .gauge-sub {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 8.5px;
      letter-spacing: 0.08em;
    }}
    .row-text {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 12px;
    }}
    .row-repo {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 10.5px;
    }}
    .row-mono {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 10.8px;
    }}
    .month-label {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 9.5px;
      letter-spacing: 0.04em;
    }}
    .glyph {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 11.5px;
    }}
    .footer {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 9.5px;
      letter-spacing: 0.06em;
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
      0%, 100% {{ opacity: 0.25; }}
      50% {{ opacity: 0.98; }}
    }}
    @keyframes pulseStar {{
      0%, 100% {{ opacity: 0.72; transform: scale(0.92); }}
      50% {{ opacity: 1; transform: scale(1.14); }}
    }}
    @keyframes driftPetal {{
      0%, 100% {{ transform: translateY(0px) translateX(0px); opacity: 0.4; }}
      50% {{ transform: translateY(-9px) translateX(4px); opacity: 0.8; }}
    }}
    @keyframes barGlow {{
      0%, 100% {{ opacity: 0.84; }}
      50% {{ opacity: 1; }}
    }}
    @keyframes cellPulse {{
      0%, 100% {{ opacity: 0.82; }}
      50% {{ opacity: 1; }}
    }}
    @keyframes glintSweep {{
      0% {{ transform: translateX(-180px); opacity: 0; }}
      15% {{ opacity: 0.9; }}
      85% {{ opacity: 0.9; }}
      100% {{ transform: translateX(760px); opacity: 0; }}
    }}
    .astrolabe-spin {{
      transform-origin: 760px 74px;
      animation: spinCW 55s linear infinite;
    }}
    .ring-reverse {{
      transform-origin: 760px 74px;
      animation: spinCCW 90s linear infinite;
    }}
    .medallion-orbit {{
      animation: spinCW 42s linear infinite;
    }}
    .pulse-star {{
      transform-origin: 760px 74px;
      animation: pulseStar 3.8s ease-in-out infinite;
    }}
    .twinkle {{
      animation: twinkle 4.0s ease-in-out infinite;
    }}
    .petal-drift {{
      animation: driftPetal 8.5s ease-in-out infinite;
    }}
    .bar-glow {{
      animation: barGlow 3.6s ease-in-out infinite;
    }}
    .cell-pulse {{
      animation: cellPulse 3.4s ease-in-out infinite;
    }}
    .glint {{
      animation: glintSweep 7.5s ease-in-out infinite;
    }}
    @media (prefers-reduced-motion: reduce) {{
      .astrolabe-spin, .ring-reverse, .medallion-orbit,
      .pulse-star, .twinkle, .petal-drift, .bar-glow,
      .cell-pulse, .glint {{
        animation: none !important;
      }}
    }}
  </style>

  <!-- Canvas -->
  <rect width="{w}" height="{h}" rx="16" fill="url(#bgGrad)"/>
  <rect width="{w}" height="{h}" rx="16" fill="url(#topGlow)"/>
  <rect width="{w}" height="{h}" rx="16" fill="url(#botGlow)"/>

  <!-- Outer filigree archival frame -->
  <rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="10" fill="none" stroke="{t['gold']}" stroke-width="0.95" opacity="0.48"/>
  <rect x="20" y="20" width="{w - 40}" height="{h - 40}" rx="6" fill="none" stroke="{t['gold_soft']}" stroke-width="0.6" opacity="0.35"/>
  {filigree_corner(12, 12, 1, 1, t['gold'])}
  {filigree_corner(w - 12, 12, -1, 1, t['gold'])}
  {filigree_corner(12, h - 12, 1, -1, t['gold'])}
  {filigree_corner(w - 12, h - 12, -1, -1, t['gold'])}
  <path d="{star_path(w / 2, 12, 5.8, 1.7)}" fill="{t['gold']}"/>
  <path d="{star_path(w / 2, h - 12, 5.8, 1.7)}" fill="{t['gold']}"/>
  {star_svgs}
  {petal_svgs}

  <!-- Header -->
  <g transform="translate(42, 58)">
    <text x="0" y="0" class="eyebrow" fill="{t['gold']}">✦  ASTRAL ARCHIVE</text>
    <text x="0" y="38" class="hero" fill="{t['text_primary']}">{html.escape(data['login'])}</text>
  </g>
  {header_emblem}

  <!-- Animated shimmer divider -->
  <clipPath id="dividerClip">
    <rect x="40" y="120" width="780" height="4"/>
  </clipPath>
  <line x1="40" y1="122" x2="820" y2="122" stroke="{t['gold']}" stroke-width="0.7" opacity="0.42"/>
  <g clip-path="url(#dividerClip)">
    <rect class="glint" x="40" y="121" width="140" height="2" fill="url(#shimmerGrad)"/>
  </g>
  <path d="{star_path(430, 122, 4.2, 1.2)}" fill="{t['gold']}"/>

  <!-- Horizontal row of 4 celestial medallions (no arbitrary max) -->
  {medallions_svg}

  <!-- Balanced two-column middle panels -->
  {langs_panel}
  {acts_panel}

  <!-- Clean aligned 26-week contribution heatmap -->
  {heatmap_panel}

  <!-- UTC+0 footer -->
  <text x="430" y="664" class="footer" text-anchor="middle" fill="{t['text_muted']}" opacity="0.82">UPDATED {html.escape(data['updated_at'])}  ·  PUBLIC DATA</text>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Astral Archive SVG metrics.")
    parser.add_argument("--user", default=USER, help="GitHub username")
    parser.add_argument("--out-dir", default="dist", help="Output directory for SVG files")
    parser.add_argument("--demo", action="store_true", help="Render using sample data without network")
    args = parser.parse_args()

    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("METRICS_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    data = demo_data(args.user) if args.demo else fetch_github_data(args.user, token)

    for theme_name in ("dark", "light"):
        svg = render_svg(data, theme_name)
        target = out_dir / f"metrics-{theme_name}.svg"
        target.write_text(svg, encoding="utf-8")
        print(f"Generated {target}")


if __name__ == "__main__":
    main()

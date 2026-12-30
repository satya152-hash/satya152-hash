#!/usr/bin/env python3
"""
Self-hosted GitHub Profile Telemetry SVG generator.
Uses ONLY Python 3 standard library — zero external packages, zero rate-limited third-party proxies.
Generates assets/telemetry-dark.svg and assets/telemetry-light.svg directly from GitHub's GraphQL API.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.request

USERNAME = os.environ.get("GITHUB_PROFILE_USER", "satya152-hash")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
GRAPHQL_URL = "https://api.github.com/graphql"

QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    repositories(first: 100, privacy: PUBLIC, isFork: false, ownerAffiliations: OWNER) {
      totalCount
      nodes {
        name
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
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

LANG_COLORS = {
    "JavaScript": "#22d3ee",
    "TypeScript": "#38bdf8",
    "Python": "#a78bfa",
    "SCSS": "#f472b6",
    "CSS": "#818cf8",
    "HTML": "#fb923c",
    "Shell": "#34d399",
    "Kotlin": "#c084fc",
    "C": "#60a5fa",
    "C++": "#60a5fa",
}


def fetch_metrics_from_api() -> dict:
    if not TOKEN:
        raise RuntimeError("GITHUB_TOKEN is required to query GitHub GraphQL API.")
    payload = json.dumps({"query": QUERY, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": f"{USERNAME}-telemetry-bot",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data


def compute_streaks(days: list[dict]) -> tuple[int, int]:
    """Return (current_streak, longest_streak) from chronological contribution days."""
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    current = 0
    # Allow today (last entry) to be 0 if user hasn't committed yet today UTC
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1

    return current, longest


def compute_stats(raw: dict) -> dict:
    user = raw["data"]["user"]
    repos = user["repositories"]["nodes"]
    public_repo_count = user["repositories"]["totalCount"]
    total_stars = sum(r.get("stargazerCount", 0) for r in repos)
    total_forks = sum(r.get("forkCount", 0) for r in repos)
    contrib = user["contributionsCollection"]
    cal = contrib["contributionCalendar"]
    total_contributions = cal["totalContributions"]

    all_days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    all_days.sort(key=lambda x: x["date"])
    current_streak, longest_streak = compute_streaks(all_days)

    # Last 12 weeks totals for pulse graph
    weeks = cal["weeks"][-12:]
    weekly_totals = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in weeks]

    # Language byte aggregation across public non-fork repos
    lang_bytes: dict[str, int] = {}
    for repo in repos:
        for edge in repo.get("languages", {}).get("edges", []):
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + int(edge["size"])

    total_bytes = sum(lang_bytes.values()) or 1
    top_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5]
    langs = [
        {
            "name": name,
            "pct": (size / total_bytes) * 100.0,
            "color": LANG_COLORS.get(name, "#94a3b8"),
        }
        for name, size in top_langs
    ]

    created_dt = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    joined = created_dt.strftime("%b %Y")
    updated = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    return {
        "total_contributions": total_contributions,
        "commits": contrib["totalCommitContributions"],
        "prs": contrib["totalPullRequestContributions"],
        "issues": contrib["totalIssueContributions"],
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "public_repos": public_repo_count,
        "stars": total_stars,
        "forks": total_forks,
        "joined": joined,
        "updated": updated,
        "langs": langs,
        "weekly_totals": weekly_totals,
    }


def render_svg(stats: dict, theme: str) -> str:
    dark = theme == "dark"
    bg1 = "#070a14" if dark else "#f8fafc"
    bg2 = "#0d1324" if dark else "#eef2ff"
    card = "#0b1120" if dark else "#ffffff"
    border = "#1e293b" if dark else "#cbd5e1"
    divider = "#1e293b" if dark else "#e2e8f0"
    title_c = "#f8fafc" if dark else "#0f172a"
    text_c = "#cbd5e1" if dark else "#334155"
    muted_c = "#64748b" if dark else "#64748b"
    track_c = "#162036" if dark else "#e2e8f0"
    accent_a = "#8b5cf6" if dark else "#6d28d9"
    accent_b = "#22d3ee" if dark else "#0284c7"
    accent_c = "#34d399" if dark else "#059669"

    # Streak ring geometry (r=44 -> circumference=276.46)
    circ = 276.46
    # Visual cap at 30 days for a full glowing ring when building streaks
    ratio = min(1.0, max(0.06 if stats["current_streak"] > 0 else 0.0, stats["current_streak"] / 30.0))
    dash = circ * ratio

    # Language stacked bar (width=272)
    bar_w = 272.0
    x_cursor = 0.0
    stacked_rects = []
    lang_rows = []
    for i, lang in enumerate(stats["langs"]):
        seg_w = max(4.0, (lang["pct"] / 100.0) * bar_w)
        if i == len(stats["langs"]) - 1:
            seg_w = max(0.0, bar_w - x_cursor)
        stacked_rects.append(
            f'<rect x="{x_cursor:.1f}" y="0" width="{seg_w:.1f}" height="10" fill="{lang["color"]}"/>'
        )
        x_cursor += seg_w
        ry = 30 + i * 19
        name_esc = html.escape(lang["name"])
        lang_rows.append(
            f'<circle cx="6" cy="{ry - 4}" r="4" fill="{lang["color"]}"/>'
            f'<text x="18" y="{ry}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Roboto, Arial, sans-serif" font-size="12" fill="{text_c}">{name_esc}</text>'
            f'<text x="272" y="{ry}" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11.5" font-weight="600" fill="{title_c}">{lang["pct"]:.1f}%</text>'
        )

    # 12-week contribution pulse bars (inside width=888, y baseline=208, max h=28)
    weekly = stats["weekly_totals"]
    max_w = max(weekly) if weekly and max(weekly) > 0 else 1
    bar_count = len(weekly) or 1
    slot = 888.0 / bar_count
    pulse_bars = []
    for i, val in enumerate(weekly):
        bh = 4.0 if val == 0 else max(6.0, (val / max_w) * 28.0)
        bx = 36 + i * slot + 4
        bw = slot - 8
        by = 212 - bh
        fill = track_c if val == 0 else (accent_b if i >= bar_count - 2 else accent_a)
        opacity = "0.55" if val == 0 else "0.95"
        pulse_bars.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{fill}" fill-opacity="{opacity}"/>'
        )

    updated_esc = html.escape(stats["updated"])
    joined_esc = html.escape(stats["joined"])

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="960" height="248" viewBox="0 0 960 248" fill="none" role="img" aria-label="Live GitHub Telemetry for {USERNAME}">
  <defs>
    <linearGradient id="tbg-{theme}" x1="0" y1="0" x2="960" y2="248" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="{bg1}"/>
      <stop offset="100%" stop-color="{bg2}"/>
    </linearGradient>
    <linearGradient id="tgrad-{theme}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{accent_a}"/>
      <stop offset="55%" stop-color="{accent_b}"/>
      <stop offset="100%" stop-color="{accent_c}"/>
    </linearGradient>
    <linearGradient id="ring-{theme}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{accent_b}"/>
      <stop offset="100%" stop-color="{accent_a}"/>
    </linearGradient>
    <clipPath id="barclip-{theme}">
      <rect x="0" y="0" width="272" height="10" rx="5"/>
    </clipPath>
  </defs>

  <rect x="0.75" y="0.75" width="958.5" height="246.5" rx="16" fill="url(#tbg-{theme})" stroke="{border}" stroke-width="1.5"/>
  <rect x="24" y="0" width="912" height="2.5" rx="1.25" fill="url(#tgrad-{theme})"/>

  <!-- Section dividers -->
  <line x1="296" y1="24" x2="296" y2="156" stroke="{divider}" stroke-width="1"/>
  <line x1="628" y1="24" x2="628" y2="156" stroke="{divider}" stroke-width="1"/>
  <line x1="36" y1="168" x2="924" y2="168" stroke="{divider}" stroke-width="1"/>

  <!-- Panel 1: Streak Ring -->
  <g transform="translate(36, 26)">
    <text x="0" y="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10.5" font-weight="700" fill="{accent_b}" letter-spacing="1.2">STREAK ENGINE</text>
    <g transform="translate(64, 72)">
      <circle cx="0" cy="0" r="44" stroke="{track_c}" stroke-width="7" fill="{card}"/>
      <circle cx="0" cy="0" r="44" stroke="url(#ring-{theme})" stroke-width="7" fill="none" stroke-linecap="round"
        stroke-dasharray="{dash:.1f} {circ:.1f}" transform="rotate(-90)"/>
      <text x="0" y="7" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="26" font-weight="800" fill="{title_c}">{stats["current_streak"]}</text>
      <text x="0" y="23" text-anchor="middle" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9" fill="{muted_c}">DAY STREAK</text>
    </g>
    <text x="142" y="50" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="{muted_c}">TOTAL</text>
    <text x="142" y="72" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="22" font-weight="800" fill="{title_c}">{stats["total_contributions"]}</text>
    <text x="142" y="96" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="{muted_c}">LONGEST</text>
    <text x="142" y="116" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="18" font-weight="700" fill="{accent_c}">{stats["longest_streak"]}d</text>
  </g>

  <!-- Panel 2: Account Telemetry -->
  <g transform="translate(324, 26)">
    <text x="0" y="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10.5" font-weight="700" fill="{accent_a}" letter-spacing="1.2">LIVE REPO TELEMETRY</text>

    <rect x="0" y="26" width="132" height="48" rx="10" fill="{card}" stroke="{border}" stroke-width="1"/>
    <text x="14" y="45" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="{muted_c}">PUBLIC REPOS</text>
    <text x="14" y="66" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="20" font-weight="800" fill="{title_c}">{stats["public_repos"]}</text>

    <rect x="146" y="26" width="132" height="48" rx="10" fill="{card}" stroke="{border}" stroke-width="1"/>
    <text x="160" y="45" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="{muted_c}">STARS EARNED</text>
    <text x="160" y="66" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="20" font-weight="800" fill="{accent_b}">{stats["stars"]}</text>

    <rect x="0" y="84" width="132" height="48" rx="10" fill="{card}" stroke="{border}" stroke-width="1"/>
    <text x="14" y="103" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="{muted_c}">COMMITS (1Y)</text>
    <text x="14" y="124" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="20" font-weight="800" fill="{title_c}">{stats["commits"]}</text>

    <rect x="146" y="84" width="132" height="48" rx="10" fill="{card}" stroke="{border}" stroke-width="1"/>
    <text x="160" y="103" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="{muted_c}">SINCE</text>
    <text x="160" y="123" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif" font-size="16" font-weight="700" fill="{accent_c}">{joined_esc}</text>
  </g>

  <!-- Panel 3: Language Composition -->
  <g transform="translate(656, 26)">
    <text x="0" y="10" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10.5" font-weight="700" fill="{accent_c}" letter-spacing="1.2">PUBLIC CODE MIX</text>
    <g transform="translate(0, 22)" clip-path="url(#barclip-{theme})">
      <rect x="0" y="0" width="272" height="10" fill="{track_c}"/>
      {"".join(stacked_rects)}
    </g>
    <g transform="translate(0, 14)">
      {"".join(lang_rows)}
    </g>
  </g>

  <!-- Bottom: 12-Week Activity Pulse -->
  <text x="36" y="185" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" font-weight="700" fill="{muted_c}" letter-spacing="1">12-WEEK ACTIVITY PULSE</text>
  <text x="924" y="185" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" fill="{muted_c}">SELF-HOSTED &#183; AUTO-UPDATED {updated_esc}</text>
  {"".join(pulse_bars)}
  <line x1="36" y1="214" x2="924" y2="214" stroke="{divider}" stroke-width="1"/>
  <text x="36" y="232" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" fill="{muted_c}">ZERO THIRD-PARTY PROXY &#183; GENERATED VIA GITHUB ACTIONS</text>
  <text x="924" y="232" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" fill="{accent_b}">github.com/{html.escape(USERNAME)}</text>
</svg>
'''


def main() -> None:
    out_dir = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path("assets")
    out_dir.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) > 2 and pathlib.Path(sys.argv[2]).exists():
        raw = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8-sig"))
    else:
        raw = fetch_metrics_from_api()

    stats = compute_stats(raw)
    (out_dir / "telemetry-dark.svg").write_text(render_svg(stats, "dark"), encoding="utf-8")
    (out_dir / "telemetry-light.svg").write_text(render_svg(stats, "light"), encoding="utf-8")
    print(f"Generated telemetry SVGs in {out_dir} (contribs={stats['total_contributions']}, streak={stats['current_streak']}, repos={stats['public_repos']})")


if __name__ == "__main__":
    main()

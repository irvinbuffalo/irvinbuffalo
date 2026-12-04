#!/usr/bin/env python3
"""Render public GitHub activity without credentials or private repository access.

The headline and all daily values come from GitHub's anonymous contribution
calendar. Its displayed year is aligned to whole weeks, not necessarily exactly
365 cells. This script preserves that window and checks its sum against GitHub's
headline. It never treats contributions as commits, hours, or delivered features.

Run normally to refresh, or use --input path/to/public-activity.json to validate
and render a previously captured aggregate snapshot without a network request.
Fetch, parse, and validation failures leave the last good output untouched.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.request import Request, urlopen


LOGIN = "irvinbuffalo"
SOURCE_URL = f"https://github.com/users/{LOGIN}/contributions"
PROFILE_URL = f"https://github.com/{LOGIN}"
ROOT = Path(__file__).resolve().parents[1]
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
COUNT_PATTERN = r"(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)"


class CalendarParser(HTMLParser):
    """Read only dated cells, their accessible count labels, and h2 headings."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cells: dict[str, dict] = {}
        self.tooltips: dict[str, str] = {}
        self.headings: list[str] = []
        self._tooltip_id: str | None = None
        self._tooltip_text: list[str] = []
        self._heading_text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if "data-date" in attr:
            if tag != "td" or not attr.get("id") or "data-level" not in attr:
                raise ValueError("Unexpected contribution cell format")
            ident = attr["id"]
            if ident in self.cells:
                raise ValueError("Duplicate contribution cell identifier")
            self.cells[ident] = {
                "date": attr["data-date"],
                "level": int(attr["data-level"]),
            }
        if tag == "tool-tip":
            if self._tooltip_id is not None:
                raise ValueError("Nested contribution tooltips")
            self._tooltip_id = attr.get("for")
            self._tooltip_text = []
        if tag == "h2":
            if self._heading_text is not None:
                raise ValueError("Nested calendar headings")
            self._heading_text = []

    def handle_data(self, text: str) -> None:
        if self._tooltip_id is not None:
            self._tooltip_text.append(text)
        if self._heading_text is not None:
            self._heading_text.append(text)

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip" and self._tooltip_id is not None:
            if self._tooltip_id in self.tooltips:
                raise ValueError("Duplicate contribution tooltip")
            self.tooltips[self._tooltip_id] = " ".join(
                "".join(self._tooltip_text).split()
            )
            self._tooltip_id = None
        if tag == "h2" and self._heading_text is not None:
            self.headings.append(" ".join("".join(self._heading_text).split()))
            self._heading_text = None


def parse_calendar(html: str, retrieved_at: datetime) -> dict:
    parser = CalendarParser()
    parser.feed(html)
    parser.close()
    if parser._tooltip_id is not None or parser._heading_text is not None:
        raise ValueError("Incomplete contribution calendar response")
    headline = re.compile(rf"^({COUNT_PATTERN}) contributions? in the last year$")
    matches = [match for text in parser.headings if (match := headline.fullmatch(text))]
    if len(matches) != 1:
        raise ValueError("Expected one native GitHub yearly contribution headline")
    total = int(matches[0].group(1).replace(",", ""))
    tooltip = re.compile(
        rf"^(No|{COUNT_PATTERN}) contributions? on "
        r"([A-Za-z]+) ([0-9]{1,2})(?:st|nd|rd|th)\.$"
    )
    days = []
    for ident, cell in parser.cells.items():
        match = tooltip.fullmatch(parser.tooltips.get(ident, ""))
        if match is None:
            raise ValueError("A contribution cell has no recognized count label")
        day = date.fromisoformat(cell["date"])
        if match.group(2) != MONTHS[day.month - 1] or int(match.group(3)) != day.day:
            raise ValueError("Contribution tooltip date differs from its cell")
        count = 0 if match.group(1) == "No" else int(match.group(1).replace(",", ""))
        days.append({"date": cell["date"], "count": count, "level": cell["level"]})
    days.sort(key=lambda value: value["date"])
    return validate_snapshot({
        "login": LOGIN,
        "source_url": SOURCE_URL,
        "retrieved_at": retrieved_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "total": total,
        "days": days,
    })


def validate_snapshot(raw: dict) -> dict:
    """Return an allowlisted, reproducible public snapshot; reject partial data."""
    if not isinstance(raw, dict) or raw.get("login") != LOGIN or raw.get("source_url") != SOURCE_URL:
        raise ValueError("Snapshot does not identify the expected public GitHub calendar")
    retrieved = datetime.fromisoformat(raw["retrieved_at"].replace("Z", "+00:00"))
    if retrieved.tzinfo is None:
        raise ValueError("Snapshot timestamp must contain a time zone")
    retrieved = retrieved.astimezone(timezone.utc)
    if retrieved > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("Snapshot timestamp is in the future")
    total = raw["total"]
    if type(total) is not int or total < 0:
        raise ValueError("Headline contribution total must be a nonnegative integer")
    values = raw["days"]
    if not isinstance(values, list) or not 365 <= len(values) <= 372:
        raise ValueError("Unexpected length for GitHub's week-aligned yearly calendar")
    days = []
    for item in values:
        if not isinstance(item, dict):
            raise ValueError("Invalid day record")
        parsed_date = date.fromisoformat(item["date"])
        if parsed_date.isoformat() != item["date"]:
            raise ValueError("Day dates must be canonical ISO dates")
        count, level = item["count"], item["level"]
        if type(count) is not int or count < 0:
            raise ValueError("Day count must be a nonnegative integer")
        if type(level) is not int or not 0 <= level <= 4:
            raise ValueError("Day level must be an integer from zero through four")
        if (count == 0) != (level == 0):
            raise ValueError("Contribution count and heatmap level disagree")
        days.append({"date": parsed_date.isoformat(), "count": count, "level": level})
    dates = [date.fromisoformat(item["date"]) for item in days]
    if len(set(dates)) != len(dates):
        raise ValueError("Duplicate contribution date")
    if any(second - first != timedelta(days=1) for first, second in zip(dates, dates[1:])):
        raise ValueError("Contribution dates must be ordered and contiguous")
    if dates[0].weekday() != 6:
        raise ValueError("Expected GitHub's displayed calendar to begin on Sunday")
    if not 0 <= (retrieved.date() - dates[-1]).days <= 1:
        raise ValueError("Calendar does not end on the retrieval date or previous day")
    if sum(item["count"] for item in days) != total:
        raise ValueError("Daily contribution sum does not match GitHub's headline")
    if raw.get("start_date", days[0]["date"]) != days[0]["date"]:
        raise ValueError("Snapshot start date disagrees with daily data")
    if raw.get("end_date", days[-1]["date"]) != days[-1]["date"]:
        raise ValueError("Snapshot end date disagrees with daily data")
    longest = current = 0
    for item in days:
        current = current + 1 if item["count"] else 0
        longest = max(longest, current)
    return {
        "schema_version": 1,
        "login": LOGIN,
        "source_url": SOURCE_URL,
        "profile_url": PROFILE_URL,
        "retrieved_at": retrieved.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "label": f"{total:,} contributions in the last year",
        "total": total,
        "start_date": days[0]["date"],
        "end_date": days[-1]["date"],
        "displayed_days": len(days),
        "active_days": sum(item["count"] > 0 for item in days),
        "longest_active_run_in_displayed_period": longest,
        "days": days,
    }


def format_date(value: str) -> str:
    day = date.fromisoformat(value)
    return f"{MONTHS[day.month - 1][:3]} {day.day}, {day.year}"


def render_svg(data: dict) -> str:
    total = data["total"]
    active = data["active_days"]
    longest = data["longest_active_run_in_displayed_period"]
    window = f'{format_date(data["start_date"])} – {format_date(data["end_date"])}'
    updated = format_date(data["retrieved_at"][:10])
    title = f"Joel Banta — {total:,} GitHub contributions in the last year"
    description = (
        f"GitHub's public contribution calendar reports {total:,} contributions across "
        f"{active} active days. The longest consecutive active run in this displayed "
        f"period was {longest} days. Displayed window: {window}. Retrieved {updated}. "
        "Contributions include multiple GitHub activity types. This is an activity "
        "record, not a measure of commits, hours, or delivered features."
    )
    # Each rolling digit has a final SVG transform independent of CSS animation.
    # Thus unsupported CSS and reduced-motion both show the correct final value.
    number = f"{total:,}"
    digit_width = min(68.0, 520.0 / max(len(number) - 0.55 * number.count(","), 1))
    font_size = min(104.0, digit_width * 1.6)
    x = 48.0
    definitions, keyframes, digits = [], [], []
    for index, character in enumerate(number):
        if character == ",":
            digits.append(f'<text x="{x:.1f}" y="234" class="hero">,</text>')
            x += digit_width * 0.45
            continue
        target = 10 + int(character)
        distance = target * 124
        clip_id = f"digit-{index}"
        definitions.append(
            f'<clipPath id="{clip_id}"><rect x="{x - 3:.1f}" y="141" '
            f'width="{digit_width + 6:.1f}" height="111"/></clipPath>'
        )
        keyframes.append(
            f'@keyframes roll-{index}{{from{{transform:translateY(0)}}'
            f'to{{transform:translateY(-{distance}px)}}}}'
            f'.roll-{index}{{animation:roll-{index} 1.35s cubic-bezier(.18,.75,.25,1) '
            f'{index * .045:.3f}s 1 both}}'
        )
        strip = "".join(
            f'<text x="{x:.1f}" y="{234 + place * 124}" class="hero">{place % 10}</text>'
            for place in range(target + 1)
        )
        digits.append(
            f'<g clip-path="url(#{clip_id})"><g class="roll-{index}" '
            f'transform="translate(0,-{distance})">{strip}</g></g>'
        )
        x += digit_width
    colors = ["#172532", "#214455", "#2B6D80", "#47A8B6", "#83E1DA"]
    columns = (len(data["days"]) + 6) // 7
    pitch = min(20.0, 1060.0 / columns)
    cell_size = pitch - 4
    calendar_x, calendar_y = 74.0, 380.0
    calendar, month_labels = [], []
    prior_month = None
    for index, day in enumerate(data["days"]):
        parsed = date.fromisoformat(day["date"])
        column, row = divmod(index, 7)
        cx, cy = calendar_x + column * pitch, calendar_y + row * 20
        calendar.append(
            f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cell_size:.1f}" height="16" '
            f'rx="3" fill="{colors[day["level"]]}">'
            f'<title>{day["date"]}: {day["count"]:,} '
            f'{"contribution" if day["count"] == 1 else "contributions"}</title></rect>'
        )
        if parsed.day == 1 and (parsed.year, parsed.month) != prior_month:
            # Omit edge month labels if they would overlap or extend past frame.
            if column < columns - 2:
                month_labels.append(
                    f'<text x="{cx:.1f}" y="365" class="month">{MONTHS[parsed.month - 1][:3]}</text>'
                )
            prior_month = (parsed.year, parsed.month)
    legend = "".join(
        f'<rect x="{1014 + index * 22}" y="544" width="16" height="16" '
        f'rx="3" fill="{color}"/>' for index, color in enumerate(colors)
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="620" viewBox="0 0 1200 620" role="img" aria-labelledby="activity-title activity-description">
<title id="activity-title">{escape(title)}</title>
<desc id="activity-description">{escape(description)}</desc>
<defs>
  <linearGradient id="background" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#0B111B"/><stop offset="1" stop-color="#0E1925"/></linearGradient>
  <radialGradient id="ambient" cx=".95" cy="0" r=".8"><stop stop-color="#266079" stop-opacity=".13"/><stop offset="1" stop-color="#266079" stop-opacity="0"/></radialGradient>
  {"".join(definitions)}
</defs>
<style>
  text{{font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Arial,sans-serif;font-variant-numeric:tabular-nums}}
  .hero{{font-size:{font_size:.1f}px;font-weight:750;fill:#EDF4FA;letter-spacing:-2px}}
  .muted{{fill:#94A8BA}} .month{{fill:#9EB0BF;font-size:15px}}
  .entry{{animation:arrive .75s ease-out .1s 1 both}}
  @keyframes arrive{{from{{opacity:0;transform:translateY(7px)}}to{{opacity:1;transform:translateY(0)}}}}
  {"".join(keyframes)}
  @media(prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style>
<rect x=".5" y=".5" width="1199" height="619" rx="24" fill="url(#background)" stroke="#263646"/>
<rect x="1" y="1" width="1198" height="618" rx="24" fill="url(#ambient)"/>
<rect x="48" y="38" width="5" height="20" rx="2.5" fill="#75D7D2"/>
<text x="67" y="54" fill="#C1D1DF" font-size="19" font-weight="650" letter-spacing="2.2">ENGINEERING ACTIVITY</text>
<text x="1152" y="53" text-anchor="end" fill="#96ACBF" font-size="17">@{LOGIN}</text>
<line x1="48" y1="78" x2="1152" y2="78" stroke="#263646"/>
<text x="48" y="124" fill="#D5E2EC" font-size="23" font-weight="550">Contributions in the last year</text>
<g aria-hidden="true">{"".join(digits)}</g>
<text x="48" y="276" class="muted" font-size="18">As reported by GitHub</text>
<g class="entry">
  <rect x="654" y="108" width="230" height="174" rx="14" fill="#111F2C" stroke="#2A3C4E"/>
  <text x="678" y="143" fill="#A8BED0" font-size="19">Active days</text>
  <text x="678" y="214" fill="#7AC7F9" font-size="60" font-weight="700">{active}</text>
  <text x="678" y="254" class="muted" font-size="16">in displayed period</text>
  <rect x="902" y="108" width="250" height="174" rx="14" fill="#111F2C" stroke="#2A3C4E"/>
  <text x="926" y="143" fill="#A8BED0" font-size="19">Longest active run</text>
  <text x="926" y="214" fill="#D5BB87" font-size="60" font-weight="700">{longest}<tspan dx="9" fill="#9DAFBE" font-size="23" font-weight="500">days</tspan></text>
  <text x="926" y="254" class="muted" font-size="16">in displayed period</text>
</g>
<line x1="48" y1="310" x2="1152" y2="310" stroke="#263646"/>
<text x="48" y="341" fill="#D5E2EC" font-size="20" font-weight="600">Contribution calendar</text>
<text x="1152" y="341" text-anchor="end" fill="#9EB0BF" font-size="16">{escape(window)}</text>
<g aria-hidden="true" class="entry">
  {"".join(month_labels)}
  <text x="47" y="413" text-anchor="middle" class="month">M</text>
  <text x="47" y="453" text-anchor="middle" class="month">W</text>
  <text x="47" y="493" text-anchor="middle" class="month">F</text>
  {"".join(calendar)}
</g>
<text x="48" y="558" class="muted" font-size="16">Daily contributions across the displayed year</text>
<text x="1000" y="558" text-anchor="end" class="month">Less</text>
{legend}
<text x="1125" y="558" class="month">More</text>
<line x1="48" y1="578" x2="1152" y2="578" stroke="#263646"/>
<text x="48" y="603" class="muted" font-size="15">Source: github.com/irvinbuffalo · Public contribution calendar</text>
<text x="1152" y="603" text-anchor="end" fill="#A6BBCD" font-size="15">Updated {escape(updated)}</text>
</svg>
'''


def fetch_calendar() -> dict:
    request = Request(SOURCE_URL, headers={
        "User-Agent": "JoelBanta-PublicActivity/1.0",
        "Accept": "text/html",
        "Accept-Language": "en-US",
    })
    with urlopen(request, timeout=30) as response:
        if response.status != 200 or not response.headers.get_content_type().startswith("text/"):
            raise ValueError("Expected a successful public HTML response")
        if response.geturl().split("?", 1)[0] != SOURCE_URL:
            raise ValueError("Unexpected contribution calendar redirect")
        body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("Unexpectedly large contribution calendar response")
        html = body.decode("utf-8", errors="strict")
    return parse_calendar(html, datetime.now(timezone.utc))


def write_outputs(snapshot: dict, svg: str) -> None:
    """Stage validated output before atomic replacement of each destination."""
    outputs = {
        ROOT / "data/public-activity.json": json.dumps(snapshot, indent=2) + "\n",
        ROOT / "assets/github-activity.svg": svg,
    }
    staged: list[tuple[str, Path]] = []
    try:
        for destination, content in outputs.items():
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=destination.parent,
                prefix=f".{destination.name}.", delete=False,
            ) as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
                staged.append((handle.name, destination))
        for temporary, destination in staged:
            os.replace(temporary, destination)
    finally:
        for temporary, _ in staged:
            if os.path.exists(temporary):
                os.unlink(temporary)


def main() -> int:
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument("--input", type=Path, help="render a saved public JSON snapshot offline")
    arguments = argument_parser.parse_args()
    try:
        snapshot = (
            validate_snapshot(json.loads(arguments.input.read_text(encoding="utf-8")))
            if arguments.input else fetch_calendar()
        )
        svg = render_svg(snapshot)
        # Verify the generated document before replacing either output file.
        import xml.etree.ElementTree as ET
        ET.fromstring(svg)
        write_outputs(snapshot, svg)
    except Exception as error:
        print(f"Activity refresh failed; existing output retained: {error}", file=sys.stderr)
        return 1
    print(
        f"Rendered {snapshot['total']:,} contributions across {snapshot['active_days']} "
        f"active days; GitHub window {snapshot['start_date']} to {snapshot['end_date']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

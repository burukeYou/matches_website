#!/usr/bin/env python3
"""把 Apple 与 liveTV 两份赛程合成 match_info.json。

同一场比赛只留一张卡片。队名能对上、开球相差不超过 15 分钟就合并。
发布 upcoming、live，以及开球时间在抓取时刻之前 3 天内的 finished。
Apple 提供队名、联赛、球场、比分和状态。
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPLE_FEED = ROOT / "database" / "feeds" / "apple.json"
LIVE_FEED = ROOT / "database" / "feeds" / "livextv.json"
ALIAS_PATH = ROOT / "database" / "team_dict" / "team_aliases.json"
MATCH_INFO_PATH = ROOT / "match_info.json"

KICKOFF_TOLERANCE_SECONDS = 15 * 60
ACTIVE_STATUS = {"upcoming", "live"}
FINISHED_KEEP = timedelta(days=3)
CLUB_TOKENS = {"fc", "afc", "cf", "sc", "ac", "club"}


def load_matches(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    matches = loaded.get("matches") if isinstance(loaded, dict) else None
    if not isinstance(matches, list):
        return []
    return [match for match in matches if isinstance(match, dict)]


def normalize_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    parts = [part for part in text.split() if part not in CLUB_TOKENS]
    if not parts:
        parts = text.split()
    return " ".join(parts)


def parse_kickoff(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def build_name_index(apple_matches: list[dict], alias_rows: list) -> dict[str, str]:
    owners: dict[str, set[str]] = {}

    def claim(name: str, team_id: str) -> None:
        key = normalize_name(name)
        if key and team_id:
            owners.setdefault(key, set()).add(team_id)

    for match in apple_matches:
        for side in ("home", "away"):
            team_id = str(match.get(f"{side}_team_id") or "")
            claim(str(match.get(f"{side}_team") or ""), team_id)
            for name in match.get(f"{side}_lookup_names") or []:
                if isinstance(name, str):
                    claim(name, team_id)

    direct = {key: next(iter(ids)) for key, ids in owners.items() if len(ids) == 1}
    grouped: dict[str, set[str]] = {}
    for row in alias_rows:
        if not isinstance(row, dict):
            continue
        canonical = str(row.get("canonical_id") or "")
        alias = str(row.get("alias") or "")
        if canonical and alias:
            grouped.setdefault(canonical, set()).add(alias)

    for names in grouped.values():
        found = {direct[normalize_name(name)] for name in names if normalize_name(name) in direct}
        if len(found) != 1:
            continue
        team_id = next(iter(found))
        for name in names:
            key = normalize_name(name)
            owners.setdefault(key, set()).add(team_id)

    return {key: next(iter(ids)) for key, ids in owners.items() if len(ids) == 1 and key}


def load_alias_rows() -> list:
    if not ALIAS_PATH.exists():
        return []
    try:
        loaded = json.loads(ALIAS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = loaded.get("aliases") if isinstance(loaded, dict) else None
    return rows if isinstance(rows, list) else []


def resolve_team(name: str, index: dict[str, str]) -> str | None:
    return index.get(normalize_name(name or ""))


def http_url(value) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if text.startswith("https://") or text.startswith("http://"):
        return text
    return ""


def unique_names(primary: str, *groups) -> list[str]:
    names = []
    for group in groups:
        values = group if isinstance(group, (list, tuple)) else [group]
        for value in values:
            if not isinstance(value, str):
                continue
            text = value.strip()
            if text and text != primary and text not in names:
                names.append(text)
    return names


def blank_fields() -> dict:
    return {
        "competition_country": None,
        "season": None,
        "round_name": None,
    }


def from_apple(apple: dict, live: dict | None, crawled_at: str) -> dict:
    live = live or {}
    live_url = http_url(live.get("play_url") or live.get("page_url"))
    apple_url = http_url(apple.get("play_url") or apple.get("page_url"))
    watch_sources = []
    if live_url:
        watch_sources.append({"provider": "liveTV", "url": live_url})
    if apple_url and "tv.apple.com" in apple_url:
        watch_sources.append({"provider": "appleTv", "url": apple_url})
    home = str(apple.get("home_team") or live.get("home_team") or "")
    away = str(apple.get("away_team") or live.get("away_team") or "")
    record = {
        "source": "apple",
        "source_match_id": apple.get("apple_event_id") or apple.get("source_match_id"),
        "apple_event_id": apple.get("apple_event_id"),
        "title": f"{home} vs {away}",
        "sport": "football",
        "competition": apple.get("competition") or live.get("competition"),
        "competition_id": apple.get("competition_id") or None,
        **blank_fields(),
        "competition_country": live.get("competition_country") or apple.get("competition_country"),
        "venue": apple.get("venue") or live.get("venue"),
        "home_team": home,
        "home_team_id": apple.get("home_team_id"),
        "home_team_aliases": unique_names(
            home,
            live.get("home_team"),
            apple.get("home_lookup_names"),
        ),
        "home_team_icon": apple.get("home_team_icon") or live.get("home_team_icon") or "",
        "away_team": away,
        "away_team_id": apple.get("away_team_id"),
        "away_team_aliases": unique_names(
            away,
            live.get("away_team"),
            apple.get("away_lookup_names"),
        ),
        "away_team_icon": apple.get("away_team_icon") or live.get("away_team_icon") or "",
        "match_start_time": apple.get("match_start_time") or live.get("match_start_time"),
        "status": apple.get("status") or live.get("status"),
        "home_score": apple.get("home_score"),
        "away_score": apple.get("away_score"),
        "popular": 1 if live.get("popular") or apple.get("popular") else 0,
        "page_url": http_url(live.get("page_url")) or apple_url,
        "play_url": live_url or apple_url,
        "source_names": live.get("source_names") or apple.get("source_names") or "",
        "match_poster": live.get("match_poster") or apple.get("match_poster") or "",
        "watch_sources": watch_sources,
        "crawled_at": crawled_at,
    }
    return record


def from_live(live: dict, crawled_at: str) -> dict:
    live_url = http_url(live.get("play_url") or live.get("page_url"))
    home = str(live.get("home_team") or "")
    away = str(live.get("away_team") or "")
    watch_sources = [{"provider": "liveTV", "url": live_url}] if live_url else []
    return {
        "source": "livextv",
        "source_match_id": str(live.get("source_match_id") or ""),
        "apple_event_id": None,
        "title": live.get("title") or f"{home} vs {away}",
        "sport": "football",
        "competition": live.get("competition"),
        "competition_id": None,
        "competition_country": live.get("competition_country"),
        "season": live.get("season"),
        "round_name": live.get("round_name"),
        "venue": live.get("venue"),
        "home_team": home,
        "home_team_id": None,
        "home_team_aliases": [],
        "home_team_icon": live.get("home_team_icon") or "",
        "away_team": away,
        "away_team_id": None,
        "away_team_aliases": [],
        "away_team_icon": live.get("away_team_icon") or "",
        "match_start_time": live.get("match_start_time"),
        "status": live.get("status"),
        "home_score": live.get("home_score"),
        "away_score": live.get("away_score"),
        "popular": 1 if live.get("popular") else 0,
        "page_url": http_url(live.get("page_url")),
        "play_url": live_url,
        "source_names": live.get("source_names") or "",
        "match_poster": live.get("match_poster") or "",
        "watch_sources": watch_sources,
        "crawled_at": crawled_at,
    }


def pair_matches(apple_matches: list[dict], live_matches: list[dict], index: dict[str, str]) -> list[tuple[dict, dict | None]]:
    by_teams: dict[frozenset, list[dict]] = {}
    for match in apple_matches:
        home_id = str(match.get("home_team_id") or "")
        away_id = str(match.get("away_team_id") or "")
        if home_id and away_id:
            by_teams.setdefault(frozenset((home_id, away_id)), []).append(match)

    candidates = []
    for live in live_matches:
        home_id = resolve_team(str(live.get("home_team") or ""), index)
        away_id = resolve_team(str(live.get("away_team") or ""), index)
        if not home_id or not away_id:
            continue
        live_kick = parse_kickoff(live.get("match_start_time"))
        if live_kick is None:
            continue
        for apple in by_teams.get(frozenset((home_id, away_id)), []):
            apple_kick = parse_kickoff(apple.get("match_start_time"))
            if apple_kick is None:
                continue
            delta = abs((apple_kick - live_kick).total_seconds())
            if delta <= KICKOFF_TOLERANCE_SECONDS:
                candidates.append((delta, str(live.get("source_match_id") or ""), str(apple.get("apple_event_id") or ""), live, apple))

    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    used_live: set[str] = set()
    used_apple: set[str] = set()
    paired: dict[str, dict] = {}
    for _delta, live_id, apple_id, live, apple in candidates:
        if not live_id or not apple_id or live_id in used_live or apple_id in used_apple:
            continue
        used_live.add(live_id)
        used_apple.add(apple_id)
        paired[apple_id] = live

    rows: list[tuple[dict, dict | None]] = []
    for apple in apple_matches:
        apple_id = str(apple.get("apple_event_id") or "")
        rows.append((apple, paired.get(apple_id)))
    for live in live_matches:
        live_id = str(live.get("source_match_id") or "")
        if live_id not in used_live:
            rows.append(({}, live))
    return rows


def active(record: dict) -> bool:
    return str(record.get("status") or "") in ACTIVE_STATUS


def publishable(record: dict, crawled_at: str) -> bool:
    """未开赛和进行中都发布。完场只留开球时间在抓取时刻往前 3 天内的比赛。"""
    if active(record):
        return True
    if str(record.get("status") or "") != "finished":
        return False
    kickoff = parse_kickoff(record.get("match_start_time"))
    crawled = parse_kickoff(crawled_at)
    if kickoff is None or crawled is None:
        return False
    return crawled - FINISHED_KEEP <= kickoff


def unify(apple_matches: list[dict], live_matches: list[dict], alias_rows: list, crawled_at: str) -> list[dict]:
    index = build_name_index(apple_matches, alias_rows)
    merged = []
    for apple, live in pair_matches(apple_matches, live_matches, index):
        if apple:
            record = from_apple(apple, live, crawled_at)
        else:
            record = from_live(live or {}, crawled_at)
        if publishable(record, crawled_at):
            merged.append(record)
    merged.sort(key=lambda item: (item.get("match_start_time") or "", str(item.get("source_match_id") or "")))
    return merged


def match_key(match: dict) -> tuple[str, str]:
    return (str(match.get("source") or ""), str(match.get("source_match_id") or ""))


def match_body(match: dict) -> dict:
    return {key: value for key, value in match.items() if key != "crawled_at"}


def keep_unchanged_timestamps(existing: list, merged: list[dict]) -> list[dict]:
    previous = {match_key(match): match for match in existing if isinstance(match, dict)}
    stamped = []
    for record in merged:
        old = previous.get(match_key(record))
        if isinstance(old, dict) and match_body(old) == match_body(record):
            record = dict(record)
            if old.get("crawled_at"):
                record["crawled_at"] = old["crawled_at"]
        stamped.append(record)
    return stamped


def changed_matches(existing: list, merged: list[dict]) -> bool:
    if len(existing) != len(merged):
        return True
    previous = {match_key(match): match_body(match) for match in existing if isinstance(match, dict)}
    current = {match_key(match): match_body(match) for match in merged}
    return previous != current


def write_match_info(records: list[dict], crawled_at: str) -> bool:
    existing = load_matches(MATCH_INFO_PATH)
    stamped = keep_unchanged_timestamps(existing, records)
    if MATCH_INFO_PATH.exists() and not changed_matches(existing, stamped):
        print("match info unchanged, keep crawled_at and updated_at")
        return False
    payload = {"updated_at": crawled_at, "matches": stamped}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary = MATCH_INFO_PATH.with_suffix(".json.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(MATCH_INFO_PATH)
    return True


def main() -> None:
    crawled_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    apple_matches = [match for match in load_matches(APPLE_FEED) if publishable(match, crawled_at)]
    live_matches = load_matches(LIVE_FEED)
    if not APPLE_FEED.exists() and not LIVE_FEED.exists():
        raise SystemExit("没有 Apple 或 liveTV 赛程文件，不覆盖 match_info.json")
    records = unify(apple_matches, live_matches, load_alias_rows(), crawled_at)
    print(f"unified matches {len(records)} (apple {len(apple_matches)}, livextv {len(live_matches)})")
    if write_match_info(records, crawled_at):
        print(f"wrote {MATCH_INFO_PATH} ({len(records)} matches)")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""抓取 Apple Sports 足球赛程，写入 database/feeds/apple.json。

只保留足球。未开赛和进行中都留下。完场只留开球时间在抓取时刻之前 7 天内的比赛，并写入比分。
推迟、取消、中断直接丢掉。smart-play 只给还没有 Apple TV 链接的新比赛请求。429/403 时不覆盖已有赛程。
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode, urlparse

ROOT = Path(__file__).resolve().parents[2]
FEED_PATH = ROOT / "database" / "feeds" / "apple.json"
MATCH_INFO_PATH = ROOT / "match_info.json"

MANIFEST_URL = "https://api.sports.apple.com/v3/en-us/manifest/3.0.0"
SCHEDULE_URL = "https://api-sports.cdn-apple.com/v3/query/{cdn_id}"
SMART_PLAY_URL = "https://uts-api.itunes.apple.com/uts/v3/sporting-events/{event_id}/smart-play"

# 空元组表示收录目录里全部有赛程的足球子联赛。要收成少数联赛时填 abbr 或 umc.csl.*。
LEAGUE_ALLOWLIST: tuple[str, ...] = ()

KEEP_STATUS = {
    "PreGame": "upcoming",
    "Delayed": "upcoming",
    "InProgress": "live",
    "Final": "finished",
}
FINISHED_KEEP = timedelta(days=7)
EVENT_ID_PREFIX = "umc.cse."
BATCH_SIZE = 4
REQUEST_GAP_SECONDS = 0.35
USER_AGENT = "FIFA2026StreamingGuide/1.0"

_LIMIT = threading.Lock()
_NEXT_REQUEST = 0.0


class FeedError(RuntimeError):
    """赛程接口没有返回可用数据。"""


class RateLimit(FeedError):
    """上游返回 429 或 403，调用方必须保留上一份文件。"""


def wait_turn() -> None:
    global _NEXT_REQUEST
    with _LIMIT:
        now = time.monotonic()
        if now < _NEXT_REQUEST:
            time.sleep(_NEXT_REQUEST - now)
        _NEXT_REQUEST = time.monotonic() + REQUEST_GAP_SECONDS


def fetch_body(url: str, proxy: str | None = None, timeout: int = 30) -> bytes:
    wait_turn()
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status in {403, 429}:
                raise RateLimit(f"http {status} {url}")
            if status != 200:
                raise FeedError(f"http {status} {url}")
            body = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code in {403, 429}:
            raise RateLimit(f"http {exc.code} {url}") from exc
        raise FeedError(f"http {exc.code} {url}") from exc
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body


def fetch_json(url: str, proxy: str | None = None) -> dict:
    """先直连。失败且提供了代理时再试一次。429/403 在两次都失败后抛出。"""
    try:
        body = fetch_body(url, None)
    except (urllib.error.URLError, TimeoutError, FeedError) as direct_error:
        if not proxy:
            raise
        print(f"direct request failed, retrying with proxy: {direct_error}", file=sys.stderr)
        body = fetch_body(url, proxy)
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError(f"响应不是 JSON：{url}") from exc
    if not isinstance(payload, dict):
        raise FeedError(f"响应不是对象：{url}")
    return payload


def plain_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return plain_text(value.get("text"))
    if isinstance(value, list):
        for item in value:
            text = plain_text(item)
            if text:
                return text
    return ""


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def cached_play_urls() -> dict[str, str]:
    """已确认过的 tv.apple.com 链接按比赛 ID 复用，避免每次重打 smart-play。"""
    urls: dict[str, str] = {}
    for path in (FEED_PATH, MATCH_INFO_PATH):
        for match in load_json(path).get("matches") or []:
            if not isinstance(match, dict):
                continue
            event_id = str(match.get("apple_event_id") or "")
            if not event_id and str(match.get("source") or "") == "apple":
                event_id = str(match.get("source_match_id") or "")
            candidates = [match.get("play_url"), match.get("page_url")]
            for source in match.get("watch_sources") or []:
                if isinstance(source, dict) and str(source.get("provider") or "").lower() == "appletv":
                    candidates.append(source.get("url"))
            for candidate in candidates:
                accepted = accept_content_url(candidate, event_id)
                if accepted:
                    urls[event_id] = accepted
                    break
    return urls


def accept_content_url(value, event_id: str) -> str | None:
    if not isinstance(value, str) or not event_id or not event_id.startswith(EVENT_ID_PREFIX):
        return None
    try:
        parsed = urlparse(value.strip())
    except ValueError:
        return None
    if parsed.scheme != "https" or parsed.hostname != "tv.apple.com":
        return None
    if parsed.username or parsed.password or parsed.port:
        return None
    if event_id not in parsed.path:
        return None
    return parsed.geturl()


def is_event_id(value) -> bool:
    if not isinstance(value, str) or not value.startswith(EVENT_ID_PREFIX):
        return False
    rest = value[len(EVENT_ID_PREFIX) :]
    return 15 <= len(rest) <= 40 and rest.isalnum() and rest.lower() == rest


def soccer_leagues(manifest: dict) -> list[dict]:
    groups = manifest.get("groups") if isinstance(manifest.get("groups"), dict) else {}
    roots = []
    for group in groups.values():
        if not isinstance(group, dict):
            continue
        labels = [
            str(group.get(key) or "").strip().lower()
            for key in ("name", "short_name", "abbr")
        ]
        if not any(label in {"soccer", "football"} for label in labels):
            continue
        child_ids = group.get("child_ids") if isinstance(group.get("child_ids"), list) else []
        group_type = str(group.get("group_type") or "").lower()
        if child_ids and (group_type == "sport" or not group.get("has_schedule")):
            roots.append(group)
    seen: set[str] = set()
    leagues = []
    for root in roots:
        for child_id in root.get("child_ids") or []:
            if not isinstance(child_id, str) or child_id in seen:
                continue
            group = groups.get(child_id)
            if not isinstance(group, dict) or not group.get("has_schedule"):
                continue
            cdn_id = str(group.get("cdn_id") or "").strip()
            if not cdn_id:
                continue
            abbr = str(group.get("abbr") or "").strip()
            if LEAGUE_ALLOWLIST and abbr not in LEAGUE_ALLOWLIST and child_id not in LEAGUE_ALLOWLIST:
                continue
            seen.add(child_id)
            league = dict(group)
            league["canonical_id"] = str(group.get("canonical_id") or child_id)
            leagues.append(league)
    return leagues


def logo_url(image_base: str, token) -> str:
    if not isinstance(token, str) or not token.strip() or not image_base:
        return ""
    return f"{image_base.rstrip('/')}/image/thumb/{token.strip()}/120x120.png"


def score_value(row: dict):
    entries = ((row.get("score") or {}).get("scoreEntries") if isinstance(row.get("score"), dict) else None) or []
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        stat = entry.get("statisticType") if isinstance(entry.get("statisticType"), dict) else {}
        if stat.get("name") != "Score":
            continue
        value = entry.get("value")
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (int, float)):
            return int(value) if float(value).is_integer() else value
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value.strip())
    return None


def team_side(row: dict, teams: dict, image_base: str) -> dict | None:
    competitor = row.get("competitor") if isinstance(row.get("competitor"), dict) else {}
    team_id = str(competitor.get("canonicalId") or "").strip()
    if not team_id.startswith("umc.cst."):
        return None
    team = teams.get(team_id) if isinstance(teams.get(team_id), dict) else {}
    full_name = str(team.get("full_name") or team.get("name") or "").strip()
    short_name = str(team.get("name") or full_name).strip()
    abbr = str(team.get("abbr") or "").strip()
    if not full_name:
        full_name = short_name or team_id
    lookup = []
    for name in (full_name, short_name, abbr):
        if name and name not in lookup:
            lookup.append(name)
    return {
        "id": team_id,
        "name": full_name,
        "lookup_names": lookup,
        "icon": logo_url(image_base, team.get("logo_token")),
        "score": score_value(row),
    }


def crawled_clock(crawled_at: str) -> datetime:
    return datetime.strptime(crawled_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def keep_finished(kickoff: datetime, crawled_at: str) -> bool:
    """完场只留开球时间落在抓取时刻往前 7 天之内的比赛。"""
    return crawled_clock(crawled_at) - FINISHED_KEEP <= kickoff


def venue_text(event: dict) -> str | None:
    venues = event.get("venues") if isinstance(event.get("venues"), list) else []
    if not venues or not isinstance(venues[0], dict):
        return None
    venue = venues[0]
    name = plain_text(venue.get("localizedName") or venue.get("name"))
    location = venue.get("location") if isinstance(venue.get("location"), dict) else {}
    city = plain_text(location.get("city"))
    parts = [part for part in (name, city) if part]
    return ", ".join(parts) or None


def parse_event(event: dict, league: dict, teams: dict, image_base: str, crawled_at: str) -> dict | None:
    if not isinstance(event, dict):
        return None
    sport = event.get("sport") if isinstance(event.get("sport"), dict) else {}
    sport_name = str(sport.get("name") or "").strip().lower()
    if sport_name and sport_name != "soccer":
        return None
    status = KEEP_STATUS.get(str(event.get("progressStatus") or ""))
    if not status:
        return None
    event_id = str(event.get("canonicalId") or "")
    if not is_event_id(event_id):
        return None
    schedule = event.get("schedule") if isinstance(event.get("schedule"), dict) else {}
    duration = schedule.get("duration") if isinstance(schedule.get("duration"), dict) else {}
    start = duration.get("start")
    if isinstance(start, bool) or not isinstance(start, (int, float)) or start <= 0:
        return None
    rows = event.get("competitors") if isinstance(event.get("competitors"), list) else []
    home = away = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        competitor = row.get("competitor") if isinstance(row.get("competitor"), dict) else {}
        qualifier = str(competitor.get("qualifier") or "").lower()
        if qualifier == "home":
            home = team_side(row, teams, image_base)
        elif qualifier == "away":
            away = team_side(row, teams, image_base)
    if not home or not away:
        return None
    kickoff_at = datetime.fromtimestamp(start, tz=timezone.utc)
    if status == "finished" and not keep_finished(kickoff_at, crawled_at):
        return None
    kickoff = kickoff_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    competition = str(league.get("name") or league.get("short_name") or league.get("abbr") or "").strip()
    title = plain_text(event.get("shortName")) or f"{home['name']} vs {away['name']}"
    # 未开赛时 Score 经常是 0，写进去会让页面把 0-0 当成已结束。完场和进行中保留真实比分。
    home_score = home["score"] if status in {"live", "finished"} else None
    away_score = away["score"] if status in {"live", "finished"} else None
    return {
        "source": "apple",
        "source_match_id": event_id,
        "apple_event_id": event_id,
        "title": title,
        "sport": "football",
        "competition": competition or None,
        "competition_id": str(league.get("canonical_id") or league.get("canonicalId") or ""),
        "competition_country": None,
        "season": None,
        "round_name": None,
        "venue": venue_text(event),
        "home_team": home["name"],
        "home_team_id": home["id"],
        "home_lookup_names": home["lookup_names"],
        "home_team_icon": home["icon"],
        "away_team": away["name"],
        "away_team_id": away["id"],
        "away_lookup_names": away["lookup_names"],
        "away_team_icon": away["icon"],
        "match_start_time": kickoff,
        "status": status,
        "home_score": home_score,
        "away_score": away_score,
        "popular": 0,
        "page_url": "",
        "play_url": "",
        "source_names": "AppleTV",
        "match_poster": "",
        "crawled_at": crawled_at,
    }


def fetch_schedule(league: dict, proxy: str | None) -> tuple[dict, list]:
    cdn_id = str(league.get("cdn_id") or "").strip()
    payload = fetch_json(SCHEDULE_URL.format(cdn_id=cdn_id), proxy)
    content = payload.get("content") if isinstance(payload.get("content"), dict) else {}
    events = content.get("events") if isinstance(content.get("events"), list) else []
    return league, events


def collect_matches(manifest: dict, proxy: str | None, crawled_at: str) -> list[dict]:
    teams = manifest.get("teams") if isinstance(manifest.get("teams"), dict) else {}
    image_base = str(manifest.get("image_service_url") or "https://is1-ssl.mzstatic.com")
    leagues = soccer_leagues(manifest)
    if not leagues:
        raise FeedError("目录里没有可查询赛程的足球联赛，不覆盖现有 Apple 赛程")
    print(f"soccer leagues {len(leagues)}")
    records: dict[str, dict] = {}
    for offset in range(0, len(leagues), BATCH_SIZE):
        batch = leagues[offset : offset + BATCH_SIZE]
        with ThreadPoolExecutor(max_workers=BATCH_SIZE) as pool:
            futures = [pool.submit(fetch_schedule, league, proxy) for league in batch]
            for future in as_completed(futures):
                try:
                    league, events = future.result()
                except RateLimit:
                    raise
                except FeedError as exc:
                    print(f"skip league: {exc}", file=sys.stderr)
                    continue
                abbr = league.get("abbr") or league.get("canonical_id")
                kept = 0
                for event in events:
                    record = parse_event(event, league, teams, image_base, crawled_at)
                    if record is None:
                        continue
                    records.setdefault(record["apple_event_id"], record)
                    kept += 1
                print(f"{abbr}: kept {kept} of {len(events)}")
    matches = list(records.values())
    matches.sort(key=lambda item: (item["match_start_time"], item["apple_event_id"]))
    return matches


def smart_play_url(event_id: str, proxy: str | None) -> str | None:
    query = urlencode(
        {
            "caller": "sports-ui",
            "canonicalContentIds": event_id,
            "locale": "en-US",
            "pfm": "iphone",
            "sf": "143441",
            "v": "92",
        }
    )
    payload = fetch_json(SMART_PLAY_URL.format(event_id=event_id) + "?" + query, proxy)
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    info = data.get("smartPlayInfo") if isinstance(data.get("smartPlayInfo"), dict) else {}
    return accept_content_url(info.get("contentUrl"), event_id)


def attach_play_urls(records: list[dict], cached: dict[str, str], proxy: str | None, enabled: bool) -> None:
    pending = []
    for record in records:
        event_id = record["apple_event_id"]
        known = accept_content_url(cached.get(event_id), event_id)
        if known:
            record["play_url"] = known
            record["page_url"] = known
            continue
        if enabled:
            pending.append(record)
    print(f"smart-play new events {len(pending)}")
    if not pending:
        return
    stop = threading.Event()

    def fetch_one(record: dict) -> None:
        if stop.is_set():
            return
        event_id = record["apple_event_id"]
        for attempt in range(2):
            if stop.is_set():
                return
            try:
                url = smart_play_url(event_id, proxy)
            except RateLimit:
                stop.set()
                print("smart-play rate limited, keep schedule and cached links", file=sys.stderr)
                return
            except (FeedError, urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt == 0:
                    time.sleep(0.6)
                    continue
                print(f"smart-play skip {event_id}: {exc}", file=sys.stderr)
                return
            if url:
                record["play_url"] = url
                record["page_url"] = url
            return

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fetch_one, record) for record in pending]
        for future in as_completed(futures):
            future.result()


def match_key(match: dict) -> tuple[str, str]:
    return (str(match.get("source") or ""), str(match.get("source_match_id") or ""))


def match_body(match: dict) -> dict:
    """比较比赛内容时不计抓取时间。"""
    return {key: value for key, value in match.items() if key != "crawled_at"}


def keep_unchanged_timestamps(existing: list, merged: list[dict]) -> tuple[list[dict], bool]:
    """没变的比赛沿用原来的 crawled_at。返回是否有新增、删除或字段变化。"""
    previous = {
        match_key(match): match
        for match in existing
        if isinstance(match, dict)
    }
    changed = {match_key(match) for match in merged} != set(previous)
    stamped = []
    for record in merged:
        old = previous.get(match_key(record))
        if isinstance(old, dict) and match_body(old) == match_body(record):
            record = dict(record)
            if "crawled_at" in old:
                record["crawled_at"] = old["crawled_at"]
            else:
                record.pop("crawled_at", None)
        else:
            changed = True
        stamped.append(record)
    return stamped, changed


def write_feed(records: list[dict], crawled_at: str) -> bool:
    if not records:
        raise FeedError("没有解析到足球比赛，不覆盖现有 Apple 赛程")
    FEED_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if FEED_PATH.exists():
        loaded = load_json(FEED_PATH)
        if isinstance(loaded.get("matches"), list):
            existing = loaded["matches"]
    matches, changed = keep_unchanged_timestamps(existing, records)
    if not changed and FEED_PATH.exists():
        print("apple feed unchanged, keep crawled_at and updated_at")
        return False
    payload = {"updated_at": crawled_at, "matches": matches}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary = FEED_PATH.with_suffix(".json.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(FEED_PATH)
    return True


def main() -> None:
    dry_run = "--dry-run" in sys.argv[1:]
    skip_smart_play = "--skip-smart-play" in sys.argv[1:]
    crawled_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or None
    try:
        manifest = fetch_json(MANIFEST_URL, proxy)
        records = collect_matches(manifest, proxy, crawled_at)
        attach_play_urls(records, cached_play_urls(), proxy, enabled=not skip_smart_play)
    except RateLimit as exc:
        print(f"{exc}；保留上一份 Apple 赛程", file=sys.stderr)
        if FEED_PATH.exists():
            return
        raise
    print(f"apple soccer matches {len(records)}")
    if dry_run:
        return
    if write_feed(records, crawled_at):
        print(f"wrote {FEED_PATH} ({len(records)} matches)")


if __name__ == "__main__":
    try:
        main()
    except FeedError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)

#!/usr/bin/env python3
"""把 Apple 与 liveTV 两份赛程合成 match_info.json。

同一场比赛只留一张卡片。队名先精确对上候选球队，开球相差不超过 15 分钟就合并。
男足和女足同名时，用开球时间和联赛名拆开。精确对不上的，只在这个时间窗里做高阈值相似度。
发布 upcoming、live，以及开球时间在抓取时刻之前 3 天内的 finished。
上一份首页赛程里、开球时间仍落在这 3 天内的比赛会留下来。
LivexTV 这次没再返回、并且已经开球的比赛改为 finished。观看链接保持原样。
只有 appleTv 这类官方播放源、没有 liveTV 这类第三方播放源的比赛不写入首页赛程。
Apple 提供队名、联赛、球场、比分和状态。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import team_registry

ROOT = Path(__file__).resolve().parents[1]
APPLE_FEED = ROOT / "database" / "feeds" / "apple.json"
LIVE_FEED = ROOT / "database" / "feeds" / "livextv.json"
MATCH_INFO_PATH = ROOT / "match_info.json"
REVIEW_PATH = ROOT / "database" / "team_dict" / "match_review.json"

KICKOFF_TOLERANCE_SECONDS = 15 * 60
AUTO_SCORE = 92.0
REVIEW_SCORE = 80.0
ACTIVE_STATUS = {"upcoming", "live"}
FINISHED_KEEP = timedelta(days=3)
OFFICIAL_PROVIDERS = {"appletv", "apple"}
THIRD_PARTY_PROVIDERS = {"livetv", "livextv"}
BROADCAST_TOKENS = {"hd", "sd", "uhd", "4k", "tv", "and"}

normalize_name = team_registry.normalize_name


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


def parse_kickoff(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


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
        watch_sources.append({"provider": "LivexTV", "url": live_url})
    if apple_url and "tv.apple.com" in apple_url:
        watch_sources.append({"provider": "AppleTV", "url": apple_url})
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
    watch_sources = [{"provider": "LivexTV", "url": live_url}] if live_url else []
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


def kickoff_delta(live: dict, apple: dict) -> float | None:
    live_kick = parse_kickoff(live.get("match_start_time"))
    apple_kick = parse_kickoff(apple.get("match_start_time"))
    if live_kick is None or apple_kick is None:
        return None
    return abs((apple_kick - live_kick).total_seconds())


def competition_score(live: dict, apple: dict) -> int:
    live_text = " ".join(str(live.get(key) or "") for key in ("source_names", "competition"))
    live_tokens = set(normalize_name(live_text).split()) - BROADCAST_TOKENS - team_registry.STOPWORDS
    apple_tokens = set(normalize_name(str(apple.get("competition") or "")).split()) - BROADCAST_TOKENS - team_registry.STOPWORDS
    if not live_tokens or not apple_tokens:
        return 0
    return len(live_tokens & apple_tokens)


def team_surfaces(team_id: str, match: dict, side: str, teams_by_id: dict[str, dict]) -> list[str]:
    team = teams_by_id.get(team_id)
    if team:
        return team_registry.surface_names(team)
    names = [str(match.get(f"{side}_team") or "")]
    for name in match.get(f"{side}_lookup_names") or []:
        if isinstance(name, str):
            names.append(name)
    return names


def ids_cover(home_ids: set[str], away_ids: set[str], apple: dict) -> bool:
    home_id = str(apple.get("home_team_id") or "")
    away_id = str(apple.get("away_team_id") or "")
    if not home_id or not away_id:
        return False
    direct = home_id in home_ids and away_id in away_ids
    swapped = home_id in away_ids and away_id in home_ids
    return direct or swapped


def choose_candidate(options: list[dict]) -> dict | None:
    """分数高的优先，其次联赛名重合，再其次开球更近。三项都相同则不自动合并。"""
    if not options:
        return None
    options.sort(key=lambda item: (-item["score"], -item["comp"], item["delta"], item["apple_id"]))
    best = options[0]
    if len(options) == 1:
        return best
    nxt = options[1]
    if nxt["score"] == best["score"] and nxt["comp"] == best["comp"] and nxt["delta"] == best["delta"]:
        return None
    return best


def side_scores(live: dict, apple: dict, teams_by_id: dict[str, dict]) -> tuple[float, float, float, float]:
    home_id = str(apple.get("home_team_id") or "")
    away_id = str(apple.get("away_team_id") or "")
    home_names = team_surfaces(home_id, apple, "home", teams_by_id)
    away_names = team_surfaces(away_id, apple, "away", teams_by_id)
    live_home = str(live.get("home_team") or "")
    live_away = str(live.get("away_team") or "")
    direct_home = team_registry.best_name_scores(live_home, home_names, AUTO_SCORE)
    direct_away = team_registry.best_name_scores(live_away, away_names, AUTO_SCORE)
    swap_home = team_registry.best_name_scores(live_home, away_names, AUTO_SCORE)
    swap_away = team_registry.best_name_scores(live_away, home_names, AUTO_SCORE)
    direct = (min(direct_home[0], direct_away[0]), min(direct_home[1], direct_away[1]), direct_home[0], direct_away[0], direct_home[1], direct_away[1])
    swapped = (min(swap_home[0], swap_away[0]), min(swap_home[1], swap_away[1]), swap_home[0], swap_away[0], swap_home[1], swap_away[1])
    chosen = direct if (direct[0], direct[1]) >= (swapped[0], swapped[1]) else swapped
    return chosen[2], chosen[3], chosen[4], chosen[5]


def candidate(live: dict, apple: dict, teams_by_id: dict[str, dict], strong: float, raw: float) -> dict:
    return {
        "delta": kickoff_delta(live, apple),
        "comp": competition_score(live, apple),
        "score": strong,
        "raw": raw,
        "live_id": str(live.get("source_match_id") or ""),
        "apple_id": str(apple.get("apple_event_id") or apple.get("source_match_id") or ""),
        "live": live,
        "apple": apple,
        "home_score": strong,
        "away_score": strong,
    }


def assign_winners(winners: list[dict], used_live: set[str], used_apple: set[str], paired: dict[str, dict], methods: dict[str, str], method: str) -> None:
    winners.sort(key=lambda item: (item["delta"], -item["score"], item["live_id"], item["apple_id"]))
    for item in winners:
        live_id = item["live_id"]
        apple_id = item["apple_id"]
        if not live_id or not apple_id or live_id in used_live or apple_id in used_apple:
            continue
        used_live.add(live_id)
        used_apple.add(apple_id)
        paired[apple_id] = item["live"]
        methods[apple_id] = method


def review_item(option: dict, reason: str) -> dict:
    live = option["live"]
    apple = option["apple"]
    return {
        "live_id": option["live_id"],
        "title": live.get("title") or f"{live.get('home_team')} vs {live.get('away_team')}",
        "kickoff": live.get("match_start_time"),
        "apple_event_id": option["apple_id"],
        "apple_title": apple.get("title"),
        "apple_competition": apple.get("competition"),
        "score": round(option["raw"], 1),
        "reason": reason,
    }


def unmatched_item(live: dict) -> dict:
    return {
        "live_id": str(live.get("source_match_id") or ""),
        "title": live.get("title") or f"{live.get('home_team')} vs {live.get('away_team')}",
        "home_team": live.get("home_team"),
        "away_team": live.get("away_team"),
        "kickoff": live.get("match_start_time"),
        "source_names": live.get("source_names") or "",
    }


def pair_matches(
    apple_matches: list[dict],
    live_matches: list[dict],
    index: dict[str, set[str]],
    teams_by_id: dict[str, dict],
) -> tuple[list[tuple[dict, dict | None]], dict]:
    used_live: set[str] = set()
    used_apple: set[str] = set()
    paired: dict[str, dict] = {}
    methods: dict[str, str] = {}
    review: list[dict] = []

    exact_winners = []
    for live in live_matches:
        home_ids = index.get(normalize_name(str(live.get("home_team") or "")), set())
        away_ids = index.get(normalize_name(str(live.get("away_team") or "")), set())
        if not home_ids or not away_ids:
            continue
        options = []
        for apple in apple_matches:
            if not ids_cover(home_ids, away_ids, apple):
                continue
            delta = kickoff_delta(live, apple)
            if delta is None or delta > KICKOFF_TOLERANCE_SECONDS:
                continue
            item = candidate(live, apple, teams_by_id, 100.0, 100.0)
            item["delta"] = delta
            options.append(item)
        chosen = choose_candidate(options)
        if chosen:
            exact_winners.append(chosen)
        elif options:
            review.append(review_item(options[0], "ambiguous"))
    assign_winners(exact_winners, used_live, used_apple, paired, methods, "exact")

    fuzzy_winners = []
    fuzzy_near: dict[str, dict] = {}
    for live in live_matches:
        live_id = str(live.get("source_match_id") or "")
        if not live_id or live_id in used_live:
            continue
        options = []
        near = []
        for apple in apple_matches:
            apple_id = str(apple.get("apple_event_id") or apple.get("source_match_id") or "")
            if not apple_id or apple_id in used_apple:
                continue
            delta = kickoff_delta(live, apple)
            if delta is None or delta > KICKOFF_TOLERANCE_SECONDS:
                continue
            home_strong, away_strong, home_raw, away_raw = side_scores(live, apple, teams_by_id)
            strong = min(home_strong, away_strong)
            raw = min(home_raw, away_raw)
            item = candidate(live, apple, teams_by_id, strong, raw)
            item["delta"] = delta
            item["home_score"] = home_strong
            item["away_score"] = away_strong
            if strong >= AUTO_SCORE:
                options.append(item)
            if raw >= REVIEW_SCORE:
                near.append(item)
        chosen = choose_candidate(options)
        if chosen:
            fuzzy_winners.append(chosen)
        elif options:
            review.append(review_item(options[0], "ambiguous"))
        elif near:
            near.sort(key=lambda item: (-item["raw"], item["delta"], item["apple_id"]))
            fuzzy_near[live_id] = near[0]
    assign_winners(fuzzy_winners, used_live, used_apple, paired, methods, "fuzzy")

    for live in live_matches:
        live_id = str(live.get("source_match_id") or "")
        if not live_id or live_id in used_live or any(item["live_id"] == live_id for item in review):
            continue
        near = fuzzy_near.get(live_id)
        if near and near["raw"] >= REVIEW_SCORE:
            reason = "below_auto_threshold" if near["raw"] < AUTO_SCORE else "not_strong_enough"
            review.append(review_item(near, reason))

    seen_review: set[str] = set()
    kept_review = []
    for item in review:
        live_id = item["live_id"]
        if not live_id or live_id in used_live or live_id in seen_review:
            continue
        seen_review.add(live_id)
        kept_review.append(item)
    review = kept_review

    rows: list[tuple[dict, dict | None]] = []
    for apple in apple_matches:
        apple_id = str(apple.get("apple_event_id") or "")
        rows.append((apple, paired.get(apple_id)))
    unmatched = []
    for live in live_matches:
        live_id = str(live.get("source_match_id") or "")
        if live_id not in used_live:
            rows.append(({}, live))
            unmatched.append(unmatched_item(live))
    report = {
        "paired_exact": sum(1 for method in methods.values() if method == "exact"),
        "paired_fuzzy": sum(1 for method in methods.values() if method == "fuzzy"),
        "review": review,
        "unmatched": unmatched,
    }
    return rows, report


def active(record: dict) -> bool:
    return str(record.get("status") or "") in ACTIVE_STATUS


def watch_providers(record: dict) -> set[str]:
    providers = set()
    for source in record.get("watch_sources") or []:
        if not isinstance(source, dict):
            continue
        provider = str(source.get("provider") or "").strip().lower()
        if provider:
            providers.add(provider)
    return providers


def official_only(record: dict) -> bool:
    """只有官方播放源、没有第三方播放源。这类比赛不进入首页赛程。"""
    providers = watch_providers(record)
    return bool(providers & OFFICIAL_PROVIDERS) and not (providers & THIRD_PARTY_PROVIDERS)


def within_week(record: dict, crawled_at: str) -> bool:
    """开球时间不早于本次抓取时刻往前 3 天，含未开赛。"""
    kickoff = parse_kickoff(record.get("match_start_time"))
    crawled = parse_kickoff(crawled_at)
    if kickoff is None or crawled is None:
        return False
    return kickoff >= crawled - FINISHED_KEEP


def saved_third_party_sources(record: dict) -> list[dict]:
    sources = []
    for source in record.get("watch_sources") or []:
        if not isinstance(source, dict):
            continue
        provider = str(source.get("provider") or "").strip().lower()
        if provider in THIRD_PARTY_PROVIDERS and source.get("url"):
            sources.append(dict(source))
    return sources


def with_saved_streams(fresh: dict, previous: dict) -> dict:
    """新抓取丢掉 LivexTV 时，沿用上一份首页赛程里的第三方播放源。"""
    if watch_providers(fresh) & THIRD_PARTY_PROVIDERS:
        return fresh
    saved = saved_third_party_sources(previous)
    if not saved:
        return fresh
    record = dict(fresh)
    current = [source for source in (record.get("watch_sources") or []) if isinstance(source, dict)]
    record["watch_sources"] = saved + current
    saved_url = saved[0]["url"]
    if not record.get("play_url") or "tv.apple.com" in str(record.get("play_url") or ""):
        record["play_url"] = saved_url
    if not record.get("page_url") or "tv.apple.com" in str(record.get("page_url") or ""):
        record["page_url"] = saved_url
    return record


def stream_left_feed(record: dict, crawled_at: str) -> bool:
    """这次 LivexTV 没有再返回这场，且比赛已经开球或上次状态是直播。"""
    status = str(record.get("status") or "")
    if status in {"finished", "postponed", "cancelled"}:
        return False
    if status == "live":
        return True
    kickoff = parse_kickoff(record.get("match_start_time"))
    crawled = parse_kickoff(crawled_at)
    return status == "upcoming" and kickoff is not None and crawled is not None and kickoff <= crawled


def close_dropped_stream(record: dict) -> dict:
    """流已经不在接口里。只把状态改为完场，LivexTV 和 AppleTV 链接都保留。"""
    closed = dict(record)
    closed["status"] = "finished"
    return closed


def retain_recent(fresh: list[dict], existing: list, crawled_at: str) -> tuple[list[dict], int]:
    """新赛程覆盖同场比赛。上一份里最近 3 天、这次没再抓到的比赛继续保留。"""
    previous = {match_key(match): match for match in existing if isinstance(match, dict)}
    merged = []
    kept = set()
    for record in fresh:
        old = previous.get(match_key(record))
        if isinstance(old, dict):
            record = with_saved_streams(record, old)
        merged.append(record)
        kept.add(match_key(record))
    restored = 0
    for key, old in previous.items():
        if key in kept or official_only(old) or not within_week(old, crawled_at):
            continue
        if stream_left_feed(old, crawled_at):
            old = close_dropped_stream(old)
        merged.append(old)
        restored += 1
    merged.sort(key=lambda item: (item.get("match_start_time") or "", str(item.get("source_match_id") or "")))
    return merged, restored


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


def unify_with_report(
    apple_matches: list[dict],
    live_matches: list[dict],
    crawled_at: str,
    teams: list[dict],
) -> tuple[list[dict], dict]:
    index = team_registry.build_name_index(teams)
    teams_by_id = {str(team.get("id") or ""): team for team in teams}
    merged = []
    rows, report = pair_matches(apple_matches, live_matches, index, teams_by_id)
    for apple, live in rows:
        if apple:
            record = from_apple(apple, live, crawled_at)
        else:
            record = from_live(live or {}, crawled_at)
        if publishable(record, crawled_at):
            merged.append(record)
    merged.sort(key=lambda item: (item.get("match_start_time") or "", str(item.get("source_match_id") or "")))
    return merged, report


def unify(apple_matches: list[dict], live_matches: list[dict], alias_rows: list, crawled_at: str) -> list[dict]:
    """兼容旧调用。别名行已改由球队表承担，这里忽略 alias_rows。"""
    teams = team_registry.build_teams(apple_matches, team_registry.load_json(team_registry.TRANSLATIONS_PATH), team_registry.load_overrides())
    records, _report = unify_with_report(apple_matches, live_matches, crawled_at, teams)
    return records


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
    apple_all = load_matches(APPLE_FEED)
    live_matches = load_matches(LIVE_FEED)
    if not APPLE_FEED.exists() and not LIVE_FEED.exists():
        raise SystemExit("没有 Apple 或 liveTV 赛程文件，不覆盖 match_info.json")
    teams = team_registry.build_teams(
        apple_all,
        team_registry.load_json(team_registry.TRANSLATIONS_PATH),
        team_registry.load_overrides(),
    )
    if team_registry.write_teams(teams):
        print(f"wrote {team_registry.TEAMS_PATH} ({len(teams)} teams)")
    apple_matches = [match for match in apple_all if publishable(match, crawled_at)]
    records, report = unify_with_report(apple_matches, live_matches, crawled_at, teams)
    records, restored = retain_recent(records, load_matches(MATCH_INFO_PATH), crawled_at)
    before = len(records)
    records = [record for record in records if not official_only(record)]
    print(f"kept recent matches {restored}; dropped official-only matches {before - len(records)}")
    review_payload = {"review": report["review"], "unmatched": report["unmatched"]}
    if team_registry.write_json(REVIEW_PATH, review_payload):
        print(f"wrote {REVIEW_PATH}")
    print(
        f"unified matches {len(records)} "
        f"(apple {len(apple_matches)}, livextv {len(live_matches)}, "
        f"exact {report['paired_exact']}, fuzzy {report['paired_fuzzy']}, "
        f"review {len(report['review'])}, unmatched {len(report['unmatched'])})"
    )
    for item in report["unmatched"]:
        print(f"UNMATCHED {item['kickoff']} {item['title']} | {item['source_names']}")
    if write_match_info(records, crawled_at):
        print(f"wrote {MATCH_INFO_PATH} ({len(records)} matches)")


if __name__ == "__main__":
    main()

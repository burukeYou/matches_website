#!/usr/bin/env python3
"""抓取 LiveXTV 足球赛程，写入 database/feeds/livextv.json。

正式的 match_info.json 由 unify.py 发布，这个脚本不改那份文件。
直连 https://api.ppv.st/api/streams。直连失败时，如果设置了
HTTPS_PROXY 或 HTTP_PROXY，再用代理试一次。
"""


from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import flags

ROOT = Path(__file__).resolve().parents[2]
FEED_PATH = ROOT / "database" / "feeds" / "livextv.json"

SOURCE = "livextv"
SPORT = "football"
SITE_BASE_URL = "https://livextv.hybrows.workers.dev"
STREAMS_API_URL = "https://api.ppv.st/api/streams"

TEAM_SPLIT = re.compile(r"\s+(?:vs\.?|v\.?|@)\s+", re.IGNORECASE)


class FeedError(RuntimeError):
    """赛程接口没有返回可用的比赛列表。"""


def fetch_body(url: str, proxy: str | None = None) -> bytes:
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "FIFA2026StreamingGuide/1.0",
            "Accept": "application/json",
        },
    )
    with opener.open(request, timeout=30) as response:
        if response.status != 200:
            raise FeedError(f"http {response.status}")
        return response.read()


def load_feed(proxy: str | None = None) -> dict:
    """先直连。失败且提供了代理时再试一次。"""
    try:
        body = fetch_body(STREAMS_API_URL)
    except (urllib.error.URLError, TimeoutError, FeedError) as direct_error:
        if not proxy:
            raise FeedError(
                f"直连无法访问 {STREAMS_API_URL}：{direct_error}。"
                "需要代理时设置 HTTPS_PROXY 后再跑。"
            ) from direct_error
        print(f"direct request failed, retrying with proxy: {direct_error}", file=sys.stderr)
        try:
            body = fetch_body(STREAMS_API_URL, proxy)
        except (urllib.error.URLError, TimeoutError, FeedError) as proxy_error:
            raise FeedError(f"直连和代理都无法访问 {STREAMS_API_URL}：{proxy_error}") from proxy_error
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FeedError("赛程响应不是 JSON") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("streams"), list):
        raise FeedError("赛程响应缺少 streams 列表")
    return payload


def match_status(kickoff_ms: int, now_ms: int) -> str:
    """接口只返回还在列表里的流。未开球是 upcoming，已开球仍在列表里是 live。

    完场后的流会从接口消失，不在这里用开球后几小时猜 finished。
    """
    if kickoff_ms <= now_ms:
        return "live"
    return "upcoming"


def flag_url(name: str) -> str:
    normalized = re.sub(r"[^a-z0-9\s-]", "", name.lower()).strip()
    if not normalized:
        return ""
    for mapping in (flags.COUNTRY_FLAGS, flags.CLUB_FLAGS):
        for key, code in mapping.items():
            if re.search(rf"\b{re.escape(key)}\b", normalized, re.IGNORECASE):
                return f"https://flagcdn.com/w80/{code}.png"
    return ""


def poster_url(poster) -> str:
    if not isinstance(poster, str):
        return ""
    return poster.strip()


def category_names(payload: dict) -> list[str]:
    names = []
    for category in payload.get("streams") or []:
        if not isinstance(category, dict):
            continue
        name = str(
            category.get("category") or category.get("category_name") or category.get("name") or ""
        ).strip()
        if name:
            names.append(name)
    return names


def parse_feed(payload: dict, *, now_ms: int, crawled_at: str) -> list[dict]:
    """只保留足球分类。跳过常驻直播，队名从标题拆开。"""
    seen_ids: set[str] = set()
    records = []
    for category in payload.get("streams") or []:
        if not isinstance(category, dict):
            continue
        category_name = str(
            category.get("category") or category.get("category_name") or category.get("name") or ""
        ).lower()
        if category_name not in {"football", "soccer"}:
            continue
        for stream in category.get("streams") or []:
            record = parse_stream(stream, now_ms, crawled_at)
            if record is None or record["source_match_id"] in seen_ids:
                continue
            seen_ids.add(record["source_match_id"])
            records.append(record)
    records.sort(key=lambda item: (item["match_start_time"], item["source_match_id"]))
    return records


def parse_stream(stream, now_ms: int, crawled_at: str) -> dict | None:
    if not isinstance(stream, dict) or stream.get("always_live"):
        return None
    match_id = str(stream.get("id") or "").strip()
    title = str(stream.get("name") or "").strip()
    teams = TEAM_SPLIT.split(title, maxsplit=1)
    starts_at = stream.get("starts_at")
    if not match_id or len(teams) != 2:
        return None
    if isinstance(starts_at, bool) or not isinstance(starts_at, int) or starts_at <= 0:
        return None

    home_team = teams[0].strip()
    away_team = teams[1].strip()
    kickoff_ms = starts_at * 1000
    page_url = f"{SITE_BASE_URL}/watch/{match_id}"
    return {
        "source": SOURCE,
        "source_match_id": match_id,
        "title": f"{home_team} vs {away_team}",
        "sport": SPORT,
        "competition": None,
        "competition_country": None,
        "season": None,
        "round_name": None,
        "venue": None,
        "home_team": home_team,
        "home_team_icon": flag_url(home_team),
        "away_team": away_team,
        "away_team_icon": flag_url(away_team),
        "match_start_time": datetime.fromtimestamp(kickoff_ms / 1000, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "status": match_status(kickoff_ms, now_ms),
        "home_score": None,
        "away_score": None,
        "popular": 1 if stream.get("popular") else 0,
        "page_url": page_url,
        "play_url": page_url,
        "source_names": str(stream.get("source_tag") or "").strip(),
        "match_poster": poster_url(stream.get("poster")),
        "crawled_at": crawled_at,
    }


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


def write_feed(records: list[dict], crawled_at: str) -> tuple[int, bool]:
    if not records:
        raise FeedError("没有解析到足球比赛，不覆盖现有 livextv 赛程")
    FEED_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if FEED_PATH.exists():
        loaded = json.loads(FEED_PATH.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("matches"), list):
            existing = loaded["matches"]
    matches, changed = keep_unchanged_timestamps(existing, records)
    if not changed and FEED_PATH.exists():
        print("livextv feed unchanged, keep crawled_at and updated_at")
        return len(matches), False
    payload = {"updated_at": crawled_at, "matches": matches}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary = FEED_PATH.with_suffix(".json.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(FEED_PATH)
    return len(payload["matches"]), True


def main() -> None:
    dry_run = "--dry-run" in sys.argv[1:]
    now = datetime.now(timezone.utc)
    crawled_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or None
    payload = load_feed(proxy)
    records = parse_feed(payload, now_ms=int(now.timestamp() * 1000), crawled_at=crawled_at)
    print(f"football matches {len(records)}")
    if not records:
        seen = ", ".join(category_names(payload)) or "(none)"
        print(f"no football matches, keep existing livextv feed; categories: {seen}")
        return
    if dry_run:
        return
    total, wrote = write_feed(records, crawled_at)
    if wrote:
        print(f"wrote {FEED_PATH} ({total} matches)")


if __name__ == "__main__":
    try:
        main()
    except FeedError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)

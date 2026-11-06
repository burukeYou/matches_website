#!/usr/bin/env python3
"""用 Apple 目录补 translations.json 里的队名和联赛名。

只保存和英文原名不同的译名。没有译名时，读取方使用英文。
已经有的译名不覆盖。目录每天或出现新球队时才重新拉取。
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import crawl

ROOT = Path(__file__).resolve().parents[2]
TRANSLATIONS_PATH = ROOT / "translations.json"
APPLE_FEED = ROOT / "database" / "feeds" / "apple.json"
STATE_PATH = ROOT / "database" / "feeds" / "i18n_state.json"

LOCALE_KEYS = (
    "en",
    "zh-Hans",
    "zh-Hant",
    "es",
    "de",
    "fr",
    "it",
    "pt",
    "ru",
    "ar",
    "ja",
    "ko",
    "vi",
    "th",
)
LOCALE_ROUTES = (
    ("en", ("en-us",)),
    ("zh-Hans", ("zh-cn",)),
    ("zh-Hant", ("zh-tw", "zh-hk")),
    ("es", ("es-es",)),
    ("de", ("de-de",)),
    ("fr", ("fr-fr",)),
    ("it", ("it-it",)),
    ("pt", ("pt-br",)),
    ("ru", ("ru-ru",)),
    ("ar", ("ar",)),
    ("ja", ("ja-jp",)),
    ("ko", ("ko-kr",)),
    ("vi", ("vi",)),
    ("th", ("th",)),
)


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def targets() -> tuple[dict[str, dict], dict[str, str]]:
    teams: dict[str, dict] = {}
    competitions: dict[str, str] = {}
    for match in load_json(APPLE_FEED).get("matches") or []:
        if not isinstance(match, dict):
            continue
        for side in ("home", "away"):
            team_id = str(match.get(f"{side}_team_id") or "")
            key = str(match.get(f"{side}_team") or "").strip()
            if not team_id or not key:
                continue
            lookups = [key]
            for name in match.get(f"{side}_lookup_names") or []:
                if isinstance(name, str) and name.strip() and name.strip() not in lookups:
                    lookups.append(name.strip())
            teams.setdefault(team_id, {"key": key, "lookups": lookups})
        competition_id = str(match.get("competition_id") or "")
        competition = str(match.get("competition") or "").strip()
        if competition_id and competition:
            competitions.setdefault(competition_id, competition)
    return teams, competitions


def needs_refresh(state: dict, team_ids: set[str], competition_ids: set[str], team_keys: set[str], competition_keys: set[str], teams: dict, competitions: dict) -> bool:
    if any(key not in teams for key in team_keys):
        return True
    if any(key not in competitions for key in competition_keys):
        return True
    known_teams = set(state.get("team_ids") or [])
    known_competitions = set(state.get("competition_ids") or [])
    if not team_ids <= known_teams or not competition_ids <= known_competitions:
        return True
    fetched = parse_time(state.get("fetched_at"))
    if fetched is None or datetime.now(timezone.utc) - fetched >= timedelta(days=1):
        return True
    return False


def manifest_for(routes: tuple[str, ...], proxy: str | None) -> dict | None:
    last_error = None
    for route in routes:
        url = f"https://api.sports.apple.com/v3/{route}/manifest/3.0.0"
        try:
            return crawl.fetch_json(url, proxy)
        except crawl.RateLimit:
            raise
        except crawl.FeedError as exc:
            last_error = exc
    print(f"skip manifest {routes[0]}: {last_error}", file=sys.stderr)
    return None


def entity_name(container: dict, entity_id: str, fields: tuple[str, ...]) -> str:
    entity = container.get(entity_id) if isinstance(container, dict) else None
    if not isinstance(entity, dict):
        return ""
    for field in fields:
        value = entity.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def clean_name(value: str) -> str:
    return " ".join(value.replace("\xa0", " ").replace("\u200b", "").split())


def should_fill(current, english: str, new_value: str) -> bool:
    new_value = clean_name(new_value)
    if not new_value or new_value == clean_name(english):
        return False
    current_text = "" if current is None else clean_name(str(current))
    if not current_text or current_text == clean_name(english):
        return True
    return False


def compact_entry(entry: dict, fallback_english: str = "") -> dict:
    """只留下和英文不同的译名。缺的语言在查询时回退到英文。"""
    english = clean_name(str(entry.get("en") or fallback_english))
    compacted: dict[str, str] = {}
    if english:
        compacted["en"] = english
    for key, value in entry.items():
        if key == "en" or not isinstance(value, str):
            continue
        text = clean_name(value)
        if text and text != english:
            compacted[key] = text
    return compacted


def compact_table(table: dict) -> dict:
    if not isinstance(table, dict):
        return {}
    compacted = {}
    for key, entry in table.items():
        if isinstance(entry, dict):
            compacted[key] = compact_entry(entry, str(key))
    return compacted


def blank_entry(english: str) -> dict:
    return {"en": english}


def find_entry(table: dict, key: str, lookups: list[str]) -> dict | None:
    if isinstance(table.get(key), dict):
        return dict(table[key])
    for name in lookups:
        if isinstance(table.get(name), dict):
            return dict(table[name])
    return None


def apply_names(table: dict, items: dict[str, dict], localized: dict[str, dict[str, str]]) -> int:
    """items: id -> {key, lookups}. localized: locale -> id -> name. 返回改动条数。"""
    changed = 0
    for entity_id, meta in items.items():
        key = meta["key"]
        english = key
        entry = find_entry(table, key, meta.get("lookups") or [])
        created = entry is None
        if entry is None:
            entry = blank_entry(english)
        else:
            entry = dict(entry)
            if not str(entry.get("en") or "").strip():
                entry["en"] = english
        touched = created or key not in table
        english_text = clean_name(english)
        for locale, _routes in LOCALE_ROUTES:
            if locale == "en":
                continue
            new_value = clean_name((localized.get(locale) or {}).get(entity_id) or "")
            if not new_value:
                continue
            if new_value == english_text:
                if locale in entry and clean_name(str(entry.get(locale) or "")) == english_text:
                    entry.pop(locale, None)
                    touched = True
                continue
            if should_fill(entry.get(locale), english, new_value) and entry.get(locale) != new_value:
                entry[locale] = new_value
                touched = True
        entry = compact_entry(entry, english)
        if touched and table.get(key) != entry:
            table[key] = entry
            changed += 1
    return changed


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def compact_stored_translations() -> bool:
    payload = load_json(TRANSLATIONS_PATH)
    if not payload:
        return False
    teams = compact_table(payload.get("teams") if isinstance(payload.get("teams"), dict) else {})
    competitions = compact_table(payload.get("competitions") if isinstance(payload.get("competitions"), dict) else {})
    if teams == payload.get("teams") and competitions == payload.get("competitions"):
        return False
    payload["teams"] = teams
    payload["competitions"] = competitions
    write_json(TRANSLATIONS_PATH, payload)
    return True


def main() -> None:
    team_targets, competition_targets = targets()
    if not team_targets and not competition_targets:
        print("no apple teams to translate")
        return
    translations = load_json(TRANSLATIONS_PATH)
    teams = translations.get("teams") if isinstance(translations.get("teams"), dict) else {}
    competitions = translations.get("competitions") if isinstance(translations.get("competitions"), dict) else {}
    state = load_json(STATE_PATH)
    team_keys = {item["key"] for item in team_targets.values()}
    competition_keys = set(competition_targets.values())
    if not needs_refresh(state, set(team_targets), set(competition_targets), team_keys, competition_keys, teams, competitions):
        print("translations already cover the current apple teams")
        return

    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or None
    localized_teams: dict[str, dict[str, str]] = {}
    localized_competitions: dict[str, dict[str, str]] = {}
    try:
        for locale, routes in LOCALE_ROUTES:
            manifest = manifest_for(routes, proxy)
            if manifest is None:
                continue
            team_rows = manifest.get("teams") if isinstance(manifest.get("teams"), dict) else {}
            group_rows = manifest.get("groups") if isinstance(manifest.get("groups"), dict) else {}
            localized_teams[locale] = {
                team_id: entity_name(team_rows, team_id, ("full_name", "name"))
                for team_id in team_targets
            }
            localized_competitions[locale] = {
                competition_id: entity_name(group_rows, competition_id, ("name", "short_name"))
                for competition_id in competition_targets
            }
    except crawl.RateLimit as exc:
        print(f"{exc}；这次不改 translations.json", file=sys.stderr)
        return

    team_items = {
        team_id: {"key": meta["key"], "lookups": meta["lookups"]}
        for team_id, meta in team_targets.items()
    }
    competition_items = {
        competition_id: {"key": name, "lookups": [name]}
        for competition_id, name in competition_targets.items()
    }
    team_changes = apply_names(teams, team_items, localized_teams)
    competition_changes = apply_names(competitions, competition_items, localized_competitions)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    write_json(
        STATE_PATH,
        {
            "fetched_at": now,
            "team_ids": sorted(team_targets),
            "competition_ids": sorted(competition_targets),
        },
    )
    if team_changes or competition_changes:
        translations["teams"] = teams
        translations["competitions"] = competitions
        translations["updated_at"] = now
        write_json(TRANSLATIONS_PATH, translations)
        print(f"updated translations: {team_changes} teams, {competition_changes} competitions")
        return
    print("apple names did not add translations")


if __name__ == "__main__":
    try:
        main()
    finally:
        if compact_stored_translations():
            print("removed translations identical to English")
        sys.path.insert(0, str(ROOT / "match_info_craw_script"))
        from split_team_i18n import write_language_files

        write_language_files()

#!/usr/bin/env python3
"""球队表：从 Apple 赛程和翻译词典生成多语言名字与别名。

男足和女足各占一条记录，即使英文全名相同也不并成一支。
配对时再用开球时间和联赛把它们拆开。
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRANSLATIONS_PATH = ROOT / "translations.json"
OVERRIDES_PATH = ROOT / "database" / "team_dict" / "team_overrides.json"
TEAMS_PATH = ROOT / "database" / "team_dict" / "teams.json"

STOPWORDS = {"fc", "afc", "cf", "sc", "ac", "club", "football", "soccer"}
CJK_TOKEN_STOPS = {"队", "隊"}
CJK_PHRASES = (
    "足球俱乐部",
    "足球俱樂部",
    "足球协会",
    "足球協會",
    "足球队",
    "足球隊",
    "俱乐部",
    "俱樂部",
    "协会",
    "協會",
    "足球",
)
WOMEN_RE = re.compile(
    r"women|woman|female|feminine|frauen|femenin|femminil|dames|"
    r"\bnwsl\b|\bwsl\b|liga\s+f|"
    r"女士|女足|女超|女子",
    re.IGNORECASE,
)
INITIALISM_RE = re.compile(r"(?<![A-Za-z])((?:[A-Za-z]\.){1,}[A-Za-z])\.?")


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def write_json(path: Path, payload: dict) -> bool:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == text:
                return False
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
    return True


def collapse_initialisms(text: str) -> str:
    """N.E.C.、F.C. 收成 NEC、FC，避免点号把缩写拆碎。"""
    return INITIALISM_RE.sub(lambda match: match.group(1).replace(".", ""), text)


def normalize_name(value: str) -> str:
    """大小写、重音、俱乐部套话抹平。保留中文等非拉丁字母。"""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = collapse_initialisms(text)
    text = text.lower().replace("&", " and ")
    for phrase in CJK_PHRASES:
        text = text.replace(phrase, " ")
    parts: list[str] = []
    buffer: list[str] = []
    for char in text:
        if char.isalnum():
            buffer.append(char)
            continue
        if buffer:
            parts.append("".join(buffer))
            buffer = []
    if buffer:
        parts.append("".join(buffer))
    cleaned: list[str] = []
    for part in parts:
        while part.endswith("队") or part.endswith("隊"):
            part = part[:-1]
        if part:
            cleaned.append(part)
    kept = [part for part in cleaned if part not in STOPWORDS and part not in CJK_TOKEN_STOPS]
    if not kept:
        kept = cleaned
    return " ".join(kept)


def usable_key(key: str) -> bool:
    if not key:
        return False
    parts = key.split()
    if all(part in STOPWORDS or part in CJK_TOKEN_STOPS for part in parts):
        return False
    compact = key.replace(" ", "")
    if compact.isdigit() or len(compact) < 2:
        return False
    if key.isascii() and len(compact) < 3:
        return False
    return True


def indel_distance(left: str, right: str) -> int:
    """插入和删除各算 1，替换算 2。与 RapidFuzz 的 indel ratio 一致。"""
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for index, left_char in enumerate(left, 1):
        current = [index]
        for right_index, right_char in enumerate(right, 1):
            insert = current[right_index - 1] + 1
            delete = previous[right_index] + 1
            substitute = previous[right_index - 1] + (0 if left_char == right_char else 2)
            current.append(min(insert, delete, substitute))
        previous = current
    return previous[-1]


def ratio(left: str, right: str) -> float:
    if not left and not right:
        return 100.0
    if not left or not right:
        return 0.0
    distance = indel_distance(left, right)
    return 100.0 * (len(left) + len(right) - distance) / (len(left) + len(right))


def token_set_ratio(left: str, right: str) -> float:
    """RapidFuzz token_set_ratio：词集合交集拼上各自余词，取最高的 indel ratio。"""
    tokens_left = set(left.split())
    tokens_right = set(right.split())
    intersection = tokens_left & tokens_right
    only_left = tokens_left - tokens_right
    only_right = tokens_right - tokens_left
    shared = " ".join(sorted(intersection))
    combined_left = f"{shared} {' '.join(sorted(only_left))}".strip()
    combined_right = f"{shared} {' '.join(sorted(only_right))}".strip()
    return max(
        ratio(shared, combined_left),
        ratio(shared, combined_right),
        ratio(combined_left, combined_right),
    )


def token_subset(left: str, right: str) -> bool:
    tokens_left = set(left.split())
    tokens_right = set(right.split())
    if not tokens_left or not tokens_right:
        return False
    return tokens_left <= tokens_right or tokens_right <= tokens_left


def strong_match(left: str, right: str, score: float, threshold: float) -> bool:
    """92 分以上，并且要么一方的词被另一方包含，要么整句也很像。

    只共享一个城市名、后面俱乐部不同的（曼联/曼城）整句分不够，不自动合并。
    """
    if score < threshold or not left or not right:
        return False
    if left == right or token_subset(left, right):
        return True
    return ratio(left, right) >= threshold


def best_name_scores(live_name: str, surfaces: list[str], threshold: float) -> tuple[float, float]:
    """返回 (能自动合并的分数, 原始 token_set 分数)。"""
    key = normalize_name(live_name)
    if not key:
        return 0.0, 0.0
    raw_best = 0.0
    strong_best = 0.0
    for surface in surfaces:
        other = normalize_name(surface)
        if not other:
            continue
        score = 100.0 if key == other else token_set_ratio(key, other)
        if score > raw_best:
            raw_best = score
        if strong_match(key, other, score, threshold) and score > strong_best:
            strong_best = score
    return strong_best, raw_best


def is_women_competition(name: str) -> bool:
    return bool(name and WOMEN_RE.search(name))


def clean_text(value) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\xa0", " ").replace("\u200b", "").split())


def surface_names(team: dict) -> list[str]:
    names = []
    stored = team.get("names") if isinstance(team.get("names"), dict) else {}
    for value in stored.values():
        text = clean_text(value)
        if text and text not in names:
            names.append(text)
    for alias in team.get("aliases") or []:
        text = clean_text(alias)
        if text and text not in names:
            names.append(text)
    return names


def _ordered_names(names: dict[str, str]) -> dict[str, str]:
    keys = ["en"] + sorted(key for key in names if key != "en")
    return {key: names[key] for key in keys if key in names and names[key]}


def translated_name(entry: dict, locale: str) -> str:
    """没有该语言，或译名和英文相同，都使用英文。"""
    english = clean_text(entry.get("en"))
    if locale == "en":
        return english
    text = clean_text(entry.get(locale))
    if text and normalize_name(text) != normalize_name(english):
        return text
    return english


def _add_alias(aliases: list[str], text: str, english: str) -> None:
    if text and text != english and text not in aliases:
        aliases.append(text)


def build_teams(apple_matches: list[dict], translations: dict, overrides: dict | None = None) -> list[dict]:
    teams: dict[str, dict] = {}
    for match in apple_matches:
        if not isinstance(match, dict):
            continue
        competition = clean_text(match.get("competition"))
        women = is_women_competition(competition)
        for side in ("home", "away"):
            team_id = clean_text(match.get(f"{side}_team_id"))
            english = clean_text(match.get(f"{side}_team"))
            if not team_id or not english:
                continue
            record = teams.get(team_id)
            if record is None:
                record = {
                    "id": team_id,
                    "apple_team_ids": [team_id],
                    "gender": "women" if women else "men",
                    "competitions": [],
                    "names": {"en": english},
                    "aliases": [],
                    "wikidata": None,
                }
                teams[team_id] = record
            elif women and record["gender"] == "men":
                record["gender"] = "mixed"
            elif not women and record["gender"] == "women":
                record["gender"] = "mixed"
            if competition and competition not in record["competitions"]:
                record["competitions"].append(competition)
            lookups = [english]
            for name in match.get(f"{side}_lookup_names") or []:
                text = clean_text(name)
                if text and text not in lookups:
                    lookups.append(text)
            for name in lookups:
                _add_alias(record["aliases"], name, record["names"]["en"])

    table = translations.get("teams") if isinstance(translations, dict) else None
    if isinstance(table, dict):
        for record in teams.values():
            keys = [record["names"].get("en") or ""] + list(record["aliases"])
            entry = None
            for key in keys:
                found = table.get(key)
                if isinstance(found, dict):
                    entry = found
                    break
            if entry is None:
                continue
            english = record["names"]["en"]
            for locale in entry:
                text = translated_name(entry, locale)
                if locale == "en":
                    if text and normalize_name(text) != normalize_name(english):
                        _add_alias(record["aliases"], text, english)
                    continue
                if not text or normalize_name(text) == normalize_name(english):
                    continue
                current = record["names"].get(locale)
                if not current:
                    record["names"][locale] = text
                elif normalize_name(current) != normalize_name(text):
                    _add_alias(record["aliases"], text, english)

    apply_overrides(teams, overrides or {})
    records = []
    for record in teams.values():
        record["competitions"] = sorted(record["competitions"])
        record["aliases"] = sorted(record["aliases"], key=lambda item: (normalize_name(item), item))
        record["names"] = _ordered_names(record["names"])
        records.append(record)
    records.sort(key=lambda item: item["id"])
    return records


def apply_overrides(teams: dict[str, dict], overrides: dict) -> None:
    rows = overrides.get("aliases") if isinstance(overrides, dict) else None
    if not isinstance(rows, list):
        return
    by_name: dict[str, list[dict]] = {}
    for record in teams.values():
        for raw in surface_names(record):
            key = normalize_name(raw)
            if not key:
                continue
            bucket = by_name.setdefault(key, [])
            if record not in bucket:
                bucket.append(record)
    for row in rows:
        if not isinstance(row, dict):
            continue
        team_id = clean_text(row.get("apple_team_id"))
        if team_id and team_id in teams:
            targets = [teams[team_id]]
        else:
            targets = by_name.get(normalize_name(clean_text(row.get("team_name"))), [])
        wikidata = clean_text(row.get("wikidata"))
        alias = clean_text(row.get("alias"))
        for record in targets:
            if wikidata:
                record["wikidata"] = wikidata
            if alias:
                _add_alias(record["aliases"], alias, record["names"].get("en") or "")


def build_name_index(teams: list[dict]) -> dict[str, set[str]]:
    """一个规范化名字可以对应多支球队，男足和女足都会留在集合里。"""
    index: dict[str, set[str]] = {}
    for team in teams:
        team_id = str(team.get("id") or "")
        if not team_id:
            continue
        for raw in surface_names(team):
            key = normalize_name(raw)
            if not usable_key(key):
                continue
            index.setdefault(key, set()).add(team_id)
    return index


def load_overrides(path: Path = OVERRIDES_PATH) -> dict:
    loaded = load_json(path)
    if not isinstance(loaded.get("aliases"), list):
        loaded["aliases"] = []
    return loaded


def write_teams(teams: list[dict], path: Path = TEAMS_PATH) -> bool:
    return write_json(path, {"teams": teams})

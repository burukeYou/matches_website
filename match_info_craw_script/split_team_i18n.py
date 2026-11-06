#!/usr/bin/env python3
"""把 translations.json 拆成页面按语言加载的队名文件。

总表继续给爬虫和球队词典用。页面文件只保留和英文原名不同的译名。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "translations.json"
OUT = ROOT / "i18n" / "teams"
PAGE_LANGS = (
    "en", "pt", "es", "zh-Hans", "zh-Hant", "fr", "it", "ru", "de", "ar",
    "hi", "bn", "id", "ms", "th", "vi", "tr", "mr", "te", "ta", "gu", "ur",
    "kn", "ml", "or", "pa", "as", "mai", "sat", "ks", "ne", "mni", "brx",
    "doi", "kok", "sd", "sa", "ja", "ko",
)


def load_source() -> dict:
    if not SOURCE.exists():
        return {}
    loaded = json.loads(SOURCE.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


def column(table: dict, lang: str) -> dict[str, str]:
    names: dict[str, str] = {}
    if not isinstance(table, dict):
        return names
    for key, entry in table.items():
        if not isinstance(entry, dict):
            continue
        english = str(entry.get("en") or key).strip()
        text = str(entry.get(lang) or "").strip()
        if text and text != english:
            names[str(key)] = text
    return names


def write_language_files() -> None:
    source = load_source()
    teams = source.get("teams") if isinstance(source.get("teams"), dict) else {}
    competitions = source.get("competitions") if isinstance(source.get("competitions"), dict) else {}
    OUT.mkdir(parents=True, exist_ok=True)
    kept = set()
    for lang in PAGE_LANGS:
        payload = {"teams": column(teams, lang), "competitions": column(competitions, lang)}
        path = OUT / f"{lang}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        kept.add(path.name)
    for path in OUT.glob("*.json"):
        if path.name not in kept:
            path.unlink()
    print(f"wrote {len(PAGE_LANGS)} team language files to {OUT}")


if __name__ == "__main__":
    write_language_files()

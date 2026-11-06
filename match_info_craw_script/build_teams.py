#!/usr/bin/env python3
"""从 Apple 赛程和 translations.json 生成 database/team_dict/teams.json。"""

from __future__ import annotations

import team_registry


def main() -> None:
    loaded = team_registry.load_json(team_registry.ROOT / "database" / "feeds" / "apple.json")
    matches = loaded.get("matches") if isinstance(loaded.get("matches"), list) else []
    teams = team_registry.build_teams(
        matches,
        team_registry.load_json(team_registry.TRANSLATIONS_PATH),
        team_registry.load_overrides(),
    )
    wrote = team_registry.write_teams(teams)
    print(f"teams {len(teams)}")
    if wrote:
        print(f"wrote {team_registry.TEAMS_PATH}")
    else:
        print(f"unchanged {team_registry.TEAMS_PATH}")


if __name__ == "__main__":
    main()

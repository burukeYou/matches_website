#!/usr/bin/env python3
"""用现有赛程检查队名聚合。不写 match_info.json。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "livetv"))
import crawl as livetv_crawl
import team_registry
import unify

MEN_EVENT = "umc.cse.2ejf8q8c9bizxt3qdwpvnmfxu"
WOMEN_EVENT = "umc.cse.2bj725or25p5suy5pljxjq2qs"
LIVE_MU = "31569"
CRAWLED_AT = "2026-11-06T06:00:00Z"


class RetainRecentTests(unittest.TestCase):
    def test_keeps_last_three_days_and_restores_livextv(self):
        crawled = "2026-11-11T02:00:00Z"
        fresh = [{
            "source": "apple",
            "source_match_id": "new",
            "match_start_time": "2026-11-10T20:00:00Z",
            "watch_sources": [{"provider": "AppleTV", "url": "https://tv.apple.com/x"}],
            "play_url": "https://tv.apple.com/x",
            "page_url": "https://tv.apple.com/x",
            "status": "finished",
        }]
        previous = [
            {
                "source": "apple",
                "source_match_id": "new",
                "match_start_time": "2026-11-10T20:00:00Z",
                "watch_sources": [
                    {"provider": "LivexTV", "url": "https://livextv.example/watch/1"},
                    {"provider": "AppleTV", "url": "https://tv.apple.com/x"},
                ],
                "status": "finished",
            },
            {
                "source": "apple",
                "source_match_id": "recent",
                "match_start_time": "2026-11-09T18:00:00Z",
                "watch_sources": [{"provider": "LivexTV", "url": "https://livextv.example/watch/9"}],
                "status": "finished",
            },
            {
                "source": "apple",
                "source_match_id": "old",
                "match_start_time": "2026-11-05T18:00:00Z",
                "watch_sources": [{"provider": "LivexTV", "url": "https://livextv.example/watch/7"}],
                "status": "finished",
            },
            {
                "source": "apple",
                "source_match_id": "ancient",
                "match_start_time": "2026-11-01T18:00:00Z",
                "watch_sources": [{"provider": "LivexTV", "url": "https://livextv.example/watch/8"}],
                "status": "finished",
            },
        ]
        merged, restored = unify.retain_recent(fresh, previous, crawled)
        by_id = {record["source_match_id"]: record for record in merged}
        self.assertEqual(restored, 1)
        self.assertIn("recent", by_id)
        self.assertNotIn("old", by_id)
        self.assertNotIn("ancient", by_id)
        self.assertEqual(by_id["new"]["play_url"], "https://livextv.example/watch/1")
        self.assertFalse(unify.official_only(by_id["new"]))

    def test_dropped_stream_is_finished_and_keeps_watch_links(self):
        crawled = "2026-11-12T09:00:00Z"
        sources = [
            {"provider": "LivexTV", "url": "https://livextv.hybrows.workers.dev/watch/32085"},
            {"provider": "AppleTV", "url": "https://tv.apple.com/x"},
        ]
        previous = [{
            "source": "livextv",
            "source_match_id": "32085",
            "match_start_time": "2026-11-12T06:10:00Z",
            "status": "live",
            "play_url": "https://livextv.hybrows.workers.dev/watch/32085",
            "page_url": "https://livextv.hybrows.workers.dev/watch/32085",
            "watch_sources": sources,
        }, {
            "source": "livextv",
            "source_match_id": "future",
            "match_start_time": "2026-11-12T19:45:00Z",
            "status": "upcoming",
            "play_url": "https://livextv.hybrows.workers.dev/watch/future",
            "watch_sources": [{"provider": "LivexTV", "url": "https://livextv.hybrows.workers.dev/watch/future"}],
        }]
        merged, restored = unify.retain_recent([], previous, crawled)
        by_id = {record["source_match_id"]: record for record in merged}
        self.assertEqual(restored, 2)
        self.assertEqual(by_id["32085"]["status"], "finished")
        self.assertEqual(by_id["32085"]["watch_sources"], sources)
        self.assertEqual(by_id["32085"]["play_url"], "https://livextv.hybrows.workers.dev/watch/32085")
        self.assertEqual(by_id["future"]["status"], "upcoming")
        self.assertEqual(by_id["future"]["play_url"], "https://livextv.hybrows.workers.dev/watch/future")


class LiveStatusTests(unittest.TestCase):
    def test_listed_stream_follows_kickoff_not_a_fixed_window(self):
        kickoff = 1_700_000_000_000
        self.assertEqual(livetv_crawl.match_status(kickoff, kickoff - 60_000), "upcoming")
        self.assertEqual(livetv_crawl.match_status(kickoff, kickoff), "live")
        self.assertEqual(livetv_crawl.match_status(kickoff, kickoff + 6 * 60 * 60 * 1000), "live")


class NormalizeTests(unittest.TestCase):
    def test_strips_club_words_and_keeps_chinese(self):
        self.assertEqual(team_registry.normalize_name("Manchester United F.C."), "manchester united")
        self.assertEqual(team_registry.normalize_name("曼彻斯特联足球俱乐部"), "曼彻斯特联")
        self.assertEqual(team_registry.normalize_name("皇家马德里队"), "皇家马德里")
        self.assertEqual(team_registry.normalize_name("N.E.C. Nijmegen"), "nec nijmegen")
        self.assertEqual(team_registry.normalize_name("TSG 1899 Hoffenheim"), "tsg 1899 hoffenheim")
        self.assertEqual(team_registry.normalize_name("AFC Ajax"), "ajax")
        self.assertEqual(team_registry.normalize_name("Bayern München"), "bayern munchen")

    def test_city_rivals_are_not_strong_matches(self):
        pairs = (
            ("manchester united", "manchester city"),
            ("manchester united", "newcastle united"),
            ("real madrid", "real sociedad"),
            ("inter milan", "ac milan"),
        )
        for left, right in pairs:
            score = team_registry.token_set_ratio(left, right)
            self.assertFalse(
                team_registry.strong_match(left, right, score, unify.AUTO_SCORE),
                f"{left} / {right} scored {score}",
            )

    def test_containment_and_spelling_are_strong(self):
        for left, right in (
            ("ajax amsterdam", "ajax"),
            ("rb salzburg", "salzburg"),
            ("tsg hoffenheim", "tsg 1899 hoffenheim"),
            ("inter milan", "inter"),
            ("celta vigo", "celta de vigo"),
            ("bayer leverkusen", "bayer 04 leverkusen"),
        ):
            score = team_registry.token_set_ratio(left, right)
            self.assertGreaterEqual(score, unify.AUTO_SCORE, f"{left} / {right} -> {score}")
            self.assertTrue(team_registry.strong_match(left, right, score, unify.AUTO_SCORE))
        # "Munich" 和 "München" 整句大约 89 分，短名 Bayern 被长名包含，仍然自动合并。
        strong, raw = team_registry.best_name_scores(
            "Bayern Munich",
            ["FC Bayern München", "Bayern", "FCB"],
            unify.AUTO_SCORE,
        )
        self.assertGreaterEqual(strong, unify.AUTO_SCORE)
        self.assertGreaterEqual(raw, unify.REVIEW_SCORE)


class PairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        apple_all = unify.load_matches(unify.APPLE_FEED)
        live = unify.load_matches(unify.LIVE_FEED)
        cls.teams = team_registry.build_teams(
            apple_all,
            team_registry.load_json(team_registry.TRANSLATIONS_PATH),
            team_registry.load_overrides(),
        )
        cls.index = team_registry.build_name_index(cls.teams)
        cls.by_id = {team["id"]: team for team in cls.teams}
        apple = [match for match in apple_all if unify.publishable(match, CRAWLED_AT)]
        cls.records, cls.report = unify.unify_with_report(apple, live, CRAWLED_AT, cls.teams)
        cls.by_source = {
            (record["source"], str(record["source_match_id"])): record for record in cls.records
        }

    def test_shared_full_name_stays_ambiguous_until_kickoff(self):
        ids = self.index[team_registry.normalize_name("Manchester United")]
        self.assertGreaterEqual(len(ids), 2)
        ids = self.index[team_registry.normalize_name("曼彻斯特联足球俱乐部")]
        self.assertGreaterEqual(len(ids), 2)
        genders = {self.by_id[team_id]["gender"] for team_id in ids}
        self.assertIn("men", genders)
        self.assertIn("women", genders)

    def test_home_feed_drops_official_sources_without_livetv(self):
        official = {"watch_sources": [{"provider": "AppleTV", "url": "https://tv.apple.com/x"}]}
        both = {"watch_sources": [
            {"provider": "LivexTV", "url": "https://livextv.example/watch/1"},
            {"provider": "AppleTV", "url": "https://tv.apple.com/x"},
        ]}
        third = {"watch_sources": [{"provider": "LivexTV", "url": "https://livextv.example/watch/1"}]}
        self.assertTrue(unify.official_only(official))
        self.assertFalse(unify.official_only(both))
        self.assertFalse(unify.official_only(third))
        self.assertFalse(unify.official_only({"watch_sources": []}))
        self.assertFalse(unify.official_only(self.by_source[("apple", MEN_EVENT)]))

    def test_manchester_united_merges_mens_match_only(self):
        merged = self.by_source[("apple", MEN_EVENT)]
        self.assertEqual(merged["match_start_time"], "2026-11-08T16:30:00Z")
        self.assertEqual(merged["competition"], "Premier League")
        providers = {item["provider"] for item in merged["watch_sources"]}
        self.assertEqual(providers, {"LivexTV", "AppleTV"})
        self.assertIn("/watch/31569", merged["play_url"] + merged["page_url"])
        self.assertNotIn(("livextv", LIVE_MU), self.by_source)
        women = self.by_source[("apple", WOMEN_EVENT)]
        self.assertEqual(women["match_start_time"], "2026-11-08T12:00:00Z")
        self.assertEqual(women["watch_sources"], [])
        unmatched_ids = {item["live_id"] for item in self.report["unmatched"]}
        self.assertNotIn(LIVE_MU, unmatched_ids)

    def paired_live(self, home: str, away: str) -> dict:
        for record in self.records:
            if record["source"] != "apple":
                continue
            if "LivexTV" not in {item["provider"] for item in record.get("watch_sources") or []}:
                continue
            names = {
                record.get("home_team"),
                record.get("away_team"),
                *(record.get("home_team_aliases") or []),
                *(record.get("away_team_aliases") or []),
            }
            if home in names and away in names:
                return record
        self.fail(f"没有合并 {home} vs {away}")

    def test_name_variants_merge_inside_the_window(self):
        inter = self.paired_live("FC Internazionale Milano", "Como 1907")
        self.assertIn("Internazionale", inter["home_team"] + inter["away_team"])
        self.assertNotIn("Miami", inter["home_team"] + inter["away_team"])
        city = self.paired_live("Nottingham Forest", "Manchester City")
        names = city["home_team"] + " " + city["away_team"]
        self.assertIn("Manchester City", names)
        self.assertNotIn("Manchester United", names)
        ajax = self.paired_live("FC Midtjylland", "AFC Ajax")
        self.assertIn("Ajax", ajax["home_team"] + ajax["away_team"])
        self.assertNotIn("Ajax II", ajax["home_team"] + " " + ajax["away_team"])
        self.paired_live("1. FSV Mainz 05", "FC Bayern München")
        self.paired_live("RSC Anderlecht", "FC Red Bull Salzburg")
        self.paired_live("Crystal Palace", "TSG 1899 Hoffenheim")
        self.paired_live("Bayer 04 Leverkusen", "Olympique de Marseille")

    def test_report_has_no_city_rival_auto_merge(self):
        for record in self.records:
            if record["source"] != "apple":
                continue
            if "LivexTV" not in {item["provider"] for item in record.get("watch_sources") or []}:
                continue
            pair = {record.get("home_team"), record.get("away_team")}
            self.assertFalse("Manchester United" in pair and "Manchester City" in pair)


if __name__ == "__main__":
    unittest.main()

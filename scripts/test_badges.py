#!/usr/bin/env python3
"""7일 배지용 파생 메타(deadline · firstSeenAt) 단위 테스트 — 네트워크 호출 없음.

실행: python3 scripts/test_badges.py

검증 시나리오
  1. parse_deadline: 명확한 종료 날짜만 뽑는다(범위 · 해 넘김 · '까지' 단일 날짜).
     상시·예산 소진 시까지·월 단위·연도 없는 단독 날짜는 추정하지 않는다(빈 문자열).
  2. apply_deadlines: period가 있는 항목에만 deadline을 붙이고, 파싱 실패 시 key를 지운다.
  3. apply_first_seen: 첫 실행이면 baselineDate=오늘로 현재 hideDate 항목을 전부 백필(→ NEW 도배 없음),
     다음 날 새로 등장한 hideDate 항목만 오늘 날짜로 기록되고 기존 항목 날짜는 유지된다.
     hideDate가 아닌 항목에는 firstSeenAt이 붙지 않는다.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect  # noqa: E402


class ParseDeadlineTest(unittest.TestCase):
    def test_clear_end_dates(self) -> None:
        cases = [
            ("2026-01-01 ~ 2026-12-31", 2026, "2026-12-31"),
            ("2026.01.01~2026.12.31", 2026, "2026-12-31"),
            ("2026.1.1. ~ 2026. 12. 31.", 2026, "2026-12-31"),
            ("2026. 6. 15.(월) ~ 2026. 12. 31.(목)", 2026, "2026-12-31"),
            ("2026.10.6.~2026.12.31.", 2026, "2026-12-31"),
            ("'26.7.1.~12.31.(하반기)", 2026, "2026-12-31"),
            ("2026. 11. 9.(월) ~ 11. 20.(금)", 2026, "2026-11-20"),
            ("2026. 7. 30. (목) ~ 8. 31. (월)", 2026, "2026-08-31"),
            ("2026.7.28(화)~8.18.(화) 18:00까지", 2026, "2026-08-18"),
            ("2026.10.19(월)~ 2026년 11월 30일(월) 오전 10시까지", 2026, "2026-11-30"),
            ("2025년 1월1일~12월 10일(예산 소진 시 조기 종료)", 2026, "2025-12-10"),
            ("1차: 2026.3.16.~4.9. 2차: 2026.7.9.~7.27.", 2026, "2026-07-27"),
            ("2026.3.4~3.20.,9.1.~9.23.", 2026, "2026-09-23"),
            ("2026년 12월 14일(월) 오전 10시까지", 2026, "2026-12-14"),
            ("2026. 3. 2. ~ 2027. 3. 1. 기간 중에 발생한 사고에 대해 3년 이내 청구 가능", 2026, "2027-03-01"),
        ]
        for period, year, want in cases:
            with self.subTest(period=period):
                self.assertEqual(collect.parse_deadline(period, year), want)

    def test_year_rollover(self) -> None:
        self.assertEqual(collect.parse_deadline("2026. 12. 20. ~ 1. 5.", 2026), "2027-01-05")

    def test_ambiguous_or_open_ended_are_skipped(self) -> None:
        cases = [
            "상시 신청",
            "2026. 02. 23. ~ 예산소진 시까지",
            "2026.1.2. ~ 예산 소진시까지",
            "2026. 8. 10.(월) ~ [10,000명 선착순 마감 ]",
            "공고일 ~ 9. 30.(화)",
            "2026. 4. ~ 2026. 11.",
            "2026년 7월 ~ 9월",
            "매년 3월 ~ 5월",
            "2026. 8. 11.(화)",
            "11/2(월) ~ 11/30(월)까지",
            "매월 20일까지(예산소진시 조기 마감)",
            "본인 생일달 15일까지 신청",
            "2026년 상반기",
            "",
        ]
        for period in cases:
            with self.subTest(period=period):
                self.assertEqual(collect.parse_deadline(period, 2026), "")


class ApplyDeadlinesTest(unittest.TestCase):
    def test_sets_and_clears_deadline(self) -> None:
        notices = [
            {"id": "a", "period": "2026-01-01 ~ 2026-12-31"},
            {"id": "b", "period": "상시 신청", "deadline": "2020-01-01"},
            {"id": "c"},
        ]
        n = collect.apply_deadlines(notices, default_year=2026)
        self.assertEqual(n, 1)
        self.assertEqual(notices[0]["deadline"], "2026-12-31")
        self.assertNotIn("deadline", notices[1])
        self.assertNotIn("deadline", notices[2])


class FirstSeenTest(unittest.TestCase):
    def test_initial_backfill_then_new_item_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "first-seen.json"
            day1 = [
                {"id": "gov24-1", "hideDate": True},
                {"id": "gov24-2", "hideDate": True},
                {"id": "news-1", "publishedAt": "2026-12-27"},
            ]
            r1 = collect.apply_first_seen(day1, path, "2026-12-28")
            self.assertEqual(r1["baselineDate"], "2026-12-28")
            self.assertEqual(r1["added"], 2)
            self.assertEqual(day1[0]["firstSeenAt"], "2026-12-28")
            self.assertEqual(day1[1]["firstSeenAt"], "2026-12-28")
            self.assertNotIn("firstSeenAt", day1[2])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["baselineDate"], "2026-12-28")
            self.assertEqual(saved["seen"], {"gov24-1": "2026-12-28", "gov24-2": "2026-12-28"})

            # 다음 날: 기존 항목 날짜 유지, 새로 등장한 항목만 오늘 날짜
            day2 = [
                {"id": "gov24-1", "hideDate": True},
                {"id": "gov24-2", "hideDate": True},
                {"id": "gov24-3", "hideDate": True},
            ]
            r2 = collect.apply_first_seen(day2, path, "2026-12-29")
            self.assertEqual(r2["added"], 1)
            self.assertEqual(r2["baselineDate"], "2026-12-28")
            self.assertEqual([n["firstSeenAt"] for n in day2], ["2026-12-28", "2026-12-28", "2026-12-29"])
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["seen"]["gov24-3"], "2026-12-29")
            self.assertEqual(saved["updatedAt"], "2026-12-29")

    def test_vanished_entries_are_pruned_after_retention(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "first-seen.json"
            path.write_text(json.dumps({
                "updatedAt": "2026-11-01", "baselineDate": "2026-11-01",
                "seen": {"gone-old": "2026-11-01", "gone-new": "2026-12-20", "stay": "2026-11-01"},
            }), encoding="utf-8")
            notices = [{"id": "stay", "hideDate": True}]
            collect.apply_first_seen(notices, path, "2026-12-28")
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("gone-old", saved["seen"])
            self.assertIn("gone-new", saved["seen"])
            self.assertEqual(saved["seen"]["stay"], "2026-11-01")
            self.assertEqual(saved["baselineDate"], "2026-11-01")


if __name__ == "__main__":
    unittest.main(verbosity=2)

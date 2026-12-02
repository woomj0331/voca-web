#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - voca-web - 확장 기능 테스트: 발음기호·예문, 즐겨찾기, XP·레벨·연속 학습, 대시보드 API (EXT-01~06)
# 파일 위치: tests/test_extras.py

import os
import re
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "voca_import_check.db"))

import db
import progress
import store
from test_web import SAMPLE_CSV, WebTestCase


class ProgressLogicTest(unittest.TestCase):
    def test_xp_and_level(self):                       # EXT-02
        self.assertEqual(progress.total_xp(2, 3, 4), 2 * 5 + 3 * 10 + 4 * 3)
        self.assertEqual(progress.level_of(0), (1, 0, 100))
        self.assertEqual(progress.level_of(99), (1, 99, 100))
        self.assertEqual(progress.level_of(250), (3, 50, 100))

    def test_streak_counts_back_from_today_or_yesterday(self):     # EXT-03
        today = date(2026, 12, 2)
        days = {today, today - timedelta(days=1), today - timedelta(days=2), today - timedelta(days=4)}
        self.assertEqual(progress.streak_days(days, today), 3)             # 4일 전은 끊겨서 제외
        self.assertEqual(progress.streak_days(days - {today}, today), 2)   # 오늘 아직이면 어제부터
        self.assertEqual(progress.streak_days({today - timedelta(days=3)}, today), 0)
        self.assertEqual(progress.streak_days(set(), today), 0)

    def test_percent_is_clamped(self):
        self.assertEqual(progress.percent(1, 3), 33)
        self.assertEqual(progress.percent(5, 3), 100)
        self.assertEqual(progress.percent(1, 0), 0)


class WordFieldsTest(WebTestCase):
    """EXT-04: 발음기호·예문은 선택 칸이다. 없으면 비워 두고 지어내지 않는다."""

    def test_optional_fields_are_saved_and_shown(self):
        self.client.post("/words/add", data={"term": "apple", "meaning": "사과",
                                             "pronunciation": "/ˈæp.əl/", "example": "I eat an apple."})
        self.add("book", "책")
        words = self.client.get("/words").get_data(as_text=True)
        self.assertIn("/ˈæp.əl/", words)
        self.assertIn("I eat an apple.", words)
        rows = self.rows("SELECT term, pronunciation, example FROM words ORDER BY id")
        self.assertEqual(tuple(rows[1]), ("book", "", ""))                 # 안 적으면 빈 칸

    def test_study_card_shows_fields_only_when_present(self):
        self.client.post("/words/add", data={"term": "apple", "meaning": "사과",
                                             "pronunciation": "/ˈæp.əl/", "example": "I eat an apple."})
        card = self.client.get("/study?day=1&per_day=5").get_data(as_text=True)
        self.assertIn('class="phon"', card)
        self.assertIn("I eat an apple.", card)
        self.client.post("/words/1/delete")
        self.add("book", "책")
        card = self.client.get("/study?day=1&per_day=5").get_data(as_text=True)
        self.assertNotIn('class="phon"', card)
        self.assertNotIn('class="example"', card)

    def test_edit_updates_fields(self):
        self.add("apple", "사과")
        self.client.post("/words/1/edit", data={"term": "apple", "meaning": "사과", "pronunciation": "p", "example": "e"})
        self.assertEqual(tuple(self.rows("SELECT pronunciation, example FROM words")[0]), ("p", "e"))

    def test_csv_with_four_columns_and_two_columns(self):
        data = "영단어,뜻,발음기호,예문\napple,사과,/a/,An apple.\nbook,책\n".encode("utf-8-sig")
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(store.import_csv(conn, data), (2, 0, 0))
        finally:
            conn.close()
        rows = self.rows("SELECT term, pronunciation, example FROM words ORDER BY id")
        self.assertEqual([tuple(r) for r in rows], [("apple", "/a/", "An apple."), ("book", "", "")])

    def test_old_database_gets_new_columns_and_keeps_data(self):
        old_path = os.path.join(self.tmp.name, "old.db")
        old = sqlite3.connect(old_path)
        old.executescript(
            "CREATE TABLE words (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " term TEXT NOT NULL COLLATE NOCASE UNIQUE, meaning TEXT NOT NULL, created_at TEXT NOT NULL);"
            "INSERT INTO words (term, meaning, created_at) VALUES ('apple', '사과', '2026-11-25T00:00:00');")
        old.commit()
        old.close()
        db.init_db(old_path)
        db.init_db(old_path)                                 # 두 번 불러도 안전하다
        conn = db.connect(old_path)
        try:
            row = conn.execute("SELECT term, meaning, pronunciation, example FROM words").fetchone()
            self.assertEqual(tuple(row), ("apple", "사과", "", ""))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0], 0)
        finally:
            conn.close()


class FavoriteTest(WebTestCase):
    """EXT-05: 즐겨찾기."""

    def setUp(self):
        super().setUp()
        self.add("apple", "사과")
        self.add("book", "책")

    def toggle(self, word_id):
        return self.client.post("/api/favorites", json={"word_id": word_id})

    def test_toggle_on_and_off_via_api(self):
        on = self.toggle(1).get_json()
        self.assertEqual((on["favorite"], on["count"]), (True, 1))
        off = self.toggle(1).get_json()
        self.assertEqual((off["favorite"], off["count"]), (False, 0))
        self.assertEqual(self.rows("SELECT * FROM favorites"), [])

    def test_unknown_or_bad_word_is_rejected(self):
        self.assertEqual(self.toggle(999).status_code, 404)
        self.assertEqual(self.client.post("/api/favorites", json={"word_id": "x"}).status_code, 404)
        self.assertEqual(self.client.post("/api/favorites", data="not json").status_code, 404)

    def test_filter_and_list_api(self):
        self.toggle(2)
        only = self.client.get("/words?fav=1").get_data(as_text=True)
        self.assertIn("book", only)
        self.assertNotIn(">apple<", only)
        self.assertEqual([w["term"] for w in self.client.get("/api/favorites").get_json()["words"]], ["book"])
        self.toggle(2)                                      # 끄면 빈 안내가 나온다
        self.assertIn("즐겨찾기한 단어가 없습니다", self.client.get("/words?fav=1").get_data(as_text=True))

    def test_form_fallback_redirects_only_inside_the_site(self):
        ok = self.client.post("/words/1/favorite", data={"next": "/study?day=1"})
        self.assertEqual(ok.headers["Location"], "/study?day=1")
        for evil in ("//evil.example/x", "https://evil.example", ""):
            location = self.client.post("/words/1/favorite", data={"next": evil}).headers["Location"]
            self.assertTrue(location.startswith("/words"), evil)
        self.assertEqual(self.client.post("/words/999/favorite").status_code, 404)

    def test_star_is_shown_as_on(self):
        self.toggle(1)
        self.assertRegex(self.client.get("/words").get_data(as_text=True), r'class="fav-btn on"')
        self.assertRegex(self.client.get("/study?day=1&per_day=5").get_data(as_text=True), r'class="fav-btn on"')

    def test_deleting_a_word_removes_its_favorite(self):
        self.toggle(1)
        self.client.post("/words/1/delete")
        self.assertEqual(self.rows("SELECT * FROM favorites"), [])


class DashboardTest(WebTestCase):
    """EXT-01~03: 레벨·XP·연속 학습·오늘 목표·최근 7일. 값은 모두 DB 이력으로 계산한다."""

    def test_empty_database(self):
        data = self.client.get("/api/dashboard").get_json()
        self.assertEqual((data["xp"], data["level"], data["streak_days"]), (0, 1, 0))
        self.assertEqual((data["today"]["done"], data["accuracy"], data["favorites"]), (0, 0, 0))
        self.assertEqual(len(data["week"]), 7)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertIsNone(self.client.get("/api/words/today").get_json()["word"])

    def test_values_follow_history(self):
        self.load_sample()
        page = self.client.get("/study?day=1&per_day=5").get_data(as_text=True)
        word_id = re.search(r'name="word_id" value="(\d+)"', page).group(1)
        self.client.post("/study/next", data={"day": 1, "per_day": 5, "i": 0, "word_id": word_id, "tag": "new"})
        self.finish_exam()                                  # 5문항 모두 오답
        data = self.client.get("/api/dashboard").get_json()
        self.assertEqual(data["xp"], 1 * 5 + 5 * 3)         # 암기 1장 + 오답 5개
        self.assertEqual((data["level"], data["level_xp"]), (1, 20))
        self.assertEqual((data["today"]["done"], data["today"]["goal"]), (6, 10))
        self.assertEqual(data["today"]["percent"], 60)
        self.assertEqual((data["accuracy"], data["answered"]), (0, 5))
        self.assertEqual((data["streak_days"], data["studied_words"], data["total_words"]), (1, 1, 31))
        self.assertEqual(data["week"][-1]["total"], 6)
        self.assertEqual(data["week"][-1]["date"], date.today().isoformat())

    def test_goal_follows_the_per_day_setting(self):
        self.load_sample()
        self.client.post("/settings", data={"per_day": "5", "prev_ratio": "30", "wrong_ratio": "20",
                                            "exam_count": "5", "exam_direction": "en_ko", "exam_types": ["short"]})
        self.assertEqual(self.client.get("/api/dashboard").get_json()["today"]["goal"], 5)

    def test_level_up_and_streak_over_several_days(self):
        self.load_sample()
        conn = db.connect(self.db_path)
        try:
            for back in range(3):                           # 오늘 포함 3일 연속, 하루 암기 카드 30장
                stamp = (date.today() - timedelta(days=back)).isoformat() + "T09:00:00"
                for _ in range(30):
                    conn.execute("INSERT INTO study_log (word_id, day, tag, studied_at, user_id) VALUES (1, 1, 'new', ?, ?)",
                                 (stamp, self.uid))
            conn.commit()
        finally:
            conn.close()
        data = self.client.get("/api/dashboard").get_json()
        self.assertEqual(data["xp"], 90 * 5)
        self.assertEqual((data["level"], data["level_xp"]), (5, 50))
        self.assertEqual(data["streak_days"], 3)
        self.assertEqual(data["today"]["percent"], 100)
        self.assertTrue(data["today"]["goal_reached"])
        self.assertEqual([d["total"] for d in data["week"]], [0, 0, 0, 0, 30, 30, 30])   # 날짜별로 따로

    def test_week_graph_keeps_each_day_separate(self):
        """회귀: study_log.day(일차)가 모두 같아도 날짜별 막대는 따로 나와야 한다."""
        self.load_sample()
        conn = db.connect(self.db_path)
        try:
            for back, count in {6: 4, 5: 9, 3: 12, 1: 15}.items():
                stamp = (date.today() - timedelta(days=back)).isoformat() + "T09:00:00"
                for _ in range(count):
                    conn.execute("INSERT INTO study_log (word_id, day, tag, studied_at, user_id) VALUES (1, 1, 'new', ?, ?)",
                                 (stamp, self.uid))
            conn.commit()
        finally:
            conn.close()
        week = self.client.get("/api/dashboard").get_json()["week"]
        self.assertEqual([d["studied"] for d in week], [4, 9, 0, 12, 0, 15, 0])
        self.assertEqual(len(set(d["date"] for d in week)), 7)

    def test_home_page_shows_dashboard_and_word_of_day(self):
        self.client.post("/words/add", data={"term": "apple", "meaning": "사과", "pronunciation": "/a/", "example": "An apple."})
        home = self.client.get("/").get_data(as_text=True)
        for text in ("오늘의 영어단어", "apple", "/a/", "An apple.", "오늘 목표", "최근 7일 학습량", "Lv."):
            self.assertIn(text, home)
        today = self.client.get("/api/words/today").get_json()["word"]
        self.assertEqual((today["term"], today["favorite"]), ("apple", False))

    def test_word_of_day_is_stable_within_a_day(self):
        self.load_sample()
        first = self.client.get("/api/words/today").get_json()["word"]["term"]
        self.assertEqual(first, self.client.get("/api/words/today").get_json()["word"]["term"])
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(store.word_of_day(conn, date(2026, 12, 2)).id,
                             store.word_of_day(conn, date(2026, 12, 2)).id)
            self.assertNotEqual(store.word_of_day(conn, date(2026, 12, 2)).id,
                                store.word_of_day(conn, date(2026, 12, 3)).id)   # 다음 날은 다른 단어
        finally:
            conn.close()


class ExtraWordsFileTest(WebTestCase):
    """samples/extra_words_100.csv: 추가 단어 100개가 깨지지 않고, 기존 샘플과 겹치지 않는다."""

    EXTRA_CSV = os.path.join(os.path.dirname(__file__), "..", "samples", "extra_words_100.csv")

    @staticmethod
    def read_rows(path):
        import csv
        with open(path, encoding="utf-8-sig", newline="") as handle:
            return list(csv.reader(handle))[1:]

    def test_100_unique_words_that_do_not_overlap_the_sample(self):
        extra, sample = self.read_rows(self.EXTRA_CSV), self.read_rows(SAMPLE_CSV)
        self.assertEqual(len(extra), 100)
        self.assertTrue(all(len(row) == 2 and row[0].strip() and row[1].strip() for row in extra))
        for column in (0, 1):                                    # 영단어, 뜻 모두
            values = [row[column].lower() for row in extra]
            self.assertEqual(len(set(values)), 100)
            self.assertFalse(set(values) & {row[column].lower() for row in sample})

    def test_both_files_import_without_duplicates_and_exams_still_work(self):
        self.load_sample()                                       # 31개
        with open(self.EXTRA_CSV, "rb") as handle:
            response = self.client.post("/words/import", data={"csv_file": (handle, "extra.csv")},
                                        content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("100개 등록, 중복 0개 건너뜀, 형식 오류 0개 건너뜀", response.get_data(as_text=True))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM words")[0][0], 131)
        # 뜻이 모두 달라야 4지선다·한→영 문제가 모호하지 않다
        self.assertEqual(self.rows("SELECT COUNT(DISTINCT meaning) FROM words")[0][0], 131)
        self.assertEqual(self.client.get("/study?day=1&per_day=10").status_code, 200)
        self.assertEqual(self.start().status_code, 302)


if __name__ == "__main__":
    unittest.main()

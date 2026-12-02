#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-25 - voca-web - 웹 흐름 테스트: 등록·CSV·암기·시험·통계 (VOCA-FR-001~034, NFR-003)
# 파일 위치: tests/test_web.py

import io
import os
import re
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "voca_import_check.db"))

import auth
import db
import store
from app import create_app

SAMPLE_CSV = os.path.join(os.path.dirname(__file__), "..", "samples", "sample_words.csv")
auth.ITERATIONS = 1000          # 테스트에서는 비밀번호 해시 반복을 낮춰 빠르게 돌린다(운영값은 auth.py)
TEST_USER = "tester"
TEST_PASSWORD = "tester-pass-1"


class WebTestCase(unittest.TestCase):
    """빈 DB 에서 시작하고, 계정 하나(tester)로 가입·로그인한 상태의 client 를 준비한다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "sub", "voca.db")   # 상위 폴더도 없는 빈 상태
        self.client = create_app(self.db_path).test_client()
        self.register(self.client, TEST_USER, TEST_PASSWORD)
        self.uid = 1                                                    # 처음 가입한 계정의 번호

    @staticmethod
    def register(client, username, password):
        return client.post("/register", data={"username": username, "password": password,
                                               "password2": password})

    @staticmethod
    def login(client, username, password):
        return client.post("/login", data={"username": username, "password": password})

    def new_client(self, username=None, password=None):
        """같은 DB 를 쓰는 다른 브라우저. 계정을 주면 가입까지 한다."""
        client = create_app(self.db_path).test_client()
        if username:
            self.register(client, username, password or "other-pass-1")
        return client

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, term, meaning):
        return self.client.post("/words/add", data={"term": term, "meaning": meaning},
                                follow_redirects=True)

    def load_sample(self):
        with open(SAMPLE_CSV, "rb") as handle:
            return self.client.post("/words/import", data={"csv_file": (handle, "w.csv")},
                                    content_type="multipart/form-data", follow_redirects=True)

    def rows(self, sql):
        conn = db.connect(self.db_path)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def start(self, **overrides):
        data = {"count": "5", "direction": "mixed", "types": ["short", "mc4", "ox"]}
        data.update(overrides)
        return self.client.post("/exam/start", data=data)

    def finish_exam(self):
        response = self.start()
        self.assertEqual(response.status_code, 302)
        exam_id = int(re.search(r"/exam/(\d+)/1", response.headers["Location"]).group(1))
        for seq in range(1, 6):
            page = self.client.get(f"/exam/{exam_id}/{seq}").get_data(as_text=True)
            self.assertIn(f"시험 {seq} / 5", page)
            self.client.post(f"/exam/{exam_id}/{seq}", data={"response": "zzz-wrong"})
        return exam_id


class DatabaseInitTest(WebTestCase):
    def test_tables_created_from_empty(self):
        names = {r["name"] for r in self.rows("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"words", "study_log", "exams", "exam_items"} <= names)

    def test_every_page_opens_when_empty(self):
        for path in ("/", "/words", "/study", "/exam"):
            self.assertEqual(self.client.get(path).status_code, 200, path)


class WordsTest(WebTestCase):
    def test_add_and_list(self):                       # VOCA-FR-001, 002
        self.assertIn("등록 완료", self.add("apple", "사과").get_data(as_text=True))
        self.assertIn("사과", self.client.get("/words").get_data(as_text=True))

    def test_duplicate_is_rejected_case_insensitive(self):
        self.add("apple", "사과")
        self.assertIn("이미 등록", self.add("APPLE", "다른 뜻").get_data(as_text=True))
        self.assertEqual(len(self.rows("SELECT * FROM words")), 1)

    def test_edit_and_delete(self):
        self.add("apple", "사과")
        word_id = self.rows("SELECT id FROM words")[0]["id"]
        self.client.post(f"/words/{word_id}/edit", data={"term": "apple", "meaning": "애플"})
        self.assertEqual(self.rows("SELECT meaning FROM words")[0]["meaning"], "애플")
        self.client.post(f"/words/{word_id}/delete")
        self.assertEqual(self.rows("SELECT * FROM words"), [])

    def test_search_by_term_and_meaning(self):         # VOCA-FR-004
        self.add("apple", "사과")
        self.add("book", "책")
        by_term = self.client.get("/words?q=app").get_data(as_text=True)
        by_meaning = self.client.get("/words?q=책").get_data(as_text=True)
        self.assertIn("apple", by_term)
        self.assertNotIn(">book<", by_term)
        self.assertIn("book", by_meaning)

    def test_search_treats_percent_literally(self):
        self.add("apple", "사과")
        self.assertNotIn(">apple<", self.client.get("/words?q=%25").get_data(as_text=True))

    def test_csv_import_with_bom_and_duplicates(self):  # VOCA-FR-003
        self.add("apple", "기존 뜻")
        text = self.load_sample().get_data(as_text=True)
        self.assertIn("중복 1개", text)
        count = self.rows("SELECT COUNT(*) AS n FROM words")[0]["n"]
        self.assertEqual(count, 31)                     # sample 31단어, apple 은 기존 것 유지
        self.assertEqual(self.rows("SELECT meaning FROM words WHERE term='apple'")[0]["meaning"],
                         "기존 뜻")

    def test_csv_import_2000_rows_is_fast(self):       # 행마다 commit 하면 13초 걸렸다
        rows = ["영단어,뜻"] + [f"word{i:04d},뜻{i:04d}" for i in range(1, 2001)]
        data = "\r\n".join(rows).encode("utf-8-sig")
        started = time.time()
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(store.import_csv(conn, data), (2000, 0, 0))
        finally:
            conn.close()
        self.assertLess(time.time() - started, 3)

    def test_csv_invalid_rows_skipped_and_wrong_encoding(self):
        data = "영단어,뜻\nonly_one\n,빈단어\nok,좋아\n".encode("utf-8-sig")
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(store.import_csv(conn, data), (1, 0, 2))
        finally:
            conn.close()   # 닫지 않으면 Windows 에서 임시 폴더를 지울 때 DB 파일이 잠긴다
        response = self.client.post("/words/import", content_type="multipart/form-data",
                                    data={"csv_file": (io.BytesIO("가나다".encode("cp949")), "x.csv")},
                                    follow_redirects=True)
        self.assertIn("UTF-8", response.get_data(as_text=True))


class StudyTest(WebTestCase):
    def test_study_logs_each_card(self):               # VOCA-FR-012, 014
        self.load_sample()
        page = self.client.get("/study?day=1&per_day=5").get_data(as_text=True)
        self.assertIn("1 / 5", page)
        word_id = re.search(r'name="word_id" value="(\d+)"', page).group(1)
        self.client.post("/study/next", data={"day": 1, "per_day": 5, "i": 0, "word_id": word_id,
                                              "tag": "new"})
        rows = self.rows("SELECT * FROM study_log")
        self.assertEqual((len(rows), rows[0]["day"], rows[0]["tag"]), (1, 1, "new"))

    def test_study_finish_page_and_bad_input(self):
        self.load_sample()
        self.assertIn("암기를 마쳤습니다", self.client.get("/study?day=1&per_day=5&i=5").get_data(as_text=True))
        bad = self.client.post("/study/next", data={"day": 1, "word_id": 99999, "tag": "new"})
        self.assertEqual(bad.status_code, 400)


class ExamTest(WebTestCase):
    def test_exam_needs_words(self):
        self.assertIn("먼저 단어를", self.client.get(self.start().headers["Location"]).get_data(as_text=True))

    def test_exam_requires_a_type(self):
        self.load_sample()
        self.assertIn("형식을 하나", self.client.get(self.start(types=[]).headers["Location"]).get_data(as_text=True))

    def test_full_exam_flow_and_history(self):         # VOCA-FR-021, 025, 026
        self.load_sample()
        exam_id = self.finish_exam()
        result = self.client.get(f"/exam/{exam_id}/result").get_data(as_text=True)
        self.assertIn("/ 5 정답", result)
        items = self.rows(f"SELECT * FROM exam_items WHERE exam_id={exam_id}")
        self.assertEqual(len(items), 5)
        self.assertTrue(all(i["answered_at"] and i["correct"] in (0, 1) and i["qtype"] and i["direction"]
                            for i in items))
        self.assertIsNotNone(self.rows(f"SELECT finished_at FROM exams WHERE id={exam_id}")[0][0])

    def test_answer_cannot_be_changed_twice(self):
        self.load_sample()
        response = self.start(count="1", types=["short"])
        exam_id = int(re.search(r"/exam/(\d+)/1", response.headers["Location"]).group(1))
        item = self.rows(f"SELECT answer_json FROM exam_items WHERE exam_id={exam_id}")[0]
        correct_text = __import__("json").loads(item["answer_json"])
        self.client.post(f"/exam/{exam_id}/1", data={"response": "wrong"})
        self.client.post(f"/exam/{exam_id}/1", data={"response": correct_text})
        self.assertEqual(self.rows(f"SELECT correct FROM exam_items WHERE exam_id={exam_id}")[0][0], 0)

    def test_mc4_needs_four_words(self):
        for i in range(3):
            self.add(f"w{i}", f"뜻{i}")
        self.assertIn("4개 이상", self.client.get(self.start(types=["mc4"]).headers["Location"]).get_data(as_text=True))


class StatsTest(WebTestCase):
    def test_stats_come_from_history(self):            # VOCA-FR-031~034
        self.load_sample()
        page = self.client.get("/study?day=1&per_day=5").get_data(as_text=True)
        word_id = re.search(r'name="word_id" value="(\d+)"', page).group(1)
        self.client.post("/study/next", data={"day": 1, "per_day": 5, "i": 0, "word_id": word_id, "tag": "new"})
        self.finish_exam()
        stats = self.client.get("/?per_day=5").get_data(as_text=True)
        self.assertIn("암기한 단어 1 / 31개", stats)
        self.assertIn("1회", stats)                                     # 회차별
        self.assertIn("0 / 5", stats)                                   # 전부 오답
        self.assertRegex(stats, r"<td>1 / 1</td>")                      # TOP 오답 단어의 틀린 횟수


class SettingsTest(WebTestCase):
    """VOCA-FR-061, 062: 설정 화면에서 바꾼 값이 DB에 저장되고 다른 화면에 반영된다."""

    FORM = {"per_day": "5", "prev_ratio": "60", "wrong_ratio": "0", "exam_count": "7",
            "exam_direction": "ko_en", "exam_types": ["ox", "mc4"]}

    def save(self, **overrides):
        data = dict(self.FORM)
        data.update(overrides)
        return self.client.post("/settings", data=data)

    def test_empty_db_shows_defaults(self):
        page = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('name="per_day" value="10"', page)
        self.assertIn('name="prev_ratio" value="30"', page)
        self.assertIn('name="exam_count" value="10"', page)

    def test_saved_values_survive_restart(self):       # VOCA-FR-062
        self.assertEqual(self.save().status_code, 302)
        restarted = create_app(self.db_path).test_client()    # 앱을 새로 띄워도 DB에서 읽는다
        self.login(restarted, TEST_USER, TEST_PASSWORD)
        page = restarted.get("/settings").get_data(as_text=True)
        self.assertIn('name="per_day" value="5"', page)
        self.assertIn('name="prev_ratio" value="60"', page)
        self.assertRegex(page, r'value="ko_en" checked')
        self.assertRegex(page, r'value="ox" checked')
        self.assertNotRegex(page, r'value="short" checked')
        self.assertEqual(len(self.rows("SELECT * FROM settings")), 6)

    def test_saving_twice_overwrites(self):
        self.save()
        self.save(per_day="8")
        self.assertEqual(self.rows("SELECT value FROM settings WHERE name = 'per_day'")[0][0], "8")

    def test_invalid_input_is_not_saved(self):
        for bad in ({"per_day": "0"}, {"per_day": "abc"}, {"prev_ratio": "101"},
                    {"exam_count": "1000"}, {"exam_direction": "zz"}, {"exam_types": []}):
            response = self.save(**bad)
            self.assertEqual(response.status_code, 400, bad)
        self.assertEqual(self.rows("SELECT * FROM settings"), [])

    def test_per_day_setting_drives_study_and_stats(self):
        self.load_sample()                                # 31개
        self.save(per_day="5")
        study = self.client.get("/study").get_data(as_text=True)
        self.assertIn("1 / 5", study)
        self.assertIn("전체 7일차", study)                 # ceil(31 / 5)
        self.assertIn("하루 5개 기준", self.client.get("/").get_data(as_text=True))
        override = self.client.get("/study?per_day=3").get_data(as_text=True)
        self.assertIn("1 / 3", override)                  # 주소에 적은 값이 우선

    def test_ratio_setting_changes_review_count(self):
        self.load_sample()
        self.save(per_day="10", prev_ratio="60")
        study = self.client.get("/study?day=2").get_data(as_text=True)
        self.assertIn("1 / 16", study)                    # 신규 10 + 전날 복습 ceil(10 × 0.6) = 6
        self.assertIn("전날 복습 60%", study)

    def test_exam_form_uses_saved_defaults(self):
        self.save()
        page = self.client.get("/exam").get_data(as_text=True)
        self.assertIn('name="count" value="7"', page)
        self.assertRegex(page, r'value="ko_en" checked')
        self.assertRegex(page, r'value="ox" checked')
        self.assertNotRegex(page, r'value="short" checked')


class LinkRuleTest(WebTestCase):
    """R-04: 첫 화면과 주요 화면의 주소는 따옴표로 감싼 '/' 시작 경로여야 한다."""

    def test_no_host_or_unquoted_attributes(self):
        self.load_sample()
        for path in ("/", "/words", "/words?fav=1", "/study", "/exam", "/settings"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertNotRegex(html, r"https?://", path)
            self.assertNotRegex(html, r"""(?:href|src|action)=[^"'\s]""", path)
        css = self.client.get("/static/style.css")
        self.assertEqual(css.status_code, 200)
        css.close()


if __name__ == "__main__":
    unittest.main()

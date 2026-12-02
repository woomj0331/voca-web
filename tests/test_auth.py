#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - voca-web - 로그인·계정별 데이터 테스트 (VOCA-FR-041, 042, 043, 062)
# 파일 위치: tests/test_auth.py

import os
import re
import sqlite3
import sys
import tempfile
import unittest
from urllib.parse import unquote_plus

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "voca_import_check.db"))

import auth
import db
import settings
import store
import users
from app import create_app
from test_web import TEST_PASSWORD, TEST_USER, WebTestCase


class AuthLogicTest(unittest.TestCase):
    """auth.py: 해시·검증·로그인 제한·세션 키 (DB·웹 없이)."""

    def setUp(self):
        self._iterations = auth.ITERATIONS
        auth.ITERATIONS = 1000

    def tearDown(self):
        auth.ITERATIONS = self._iterations

    def test_hash_is_salted_and_verifiable(self):                # FR-042
        first, second = auth.hash_password("correct-horse"), auth.hash_password("correct-horse")
        self.assertNotEqual(first, second)                        # 소금이 달라 같은 비밀번호도 다르게 저장
        self.assertTrue(first.startswith("pbkdf2_sha256$1000$"))
        self.assertNotIn("correct-horse", first)
        self.assertTrue(auth.verify_password("correct-horse", first))
        self.assertFalse(auth.verify_password("correct-horsE", first))

    def test_verify_rejects_malformed_values(self):
        for broken in ("", "plain-text", "pbkdf2_sha256$x$y$z", "md5$1$00$00", None):
            self.assertFalse(auth.verify_password("pw", broken), broken)

    def test_username_and_password_rules(self):
        for ok in ("abc", "홍길동", "user_01", "a" * 20):
            self.assertIsNone(auth.validate_username(ok), ok)
        for bad in ("ab", "a" * 21, "has space", "bad!", "a@b", ""):
            self.assertIsNotNone(auth.validate_username(bad), bad)
        self.assertIsNone(auth.validate_password("12345678", "12345678"))
        self.assertIn("8자", auth.validate_password("1234567"))
        self.assertIn("일치", auth.validate_password("12345678", "12345679"))
        self.assertIsNotNone(auth.validate_password("x" * 129))

    def test_throttle_blocks_then_releases(self):
        now = [0.0]
        throttle = auth.LoginThrottle(max_failures=3, block_seconds=60, clock=lambda: now[0])
        for _ in range(2):
            throttle.record_failure("k")
        self.assertFalse(throttle.is_blocked("k"))
        throttle.record_failure("k")
        self.assertTrue(throttle.is_blocked("k"))
        self.assertFalse(throttle.is_blocked("other"))
        now[0] = 61
        self.assertFalse(throttle.is_blocked("k"))               # 시간이 지나면 풀린다
        throttle.record_failure("k")
        throttle.reset("k")
        throttle.record_failure("k")
        self.assertFalse(throttle.is_blocked("k"))               # 성공하면 센 횟수를 지운다

    def test_secret_key_from_env_file_and_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            db_file = os.path.join(folder, "sub", "voca.db")
            saved = os.environ.pop("SECRET_KEY", None)
            try:
                first = auth.load_secret_key(db_file)
                self.assertEqual(len(first), 64)
                self.assertEqual(first, auth.load_secret_key(db_file))   # 두 번째(다른 워커)도 같은 키
                os.environ["SECRET_KEY"] = "from-env"
                self.assertEqual(auth.load_secret_key(db_file), "from-env")   # 환경변수가 우선
                del os.environ["SECRET_KEY"]
                blocked = os.path.join(folder, "file-not-dir")
                open(blocked, "w").close()                                 # 폴더를 만들 수 없는 위치
                self.assertEqual(len(auth.load_secret_key(os.path.join(blocked, "x", "voca.db"))), 64)
            finally:
                if saved is not None:
                    os.environ["SECRET_KEY"] = saved


class AccessControlTest(WebTestCase):
    """로그인하지 않으면 어디까지 보이나."""

    def anonymous(self):
        return self.new_client()

    def test_first_page_is_public_and_links_to_separate_pages(self):
        """첫 화면(/)은 로그인 없이 200 이고, 로그인·가입 페이지로 가는 링크를 보여 준다."""
        client = self.anonymous()
        for path in ("/", "/login", "/register"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200, path)
            html = response.get_data(as_text=True)
            self.assertNotIn("로그아웃", html)
            self.assertNotRegex(html, r"https?://")
            self.assertNotRegex(html, r"""(?:href|src|action)=[^"'\s]""")
        home = client.get("/").get_data(as_text=True)
        self.assertIn('href="/login"', home)
        self.assertIn('href="/register"', home)
        self.assertNotIn('<form method="post" action="/login"', home)             # 폼은 각 페이지에만 있다
        css = client.get("/static/style.css")
        self.assertEqual(css.status_code, 200)
        css.close()

    def test_start_page_shows_only_real_features_and_a_harmless_demo(self):
        """시작 화면: 실제 기능만 소개하고, 지어낸 수치·후기가 없으며, 체험 위젯은 서버와 무관하다."""
        html = self.anonymous().get("/").get_data(as_text=True)
        for text in ("지금 시작하기", "가입 전에 먼저 체험해 보세요", "예시 화면", "일차별 암기 카드", "세 가지 퀴즈",
                     "하루 목표", "연속 학습과 레벨", "즐겨찾기", "내 기록은 내 계정에만"):
            self.assertIn(text, html, text)
        self.assertGreaterEqual(html.count('href="/register"'), 2)                   # 위·아래 시작 버튼
        self.assertGreaterEqual(html.count('href="/login"'), 2)
        for invented in ("명이 사용", "후기", "리뷰", "평점", "다운로드"):
            self.assertNotIn(invented, html, invented)                               # 사실이 아닌 문구를 넣지 않는다
        self.assertNotIn("<form", html)                                              # 체험은 폼이 아니다(전송·기록 없음)
        self.assertNotIn('name="response"', html)                                    # 실제 시험 폼의 이름과 섞이지 않는다
        self.assertNotIn('id="flip"', html)                                          # 학습 화면 단축키(#flip)와 겹치지 않는다
        self.assertIn('id="demo-flip"', html)
        self.assertEqual(html.count('class="mq-opt'), 4)                             # 미니 퀴즈 보기 4개
        self.assertEqual(html.count("is-correct"), 1)                                # 정답은 정확히 하나
        self.assertNotRegex(html, r"https?://")
        self.assertNotRegex(html, r"""(?:href|src|action)=[^"'\s]""")

    def test_login_and_register_are_separate_pages(self):
        client = self.anonymous()
        login = client.get("/login").get_data(as_text=True)
        register = client.get("/register").get_data(as_text=True)
        self.assertIn('action="/login"', login)
        self.assertNotIn('action="/register"', login)
        self.assertIn('href="/register"', login)                                    # 서로 오가는 링크
        self.assertIn('action="/register"', register)
        self.assertNotIn('action="/login"', register)
        self.assertIn('href="/login"', register)
        self.assertIn('name="password2"', register)                                 # 비밀번호 확인은 가입 페이지에만
        self.assertNotIn('name="password2"', login)

    def test_auth_pages_explain_how_to_use_with_real_rules(self):
        """로그인·가입 페이지의 사용 방법·질문 답변은 실제 규칙 값(코드의 상수)과 같아야 한다."""
        client = self.anonymous()
        for path in ("/login", "/register"):
            html = client.get(path).get_data(as_text=True)
            self.assertIn("사용 방법", html, path)
            self.assertIn("자주 묻는 질문", html, path)
            self.assertEqual(html.count('class="step"'), 5, path)
            self.assertGreaterEqual(html.count('class="faq-item"'), 6, path)
            self.assertIn(f"{auth.MIN_PASSWORD_LENGTH}자 이상", html, path)
            self.assertIn(f"{auth.MAX_FAILURES}번 연달아", html, path)
            self.assertIn(f"{auth.BLOCK_SECONDS // 60}분 동안", html, path)
            self.assertIn("다시 설정하는 기능이 없어요", html, path)        # 없는 기능을 있다고 안내하지 않는다
            self.assertNotRegex(html, r"https?://", path)
            self.assertNotRegex(html, r"""(?:href|src|action)=[^"'\s]""", path)
        self.assertNotIn('action="/register"', client.get("/login").get_data(as_text=True))   # 질문 목록에 폼이 섞이지 않는다

    def test_password_toggle_buttons_start_hidden_so_no_js_still_works(self):
        client = self.anonymous()
        login = client.get("/login").get_data(as_text=True)
        register = client.get("/register").get_data(as_text=True)
        self.assertEqual(login.count('class="pw-toggle" hidden'), 1)
        self.assertEqual(register.count('class="pw-toggle" hidden'), 2)       # 비밀번호·확인 두 칸
        for html in (login, register):
            self.assertNotIn('type="text" name="password"', html)             # 처음에는 항상 가려진 입력

    def test_errors_appear_on_their_own_page(self):
        client = self.anonymous()
        failed_login = client.post("/login", data={"username": "nobody_x", "password": "wrong-pass-1"})
        self.assertEqual(failed_login.status_code, 401)
        html = failed_login.get_data(as_text=True)
        self.assertIn("올바르지 않습니다", html)
        self.assertIn('action="/login"', html)
        self.assertIn('value="nobody_x"', html)                                      # 아이디는 다시 채워 준다
        self.assertNotIn("wrong-pass-1", html)                                      # 비밀번호는 절대 다시 보여 주지 않는다
        failed_register = client.post("/register", data={"username": "ab", "password": "x", "password2": "y"})
        self.assertEqual(failed_register.status_code, 400)
        self.assertIn('action="/register"', failed_register.get_data(as_text=True))

    def test_logged_in_user_is_sent_away_from_login_and_register(self):
        for path in ("/login", "/register"):
            response = self.client.get(path)
            self.assertEqual((response.status_code, response.headers["Location"]), (302, "/"), path)

    def test_protected_pages_redirect_to_login(self):
        client = self.anonymous()
        for path in ("/words", "/study", "/exam", "/settings", "/exam/1/1", "/exam/1/result"):
            response = client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response.headers["Location"].startswith("/login?msg="), path)   # 로그인 페이지로
        for path in ("/words/add", "/words/1/delete", "/study/next", "/settings", "/exam/start",
                     "/words/1/favorite", "/words/import"):
            self.assertEqual(client.post(path, data={}).status_code, 302, path)

    def test_api_returns_401_json(self):
        client = self.anonymous()
        for path in ("/api/dashboard", "/api/favorites", "/api/words/today"):
            response = client.get(path)
            self.assertEqual(response.status_code, 401, path)
            self.assertIn("로그인", response.get_json()["error"])
        self.assertEqual(client.post("/api/favorites", json={"word_id": 1}).status_code, 401)

    def test_unauthenticated_write_changes_nothing(self):
        client = self.anonymous()
        client.post("/words/add", data={"term": "hack", "meaning": "해킹"})
        self.assertEqual(self.rows("SELECT * FROM words"), [])

    def test_forged_or_stale_session_is_anonymous(self):
        client = self.anonymous()
        client.set_cookie("session", "not-a-real-signed-cookie")
        self.assertEqual(client.get("/words").status_code, 302)
        self.client.post("/logout")                              # 로그아웃하면 이 브라우저도 다시 막힌다
        self.assertEqual(self.client.get("/words").status_code, 302)
        self.assertEqual(self.client.get("/api/dashboard").status_code, 401)


class RegisterLoginTest(WebTestCase):
    """VOCA-FR-041, 042: 가입·로그인·로그아웃과 비밀번호 저장."""

    def test_register_logs_in_and_password_is_hashed(self):
        client = self.new_client()
        response = self.register(client, "newbie", "secret-pass-9")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get("/words").status_code, 200)                # 가입하면 로그인된 상태
        stored = self.rows("SELECT password_hash FROM users WHERE username = 'newbie'")[0][0]
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertNotIn("secret-pass-9", stored)
        dump = "".join(str(tuple(r)) for r in self.rows("SELECT * FROM users"))
        self.assertNotIn("secret-pass-9", dump)                                 # DB 어디에도 평문이 없다

    def test_register_validation(self):
        client = self.new_client()
        for data, expected in (
            ({"username": "ab", "password": "long-enough-1", "password2": "long-enough-1"}, "아이디는"),
            ({"username": "good_name", "password": "short", "password2": "short"}, "8자"),
            ({"username": "good_name", "password": "long-enough-1", "password2": "different-1"}, "일치"),
            ({"username": "bad name!", "password": "long-enough-1", "password2": "long-enough-1"}, "아이디는"),
        ):
            response = client.post("/register", data=data)
            self.assertEqual(response.status_code, 400, data)
            self.assertIn(expected, response.get_data(as_text=True))
        self.assertEqual(len(self.rows("SELECT * FROM users")), 1)              # tester 하나뿐

    def test_duplicate_username_is_rejected_case_insensitively(self):
        response = self.register(self.new_client(), TEST_USER.upper(), "another-pass-1")
        self.assertEqual(response.status_code, 400)
        self.assertIn("이미 사용 중", response.get_data(as_text=True))
        self.assertEqual(len(self.rows("SELECT * FROM users")), 1)

    def test_login_and_logout(self):
        client = self.new_client()
        self.assertEqual(client.get("/words").status_code, 302)
        response = self.login(client, TEST_USER, TEST_PASSWORD)
        self.assertEqual((response.status_code, response.headers["Location"]), (302, "/"))
        self.assertEqual(client.get("/words").status_code, 200)
        self.assertIn(TEST_USER, client.get("/").get_data(as_text=True))        # 사이드바에 내 아이디
        self.assertEqual(client.post("/logout").status_code, 302)
        self.assertEqual(client.get("/words").status_code, 302)

    def test_logout_button_is_on_the_settings_page_too(self):
        """모바일에서는 사이드바(로그아웃 버튼)가 하단 탭바로 바뀌므로 설정 화면에도 둔다."""
        page = self.client.get("/settings").get_data(as_text=True)
        self.assertIn('action="/logout"', page)
        self.assertIn(TEST_USER, page)
        self.client.post("/logout")
        self.assertEqual(self.client.get("/settings").status_code, 302)

    def test_login_is_case_insensitive_for_username_but_not_password(self):
        self.assertEqual(self.login(self.new_client(), TEST_USER.upper(), TEST_PASSWORD).status_code, 302)
        self.assertEqual(self.login(self.new_client(), TEST_USER, TEST_PASSWORD.upper()).status_code, 401)

    def test_wrong_password_and_unknown_user_look_the_same(self):
        wrong = self.login(self.new_client(), TEST_USER, "wrong-password")
        unknown = self.login(self.new_client(), "nobody_here", "wrong-password")
        self.assertEqual((wrong.status_code, unknown.status_code), (401, 401))
        message = "아이디 또는 비밀번호가 올바르지 않습니다."
        self.assertIn(message, wrong.get_data(as_text=True))
        self.assertIn(message, unknown.get_data(as_text=True))                  # 어느 쪽이 틀렸는지 알려 주지 않는다

    def test_too_many_failures_block_even_the_right_password(self):
        client = self.new_client()
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(self.login(client, TEST_USER, "wrong-password").status_code, 401)
        blocked = self.login(client, TEST_USER, TEST_PASSWORD)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(client.get("/words").status_code, 302)                 # 여전히 로그인 안 됨

    def test_session_is_shared_between_workers(self):
        """gunicorn 워커가 여러 개여도 같은 세션 키라 로그인이 유지된다."""
        cookie = self.client.get_cookie("session").value
        other_worker = create_app(self.db_path).test_client()                   # 같은 DB = 같은 secret_key 파일
        other_worker.set_cookie("session", cookie)
        self.assertEqual(other_worker.get("/words").status_code, 200)


class AccountSeparationTest(WebTestCase):
    """VOCA-FR-043, 062: 이력·즐겨찾기·설정·통계는 계정별, 단어장은 공용."""

    def setUp(self):
        super().setUp()
        self.load_sample()
        self.other = self.new_client("other_user", "other-pass-1")

    def test_vocabulary_is_shared(self):
        self.assertIn("apple", self.other.get("/words").get_data(as_text=True))
        self.other.post("/words/add", data={"term": "zebra", "meaning": "얼룩말"})
        self.assertIn("zebra", self.client.get("/words").get_data(as_text=True))

    def test_history_stats_and_xp_are_separate(self):
        page = self.client.get("/study?day=1&per_day=5").get_data(as_text=True)
        word_id = re.search(r'name="word_id" value="(\d+)"', page).group(1)
        self.client.post("/study/next", data={"day": 1, "per_day": 5, "i": 0, "word_id": word_id, "tag": "new"})
        self.finish_exam()
        mine = self.client.get("/api/dashboard").get_json()
        theirs = self.other.get("/api/dashboard").get_json()
        self.assertGreater(mine["xp"], 0)
        self.assertEqual((theirs["xp"], theirs["streak_days"], theirs["studied_words"], theirs["answered"]), (0, 0, 0, 0))
        self.assertEqual(theirs["today"]["done"], 0)
        stats = self.other.get("/").get_data(as_text=True)
        self.assertIn("끝낸 시험이 없습니다", stats)
        self.assertIn("틀린 단어가 아직 없습니다", stats)
        self.assertIn("암기한 단어 0 / 31개", stats)

    def test_other_account_cannot_open_my_exam(self):
        exam_id = self.finish_exam()
        for path in (f"/exam/{exam_id}/1", f"/exam/{exam_id}/result"):
            self.assertEqual(self.other.get(path).status_code, 404, path)
        self.assertEqual(self.other.post(f"/exam/{exam_id}/1", data={"response": "x"}).status_code, 404)
        self.assertEqual(self.client.get(f"/exam/{exam_id}/result").status_code, 200)      # 내 것은 열린다

    def test_exam_weighting_uses_only_my_history(self):
        self.finish_exam()                                       # 내 오답이 쌓여도
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(store.test_stats(conn, 2), {})        # 다른 계정의 출제 가중치에는 영향 없음
            self.assertGreater(len(store.test_stats(conn, self.uid)), 0)
        finally:
            conn.close()

    def test_favorites_are_separate(self):
        self.client.post("/api/favorites", json={"word_id": 1})
        self.assertEqual(self.other.get("/api/favorites").get_json()["words"], [])
        self.assertEqual(self.other.get("/api/dashboard").get_json()["favorites"], 0)
        self.assertNotIn('class="fav-btn on"', self.other.get("/words").get_data(as_text=True))
        self.other.post("/api/favorites", json={"word_id": 1})
        self.client.post("/api/favorites", json={"word_id": 1})   # 내가 끄는 건 상대 것에 영향이 없다
        self.assertEqual(len(self.other.get("/api/favorites").get_json()["words"]), 1)
        self.assertEqual(self.client.get("/api/favorites").get_json()["words"], [])

    def test_settings_are_separate_and_persist_per_account(self):      # FR-062
        form = {"per_day": "5", "prev_ratio": "60", "wrong_ratio": "0", "exam_count": "7",
                "exam_direction": "ko_en", "exam_types": ["ox"]}
        self.assertEqual(self.client.post("/settings", data=form).status_code, 302)
        self.assertIn('name="per_day" value="10"', self.other.get("/settings").get_data(as_text=True))
        self.assertEqual(self.other.get("/api/dashboard").get_json()["today"]["goal"], 10)
        self.assertEqual(self.client.get("/api/dashboard").get_json()["today"]["goal"], 5)
        again = self.new_client()                                  # 다시 접속(로그인)해도 내 설정이 유지
        self.login(again, TEST_USER, TEST_PASSWORD)
        self.assertIn('name="per_day" value="5"', again.get("/settings").get_data(as_text=True))

    def test_rows_carry_the_owner_id(self):
        self.client.post("/api/favorites", json={"word_id": 1})
        self.other.post("/api/favorites", json={"word_id": 2})
        owners = {tuple(r) for r in self.rows("SELECT user_id, word_id FROM favorites")}
        self.assertEqual(owners, {(1, 1), (2, 2)})


class LegacyDataTest(WebTestCase):
    """로그인이 생기기 전에 쌓인 기록(user_id = 0)은 처음 가입한 계정이 이어받는다."""

    def make_legacy_db(self, name):
        path = os.path.join(self.tmp.name, name, "voca.db")
        db.init_db(path)
        conn = db.connect(path)
        try:
            store.add_word(conn, "apple", "사과")
            store.add_word(conn, "book", "책")
            store.log_study(conn, 0, 1, 1, "new")
            store.toggle_favorite(conn, 0, 2)
            legacy = settings.from_stored({})
            legacy["per_day"] = 7
            store.save_settings(conn, 0, legacy)
        finally:
            conn.close()
        return path

    def test_first_account_adopts_and_second_does_not(self):
        path = self.make_legacy_db("legacy")
        first = create_app(path).test_client()
        response = self.register(first, "first_user", "first-pass-1")
        message = unquote_plus(response.headers["Location"])
        self.assertIn("이어받았", message)
        self.assertIn("2건", message)                              # 암기 1 + 즐겨찾기 1 (설정은 건수에 넣지 않는다)
        dash = first.get("/api/dashboard").get_json()
        self.assertEqual((dash["studied_words"], dash["favorites"], dash["today"]["goal"]), (1, 1, 7))
        second = create_app(path).test_client()
        self.register(second, "second_user", "second-pass-1")
        other = second.get("/api/dashboard").get_json()
        self.assertEqual((other["studied_words"], other["favorites"], other["today"]["goal"]), (0, 0, 10))
        conn = db.connect(path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM study_log WHERE user_id = 0").fetchone()[0], 0)
        finally:
            conn.close()

    def test_old_database_shape_is_migrated_without_losing_data(self):
        path = os.path.join(self.tmp.name, "old", "voca.db")
        os.makedirs(os.path.dirname(path))
        old = sqlite3.connect(path)
        old.executescript("""
            CREATE TABLE words (id INTEGER PRIMARY KEY AUTOINCREMENT, term TEXT NOT NULL COLLATE NOCASE UNIQUE,
                meaning TEXT NOT NULL, created_at TEXT NOT NULL, pronunciation TEXT NOT NULL DEFAULT '',
                example TEXT NOT NULL DEFAULT '');
            CREATE TABLE favorites (word_id INTEGER PRIMARY KEY REFERENCES words(id) ON DELETE CASCADE, created_at TEXT NOT NULL);
            CREATE TABLE study_log (id INTEGER PRIMARY KEY AUTOINCREMENT, word_id INTEGER NOT NULL, day INTEGER NOT NULL,
                tag TEXT NOT NULL, studied_at TEXT NOT NULL);
            CREATE TABLE exams (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, finished_at TEXT,
                direction TEXT NOT NULL, question_count INTEGER NOT NULL);
            CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO words (term, meaning, created_at) VALUES ('apple', '사과', '2026-11-25T00:00:00');
            INSERT INTO favorites VALUES (1, '2026-11-26T00:00:00');
            INSERT INTO study_log (word_id, day, tag, studied_at) VALUES (1, 1, 'new', '2026-11-26T00:00:00');
            INSERT INTO exams (created_at, direction, question_count) VALUES ('2026-11-26T00:00:00', 'en_ko', 1);
            INSERT INTO settings VALUES ('per_day', '12');""")
        old.commit()
        old.close()
        db.init_db(path)
        db.init_db(path)                                          # 두 번 불러도 안전
        conn = db.connect(path)
        try:
            self.assertEqual(tuple(conn.execute("SELECT user_id, word_id FROM favorites").fetchone()), (0, 1))
            self.assertEqual(tuple(conn.execute("SELECT user_id, name, value FROM settings").fetchone()), (0, "per_day", "12"))
            self.assertEqual(conn.execute("SELECT user_id FROM study_log").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT user_id FROM exams").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
            conn.execute("INSERT INTO favorites (user_id, word_id, created_at) VALUES (5, 1, 'x')")   # 계정마다 따로 담을 수 있다
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertFalse({"favorites_old", "settings_old"} & tables)
        finally:
            conn.close()
        client = create_app(path).test_client()                   # 이전 후 앱이 그대로 뜨고 첫 계정이 이어받는다
        self.register(client, "migrated", "migrated-pass-1")
        dash = client.get("/api/dashboard").get_json()
        self.assertEqual((dash["studied_words"], dash["favorites"], dash["today"]["goal"]), (1, 1, 12))

    def test_create_user_is_atomic_on_duplicate(self):
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(users.create_user(conn, TEST_USER, "x")[0], None)
            self.assertEqual(users.count_users(conn), 1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-25 - voca-web - SQLite 연결과 테이블 자동 생성·예전 DB 이전 (VOCA-NFR-002, NFR-003, FR-041~043)
# 파일 위치: db.py

"""SQLite 접속과 스키마. 파일 위치는 환경변수 DB_PATH 를 따른다(없으면 현재 폴더의 voca.db).

처음 실행하면 init_db() 가 테이블을 만든다. 이미 있으면 그대로 둔다(CREATE IF NOT EXISTS).
예전 버전의 DB 는 migrate() 가 새 칸·새 구조로 옮긴다. 기존 단어와 이력은 지우지 않는다.

계정 구분: study_log·exams·favorites·settings 에 user_id 가 있다. user_id = 0 은 로그인이 생기기 전에
쌓인 기록(주인 없음)이며, 처음 가입한 계정이 이어받는다(users.adopt_legacy_data).
단어(words)는 모든 계정이 함께 쓰는 공용 단어장이다.
"""

import os
import sqlite3

DEFAULT_DB_PATH = "voca.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL COLLATE NOCASE UNIQUE,
    meaning TEXT NOT NULL,
    created_at TEXT NOT NULL,
    pronunciation TEXT NOT NULL DEFAULT '',
    example TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER NOT NULL DEFAULT 0,
    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, word_id)
);
CREATE TABLE IF NOT EXISTS study_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    day INTEGER NOT NULL,
    tag TEXT NOT NULL,
    studied_at TEXT NOT NULL,
    user_id INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    direction TEXT NOT NULL,
    question_count INTEGER NOT NULL,
    user_id INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS exam_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
    qtype TEXT NOT NULL,
    direction TEXT NOT NULL,
    prompt TEXT NOT NULL,
    choices_json TEXT,
    answer_json TEXT NOT NULL,
    shown TEXT,
    response_json TEXT,
    correct INTEGER,
    answered_at TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    user_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (user_id, name)
);
CREATE INDEX IF NOT EXISTS idx_study_log_word ON study_log(word_id);
CREATE INDEX IF NOT EXISTS idx_exam_items_word ON exam_items(word_id);
CREATE INDEX IF NOT EXISTS idx_exam_items_exam ON exam_items(exam_id, seq);
"""

# 예전 DB 에는 user_id 칸이 없을 수 있어서, 이 색인들은 migrate() 가 칸을 더한 뒤에 만든다.
USER_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_study_log_user ON study_log(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_exams_user ON exams(user_id)",
)


def db_path():
    return os.environ.get("DB_PATH", DEFAULT_DB_PATH)


def connect(path=None):
    """연결을 만든다. 행을 이름으로 읽을 수 있게 하고 외래키를 켠다."""
    conn = sqlite3.connect(path or db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path=None):
    """테이블이 없으면 만든다. 상위 폴더가 없으면 먼저 만든다."""
    target = path or db_path()
    parent = os.path.dirname(os.path.abspath(target))
    os.makedirs(parent, exist_ok=True)
    conn = connect(target)
    try:
        conn.executescript(SCHEMA)
        migrate(conn)
        conn.commit()
    finally:
        conn.close()


def _columns(conn, table):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def migrate(conn):
    """예전 버전의 DB 를 지금 구조로 옮긴다. 이미 지금 구조면 아무것도 하지 않는다(여러 번 불러도 안전).

    - words: 발음기호·예문 칸을 더한다.
    - study_log, exams: user_id 칸을 더한다(기존 줄은 0 = 주인 없음).
    - favorites, settings: 기본키가 바뀌어(user_id 포함) ALTER 로는 안 되므로 새 표를 만들어 옮긴다.
    기존 단어와 이력은 그대로 남는다. 서버의 /data/voca.db 가 이미 있어도 안전하다.
    """
    for name in ("pronunciation", "example"):
        if name not in _columns(conn, "words"):
            conn.execute(f"ALTER TABLE words ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
    for table in ("study_log", "exams"):
        if "user_id" not in _columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
    if "user_id" not in _columns(conn, "favorites"):
        conn.execute("ALTER TABLE favorites RENAME TO favorites_old")
        conn.execute("""CREATE TABLE favorites (
            user_id INTEGER NOT NULL DEFAULT 0,
            word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, word_id))""")
        conn.execute("INSERT INTO favorites (user_id, word_id, created_at) "
                     "SELECT 0, word_id, created_at FROM favorites_old")
        conn.execute("DROP TABLE favorites_old")
    if "user_id" not in _columns(conn, "settings"):
        conn.execute("ALTER TABLE settings RENAME TO settings_old")
        conn.execute("""CREATE TABLE settings (
            user_id INTEGER NOT NULL DEFAULT 0,
            name TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (user_id, name))""")
        conn.execute("INSERT INTO settings (user_id, name, value) SELECT 0, name, value FROM settings_old")
        conn.execute("DROP TABLE settings_old")
    for statement in USER_INDEXES:
        conn.execute(statement)

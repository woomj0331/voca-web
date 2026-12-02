#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - voca-web - 사용자 계정의 DB 읽기/쓰기 (VOCA-FR-041, 042, 043)
# 파일 위치: users.py

"""users 표를 다룬다. 비밀번호는 이미 해시된 문자열만 받는다(해시는 auth.py).

처음 가입하는 계정은 로그인이 생기기 전에 쌓인 기록(user_id = 0)을 이어받는다.
이미 사용하던 서버 DB 의 학습 기록이 주인 없이 남지 않게 하려는 것이다.
"""

import sqlite3
from datetime import datetime

COUNTED_TABLES = ("study_log", "exams", "favorites")   # 안내 문구에 세는 학습 기록
OWNED_TABLES = COUNTED_TABLES + ("settings",)          # 넘겨받는 전체(설정은 건수에 넣지 않는다)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def count_users(conn):
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def get_user(conn, user_id):
    """번호로 찾는다. 없으면 None."""
    return conn.execute("SELECT id, username, created_at FROM users WHERE id = ?", (user_id,)).fetchone()


def find_by_name(conn, username):
    """아이디(대소문자 무시)로 찾는다. 비밀번호 해시까지 포함한다. 없으면 None."""
    return conn.execute("SELECT id, username, password_hash FROM users WHERE username = ?",
                        (username,)).fetchone()


def adopt_legacy_data(conn, user_id):
    """주인 없는 기록(user_id = 0)을 이 계정의 것으로 바꾼다. 반환: 넘겨받은 학습 기록 줄 수(설정 제외)."""
    moved = 0
    for table in OWNED_TABLES:
        rows = conn.execute(f"UPDATE {table} SET user_id = ? WHERE user_id = 0", (user_id,)).rowcount
        if table in COUNTED_TABLES:
            moved += rows
    return moved


def create_user(conn, username, password_hash):
    """계정을 만든다. 반환: (새 번호, 넘겨받은 기존 학습 기록 줄 수). 아이디가 이미 있으면 (None, 0).

    계정 생성과 기존 기록 이전은 한 번에 커밋한다(중간에 실패하면 둘 다 취소).
    """
    first_user = count_users(conn) == 0
    try:
        cursor = conn.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                              (username, password_hash, _now()))
    except sqlite3.IntegrityError:
        conn.rollback()
        return None, 0
    user_id = cursor.lastrowid
    adopted = adopt_legacy_data(conn, user_id) if first_user else 0
    conn.commit()
    return user_id, adopted

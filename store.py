#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-25 - voca-web - 단어·암기·시험 이력의 DB 읽기/쓰기와 통계 집계 (VOCA-FR-001~004, 014, 026, 031~034)
# 파일 위치: store.py

"""SQL 은 이 파일에만 둔다. 화면(app.py)은 여기 함수만 부른다.

시각은 'YYYY-MM-DDTHH:MM:SS' 문자열로 저장한다(서버 로컬 시각).

단어(words)는 모든 계정이 함께 쓰는 공용 단어장이라 uid 가 필요 없다.
즐겨찾기·설정·암기 이력·시험·통계는 계정별이라 함수마다 uid(계정 번호)를 받아 그 계정의 것만 다룬다(VOCA-FR-043).
"""

import csv
import io
import json
import sqlite3
from datetime import date, datetime, timedelta

import progress
import settings
from exam import Stat, Word

CSV_ENCODING = "utf-8-sig"          # 제공 CSV 는 UTF-8 BOM 파일이다
CSV_HEADER_TERMS = {"term", "영단어"}
PAGE_SIZE = 50


def now_text():
    return datetime.now().isoformat(timespec="seconds")


def parse_time(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


# ---------- 단어 (VOCA-FR-001~004) ----------

def _insert_word(conn, term, meaning, pronunciation="", example=""):
    """커밋하지 않고 한 줄 넣는다. 영단어가 이미 있으면 False. 발음기호·예문은 선택."""
    try:
        conn.execute(
            "INSERT INTO words (term, meaning, created_at, pronunciation, example) VALUES (?, ?, ?, ?, ?)",
            (term, meaning, now_text(), pronunciation, example))
        return True
    except sqlite3.IntegrityError:
        return False


def add_word(conn, term, meaning, pronunciation="", example=""):
    """단어를 등록한다. 영단어가 이미 있으면(대소문자 무시) 등록하지 않고 False."""
    added = _insert_word(conn, term, meaning, pronunciation, example)
    conn.commit()
    return added


def update_word(conn, word_id, term, meaning, pronunciation="", example=""):
    """수정한다. 결과: 'ok', 'duplicate'(다른 단어와 영단어가 겹침), 'missing'."""
    try:
        cursor = conn.execute(
            "UPDATE words SET term = ?, meaning = ?, pronunciation = ?, example = ? WHERE id = ?",
            (term, meaning, pronunciation, example, word_id))
        conn.commit()
    except sqlite3.IntegrityError:
        return "duplicate"
    return "ok" if cursor.rowcount else "missing"


def delete_word(conn, word_id):
    conn.execute("DELETE FROM words WHERE id = ?", (word_id,))
    conn.commit()


def count_words(conn):
    return conn.execute("SELECT COUNT(*) FROM words").fetchone()[0]


def search_words(conn, uid, query, page, only_favorites=False):
    """영단어 또는 뜻에 query 가 들어간 단어를 PAGE_SIZE 개씩 돌려준다. (행 목록, 전체 개수).

    각 행에는 is_fav(이 계정의 즐겨찾기 여부 0/1)가 들어 있다. only_favorites 면 즐겨찾기만 찾는다.
    """
    like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    where = "WHERE (w.term LIKE ? ESCAPE '\\' OR w.meaning LIKE ? ESCAPE '\\')"
    if only_favorites:
        where += " AND f.word_id IS NOT NULL"
    source = "FROM words w LEFT JOIN favorites f ON f.word_id = w.id AND f.user_id = ?"
    total = conn.execute(f"SELECT COUNT(*) {source} {where}", (uid, like, like)).fetchone()[0]
    rows = conn.execute(
        f"""SELECT w.id, w.term, w.meaning, w.pronunciation, w.example,
                   f.word_id IS NOT NULL AS is_fav
            {source} {where} ORDER BY w.id LIMIT ? OFFSET ?""",
        (uid, like, like, PAGE_SIZE, (max(page, 1) - 1) * PAGE_SIZE)).fetchall()
    return rows, total


def all_words(conn):
    """등록 순서대로 전체 단어를 Word 로 돌려준다."""
    rows = conn.execute(
        "SELECT id, term, meaning, pronunciation, example FROM words ORDER BY id").fetchall()
    return [Word(row["id"], row["term"], row["meaning"], row["pronunciation"], row["example"])
            for row in rows]


def get_word(conn, word_id):
    """단어 한 개를 Word 로 돌려준다. 없으면 None."""
    row = conn.execute(
        "SELECT id, term, meaning, pronunciation, example FROM words WHERE id = ?", (word_id,)).fetchone()
    if row is None:
        return None
    return Word(row["id"], row["term"], row["meaning"], row["pronunciation"], row["example"])


def word_of_day(conn, today):
    """오늘의 영어단어. 날짜로 정하므로 같은 날에는 언제 열어도 같은 단어다. 단어가 없으면 None."""
    words = all_words(conn)
    if not words:
        return None
    return words[today.toordinal() % len(words)]


# ---------- 즐겨찾기 ----------

def toggle_favorite(conn, uid, word_id):
    """즐겨찾기를 켜거나 끈다. 결과: True(켜짐), False(꺼짐), None(없는 단어)."""
    if get_word(conn, word_id) is None:
        return None
    removed = conn.execute("DELETE FROM favorites WHERE user_id = ? AND word_id = ?", (uid, word_id)).rowcount
    if not removed:
        conn.execute("INSERT INTO favorites (user_id, word_id, created_at) VALUES (?, ?, ?)",
                     (uid, word_id, now_text()))
    conn.commit()
    return not removed


def favorite_ids(conn, uid):
    """이 계정이 즐겨찾기한 단어 번호의 집합."""
    return {row["word_id"] for row in conn.execute("SELECT word_id FROM favorites WHERE user_id = ?", (uid,))}


def list_favorites(conn, uid):
    """즐겨찾기 단어를 담은 순서대로 Word 목록으로 돌려준다."""
    rows = conn.execute(
        """SELECT w.id, w.term, w.meaning, w.pronunciation, w.example
           FROM favorites f JOIN words w ON w.id = f.word_id
           WHERE f.user_id = ? ORDER BY f.created_at, w.id""", (uid,)).fetchall()
    return [Word(r["id"], r["term"], r["meaning"], r["pronunciation"], r["example"]) for r in rows]


def import_csv(conn, raw_bytes):
    """CSV(영단어,뜻[,발음기호,예문])를 일괄 등록한다. 반환: (등록, 중복으로 건너뜀, 형식 오류로 건너뜀).

    3열 발음기호, 4열 예문은 선택이다. 없으면 빈 칸으로 두고 지어내지 않는다.
    중복 정책: 영단어가 이미 있으면(대소문자 무시) 기존 단어를 그대로 두고 건너뛴다.
    파일은 디스크에 저장하지 않고 메모리에서 처리한다.
    """
    text = raw_bytes.decode(CSV_ENCODING)
    rows = list(csv.reader(io.StringIO(text)))
    if rows and rows[0] and rows[0][0].strip().lower() in CSV_HEADER_TERMS:
        rows = rows[1:]
    added = duplicated = invalid = 0
    for row in rows:
        if len(row) < 2 or not row[0].strip() or not row[1].strip():
            invalid += 1
        elif _insert_word(conn, row[0].strip(), row[1].strip(),
                          row[2].strip() if len(row) > 2 else "",
                          row[3].strip() if len(row) > 3 else ""):
            added += 1
        else:
            duplicated += 1
    conn.commit()   # 한 번에 커밋한다. 행마다 커밋하면 2,000행에 13초가 걸렸다.
    return added, duplicated, invalid


# ---------- 설정 (VOCA-FR-061, 062) ----------

def get_settings(conn, uid):
    """이 계정의 저장된 설정을 읽어 값 dict 로 돌려준다. 저장된 게 없으면 기본값."""
    stored = {row["name"]: row["value"]
              for row in conn.execute("SELECT name, value FROM settings WHERE user_id = ?", (uid,))}
    return settings.from_stored(stored)


def save_settings(conn, uid, values):
    """설정 값 dict 를 한 번에 저장한다(이미 있으면 덮어쓴다)."""
    conn.executemany(
        "INSERT INTO settings (user_id, name, value) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id, name) DO UPDATE SET value = excluded.value",
        [(uid, name, value) for name, value in settings.to_stored(values).items()])
    conn.commit()


# ---------- 암기 (VOCA-FR-011~014) ----------

def test_stats(conn, uid):
    """이 계정의 단어별 시험 이력 요약 {word_id: Stat}. 시험 본 적 없는 단어는 들어 있지 않다."""
    rows = conn.execute(
        """SELECT i.word_id, COUNT(*) AS attempts, SUM(1 - i.correct) AS wrong, MAX(i.answered_at) AS last_time
           FROM exam_items i JOIN exams e ON e.id = i.exam_id
           WHERE e.user_id = ? AND i.correct IS NOT NULL GROUP BY i.word_id""", (uid,)).fetchall()
    return {row["word_id"]: Stat(row["attempts"], row["wrong"] or 0, parse_time(row["last_time"]))
            for row in rows}


def log_study(conn, uid, word_id, day, tag):
    """암기 이력 한 건을 남긴다."""
    conn.execute("INSERT INTO study_log (word_id, day, tag, studied_at, user_id) VALUES (?, ?, ?, ?, ?)",
                 (word_id, day, tag, now_text(), uid))
    conn.commit()


# ---------- 시험 (VOCA-FR-021~026) ----------

def create_exam(conn, uid, direction, questions):
    """시험과 문항을 한 번에 만든다. 반환: exam_id."""
    cursor = conn.execute(
        "INSERT INTO exams (created_at, direction, question_count, user_id) VALUES (?, ?, ?, ?)",
        (now_text(), direction, len(questions), uid))
    exam_id = cursor.lastrowid
    for seq, question in enumerate(questions, start=1):
        conn.execute(
            """INSERT INTO exam_items (exam_id, seq, word_id, qtype, direction, prompt,
                                       choices_json, answer_json, shown)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (exam_id, seq, question.word.id, question.qtype, question.direction, question.prompt,
             json.dumps(question.choices, ensure_ascii=False) if question.choices else None,
             json.dumps(question.answer, ensure_ascii=False), question.shown))
    conn.commit()
    return exam_id


def get_exam(conn, uid, exam_id):
    """이 계정의 시험만 돌려준다. 남의 시험 번호를 넣어도 None 이다."""
    return conn.execute("SELECT * FROM exams WHERE id = ? AND user_id = ?", (exam_id, uid)).fetchone()


def get_item(conn, uid, exam_id, seq):
    """이 계정의 시험 문항만 돌려준다."""
    return conn.execute(
        """SELECT i.* FROM exam_items i JOIN exams e ON e.id = i.exam_id
           WHERE i.exam_id = ? AND i.seq = ? AND e.user_id = ?""", (exam_id, seq, uid)).fetchone()


def record_answer(conn, item_id, response, correct):
    """문항의 응답과 정오를 남긴다. 이미 답한 문항이면 바꾸지 않는다(False)."""
    cursor = conn.execute(
        """UPDATE exam_items SET response_json = ?, correct = ?, answered_at = ?
           WHERE id = ? AND correct IS NULL""",
        (json.dumps(response, ensure_ascii=False), 1 if correct else 0, now_text(), item_id))
    conn.commit()
    return cursor.rowcount == 1


def finish_exam(conn, uid, exam_id):
    conn.execute("UPDATE exams SET finished_at = ? WHERE id = ? AND user_id = ? AND finished_at IS NULL",
                 (now_text(), exam_id, uid))
    conn.commit()


def exam_items_with_words(conn, uid, exam_id):
    """결과 화면용: 문항 + 단어 정보."""
    return conn.execute(
        """SELECT i.*, w.term, w.meaning FROM exam_items i
           JOIN exams e ON e.id = i.exam_id JOIN words w ON w.id = i.word_id
           WHERE i.exam_id = ? AND e.user_id = ? ORDER BY i.seq""", (exam_id, uid)).fetchall()


# ---------- 통계 (VOCA-FR-031~034) ----------

def progress_summary(conn, uid, per_day):
    """진도 현황: 현재 일차, 암기한 단어 수 / 전체, 전체 일차 수."""
    total = count_words(conn)
    last_day = conn.execute("SELECT MAX(day) FROM study_log WHERE user_id = ?", (uid,)).fetchone()[0]
    studied = conn.execute("SELECT COUNT(DISTINCT word_id) FROM study_log WHERE user_id = ?",
                           (uid,)).fetchone()[0]
    days = -(-total // per_day) if total else 0
    return {"current_day": last_day or 1, "studied": studied, "total": total, "total_days": days}


def score_by_exam(conn, uid):
    """회차별 정답률(끝낸 시험만, 오래된 순)."""
    rows = conn.execute(
        """SELECT e.id, e.finished_at, SUM(i.correct) AS right_count, COUNT(*) AS total
           FROM exams e JOIN exam_items i ON i.exam_id = e.id
           WHERE e.user_id = ? AND e.finished_at IS NOT NULL GROUP BY e.id ORDER BY e.id""", (uid,)).fetchall()
    return [{"round": number, "exam_id": row["id"], "date": row["finished_at"][:10],
             "right": row["right_count"], "total": row["total"],
             "rate": round(100 * row["right_count"] / row["total"])}
            for number, row in enumerate(rows, start=1)]


def score_by_date(conn, uid):
    """날짜별 정답률(푼 문항 기준, 오래된 순)."""
    rows = conn.execute(
        """SELECT substr(i.answered_at, 1, 10) AS stamp, SUM(i.correct) AS right_count, COUNT(*) AS total
           FROM exam_items i JOIN exams e ON e.id = i.exam_id
           WHERE e.user_id = ? AND i.correct IS NOT NULL GROUP BY stamp ORDER BY stamp""", (uid,)).fetchall()
    return [{"date": row["stamp"], "right": row["right_count"], "total": row["total"],
             "rate": round(100 * row["right_count"] / row["total"])} for row in rows]


def top_wrong_words(conn, uid, limit):
    """자주 틀리는 단어 상위 limit 개 (틀린 횟수 → 오답률 순)."""
    rows = conn.execute(
        """SELECT w.term, w.meaning, COUNT(*) AS attempts, SUM(1 - i.correct) AS wrong
           FROM exam_items i JOIN exams e ON e.id = i.exam_id JOIN words w ON w.id = i.word_id
           WHERE e.user_id = ? AND i.correct IS NOT NULL GROUP BY w.id HAVING wrong > 0
           ORDER BY wrong DESC, 1.0 * wrong / attempts DESC, w.term LIMIT ?""", (uid, limit)).fetchall()
    return [{"term": row["term"], "meaning": row["meaning"], "attempts": row["attempts"],
             "wrong": row["wrong"], "rate": round(100 * row["wrong"] / row["attempts"])}
            for row in rows]


# ---------- 대시보드: XP·레벨·연속 학습·오늘 현황 (확장 EXT-01~03) ----------

def activity_counts(conn, uid):
    """누적 (암기 카드 수, 시험 정답 수, 시험 오답 수)."""
    study = conn.execute("SELECT COUNT(*) FROM study_log WHERE user_id = ?", (uid,)).fetchone()[0]
    row = conn.execute(
        """SELECT COALESCE(SUM(i.correct), 0) AS right_count, COALESCE(SUM(1 - i.correct), 0) AS wrong_count
           FROM exam_items i JOIN exams e ON e.id = i.exam_id
           WHERE e.user_id = ? AND i.correct IS NOT NULL""", (uid,)).fetchone()
    return study, row["right_count"], row["wrong_count"]


def activity_dates(conn, uid):
    """암기하거나 시험 문제를 푼 날짜의 집합(date)."""
    rows = conn.execute(
        """SELECT substr(studied_at, 1, 10) AS stamp FROM study_log WHERE user_id = ?
           UNION SELECT substr(i.answered_at, 1, 10) FROM exam_items i JOIN exams e ON e.id = i.exam_id
           WHERE e.user_id = ? AND i.answered_at IS NOT NULL""", (uid, uid))
    days = set()
    for row in rows:
        try:
            days.add(date.fromisoformat(row["stamp"]))
        except (TypeError, ValueError):
            continue
    return days


def daily_activity(conn, uid, today, days):
    """오늘까지 최근 days 일의 하루별 활동(오래된 날부터). 그래프용.

    studied = 암기한 카드 수, answered = 푼 시험 문항 수, right = 맞힌 수. 기록 없는 날도 0으로 채운다.
    """
    start = today - timedelta(days=days - 1)
    # 별칭을 day 로 쓰면 GROUP BY day 가 study_log.day(일차 칸)로 해석돼 모든 날이 한 줄로 합쳐진다.
    # 그래서 테이블 칸과 겹치지 않는 이름(stamp)을 쓴다.
    study = {row["stamp"]: row["n"] for row in conn.execute(
        "SELECT substr(studied_at, 1, 10) AS stamp, COUNT(*) AS n FROM study_log WHERE user_id = ? GROUP BY stamp",
        (uid,))}
    exam = {row["stamp"]: (row["n"], row["right_count"]) for row in conn.execute(
        """SELECT substr(i.answered_at, 1, 10) AS stamp, COUNT(*) AS n, SUM(i.correct) AS right_count
           FROM exam_items i JOIN exams e ON e.id = i.exam_id
           WHERE e.user_id = ? AND i.correct IS NOT NULL GROUP BY stamp""", (uid,))}
    result = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        key = day.isoformat()
        answered, right = exam.get(key, (0, 0))
        result.append({"date": key, "label": f"{day.month}/{day.day}", "studied": study.get(key, 0),
                       "answered": answered, "right": right, "total": study.get(key, 0) + answered})
    return result


def dashboard(conn, uid, today, days=7):
    """대시보드 화면과 /api/dashboard 가 함께 쓰는 값 묶음. 모두 DB 이력으로 계산한다."""
    per_day = get_settings(conn, uid)["per_day"]
    study, right, wrong = activity_counts(conn, uid)
    xp = progress.total_xp(study, right, wrong)
    level, into_level, per_level = progress.level_of(xp)
    graph = daily_activity(conn, uid, today, days)
    done_today = graph[-1]["total"]
    summary = progress_summary(conn, uid, per_day)
    answered = right + wrong
    return {
        "xp": xp, "level": level, "level_xp": into_level, "level_size": per_level,
        "level_percent": progress.percent(into_level, per_level),
        "streak_days": progress.streak_days(activity_dates(conn, uid), today),
        "today": {"done": done_today, "goal": per_day, "percent": progress.percent(done_today, per_day),
                  "goal_reached": done_today >= per_day},
        "accuracy": progress.percent(right, answered), "answered": answered,
        "studied_words": summary["studied"], "total_words": summary["total"],
        "studied_percent": progress.percent(summary["studied"], summary["total"]),
        "current_day": summary["current_day"], "total_days": summary["total_days"],
        "favorites": len(favorite_ids(conn, uid)), "week": graph,
    }

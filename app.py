#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-11-25 - voca-web - Flask 웹 앱: 단어 등록·암기·시험·학습 통계·로그인 화면 (VOCA-FR-001~043)
# 파일 위치: app.py

"""라우트 모음. SQL 은 store.py, 출제·계획 계산은 exam.py·study_plan.py 가 맡는다.

주소는 모두 '/' 기준이다. 서버가 /2026/voca-<학번>/ 아래로 옮겨 주므로 접두어를 코드에 쓰지 않는다.
안내 메시지는 쿼리 문자열(msg)로 넘긴다. 로그인 상태만 서명된 세션 쿠키에 둔다(키는 auth.load_secret_key).

로그인하지 않아도 볼 수 있는 곳은 첫 화면(/, 로그인·가입 안내)과 로그인·가입·정적 파일뿐이다.
나머지 화면은 로그인으로, /api/* 는 401 JSON 으로 돌려보낸다. 단어장은 공용이고, 학습 이력·즐겨찾기·설정은 계정별이다.
"""

import json
import sqlite3
from datetime import date, datetime, timedelta

from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for

import auth
import db
import exam
import settings
import store
import study_plan
import users

MAX_PER_DAY = 200
MAX_EXAM_QUESTIONS = 100
TOP_WRONG_LIMIT = 10
MAX_CSV_BYTES = 5 * 1024 * 1024
SESSION_DAYS = 7
# 로그인하지 않아도 열리는 화면(엔드포인트 이름)
PUBLIC_ENDPOINTS = {"home", "login_page", "login", "register_page", "register", "static"}
TYPE_LABELS = {exam.TYPE_SHORT: "단답형", exam.TYPE_MC4: "4지선다", exam.TYPE_OX: "OX"}
DIRECTION_LABELS = {exam.DIRECTION_EN_KO: "영→한", exam.DIRECTION_KO_EN: "한→영",
                    exam.DIRECTION_MIXED: "섞기"}
TAG_LABELS = {study_plan.TAG_NEW: "신규", study_plan.TAG_PREV: "전날 복습",
              study_plan.TAG_WRONG: "자주 틀린 단어"}


def to_int(text, default, low=None, high=None):
    """문자열을 정수로 바꾼다. 실패하면 default, 범위를 벗어나면 가까운 끝으로 맞춘다."""
    try:
        value = int(text)
    except (TypeError, ValueError):
        return default
    if low is not None:
        value = max(low, value)
    if high is not None:
        value = min(high, value)
    return value


def create_app(db_path=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
    app.config["DB_PATH_OVERRIDE"] = db_path
    db.init_db(db_path)
    app.secret_key = auth.load_secret_key(db_path or db.db_path())
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"     # 다른 사이트에서 보낸 POST 에는 쿠키가 실리지 않는다
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=SESSION_DAYS)
    throttle = auth.LoginThrottle()

    def conn():
        if "conn" not in g:
            g.conn = db.connect(app.config["DB_PATH_OVERRIDE"])
        return g.conn

    @app.teardown_appcontext
    def close_conn(_error):
        opened = g.pop("conn", None)
        if opened is not None:
            opened.close()

    app.jinja_env.globals.update(TYPE_LABELS=TYPE_LABELS, DIRECTION_LABELS=DIRECTION_LABELS,
                                 TAG_LABELS=TAG_LABELS,
                                 MIN_PASSWORD=auth.MIN_PASSWORD_LENGTH,        # 로그인·가입 안내에 쓰는 규칙값
                                 AUTH_MAX_FAILURES=auth.MAX_FAILURES,
                                 AUTH_BLOCK_MINUTES=auth.BLOCK_SECONDS // 60)

    def uid():
        """지금 로그인한 계정의 번호."""
        return g.user["id"]

    @app.before_request
    def require_login():
        """세션의 계정이 아직 있는지 확인하고, 로그인이 필요한 곳에 로그인하지 않고 오면 돌려보낸다."""
        g.user = None
        user_id = session.get("uid")
        if user_id is not None:
            g.user = users.get_user(conn(), user_id)
            if g.user is None:          # 계정이 없어졌거나 조작된 세션이면 비운다
                session.clear()
        if g.user is None and request.endpoint is not None and request.endpoint not in PUBLIC_ENDPOINTS:
            if request.path.startswith("/api/"):
                return jsonify(error="로그인이 필요합니다."), 401
            return redirect(url_for("login_page", msg="로그인이 필요합니다."))
        return None

    @app.context_processor
    def inject_user():
        return {"current_user": g.get("user")}

    # ---------- 계정: 가입·로그인·로그아웃 (VOCA-FR-041, 042) ----------

    def auth_page(template, errors=None, status=200, username="", message=""):
        """로그인(login.html)·가입(register.html)은 서로 다른 페이지다."""
        return render_template(template, errors=errors or [], username=username, msg=message), status

    def start_session(user_id):
        session.clear()                 # 이전 세션을 버리고 새로 시작한다(세션 고정 공격 방지)
        session["uid"] = user_id
        session.permanent = True

    @app.get("/login")
    def login_page():
        if g.user is not None:          # 이미 로그인했으면 첫 화면(대시보드)으로
            return redirect(url_for("home"))
        return auth_page("login.html", message=request.args.get("msg", ""))

    @app.get("/register")
    def register_page():
        if g.user is not None:
            return redirect(url_for("home"))
        return auth_page("register.html")

    @app.post("/login")
    def login():
        name = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        key = f"{request.remote_addr}|{name.lower()}"
        if throttle.is_blocked(key):
            return auth_page("login.html", ["로그인 시도가 너무 많습니다. 잠시 뒤에 다시 시도하세요."], status=429, username=name)
        user = users.find_by_name(conn(), name)
        if user is None:
            auth.burn_time(password)    # 없는 아이디도 걸리는 시간이 비슷하게
            valid = False
        else:
            valid = auth.verify_password(password, user["password_hash"])
        if not valid:
            throttle.record_failure(key)
            return auth_page("login.html", ["아이디 또는 비밀번호가 올바르지 않습니다."], status=401, username=name)
        throttle.reset(key)
        start_session(user["id"])
        return redirect(url_for("home"))

    @app.post("/register")
    def register():
        name = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        problems = [p for p in (auth.validate_username(name),
                                auth.validate_password(password, request.form.get("password2", ""))) if p]
        if problems:
            return auth_page("register.html", problems, status=400, username=name)
        user_id, adopted = users.create_user(conn(), name, auth.hash_password(password))
        if user_id is None:
            return auth_page("register.html", ["이미 사용 중인 아이디입니다."], status=400, username=name)
        start_session(user_id)
        message = "가입했습니다. 환영합니다!"
        if adopted:
            message += f" 이전에 쌓인 학습 기록 {adopted}건을 이 계정이 이어받았습니다."
        return redirect(url_for("home", msg=message))

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("home", msg="로그아웃했습니다."))

    # ---------- 통계 (첫 화면) ----------

    @app.route("/")
    def home():
        if g.user is None:      # 첫 화면은 로그인하지 않아도 200 으로 응답한다(서버 점검이 첫 화면을 확인한다)
            return render_template("landing.html", msg=request.args.get("msg", ""))
        per_day = to_int(request.args.get("per_day"), store.get_settings(conn(), uid())["per_day"], 1, MAX_PER_DAY)
        today = date.today()
        today_word = store.word_of_day(conn(), today)
        return render_template(
            "stats.html", per_day=per_day, progress=store.progress_summary(conn(), uid(), per_day),
            by_exam=store.score_by_exam(conn(), uid()), by_date=store.score_by_date(conn(), uid()),
            top_wrong=store.top_wrong_words(conn(), uid(), TOP_WRONG_LIMIT),
            dash=store.dashboard(conn(), uid(), today), today_word=today_word,
            favs=store.favorite_ids(conn(), uid()), msg=request.args.get("msg", ""))

    # ---------- 단어 ----------

    @app.route("/words")
    def words():
        query = request.args.get("q", "").strip()
        page = to_int(request.args.get("page"), 1, 1)
        only_fav = request.args.get("fav") == "1"
        rows, total = store.search_words(conn(), uid(), query, page, only_favorites=only_fav)
        pages = max(1, -(-total // store.PAGE_SIZE))
        return render_template("words.html", rows=rows, total=total, query=query, page=page,
                               pages=pages, msg=request.args.get("msg", ""), only_fav=only_fav,
                               fav_total=len(store.favorite_ids(conn(), uid())))

    def back_to_words(message):
        return redirect(url_for("words", msg=message))

    def optional_fields():
        """발음기호·예문은 선택 입력이다. 길이만 제한하고 없으면 빈 문자열."""
        return (request.form.get("pronunciation", "").strip()[:100],
                request.form.get("example", "").strip()[:300])

    @app.post("/words/add")
    def words_add():
        term = request.form.get("term", "").strip()
        meaning = request.form.get("meaning", "").strip()
        if not term or not meaning:
            return back_to_words("영단어와 뜻을 모두 입력하세요.")
        if store.add_word(conn(), term, meaning, *optional_fields()):
            return back_to_words(f"'{term}' 등록 완료")
        return back_to_words(f"'{term}' 은(는) 이미 등록돼 있습니다.")

    @app.post("/words/<int:word_id>/edit")
    def words_edit(word_id):
        term = request.form.get("term", "").strip()
        meaning = request.form.get("meaning", "").strip()
        if not term or not meaning:
            return back_to_words("영단어와 뜻을 모두 입력하세요.")
        result = store.update_word(conn(), word_id, term, meaning, *optional_fields())
        if result == "missing":
            abort(404)
        if result == "duplicate":
            return back_to_words(f"'{term}' 은(는) 다른 단어로 이미 등록돼 있습니다.")
        return back_to_words(f"'{term}' 수정 완료")

    @app.post("/words/<int:word_id>/delete")
    def words_delete(word_id):
        store.delete_word(conn(), word_id)
        return back_to_words("삭제했습니다.")

    @app.post("/words/import")
    def words_import():
        upload = request.files.get("csv_file")
        if upload is None or not upload.filename:
            return back_to_words("CSV 파일을 선택하세요.")
        raw = upload.read(MAX_CSV_BYTES + 1)
        if len(raw) > MAX_CSV_BYTES:
            return back_to_words("파일이 너무 큽니다(5MB 이하).")
        try:
            added, duplicated, invalid = store.import_csv(conn(), raw)
        except UnicodeDecodeError:
            return back_to_words("UTF-8 CSV 파일이 아닙니다.")
        return back_to_words(
            f"가져오기 완료: {added}개 등록, 중복 {duplicated}개 건너뜀, 형식 오류 {invalid}개 건너뜀")

    # ---------- 즐겨찾기 ----------

    def safe_next(target):
        """돌아갈 주소. 이 사이트 안의 '/' 경로만 허용한다(//host 같은 바깥 주소는 막는다)."""
        if target and target.startswith("/") and not target.startswith("//"):
            return target
        return url_for("words")

    @app.post("/words/<int:word_id>/favorite")
    def words_favorite(word_id):
        """JS 없이도 동작하는 즐겨찾기 토글(폼 전송). JS 가 있으면 /api/favorites 를 쓴다."""
        if store.toggle_favorite(conn(), uid(), word_id) is None:
            abort(404)
        return redirect(safe_next(request.form.get("next", "")))

    @app.post("/api/favorites")
    def api_favorites_toggle():
        word_id = to_int((request.get_json(silent=True) or {}).get("word_id"), 0, 0)
        state = store.toggle_favorite(conn(), uid(), word_id) if word_id else None
        if state is None:
            return jsonify(error="없는 단어입니다."), 404
        return jsonify(word_id=word_id, favorite=state, count=len(store.favorite_ids(conn(), uid())))

    @app.get("/api/favorites")
    def api_favorites_list():
        return jsonify(words=[{"id": w.id, "term": w.term, "meaning": w.meaning,
                               "pronunciation": w.pronunciation, "example": w.example}
                              for w in store.list_favorites(conn(), uid())])

    # ---------- 대시보드 API ----------

    @app.get("/api/dashboard")
    def api_dashboard():
        return jsonify(store.dashboard(conn(), uid(), date.today()))

    @app.get("/api/words/today")
    def api_word_of_day():
        word = store.word_of_day(conn(), date.today())
        if word is None:
            return jsonify(word=None)
        return jsonify(word={"id": word.id, "term": word.term, "meaning": word.meaning,
                             "pronunciation": word.pronunciation, "example": word.example,
                             "favorite": word.id in store.favorite_ids(conn(), uid())})

    # ---------- 암기 ----------

    @app.route("/study")
    def study():
        saved = store.get_settings(conn(), uid())
        per_day = to_int(request.args.get("per_day"), saved["per_day"], 1, MAX_PER_DAY)
        progress = store.progress_summary(conn(), uid(), per_day)
        day = to_int(request.args.get("day"), progress["current_day"], 1)
        index = to_int(request.args.get("i"), 0, 0)
        plan = study_plan.build_day_plan(
            store.all_words(conn()), store.test_stats(conn(), uid()), day, per_day,
            prev_ratio=saved["prev_ratio"] / 100, wrong_ratio=saved["wrong_ratio"] / 100)
        item = plan[index] if index < len(plan) else None
        return render_template("study.html", day=day, per_day=per_day, index=index, plan=plan,
                               item=item, total_days=progress["total_days"],
                               prev_ratio=saved["prev_ratio"], favs=store.favorite_ids(conn(), uid()))

    @app.post("/study/next")
    def study_next():
        day = to_int(request.form.get("day"), 1, 1)
        per_day = to_int(request.form.get("per_day"), store.get_settings(conn(), uid())["per_day"], 1, MAX_PER_DAY)
        index = to_int(request.form.get("i"), 0, 0)
        word_id = to_int(request.form.get("word_id"), 0)
        tag = request.form.get("tag", "")
        if tag not in TAG_LABELS:
            abort(400)
        try:
            store.log_study(conn(), uid(), word_id, day, tag)
        except sqlite3.IntegrityError:
            abort(400)
        return redirect(url_for("study", day=day, per_day=per_day, i=index + 1))

    # ---------- 설정 (VOCA-FR-061, 062) ----------

    @app.route("/settings")
    def settings_page():
        return render_template("settings.html", values=store.get_settings(conn(), uid()),
                               msg=request.args.get("msg", ""), errors=[], types=exam.TYPES,
                               directions=exam.DIRECTIONS)

    @app.post("/settings")
    def settings_save():
        values, errors = settings.parse_form(request.form)
        if errors:   # 잘못된 입력은 저장하지 않고, 입력했던 값을 그대로 보여 준다
            shown = {**store.get_settings(conn(), uid()), **{k: v for k, v in values.items() if v}}
            return render_template("settings.html", values=shown, msg="", errors=errors,
                                   types=exam.TYPES, directions=exam.DIRECTIONS), 400
        store.save_settings(conn(), uid(), values)
        return redirect(url_for("settings_page", msg="설정을 저장했습니다."))

    # ---------- 시험 ----------

    @app.route("/exam")
    def exam_form():
        return render_template("exam_form.html", total=store.count_words(conn()),
                               msg=request.args.get("msg", ""), types=exam.TYPES,
                               directions=exam.DIRECTIONS, defaults=store.get_settings(conn(), uid()))

    @app.post("/exam/start")
    def exam_start():
        word_list = store.all_words(conn())
        saved = store.get_settings(conn(), uid())
        count = to_int(request.form.get("count"), saved["exam_count"], 1, MAX_EXAM_QUESTIONS)
        direction = request.form.get("direction", saved["exam_direction"])
        types = [t for t in request.form.getlist("types") if t in exam.TYPES]
        if direction not in exam.DIRECTIONS:
            direction = exam.DIRECTION_EN_KO
        if not word_list:
            return redirect(url_for("exam_form", msg="먼저 단어를 등록하세요."))
        if not types:
            return redirect(url_for("exam_form", msg="출제 형식을 하나 이상 고르세요."))
        if exam.TYPE_MC4 in types and len(word_list) < exam.MC_CHOICES:
            return redirect(url_for("exam_form", msg="4지선다는 단어가 4개 이상일 때 쓸 수 있습니다."))
        rng = exam.make_rng()
        picked = exam.pick_exam_words(word_list, store.test_stats(conn(), uid()), count, datetime.now(), rng)
        questions = [exam.build_question(word, exam.resolve_direction(direction, rng),
                                         rng.choice(types), word_list, rng) for word in picked]
        exam_id = store.create_exam(conn(), uid(), direction, questions)
        return redirect(url_for("exam_question", exam_id=exam_id, seq=1))

    @app.route("/exam/<int:exam_id>/<int:seq>")
    def exam_question(exam_id, seq):
        exam_row = store.get_exam(conn(), uid(), exam_id)
        item = store.get_item(conn(), uid(), exam_id, seq)
        if exam_row is None or item is None:
            abort(404)
        if exam_row["finished_at"]:
            return redirect(url_for("exam_result", exam_id=exam_id))
        if item["correct"] is not None:   # 이미 답한 문항이면 다음으로 보낸다
            return redirect(next_step(exam_row, seq))
        choices = json.loads(item["choices_json"]) if item["choices_json"] else []
        return render_template("exam_question.html", exam=exam_row, item=item, seq=seq,
                               choices=choices)

    def next_step(exam_row, seq):
        if seq >= exam_row["question_count"]:
            store.finish_exam(conn(), uid(), exam_row["id"])
            return url_for("exam_result", exam_id=exam_row["id"])
        return url_for("exam_question", exam_id=exam_row["id"], seq=seq + 1)

    @app.post("/exam/<int:exam_id>/<int:seq>")
    def exam_answer(exam_id, seq):
        exam_row = store.get_exam(conn(), uid(), exam_id)
        item = store.get_item(conn(), uid(), exam_id, seq)
        if exam_row is None or item is None:
            abort(404)
        if item["correct"] is None and not exam_row["finished_at"]:
            response = request.form.get("response", "")
            correct = exam.grade(item["qtype"], json.loads(item["answer_json"]), response)
            store.record_answer(conn(), item["id"], response, correct)
        return redirect(next_step(exam_row, seq))

    @app.route("/exam/<int:exam_id>/result")
    def exam_result(exam_id):
        exam_row = store.get_exam(conn(), uid(), exam_id)
        if exam_row is None:
            abort(404)
        rows = store.exam_items_with_words(conn(), uid(), exam_id)
        unanswered = [row["seq"] for row in rows if row["correct"] is None]
        if unanswered:
            return redirect(url_for("exam_question", exam_id=exam_id, seq=unanswered[0]))
        wrong = []
        for row in rows:
            if row["correct"]:
                continue
            choices = json.loads(row["choices_json"]) if row["choices_json"] else []
            answer = json.loads(row["answer_json"])
            response = json.loads(row["response_json"]) if row["response_json"] else ""
            given = choices[int(response)] if row["qtype"] == exam.TYPE_MC4 and str(response).isdigit() \
                and int(response) < len(choices) else response
            wrong.append({"seq": row["seq"], "prompt": row["prompt"], "shown": row["shown"],
                          "qtype": row["qtype"], "given": given,
                          "answer": exam.answer_text(row["qtype"], answer, choices, row["direction"],
                                                     row["term"], row["meaning"])})
        right = sum(row["correct"] for row in rows)
        return render_template("exam_result.html", exam=exam_row, right=right, total=len(rows),
                               rate=round(100 * right / len(rows)) if rows else 0, wrong=wrong)

    return app


app = create_app()


if __name__ == "__main__":   # 개발용 직접 실행. 서버에서는 gunicorn 이 app 을 띄운다.
    app.run(host="0.0.0.0", port=8080)

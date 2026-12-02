#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - voca-web - 설정 값의 기본값·검증·변환 (VOCA-FR-061, 062)
# 파일 위치: settings.py

"""설정 화면이 다루는 값을 정의한다. DB도 웹도 모르는 순수 함수만 둔다.

저장은 store.py 가 한다(문자열로 저장). 여기서는 문자열 ↔ 값 변환과 입력 검증만 한다.
저장된 값이 깨졌거나 없으면 기본값을 쓰므로, 설정이 비어 있어도 앱은 그대로 동작한다.
"""

import exam

DEFAULTS = {
    "per_day": 10,          # 하루 학습량(단어 수)
    "prev_ratio": 30,       # 전날 신규 단어 중 복습 비율(%)
    "wrong_ratio": 20,      # 하루 단어 수 대비 자주 틀린 단어 복습 상한(%)
    "exam_count": 10,       # 시험 기본 문제 수
    "exam_direction": exam.DIRECTION_EN_KO,
    "exam_types": [exam.TYPE_SHORT, exam.TYPE_MC4],
}

# 정수 설정의 (이름, 화면 표시 이름, 최솟값, 최댓값)
INT_FIELDS = (
    ("per_day", "하루 학습량", 1, 200),
    ("prev_ratio", "전날 복습 비율", 0, 100),
    ("wrong_ratio", "자주 틀린 단어 복습 비율", 0, 100),
    ("exam_count", "시험 문제 수", 1, 100),
)

TYPES_SEPARATOR = ","


def _parse_int(text, low, high):
    """범위 안의 정수면 그 값을, 아니면 None."""
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return value if low <= value <= high else None


def from_stored(stored):
    """DB에서 읽은 {이름: 문자열}을 설정 dict 로 바꾼다. 없거나 깨진 값은 기본값."""
    values = {}
    for name, _label, low, high in INT_FIELDS:
        parsed = _parse_int(stored.get(name), low, high)
        values[name] = DEFAULTS[name] if parsed is None else parsed
    direction = stored.get("exam_direction")
    values["exam_direction"] = direction if direction in exam.DIRECTIONS else DEFAULTS["exam_direction"]
    types = [t for t in str(stored.get("exam_types", "")).split(TYPES_SEPARATOR) if t in exam.TYPES]
    values["exam_types"] = types or list(DEFAULTS["exam_types"])
    return values


def to_stored(values):
    """설정 dict 를 DB에 넣을 {이름: 문자열}로 바꾼다."""
    stored = {name: str(values[name]) for name, *_ in INT_FIELDS}
    stored["exam_direction"] = values["exam_direction"]
    stored["exam_types"] = TYPES_SEPARATOR.join(values["exam_types"])
    return stored


def parse_form(form):
    """설정 화면의 입력(form: .get / .getlist 를 가진 객체)을 검사한다.

    반환: (값 dict, 오류 메시지 목록). 오류가 있으면 저장하지 않는다(범위를 몰래 고치지 않는다).
    """
    values, errors = {}, []
    for name, label, low, high in INT_FIELDS:
        parsed = _parse_int(form.get(name), low, high)
        if parsed is None:
            errors.append(f"{label}는 {low}~{high} 사이의 숫자여야 합니다.")
        values[name] = parsed
    direction = form.get("exam_direction", "")
    if direction not in exam.DIRECTIONS:
        errors.append("시험 출제 방향을 고르세요.")
    values["exam_direction"] = direction
    types = [t for t in form.getlist("exam_types") if t in exam.TYPES]
    if not types:
        errors.append("시험 출제 형식을 하나 이상 고르세요.")
    values["exam_types"] = types
    return values, errors

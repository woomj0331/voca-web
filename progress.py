#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - voca-web - 경험치(XP)·레벨·연속 학습일 계산 (확장 기능 EXT-01~03)
# 파일 위치: progress.py

"""학습 이력의 개수와 날짜만으로 진행도를 계산하는 순수 함수 모음. DB·웹을 모른다.

- 암기 카드 1장 5 XP, 시험 정답 10 XP, 시험 오답 3 XP (오답도 공부한 것으로 쳐서 조금 준다).
- 레벨은 100 XP마다 1씩 오른다(1레벨부터 시작).
- 연속 학습일은 '오늘 또는 어제'부터 거꾸로 세어, 학습 기록이 있는 날이 이어지는 일수다.
  (오늘 아직 안 했어도 어제까지 이어졌다면 끊긴 것으로 보지 않는다.)
데스크톱판(smart-voca)의 progress.py 규칙을 DB 이력에 맞게 옮겼다.
"""

from datetime import timedelta

XP_STUDY = 5
XP_RIGHT = 10
XP_WRONG = 3
XP_PER_LEVEL = 100


def total_xp(study_cards, right, wrong):
    """암기 카드 수, 시험 정답 수, 시험 오답 수로 누적 XP 를 구한다."""
    return study_cards * XP_STUDY + right * XP_RIGHT + wrong * XP_WRONG


def level_of(xp):
    """(레벨, 현재 레벨에서 쌓은 XP, 레벨 하나에 필요한 XP)."""
    return xp // XP_PER_LEVEL + 1, xp % XP_PER_LEVEL, XP_PER_LEVEL


def streak_days(active_dates, today):
    """학습한 날짜 집합과 오늘 날짜로 연속 학습일 수를 센다."""
    cursor = today if today in active_dates else today - timedelta(days=1)
    count = 0
    while cursor in active_dates:
        count += 1
        cursor -= timedelta(days=1)
    return count


def percent(part, whole):
    """part / whole 을 0~100 정수 퍼센트로. whole 이 0 이면 0."""
    if whole <= 0:
        return 0
    return max(0, min(100, round(100 * part / whole)))

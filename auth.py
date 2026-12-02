#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 2026-12-02 - voca-web - 로그인 보조: 비밀번호 해시·입력 검증·로그인 시도 제한·세션 키 (VOCA-FR-041, 042)
# 파일 위치: auth.py

"""표준 라이브러리만 쓴다. DB·Flask 를 모르는 함수와 작은 클래스만 둔다(세션 키 파일만 예외).

- 비밀번호는 PBKDF2-HMAC-SHA256 으로 해시해 `pbkdf2_sha256$반복$소금$해시` 한 줄로 저장한다. 평문은 저장하지 않는다.
- 해시 비교는 `hmac.compare_digest` 로 한다(시간 차이로 값을 추측하지 못하게).
- 세션 키는 환경변수 SECRET_KEY 를 먼저 쓰고, 없으면 DB 옆 파일에 한 번 만들어 둔다.
  gunicorn 워커가 여러 개여도 같은 키를 써야 로그인이 유지되기 때문이다(워커마다 무작위 키를 만들면 안 된다).
"""

import hashlib
import hmac
import os
import re
import secrets
import threading
import time

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 240_000          # 테스트에서는 낮춰서 빠르게 돌린다
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_가-힣]{3,20}$")
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_FAILURES = 5              # 이 횟수만큼 연달아 틀리면
BLOCK_SECONDS = 300           # 이 시간(초) 동안 로그인을 막는다
SECRET_FILE_NAME = "secret_key"


def hash_password(password, iterations=None):
    """비밀번호를 소금과 함께 해시한다. 같은 비밀번호도 매번 다른 문자열이 나온다."""
    rounds = iterations or ITERATIONS
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), rounds)
    return f"{ALGORITHM}${rounds}${salt}${digest.hex()}"


def verify_password(password, stored):
    """저장된 해시와 맞는지 확인한다. 형식이 깨진 값이면 False."""
    try:
        algorithm, rounds, salt, expected = stored.split("$")
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(rounds))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


_dummy_hash = None


def burn_time(password):
    """없는 아이디로 로그인해도 걸리는 시간이 비슷하도록 가짜 해시를 한 번 계산한다.

    (아이디가 있는지 없는지를 응답 시간으로 알아내지 못하게 한다.)
    """
    global _dummy_hash
    if _dummy_hash is None or not _dummy_hash.split("$")[1] == str(ITERATIONS):
        _dummy_hash = hash_password("dummy-password")
    verify_password(password, _dummy_hash)


def validate_username(username):
    """아이디 규칙을 어기면 안내 문장을, 괜찮으면 None 을 돌려준다."""
    if not USERNAME_PATTERN.match(username):
        return "아이디는 3~20자의 한글·영문·숫자·밑줄(_)만 쓸 수 있습니다."
    return None


def validate_password(password, confirm=None):
    """비밀번호 규칙을 어기면 안내 문장을, 괜찮으면 None 을 돌려준다."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"비밀번호는 {MIN_PASSWORD_LENGTH}자 이상이어야 합니다."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"비밀번호는 {MAX_PASSWORD_LENGTH}자 이하여야 합니다."
    if confirm is not None and password != confirm:
        return "비밀번호 확인이 일치하지 않습니다."
    return None


class LoginThrottle:
    """로그인 실패를 세어 무작위 대입을 늦춘다. 프로세스 안 메모리에만 둔다(워커마다 따로 센다)."""

    def __init__(self, max_failures=None, block_seconds=None, clock=time.monotonic):
        self.max_failures = max_failures or MAX_FAILURES
        self.block_seconds = block_seconds or BLOCK_SECONDS
        self.clock = clock
        self._lock = threading.Lock()
        self._failures = {}   # 키 → [실패 횟수, 막힌 시각 또는 None]

    def is_blocked(self, key):
        with self._lock:
            entry = self._failures.get(key)
            if not entry or entry[1] is None:
                return False
            if self.clock() - entry[1] >= self.block_seconds:
                del self._failures[key]     # 막힌 시간이 지났으면 풀어 준다
                return False
            return True

    def record_failure(self, key):
        with self._lock:
            entry = self._failures.setdefault(key, [0, None])
            entry[0] += 1
            if entry[0] >= self.max_failures and entry[1] is None:
                entry[1] = self.clock()

    def reset(self, key):
        with self._lock:
            self._failures.pop(key, None)


def load_secret_key(db_file):
    """세션 서명 키. 환경변수 SECRET_KEY → DB 옆 `secret_key` 파일 → (쓸 수 없으면) 이 프로세스만의 무작위 값."""
    from_env = os.environ.get("SECRET_KEY")
    if from_env:
        return from_env
    path = os.path.join(os.path.dirname(os.path.abspath(db_file)), SECRET_FILE_NAME)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return _read_secret(path)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(secrets.token_hex(32))
        return _read_secret(path)
    except OSError:
        return secrets.token_hex(32)


def _read_secret(path):
    """다른 워커가 방금 만든 파일이 아직 비어 있을 수 있어 잠깐 기다리며 읽는다."""
    for _ in range(20):
        with open(path, "r", encoding="utf-8") as handle:
            value = handle.read().strip()
        if value:
            return value
        time.sleep(0.05)
    raise OSError("세션 키 파일이 비어 있습니다.")

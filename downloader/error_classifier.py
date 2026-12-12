"""다운로드 오류 분류(영구 오류 / 재시도 가능 오류 / 보조 프록시 재시도 대상) 모듈."""

import socket
from typing import Any

import requests

PERMANENT_ERROR_KEYWORDS = (
    "404 not found",
    "not found",
    "파일을 찾을 수 없습니다",
    "존재하지 않는 파일",
    "비밀번호가 올바르지 않습니다",
    "wrong password",
    "incorrect password",
    "접근 권한이 없습니다",
    "사용자 요청으로 다운로드가 취소",
    "용량이 부족합니다",
    "disk full",
    "no space left",
    "웹페이지(html)",
    "turnstile",
    "captcha",
    "캡차",
    "dragdrop",
    "460030",
    "400136",
    "한도 초과",
    "할당량 초과",
    "download limit exceeded",
    "monthly download limit",
)

RETRYABLE_ERROR_KEYWORDS = (
    "connection",
    "timeout",
    "timed out",
    "reset",
    "closed",
    "abort",
    "broken pipe",
    "chunk",
    "incomplete",
    "disconnect",
    "network",
    "eof",
    "failed",
    "다운로드 실패",
    "500",
    "502",
    "503",
    "504",
    "429",
    "too many requests",
    "rate limit",
    "403",
    "401",
    "410",
)

PROXY_FALLBACK_BLOCKED_MARKERS = (
    "401",
    "403",
    "404",
    "410",
    "429",
    "unauthorized",
    "forbidden",
    "too many requests",
    "rate limit",
    "quota",
    "limit exceeded",
    "한도 초과",
    "할당량",
    "비밀번호",
    "password",
    "웹페이지(html)",
    "turnstile",
    "captcha",
    "캡차",
    "dragdrop",
    "460030",
    "400136",
    "permission",
    "disk full",
    "no space left",
    "용량이 부족",
)

PROXY_FALLBACK_TRANSFER_KEYWORDS = (
    "connection",
    "timed out",
    "timeout",
    "reset",
    "broken pipe",
    "eof",
    "ssl",
    "tls",
    "dns",
    "name resolution",
    "getaddrinfo",
    "network",
    "incomplete",
    "chunk",
    "premature",
    "disconnect",
    "closed",
    "abort",
    "stream",
    "read error",
    "transfer",
    "empty response",
    "content-length",
    "aria2",
    "다운로드 실패",
    "bad gateway",
    "service unavailable",
    "gateway timeout",
    "500",
    "502",
    "503",
    "504",
    "520",
    "521",
    "522",
    "523",
    "524",
    "525",
    "526",
)


def is_permanent_error(err_msg: str) -> bool:
    """재시도해도 성공할 수 없는 영구적인 오류인지 확인합니다."""
    if not err_msg:
        return False
    msg = err_msg.lower()
    return any(k in msg for k in PERMANENT_ERROR_KEYWORDS)


def is_retryable_error(exc: Any) -> bool:
    """다운로드 중단 시 자동 이어받기 재시도가 가능한 네트워크/서버 오류인지 확인합니다."""
    if exc is None:
        return True
    if isinstance(exc, PermissionError):
        return False
    if is_permanent_error(str(exc)):
        return False
    if isinstance(
        exc,
        (
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            NotImplementedError,
            RuntimeError,
        ),
    ):
        return False
    if isinstance(exc, (requests.exceptions.RequestException, socket.error, OSError)):
        return True
    err_str = str(exc).lower()
    return any(k in err_str for k in RETRYABLE_ERROR_KEYWORDS)


def is_proxy_fallback_eligible_error(exc: Any) -> bool:
    """연결/전송 장애 시 보조 프록시('on_failure') 재시도가 적합한 네트워크·다운로드 실패인지 판별합니다.

    연결 끊김, 타임아웃, SSL/DNS 오류, 스트림/청크 중단(IncompleteRead), 5xx/오리진 서버 오류 등
    전송 실패는 보조 프록시 재시도를 허용합니다.
    단, 할당량/한도 초과(PermissionError/429), 권한/인증 오류(401/403), 404/410, 비밀번호 오류,
    HTML 차단, 디스크 용량 부족 등은 서비스 정책 준수 및 안전을 위해 엄격히 제외합니다.
    """
    if exc is None or isinstance(exc, PermissionError):
        return False
    if isinstance(exc, requests.exceptions.HTTPError):
        resp = getattr(exc, "response", None)
        status_code = getattr(resp, "status_code", None)
        if isinstance(status_code, int) and 400 <= status_code < 500:
            return False
    msg = str(exc)
    if is_permanent_error(msg):
        return False
    low = msg.lower()
    if any(m in low for m in PROXY_FALLBACK_BLOCKED_MARKERS):
        return False
    if isinstance(
        exc,
        (
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.SSLError,
            requests.exceptions.ChunkedEncodingError,
            requests.exceptions.ContentDecodingError,
            socket.error,
            TimeoutError,
            ConnectionError,
            EOFError,
        ),
    ):
        return True
    return any(k in low for k in PROXY_FALLBACK_TRANSFER_KEYWORDS)

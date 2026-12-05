"""Google Drive 공식 REST API v3 (OAuth 2.0) 연동 모듈.

별도 외부 패키지 없이 requests만으로 다음 흐름을 수행합니다:
- OAuth 2.0 인증 URL 생성 / 인증 코드 교환 / Refresh Token 기반 Access Token 자동 갱신
- 파일 메타데이터 조회 및 내 드라이브 용량 확인
- 할당량 초과 공유 파일의 본인 구글 드라이브 임시 사본 생성 (files.copy)
- 공식 API 스트리밍 다운로드 URL 생성 (files.get?alt=media)
- 다운로드 완료/취소 후 임시 사본 자동 영구 삭제 (files.delete)
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.parse
from typing import Any

import requests

logger = logging.getLogger(__name__)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_DRIVE_API = "https://www.googleapis.com/drive/v3"
# 다른 사용자가 공유한 파일 ID를 읽어 본인 드라이브로 사본 생성(files.copy)하고
# 다운로드 후 임시 사본을 삭제(files.delete)하려면 drive 범위가 필요합니다.
GOOGLE_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"

_TOKEN_CACHE_LOCK = threading.RLock()
_TOKEN_CACHE: dict[str, Any] = {
    "key": None,
    "access_token": "",
    "expires_at": 0.0,
}


def is_gdrive_oauth_configured(settings: dict | None = None) -> bool:
    """Google Drive OAuth 2.0 연동 정보(Client ID/Secret/Refresh Token)가 모두 설정되어 있는지 확인합니다."""
    if settings is None:
        from config import load_settings

        settings = load_settings()
    return bool(
        str(settings.get("gdrive_client_id") or "").strip()
        and str(settings.get("gdrive_client_secret") or "").strip()
        and str(settings.get("gdrive_refresh_token") or "").strip()
    )


def clear_token_cache() -> None:
    """메모리에 캐시된 Access Token을 즉시 무효화합니다."""
    with _TOKEN_CACHE_LOCK:
        _TOKEN_CACHE["key"] = None
        _TOKEN_CACHE["access_token"] = ""
        _TOKEN_CACHE["expires_at"] = 0.0


def build_oauth_url(client_id: str, redirect_uri: str, state: str = "") -> str:
    """Google OAuth 2.0 동의 화면 URL을 생성합니다."""
    params = {
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri.strip(),
        "response_type": "code",
        "scope": GOOGLE_DRIVE_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    if state:
        params["state"] = state
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def extract_oauth_code(raw_input: str) -> str:
    """사용자가 붙여넣은 인증 코드 또는 리다이렉트 전체 URL에서 code 파라미터를 추출합니다."""
    text = str(raw_input or "").strip()
    if not text:
        return ""
    if "://" in text or "code=" in text:
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        if qs.get("code"):
            return qs["code"][0].strip()
        # 쿼리 문자열만 붙여넣은 경우 (code=...&scope=...)
        raw_qs = urllib.parse.parse_qs(text.lstrip("?"))
        if raw_qs.get("code"):
            return raw_qs["code"][0].strip()
    return text


def _format_google_error(resp: requests.Response) -> str:
    """Google OAuth / Drive API 오류 응답에서 사람이 읽기 쉬운 메시지를 추출합니다."""
    try:
        payload = resp.json()
    except Exception:
        return f"HTTP {resp.status_code}: {(resp.text or '')[:300]}"

    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or ""
            reasons = [
                str(item.get("reason") or "")
                for item in (err.get("errors") or [])
                if isinstance(item, dict) and item.get("reason")
            ]
            reason_str = f" ({', '.join(reasons)})" if reasons else ""
            return f"{msg}{reason_str}".strip() or f"HTTP {resp.status_code}"
        if isinstance(err, str):
            desc = payload.get("error_description") or ""
            return f"{err}: {desc}".strip(": ")
    return f"HTTP {resp.status_code}"


def exchange_code_for_tokens(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    timeout: int = 20,
) -> dict[str, Any]:
    """OAuth 2.0 인증 코드를 Access Token + Refresh Token으로 교환합니다."""
    clean_code = extract_oauth_code(code)
    if not clean_code:
        raise ValueError("인증 코드(code)가 비어 있습니다.")

    resp = requests.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": clean_code,
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "redirect_uri": redirect_uri.strip(),
            "grant_type": "authorization_code",
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Google OAuth 토큰 교환 실패: {_format_google_error(resp)}")

    data = resp.json()
    access_token = str(data.get("access_token") or "").strip()
    refresh_token = str(data.get("refresh_token") or "").strip()
    expires_in = int(data.get("expires_in") or 3600)
    if not access_token:
        raise RuntimeError("Google OAuth 응답에 access_token이 포함되지 않았습니다.")

    if refresh_token:
        cache_key = (client_id.strip(), client_secret.strip(), refresh_token)
        with _TOKEN_CACHE_LOCK:
            _TOKEN_CACHE["key"] = cache_key
            _TOKEN_CACHE["access_token"] = access_token
            _TOKEN_CACHE["expires_at"] = time.time() + max(60, expires_in - 60)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": expires_in,
        "scope": str(data.get("scope") or ""),
    }


def get_access_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    force_refresh: bool = False,
    timeout: int = 20,
) -> str:
    """Refresh Token으로 유효한 Google Access Token을 반환합니다 (만료 전까지 메모리 캐시)."""
    cid = client_id.strip()
    csec = client_secret.strip()
    rtok = refresh_token.strip()
    if not (cid and csec and rtok):
        raise PermissionError(
            "Google Drive 공식 API(OAuth 2.0) 연동이 완료되지 않았습니다. 설정에서 Google 계정을 연결해 주세요."
        )

    cache_key = (cid, csec, rtok)
    now = time.time()
    with _TOKEN_CACHE_LOCK:
        if (
            not force_refresh
            and _TOKEN_CACHE["key"] == cache_key
            and _TOKEN_CACHE["access_token"]
            and now < float(_TOKEN_CACHE["expires_at"] or 0.0)
        ):
            return str(_TOKEN_CACHE["access_token"])

    resp = requests.post(
        GOOGLE_TOKEN_URL,
        data={
            "client_id": cid,
            "client_secret": csec,
            "refresh_token": rtok,
            "grant_type": "refresh_token",
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        err_msg = _format_google_error(resp)
        if "invalid_grant" in err_msg.lower():
            clear_token_cache()
            raise PermissionError(
                "Google Drive 인증 토큰이 만료되었거나 취소되었습니다. 설정에서 Google 계정을 다시 연결해 주세요. "
                f"({err_msg})"
            )
        raise RuntimeError(f"Google Access Token 갱신 실패: {err_msg}")

    data = resp.json()
    access_token = str(data.get("access_token") or "").strip()
    expires_in = int(data.get("expires_in") or 3600)
    if not access_token:
        raise RuntimeError("Google Access Token 갱신 응답이 비어 있습니다.")

    with _TOKEN_CACHE_LOCK:
        _TOKEN_CACHE["key"] = cache_key
        _TOKEN_CACHE["access_token"] = access_token
        _TOKEN_CACHE["expires_at"] = time.time() + max(60, expires_in - 60)

    return access_token


def _auth_headers(
    access_token: str, file_id: str = "", resource_key: str = ""
) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {access_token}"}
    if file_id and resource_key:
        headers["X-Goog-Drive-Resource-Keys"] = f"{file_id}/{resource_key}"
    return headers


def get_account_info(access_token: str, timeout: int = 15) -> dict[str, Any]:
    """연결된 Google 계정의 이메일, 이름, 드라이브 용량 정보를 조회합니다."""
    resp = requests.get(
        f"{GOOGLE_DRIVE_API}/about",
        params={"fields": "user(emailAddress,displayName),storageQuota(limit,usage)"},
        headers=_auth_headers(access_token),
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Google 계정 정보 조회 실패: {_format_google_error(resp)}"
        )
    data = resp.json() or {}
    user = data.get("user") or {}
    quota = data.get("storageQuota") or {}
    limit_b = int(quota.get("limit") or 0)
    usage_b = int(quota.get("usage") or 0)
    free_b = max(0, limit_b - usage_b) if limit_b > 0 else None
    return {
        "email": str(user.get("emailAddress") or "").strip(),
        "display_name": str(user.get("displayName") or "").strip(),
        "limit_bytes": limit_b,
        "usage_bytes": usage_b,
        "free_bytes": free_b,
    }


def get_file_metadata(
    access_token: str,
    file_id: str,
    resource_key: str = "",
    timeout: int = 15,
) -> dict[str, Any]:
    """Google Drive API로 파일 메타데이터(이름, 크기, 복사 가능 여부)를 조회합니다."""
    resp = requests.get(
        f"{GOOGLE_DRIVE_API}/files/{urllib.parse.quote(file_id, safe='')}",
        params={
            "fields": "id,name,size,mimeType,capabilities(canCopy,canDownload)",
            "supportsAllDrives": "true",
        },
        headers=_auth_headers(access_token, file_id=file_id, resource_key=resource_key),
        timeout=timeout,
    )
    if resp.status_code == 404:
        raise FileNotFoundError(
            f"Google Drive 파일을 찾을 수 없거나 연결된 계정에 접근 권한이 없습니다 (404): id={file_id}"
        )
    if resp.status_code == 403:
        raise PermissionError(
            f"Google Drive API 파일 메타데이터 조회 거부 (403): {_format_google_error(resp)}"
        )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Google Drive API 메타데이터 조회 실패: {_format_google_error(resp)}"
        )
    return resp.json() or {}


def copy_file_to_my_drive(
    access_token: str,
    file_id: str,
    resource_key: str = "",
    original_name: str = "",
    timeout: int = 30,
) -> dict[str, Any]:
    """공유 파일을 본인 Google Drive에 임시 사본으로 복사(files.copy)합니다."""
    body: dict[str, Any] = {}
    if original_name:
        body["name"] = f"[RmtDL_Temp] {original_name}"

    resp = requests.post(
        f"{GOOGLE_DRIVE_API}/files/{urllib.parse.quote(file_id, safe='')}/copy",
        params={
            "supportsAllDrives": "true",
            "fields": "id,name,size,mimeType",
        },
        headers={
            **_auth_headers(access_token, file_id=file_id, resource_key=resource_key),
            "Content-Type": "application/json",
        },
        json=body,
        timeout=timeout,
    )
    if resp.status_code == 403:
        err = _format_google_error(resp)
        low = err.lower()
        if "storagequotaexceeded" in low or "quota" in low:
            raise PermissionError(
                "본인 Google Drive의 저장 용량이 부족하여 임시 사본을 만들 수 없습니다. "
                f"구글 드라이브 여유 공간을 확보한 뒤 다시 시도해 주세요. ({err})"
            )
        if "cannotcopy" in low or "copyrequireswriterpermission" in low:
            raise PermissionError(
                "파일 소유자가 사본 만들기/다운로드를 제한하여 Google Drive API로 복사할 수 없습니다. "
                f"({err})"
            )
        raise PermissionError(f"Google Drive 임시 사본 생성 거부 (403): {err}")
    if resp.status_code == 404:
        raise FileNotFoundError(
            f"Google Drive 사본 생성 대상 파일을 찾을 수 없습니다 (404): id={file_id}"
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Google Drive 임시 사본 생성 실패: {_format_google_error(resp)}")

    data = resp.json() or {}
    if not data.get("id"):
        raise RuntimeError("Google Drive 임시 사본 응답에 파일 ID가 없습니다.")
    return data


def delete_file(access_token: str, file_id: str, timeout: int = 20) -> bool:
    """Google Drive 임시 사본을 영구 삭제(files.delete)합니다."""
    if not file_id:
        return False
    resp = requests.delete(
        f"{GOOGLE_DRIVE_API}/files/{urllib.parse.quote(file_id, safe='')}",
        params={"supportsAllDrives": "true"},
        headers=_auth_headers(access_token),
        timeout=timeout,
    )
    if resp.status_code in (200, 204, 404):
        return True
    logger.warning(
        "[GoogleDriveAPI] 임시 사본 삭제 실패 (id=%s): %s",
        file_id,
        _format_google_error(resp),
    )
    return False


def get_media_download_url(file_id: str) -> str:
    """Google Drive API v3 바이너리 스트리밍 다운로드 URL을 반환합니다."""
    return (
        f"{GOOGLE_DRIVE_API}/files/{urllib.parse.quote(file_id, safe='')}"
        "?alt=media&acknowledgeAbuse=true&supportsAllDrives=true"
    )


def delete_temp_copy_with_settings(
    copy_id: str, settings: dict | None = None
) -> bool:
    """설정에 저장된 Google OAuth 정보를 사용해 임시 사본을 삭제합니다."""
    if not copy_id:
        return False
    try:
        if settings is None:
            from config import load_settings

            settings = load_settings()
        if not settings.get("gdrive_delete_temp_copy", True):
            logger.info(
                "[GoogleDriveAPI] 임시 사본 자동 삭제 옵션이 꺼져 있어 유지합니다: %s",
                copy_id,
            )
            return False
        if not is_gdrive_oauth_configured(settings):
            return False
        token = get_access_token(
            str(settings.get("gdrive_client_id") or ""),
            str(settings.get("gdrive_client_secret") or ""),
            str(settings.get("gdrive_refresh_token") or ""),
        )
        ok = delete_file(token, copy_id)
        if ok:
            logger.info("[GoogleDriveAPI] 임시 사본 자동 삭제 완료: %s", copy_id)
        return ok
    except Exception as e:
        logger.warning("[GoogleDriveAPI] 임시 사본 삭제 중 예외 (id=%s): %s", copy_id, e)
        return False

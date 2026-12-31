"""원격 다운로더 설정 및 로컬 네트워크 환경 감지 모듈."""

import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import ssl
import sys
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import requests
import urllib3

APP_VERSION = "0.4.23"
APP_VERSION_TAG = f"v{APP_VERSION}"

_env_config = os.environ.get("CONFIG_DIR")
CONFIG_DIR = (
    Path(_env_config).resolve()
    if _env_config
    else (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).parent
    )
)
CONFIG_FILE = CONFIG_DIR / "settings.json"
TORRENTS_DIR = CONFIG_DIR / "data" / "torrents"

_env_download = os.environ.get("DOWNLOAD_DIR")
DEFAULT_DOWNLOAD_DIR = (
    _env_download
    if _env_download
    else str(Path.home() / "Downloads" / "RemoteDownloads")
)

DEFAULT_SETTINGS = {
    "host": "0.0.0.0",
    "port": 7971,
    "download_dir": DEFAULT_DOWNLOAD_DIR,
    "max_concurrent_downloads": 3,
    "chunk_size_kb": 256,
    "gofile_token": "",
    "gofile_proxy": "",
    "outbound_proxy_enabled": False,
    "outbound_proxy_mode": "on_failure",
    "outbound_proxy": "",
    "auth_enabled": True,
    "auth_username": "admin",
    "auth_password": "password1234",
    "api_token": "",
    "auto_subfolder": True,
    "subfolder_rule": "package_or_title",
    "terabox_cookie": "",
    "terabox_password": "",
    "auto_passwords": "",
    "ignored_urls": "",
    "terabox_mode": "download",
    "terabox_save_path": "/",
    "naver_cafe_cookie": "",
    "gdrive_cookie": "",
    "gdrive_sid": "",
    "gdrive_hsid": "",
    "gdrive_ssid": "",
    "gdrive_client_id": "",
    "gdrive_client_secret": "",
    "gdrive_refresh_token": "",
    "gdrive_account_email": "",
    "gdrive_auto_copy_on_quota": True,
    "gdrive_delete_temp_copy": True,
    "flaresolverr_url": "",
    "kone_auto_check": False,
    "kone_board_url": "https://kone.gg/s/retrogame",
    "kone_check_interval_sec": 180,
    "kone_subfolder": True,
    "check_duplicate_url": True,
    "capture_source_page": False,
    "save_source_url_link": False,
    "ignore_ssl_certs": False,
    "allow_html_downloads": False,
    "auto_download_max_gb": 0,
    "aria2_http_enabled": False,
    "aria2_http_split": 8,
    "session_lifetime_days": 30,
    "secret_key": "",
    "extension_dir": "",
}


_SETTINGS_LOCK = threading.RLock()


def is_docker_env() -> bool:
    """Docker / NAS 컨테이너 환경에서 실행 중인지 반환합니다."""
    env_flag = os.environ.get("IS_DOCKER", "").strip().lower()
    return os.path.exists("/.dockerenv") or env_flag in ("1", "true", "yes", "on")


def get_public_url() -> str:
    """역방향 프록시 또는 Tailscale 등 외부 접속용 PUBLIC_URL 환경변수를 정제해 반환합니다."""
    raw = (os.environ.get("PUBLIC_URL") or "").strip().rstrip("/")
    if not raw:
        return ""
    if raw.lower().startswith(("http://", "https://")):
        return raw
    return ""


def get_outbound_proxy(settings: dict | None = None) -> str:
    """전역 아웃바운드 보안 프록시 URL(활성화 스위치 반영, 미지정 시 OUTBOUND_PROXY 환경변수)을 반환합니다."""
    if isinstance(settings, dict):
        if "outbound_proxy_enabled" in settings and not settings.get(
            "outbound_proxy_enabled"
        ):
            return ""
        val = str(settings.get("outbound_proxy") or "").strip()
        if val:
            return val
    return (os.environ.get("OUTBOUND_PROXY") or "").strip()


def get_outbound_proxy_mode(settings: dict | None = None) -> str:
    """전역 아웃바운드 프록시 동작 모드('always' 또는 'on_failure')를 반환합니다."""
    raw = ""
    if isinstance(settings, dict):
        raw = str(settings.get("outbound_proxy_mode") or "").strip().lower()
    if not raw:
        raw = (os.environ.get("OUTBOUND_PROXY_MODE") or "").strip().lower()
    return raw if raw in ("always", "on_failure") else "on_failure"


def get_active_always_proxy(settings: dict | None = None) -> str:
    """항상 적용('always') 모드일 때만 활성 아웃바운드 프록시 URL을 반환합니다."""
    if get_outbound_proxy_mode(settings) != "always":
        return ""
    return get_outbound_proxy(settings)


def get_fallback_proxy(settings: dict | None = None) -> str:
    """연결 장애 시 보조 경로('on_failure') 모드일 때만 활성 보조 프록시 URL을 반환합니다."""
    if get_outbound_proxy_mode(settings) != "on_failure":
        return ""
    return get_outbound_proxy(settings)


def mask_proxy_url(proxy_url: str) -> str:
    """로그 및 UI 표시를 위해 프록시 URL 내 사용자 인증 정보(user:pass@)를 마스킹합니다."""
    raw = (proxy_url or "").strip()
    if not raw:
        return ""
    return re.sub(r"(^[a-zA-Z0-9+.-]+://)([^/@\s]+)@", r"\1***@", raw)


def generate_api_token():
    """안전한 32자리 무작위 16진수 API 전용 전송 토큰을 생성합니다."""
    return secrets.token_hex(16)


def validate_settings(settings):
    for key, low, high in (
        ("port", 1, 65535),
        ("max_concurrent_downloads", 1, 32),
        ("chunk_size_kb", 1, 16384),
        ("kone_check_interval_sec", 30, 86400),
        ("aria2_http_split", 1, 16),
        ("session_lifetime_days", 1, 365),
        ("auto_download_max_gb", 0, 10000),
    ):
        if key in settings:
            value = settings[key]
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{key}: expected integer between {low} and {high}")
    for key in (
        "auth_enabled",
        "auto_subfolder",
        "kone_auto_check",
        "kone_subfolder",
        "check_duplicate_url",
        "capture_source_page",
        "save_source_url_link",
        "ignore_ssl_certs",
        "allow_html_downloads",
        "aria2_http_enabled",
        "gdrive_auto_copy_on_quota",
        "gdrive_delete_temp_copy",
        "outbound_proxy_enabled",
    ):
        if key in settings and type(settings[key]) is not bool:
            raise ValueError(f"{key}: expected boolean")
    for key, default in DEFAULT_SETTINGS.items():
        if key in settings and isinstance(default, str) and not isinstance(settings[key], str):
            raise ValueError(f"{key}: expected string")
    if not settings["download_dir"].strip():
        raise ValueError("download_dir must not be empty")
    if "auth_username" in settings and not str(settings["auth_username"]).strip():
        raise ValueError("auth_username must not be empty")
    if settings["terabox_mode"] not in ("download", "save"):
        raise ValueError("terabox_mode: expected download or save")
    if settings["subfolder_rule"] not in (
        "package_or_title",
        "date",
        "service",
        "none",
    ):
        raise ValueError("Invalid subfolder_rule")
    if settings.get("outbound_proxy_mode", "on_failure") not in ("always", "on_failure"):
        raise ValueError("outbound_proxy_mode: expected always or on_failure")


_SSL_HOOKED = False
_PROXY_HOOKED = False
_ORIGINAL_SESSION_INIT = requests.Session.__init__
_ORIGINAL_MERGE_ENV_SETTINGS = requests.Session.merge_environment_settings
_ORIGINAL_CREATE_DEFAULT_CONTEXT = ssl.create_default_context
_IGNORE_SSL_CERTS = False
_OUTBOUND_PROXY_URL = ""
_THREAD_LOCAL_PROXY = threading.local()
_TAILSCALE_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def _is_local_or_private_url(url: str) -> bool:
    """로컬/사설망/루프백 주소(FlareSolverr, 로컬 API 등)는 아웃바운드 프록시 대상에서 자동 제외합니다."""
    try:
        host = (urlparse(url or "").hostname or "").strip().lower().rstrip(".")
    except Exception:
        return False
    if not host:
        return False
    if host in ("localhost", "host.docker.internal") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_private or ip.is_link_local:
            return True
        if isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_CGNAT:
            return True
    except ValueError:
        pass
    return False


def _ensure_outbound_proxy_hook():
    """전역/스레드 로컬 아웃바운드 프록시가 실제로 활성화될 때만 requests.Session 훅을 설치합니다."""
    global _PROXY_HOOKED
    with _SETTINGS_LOCK:
        if _PROXY_HOOKED:
            return

        def _patched_merge_env_settings(self, url, proxies, stream, verify, cert):
            # 호출자가 proxies를 명시적으로 전달(예: {}로 직접 연결 강제, 또는 개별 프록시 지정)한 경우 우선 존중
            caller_explicit = proxies is not None
            session_explicit = bool(getattr(self, "proxies", None))
            merged = _ORIGINAL_MERGE_ENV_SETTINGS(
                self, url, proxies, stream, verify, cert
            )
            effective_proxy = (
                str(getattr(_THREAD_LOCAL_PROXY, "proxy_url", "") or "").strip()
                or _OUTBOUND_PROXY_URL
            )
            if (
                effective_proxy
                and not caller_explicit
                and not session_explicit
                and not _is_local_or_private_url(url)
            ):
                merged_proxies = dict(merged.get("proxies") or {})
                merged_proxies.setdefault("http", effective_proxy)
                merged_proxies.setdefault("https", effective_proxy)
                merged["proxies"] = merged_proxies
            return merged

        requests.Session.merge_environment_settings = _patched_merge_env_settings
        _PROXY_HOOKED = True


def configure_outbound_proxy(proxy_url: str):
    """전역 아웃바운드 프록시 설정을 프로세스 전역 requests.Session 요청(모든 리졸버 포함)에 적용합니다."""
    global _OUTBOUND_PROXY_URL
    with _SETTINGS_LOCK:
        _OUTBOUND_PROXY_URL = (proxy_url or "").strip()
        if _OUTBOUND_PROXY_URL:
            _ensure_outbound_proxy_hook()


@contextmanager
def temporary_outbound_proxy(proxy_url: str):
    """현재 워커 스레드에만 일시적으로 보조 아웃바운드 프록시를 적용합니다 (다른 스레드 영향 없음)."""
    proxy_clean = (proxy_url or "").strip()
    if proxy_clean:
        _ensure_outbound_proxy_hook()
    prev = getattr(_THREAD_LOCAL_PROXY, "proxy_url", "")
    _THREAD_LOCAL_PROXY.proxy_url = proxy_clean
    try:
        yield
    finally:
        _THREAD_LOCAL_PROXY.proxy_url = prev


def configure_ssl_verification(ignore_ssl: bool):
    """SSL 인증서 검증 무시 설정을 프로세스 전역(requests/ssl)에 적용합니다."""
    global _SSL_HOOKED, _IGNORE_SSL_CERTS
    with _SETTINGS_LOCK:
        _IGNORE_SSL_CERTS = ignore_ssl

        if not _SSL_HOOKED:

            def _patched_session_init(self, *args, **kwargs):
                _ORIGINAL_SESSION_INIT(self, *args, **kwargs)
                if _IGNORE_SSL_CERTS:
                    self.verify = False

            requests.Session.__init__ = _patched_session_init

            def _patched_create_default_context(*args, **kwargs):
                ctx = _ORIGINAL_CREATE_DEFAULT_CONTEXT(*args, **kwargs)
                if _IGNORE_SSL_CERTS:
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                return ctx

            ssl.create_default_context = _patched_create_default_context
            _SSL_HOOKED = True

    if _IGNORE_SSL_CERTS:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        urllib3.disable_warnings()


def load_settings():
    """Read a consistent settings snapshot without creating directories."""
    with _SETTINGS_LOCK:
        settings = dict(DEFAULT_SETTINGS)
        try:
            with open(CONFIG_FILE, encoding="utf-8") as stream:
                saved = json.load(stream)
            if not isinstance(saved, dict):
                raise ValueError("Settings must be a JSON object")
            settings.update(saved)
            if "outbound_proxy_mode" not in saved:
                env_proxy_mode = (
                    os.environ.get("OUTBOUND_PROXY_MODE") or ""
                ).strip().lower()
                if env_proxy_mode in ("always", "on_failure"):
                    settings["outbound_proxy_mode"] = env_proxy_mode
            validate_settings(settings)
        except FileNotFoundError:
            # 최초 부팅(settings.json 미존재) 시 환경변수 기반 초기 인증/포트 부트스트랩 지원
            env_user = (os.environ.get("AUTH_USERNAME") or "").strip()
            env_pass = (os.environ.get("AUTH_PASSWORD") or "").strip()
            if env_user:
                settings["auth_username"] = env_user
            if env_pass:
                try:
                    from werkzeug.security import generate_password_hash

                    settings["auth_password"] = generate_password_hash(env_pass)
                except Exception:
                    settings["auth_password"] = env_pass
            env_port = (os.environ.get("PORT") or "").strip()
            if env_port.isdigit() and 1 <= int(env_port) <= 65535:
                settings["port"] = int(env_port)
            env_proxy = (os.environ.get("OUTBOUND_PROXY") or "").strip()
            if env_proxy:
                settings["outbound_proxy"] = env_proxy
                settings["outbound_proxy_enabled"] = True
            env_proxy_mode = (os.environ.get("OUTBOUND_PROXY_MODE") or "").strip().lower()
            if env_proxy_mode in ("always", "on_failure"):
                settings["outbound_proxy_mode"] = env_proxy_mode
        except (OSError, ValueError, TypeError):
            logging.getLogger(__name__).warning(
                "Invalid settings file; using defaults", exc_info=True
            )
            settings = dict(DEFAULT_SETTINGS)

        # Linux/Docker 환경에서 Windows 경로(예: C:\...)가 저장되어 있는 경우 자동 보정
        if os.name != "nt":
            cur_dl = str(settings.get("download_dir", ""))
            if re.match(r"^[a-zA-Z]:[\\/]", cur_dl):
                fallback_dl = os.environ.get("DOWNLOAD_DIR") or DEFAULT_DOWNLOAD_DIR
                logging.getLogger(__name__).info(
                    "Linux/Docker 환경에서 Windows 다운로드 경로 감지(%s) -> %s(으)로 자동 보정",
                    cur_dl,
                    fallback_dl,
                )
                settings["download_dir"] = fallback_dl

        configure_ssl_verification(bool(settings.get("ignore_ssl_certs", False)))
        configure_outbound_proxy(get_active_always_proxy(settings))
        return settings


def _get_or_create_secret(setting_name, factory):
    """Serialize first-use creation and return only a persisted credential."""
    with _SETTINGS_LOCK:
        value = load_settings().get(setting_name)
        if not value:
            value = factory()
            save_settings({setting_name: value})
        return value


def get_or_create_api_token():
    """Return the persisted API token, creating it once if necessary."""
    return _get_or_create_secret("api_token", generate_api_token)


def get_or_create_secret_key() -> str:
    """Return the environment override or a persisted session signing key."""
    return os.environ.get("REMOTE_DOWNLOADER_SECRET_KEY") or _get_or_create_secret(
        "secret_key", lambda: secrets.token_hex(32)
    )


def save_settings(new_settings):
    """Validate and atomically replace settings under the shared lock."""
    with _SETTINGS_LOCK:
        if not isinstance(new_settings, dict):
            raise ValueError("Settings must be a JSON object")
        settings = load_settings()
        settings.update(new_settings)
        validate_settings(settings)
        try:
            os.makedirs(str(settings["download_dir"]), exist_ok=True)
        except OSError as e:
            logging.getLogger(__name__).warning("다운로드 디렉터리 생성 실패: %s", e)
        from downloader.storage import atomic_write_json

        atomic_write_json(CONFIG_FILE, settings)
        configure_ssl_verification(bool(settings.get("ignore_ssl_certs", False)))
        configure_outbound_proxy(get_active_always_proxy(settings))
        return settings


def serialize_public_settings(
    settings: dict,
    *,
    gdrive_oauth_connected: bool = False,
    api_token: str | None = None,
) -> dict:
    """API 응답용 공개 설정 딕셔너리를 일관된 스키마로 직렬화합니다(비밀번호 해시 제외)."""
    result = {
        "port": settings.get("port", 7971),
        "download_dir": settings.get("download_dir"),
        "max_concurrent_downloads": settings.get("max_concurrent_downloads", 3),
        "gofile_token": settings.get("gofile_token", ""),
        "gofile_proxy": settings.get("gofile_proxy", ""),
        "outbound_proxy_enabled": bool(settings.get("outbound_proxy_enabled", False)),
        "outbound_proxy_mode": settings.get("outbound_proxy_mode", "on_failure"),
        "outbound_proxy": settings.get("outbound_proxy", ""),
        "gdrive_cookie": settings.get("gdrive_cookie", ""),
        "gdrive_sid": settings.get("gdrive_sid", ""),
        "gdrive_hsid": settings.get("gdrive_hsid", ""),
        "gdrive_ssid": settings.get("gdrive_ssid", ""),
        "gdrive_client_id": settings.get("gdrive_client_id", ""),
        "gdrive_client_secret": settings.get("gdrive_client_secret", ""),
        "gdrive_oauth_connected": gdrive_oauth_connected,
        "gdrive_account_email": settings.get("gdrive_account_email", ""),
        "gdrive_auto_copy_on_quota": bool(
            settings.get("gdrive_auto_copy_on_quota", True)
        ),
        "gdrive_delete_temp_copy": bool(settings.get("gdrive_delete_temp_copy", True)),
        "terabox_cookie": settings.get("terabox_cookie", ""),
        "naver_cafe_cookie": settings.get("naver_cafe_cookie", ""),
        "terabox_password": settings.get("terabox_password", ""),
        "auto_passwords": settings.get(
            "auto_passwords", settings.get("terabox_password", "")
        ),
        "ignored_urls": settings.get("ignored_urls", ""),
        "terabox_mode": settings.get("terabox_mode", "download"),
        "terabox_save_path": settings.get("terabox_save_path", "/"),
        "auth_enabled": settings.get("auth_enabled", True),
        "auth_username": settings.get("auth_username", "admin"),
        "auto_subfolder": settings.get("auto_subfolder", True),
        "subfolder_rule": settings.get("subfolder_rule", "package_or_title"),
        "kone_auto_check": settings.get("kone_auto_check", False),
        "kone_board_url": settings.get("kone_board_url", "https://kone.gg/s/retrogame"),
        "kone_check_interval_sec": settings.get("kone_check_interval_sec", 180),
        "kone_subfolder": settings.get("kone_subfolder", True),
        "check_duplicate_url": settings.get("check_duplicate_url", True),
        "capture_source_page": settings.get("capture_source_page", False),
        "save_source_url_link": bool(settings.get("save_source_url_link", False)),
        "ignore_ssl_certs": settings.get("ignore_ssl_certs", False),
        "allow_html_downloads": bool(settings.get("allow_html_downloads", False)),
        "auto_download_max_gb": int(settings.get("auto_download_max_gb", 0) or 0),
        "aria2_http_enabled": settings.get("aria2_http_enabled", False),
        "aria2_http_split": settings.get("aria2_http_split", 8),
        "session_lifetime_days": settings.get("session_lifetime_days", 30),
        "flaresolverr_url": settings.get("flaresolverr_url", ""),
    }
    if api_token is not None:
        result["api_token"] = api_token
    return result


def get_local_ip_addresses():
    """스마트폰이나 다른 PC에서 접속할 수 있는 현재 PC의 로컬 IPv4 주소 목록을 반환합니다."""
    ip_list = []
    try:
        # 외부 통신용 기본 라우트 IP 감지 시도
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            # 8.8.8.8에 실제 패킷을 보내지 않고 라우팅 테이블 기준 로컬 IP 결정
            s.connect(("8.8.8.8", 80))
            primary_ip = s.getsockname()[0]
        if primary_ip and not primary_ip.startswith("127."):
            ip_list.append(primary_ip)
    except Exception:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and ip not in ip_list:
                ip_list.append(ip)
    except Exception:
        pass

    if not ip_list:
        ip_list.append("127.0.0.1")

    return ip_list

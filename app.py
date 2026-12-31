"""원격 다운로더 (Remote Downloader) Flask 웹 서버 메인 애플리케이션."""

import atexit
import base64
import hmac
import io
import json
import logging
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Optional

from markupsafe import escape

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

for stream in (sys.stdout, sys.stderr):
    reconf = getattr(stream, "reconfigure", None)
    if callable(reconf):
        try:
            reconf(encoding="utf-8")
        except Exception:
            pass

# Qt QML 난독화 JS 호이스팅 경고(usedbeforedeclared) 터미널 출력 억제
os.environ.setdefault(
    "QT_LOGGING_RULES", "qt.qml.usedbeforedeclared=false;qt.qml.compiler=false"
)

# QJSEngine 및 Windows 시스템 트레이 사용을 위해 메인 스레드에서 Qt 앱 인스턴스를 미리 생성합니다.
_want_tray_gui = (
    sys.platform == "win32"
    and os.environ.get("IS_DOCKER") != "1"
    and os.environ.get("REMOTE_DOWNLOADER_NO_TRAY") != "1"
    and "--console" not in sys.argv
)
_qcore_app = None
if _want_tray_gui:
    try:
        from PyQt6.QtWidgets import QApplication

        _qcore_app = QApplication.instance() or QApplication(sys.argv)
    except Exception:
        _qcore_app = None
if _qcore_app is None:
    try:
        from PyQt6.QtCore import QCoreApplication

        _qcore_app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    except Exception:
        _qcore_app = None

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from auth import (
    credential_signature,
    hash_password,
    is_token_authorized,
    login_required,
    session_authenticated,
    validate_credentials,
)
from config import (
    APP_VERSION,
    APP_VERSION_TAG,
    CONFIG_DIR,
    TORRENTS_DIR,
    generate_api_token,
    get_local_ip_addresses,
    get_or_create_api_token,
    get_or_create_secret_key,
    get_outbound_proxy,
    get_public_url,
    is_docker_env,
    load_settings,
    mask_proxy_url,
    save_settings,
    serialize_public_settings,
)
from downloader.kone_watcher import KoneWatcher
from downloader.manager import DownloadManager
from downloader.storage import validate_proxy_url
from downloader.url_helper import clean_url, parse_download_candidates
from downloader.watcher_plugins import WatcherPluginManager

# 로깅 설정
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] (%(threadName)s) %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("remote_downloader")


class _IgnorePollingLogFilter(logging.Filter):
    """주기적인 UI/익스텐션 폴링 요청으로 콘솔 로그가 도배되는 것을 방지합니다."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            if (
                any(
                    ep in msg
                    for ep in (
                        "/api/jobs",
                        "/api/status",
                        "/api/kone/status",
                        "/api/watcher-plugins",
                        "/api/events",
                        "/api/health",
                    )
                )
                and " 200 " in msg
            ):
                return False
        except Exception:
            pass
        return True


logging.getLogger("werkzeug").addFilter(_IgnorePollingLogFilter())


BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)
app.config["SECRET_KEY"] = get_or_create_secret_key()
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
    days=int(load_settings().get("session_lifetime_days", 30))
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
if os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
):
    app.config["SESSION_COOKIE_SECURE"] = True
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0


def _configure_proxy_fix(flask_app: Flask) -> int:
    """시놀로지 역방향 프록시 / Nginx / Caddy 등 리버스 프록시 헤더(X-Forwarded-*)를 신뢰하도록 설정합니다."""
    raw_count = os.environ.get("TRUST_PROXY_COUNT")
    if raw_count is None or raw_count.strip() == "":
        count = 1 if is_docker_env() else 0
    else:
        try:
            count = max(0, int(raw_count.strip()))
        except ValueError:
            count = 0
    if count > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix

        flask_app.wsgi_app = ProxyFix(  # type: ignore[assignment]
            flask_app.wsgi_app,
            x_for=count,
            x_proto=count,
            x_host=count,
            x_port=count,
            x_prefix=count,
        )
    return count


_PROXY_FIX_COUNT = _configure_proxy_fix(app)


# 크롬 확장 프로그램을 위한 순수 Flask CORS 처리 (별도 외부 패키지 불필요)
@app.before_request
def handle_preflight():
    if request.method == "OPTIONS":
        res = Response(status=200)
        res.headers["Access-Control-Allow-Origin"] = "*"
        res.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        res.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization, X-Auth-User, X-Auth-Password, X-Auth-Pass, X-Auth-Token"
        )
        res.headers["Access-Control-Allow-Private-Network"] = "true"
        return res


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = (
        "Content-Type, Authorization, X-Auth-User, X-Auth-Password, X-Auth-Pass, X-Auth-Token"
    )
    response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


@app.before_request
def validate_json_body():
    if request.method not in ("POST", "PUT", "PATCH"):
        return None
    raw_data = request.get_data(cache=True)
    if not raw_data or not raw_data.strip():
        return None
    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"success": False, "error": "JSON 객체가 필요합니다."}), 400
        # 워처 플러그인 API는 자체 스키마 검증을 사용하며 subfolder가 bool(하위폴더 분리 여부)일 수 있음
        if request.path.startswith("/api/watcher-plugins/"):
            return None
        string_fields = (
            "url",
            "filename",
            "referer",
            "password",
            "pwd",
            "auto_passwords",
            "terabox_password",
            "terabox_mode",
            "mode",
            "subfolder",
            "auth_password",
        )
        if any(key in data and not isinstance(data[key], str) for key in string_fields):
            return jsonify(
                {"success": False, "error": "문자열 필드의 형식이 올바르지 않습니다."}
            ), 400
        for key in ("urls", "items"):
            if key in data and not isinstance(data[key], list):
                return jsonify(
                    {"success": False, "error": f"{key}는 배열이어야 합니다."}
                ), 400


@app.errorhandler(ValueError)
def invalid_input(error):
    return jsonify({"success": False, "error": str(error)}), 400


# 다운로드 매니저 초기화
download_manager = DownloadManager(settings_getter=load_settings)

# Kone.gg 게시판 자동 감시 워처 초기화 (레거시 호환)
kone_watcher = KoneWatcher(
    settings_getter=load_settings, download_manager=download_manager
)
# JSON 선언형 자동 감시 플러그인 매니저 초기화
watcher_plugin_manager = WatcherPluginManager(
    settings_getter=load_settings, download_manager=download_manager
)
if __name__ == "__main__":
    watcher_plugin_manager.start_all()


@app.route("/api/auth/test", methods=["GET", "POST"])
@login_required
def test_auth():
    """크롬 확장 프로그램 등에서 인증 및 연결 상태를 테스트하는 엔드포인트."""
    settings = load_settings()
    return jsonify(
        {
            "success": True,
            "message": "서버 연결 및 인증 성공",
            "username": settings.get("auth_username", "admin"),
            "capture_source_page": settings.get("capture_source_page", False),
            "save_source_url_link": bool(settings.get("save_source_url_link", False)),
            "download_dir": settings.get("download_dir"),
        }
    )


# Windows 로컬 데스크톱 GUI 전용 1회성(프로세스 수명) 부트스트랩 토큰 (127.0.0.1 전용)
_DESKTOP_LOCAL_TOKEN = secrets.token_urlsafe(32)


@app.route("/desktop/login", methods=["GET"])
def desktop_local_login():
    """로컬 Windows 데스크톱 GUI 창 전용 자동 로그인 엔드포인트 (루프백 전용)."""
    remote_ip = (request.remote_addr or "").strip()
    if remote_ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return jsonify({"success": False, "error": "Local desktop access only"}), 403
    token = (request.args.get("token") or "").strip()
    if not token or not hmac.compare_digest(token, _DESKTOP_LOCAL_TOKEN):
        return jsonify({"success": False, "error": "Invalid desktop token"}), 403
    settings = load_settings()
    session.permanent = True
    session["authenticated"] = True
    session["credential_signature"] = credential_signature(settings)
    session["username"] = str(settings.get("auth_username", "admin"))
    return redirect(url_for("index"))


@app.route("/login", methods=["GET", "POST"])
def login():
    """사용자 로그인 페이지."""
    settings = load_settings()
    if not settings.get("auth_enabled", True):
        return redirect(url_for("index"))

    if session_authenticated(settings):
        return redirect(url_for("index"))

    error = None
    if request.method == "POST":
        input_user = request.form.get("username", "").strip()
        input_pw = request.form.get("password", "").strip()

        if validate_credentials(input_user, input_pw, settings):
            session.clear()
            session.permanent = True
            session["authenticated"] = True
            session["credential_signature"] = credential_signature(settings)
            session["username"] = input_user
            logger.info(f"사용자 로그인 성공: {input_user} (IP: {request.remote_addr})")
            return redirect(url_for("index"))
        else:
            logger.warning(
                f"로그인 실패 시도: {input_user} (IP: {request.remote_addr})"
            )
            error = "아이디 또는 비밀번호가 올바르지 않습니다."

    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    """로그아웃 및 세션 제거."""
    user = session.get("username")
    session.clear()
    logger.info(f"사용자 로그아웃: {user}")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    """메인 웹 대시보드 페이지."""
    return render_template("index.html", app_version=APP_VERSION_TAG)


@app.route("/manifest.webmanifest")
def web_manifest():
    """스마트폰 홈 화면 웹앱(PWA) 설치를 위한 Web App Manifest."""
    return jsonify(
        {
            "name": "원격 다운로더 (Remote Downloader)",
            "short_name": "원격 다운로더",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#0f1420",
            "theme_color": "#0f1420",
            "icons": [
                {
                    "src": "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='%236366f1'><path d='M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm1 14.59V8a1 1 0 0 0-2 0v8.59l-2.29-2.3a1 1 0 0 0-1.42 1.42l4 4a1 1 0 0 0 1.42 0l4-4a1 1 0 0 0-1.42-1.42z'/></svg>",
                    "sizes": "192x192",
                    "type": "image/svg+xml",
                    "purpose": "any",
                }
            ],
        }
    )


_storage_cache: dict = {"data": None, "expires_at": 0.0}
_STORAGE_CACHE_LOCK = threading.Lock()


def get_storage_info(download_dir: str | None = None, force_refresh: bool = False) -> dict:
    """다운로드 저장 디렉터리의 디스크 사용량 및 보관 파일 크기/개수 정보를 반환합니다."""
    settings = load_settings()
    target_dir = download_dir or settings.get("download_dir") or os.path.expanduser("~/Downloads/RemoteDownloads")
    target_dir = os.path.abspath(os.path.expanduser(str(target_dir)))
    try:
        os.makedirs(target_dir, exist_ok=True)
    except Exception as e:
        logger.warning(f"저장 폴더 생성/확인 실패 ({target_dir}): {e}")

    now = time.time()
    with _STORAGE_CACHE_LOCK:
        cached = dict(_storage_cache["data"]) if isinstance(_storage_cache["data"], dict) else None
        expires_at = float(_storage_cache["expires_at"] or 0.0)
    if (
        not force_refresh
        and cached
        and cached.get("download_dir") == target_dir
        and now < expires_at
    ):
        # 디스크 용량은 즉시 갱신하고 폴더 스캔 결과는 복사본으로 안전하게 반환
        try:
            total, used, free = shutil.disk_usage(target_dir)
            cached["disk_total"] = total
            cached["disk_used"] = used
            cached["disk_free"] = free
            cached["disk_percent"] = round((used / total * 100), 1) if total > 0 else 0.0
        except Exception:
            pass
        return cached

    total, used, free = 0, 0, 0
    try:
        total, used, free = shutil.disk_usage(target_dir)
    except Exception as e:
        logger.warning(f"디스크 용량 확인 실패 ({target_dir}): {e}")

    folder_size = 0
    file_count = 0
    skip_scan_env = os.environ.get("SKIP_FOLDER_SCAN", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    folder_scan_skipped = skip_scan_env and not force_refresh
    if not folder_scan_skipped:
        try:
            if os.path.exists(target_dir):
                base_depth = target_dir.rstrip(os.sep).count(os.sep)
                for root, dirs, files in os.walk(target_dir):
                    # NAS 등 대용량 스토리지 탐색 시 성능 저하 및 행(hang) 방지 (최대 5레벨, 50,000개 파일)
                    depth = root.count(os.sep) - base_depth
                    if depth >= 5:
                        dirs.clear()
                    for f in files:
                        fp = os.path.join(root, f)
                        try:
                            folder_size += os.path.getsize(fp)
                            file_count += 1
                        except OSError:
                            pass
                    if file_count >= 50000:
                        break
        except Exception as e:
            logger.warning(f"저장 폴더 크기 확인 실패 ({target_dir}): {e}")

    disk_percent = round((used / total * 100), 1) if total > 0 else 0.0

    ttl_default = 120.0 if is_docker_env() else 15.0
    try:
        ttl_raw = os.environ.get("STORAGE_SCAN_TTL_SEC", "").strip()
        scan_ttl = max(5.0, float(ttl_raw)) if ttl_raw else ttl_default
    except ValueError:
        scan_ttl = ttl_default

    result = {
        "download_dir": target_dir,
        "disk_total": total,
        "disk_used": used,
        "disk_free": free,
        "disk_percent": disk_percent,
        "folder_size": folder_size,
        "file_count": file_count,
        "folder_scan_skipped": folder_scan_skipped,
    }
    with _STORAGE_CACHE_LOCK:
        _storage_cache["data"] = dict(result)
        _storage_cache["expires_at"] = now + scan_ttl
    return result


@app.route("/api/server/storage", methods=["GET"])
@login_required
def server_storage():
    """서버 저장소 및 다운로드 폴더 용량 정보를 반환합니다."""
    force = request.args.get("refresh", "").lower() in ("1", "true")
    settings = load_settings()
    d_dir = settings.get("download_dir")
    download_dir_str = d_dir if isinstance(d_dir, str) else None
    info = get_storage_info(download_dir_str, force_refresh=force)
    return jsonify(info)


@app.route("/api/health", methods=["GET"])
def healthcheck():
    """도커 헬스체크 및 외부 모니터링용 비인증 상태 확인 엔드포인트."""
    settings = load_settings()
    dl_dir = str(settings.get("download_dir") or "")
    return (
        jsonify(
            {
                "status": "healthy",
                "version": APP_VERSION,
                "version_tag": APP_VERSION_TAG,
                "is_docker": is_docker_env(),
                "config_dir_writable": os.access(str(CONFIG_DIR), os.W_OK),
                "download_dir_writable": bool(dl_dir and os.access(dl_dir, os.W_OK)),
            }
        ),
        200,
    )


def _build_connect_urls(local_ips: list[str], port: int, public_url: str) -> list[str]:
    """접속 가능한 외부/로컬 URL 목록을 우선순위에 따라 구성합니다."""
    urls: list[str] = []
    if public_url:
        urls.append(public_url)
    try:
        req_host = (request.host or "").strip()
        req_host_only = req_host.split(":")[0].lower()
        if req_host and req_host_only not in ("localhost", "127.0.0.1", "0.0.0.0"):
            req_origin = f"{request.scheme}://{req_host}".rstrip("/")
            if req_origin not in urls:
                urls.append(req_origin)
    except RuntimeError:
        pass
    for ip in local_ips:
        candidate = f"http://{ip}:{port}"
        if candidate not in urls:
            urls.append(candidate)
    return urls


@app.route("/api/info", methods=["GET"])
@login_required
def get_info():
    """서버 정보 및 접속 IP 목록을 반환합니다."""
    settings = load_settings()
    local_ips = get_local_ip_addresses()
    port = int(settings.get("port", 7971))
    public_url = get_public_url()
    connect_urls = _build_connect_urls(local_ips, port, public_url)
    api_token = get_or_create_api_token()
    d_dir = settings.get("download_dir")
    download_dir_str = d_dir if isinstance(d_dir, str) else None
    storage = get_storage_info(download_dir_str)
    return jsonify(
        {
            "status": "online",
            "version": APP_VERSION,
            "version_tag": APP_VERSION_TAG,
            "is_docker": is_docker_env(),
            "public_url": public_url,
            "local_ips": local_ips,
            "port": port,
            "connect_urls": connect_urls,
            "download_dir": settings.get("download_dir"),
            "storage": storage,
            "terabox_mode": settings.get("terabox_mode", "download"),
            "terabox_password": settings.get("terabox_password", ""),
            "auto_passwords": settings.get(
                "auto_passwords", settings.get("terabox_password", "")
            ),
            "auth_enabled": settings.get("auth_enabled", True),
            "capture_source_page": settings.get("capture_source_page", False),
            "save_source_url_link": bool(settings.get("save_source_url_link", False)),
            "api_token": api_token,
            "auth_token": api_token,
            "username": session.get("username", "admin"),
        }
    )


@app.route("/api/jobs", methods=["GET"])
@login_required
def list_jobs():
    """전체 작업 목록과 통계를 반환합니다."""
    jobs = download_manager.get_all_jobs()
    stats = download_manager.get_stats()
    return jsonify(
        {
            "jobs": jobs,
            "stats": stats,
        }
    )


@app.route("/api/jobs", methods=["POST"])
@login_required
def add_jobs():
    """새로운 다운로드 링크(단일/복수/Base64 인코딩)를 추가합니다."""
    data = request.get_json(silent=True) or {}
    settings = load_settings()
    raw_text = str(data.get("url") or "").strip()
    raw_urls = data.get("urls", [])
    raw_items = data.get("items", [])
    single_filename = str(data.get("filename") or "").strip()
    single_referer = str(data.get("referer") or "").strip()
    single_password = str(
        data.get("password")
        or data.get("pwd")
        or data.get("auto_passwords")
        or data.get("terabox_password")
        or settings.get("auto_passwords")
        or settings.get("terabox_password", "")
        or ""
    ).strip()
    terabox_mode = str(data.get("terabox_mode") or data.get("mode") or "").strip()
    subfolder = str(data.get("subfolder") or "").strip()
    source_title = str(data.get("source_title") or data.get("title") or "").strip()
    source_url = str(
        data.get("source_url") or data.get("post_url") or single_referer or ""
    ).strip()

    single_cookies = str(
        data.get("cookies")
        or data.get("cookie")
        or ""
    ).strip()

    force = bool(data.get("force", False))
    capture_page = bool(data.get("capture_page")) if "capture_page" in data else None
    save_url_link = bool(data.get("save_url_link")) if "save_url_link" in data else None
    is_auto = bool(data.get("is_auto", False))
    raw_page_html = data.get("page_html")
    page_html = (
        raw_page_html[:600000]
        if isinstance(raw_page_html, str) and raw_page_html.strip()
        else ""
    )

    candidates = parse_download_candidates(
        raw_text=raw_text,
        raw_urls=raw_urls,
        raw_items=raw_items,
        single_filename=single_filename,
        single_referer=single_referer,
        single_password=single_password,
        single_terabox_mode=terabox_mode,
        single_source_title=source_title,
        single_source_url=source_url,
        single_is_auto=is_auto,
        single_cookies=single_cookies,
    )

    if candidates:
        if source_url or single_referer:
            ref_url = source_url or single_referer
            try:
                watcher_plugin_manager.mark_url_seen_across_plugins(ref_url)
            except Exception:
                pass
            if "kone.gg/s/" in ref_url:
                try:
                    kone_watcher.mark_post_seen(ref_url)
                except Exception:
                    pass

        if capture_page is not None:
            for c in candidates:
                c.setdefault("options", {})["capture_page"] = capture_page
        if save_url_link is not None:
            for c in candidates:
                c.setdefault("options", {})["save_url_link"] = save_url_link
        if page_html and len(candidates) == 1:
            candidates[0].setdefault("options", {})["page_html"] = page_html
        added_jobs = download_manager.add_urls(
            candidates,
            subfolder=subfolder,
            force=force,
            register_duplicate_as_failed=True,
            is_auto=is_auto,
        )
        dup_failed_count = sum(
            1 for j in added_jobs if j.status == "failed" and "중복" in j.error_message
        )
        normal_added_count = len(added_jobs) - dup_failed_count
        skipped_count = len(candidates) - len(added_jobs)
        return jsonify(
            {
                "success": True,
                "added_count": normal_added_count,
                "dup_failed_count": dup_failed_count,
                "skipped_count": skipped_count,
                "jobs": [j.to_dict() for j in added_jobs],
            }
        )

    return jsonify(
        {
            "success": False,
            "error": "유효한 다운로드 URL 또는 Base64 링크를 입력해 주세요.",
        }
    ), 400


@app.route("/api/upload-torrent", methods=["POST"])
@login_required
def upload_torrent():
    """사용자가 직접 업로드한 .torrent 파일을 저장하고 다운로드 대기열에 등록합니다."""
    if "file" not in request.files:
        return jsonify(
            {"success": False, "error": ".torrent 파일이 첨부되지 않았습니다."}
        ), 400

    uploaded = request.files["file"]
    if not uploaded or not uploaded.filename:
        return jsonify({"success": False, "error": "파일명이 비어 있습니다."}), 400

    filename = uploaded.filename
    if not filename.lower().endswith(".torrent"):
        return jsonify(
            {"success": False, "error": ".torrent 확장자 파일만 업로드할 수 있습니다."}
        ), 400

    subfolder = request.form.get("subfolder", "").strip()

    torrents_dir = TORRENTS_DIR
    torrents_dir.mkdir(parents=True, exist_ok=True)

    # Exclusive creation prevents same-second uploads from overwriting the
    # torrent metadata already used by another queued job.
    with tempfile.NamedTemporaryFile(
        dir=torrents_dir, prefix="upload-", suffix=".torrent", delete=False
    ) as cached:
        saved_path = Path(cached.name)
        try:
            uploaded.save(cached)
        except Exception:
            cached.close()
            saved_path.unlink(missing_ok=True)
            raise

    try:
        from downloader.torrent_engine import parse_torrent_file

        info = parse_torrent_file(str(saved_path))
        target_name = info.get("name") or filename
    except Exception:
        target_name = filename

    job = download_manager.add_url(
        str(saved_path), filename=target_name, subfolder=subfolder
    )
    if job:
        return jsonify(
            {
                "success": True,
                "message": f".torrent 작업이 추가되었습니다: {target_name}",
                "job": job.to_dict(),
            }
        )
    else:
        saved_path.unlink(missing_ok=True)
        return jsonify(
            {"success": False, "error": "중복 링크이거나 작업 등록에 실패했습니다."}
        ), 400


@app.route("/add", methods=["GET", "POST"])
def quick_add():
    """아이폰 단축어 및 사파리 북마클릿을 위한 초간단 원클릭 추가 엔드포인트."""
    settings = load_settings()

    # 인증 확인 (세션 로그인 or 쿼리스트링 token/api_key/pw or 헤더)
    token = (
        request.args.get("token")
        or request.args.get("api_key")
        or request.args.get("pw")
        or request.headers.get("X-API-Key")
        or request.headers.get("X-Auth-Token")
        or request.headers.get("X-Auth-Password")
    )
    is_authenticated = (
        session_authenticated(settings)
        or (not settings.get("auth_enabled", True))
        or is_token_authorized(token, settings)
    )

    if not is_authenticated:
        return jsonify(
            {"success": False, "error": "인증 토큰(token)이 올바르지 않습니다."}
        ), 401

    json_body = request.get_json(silent=True) or {}
    raw_target_url = request.args.get("url") or json_body.get("url")
    # 단축어/HTTP Shortcuts에서 URL 인코딩 없이 ?token=...&url=https://example.com?a=1&b=2 형태로 보낸 경우 복원
    if raw_target_url and request.query_string:
        from urllib.parse import unquote

        raw_qs = request.query_string.decode("utf-8", errors="ignore")
        m_tail = re.search(r"(?:^|&)url=(.+)$", raw_qs)
        if m_tail:
            tail_val = m_tail.group(1)
            reserved_split = re.split(
                r"&(?=(?:token|api_key|pw|subfolder|folder|password|pwd|terabox_mode|mode|back|referer)=)",
                tail_val,
                maxsplit=1,
            )
            candidate_tail = unquote(reserved_split[0].replace("+", " ")).strip()
            if len(candidate_tail) > len(str(raw_target_url)):
                raw_target_url = candidate_tail
    subfolder = (
        request.args.get("subfolder")
        or request.args.get("folder")
        or json_body.get("subfolder", "")
    )
    pwd = (
        request.args.get("password")
        or request.args.get("pwd")
        or json_body.get("password")
        or ""
    ).strip()
    terabox_mode = (
        request.args.get("terabox_mode")
        or request.args.get("mode")
        or json_body.get("terabox_mode")
        or ""
    ).strip()
    referer = (request.args.get("referer") or json_body.get("referer") or "").strip()
    capture_raw = (
        request.args.get("capture_page")
        or request.args.get("capture")
        or json_body.get("capture_page")
    )
    capture_page = (
        str(capture_raw).lower() in ("1", "true", "yes", "on")
        if capture_raw is not None
        else None
    )
    save_url_link_raw = request.args.get("save_url_link") or json_body.get(
        "save_url_link"
    )
    save_url_link = (
        str(save_url_link_raw).lower() in ("1", "true", "yes", "on")
        if save_url_link_raw is not None
        else None
    )

    if not raw_target_url:
        return jsonify(
            {
                "success": False,
                "error": "URL 파라미터가 비어 있습니다. ?url=... 형태로 입력하세요.",
            }
        ), 400

    target_url = clean_url(raw_target_url)
    candidates = parse_download_candidates(
        raw_text=str(raw_target_url),
        single_referer=referer,
        single_password=pwd,
        single_terabox_mode=terabox_mode,
    )
    if not target_url and not candidates:
        return jsonify(
            {
                "success": False,
                "error": "유효한 다운로드 링크 또는 Base64 URL이 아닙니다.",
            }
        ), 400

    try:
        if capture_page is not None:
            for c in candidates:
                c.setdefault("options", {})["capture_page"] = capture_page
        if save_url_link is not None:
            for c in candidates:
                c.setdefault("options", {})["save_url_link"] = save_url_link
        if len(candidates) > 1:
            added_jobs = download_manager.add_urls(
                candidates,
                subfolder=subfolder.strip(),
                register_duplicate_as_failed=True,
            )
            job = added_jobs[0] if added_jobs else None
        else:
            cand_opts = dict(candidates[0].get("options") or {}) if candidates else {}
            job_options = dict(cand_opts)
            if referer:
                job_options["referer"] = referer
            if pwd:
                job_options["password"] = pwd
            if terabox_mode:
                job_options["terabox_mode"] = terabox_mode
            if save_url_link is not None:
                job_options["save_url_link"] = save_url_link
            final_url = candidates[0]["url"] if candidates else target_url
            job = download_manager.add_url(
                final_url,
                options=job_options,
                subfolder=subfolder.strip(),
                skip_duplicate=bool(settings.get("check_duplicate_url", True)),
                register_duplicate_as_failed=True,
            )
        if not job:
            return jsonify(
                {
                    "success": False,
                    "error": "중복 링크이거나 다운로드 작업을 추가하지 못했습니다.",
                }
            ), 400

        # 사파리 북마클릿에서 호출한 경우 알림 띄우고 이전 페이지로 복귀
        if request.args.get("back") and request.method == "GET":
            alert_msg = (
                f"⚠️ 이미 다운로드된 중복 링크입니다. 실패 목록에 등록되었습니다.\n{job.original_url}"
                if job.status == "failed" and "중복" in job.error_message
                else f"✅ 다운로더로 전송되었습니다!\n{job.original_url}"
            )
            return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>원격 다운로더</title>
<script>
alert({json.dumps(alert_msg).replace("<", chr(92) + "u003c")});
history.back();
</script>
</head><body style="background:#111;color:#eee;font-family:sans-serif;text-align:center;padding:60px 20px;">
<h3>{"⚠️ 중복 다운로드 (실패 목록에 등록됨)" if job.status == "failed" else "✅ 원격 다운로더로 전송 완료!"}</h3>
<p style="color:#aaa;word-break:break-all;">{escape(job.original_url)}</p>
<p><a href="javascript:history.back()" style="display:inline-block;margin-top:20px;padding:10px 20px;background:#6366f1;color:#fff;text-decoration:none;border-radius:8px;">원래 페이지로 돌아가기</a></p>
</body></html>"""

        return jsonify(
            {
                "success": True,
                "message": f"다운로드 작업이 추가되었습니다: {job.original_url}",
                "job": job.to_dict(),
            }
        )
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/jobs/<job_id>/pause", methods=["POST"])
@login_required
def pause_job(job_id):
    success = download_manager.pause_job(job_id)
    return jsonify({"success": success})


@app.route("/api/jobs/<job_id>/resume", methods=["POST"])
@login_required
def resume_job(job_id):
    success = download_manager.resume_job(job_id)
    return jsonify({"success": success})


@app.route("/api/jobs/<job_id>/cancel", methods=["POST"])
@login_required
def cancel_job(job_id):
    success = download_manager.cancel_job(job_id)
    return jsonify({"success": success})


@app.route("/api/jobs/<job_id>/retry", methods=["POST"])
@login_required
def retry_job(job_id):
    data = request.get_json(silent=True) or {}
    force_download = bool(
        data.get("force")
        or data.get("allow_html")
        or request.args.get("force") in ("1", "true", "yes")
    )
    success = download_manager.retry_job(job_id, force_download=force_download)
    return jsonify({"success": success, "force": force_download})


@app.route("/api/jobs/<job_id>", methods=["DELETE"])
@login_required
def remove_job(job_id):
    success = download_manager.remove_job(job_id)
    return jsonify({"success": success})


@app.route("/api/jobs/clear", methods=["POST"])
@app.route("/api/jobs", methods=["DELETE"])
@login_required
def clear_jobs():
    """조건(completed/failed/finished/all)에 따라 작업 목록을 일괄 삭제합니다."""
    data = request.get_json(silent=True) or {}
    status_filter = data.get("filter") or request.args.get("filter", "completed")
    if status_filter not in ("completed", "failed", "finished", "all"):
        raise ValueError("Invalid job filter")
    removed_count = download_manager.clear_jobs(status_filter)
    return jsonify(
        {
            "success": True,
            "removed_count": removed_count,
            "filter": status_filter,
        }
    )


_SSE_LOCK = threading.Lock()
_ACTIVE_SSE_QUEUES: list[queue.Queue] = []
_MAX_SSE_CLIENTS = 12
_SSE_MAX_DURATION_SEC = 180.0


@app.route("/api/events")
@login_required
def events():
    """Server-Sent Events (SSE) 엔드포인트: 실시간 다운로드 상태 푸시.

    Waitress 같은 동기 스레드 풀 서버에서 반열림(zombie) SSE 연결이 스레드를 고갈시키는
    현상(Task queue depth 급증)을 방지하기 위해 동시 SSE 연결 상한 및 주기적 재연결을 적용합니다.
    """
    client_queue = download_manager.subscribe()
    with _SSE_LOCK:
        while len(_ACTIVE_SSE_QUEUES) >= _MAX_SSE_CLIENTS:
            oldest = _ACTIVE_SSE_QUEUES.pop(0)
            try:
                oldest.put_nowait(None)
            except Exception:
                pass
        _ACTIVE_SSE_QUEUES.append(client_queue)

    def event_stream():
        started_at = time.monotonic()
        # 연결 즉시 현재 통계 및 작업 상태 최초 전송 (끊어져도 1.5초 내 자동 재연결)
        initial_data = {
            "type": "initial_state",
            "jobs": download_manager.get_all_jobs(),
            "stats": download_manager.get_stats(),
        }
        try:
            yield "retry: 1500\n"
            yield f"data: {json.dumps(initial_data)}\n\n"
            while (time.monotonic() - started_at) < _SSE_MAX_DURATION_SEC:
                try:
                    event = client_queue.get(timeout=10.0)
                    if event is None:
                        # 상한 초과로 가장 오래된 연결 종료 신호
                        break
                    yield f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    # 연결 유지를 위한 하트비트 ping
                    yield f": ping {time.time()}\n\n"
        except (GeneratorExit, ConnectionResetError, BrokenPipeError, OSError):
            pass
        finally:
            with _SSE_LOCK:
                try:
                    _ACTIVE_SSE_QUEUES.remove(client_queue)
                except ValueError:
                    pass
            download_manager.unsubscribe(client_queue)

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/addons", methods=["GET"])
@login_required
def get_addons():
    """등록된 호스팅/클라우드 애드온 메타데이터 목록을 반환합니다."""
    from downloader.addons import addon_registry

    return jsonify(
        {
            "success": True,
            "addons": addon_registry.get_ui_manifest(),
        }
    )


GITHUB_REPO_OWNER = "x220volt"
GITHUB_REPO_NAME = "RmtDownloader"
EXTENSION_ALLOWED_EXTENSIONS = {
    ".js",
    ".html",
    ".css",
    ".json",
    ".png",
    ".svg",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
}


def _is_mei_dir(p: Path) -> bool:
    """PyInstaller의 임시 압축 해제 디렉터리(_MEIxxxxxx)인지 확인합니다."""
    try:
        resolved = str(p.resolve()).lower()
        mei_pass = getattr(sys, "_MEIPASS", None)
        if mei_pass and str(Path(mei_pass).resolve()).lower() in resolved:
            return True
        if "_mei" in resolved:
            return True
    except Exception:
        pass
    return False


def _is_valid_extension_dir(cand: Path, require_manifest: bool = True) -> bool:
    """확장 프로그램 대상 폴더가 유효한지(_MEI 제외, manifest 존재 여부) 검사합니다."""
    try:
        resolved = cand.resolve()
        if not resolved.is_dir() or _is_mei_dir(resolved):
            return False
        if require_manifest and not (resolved / "manifest.json").is_file():
            return False
        return True
    except Exception:
        return False


def _is_remote_downloader_manifest(manifest_path: Path) -> bool:
    """manifest.json이 Remote Downloader 확장 프로그램인지 확인합니다."""
    if not manifest_path.is_file():
        return False
    try:
        m_data = json.loads(manifest_path.read_text(encoding="utf-8", errors="ignore"))
        m_name = str(m_data.get("name", ""))
        return "Remote Downloader" in m_name or "원격 다운로더" in m_name
    except Exception:
        return False


def _find_all_extension_dirs_in_browser_preferences(
    ext_id: Optional[str] = None,
) -> list[Path]:
    """Chrome, Edge, Whale, Brave 등의 브라우저 프로필에서 설치된 확장 프로그램 경로 목록을 검색합니다."""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if not local_app_data:
        return []

    browser_user_data_dirs = [
        Path(local_app_data) / "Google" / "Chrome" / "User Data",
        Path(local_app_data) / "Microsoft" / "Edge" / "User Data",
        Path(local_app_data) / "Naver" / "Naver Whale" / "User Data",
        Path(local_app_data) / "BraveSoftware" / "Brave-Browser" / "User Data",
    ]

    exact_matches: list[Path] = []
    name_matches: list[Path] = []
    target_ext_id = (ext_id or "").strip()

    for b_dir in browser_user_data_dirs:
        if not b_dir.is_dir():
            continue
        try:
            for profile_dir in b_dir.iterdir():
                if not profile_dir.is_dir():
                    continue
                for pref_name in ("Secure Preferences", "Preferences"):
                    pref_path = profile_dir / pref_name
                    if not pref_path.is_file():
                        continue
                    try:
                        pref_data = json.loads(
                            pref_path.read_text(encoding="utf-8", errors="ignore")
                        )
                        settings_dict = pref_data.get("extensions", {}).get("settings", {})
                        if not isinstance(settings_dict, dict):
                            continue

                        if target_ext_id and target_ext_id in settings_dict:
                            ext_info = settings_dict.get(target_ext_id) or {}
                            p_val = ext_info.get("path") if isinstance(ext_info, dict) else None
                            if p_val and isinstance(p_val, str):
                                candidate_path = Path(p_val).resolve()
                                if _is_valid_extension_dir(candidate_path, require_manifest=True):
                                    exact_matches.append(candidate_path)

                        for ext_info in settings_dict.values():
                            if not isinstance(ext_info, dict):
                                continue
                            p_val = ext_info.get("path")
                            if not p_val or not isinstance(p_val, str):
                                continue
                            candidate_path = Path(p_val).resolve()
                            if _is_valid_extension_dir(candidate_path, require_manifest=True):
                                if _is_remote_downloader_manifest(candidate_path / "manifest.json"):
                                    name_matches.append(candidate_path)
                    except Exception:
                        pass
        except Exception:
            pass

    deduped: list[Path] = []
    seen: set[str] = set()
    for path in exact_matches + name_matches:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            deduped.append(path)
    return deduped


def _find_extension_in_browser_preferences(ext_id: Optional[str] = None) -> Optional[Path]:
    """브라우저 프로필에서 가장 우선순위가 높은 설치 확장 프로그램 경로를 반환합니다."""
    matches = _find_all_extension_dirs_in_browser_preferences(ext_id=ext_id)
    return matches[0] if matches else None


def _get_standard_extension_candidates(include_source_dir: bool = False) -> list[Path]:
    """일반적인 확장 프로그램 설치 후보 경로 목록을 반환합니다."""
    home_dir = Path.home()
    candidates = [
        home_dir / "Documents" / "RemoteDownloader-Extension",
        home_dir / "Downloads" / "RemoteDownloader-Extension",
        home_dir / "Downloads" / "rd" / "extension",
        Path(sys.executable).resolve().parent / "RemoteDownloader-Extension",
        Path(sys.executable).resolve().parent / "extension",
    ]
    if include_source_dir and not getattr(sys, "frozen", False):
        candidates.append(Path(__file__).resolve().parent / "extension")
    return candidates


def _get_extension_dir(ext_id: Optional[str] = None) -> Path:
    """크롬 확장 프로그램 디렉터리 경로를 지능적으로 확인합니다.

    1. 로컬 브라우저(Chrome, Edge, Whale, Brave) 프로필에서 현재 로드된 실제 설치 경로 우선 검색
    2. config.json 설정(extension_dir)에 유효한 경로가 지정되어 있는지 확인
    3. 일반적인 확장 프로그램 경로 후보군 확인 (Documents, Downloads 등)
    4. 위 후보가 없을 경우 Documents/RemoteDownloader-Extension 을 기본 경로로 선정
    (주의: PyInstaller 번들 임시 폴더인 _MEIxxxxxx는 대상에서 영구 배제)
    """
    # 1. 브라우저 프로필 자동 검색 (오래된 config.json extension_dir 보다 실제 로드된 경로를 우선)
    detected_from_browser = _find_extension_in_browser_preferences(ext_id=ext_id)
    if detected_from_browser:
        try:
            save_settings({"extension_dir": str(detected_from_browser)})
        except Exception:
            pass
        return detected_from_browser

    # 2. config.json 설정 확인
    settings = load_settings()
    configured_dir = str(settings.get("extension_dir") or "").strip()
    if configured_dir:
        cand = Path(configured_dir).resolve()
        if _is_valid_extension_dir(cand, require_manifest=True):
            return cand

    # 3. 후보 경로 탐색
    for cand in _get_standard_extension_candidates(include_source_dir=True):
        cand_resolved = cand.resolve()
        if _is_valid_extension_dir(cand_resolved, require_manifest=True):
            try:
                save_settings({"extension_dir": str(cand_resolved)})
            except Exception:
                pass
            return cand_resolved

    # 4. 모두 실패한 경우 기본값
    default_dir = (Path.home() / "Documents" / "RemoteDownloader-Extension").resolve()
    default_dir.mkdir(parents=True, exist_ok=True)
    try:
        save_settings({"extension_dir": str(default_dir)})
    except Exception:
        pass
    return default_dir


def _get_all_target_extension_dirs(ext_id: Optional[str] = None) -> list[Path]:
    """로컬 업데이트 시 함께 동기화할 모든 유효 확장 프로그램 디렉터리 목록을 반환합니다."""
    primary = _get_extension_dir(ext_id=ext_id).resolve()
    raw_dirs: list[Path] = [primary]

    raw_dirs.extend(_find_all_extension_dirs_in_browser_preferences(ext_id=ext_id))

    settings = load_settings()
    configured_dir = str(settings.get("extension_dir") or "").strip()
    if configured_dir:
        cand = Path(configured_dir).resolve()
        if _is_valid_extension_dir(cand, require_manifest=True):
            raw_dirs.append(cand)

    for cand in _get_standard_extension_candidates(include_source_dir=False):
        cand_resolved = cand.resolve()
        if _is_valid_extension_dir(cand_resolved, require_manifest=True):
            raw_dirs.append(cand_resolved)

    deduped: list[Path] = []
    seen: set[str] = set()
    for p in raw_dirs:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            deduped.append(p)
    return deduped


def _validate_extension_zip_entry(filename: str) -> str:
    """확장 프로그램 zip 내부 경로의 확장자 화이트리스트 및 경로 탈출 여부를 검증합니다."""
    normalized = filename.replace("\\", "/")
    if (
        not normalized
        or normalized.startswith("/")
        or ":" in normalized
    ):
        raise ValueError("보안 위협 감지: 허용되지 않는 상위 경로 조작(Zip Slip) 시도가 감지되었습니다.")

    parts = [part for part in normalized.split("/") if part]
    if not parts or any(part in (".", "..") for part in parts):
        raise ValueError("보안 위협 감지: 허용되지 않는 상위 경로 조작(Zip Slip) 시도가 감지되었습니다.")

    ext = Path(parts[-1]).suffix.lower()
    if ext not in EXTENSION_ALLOWED_EXTENSIONS:
        raise ValueError(
            f"보안 위협 감지: 허용되지 않는 파일 확장자({ext})가 포함되어 있습니다."
        )
    return "/".join(parts)


def _safe_extract_extension_zip(zip_bytes: bytes, target_dir: Path) -> int:
    """확장 프로그램 zip 데이터를 보안 검증 후 안전하게 대상 폴더에 덮어씁니다."""
    target_dir = Path(target_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        infolist = zf.infolist()
        if not infolist:
            raise ValueError("압축 파일이 비어 있습니다.")

        file_entries = []
        for info in infolist:
            if info.is_dir() or info.filename.endswith("/"):
                continue

            rel_posix = _validate_extension_zip_entry(info.filename)
            dest_path = (target_dir / rel_posix).resolve()
            try:
                is_safe_path = dest_path.is_relative_to(target_dir)
            except AttributeError:
                is_safe_path = str(dest_path).startswith(str(target_dir) + os.sep) or dest_path == target_dir
            if not is_safe_path:
                raise ValueError(
                    "보안 위협 감지: 상위 경로 조작(Zip Slip) 시도가 감지되었습니다."
                )
            file_entries.append((info, rel_posix))

        if not file_entries:
            raise ValueError("압축 파일이 비어 있습니다.")

        for info, rel_posix in file_entries:
            dest_path = (target_dir / rel_posix).resolve()
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
        return len(file_entries)


def _extract_extension_files_map(zip_bytes: bytes) -> dict[str, str]:
    """확장 프로그램 zip 데이터를 검증한 뒤 {상대경로: base64} 맵으로 반환합니다."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        infolist = zf.infolist()
        if not infolist:
            raise ValueError("압축 파일이 비어 있습니다.")

        files_map: dict[str, str] = {}
        for info in infolist:
            if info.is_dir() or info.filename.endswith("/"):
                continue
            rel_posix = _validate_extension_zip_entry(info.filename)
            raw_bytes = zf.read(info)
            files_map[rel_posix] = base64.b64encode(raw_bytes).decode("ascii")
        if not files_map:
            raise ValueError("압축 파일이 비어 있습니다.")
        return files_map


@app.route("/api/extension/update", methods=["POST"])
@login_required
def update_extension():
    """GitHub 공식 릴리즈에서 크롬 확장 프로그램 패키지를 안전하게 다운로드하여 로컬 폴더를 갱신합니다."""
    from urllib.parse import urlparse

    import requests

    data = request.get_json(silent=True) or {}
    tag_name = (data.get("tag") or data.get("tag_name") or "").strip()
    ext_id = (data.get("extension_id") or "").strip()

    if tag_name and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", tag_name):
        return jsonify({"status": "error", "success": False, "error": "유효하지 않은 릴리즈 태그 형식입니다."}), 400

    # 1. 깃허브 API에서 릴리즈 정보 조회
    release_api = (
        f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/releases/tags/{tag_name}"
        if tag_name
        else f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/releases/latest"
    )

    headers = {"User-Agent": "RemoteDownloader-Updater"}
    try:
        resp = requests.get(release_api, headers=headers, timeout=12)
    except Exception as e:
        return jsonify({"status": "error", "success": False, "error": f"GitHub API 접속 실패: {e}"}), 502

    if resp.status_code != 200:
        return (
            jsonify(
                {
                    "status": "error",
                    "success": False,
                    "error": f"GitHub 릴리즈 정보를 가져오지 못했습니다. ({resp.status_code})",
                }
            ),
            400,
        )

    rel_info = resp.json()
    resolved_tag = rel_info.get("tag_name", "latest")
    assets = rel_info.get("assets", [])

    # 2. RemoteDownloader-Extension.zip 애셋 찾기
    zip_asset = next(
        (a for a in assets if a.get("name") == "RemoteDownloader-Extension.zip"), None
    )
    if not zip_asset or not zip_asset.get("browser_download_url"):
        return (
            jsonify(
                {
                    "status": "error",
                    "success": False,
                    "error": "릴리즈에 확장 프로그램(RemoteDownloader-Extension.zip) 애셋이 없습니다.",
                }
            ),
            404,
        )

    download_url = zip_asset["browser_download_url"]

    # 3. [보안 안전장치 1] URL 도메인 및 HTTPS 검증
    parsed_url = urlparse(download_url)
    if not (
        parsed_url.scheme == "https"
        and (
            parsed_url.hostname == "github.com"
            or (parsed_url.hostname and parsed_url.hostname.endswith(".github.com"))
        )
    ):
        return jsonify({"status": "error", "success": False, "error": "신뢰할 수 없는 다운로드 출처입니다."}), 400

    # 4. 바이너리 다운로드 (메모리 버퍼)
    try:
        zip_resp = requests.get(download_url, headers=headers, timeout=30)
    except Exception as e:
        return jsonify({"status": "error", "success": False, "error": f"다운로드 네트워크 오류: {e}"}), 502

    if zip_resp.status_code != 200:
        return (
            jsonify(
                {
                    "status": "error",
                    "success": False,
                    "error": f"확장 프로그램 zip 다운로드 실패 ({zip_resp.status_code})",
                }
            ),
            502,
        )

    # 5. [보안 안전장치 2 & 3] Zip Slip 방어 및 파일 확장자 화이트리스트 검사 후 압축 해제 및 파일 맵 추출
    # ProxyFix가 신뢰 프록시를 정규화한 request.remote_addr만 사용 (임의 X-Forwarded-For 스푸핑 차단)
    client_ip = (request.remote_addr or "").strip()
    is_local_client = client_ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    updated_dirs: list[str] = []
    count = 0
    try:
        files_map = _extract_extension_files_map(zip_resp.content)
        count = len(files_map)
        if is_local_client:
            target_dirs = _get_all_target_extension_dirs(ext_id=ext_id)
            count = _safe_extract_extension_zip(zip_resp.content, target_dirs[0])
            updated_dirs.append(str(target_dirs[0]))
            for extra_dir in target_dirs[1:]:
                try:
                    _safe_extract_extension_zip(zip_resp.content, extra_dir)
                    updated_dirs.append(str(extra_dir))
                except Exception as extra_err:
                    logger.warning(f"추가 확장 프로그램 폴더 동기화 건너뜀 ({extra_dir}): {extra_err}")
    except ValueError as ve:
        return jsonify({"status": "error", "success": False, "error": str(ve)}), 400
    except Exception as e:
        return jsonify({"status": "error", "success": False, "error": f"확장 프로그램 갱신 중 오류: {e}"}), 500

    if is_local_client:
        logger.info(
            f"크롬 확장 프로그램이 GitHub 릴리즈({resolved_tag})로 성공적으로 업데이트되었습니다. ({count}개 파일 갱신, 경로: {', '.join(updated_dirs)})"
        )
    else:
        logger.info(
            f"원격 클라이언트({client_ip})로 크롬 확장 프로그램({resolved_tag}) 업데이트 패키지를 전달했습니다. ({count}개 파일)"
        )
    return jsonify(
        {
            "status": "ok",
            "success": True,
            "is_local_client": is_local_client,
            "message": (
                f"확장 프로그램이 {resolved_tag} 버전으로 안전하게 업데이트되었습니다."
                if is_local_client
                else f"원격 PC 적용용 {resolved_tag} 확장 프로그램 패키지를 준비했습니다."
            ),
            "version": resolved_tag,
            "updated_files": count,
            "target_dir": updated_dirs[0] if updated_dirs else "",
            "updated_dirs": updated_dirs,
            "files": files_map,
        }
    )


_app_release_cache = {"time": 0.0, "data": None}
APP_RELEASE_CACHE_TTL = 600.0  # 10분 캐시


def is_newer_version(current_ver: Optional[str], target_ver: Optional[str]) -> bool:
    """SemVer 버전 비교 (예: 'v0.1.34' vs 'v0.1.35'). target_ver가 더 크면 True."""
    if not target_ver:
        return False
    c_clean = re.sub(r"^[vV]", "", (current_ver or "").strip())
    t_clean = re.sub(r"^[vV]", "", target_ver.strip())
    if not t_clean or c_clean == t_clean:
        return False

    def parse_parts(v_str: str) -> list:
        parts = []
        for p in v_str.split("."):
            m = re.match(r"^(\d+)", p)
            parts.append(int(m.group(1)) if m else 0)
        return parts

    c_parts = parse_parts(c_clean)
    t_parts = parse_parts(t_clean)
    max_len = max(len(c_parts), len(t_parts))
    c_parts += [0] * (max_len - len(c_parts))
    t_parts += [0] * (max_len - len(t_parts))
    return t_parts > c_parts


@app.route("/api/app/update/check", methods=["GET"])
def check_app_update():
    """GitHub 최신 릴리즈 정보를 조회하여 본 프로그램의 신규 버전 여부를 반환합니다."""
    import requests

    force = request.args.get("force", "false").lower() in ("true", "1", "yes")
    now = time.time()

    rel_info = None
    if not force and _app_release_cache["data"] and (now - _app_release_cache["time"] < APP_RELEASE_CACHE_TTL):
        rel_info = _app_release_cache["data"]
    else:
        release_api = f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/releases/latest"
        headers = {"User-Agent": "RemoteDownloader-Updater"}
        try:
            resp = requests.get(release_api, headers=headers, timeout=10)
            if resp.status_code == 200:
                rel_info = resp.json()
                _app_release_cache["time"] = now
                _app_release_cache["data"] = rel_info
            else:
                return (
                    jsonify(
                        {
                            "status": "error",
                            "error": f"GitHub API 응답 오류 ({resp.status_code})",
                        }
                    ),
                    502,
                )
        except Exception as e:
            return jsonify({"status": "error", "error": f"GitHub 통신 실패: {e}"}), 502

    if not rel_info:
        return jsonify({"status": "error", "error": "릴리즈 정보를 가져올 수 없습니다."}), 502

    latest_tag = rel_info.get("tag_name", "")
    has_update = is_newer_version(APP_VERSION_TAG, latest_tag)
    assets = rel_info.get("assets", [])
    exe_asset = next((a for a in assets if a.get("name") == "RemoteDownloader.exe"), None)

    is_frozen = getattr(sys, "frozen", False)
    docker_mode = is_docker_env()
    current_exe = str(Path(sys.executable).resolve())

    return jsonify(
        {
            "status": "ok",
            "current_version": APP_VERSION_TAG,
            "latest_version": latest_tag,
            "has_update": has_update,
            "release_notes": rel_info.get("body", ""),
            "release_url": rel_info.get("html_url", ""),
            "published_at": rel_info.get("published_at", ""),
            "is_frozen": is_frozen,
            "is_docker": docker_mode,
            "docker_image": f"ghcr.io/{GITHUB_REPO_OWNER.lower()}/{GITHUB_REPO_NAME.lower()}:latest",
            "executable_path": current_exe,
            "has_exe_asset": exe_asset is not None,
        }
    )


@app.route("/api/app/update", methods=["POST"])
@login_required
def update_app():
    """GitHub 공식 릴리즈에서 최신 RemoteDownloader.exe를 다운로드받아 안전하게 자가 업데이트 및 재시작합니다."""
    from urllib.parse import urlparse

    import requests

    data = request.get_json(silent=True) or {}
    tag_name = (data.get("tag") or data.get("tag_name") or "").strip()
    if tag_name and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", tag_name):
        return jsonify({"status": "error", "error": "유효하지 않은 릴리즈 태그 형식입니다."}), 400

    is_frozen = getattr(sys, "frozen", False)

    # 도커(Docker/NAS) 환경 감지 시 컨테이너 전용 업데이트 안내
    if is_docker_env():
        return jsonify(
            {
                "status": "info",
                "is_frozen": False,
                "mode": "docker",
                "message": "도커(Docker/NAS) 컨테이너 환경에서 실행 중입니다. 최신 버전 업데이트는 'docker compose pull && docker compose up -d' 명령어를 통해 진행해 주세요.",
            }
        )

    # 1. 소스 코드 실행 환경 (git pull 지원)
    if not is_frozen:
        git_dir = Path(__file__).resolve().parent / ".git"
        if git_dir.exists():
            try:
                proc = subprocess.run(
                    ["git", "pull", "origin", "main"],
                    cwd=str(git_dir.parent),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if proc.returncode == 0:
                    logger.info("개발 소스 환경에서 git pull을 통한 업데이트 완료")
                    return jsonify(
                        {
                            "status": "ok",
                            "is_frozen": False,
                            "mode": "git",
                            "message": "Git pull을 통해 최신 소스코드가 반영되었습니다. 프로그램을 재시작해 주세요.",
                            "output": proc.stdout.strip(),
                        }
                    )
                else:
                    return (
                        jsonify(
                            {
                                "status": "error",
                                "is_frozen": False,
                                "mode": "git",
                                "error": f"Git pull 실패: {proc.stderr.strip() or proc.stdout.strip()}",
                            }
                        ),
                        500,
                    )
            except Exception as e:
                return (
                    jsonify(
                        {
                            "status": "error",
                            "is_frozen": False,
                            "mode": "git",
                            "error": f"Git 업데이트 중 예외 발생: {e}",
                        }
                    ),
                    500,
                )

    # 2. 바이너리 실행 환경: 릴리즈 에셋에서 RemoteDownloader.exe 다운로드
    release_api = (
        f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/releases/tags/{tag_name}"
        if tag_name
        else f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/releases/latest"
    )

    headers = {"User-Agent": "RemoteDownloader-Updater"}
    try:
        resp = requests.get(release_api, headers=headers, timeout=12)
    except Exception as e:
        return jsonify({"status": "error", "error": f"GitHub API 접속 실패: {e}"}), 502

    if resp.status_code != 200:
        return (
            jsonify(
                {
                    "status": "error",
                    "error": f"GitHub 릴리즈 정보를 가져오지 못했습니다. ({resp.status_code})",
                }
            ),
            400,
        )

    rel_info = resp.json()
    resolved_tag = rel_info.get("tag_name", "latest")
    assets = rel_info.get("assets", [])

    exe_asset = next((a for a in assets if a.get("name") == "RemoteDownloader.exe"), None)
    if not exe_asset or not exe_asset.get("browser_download_url"):
        return (
            jsonify(
                {
                    "status": "error",
                    "error": "릴리즈에 실행 파일(RemoteDownloader.exe) 애셋이 존재하지 않습니다.",
                }
            ),
            404,
        )

    download_url = exe_asset["browser_download_url"]

    # 보안 안전장치: HTTPS 및 GitHub 도메인 출처 검증
    parsed_url = urlparse(download_url)
    if not (
        parsed_url.scheme == "https"
        and (
            parsed_url.hostname == "github.com"
            or (parsed_url.hostname and parsed_url.hostname.endswith(".github.com"))
        )
    ):
        return jsonify({"status": "error", "error": "신뢰할 수 없는 다운로드 출처입니다."}), 400

    target_exe = Path(sys.executable).resolve()
    temp_exe = target_exe.with_name(f"{target_exe.stem}_new{target_exe.suffix}")

    try:
        # 스트리밍 다운로드
        with requests.get(download_url, headers=headers, stream=True, timeout=120) as r:
            r.raise_for_status()
            with open(temp_exe, "wb") as f:
                for chunk in r.iter_content(chunk_size=64 * 1024):
                    if chunk:
                        f.write(chunk)

        # 바이너리 파일 유효성 검증
        file_size = temp_exe.stat().st_size
        if file_size < 1024 * 1024:  # 최소 1MB 이상이어야 유효한 실행 바이너리
            if temp_exe.exists():
                temp_exe.unlink()
            return jsonify({"status": "error", "error": "다운로드된 실행 파일의 크기가 비정상적입니다."}), 502

        # PE 헤더 'MZ' 매직 넘버 검증
        with open(temp_exe, "rb") as f:
            header = f.read(2)
            if header != b"MZ":
                if temp_exe.exists():
                    temp_exe.unlink()
                return jsonify({"status": "error", "error": "올바른 Windows 실행 파일(PE 포맷)이 아닙니다."}), 502

    except Exception as e:
        if temp_exe.exists():
            try:
                temp_exe.unlink()
            except OSError:
                pass
        return jsonify({"status": "error", "error": f"새 버전 다운로드 중 오류 발생: {e}"}), 502

    # 자가 교체 및 재시작용 배치 스크립트 작성
    updater_bat = target_exe.with_name("updater.bat")
    pid = os.getpid()

    bat_content = f"""@echo off
chcp 65001 >nul
title Remote Downloader Auto-Updater
echo [Remote Downloader] Updating to {resolved_tag}...
echo Waiting for existing process (PID: {pid}) to exit...

:: 1. 기존 프로세스 종료
taskkill /f /pid {pid} >nul 2>&1

:: 2. 파일 락 해제 대기 및 교체 재시도 루프 (최대 30초, ping 딜레이 사용 - timeout 명령은 백그라운드 프로세스에서 실패함)
set ATTEMPTS=0
:RETRY_MOVE
ping 127.0.0.1 -n 2 >nul
if not exist "{temp_exe}" goto START_APP
move /y "{temp_exe}" "{target_exe}" >nul 2>&1
if not errorlevel 1 goto START_APP

set /a ATTEMPTS+=1
if %ATTEMPTS% LSS 30 goto RETRY_MOVE
echo [ERROR] Failed to replace executable after 30 attempts.
goto FINISH

:START_APP
echo Starting updated Remote Downloader ({resolved_tag})...
:: PyInstaller onefile 부모 프로세스의 임시폴더(_MEI) 환경 상속 차단 (재시작 실패 원인)
set PYINSTALLER_RESET_ENVIRONMENT=1
set _MEIPASS2=
set _PYI_APPLICATION_HOME_DIR=
set _PYI_ARCHIVE_FILE=
set _PYI_PARENT_PROCESS_LEVEL=
set _PYI_SPLASH_IPC=
cd /d "{target_exe.parent}"
start "" "{target_exe}"

:FINISH
ping 127.0.0.1 -n 3 >nul
del "%~f0" >nul 2>&1
"""

    try:
        updater_bat.write_text(bat_content, encoding="utf-8")
    except Exception as e:
        return jsonify({"status": "error", "error": f"업데이터 스크립트 생성 실패: {e}"}), 500

    # 배치 스크립트를 독립 프로세스로 백그라운드 구동
    CREATE_NO_WINDOW = 0x08000000
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    try:
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("_PYI_") and k != "_MEIPASS2"
        }
        clean_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        subprocess.Popen(
            ["cmd.exe", "/c", str(updater_bat)],
            cwd=str(target_exe.parent),
            env=clean_env,
            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
    except Exception as e:
        return jsonify({"status": "error", "error": f"업데이터 프로세스 실행 실패: {e}"}), 500

    logger.info(
        f"본 프로그램({target_exe.name})이 {resolved_tag} 버전으로 업데이트 및 재시작됩니다."
    )

    # 1초 후 메인 프로세스 종료 예약
    def _delayed_exit():
        time.sleep(1.0)
        os._exit(0)

    threading.Thread(target=_delayed_exit, daemon=True).start()

    return jsonify(
        {
            "status": "ok",
            "is_frozen": True,
            "message": f"성공적으로 {resolved_tag} 버전으로 업데이트되었습니다! 프로그램이 3초 후 자동으로 재시작됩니다.",
            "version": resolved_tag,
        }
    )


@app.route("/api/settings", methods=["GET"])
@login_required
def get_settings():
    from downloader.gdrive_api import is_gdrive_oauth_configured

    s = load_settings()
    raw_token = s.get("api_token")
    api_token = raw_token if isinstance(raw_token, str) and raw_token else get_or_create_api_token()
    return jsonify(
        serialize_public_settings(
            s,
            gdrive_oauth_connected=is_gdrive_oauth_configured(s),
            api_token=api_token,
        )
    )


@app.route("/api/token/regenerate", methods=["POST"])
@login_required
def regenerate_token():
    """API 전용 전송 토큰을 새로 발급하고 이전 토큰을 무효화합니다."""
    new_token = generate_api_token()
    updated = save_settings({"api_token": new_token})
    return jsonify(
        {
            "success": True,
            "api_token": updated.get("api_token", new_token),
            "message": "새로운 API 전송 토큰이 발급되었습니다. 이전 토큰은 즉시 무효화되었습니다.",
        }
    )


@app.route("/api/settings", methods=["POST"])
@login_required
def update_settings():
    data = request.get_json(silent=True) or {}

    # 0. 서버 포트 번호 변경 검증 (1 ~ 65535)
    if "port" in data:
        try:
            port_val = int(data["port"])
            if 1 <= port_val <= 65535:
                data["port"] = port_val
            else:
                return jsonify(
                    {
                        "success": False,
                        "error": "포트 번호는 1 ~ 65535 사이의 정수여야 합니다.",
                    }
                ), 400
        except (ValueError, TypeError):
            return jsonify(
                {"success": False, "error": "유효한 포트 번호를 입력해주세요."}
            ), 400

    # 1. 아이디 변경 검증
    if "auth_username" in data:
        new_user = str(data["auth_username"]).strip()
        if not new_user:
            return jsonify(
                {"success": False, "error": "로그인 아이디는 비워둘 수 없습니다."}
            ), 400
        data["auth_username"] = new_user

    # 2. 비밀번호 변경 요청 시 확인 일치 여부 검증 및 scrypt 단방향 암호화 해시 저장 (비워둔 경우 기존 유지)
    new_pw = str(data.get("auth_password", "")).strip()
    if new_pw:
        if "auth_password_confirm" in data:
            confirm_pw = str(data.get("auth_password_confirm", "")).strip()
            if new_pw != confirm_pw:
                return jsonify(
                    {
                        "success": False,
                        "error": "새 비밀번호와 비밀번호 확인이 일치하지 않습니다.",
                    }
                ), 400
        data["auth_password"] = hash_password(new_pw)
    else:
        data.pop("auth_password", None)
    data.pop("auth_password_confirm", None)

    # 3. 사전 등록 비밀번호 목록 동기화 (auto_passwords / terabox_password)
    if "auto_passwords" in data:
        data["auto_passwords"] = str(data.get("auto_passwords") or "").strip()
        if not data.get("terabox_password"):
            data["terabox_password"] = data["auto_passwords"]
    elif "terabox_password" in data:
        data["terabox_password"] = str(data.get("terabox_password") or "").strip()
        if not data.get("auto_passwords"):
            data["auto_passwords"] = data["terabox_password"]

    if "ignored_urls" in data:
        data["ignored_urls"] = str(data.get("ignored_urls") or "").strip()

    # 4. 브라우저 세션 유지 기간 설정 검증 및 Flask 앱 반영
    if "session_lifetime_days" in data:
        try:
            days = int(data["session_lifetime_days"])
            if 1 <= days <= 365:
                data["session_lifetime_days"] = days
        except (ValueError, TypeError):
            pass

    # 5. 쿠키/토큰 문자열 필드 정규화 (None 방지 및 앞뒤 공백 제거)
    for key in (
        "gofile_token",
        "gofile_proxy",
        "outbound_proxy",
        "terabox_cookie",
        "naver_cafe_cookie",
        "gdrive_cookie",
        "gdrive_sid",
        "gdrive_hsid",
        "gdrive_ssid",
        "gdrive_client_id",
        "gdrive_client_secret",
    ):
        if key in data:
            data[key] = str(data.get(key) or "").strip()

    for pkey, plabel in (
        ("gofile_proxy", "GoFile 프록시"),
        ("outbound_proxy", "전역 아웃바운드 프록시"),
    ):
        if pkey in data:
            try:
                data[pkey] = validate_proxy_url(data[pkey], label=plabel)
            except ValueError as ve:
                return jsonify({"success": False, "error": str(ve)}), 400

    # OAuth 토큰/계정 이메일은 전용 OAuth 엔드포인트에서만 갱신되도록 일반 설정 저장에서 덮어쓰기 방지
    data.pop("gdrive_refresh_token", None)
    data.pop("gdrive_account_email", None)
    data.pop("gdrive_oauth_connected", None)

    if "outbound_proxy_mode" in data:
        mode_val = str(data.get("outbound_proxy_mode") or "on_failure").strip().lower()
        if mode_val not in ("always", "on_failure"):
            return jsonify(
                {
                    "success": False,
                    "error": "프록시 동작 모드는 'always' 또는 'on_failure'여야 합니다.",
                }
            ), 400
        data["outbound_proxy_mode"] = mode_val

    for bkey in (
        "gdrive_auto_copy_on_quota",
        "gdrive_delete_temp_copy",
        "outbound_proxy_enabled",
        "allow_html_downloads",
    ):
        if bkey in data:
            data[bkey] = bool(data[bkey])

    if "auto_download_max_gb" in data:
        try:
            data["auto_download_max_gb"] = max(
                0, min(10000, int(data.get("auto_download_max_gb") or 0))
            )
        except (TypeError, ValueError):
            data["auto_download_max_gb"] = 0

    prev_settings = load_settings()
    if (
        "gdrive_client_id" in data
        and data["gdrive_client_id"] != prev_settings.get("gdrive_client_id", "")
    ) or (
        "gdrive_client_secret" in data
        and data["gdrive_client_secret"] != prev_settings.get("gdrive_client_secret", "")
    ):
        from downloader.gdrive_api import clear_token_cache

        clear_token_cache()

    updated = save_settings(data)
    from downloader.gdrive_api import is_gdrive_oauth_configured
    app.permanent_session_lifetime = timedelta(
        days=int(updated.get("session_lifetime_days", 30))
    )
    download_manager.configure_workers(int(updated.get("max_concurrent_downloads", 3)))
    kone_watcher.stop()

    # 현재 로그인된 브라우저 세션의 아이디 및 자격증명 서명을 즉시 동기화 (로그아웃 튕김 방지)
    session["username"] = updated.get("auth_username", "admin")
    session["credential_signature"] = credential_signature(updated)
    return jsonify(
        {
            "success": True,
            "settings": serialize_public_settings(
                updated,
                gdrive_oauth_connected=is_gdrive_oauth_configured(updated),
            ),
        }
    )


_GDRIVE_OAUTH_STATES: dict[str, dict] = {}
_GDRIVE_OAUTH_LOCK = threading.RLock()


def _prune_gdrive_oauth_states() -> None:
    now = time.time()
    expired = [
        st
        for st, info in _GDRIVE_OAUTH_STATES.items()
        if now - float(info.get("created_at", 0.0)) > 900
    ]
    for st in expired:
        _GDRIVE_OAUTH_STATES.pop(st, None)


def _resolve_gdrive_redirect_uri() -> str:
    """Google OAuth 콜백 URI를 결정합니다.

    GDRIVE_REDIRECT_URI 환경변수가 지정된 경우(역방향 프록시 HTTPS + Web OAuth 클라이언트) 이를 우선 사용하고,
    기본값은 Google Desktop App OAuth 클라이언트와 호환되는 localhost/127.0.0.1 콜백 URI를 반환합니다.
    """
    env_redirect = (os.environ.get("GDRIVE_REDIRECT_URI") or "").strip()
    if env_redirect.lower().startswith(("http://", "https://")):
        return env_redirect
    req_host = (request.host or "").split(":")[0].strip().lower()
    if req_host in ("localhost", "127.0.0.1"):
        return f"{request.scheme}://{request.host}/api/gdrive/oauth/callback"
    port = int(load_settings().get("port", 7971))
    return f"http://127.0.0.1:{port}/api/gdrive/oauth/callback"


@app.route("/api/gdrive/oauth/start", methods=["POST"])
@login_required
def gdrive_oauth_start():
    """Google Drive OAuth 2.0 인증 URL을 생성하고 Client ID/Secret을 저장합니다."""
    import secrets as _secrets
    from downloader.gdrive_api import build_oauth_url

    data = request.get_json(silent=True) or {}
    s = load_settings()
    client_id = str(data.get("client_id") or s.get("gdrive_client_id") or "").strip()
    client_secret = str(
        data.get("client_secret") or s.get("gdrive_client_secret") or ""
    ).strip()

    if not client_id or not client_secret:
        return jsonify(
            {
                "success": False,
                "error": "Google OAuth Client ID와 Client Secret을 모두 입력해 주세요.",
            }
        ), 400

    save_settings(
        {
            "gdrive_client_id": client_id,
            "gdrive_client_secret": client_secret,
        }
    )

    redirect_uri = str(data.get("redirect_uri") or "").strip() or _resolve_gdrive_redirect_uri()
    state = _secrets.token_urlsafe(24)
    with _GDRIVE_OAUTH_LOCK:
        _prune_gdrive_oauth_states()
        _GDRIVE_OAUTH_STATES[state] = {
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "created_at": time.time(),
        }

    auth_url = build_oauth_url(client_id, redirect_uri, state=state)
    return jsonify(
        {
            "success": True,
            "auth_url": auth_url,
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )


@app.route("/api/gdrive/oauth/callback", methods=["GET"])
def gdrive_oauth_callback():
    """Google OAuth 2.0 리다이렉트 콜백을 처리하고 Refresh Token을 저장합니다."""
    import html as _html
    from downloader.gdrive_api import exchange_code_for_tokens, get_account_info

    def _render_popup_html(ok: bool, title: str, msg: str, email: str = "") -> tuple[str, int]:
        color = "#34d399" if ok else "#f87171"
        payload_js = (
            json.dumps(
                {
                    "type": "gdrive-oauth-done",
                    "success": ok,
                    "message": msg,
                    "email": email,
                },
                ensure_ascii=False,
            )
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
        )
        body = f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>{_html.escape(title)}</title>
<style>
body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; padding: 20px; box-sizing: border-box; }}
.box {{ max-width: 440px; width: 100%; background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 26px; text-align: center; box-shadow: 0 18px 40px rgba(0,0,0,0.45); }}
h2 {{ margin: 0 0 10px; color: {color}; font-size: 1.2rem; }}
p {{ margin: 0 0 18px; color: #cbd5e1; font-size: 0.92rem; line-height: 1.55; word-break: break-word; }}
button {{ background: #3b82f6; color: #fff; border: none; border-radius: 8px; padding: 10px 20px; font-weight: 600; cursor: pointer; }}
</style></head><body><div class="box">
<h2>{_html.escape(title)}</h2>
<p>{_html.escape(msg)}</p>
<button onclick="window.close()">창 닫기</button>
</div><script>
try {{
  var targetOrigin = (window.location && window.location.origin && window.location.origin !== 'null') ? window.location.origin : '*';
  if (window.opener) window.opener.postMessage({payload_js}, targetOrigin);
}} catch (e) {{}}
{ "setTimeout(function(){ try { window.close(); } catch(e){} }, 1800);" if ok else "" }
</script></body></html>"""
        return body, (200 if ok else 400)

    error = (request.args.get("error") or "").strip()
    if error:
        return _render_popup_html(
            False, "Google 연결 취소됨", f"Google 인증이 취소되었거나 실패했습니다: {error}"
        )

    code = (request.args.get("code") or "").strip()
    state = (request.args.get("state") or "").strip()
    if not code or not state:
        return _render_popup_html(
            False, "잘못된 콜백 요청", "인증 코드 또는 상태(state) 파라미터가 누락되었습니다."
        )

    with _GDRIVE_OAUTH_LOCK:
        _prune_gdrive_oauth_states()
        pending = _GDRIVE_OAUTH_STATES.pop(state, None)

    if not pending:
        return _render_popup_html(
            False,
            "인증 세션 만료",
            "인증 대기 세션이 만료되었거나 유효하지 않습니다. 설정 창에서 다시 연결을 시도해 주세요.",
        )

    try:
        tokens = exchange_code_for_tokens(
            pending["client_id"],
            pending["client_secret"],
            code,
            pending["redirect_uri"],
        )
        s = load_settings()
        refresh_token = tokens.get("refresh_token") or str(
            s.get("gdrive_refresh_token") or ""
        ).strip()
        if not refresh_token:
            return _render_popup_html(
                False,
                "Refresh Token 누락",
                "Google에서 Refresh Token을 발급하지 않았습니다. Google 계정 보안 설정에서 기존 앱 권한을 해제한 뒤 다시 연결해 주세요.",
            )

        acct = get_account_info(tokens["access_token"])
        email = acct.get("email") or ""
        save_settings(
            {
                "gdrive_client_id": pending["client_id"],
                "gdrive_client_secret": pending["client_secret"],
                "gdrive_refresh_token": refresh_token,
                "gdrive_account_email": email,
            }
        )
        return _render_popup_html(
            True,
            "✅ Google Drive 연결 완료",
            f"{email or 'Google 계정'}이(가) 정상적으로 연결되었습니다. 이 창은 자동으로 닫힙니다.",
            email=email,
        )
    except Exception as e:
        logger.exception("Google Drive OAuth 콜백 처리 실패")
        return _render_popup_html(False, "Google 연결 실패", str(e))


@app.route("/api/gdrive/oauth/exchange", methods=["POST"])
@login_required
def gdrive_oauth_exchange():
    """원격/LAN 접속 환경에서 리다이렉트 URL 또는 인증 코드(code)를 직접 붙여넣어 연결을 완료합니다."""
    from downloader.gdrive_api import (
        exchange_code_for_tokens,
        get_account_info,
    )

    data = request.get_json(silent=True) or {}
    s = load_settings()
    code = str(data.get("code") or "").strip()
    client_id = str(data.get("client_id") or s.get("gdrive_client_id") or "").strip()
    client_secret = str(
        data.get("client_secret") or s.get("gdrive_client_secret") or ""
    ).strip()
    redirect_uri = str(data.get("redirect_uri") or "").strip() or _resolve_gdrive_redirect_uri()

    if not code:
        return jsonify(
            {"success": False, "error": "인증 코드 또는 리다이렉트된 주소를 입력해 주세요."}
        ), 400
    if not client_id or not client_secret:
        return jsonify(
            {"success": False, "error": "Google Client ID와 Client Secret이 필요합니다."}
        ), 400

    try:
        tokens = exchange_code_for_tokens(client_id, client_secret, code, redirect_uri)
        refresh_token = tokens.get("refresh_token") or str(
            s.get("gdrive_refresh_token") or ""
        ).strip()
        if not refresh_token:
            return jsonify(
                {
                    "success": False,
                    "error": "Google에서 Refresh Token을 반환하지 않았습니다. 동의 화면에서 다시 허용해 주세요.",
                }
            ), 400

        acct = get_account_info(tokens["access_token"])
        email = acct.get("email") or ""
        save_settings(
            {
                "gdrive_client_id": client_id,
                "gdrive_client_secret": client_secret,
                "gdrive_refresh_token": refresh_token,
                "gdrive_account_email": email,
            }
        )
        return jsonify(
            {
                "success": True,
                "connected": True,
                "email": email,
                "free_bytes": acct.get("free_bytes"),
                "limit_bytes": acct.get("limit_bytes"),
            }
        )
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@app.route("/api/gdrive/oauth/status", methods=["GET"])
@login_required
def gdrive_oauth_status():
    """Google Drive 공식 API 연결 상태를 조회하고(?verify=1 시 실시간 토큰·용량 검증) 반환합니다."""
    from downloader.gdrive_api import (
        get_access_token,
        get_account_info,
        is_gdrive_oauth_configured,
    )

    s = load_settings()
    connected = is_gdrive_oauth_configured(s)
    email = str(s.get("gdrive_account_email") or "")
    verify = request.args.get("verify") in ("1", "true", "yes")
    if not connected:
        return jsonify({"success": True, "connected": False, "email": ""})

    if not verify:
        return jsonify({"success": True, "connected": True, "email": email})

    try:
        token = get_access_token(
            str(s.get("gdrive_client_id") or ""),
            str(s.get("gdrive_client_secret") or ""),
            str(s.get("gdrive_refresh_token") or ""),
        )
        acct = get_account_info(token)
        if acct.get("email") and acct["email"] != email:
            email = acct["email"]
            save_settings({"gdrive_account_email": email})
        return jsonify(
            {
                "success": True,
                "connected": True,
                "email": email,
                "free_bytes": acct.get("free_bytes"),
                "limit_bytes": acct.get("limit_bytes"),
                "usage_bytes": acct.get("usage_bytes"),
            }
        )
    except Exception as e:
        return jsonify(
            {"success": False, "connected": False, "email": email, "error": str(e)}
        ), 400


@app.route("/api/gdrive/oauth/disconnect", methods=["POST"])
@login_required
def gdrive_oauth_disconnect():
    """저장된 Google Drive OAuth 연결을 해제합니다."""
    from downloader.gdrive_api import clear_token_cache

    clear_token_cache()
    save_settings(
        {
            "gdrive_refresh_token": "",
            "gdrive_account_email": "",
        }
    )
    return jsonify({"success": True, "connected": False})


@app.route("/api/kone/status", methods=["GET"])
@login_required
def kone_status():
    """Kone.gg 자동 감시자 상태 조회."""
    return jsonify(kone_watcher.get_status())


@app.route("/api/kone/check-now", methods=["POST"])
@login_required
def kone_check_now():
    """Kone.gg 게시판의 새 글을 지금 즉시 확인하고 다운로드 링크를 큐에 등록합니다."""
    res = kone_watcher.check_board(is_manual=True)
    return jsonify(res)


@app.route("/api/kone/reset", methods=["POST"])
@login_required
def kone_reset():
    """Kone.gg 감시 기준점을 현재 게시판으로 재설정하거나 최근 N개 게시글을 다시 스캔합니다."""
    data = request.get_json(silent=True) or {}
    recheck_count = int(data.get("recheck_latest_count", 0) or 0)
    return jsonify(kone_watcher.reset_watermark(recheck_latest_count=recheck_count))


@app.route("/api/kone/download-post", methods=["POST"])
@login_required
def kone_download_post():
    """Kone.gg 특정 게시글의 다운로드 링크를 즉시 추출하여 대기열에 추가합니다."""
    data = request.get_json(silent=True) or {}
    post_url = str(data.get("url") or "").strip()
    post_title = str(data.get("title") or "").strip()
    post_id = str(data.get("id") or "").strip()
    return jsonify(
        kone_watcher.download_post_by_url(
            post_url=post_url, post_title=post_title, post_id=post_id
        )
    )


@app.route("/api/watcher-plugins", methods=["GET"])
@login_required
def list_watcher_plugins():
    """설치된 JSON 자동 감시 플러그인 목록 및 공식 레퍼런스 템플릿 조회."""
    return jsonify({"success": True, **watcher_plugin_manager.list_plugins()})


@app.route("/api/watcher-plugins/install", methods=["POST"])
@login_required
def install_watcher_plugin():
    """JSON 명세 또는 공식 템플릿 ID로 자동 감시 플러그인을 설치합니다."""
    data = request.get_json(silent=True) or {}
    template_id = str(data.get("template_id") or "").strip()
    if template_id:
        res = watcher_plugin_manager.install_template(template_id)
        return jsonify(res), (200 if res.get("success") else 400)

    manifest = data.get("manifest")
    if isinstance(manifest, str):
        try:
            manifest = json.loads(manifest)
        except json.JSONDecodeError as e:
            return jsonify({"success": False, "error": f"JSON 문법 오류: {e}"}), 400
    if not isinstance(manifest, dict):
        return jsonify({"success": False, "error": "유효한 플러그인 JSON(manifest)이 필요합니다."}), 400

    initial_config = data.get("config") if isinstance(data.get("config"), dict) else None
    res = watcher_plugin_manager.install_plugin(manifest, initial_config=initial_config)
    if res.get("success") and res.get("plugin_id") == "kone_watcher":
        kone_watcher.stop()
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/<plugin_id>", methods=["DELETE"])
@login_required
def uninstall_watcher_plugin(plugin_id: str):
    """설치된 자동 감시 플러그인을 삭제합니다."""
    res = watcher_plugin_manager.uninstall_plugin(plugin_id)
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/<plugin_id>/config", methods=["POST"])
@login_required
def update_watcher_plugin_config(plugin_id: str):
    """특정 플러그인의 설정을 저장하고 감시 스레드를 재시작합니다."""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "설정 객체가 필요합니다."}), 400
    res = watcher_plugin_manager.update_plugin_config(plugin_id, data)
    if res.get("success") and plugin_id == "kone_watcher":
        kone_watcher.stop()
    return jsonify(res), (200 if res.get("success") else 404)


@app.route("/api/watcher-plugins/<plugin_id>/check-now", methods=["POST"])
@login_required
def check_watcher_plugin_now(plugin_id: str):
    """특정 플러그인의 게시판을 지금 즉시 확인합니다 (dry_run=true 시 다운로드 없이 미리보기)."""
    data = request.get_json(silent=True) or {}
    dry_run = bool(data.get("dry_run", False))
    res = watcher_plugin_manager.check_now(plugin_id, dry_run=dry_run)
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/<plugin_id>/reset", methods=["POST"])
@login_required
def reset_watcher_plugin(plugin_id: str):
    """특정 플러그인의 감시 기준점을 재설정하거나 최신 글을 다시 스캔합니다."""
    data = request.get_json(silent=True) or {}
    rescan_latest = bool(data.get("rescan_latest", False))
    res = watcher_plugin_manager.reset_plugin(plugin_id, rescan_latest=rescan_latest)
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/<plugin_id>/download-post", methods=["POST"])
@login_required
def download_watcher_plugin_post(plugin_id: str):
    """특정 플러그인의 감시 이력에 표시된 개별 게시글을 즉시 수동 다운로드합니다."""
    data = request.get_json(silent=True) or {}
    post_url = str(data.get("url") or "").strip()
    post_title = str(data.get("title") or "").strip()
    post_id = str(data.get("id") or "").strip()
    res = watcher_plugin_manager.download_post(
        plugin_id, post_url=post_url, post_title=post_title, post_id=post_id
    )
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/match", methods=["GET"])
@login_required
def match_watcher_plugins_for_url():
    """현재 브라우저 탭 URL과 일치하는 설치된 감시 플러그인 목록을 반환합니다."""
    target_url = (request.args.get("url") or "").strip()
    plugins = watcher_plugin_manager.find_matching_board_plugins(target_url)
    return jsonify({"success": True, "matched": bool(plugins), "plugins": plugins})


@app.route("/api/watcher-plugins/scan-page", methods=["POST"])
@login_required
def scan_watcher_plugin_page():
    """크롬 확장이 전달한 열린 게시판 목록 HTML을 감시 플러그인 규칙으로 스캔합니다."""
    data = request.get_json(silent=True) or {}
    target_url = str(data.get("url") or "").strip()
    page_html = data.get("page_html")
    plugin_id = str(data.get("plugin_id") or "").strip()
    if not target_url or not isinstance(page_html, str) or not page_html.strip():
        return jsonify({"success": False, "error": "게시판 URL과 페이지 HTML이 필요합니다."}), 400
    res = watcher_plugin_manager.scan_board_page_html(
        url=target_url,
        page_html=page_html[:900000],
        plugin_id=plugin_id,
    )
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/process-post", methods=["POST"])
@login_required
def process_watcher_plugin_post():
    """크롬 확장이 수집한 게시글 HTML을 감시 플러그인 규칙으로 분석·기록·자동 다운로드합니다."""
    data = request.get_json(silent=True) or {}
    plugin_id = str(data.get("plugin_id") or "").strip()
    post_url = str(data.get("url") or "").strip()
    page_html = data.get("page_html")
    if not plugin_id or not post_url or not isinstance(page_html, str) or not page_html.strip():
        return jsonify({"success": False, "error": "플러그인 ID, 게시글 URL, 페이지 HTML이 필요합니다."}), 400
    res = watcher_plugin_manager.process_board_post_html(
        plugin_id=plugin_id,
        post_url=post_url,
        page_html=page_html[:900000],
        post_title=str(data.get("title") or "").strip(),
        post_id=str(data.get("id") or "").strip(),
        category=str(data.get("category") or "").strip(),
        post_time=str(data.get("post_time") or "").strip(),
    )
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/test", methods=["POST"])
@login_required
def test_watcher_plugin():
    """플러그인 JSON을 설치 전 드라이런 테스트하여 파싱된 게시글 미리보기를 반환합니다."""
    data = request.get_json(silent=True) or {}
    manifest = data.get("manifest")
    if isinstance(manifest, str):
        try:
            manifest = json.loads(manifest)
        except json.JSONDecodeError as e:
            return jsonify({"success": False, "error": f"JSON 문법 오류: {e}"}), 400
    if not isinstance(manifest, dict):
        return jsonify({"success": False, "error": "테스트할 플러그인 JSON이 필요합니다."}), 400

    config_override = data.get("config") if isinstance(data.get("config"), dict) else None
    inspect_first = bool(data.get("inspect_first_post", False))
    res = watcher_plugin_manager.test_plugin_manifest(
        manifest, config_override=config_override, inspect_first_post=inspect_first
    )
    return jsonify(res), (200 if res.get("success") else 400)


@app.route("/api/watcher-plugins/<plugin_id>/export", methods=["GET"])
@login_required
def export_watcher_plugin(plugin_id: str):
    """설치된 플러그인의 JSON 명세를 다운로드 파일로 내보냅니다."""
    manifest = watcher_plugin_manager.export_plugin(plugin_id)
    if manifest is None:
        return jsonify({"success": False, "error": "플러그인을 찾을 수 없습니다."}), 404
    raw = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    return Response(
        raw,
        mimetype="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{plugin_id}.json"',
        },
    )


@app.route("/api/check-duplicate", methods=["POST"])
@login_required
def check_duplicate():
    """URL의 중복 여부를 사전 검사합니다."""
    data = request.get_json(silent=True) or {}
    url = str(data.get("url") or "").strip()
    is_dup, reason, info = download_manager.is_duplicate_url(url)
    return jsonify(
        {
            "is_duplicate": is_dup,
            "reason": reason,
            "info": info,
        }
    )


@app.route("/api/history/clear", methods=["POST"])
@login_required
def clear_download_history():
    """완료된 다운로드 URL 히스토리 캐시를 초기화합니다."""
    cleared = download_manager.clear_history()
    return jsonify({"success": True, "cleared_count": cleared})


@app.route("/api/network/egress-test", methods=["POST"])
@login_required
def test_network_egress():
    """현재 아웃바운드 프록시/VPN 터널을 통한 외부 출구 IP와 응답 지연을 확인합니다."""
    import requests as _req

    data = request.get_json(silent=True) or {}
    if "enabled" in data and data.get("enabled") is False:
        proxy_url = ""
    elif "proxy" in data:
        proxy_url = str(data.get("proxy") or "").strip()
    else:
        proxy_url = get_outbound_proxy(load_settings())

    try:
        proxy_url = validate_proxy_url(proxy_url, label="프록시")
    except ValueError as ve:
        return jsonify({"success": False, "error": str(ve)}), 400

    proxies = {"http": proxy_url, "https": proxy_url} if proxy_url else {}
    t0 = time.time()
    last_err = ""
    for probe_url, is_json in (
        ("https://api.ipify.org?format=json", True),
        ("https://ifconfig.me/ip", False),
    ):
        try:
            resp = _req.get(
                probe_url,
                proxies=proxies,
                timeout=8,
                headers={"User-Agent": "RemoteDownloader/EgressCheck"},
            )
            resp.raise_for_status()
            if is_json:
                egress_ip = str((resp.json() or {}).get("ip") or "").strip()
            else:
                egress_ip = resp.text.strip()
            if egress_ip:
                latency_ms = round((time.time() - t0) * 1000)
                return jsonify(
                    {
                        "success": True,
                        "egress_ip": egress_ip,
                        "via_proxy": bool(proxy_url),
                        "proxy_display": mask_proxy_url(proxy_url),
                        "latency_ms": latency_ms,
                    }
                )
        except Exception as e:
            last_err = str(e)

    return jsonify(
        {
            "success": False,
            "via_proxy": bool(proxy_url),
            "proxy_display": mask_proxy_url(proxy_url),
            "error": f"출구 IP 확인 실패: {last_err or '응답 없음'}",
        }
    ), 502


@app.route("/api/open-folder", methods=["POST"])
@login_required
def open_download_folder():
    """서버 PC의 윈도우 파일 탐색기에서 다운로드 폴더를 엽니다."""
    settings = load_settings()
    d_dir = str(settings.get("download_dir") or "")
    if not d_dir:
        return jsonify(
            {"success": False, "error": "다운로드 경로가 설정되지 않았습니다."}
        ), 400
    if is_docker_env():
        return jsonify(
            {
                "success": True,
                "path": d_dir,
                "message": f"NAS/도커 환경에서는 서버 호스트의 파일 탐색기를 직접 열 수 없습니다. (다운로드 저장 경로: {d_dir})",
            }
        )
    try:
        os.makedirs(d_dir, exist_ok=True)
        if os.name == "nt":
            os.startfile(d_dir)
        elif sys.platform == "darwin":
            subprocess.run(["open", d_dir], check=False)
        else:
            subprocess.run(["xdg-open", d_dir], check=False)
        return jsonify({"success": True, "path": d_dir})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/extension/download")
def download_extension_zip():
    """크롬 확장 프로그램 폴더를 zip 압축 파일로 패키징하여 다운로드 제공."""
    dist_zip = os.path.join(BASE_DIR, "dist", "RemoteDownloader-Extension.zip")
    if not os.path.isdir(os.path.join(BASE_DIR, "extension")) and os.path.isfile(
        dist_zip
    ):
        return send_file(
            dist_zip,
            as_attachment=True,
            download_name="RemoteDownloader-Extension.zip",
            mimetype="application/zip",
        )

    ext_dir = os.path.join(BASE_DIR, "extension")
    if not os.path.isdir(ext_dir):
        return jsonify(
            {"success": False, "error": "확장 프로그램 리소스를 찾을 수 없습니다."}
        ), 404
    memory_file = io.BytesIO()
    with zipfile.ZipFile(memory_file, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(ext_dir):
            for file in files:
                abs_path = os.path.join(root, file)
                rel_path = os.path.relpath(abs_path, ext_dir)
                zf.write(abs_path, arcname=rel_path)
    memory_file.seek(0)
    return Response(
        memory_file.getvalue(),
        mimetype="application/zip",
        headers={
            "Content-Disposition": "attachment; filename=RemoteDownloader-Extension.zip"
        },
    )


def print_banner(host, port, local_ips, username, password):
    """콘솔에 눈에 띄는 접속 가이드 배너를 출력합니다."""
    line = "=" * 65
    print("\n" + line)
    print(
        f"   🚀 [원격 다운로더 (Remote Downloader) {APP_VERSION_TAG}] 서버가 구동되었습니다! 🚀"
    )
    print(line)
    print("  🖥️  서버 PC 브라우저 접속:")
    print(f"      👉 http://localhost:{port}")
    print(f"      👉 http://127.0.0.1:{port}")
    print("\n  📱 스마트폰 또는 다른 PC에서 접속:")
    for ip in local_ips:
        print(f"      👉 http://{ip}:{port}")
    print(line)
    print("  🔒 [보안 로그인 계정 정보]")
    print(f"      • 아이디 (ID)    : {username}")
    if password.startswith(("scrypt:", "pbkdf2:")):
        print("      • 비밀번호 (PW) : [암호화(해시)되어 안전하게 보호 중]")
    elif password == "password1234":
        print(
            "      • 비밀번호 (PW) : password1234 (초기 기본값 - ⚙️ 설정에서 변경 권장)"
        )
    else:
        print("      • 비밀번호 (PW) : [설정된 비밀번호로 보호 중]")
    print(
        "      ※ 웹 화면 ⚙️ 설정에서 언제든 아이디/비밀번호를 자유롭게 변경할 수 있습니다."
    )
    print(line)
    print("  💡 같은 Wi-Fi나 공유기 네트워크에 연결된 기기에서 위 주소를 입력하세요.")
    print("  💡 서버를 종료하려면 Ctrl + C를 누르세요.")
    print(line + "\n")


_single_instance_lock = None


def ensure_single_instance():
    """중복 실행 방지: 동일 머신에서 이미 서버가 실행 중이면 즉시 경고 후 종료합니다."""
    global _single_instance_lock
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mutex_name = "Local\\RemoteDownloader_SingleInstance_Mutex"
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            print("\n" + "=" * 65)
            print("⚠️  [경고] 원격 다운로더 (Remote Downloader)가 이미 실행 중입니다!")
            print("    다른 터미널 창 또는 백그라운드 프로세스에서 서버가 이미 동작하고 있습니다.")
            print("    중복 실행으로 인한 다운로드 이중 발생 및 파일 손상을 방지하기 위해")
            print("    현재 프로세스를 즉시 종료합니다. 기존 서버를 확인해 주세요.")
            print("=" * 65 + "\n")
            sys.exit(1)
        _single_instance_lock = handle
    else:
        import fcntl

        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            lock_dir = CONFIG_DIR
        except Exception:
            lock_dir = Path.home()
        lock_path = lock_dir / ".remote_downloader.lock"
        f = None
        try:
            f = open(lock_path, "w", encoding="utf-8")
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _single_instance_lock = f
        except (BlockingIOError, OSError) as lock_err:
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass
            if isinstance(lock_err, BlockingIOError) or getattr(lock_err, "errno", None) in (11, 35):
                print("\n⚠️ [경고] 원격 다운로더가 이미 실행 중입니다. 중복 프로세스를 종료합니다.\n")
                sys.exit(1)
            else:
                logging.getLogger(__name__).warning("싱글 인스턴스 파일 락 획득 실패 (무시됨): %s", lock_err)


_SHUTDOWN_LOCK = threading.Lock()
_SHUTDOWN_DONE = False


def shutdown_server():
    """서버 종료 시 백그라운드 워커 및 상태를 안전하게 저장하고 정리합니다 (중복 호출 방지)."""
    global _SHUTDOWN_DONE
    with _SHUTDOWN_LOCK:
        if _SHUTDOWN_DONE:
            return
        _SHUTDOWN_DONE = True
    logger.info("원격 다운로더 서버를 정상 종료합니다...")
    try:
        watcher_plugin_manager.stop_all()
    except Exception:
        pass
    try:
        kone_watcher.stop()
    except Exception:
        pass
    try:
        download_manager.stop()
    except Exception:
        pass


def _sigterm_handler(signum, frame):
    logger.info("종료 신호(signal %s) 수신, 안전하게 종료합니다.", signum)
    shutdown_server()
    sys.exit(0)


atexit.register(shutdown_server)
try:
    signal.signal(signal.SIGTERM, _sigterm_handler)
except Exception:
    pass


if __name__ == "__main__":
    ensure_single_instance()
    settings = load_settings()

    # 트레이(--windowed) 모드에서도 서버 로그를 확인할 수 있도록 회전 로그 파일 연결
    log_file_path = CONFIG_DIR / "remote_downloader.log"
    try:
        from logging.handlers import RotatingFileHandler

        log_file_path.parent.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            str(log_file_path), maxBytes=5 * 1024 * 1024, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] (%(threadName)s) %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logging.getLogger().addHandler(fh)
    except Exception:
        pass

    env_host = (os.environ.get("HOST") or "").strip()
    env_port = (os.environ.get("PORT") or "").strip()
    host = env_host or ("0.0.0.0" if is_docker_env() else str(settings.get("host", "0.0.0.0")))
    port = (
        int(env_port)
        if env_port.isdigit() and 1 <= int(env_port) <= 65535
        else int(settings.get("port", 7971))
    )
    username = str(settings.get("auth_username", "admin"))
    password = str(settings.get("auth_password", "password1234"))
    local_ips = get_local_ip_addresses()

    print_banner(host, port, local_ips, username, password)

    wsgi_pref = (
        os.environ.get("WSGI_SERVER", "waitress" if is_docker_env() else "flask")
    ).strip().lower()

    def _serve_http() -> None:
        if wsgi_pref == "waitress":
            try:
                from waitress import serve as waitress_serve  # type: ignore[import-not-found]

                raw_threads = os.environ.get("WEB_THREADS", "32").strip()
                web_threads = (
                    max(8, min(128, int(raw_threads))) if raw_threads.isdigit() else 32
                )
                global _MAX_SSE_CLIENTS
                _MAX_SSE_CLIENTS = max(4, web_threads // 2)
                logger.info(
                    "Waitress 프로덕션 WSGI 서버 시작 (host=%s, port=%s, threads=%s, max_sse=%s, proxy_fix=%s)",
                    host,
                    port,
                    web_threads,
                    _MAX_SSE_CLIENTS,
                    _PROXY_FIX_COUNT,
                )
                waitress_serve(
                    app,
                    host=host,
                    port=port,
                    threads=web_threads,
                    connection_limit=256,
                    channel_timeout=120,
                    ident="RemoteDownloader",
                )
                return
            except ImportError:
                logger.warning(
                    "waitress 패키지가 설치되어 있지 않아 내장 Flask 서버로 전환합니다."
                )
        # threaded=True 로 멀티스레드 요청 및 SSE 완벽 지원
        app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)

    use_tray = (
        sys.platform == "win32"
        and not is_docker_env()
        and os.environ.get("REMOTE_DOWNLOADER_NO_TRAY") != "1"
        and "--console" not in sys.argv
    )
    if use_tray:
        try:
            from tray_app import run_tray_server

            started = run_tray_server(
                server_target=_serve_http,
                app_version=APP_VERSION,
                port=port,
                local_ips=local_ips,
                download_dir_getter=lambda: str(
                    load_settings().get("download_dir") or ""
                ),
                shutdown_callback=shutdown_server,
                log_file=log_file_path,
                download_manager=download_manager,
                watcher_plugin_manager=watcher_plugin_manager,
                on_settings_saved=lambda _updated: kone_watcher.stop(),
                desktop_token=_DESKTOP_LOCAL_TOKEN,
                profile_dir=CONFIG_DIR / "desktop_ui_profile",
                start_minimized="--minimized" in sys.argv,
            )
            if started:
                sys.exit(0)
        except Exception as tray_err:
            logger.warning("트레이 모드 실행 실패, 일반 서버 모드로 전환합니다: %s", tray_err)

    _serve_http()

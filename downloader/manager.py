import atexit
import json
import logging
import math
import os
import queue
import re
import tempfile
import threading
import time
import socket
import sys
import urllib.parse
import uuid
import requests
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import CONFIG_DIR

from .engine import (
    DownloadTask,
    fix_mojibake,
    format_bytes,
    format_eta,
    format_speed,
    sanitize_filename,
    sanitize_folder_name,
)
from .error_classifier import (
    is_permanent_error,
    is_proxy_fallback_eligible_error,
    is_retryable_error,
)
from .storage import atomic_write_json
from .transfer_policy import HttpTransferPolicy
from .resolvers.dispatcher import default_dispatcher
from .url_helper import canonical_url_key, clean_url, is_ignored_url

logger = logging.getLogger(__name__)

HISTORY_FILE = CONFIG_DIR / "download_history.json"
MAX_HISTORY_ENTRIES = 5000

JOBS_FILE = CONFIG_DIR / "jobs.json"
MAX_JOBS_ENTRIES = 5000

# 전역 설정(settings.json)에서 실시간으로 읽어야 하며 job.options에 스냅샷 박제되어서는 안 되는 키 목록
_GLOBAL_SETTINGS_KEYS = frozenset(
    {
        "host",
        "port",
        "download_dir",
        "max_concurrent_downloads",
        "chunk_size_kb",
        "gofile_token",
        "gofile_proxy",
        "outbound_proxy_enabled",
        "outbound_proxy_mode",
        "outbound_proxy",
        "auth_enabled",
        "auth_username",
        "auth_password",
        "api_token",
        "secret_key",
        "session_lifetime_days",
        "auto_subfolder",
        "subfolder_rule",
        "terabox_cookie",
        "terabox_save_path",
        "auto_passwords",
        "naver_cafe_cookie",
        "gdrive_cookie",
        "gdrive_sid",
        "gdrive_hsid",
        "gdrive_ssid",
        "gdrive_client_id",
        "gdrive_client_secret",
        "gdrive_refresh_token",
        "gdrive_account_email",
        "gdrive_auto_copy_on_quota",
        "gdrive_delete_temp_copy",
        "flaresolverr_url",
        "kone_auto_check",
        "kone_board_url",
        "kone_check_interval_sec",
        "kone_subfolder",
        "check_duplicate_url",
        "capture_source_page",
        "save_source_url_link",
        "ignore_ssl_certs",
        "allow_html_downloads",
        "aria2_http_enabled",
        "aria2_http_split",
        "extension_dir",
    }
)

_LEGACY_SNAPSHOT_MARKERS = frozenset(
    {
        "auth_username",
        "auth_password",
        "secret_key",
        "api_token",
        "max_concurrent_downloads",
        "chunk_size_kb",
        "outbound_proxy_mode",
        "kone_board_url",
    }
)


def _strip_legacy_settings_snapshot(opts: dict) -> dict:
    """구버전 add_url()이 전역 설정 전체를 job.options에 복사해 둔 스냅샷 키를 정리합니다."""
    if not isinstance(opts, dict) or not opts:
        return {}
    cleaned = dict(opts)
    is_legacy_snapshot = any(k in cleaned for k in _LEGACY_SNAPSHOT_MARKERS)
    if is_legacy_snapshot:
        for k in _GLOBAL_SETTINGS_KEYS:
            cleaned.pop(k, None)
        cleaned.pop("terabox_mode", None)
        cleaned.pop("terabox_password", None)
    else:
        for secret_key in ("auth_password", "secret_key", "api_token"):
            cleaned.pop(secret_key, None)
    return cleaned


def _sanitize_ini_value(value: str) -> str:
    return re.sub(r"[\r\n]+", " ", value or "").strip()


def save_url_shortcut_file(
    url: str,
    dest_dir: str,
    title_hint: str = "",
    download_url: str = "",
    source_page_url: str = "",
    filename: str = "",
    service_name: str = "",
) -> Optional[str]:
    """원본 페이지 또는 다운로드 주소 바로가기 파일(.url)을 대상 폴더에 저장합니다."""
    clean_target = _sanitize_ini_value(url)
    if not clean_target.lower().startswith(("http://", "https://", "magnet:")):
        return None

    clean_hint = fix_mojibake(title_hint or "")
    os.makedirs(dest_dir, exist_ok=True)
    safe_base = re.sub(
        r'[\\/*?:"<>|\r\n\t]+', "_", (clean_hint or "download")
    ).strip(" ._")
    if len(safe_base) > 90:
        safe_base = safe_base[:90].rstrip(" ._")
    shortcut_name = f"[다운로드링크] {safe_base or 'download'}.url"
    target_path = os.path.join(dest_dir, shortcut_name)

    if os.path.exists(target_path) and os.path.getsize(target_path) > 0:
        return target_path

    saved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "[InternetShortcut]",
        f"URL={clean_target}",
        "",
        "[RemoteDownloader]",
        f"DownloadURL={_sanitize_ini_value(download_url)}",
        f"SourcePageURL={_sanitize_ini_value(source_page_url)}",
        f"Title={_sanitize_ini_value(title_hint)}",
        f"Filename={_sanitize_ini_value(filename)}",
        f"Service={_sanitize_ini_value(service_name)}",
        f"SavedAt={saved_at}",
        "",
    ]
    try:
        with open(target_path, "w", encoding="utf-8", newline="\r\n") as stream:
            stream.write("\n".join(lines))
        logger.info("다운로드 URL 바로가기 저장 완료: %s", target_path)
        return target_path
    except OSError as e:
        logger.warning("다운로드 URL 바로가기 저장 실패 (%s): %s", target_path, e)
        return None


class DownloadJob:
    """단일 다운로드 작업 객체."""

    def __init__(
        self,
        url: str,
        download_dir: str,
        options: dict | None = None,
        job_id: str | None = None,
    ):
        self.id = job_id or str(uuid.uuid4())
        self.original_url = clean_url(url)
        self.download_dir = download_dir
        self.options = options or {}

        # 상태: queued, resolving, downloading, paused, completed, failed, cancelled
        self.status = "queued"
        self.service_name = "Auto"
        self.resolved_url = ""
        self.filename = ""
        self.file_path = ""
        self.error_message = ""

        # 진행 지표
        self.downloaded_bytes = 0
        self.total_bytes: Optional[int] = None
        self.progress = 0.0  # 0.0 ~ 100.0 %
        self.speed_bps = 0.0
        self.speed_str = "0 KB/s"
        self.eta_seconds: Optional[int | float] = None
        self.eta_str = "--:--"
        self.transfer_info: Optional[dict] = None
        # 원본 페이지 캡처 상태 ("" | "capturing" | "done" | "failed")
        self.capture_status: str = ""
        self.capture_error: str = ""

        # 자동/수동 다운로드 구분 (is_auto: True -> 자동, False -> 수동)
        self.is_auto: bool = bool(self.options.get("is_auto", False))
        self.download_type: str = "auto" if self.is_auto else "manual"

        # 시간
        self.created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.completed_at: Optional[str] = None

        # 출처 게시글 정보 (코네 등 자동 수집 시 글 제목/URL)
        self.referer: str = str(self.options.get("referer") or "").strip()
        self.source_title: str = str(
            self.options.get("source_title") or self.options.get("post_title") or ""
        ).strip()
        self.source_url: str = str(
            self.options.get("source_url")
            or self.options.get("post_url")
            or self.referer
            or ""
        ).strip()

        # 자동 재시도 제어 (대용량 다운로드 중단 대비 이어받기 재시도)
        self.retry_count: int = 0
        self.max_retries: int = 3

        # 내부 제어 객체
        self.task: Optional[Any] = None
        self.thread: Optional[threading.Thread] = None
        self._last_log_time: float = 0.0

    def to_dict(self) -> dict:
        """클라이언트 전달용 직렬화 딕셔너리 반환."""
        return {
            "id": self.id,
            "group_id": str(self.options.get("group_id") or self.id),
            "allow_html": bool(self.options.get("allow_html", False)),
            "original_url": self.original_url,
            "status": self.status,
            "service_name": self.service_name,
            "filename": self.filename
            or self.original_url.split("?")[0].split("/")[-1]
            or "파일",
            "file_path": self.file_path,
            "download_dir": self.download_dir,
            "error_message": self.error_message,
            "transfer_info": self.transfer_info,
            "capture_status": self.capture_status,
            "capture_error": self.capture_error,
            "source_title": self.source_title,
            "source_url": self.source_url,
            "referer": self.referer,
            "subfolder": self.options.get("subfolder", ""),
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "downloaded_str": format_bytes(self.downloaded_bytes),
            "total_str": format_bytes(self.total_bytes),
            "progress": round(self.progress, 1),
            "speed_bps": self.speed_bps,
            "speed_str": self.speed_str,
            "eta_seconds": self.eta_seconds,
            "eta_str": self.eta_str,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "is_auto": self.is_auto,
            "download_type": self.download_type,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries,
        }

    def to_storage_dict(self) -> dict:
        """디스크 영구 저장(jobs.json)용 직렬화 딕셔너리 반환."""
        clean_opts = {}
        if self.options and isinstance(self.options, dict):
            sanitized_opts = _strip_legacy_settings_snapshot(self.options)
            for k, v in sanitized_opts.items():
                if str(k).startswith("_") or k == "page_html":
                    continue
                if hasattr(v, "_mock_return_value") or hasattr(v, "mock_calls"):
                    continue
                if isinstance(v, (str, int, float, bool, list, dict)) or v is None:
                    clean_opts[k] = v
                else:
                    clean_opts[k] = str(v)

        return {
            "id": self.id,
            "original_url": self.original_url,
            "download_dir": self.download_dir or "",
            "options": clean_opts,
            "status": self.status,
            "service_name": self.service_name,
            "filename": self.filename or "",
            "file_path": self.file_path or "",
            "error_message": self.error_message or "",
            "downloaded_bytes": self.downloaded_bytes or 0,
            "total_bytes": self.total_bytes if self.total_bytes is not None else None,
            "progress": round(self.progress or 0.0, 1),
            "is_auto": self.is_auto,
            "download_type": self.download_type,
            "created_at": self.created_at,
            "completed_at": self.completed_at if self.completed_at else None,
            "referer": self.referer or "",
            "source_title": self.source_title or "",
            "source_url": self.source_url or "",
            "retry_count": self.retry_count or 0,
            "max_retries": self.max_retries or 3,
            "capture_status": self.capture_status or "",
            "capture_error": self.capture_error or "",
        }

    @classmethod
    def from_storage_dict(cls, data: dict) -> "DownloadJob":
        """디스크 저장 데이터로부터 DownloadJob 인스턴스를 복원합니다."""
        for key in ("id", "original_url", "download_dir"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                raise ValueError(f"Invalid stored job {key}")
        if data.get("options") is not None and not isinstance(data["options"], dict):
            raise ValueError("Invalid stored job options")
        for key in ("downloaded_bytes", "retry_count", "max_retries", "total_bytes"):
            value = data.get(key)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"Invalid stored job {key}")
        progress = data.get("progress", 0.0)
        if type(progress) not in (int, float) or not math.isfinite(progress) or not 0 <= progress <= 100:
            raise ValueError("Invalid stored job progress")
        if data.get("status", "queued") not in {
            "queued", "resolving", "downloading", "paused", "completed", "failed", "cancelled"
        }:
            raise ValueError("Invalid stored job status")
        for key in ("service_name", "filename", "file_path", "error_message", "referer", "source_title", "source_url"):
            if key in data and not isinstance(data[key], str):
                raise ValueError(f"Invalid stored job {key}")
        job = cls(
            url=data.get("original_url", ""),
            download_dir=data.get("download_dir", ""),
            options=_strip_legacy_settings_snapshot(data.get("options") or {}),
            job_id=data.get("id"),
        )
        job.status = data.get("status", "queued")
        job.service_name = data.get("service_name", "Auto")
        job.filename = data.get("filename", "")
        job.file_path = data.get("file_path", "")
        job.error_message = data.get("error_message", "")
        job.downloaded_bytes = data.get("downloaded_bytes", 0)
        job.total_bytes = data.get("total_bytes")
        job.progress = data.get("progress", 0.0)
        job.is_auto = bool(data.get("is_auto", False))
        job.download_type = data.get(
            "download_type", "auto" if job.is_auto else "manual"
        )
        job.created_at = data.get("created_at") or job.created_at
        job.completed_at = data.get("completed_at")
        job.referer = data.get("referer", "")
        job.source_title = data.get("source_title", "")
        job.source_url = data.get("source_url", "")
        job.retry_count = data.get("retry_count", 0)
        job.max_retries = data.get("max_retries", 3)
        raw_cap = data.get("capture_status")
        if isinstance(raw_cap, str) and raw_cap in ("done", "failed"):
            job.capture_status = raw_cap
        else:
            job.capture_status = ""
        raw_cap_err = data.get("capture_error")
        job.capture_error = raw_cap_err if isinstance(raw_cap_err, str) else ""
        return job


class DownloadManager:
    """다운로드 큐 및 작업 생명주기를 총괄하는 매니저."""

    def __init__(self, settings_getter, jobs_file: Optional[Path] = None):
        self.settings_getter = settings_getter
        if jobs_file is not None:
            self.jobs_file: Optional[Path] = jobs_file
            self._should_persist = True
        elif not ("unittest" in sys.modules or "pytest" in sys.modules):
            self.jobs_file = JOBS_FILE
            self._should_persist = True
        else:
            self.jobs_file = None
            self._should_persist = False
        self.jobs: Dict[str, DownloadJob] = {}
        self.queue = queue.Queue()
        self._lock = threading.RLock()
        self._listeners: List[queue.Queue] = []
        self._worker_threads = []
        self._stop_event = threading.Event()
        self._last_progress_save_time = 0.0
        self._completed_history: Dict[str, dict] = {}
        self._retry_timers: Dict[str, threading.Timer] = {}
        # GoFile 서버 정책 준수: 동시 다운로드 1개 직렬화 및 연속 요청 간 짧은 쿨다운
        self._gofile_transfer_lock = threading.Lock()
        self._gofile_last_finished_at = 0.0
        self._gofile_cooldown_sec = 2.0
        # TeraBox 보안 인증(캡차 460030) 유발 완화: 동시 분석/저장 1개 직렬화 및 요청 간격 조절
        self._terabox_resolve_lock = threading.Lock()
        self._terabox_last_resolved_at = 0.0
        self._terabox_cooldown_sec = 3.0

        # 1. 완료 히스토리 로드
        self._load_history()

        # 2. 이전 작업 목록 복원 및 미완료 작업 자동 이어받기 대기열 등록
        self._load_jobs()

        # 3. 워커 스레드 초기화
        self._start_workers()

        # 4. 프로세스 정상 종료 시 상태 자동 보존 등록
        try:
            atexit.register(self.stop)
        except Exception:
            pass

    def _cancel_retry_timer(self, job_id: str) -> None:
        """예약된 이어받기 재시도 타이머가 있으면 취소합니다. (호출자는 self._lock 보유 권장)"""
        timer = self._retry_timers.pop(job_id, None)
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass

    @staticmethod
    def _is_permanent_error(err_msg: str) -> bool:
        """재시도해도 성공할 수 없는 영구적인 오류인지 확인합니다."""
        return is_permanent_error(err_msg)

    @classmethod
    def _is_retryable_error(cls, exc: Any) -> bool:
        """다운로드 중단 시 자동 이어받기 재시도가 가능한 네트워크/서버 오류인지 확인합니다."""
        return is_retryable_error(exc)

    @classmethod
    def _is_proxy_fallback_eligible_error(cls, exc: Any) -> bool:
        """연결 장애 시 보조 프록시('on_failure') 재시도가 적합한 순수 네트워크/전송 장애인지 판별합니다."""
        return is_proxy_fallback_eligible_error(exc)

    @staticmethod
    def _is_gofile_job(job: DownloadJob, resolved: Optional[dict] = None) -> bool:
        svc = str(
            (resolved or {}).get("source_service") or job.service_name or ""
        ).strip().lower()
        if svc == "gofile":
            return True
        for candidate in (
            (resolved or {}).get("url"),
            job.resolved_url,
            job.original_url,
        ):
            if candidate and "gofile.io" in str(candidate).lower():
                return True
        return False

    @staticmethod
    def _is_terabox_job(job: DownloadJob, resolved: Optional[dict] = None) -> bool:
        svc = str(
            (resolved or {}).get("source_service") or job.service_name or ""
        ).strip().lower()
        if "terabox" in svc:
            return True
        tb_markers = (
            "terabox.com",
            "1024terabox.com",
            "teraboxapp.com",
            "teraboxlink.com",
            "1024tera.com",
            "freeterabox.com",
            "terabox.app",
            "4funbox.com",
            "mirrobox.com",
            "nephobox.com",
            "momerybox.com",
        )
        for candidate in (
            (resolved or {}).get("url"),
            job.resolved_url,
            job.original_url,
        ):
            if candidate:
                low = str(candidate).lower()
                if any(m in low for m in tb_markers):
                    return True
        return False

    def _load_history(self):
        """이전에 다운로드 완료된 URL 히스토리를 로드합니다."""
        is_testing = "unittest" in sys.modules or "pytest" in sys.modules
        if is_testing and HISTORY_FILE == CONFIG_DIR / "download_history.json":
            return
        with self._lock:
            if HISTORY_FILE.exists():
                try:
                    with open(HISTORY_FILE, encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        data = {key: value for key, value in data.items() if isinstance(value, dict)}
                        for v in data.values():
                            if isinstance(v, dict):
                                if "is_auto" not in v:
                                    v["is_auto"] = False
                                if "download_type" not in v:
                                    v["download_type"] = (
                                        "auto" if v["is_auto"] else "manual"
                                    )
                        self._completed_history = data
                        logger.info(
                            "완료된 다운로드 히스토리 %d건 로드 완료",
                            len(self._completed_history),
                        )
                except Exception as e:
                    logger.warning("다운로드 히스토리 로드 실패: %s", e)
                    self._completed_history = {}

    def _save_history(self):
        """다운로드 히스토리를 원자적으로 파일에 저장합니다."""
        is_testing = "unittest" in sys.modules or "pytest" in sys.modules
        if is_testing and HISTORY_FILE == CONFIG_DIR / "download_history.json":
            return
        with self._lock:
            temp_path = None
            try:
                # 최대 엔트리 수 제한
                if len(self._completed_history) > MAX_HISTORY_ENTRIES:
                    keys_to_keep = list(self._completed_history.keys())[
                        -MAX_HISTORY_ENTRIES:
                    ]
                    self._completed_history = {
                        k: self._completed_history[k] for k in keys_to_keep
                    }

                atomic_write_json(HISTORY_FILE, self._completed_history)
            except Exception as e:
                logger.warning("다운로드 히스토리 저장 실패: %s", e)

    def _load_jobs(self):
        """저장된 작업 목록(jobs.json)을 로드하고 미완료 작업은 이어받기 대기열로 복원합니다."""
        if not getattr(self, "_should_persist", True):
            return
        target_file = self.jobs_file or JOBS_FILE
        with self._lock:
            if not target_file or not target_file.exists():
                return

            try:
                with open(target_file, encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, list):
                    return

                resumed_count = 0
                for item in data:
                    if not isinstance(item, dict) or not item.get("id") or not item.get("original_url"):
                        continue
                    try:
                        job = DownloadJob.from_storage_dict(item)
                    except Exception as ex:
                        logger.warning(f"작업 데이터 복원 실패: {ex}")
                        continue

                    # 디스크에 .part 파일이 존재하는지 검사하여 실제 다운로드된 바이트 수 보정
                    part_path = self._find_part_path(job)
                    if part_path and os.path.exists(part_path):
                        actual_size = os.path.getsize(part_path)
                        job.downloaded_bytes = actual_size
                        if job.total_bytes and job.total_bytes > 0:
                            job.progress = min(
                                100.0, (actual_size / job.total_bytes) * 100.0
                            )

                    # 상태별 분기
                    if job.status in ("downloading", "resolving", "queued"):
                        # 이미 완료 히스토리에 기록되어 있는 작업이면 중복 다운로드 방지 -> completed로 보정
                        c_key = canonical_url_key(job.original_url)
                        if c_key and c_key in self._completed_history:
                            job.status = "completed"
                            job.speed_bps = 0.0
                            job.speed_str = "0 KB/s"
                            job.eta_seconds = None
                            job.eta_str = "완료"
                            job.task = None
                            job.thread = None
                            self.jobs[job.id] = job
                            logger.info(
                                f"서버 재시작 감지: 이미 완료된 작업 확인 (ID={job.id}, 파일명={job.filename or '미정'}) -> 대기열 복원 제외"
                            )
                            continue

                        # 서버 종료 시점에 진행 중이거나 대기 중이던 작업 -> 이어받기 자동 재개
                        job.status = "queued"
                        job.speed_bps = 0.0
                        job.speed_str = "0 KB/s"
                        job.eta_seconds = None
                        job.eta_str = "--:--"
                        job.task = None
                        job.thread = None
                        self.jobs[job.id] = job
                        self.queue.put(job.id)
                        resumed_count += 1
                        logger.info(
                            f"서버 재시작 감지: 미완료 작업 자동 이어받기 대기열 등록 (ID={job.id}, 파일명={job.filename or '미정'}, 기존 수신={format_bytes(job.downloaded_bytes)})"
                        )
                    else:
                        # completed, failed, cancelled, paused 상태 유지
                        job.speed_bps = 0.0
                        job.speed_str = "0 KB/s"
                        job.eta_seconds = None
                        job.eta_str = "--:--"
                        job.task = None
                        job.thread = None
                        self.jobs[job.id] = job

                        # completed 작업인 경우 완료 히스토리에도 동기화
                        if job.status == "completed":
                            c_key = canonical_url_key(job.original_url)
                            if c_key and c_key not in self._completed_history:
                                self._completed_history[c_key] = {
                                    "url": job.original_url,
                                    "canonical_key": c_key,
                                    "filename": job.filename,
                                    "file_path": job.file_path,
                                    "source_title": job.source_title,
                                    "source_url": job.source_url,
                                    "size": job.total_bytes or job.downloaded_bytes,
                                    "completed_at": job.completed_at
                                    or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                    "is_auto": job.is_auto,
                                    "download_type": job.download_type,
                                }

                logger.info(
                    f"이전 작업 목록 {len(self.jobs)}개 복원 완료 (다운로드 자동 재개: {resumed_count}개)"
                )
            except Exception as e:
                logger.error(f"이전 작업 목록 로드 실패: {e}", exc_info=True)

    def _save_jobs(self):
        """현재 작업 목록을 jobs.json 파일에 안전하게 저장합니다."""
        if not getattr(self, "_should_persist", True):
            return
        target_file = self.jobs_file or JOBS_FILE
        if not target_file:
            return
        with self._lock:
            if len(self.jobs) > MAX_JOBS_ENTRIES:
                active_keys = {
                    k
                    for k, j in self.jobs.items()
                    if j.status in ("downloading", "resolving", "queued", "paused")
                }
                droppable_keys = [
                    k for k in self.jobs.keys() if k not in active_keys
                ]
                num_to_drop = len(self.jobs) - MAX_JOBS_ENTRIES
                if num_to_drop > 0:
                    drop_set = set(droppable_keys[:num_to_drop])
                    self.jobs = {k: v for k, v in self.jobs.items() if k not in drop_set}

            jobs_data = []
            for job in self.jobs.values():
                try:
                    jobs_data.append(job.to_storage_dict())
                except Exception:
                    pass
            try:
                atomic_write_json(target_file, jobs_data)
            except Exception as e:
                logger.warning(f"작업 목록 저장 실패: {e}")

    def stop(self):
        """매니저 종료 시 모든 워커 중지 및 최종 상태 파일 저장."""
        self._stop_event.set()
        with self._lock:
            for timer in list(self._retry_timers.values()):
                try:
                    timer.cancel()
                except Exception:
                    pass
            self._retry_timers.clear()
            for job in self.jobs.values():
                if job.status in ("downloading", "resolving") and job.task:
                    try:
                        job.task.pause()
                    except Exception:
                        pass
            self._save_jobs()
            self._save_history()

    def _record_completed_history(self, job: DownloadJob):
        """완료된 작업을 히스토리에 기록합니다."""
        canonical_key = canonical_url_key(job.original_url)
        if not canonical_key:
            return
        with self._lock:
            self._completed_history[canonical_key] = {
                "url": job.original_url,
                "canonical_key": canonical_key,
                "filename": job.filename,
                "file_path": job.file_path,
                "source_title": job.source_title,
                "source_url": job.source_url,
                "size": job.total_bytes or job.downloaded_bytes,
                "completed_at": job.completed_at
                or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "is_auto": job.is_auto,
                "download_type": job.download_type,
            }
            self._save_history()

    def is_duplicate_url(self, url: str) -> tuple[bool, str, dict | None]:
        """
        주어진 URL이 이미 대기열/다운로드 중이거나 완료된 내역이 있는지 검사합니다.
        반환값: (is_duplicate: bool, reason: str, info: dict | None)
        """
        canonical_key = canonical_url_key(url)
        if not canonical_key:
            return False, "", None

        with self._lock:
            # 1. 현재 메모리 상의 작업 큐 검사
            for job in self.jobs.values():
                if canonical_url_key(job.original_url) == canonical_key:
                    if job.status in ("queued", "resolving", "downloading", "paused"):
                        return (
                            True,
                            "이미 다운로드 대기 또는 진행 중인 링크입니다.",
                            job.to_dict(),
                        )
                    elif job.status == "completed":
                        return True, "이미 다운로드가 완료된 링크입니다.", job.to_dict()

            # 2. 영구 보관된 완료 다운로드 히스토리 검사
            if canonical_key in self._completed_history:
                hist_info = self._completed_history[canonical_key]
                return True, "이전에 이미 다운로드가 완료된 링크입니다.", hist_info

        return False, "", None

    def _is_duplicate_in_group(
        self,
        group_id: str,
        url: str,
        filename: str = "",
        dest_dir: str = "",
        exclude_job_id: str = "",
    ) -> bool:
        """한건의 다운로드(동일 group_id) 내에서 이미 대기, 다운로드 중이거나 완료된 중복 링크/파일인지 확인합니다."""
        if not group_id:
            return False

        target_clean_url = clean_url(url) if url else ""
        target_canonical = canonical_url_key(url) if url else ""
        target_fn = sanitize_filename(filename).strip().lower() if filename else ""
        target_dir = os.path.abspath(dest_dir).lower() if dest_dir else ""

        with self._lock:
            for job in self.jobs.values():
                if job.id == exclude_job_id:
                    continue
                if job.options.get("group_id") != group_id:
                    continue
                if job.status in ("cancelled", "failed"):
                    continue

                # 1. URL 비교 (clean_url 또는 canonical_url_key)
                if target_clean_url or target_canonical:
                    job_urls = []
                    if job.original_url:
                        job_urls.append(job.original_url)
                    if job.resolved_url:
                        job_urls.append(job.resolved_url)

                    for u in job_urls:
                        if not u:
                            continue
                        if target_clean_url and clean_url(u) == target_clean_url:
                            return True
                        if target_canonical and canonical_url_key(u) == target_canonical:
                            return True

                # 2. 동일 대상 폴더 내 동일 파일명 비교
                if target_fn and target_dir and job.filename:
                    job_dir = os.path.abspath(job.download_dir).lower()
                    job_fn = sanitize_filename(job.filename).strip().lower()
                    if job_dir == target_dir and job_fn == target_fn:
                        return True

        return False

    def clear_history(self) -> int:
        """다운로드 완료 히스토리를 비웁니다."""
        with self._lock:
            count = len(self._completed_history)
            self._completed_history.clear()
            if HISTORY_FILE.exists():
                try:
                    os.remove(HISTORY_FILE)
                except OSError:
                    pass
            logger.info("다운로드 완료 히스토리 %d건 삭제됨", count)
            return count

    def get_history(self) -> list[dict]:
        """완료 히스토리 목록을 반환합니다."""
        with self._lock:
            return list(self._completed_history.values())

    def _start_workers(self):
        self.configure_workers(
            self.settings_getter().get("max_concurrent_downloads", 3)
        )

    def configure_workers(self, count):
        """Apply concurrency changes; running downloads finish before workers retire."""
        if type(count) is not int or not 1 <= count <= 32:
            raise ValueError("Worker count must be between 1 and 32")
        with self._lock:
            self._max_workers = count
            for index in range(len(self._worker_threads), count):
                worker = threading.Thread(
                    target=self._worker_loop,
                    args=(index,),
                    name=f"DownloaderWorker-{index}",
                    daemon=True,
                )
                self._worker_threads.append(worker)
                worker.start()

    def subscribe(self) -> queue.Queue:
        """SSE 클라이언트를 위한 이벤트 큐를 등록합니다."""
        q = queue.Queue(maxsize=100)
        with self._lock:
            self._listeners.append(q)
        return q

    def unsubscribe(self, q: queue.Queue):
        """SSE 클라이언트 연결 해제 시 큐를 제거합니다."""
        with self._lock:
            if q in self._listeners:
                self._listeners.remove(q)

    def _broadcast(self, event_type: str, data: dict | None = None):
        """모든 연결된 SSE 클라이언트에게 이벤트를 푸시합니다."""
        payload = {
            "type": event_type,
            "timestamp": time.time(),
            "data": data or {},
        }
        with self._lock:
            for q in list(self._listeners):
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass

    def add_url(
        self,
        url: str,
        filename: str = "",
        options: dict | None = None,
        subfolder: str = "",
        skip_duplicate: bool = False,
        register_duplicate_as_failed: bool = False,
        is_auto: bool = False,
    ) -> DownloadJob | None:
        """새로운 다운로드 링크를 큐에 추가합니다 (skip_duplicate=True 시 중복 검사)."""
        url = clean_url(url)
        if not url:
            raise ValueError("A valid download URL is required")

        settings = self.settings_getter()
        should_check_dup = is_auto or (
            skip_duplicate and bool(settings.get("check_duplicate_url", True))
        )

        download_dir = settings.get("download_dir")

        # 전역 설정(settings) 전체를 job.options에 박제하면 이후 설정 변경(프록시/쿠키/테라박스 모드)이
        # 재시도·대기 작업에 반영되지 않으므로, 작업별 명시 옵션만 보관하고 전역 설정은 실행 시점에 실시간 병합합니다.
        job_options = dict(options) if options else {}
        if is_auto:
            job_options["is_auto"] = True
        elif "is_auto" not in job_options:
            job_options["is_auto"] = False
        if subfolder:
            job_options["subfolder"] = subfolder

        job = DownloadJob(url=url, download_dir=download_dir, options=job_options)
        if "group_id" not in job.options or not job.options["group_id"]:
            job.options["group_id"] = job.id
        if filename:
            job.filename = filename
        with self._lock:
            if should_check_dup:
                is_dup, reason, _ = self.is_duplicate_url(url)
                if is_dup:
                    logger.info("중복 다운로드 링크 자동 제외: %s (%s)", url, reason)
                    if not register_duplicate_as_failed:
                        return None
                    job.status = "failed"
                    job.error_message = f"중복 다운로드 링크 자동 제외 ({reason})"
                    job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    job.speed_bps = 0.0
                    job.speed_str = "0 KB/s"
                    self.jobs[job.id] = job
                    self._save_jobs()
                    self._broadcast("job_added", job.to_dict())
                    self._broadcast("job_updated", job.to_dict())
                    self._broadcast("stats_updated", self.get_stats())
                    return job
            self.jobs[job.id] = job
            self.queue.put(job.id)
            self._save_jobs()
            self._broadcast("job_added", job.to_dict())

        logger.info(
            f"작업 추가됨: ID={job.id}, URL={url}, 파일명={filename}, 서브폴더={subfolder}"
        )
        return job

    def add_urls(
        self,
        urls: List,
        subfolder: str = "",
        force: bool = False,
        register_duplicate_as_failed: bool = False,
        is_auto: bool = False,
    ) -> List[DownloadJob]:
        """여러 URL을 일괄 추가합니다 (force=False 시 중복 링크는 자동 제외)."""
        check_dup = not force and (
            is_auto or bool(self.settings_getter().get("check_duplicate_url", True))
        )
        added = []
        source_group_ids: dict[str, str] = {}
        for item in urls:
            if isinstance(item, dict):
                u = item.get("url", "").strip()
                fn = item.get("name") or item.get("filename") or ""
                opt = dict(item.get("options") or {})
                if is_auto and "is_auto" not in opt:
                    opt["is_auto"] = True
                src_u = str(opt.get("source_url") or "").strip()
                if src_u and not opt.get("group_id") and src_u in source_group_ids:
                    opt["group_id"] = source_group_ids[src_u]
                sf = item.get("subfolder") or subfolder
                if u and not u.startswith("#"):
                    job = self.add_url(
                        u,
                        filename=fn,
                        options=opt,
                        subfolder=sf,
                        skip_duplicate=check_dup,
                        register_duplicate_as_failed=register_duplicate_as_failed,
                        is_auto=opt.get("is_auto", is_auto),
                    )
                    if job is not None:
                        if src_u and src_u not in source_group_ids:
                            source_group_ids[src_u] = str(
                                job.options.get("group_id") or job.id
                            )
                        added.append(job)
            elif isinstance(item, str):
                u_clean = item.strip()
                if u_clean and not u_clean.startswith("#"):
                    job = self.add_url(
                        u_clean,
                        subfolder=subfolder,
                        skip_duplicate=check_dup,
                        register_duplicate_as_failed=register_duplicate_as_failed,
                        is_auto=is_auto,
                    )
                    if job is not None:
                        added.append(job)
        return added

    def pause_job(self, job_id: str) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return False
            if job.status == "downloading" and job.task:
                job.task.pause()
                job.status = "paused"
                self._save_jobs()
                self._broadcast("job_updated", job.to_dict())
                return True
            elif job.status == "queued":
                self._cancel_retry_timer(job_id)
                job.status = "paused"
                job.error_message = ""
                self._save_jobs()
                self._broadcast("job_updated", job.to_dict())
                return True
        return False

    def resume_job(self, job_id: str) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if (
                not job
                or job.status != "paused"
                or job.task is not None
                or job.thread is not None
            ):
                return False
            self._cancel_retry_timer(job_id)
            if job.options.get("awaiting_size_approval"):
                job.options["size_limit_approved"] = True
                job.options["awaiting_size_approval"] = False
            job.status = "queued"
            job.error_message = ""
            self.queue.put(job.id)
            self._save_jobs()
            self._broadcast("job_updated", job.to_dict())
            return True

    def _cleanup_gdrive_temp_copy_async(self, copy_id: str | None) -> None:
        """Google Drive 공식 API로 생성된 임시 사본을 백그라운드에서 안전하게 삭제합니다."""
        if not copy_id:
            return
        cid = copy_id.strip()
        if not cid:
            return

        def _worker():
            try:
                from .gdrive_api import delete_temp_copy_with_settings

                delete_temp_copy_with_settings(cid, settings=self.settings_getter())
            except Exception as e:
                logger.warning("Google Drive 임시 사본 정리 실패 (%s): %s", cid, e)

        threading.Thread(target=_worker, daemon=True, name="GDriveTempCleanup").start()

    def cancel_job(self, job_id: str) -> bool:
        temp_copy_id = None
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job.status in ("completed", "cancelled"):
                return False
            self._cancel_retry_timer(job_id)
            if job.task:
                job.task.stop()
            job.status = "cancelled"
            job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            job.speed_bps = 0.0
            job.speed_str = "0 KB/s"
            temp_copy_id = job.options.pop("gdrive_temp_copy_id", None)
            self._save_jobs()
            self._broadcast("job_updated", job.to_dict())
        self._cleanup_gdrive_temp_copy_async(temp_copy_id)
        return True

    def _find_part_path(self, job: DownloadJob) -> Optional[str]:
        """작업의 임시 .part 파일 경로를 찾습니다."""
        if not job.download_dir or not os.path.isdir(job.download_dir):
            return None
        # 1. job.id 기반 part 파일 탐색 (폴더명에 [], () 등 특수문자가 포함되어도 안전하도록 os.listdir 사용)
        target_suffix = f".{job.id}.part"
        try:
            for fname in os.listdir(job.download_dir):
                if fname.endswith(target_suffix):
                    full_p = os.path.join(job.download_dir, fname)
                    if os.path.isfile(full_p):
                        return full_p
        except OSError:
            pass
        return None

    def _cleanup_part_file(self, job: DownloadJob):
        """사용자가 작업을 삭제하거나 목록을 비울 때 임시 .part 파일을 삭제합니다."""
        try:
            part_path = self._find_part_path(job)
            if part_path and os.path.exists(part_path):
                os.remove(part_path)
                logger.info("임시 .part 파일 정리 완료: %s", part_path)
            from .aria2_http_engine import Aria2HttpDownloadTask

            Aria2HttpDownloadTask.cleanup_partial(job.download_dir, job.id)
        except Exception as e:
            logger.warning("임시 .part 파일 정리 중 오류: %s", e)

    def retry_job(self, job_id: str, force_download: bool = False) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if (
                not job
                or job.status not in ("failed", "cancelled", "completed")
                or job.task is not None
                or job.thread is not None
            ):
                return False

            self._cancel_retry_timer(job_id)

            if force_download:
                job.options["allow_html"] = True
                logger.info(
                    "작업 %s 강제 다운로드(HTML/콘텐츠 차단 무시) 재시도 요청: %s",
                    job.id,
                    job.filename or job.original_url,
                )

            # 재시도 시 영구 완료 내역에서 제거하여 중복 차단 방지
            c_key = canonical_url_key(job.original_url)
            if c_key and c_key in self._completed_history:
                del self._completed_history[c_key]
                self._save_history()

            job.status = "queued"
            job.error_message = ""
            job.retry_count = 0
            job.completed_at = None
            job.speed_bps = 0.0
            job.speed_str = "0 KB/s"
            job.options = _strip_legacy_settings_snapshot(job.options)
            job.options.pop("_fallback_proxy_tried", None)
            job.options.pop("_gdrive_oauth_fallback_tried", None)
            if job.capture_status == "failed":
                job.options.pop("_page_captured", None)
                job.capture_status = ""
                job.capture_error = ""
            had_fb_proxy = bool(job.options.pop("_use_fallback_proxy", None))
            had_fb_proxy = bool(job.options.pop("_fallback_proxy_applied", None)) or had_fb_proxy
            if had_fb_proxy:
                job.options.pop("proxy", None)

            # .part 파일이 디스크에 남아있다면 크기를 확인하여 진행도 유지 (이어받기 준비)
            part_size = self._sync_job_progress_from_part(job, reset_if_missing=True)
            if part_size is not None:
                logger.info(
                    "작업 %s 재시도: 기존 .part 파일(%d bytes) 감지하여 이어받기 대기",
                    job.id,
                    part_size,
                )

            self.queue.put(job.id)
            self._save_jobs()
            self._broadcast("job_updated", job.to_dict())
            self._broadcast("stats_updated", self.get_stats())
            return True

    def remove_job(self, job_id: str) -> bool:
        temp_copy_id = None
        with self._lock:
            job = self.jobs.get(job_id)
            if not job:
                return False
            self._cancel_retry_timer(job_id)
            if job.task:
                job.task.stop()
            temp_copy_id = job.options.pop("gdrive_temp_copy_id", None)
            self._cleanup_part_file(job)
            del self.jobs[job_id]
            self._save_jobs()
            self._broadcast("job_removed", {"id": job_id})
        self._cleanup_gdrive_temp_copy_async(temp_copy_id)
        return True

    def clear_jobs(self, status_filter: str = "finished") -> int:
        """완료, 실패 또는 전체 작업들을 일괄 삭제합니다.

        status_filter:
          - 'completed': 완료된 작업만 일괄 삭제
          - 'failed': 실패 및 취소된 작업만 일괄 삭제
          - 'finished': 완료 및 실패/취소된 모든 작업 삭제
          - 'all': 전체 작업 일괄 삭제 (진행 중인 작업은 중지 후 삭제)
        """
        temp_copies_to_cleanup: List[str] = []
        with self._lock:
            to_delete = []
            for job_id, job in self.jobs.items():
                if status_filter == "completed":
                    if job.status == "completed":
                        to_delete.append(job_id)
                elif status_filter == "failed":
                    if job.status in ("failed", "cancelled"):
                        to_delete.append(job_id)
                elif status_filter == "finished":
                    if job.status in ("completed", "failed", "cancelled"):
                        to_delete.append(job_id)
                elif status_filter == "all":
                    to_delete.append(job_id)

            for jid in to_delete:
                self._cancel_retry_timer(jid)
                job = self.jobs.get(jid)
                if job:
                    if job.task:
                        job.task.stop()
                    cid = job.options.pop("gdrive_temp_copy_id", None)
                    if cid:
                        temp_copies_to_cleanup.append(cid)
                    self._cleanup_part_file(job)
                del self.jobs[jid]
                self._broadcast("job_removed", {"id": jid})

            if to_delete:
                self._save_jobs()
                self._broadcast("stats_updated", self.get_stats())
            deleted_count = len(to_delete)

        for cid in temp_copies_to_cleanup:
            self._cleanup_gdrive_temp_copy_async(cid)
        return deleted_count

    def get_job(self, job_id: str) -> Optional[dict]:
        with self._lock:
            job = self.jobs.get(job_id)
            return job.to_dict() if job else None

    def get_all_jobs(self) -> List[dict]:
        with self._lock:
            # 등록 역순(최신 등록이 위로) 반환
            return [j.to_dict() for j in reversed(list(self.jobs.values()))]

    def get_stats(self) -> dict:
        with self._lock:
            total_count = len(self.jobs)
            downloading_count = sum(
                1 for j in self.jobs.values() if j.status == "downloading"
            )
            completed_count = sum(
                1 for j in self.jobs.values() if j.status == "completed"
            )
            failed_count = sum(
                1 for j in self.jobs.values() if j.status in ("failed", "cancelled")
            )
            total_speed = sum(
                j.speed_bps for j in self.jobs.values() if j.status == "downloading"
            )
            total_downloaded = sum(j.downloaded_bytes for j in self.jobs.values())

            return {
                "total_count": total_count,
                "downloading_count": downloading_count,
                "completed_count": completed_count,
                "failed_count": failed_count,
                "total_speed_str": format_speed(total_speed),
                "total_speed_bps": total_speed,
                "total_downloaded_str": format_bytes(total_downloaded),
            }

    def _sync_job_progress_from_part(
        self, job: DownloadJob, reset_if_missing: bool = False
    ) -> Optional[int]:
        """디스크의 .part 파일 크기를 읽어 작업의 진행도를 동기화합니다."""
        part_path = self._find_part_path(job)
        if part_path and os.path.exists(part_path):
            try:
                part_size = os.path.getsize(part_path)
            except OSError:
                part_size = None
            if part_size is not None:
                job.downloaded_bytes = part_size
                if job.total_bytes and job.total_bytes > 0:
                    job.progress = min(100.0, (part_size / job.total_bytes) * 100.0)
                return part_size
        if reset_if_missing:
            job.downloaded_bytes = 0
            job.progress = 0.0
        return None

    def _make_progress_callback(self, job_id: str, job: DownloadJob):
        """작업별 진행률 업데이트 콜백 함수를 생성합니다."""

        def on_progress(
            downloaded_bytes,
            total_bytes,
            speed_bps,
            progress,
            eta_seconds,
            transfer_info=None,
        ):
            if job is None:
                return
            had_error = False
            with self._lock:
                if (
                    self._stop_event.is_set()
                    or self.jobs.get(job_id) is not job
                    or job.status != "downloading"
                ):
                    return
                if job.error_message:
                    job.error_message = ""
                    had_error = True
                job.downloaded_bytes = downloaded_bytes
                job.total_bytes = total_bytes
                job.speed_bps = speed_bps
                job.speed_str = format_speed(speed_bps)
                job.progress = progress
                job.eta_seconds = eta_seconds
                job.eta_str = format_eta(eta_seconds)
                if isinstance(transfer_info, dict):
                    job.transfer_info = transfer_info

                now = time.time()
                last_log = getattr(job, "_last_log_time", 0.0)
                if now - last_log >= 30.0:
                    job._last_log_time = now
                    logger.info(
                        "작업 %s 진행 중: %s (%s / %s, %.1f%%, %s, 남은시간: %s)",
                        job.id[:8],
                        job.filename,
                        format_bytes(downloaded_bytes),
                        format_bytes(total_bytes),
                        progress,
                        job.speed_str,
                        job.eta_str,
                    )
                checkpoint_time = time.monotonic()
                if checkpoint_time - self._last_progress_save_time >= 15.0:
                    self._last_progress_save_time = checkpoint_time
                    self._save_jobs()

            if had_error:
                self._broadcast("job_updated", job.to_dict())

            self._broadcast(
                "job_progress",
                {
                    "id": job.id,
                    "error_message": "",
                    "downloaded_bytes": downloaded_bytes,
                    "total_bytes": total_bytes,
                    "downloaded_str": format_bytes(downloaded_bytes),
                    "total_str": format_bytes(total_bytes),
                    "speed_bps": speed_bps,
                    "speed_str": job.speed_str,
                    "progress": round(progress, 1),
                    "eta_str": job.eta_str,
                    "transfer_info": job.transfer_info,
                },
            )

        return on_progress

    def _make_status_callback(self, job_id: str, job: DownloadJob):
        """작업별 상태 메시지 업데이트 콜백 함수를 생성합니다."""

        def on_status(msg: str):
            if job is None:
                return
            with self._lock:
                if self.jobs.get(job_id) is not job or job.status != "downloading":
                    return
                job.error_message = msg
            self._broadcast(
                "job_progress",
                {
                    "id": job.id,
                    "error_message": msg,
                    "downloaded_bytes": job.downloaded_bytes,
                    "total_bytes": job.total_bytes,
                    "downloaded_str": format_bytes(job.downloaded_bytes),
                    "total_str": format_bytes(job.total_bytes),
                    "speed_bps": 0.0,
                    "speed_str": "0 KB/s",
                    "progress": round(job.progress, 1),
                    "eta_str": job.eta_str,
                },
            )

        return on_status

    @staticmethod
    def _derive_subfolder_from_filename(filename: str) -> str:
        """파일명에서 분할압축·일반 확장자를 제거해 안정적인 자동 서브폴더명을 추출합니다."""
        raw = fix_mojibake(filename or "").strip()
        if not raw:
            return ""
        base = os.path.basename(raw.replace("\\", "/")).strip()
        if not base:
            return ""
        # 분할 압축(.part01.rar, .7z.001, .zip.001, .tar.gz, .r00, .z01 등) 및 일반 확장자 제거
        stem = re.sub(
            r"(?i)(?:\.part\d+\.(?:rar|zip|7z)|(?:\.tar)?\.(?:gz|bz2|xz|zst)|\.(?:7z|zip|rar)\.\d{3,}|\.(?:r|z)\d{2,}|\.[a-z0-9]{1,8})$",
            "",
            base,
        ).strip(" ._-")
        if not stem or len(stem) < 2:
            return ""
        low = stem.lower()
        if low in {
            "download", "file", "index", "unknown", "attachment", "untitled",
            "bin", "tmp", "temp", "data", "archive", "output",
        } or re.fullmatch(r"(?:download|file|mega|gdrive|gofile|pixeldrain|terabox)_[0-9a-f_-]{4,}", low):
            return ""
        return sanitize_folder_name(stem)

    @staticmethod
    def _join_safe_rel_dir(base_dir: str, rel_dir: str) -> str:
        """상대 하위 폴더 경로(rel_dir)의 각 세그먼트를 정제해 base_dir 하위 경로를 안전하게 조합합니다."""
        if not rel_dir:
            return base_dir
        raw_parts = re.split(r"[\\/]+", rel_dir.strip())
        safe_parts: list[str] = []
        for part in raw_parts:
            seg = part.strip()
            if not seg or seg in (".", ".."):
                continue
            cleaned = sanitize_folder_name(seg)
            if cleaned and cleaned not in (".", ".."):
                safe_parts.append(cleaned)
        if not safe_parts:
            return base_dir
        joined = os.path.join(base_dir, *safe_parts)
        try:
            abs_base = os.path.abspath(base_dir)
            abs_joined = os.path.abspath(joined)
            if os.path.commonpath([abs_base, abs_joined]) != abs_base:
                return base_dir
        except ValueError:
            return base_dir
        return joined

    def _apply_subfolder_and_capture(
        self, job: DownloadJob, resolved: dict, settings: dict
    ) -> None:
        """서브폴더 규칙을 적용하고 필요 시 출처 페이지 스크린샷 캡처를 시작합니다."""
        target_subfolder = ""
        if not job.options.get("subfolder_applied"):
            user_subfolder = job.options.get("subfolder", "").strip()
            auto_subfolder = settings.get("auto_subfolder", True)
            rule = settings.get("subfolder_rule", "package_or_title")

            if user_subfolder:
                raw_parts = [
                    p.strip()
                    for p in user_subfolder.replace("\\", "/").split("/")
                    if p.strip() and p.strip() not in (".", "..")
                ]
                safe_parts = [
                    sanitize_folder_name(p)
                    for p in raw_parts
                    if sanitize_folder_name(p)
                ]
                target_subfolder = os.path.join(*safe_parts) if safe_parts else ""
            elif auto_subfolder and rule == "package_or_title":
                raw_title = (
                    resolved.get("subfolder")
                    or resolved.get("article_title")
                    or ""
                ).strip()
                if not raw_title:
                    src_title = (job.source_title or "").strip()
                    if src_title and not src_title.lower().startswith(("http://", "https://", "magnet:")):
                        raw_title = src_title
                if raw_title:
                    target_subfolder = sanitize_folder_name(raw_title)
                elif str(resolved.get("source_service") or "").lower() != "torrent":
                    target_subfolder = self._derive_subfolder_from_filename(
                        resolved.get("filename") or job.filename or ""
                    )
            elif auto_subfolder and rule == "date":
                target_subfolder = datetime.now().strftime("%Y-%m-%d")
            elif auto_subfolder and rule == "service":
                target_subfolder = sanitize_folder_name(
                    str(resolved.get("source_service") or "Direct")
                )

            if target_subfolder:
                job.download_dir = os.path.join(job.download_dir, target_subfolder)
                job.options["subfolder_applied"] = True
                os.makedirs(job.download_dir, exist_ok=True)
                logger.info(f"작업 {job.id} 저장 서브폴더 적용: {job.download_dir}")

        should_capture = (
            bool(job.options.get("capture_page"))
            if "capture_page" in (job.options or {})
            else bool(settings.get("capture_source_page", False))
        )
        if should_capture and not job.options.get("_page_captured"):
            job.options["_page_captured"] = True
            resolved_dl_url = str(resolved.get("url") or "").strip()
            resolved_referer = str(
                (resolved.get("headers") or {}).get("Referer")
                or (resolved.get("headers") or {}).get("referer")
                or ""
            ).strip()
            capture_target_url = str(
                job.source_url
                or resolved.get("source_page_url")
                or (job.options or {}).get("referer")
                or resolved_referer
                or job.original_url
                or ""
            ).strip()
            capture_title = fix_mojibake(
                str(
                    job.source_title
                    or resolved.get("article_title")
                    or resolved.get("subfolder")
                    or target_subfolder
                    or os.path.splitext(
                        resolved.get("filename") or job.filename or "page"
                    )[0]
                ).strip()
            )
            if capture_target_url.lower().startswith(("http://", "https://")):
                from .browser_solver import (
                    capture_full_page_screenshot,
                    is_direct_download_url,
                )

                explicit_page_urls = {
                    str(resolved.get("source_page_url") or "").strip(),
                    (job.source_url or "").strip(),
                }
                is_raw_download_target = (
                    bool(resolved_dl_url)
                    and capture_target_url == resolved_dl_url
                    and capture_target_url not in explicit_page_urls
                ) or is_direct_download_url(capture_target_url)

                if is_raw_download_target:
                    logger.info(
                        "직접 파일 다운로드 URL(%s)은 원본 페이지 캡처를 생략합니다.",
                        capture_target_url,
                    )
                else:
                    dest_dir_for_capture = job.download_dir
                    with self._lock:
                        job.capture_status = "capturing"
                        job.capture_error = ""
                    self._broadcast("job_updated", job.to_dict())

                    def _run_capture_worker(
                        url: str,
                        dest_dir: str,
                        title: str,
                        _job=job,
                    ) -> None:
                        cap_ok = False
                        cap_err = ""
                        try:
                            out_path = capture_full_page_screenshot(url, dest_dir, title)
                            cap_ok = bool(out_path)
                            if not cap_ok:
                                cap_err = "원본 페이지 캡처 실패 또는 생략됨"
                        except Exception as e:
                            cap_err = str(e)
                        with self._lock:
                            _job.capture_status = "done" if cap_ok else "failed"
                            _job.capture_error = "" if cap_ok else cap_err
                            self._save_jobs()
                        self._broadcast("job_updated", _job.to_dict())

                    threading.Thread(
                        target=_run_capture_worker,
                        args=(capture_target_url, dest_dir_for_capture, capture_title),
                        name=f"PageCapture-{job.id[:8]}",
                        daemon=True,
                    ).start()

        should_save_url_link = (
            bool(job.options.get("save_url_link"))
            if "save_url_link" in (job.options or {})
            else bool(settings.get("save_source_url_link", False))
        )
        if should_save_url_link and not job.options.get("_url_link_saved"):
            job.options["_url_link_saved"] = True
            resolved_referer = str(
                (resolved.get("headers") or {}).get("Referer")
                or (resolved.get("headers") or {}).get("referer")
                or ""
            ).strip()
            src_page = str(
                job.source_url
                or resolved.get("source_page_url")
                or (job.options or {}).get("referer")
                or resolved_referer
                or ""
            ).strip()
            dl_link = str(job.original_url or resolved.get("url") or "").strip()
            shortcut_url = (
                src_page
                if src_page.lower().startswith(("http://", "https://"))
                else dl_link
            )
            shortcut_title = fix_mojibake(
                str(
                    job.source_title
                    or resolved.get("article_title")
                    or resolved.get("subfolder")
                    or target_subfolder
                    or os.path.splitext(
                        resolved.get("filename") or job.filename or "download"
                    )[0]
                ).strip()
            )
            if shortcut_url.lower().startswith(("http://", "https://", "magnet:")):
                save_url_shortcut_file(
                    shortcut_url,
                    job.download_dir,
                    title_hint=shortcut_title,
                    download_url=dl_link,
                    source_page_url=src_page,
                    filename=str(resolved.get("filename") or job.filename or "").strip(),
                    service_name=str(
                        resolved.get("source_service") or job.service_name or ""
                    ).strip(),
                )

    def _enqueue_extra_items(
        self, job_id: str, job: DownloadJob, resolved: dict
    ) -> None:
        """해석 결과에 포함된 다중 첨부파일(`files`) 및 후속 작업(`extra_jobs`)을 큐에 등록합니다."""
        group_id = job.options.get("group_id") or job.id
        job.options["group_id"] = group_id
        base_group_dir = str(job.options.get("group_base_dir") or job.download_dir)

        extra_files = resolved.get("files", [])
        if len(extra_files) > 1:
            logger.info(
                f"다중 첨부파일 감지: 추가 {len(extra_files) - 1}개 파일을 큐에 자동 등록합니다 (폴더: {base_group_dir})."
            )
            for extra in extra_files[1:]:
                extra_url = extra.get("url", "")
                extra_name = extra.get("name", "")
                extra_rel_dir = str(extra.get("rel_dir") or "").strip()
                extra_dir = (
                    self._join_safe_rel_dir(base_group_dir, extra_rel_dir)
                    if extra_rel_dir
                    else base_group_dir
                )
                if self._is_duplicate_in_group(
                    group_id,
                    extra_url,
                    filename=extra_name,
                    dest_dir=extra_dir,
                ):
                    logger.info(
                        "한건의 다운로드 내 중복 파일 자동 제외: %s (%s)",
                        extra_name,
                        extra_url,
                    )
                    continue

                if extra_dir != base_group_dir:
                    os.makedirs(extra_dir, exist_ok=True)

                extra_opts = dict(job.options)
                extra_opts.pop("group_base_dir", None)
                for key in (
                    "headers",
                    "cookies",
                    "referer",
                    "allow_parallel",
                    "max_connections",
                ):
                    if key in resolved:
                        extra_opts[key] = resolved[key]
                extra_opts["subfolder_applied"] = True
                extra_opts["rel_dir_applied"] = True
                extra_opts["group_id"] = group_id
                for key in ("referer", "headers", "cookies"):
                    if key in extra:
                        extra_opts[key] = extra[key]
                new_job = DownloadJob(
                    url=extra["url"],
                    download_dir=extra_dir,
                    options=extra_opts,
                )
                new_job.filename = extra_name
                new_job.resolved_url = extra["url"]
                new_job.service_name = resolved.get("source_service", "Direct")
                new_job.options["_pre_resolved"] = {
                    "url": extra["url"],
                    "filename": extra_name,
                    "file_size": extra.get("size"),
                    "headers": extra_opts.get("headers"),
                    "cookies": extra_opts.get("cookies"),
                    "referer": extra_opts.get("referer"),
                    "source_service": resolved.get("source_service", "Direct"),
                }

                with self._lock:
                    if (
                        self.jobs.get(job_id) is not job
                        or job.status != "downloading"
                    ):
                        break
                    self.jobs[new_job.id] = new_job
                    self._broadcast("job_added", new_job.to_dict())
                    self.queue.put(new_job.id)

        for extra in resolved.get("extra_jobs", []):
            extra_url = extra.get("url", "")
            extra_name = extra.get("filename", "")
            if is_ignored_url(extra_url):
                logger.info(
                    "무시 목록에 등록된 후속 작업 자동 제외: %s (%s)",
                    extra_name,
                    extra_url,
                )
                continue
            if self._is_duplicate_in_group(
                group_id,
                extra_url,
                filename=extra_name,
                dest_dir=base_group_dir,
            ):
                logger.info(
                    "한건의 다운로드 내 중복 후속 작업 자동 제외: %s (%s)",
                    extra_name,
                    extra_url,
                )
                continue

            with self._lock:
                if self.jobs.get(job_id) is not job or job.status != "downloading":
                    break
                extra_opts = dict(job.options)
                # 부모 작업에 종속된 전송 전용 키가 다른 호스트 후속 작업으로 누수되지 않도록 정리
                for transient_key in (
                    "gdrive_temp_copy_id",
                    "mega_file_id",
                    "mega_key_a32",
                    "mega_file_size",
                    "mega_folder_id",
                    "proton_url",
                    "proton_token",
                    "node_handle",
                    "node_key",
                    "method",
                    "post_data",
                    "page_html",
                    "_pre_resolved",
                    "group_base_dir",
                    "rel_dir_applied",
                    "_fallback_proxy_tried",
                    "_gdrive_oauth_fallback_tried",
                ):
                    extra_opts.pop(transient_key, None)
                had_parent_fb = bool(extra_opts.pop("_use_fallback_proxy", None))
                had_parent_fb = (
                    bool(extra_opts.pop("_fallback_proxy_applied", None))
                    or had_parent_fb
                )
                if had_parent_fb:
                    extra_opts.pop("proxy", None)
                parent_host = (
                    urllib.parse.urlparse(job.resolved_url or job.original_url).hostname
                    or ""
                ).lower()
                child_host = (urllib.parse.urlparse(extra_url).hostname or "").lower()
                if parent_host and child_host and parent_host != child_host:
                    extra_opts.pop("cookies", None)
                    extra_opts.pop("cookie", None)
                    extra_opts.pop("headers", None)
                extra_opts.update(extra.get("options", {}))
                extra_opts.pop("page_html", None)
                extra_opts["subfolder"] = job.options.get("subfolder", "")
                extra_opts["subfolder_applied"] = True
                extra_opts["group_id"] = group_id
                new_job = DownloadJob(extra_url, base_group_dir, extra_opts)
                new_job.filename = extra_name
                self.jobs[new_job.id] = new_job
                self._broadcast("job_added", new_job.to_dict())
                self.queue.put(new_job.id)

    def _build_download_task(
        self, job: DownloadJob, resolved: dict, settings: dict, on_progress, on_status
    ):
        """작업 유형 및 정책에 맞는 다운로드 태스크 인스턴스를 생성합니다."""
        if resolved.get("task_factory"):
            return resolved["task_factory"](job, job.download_dir, on_progress), None, False

        from .addons import addon_registry

        addon = addon_registry.find_task_addon(job)
        if addon:
            return addon.restore_task(job, on_progress, settings), None, False

        policy = HttpTransferPolicy.from_job(job, resolved, settings)
        if policy.use_aria2:
            from .aria2_http_engine import Aria2HttpDownloadTask

            task = Aria2HttpDownloadTask(
                **policy.request_kwargs,
                split=policy.split,
                progress_callback=on_progress,
                status_callback=on_status,
            )
            return task, policy, True

        task = DownloadTask(
            **policy.standard_kwargs,
            progress_callback=on_progress,
            status_callback=on_status,
        )
        return task, policy, False

    def _try_webpage_fallback(
        self, job_id: str, job: DownloadJob, resolve_opts: dict
    ) -> bool:
        """직링크가 웹페이지(HTML)로 판명된 경우 WebPageResolver로 재해석하여 재큐잉합니다."""
        try:
            from .resolvers.webpage import WebPageResolver

            wp_resolved = WebPageResolver().resolve(
                job.original_url, options=resolve_opts
            )
            if not (wp_resolved and wp_resolved.get("url")):
                return False
            logger.info(
                "웹페이지(%s)에서 다운로드 링크 자동 검출 성공 -> 작업 재큐잉",
                job.original_url,
            )
            with self._lock:
                if self.jobs.get(job_id) is not job or job.status != "downloading":
                    job.task = None
                    job.thread = None
                    return True
                job.options["_webpage_fallback_tried"] = True
                job.options["_pre_resolved"] = wp_resolved
                job.status = "queued"
                job.task = None
                job.thread = None
                self._save_jobs()
                self._broadcast("job_updated", job.to_dict())
                self.queue.put(job.id)
            return True
        except Exception as wp_err:
            logger.warning("웹페이지 내 다운로드 링크 검출 실패: %s", wp_err)
            return False

    @staticmethod
    def _is_gdrive_quota_error(err_obj: Any) -> bool:
        """오류가 Google Drive 일일 다운로드 할당량 초과인지 판별합니다."""
        msg = str(err_obj or "")
        low = msg.lower()
        return any(
            marker in low or marker in msg
            for marker in (
                "google drive 일일 다운로드 할당량",
                "too many users",
                "quota exceeded",
                "최근에 너무 많은 사용자",
            )
        )

    def _try_gdrive_oauth_quota_fallback(
        self,
        job_id: str,
        job: DownloadJob,
        resolved: dict,
        resolve_opts: dict,
        settings: dict,
        on_progress,
        on_status,
    ) -> dict | None:
        """전송 단계에서 Google Drive 할당량 초과가 감지된 경우 OAuth 2.0 임시 사본 다운로드로 자동 전환합니다."""
        if job.options.get("_gdrive_oauth_fallback_tried") or job.options.get(
            "gdrive_temp_copy_id"
        ):
            return None

        from .resolvers.gdrive import (
            GoogleDriveResolver,
            extract_gdrive_id,
            extract_gdrive_resourcekey,
        )

        candidate_urls = [
            job.resolved_url,
            resolved.get("url"),
            resolved.get("referer"),
            job.original_url,
            job.options.get("referer"),
        ]
        file_id = ""
        resource_key = ""
        for u in candidate_urls:
            if not u or not isinstance(u, str):
                continue
            if not file_id:
                file_id = extract_gdrive_id(u)
            if not resource_key:
                resource_key = extract_gdrive_resourcekey(u)
            if file_id and resource_key:
                break

        if not file_id:
            return None

        job.options["_gdrive_oauth_fallback_tried"] = True
        on_status("Google Drive 할당량 초과 감지 -> 공식 API 임시 사본 생성 중...")
        api_res = GoogleDriveResolver()._try_resolve_via_official_api(
            file_id,
            resource_key=resource_key,
            filename=job.filename,
            options=resolve_opts,
            force_copy=True,
        )
        if not api_res:
            return None

        new_copy_id = api_res.get("gdrive_temp_copy_id")
        with self._lock:
            if (
                self._stop_event.is_set()
                or self.jobs.get(job_id) is not job
                or job.status != "downloading"
            ):
                job.task = None
                job.thread = None
                self._cleanup_gdrive_temp_copy_async(new_copy_id)
                return {"_aborted": True}
            job.resolved_url = api_res["url"]
            job.service_name = api_res.get("source_service", "Google Drive (API 사본)")
            if api_res.get("filename"):
                job.filename = api_res["filename"]
            if new_copy_id:
                job.options["gdrive_temp_copy_id"] = new_copy_id
            for key in ("headers", "cookies", "referer"):
                if key in api_res:
                    job.options[key] = api_res[key]
            self._broadcast("job_updated", job.to_dict())

        api_policy = HttpTransferPolicy.from_job(job, api_res, settings)
        api_task = DownloadTask(
            **api_policy.standard_kwargs,
            progress_callback=on_progress,
            status_callback=on_status,
        )
        with self._lock:
            if (
                self._stop_event.is_set()
                or self.jobs.get(job_id) is not job
                or job.status != "downloading"
            ):
                job.task = None
                job.thread = None
                aborted_cid = job.options.pop("gdrive_temp_copy_id", None)
                self._cleanup_gdrive_temp_copy_async(aborted_cid)
                return {"_aborted": True}
            job.task = api_task
            self._save_jobs()

        on_status("Google Drive 공식 API 임시 사본으로 다운로드 전환 중...")
        api_result = api_task.run()
        if not isinstance(api_result, dict):
            raise ValueError("Download task returned an invalid result")
        return api_result

    def _schedule_job_retry(self, job: DownloadJob, err_msg: str) -> None:
        """재시도 가능한 오류 발생 시 지연 타이머를 등록해 작업을 재큐잉합니다."""
        job.retry_count += 1
        err_lower = (err_msg or "").lower()
        is_rate_limit = (
            "429" in err_lower
            or "too many requests" in err_lower
            or "rate limit" in err_lower
        )
        if is_rate_limit:
            delay_sec = min(30 * job.retry_count, 180)
            job.error_message = (
                f"서버 요청 한도 초과(429): {delay_sec}초 대기 후 재시도 ({job.retry_count}/{job.max_retries})"
            )
        else:
            delay_sec = min(3 * job.retry_count, 15)
            job.error_message = (
                f"다운로드 중단: {delay_sec}초 후 이어받기 재시도 ({job.retry_count}/{job.max_retries})"
            )
        job.status = "queued"
        job.speed_bps = 0.0
        job.speed_str = "0 KB/s"
        # 이전 만료되었을 수 있는 직링크 정보 정리하여 리졸버 재호출 유도
        job.resolved_url = ""
        job.options.pop("_pre_resolved", None)
        self._sync_job_progress_from_part(job)

        logger.warning(
            "작업 %s 다운로드 중단 (%s). %d초 후 이어받기 재시도 (%d/%d)...",
            job.id,
            err_msg,
            delay_sec,
            job.retry_count,
            job.max_retries,
        )

        job.task = None
        job.thread = None
        self._save_jobs()
        self._broadcast("job_updated", job.to_dict())

        def _requeue_timer(j_id: str):
            with self._lock:
                self._retry_timers.pop(j_id, None)
                j = self.jobs.get(j_id)
                if not j or j.status != "queued" or self._stop_event.is_set():
                    return
                logger.info(
                    "작업 %s 이어받기 재시도 큐 진입 (시도 %d/%d)",
                    j.id,
                    j.retry_count,
                    j.max_retries,
                )
                self.queue.put(j.id)
                self._broadcast("job_updated", j.to_dict())

        self._cancel_retry_timer(job.id)
        timer = threading.Timer(float(delay_sec), _requeue_timer, args=[job.id])
        timer.daemon = True
        self._retry_timers[job.id] = timer
        timer.start()

    def _finalize_job_result(
        self, job_id: str, job: DownloadJob, result: dict, task_exc
    ) -> bool:
        """다운로드 실행 결과를 작업 상태에 반영합니다. 재시도가 예약된 경우 True를 반환합니다."""
        temp_copy_to_cleanup = None
        with self._lock:
            if self.jobs.get(job_id) is not job or job.status == "cancelled":
                temp_copy_to_cleanup = job.options.pop("gdrive_temp_copy_id", None)
                job.task = None
                job.thread = None
                cancelled_exit = True
            else:
                cancelled_exit = False
                if job.task and getattr(job.task, "filename", ""):
                    job.filename = job.task.filename
                final_status = result.get("status")
                # A late transfer error must not undo an explicit pause.
                if job.status == "paused" and final_status != "completed":
                    final_status = "paused"
                if final_status == "completed":
                    job.status = "completed"
                    job.filename = str(result.get("filename") or job.filename)
                    job.file_path = str(result.get("file_path") or "")
                    job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    job.speed_bps = 0.0
                    job.speed_str = "0 KB/s"
                    job.eta_str = "완료"
                    self._record_completed_history(job)
                    temp_copy_to_cleanup = job.options.pop("gdrive_temp_copy_id", None)
                elif final_status == "paused":
                    job.status = "paused"
                    job.speed_bps = 0.0
                    job.speed_str = "0 KB/s"
                elif final_status == "cancelled":
                    job.status = "cancelled"
                    job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    job.speed_bps = 0.0
                    job.speed_str = "0 KB/s"
                    temp_copy_to_cleanup = job.options.pop("gdrive_temp_copy_id", None)
                else:
                    err_msg = str(result.get("error") or "다운로드 실패")
                    is_retryable = self._is_retryable_error(
                        task_exc if task_exc is not None else err_msg
                    )
                    can_retry = (
                        is_retryable
                        and job.status not in ("cancelled", "paused")
                        and job.retry_count < job.max_retries
                        and not self._stop_event.is_set()
                    )
                    if can_retry:
                        self._schedule_job_retry(job, err_msg)
                        return True
                    job.status = "failed"
                    job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    job.error_message = err_msg
                    job.speed_bps = 0.0
                    job.speed_str = "0 KB/s"
                    temp_copy_to_cleanup = job.options.pop("gdrive_temp_copy_id", None)
                    if (
                        "downloaded_bytes" in result
                        and result["downloaded_bytes"] is not None
                    ):
                        job.downloaded_bytes = int(result["downloaded_bytes"])
                    if "total_bytes" in result and result["total_bytes"] is not None:
                        job.total_bytes = int(result["total_bytes"])
                    if job.total_bytes and job.total_bytes > 0:
                        job.progress = min(
                            100.0, (job.downloaded_bytes / job.total_bytes) * 100.0
                        )

                job.task = None
                job.thread = None
                self._save_jobs()
                self._broadcast("job_updated", job.to_dict())
        self._cleanup_gdrive_temp_copy_async(temp_copy_to_cleanup)
        return False

    def _worker_loop(self, worker_index=0):
        """백그라운드에서 큐를 감시하며 작업을 수행하는 워커 루프."""
        while not self._stop_event.is_set():
            if worker_index >= self._max_workers:
                self._stop_event.wait(0.5)
                continue
            try:
                job_id = self.queue.get(timeout=1.0)
            except queue.Empty:
                continue

            with self._lock:
                job = self.jobs.get(job_id)
                if not job or job.status != "queued":
                    self.queue.task_done()
                    continue
                job.thread = threading.current_thread()
                job.status = "resolving"
                job.error_message = ""
                self._save_jobs()
                self._broadcast("job_updated", job.to_dict())

            # 1. 링크 해석 (Resolving)
            try:
                settings = self.settings_getter()
                resolve_opts = dict(settings)
                if job.options:
                    resolve_opts.update(job.options)
                if job.filename:
                    resolve_opts["filename"] = job.filename

                pre_resolved = (
                    job.options.pop("_pre_resolved", None) if job.options else None
                )
                is_terabox_resolve = not pre_resolved and self._is_terabox_job(job)
                terabox_lock_acquired = False
                if is_terabox_resolve:
                    resolve_status_cb = self._make_status_callback(job_id, job)
                    if not self._terabox_resolve_lock.acquire(blocking=False):
                        resolve_status_cb("TeraBox 순차 분석 대기 중 (동시 1개 정책)...")
                        while not self._stop_event.is_set():
                            with self._lock:
                                if (
                                    self.jobs.get(job_id) is not job
                                    or job.status != "resolving"
                                ):
                                    break
                            if self._terabox_resolve_lock.acquire(timeout=0.3):
                                terabox_lock_acquired = True
                                break
                    else:
                        terabox_lock_acquired = True

                    if not terabox_lock_acquired:
                        job.thread = None
                        self.queue.task_done()
                        continue

                    elapsed_tb = time.time() - self._terabox_last_resolved_at
                    tb_wait = self._terabox_cooldown_sec - elapsed_tb
                    if self._terabox_last_resolved_at > 0 and tb_wait > 0:
                        resolve_status_cb(
                            f"TeraBox 요청 간격 조절 중 ({tb_wait:.1f}초 대기)..."
                        )
                        tb_deadline = time.time() + tb_wait
                        while (
                            time.time() < tb_deadline
                            and not self._stop_event.is_set()
                        ):
                            with self._lock:
                                if (
                                    self.jobs.get(job_id) is not job
                                    or job.status != "resolving"
                                ):
                                    break
                            time.sleep(0.1)

                try:
                    try:
                        resolved = pre_resolved or default_dispatcher.resolve(
                            job.original_url, options=resolve_opts
                        )
                    except Exception as resolve_err:
                        from config import (
                            get_fallback_proxy,
                            mask_proxy_url,
                            temporary_outbound_proxy,
                        )

                        fb_proxy = get_fallback_proxy(settings)
                        if (
                            not pre_resolved
                            and fb_proxy
                            and self._is_proxy_fallback_eligible_error(resolve_err)
                        ):
                            logger.warning(
                                "작업 %s 직접 링크 분석 연결 장애(%s) -> 보조 프록시(%s)로 재시도합니다.",
                                job_id,
                                resolve_err,
                                mask_proxy_url(fb_proxy),
                            )
                            fb_opts = dict(resolve_opts)
                            fb_opts["outbound_proxy"] = fb_proxy
                            fb_opts["outbound_proxy_enabled"] = True
                            fb_opts["_use_fallback_proxy"] = True
                            with temporary_outbound_proxy(fb_proxy):
                                resolved = default_dispatcher.resolve(
                                    job.original_url, options=fb_opts
                                )
                            job.options["_use_fallback_proxy"] = True
                            job.options["_fallback_proxy_applied"] = True
                            job.options["proxy"] = fb_proxy
                        else:
                            raise
                finally:
                    if terabox_lock_acquired:
                        self._terabox_last_resolved_at = time.time()
                        self._terabox_resolve_lock.release()
                with self._lock:
                    if (
                        self._stop_event.is_set()
                        or self.jobs.get(job_id) is not job
                        or job.status != "resolving"
                    ):
                        job.thread = None
                        self.queue.task_done()
                        aborted_after_resolve = True
                    else:
                        aborted_after_resolve = False
                if aborted_after_resolve:
                    self._cleanup_gdrive_temp_copy_async(
                        resolved.get("gdrive_temp_copy_id")
                    )
                    continue

                # 클라우드 저장 작업인 경우 (예: 테라박스 내 계정에 담기) 로컬 다운로드 스킵 후 즉시 완료 처리
                if resolved.get("is_cloud_transfer"):
                    with self._lock:
                        if (
                            self.jobs.get(job_id) is not job
                            or job.status != "resolving"
                        ):
                            job.thread = None
                            self.queue.task_done()
                            continue
                        job.service_name = resolved.get(
                            "source_service", "TeraBox (클라우드 저장)"
                        )
                        job.status = "completed"
                        job.filename = resolved.get("filename", job.filename)
                        job.file_path = resolved.get(
                            "cloud_path", "내 테라박스 클라우드"
                        )
                        size_b = resolved.get("size", 0)
                        job.downloaded_bytes = size_b
                        job.total_bytes = size_b
                        job.progress = 100.0
                        job.speed_bps = 0.0
                        job.speed_str = "완료"
                        job.eta_str = "저장 완료"
                        job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        self._record_completed_history(job)
                        self._save_jobs()
                        self._broadcast("job_updated", job.to_dict())
                    logger.info(
                        f"작업 {job.id} 테라박스 클라우드 저장 완료: {job.filename} -> {job.file_path}"
                    )
                    job.thread = None
                    self.queue.task_done()
                    continue

                self._apply_subfolder_and_capture(job, resolved, settings)

                group_id = job.options.get("group_id") or job.id
                job.options["group_id"] = group_id
                base_group_dir = str(
                    job.options.get("group_base_dir") or job.download_dir
                )

                # 동일 다운로드 그룹(group_id) 내 중복 파일/직링크 검사 및 파일명 화이트·블랙리스트 필터링
                def _split_fn_kw(raw_kw):
                    if isinstance(raw_kw, list):
                        return [str(x).strip().lower() for x in raw_kw if str(x).strip()]
                    if isinstance(raw_kw, str):
                        return [x.strip().lower() for x in raw_kw.split(",") if x.strip()]
                    return []

                fn_inc_kws = _split_fn_kw(job.options.get("file_include_keywords"))
                fn_exc_kws = _split_fn_kw(job.options.get("file_exclude_keywords"))

                def _check_filename_filter(fname: str) -> tuple[bool, str]:
                    if not (fn_inc_kws or fn_exc_kws):
                        return True, ""
                    low = (fname or "").strip().lower()
                    if not low:
                        return True, ""
                    for kw in fn_exc_kws:
                        if kw in low:
                            return False, f"제외 키워드('{kw}') 일치"
                    if fn_inc_kws and not any(kw in low for kw in fn_inc_kws):
                        return False, "포함 키워드 불일치"
                    return True, ""

                if resolved.get("files"):
                    unique_files = []
                    seen_urls = set()
                    seen_names: set[tuple[str, str]] = set()
                    filtered_out_count = 0

                    original_first_file = resolved["files"][0] if resolved["files"] else None

                    for f in resolved["files"]:
                        f_url = f.get("url", "")
                        f_name = f.get("name", "") or f.get("filename", "")
                        fn_ok, fn_reason = _check_filename_filter(f_name)
                        if not fn_ok:
                            filtered_out_count += 1
                            logger.info(
                                "파일명 필터 제외 (%s): %s",
                                fn_reason,
                                f_name,
                            )
                            continue
                        f_rel_dir = str(f.get("rel_dir") or "").strip()
                        f_target_dir = (
                            self._join_safe_rel_dir(base_group_dir, f_rel_dir)
                            if f_rel_dir
                            else base_group_dir
                        )
                        clean_u = clean_url(f_url) if f_url else ""
                        canon_u = canonical_url_key(f_url) if f_url else ""
                        clean_n = sanitize_filename(f_name).strip().lower() if f_name else ""
                        name_key = (
                            (os.path.abspath(f_target_dir).lower(), clean_n)
                            if clean_n
                            else None
                        )

                        if clean_u and clean_u in seen_urls:
                            continue
                        if canon_u and canon_u in seen_urls:
                            continue
                        if name_key and name_key in seen_names:
                            continue

                        if self._is_duplicate_in_group(
                            group_id,
                            f_url,
                            filename=f_name,
                            dest_dir=f_target_dir,
                            exclude_job_id=job.id,
                        ):
                            logger.info(
                                "한건의 다운로드 내 중복 파일 자동 제외: %s (%s)",
                                f_name,
                                f_url,
                            )
                            continue

                        if clean_u:
                            seen_urls.add(clean_u)
                        if canon_u:
                            seen_urls.add(canon_u)
                        if name_key:
                            seen_names.add(name_key)
                        unique_files.append(f)

                    if not unique_files:
                        if filtered_out_count > 0:
                            logger.info(
                                "작업 %s의 모든 파일(%d개)이 파일명 필터 조건에 의해 제외되었습니다.",
                                job.id,
                                filtered_out_count,
                            )
                            with self._lock:
                                job.status = "cancelled"
                                job.error_message = (
                                    f"파일명 필터에 의해 모든 파일({filtered_out_count}개)이 제외되었습니다."
                                )
                                job.speed_bps = 0.0
                                job.speed_str = "필터 제외"
                                self._save_jobs()
                                self._broadcast("job_updated", job.to_dict())
                                self._broadcast("stats_updated", self.get_stats())
                            job.thread = None
                            self.queue.task_done()
                            continue
                        logger.info(
                            "작업 %s의 모든 파일이 동일 다운로드 내에서 이미 처리되었습니다 -> 다운로드 스킵 및 완료 처리",
                            job.id,
                        )
                        with self._lock:
                            job.status = "completed"
                            job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            job.error_message = "동일 다운로드 내 이미 완료된 중복 파일로 자동 제외됨"
                            job.progress = 100.0
                            job.speed_bps = 0.0
                            job.speed_str = "완료"
                            self._save_jobs()
                            self._broadcast("job_updated", job.to_dict())
                            self._broadcast("stats_updated", self.get_stats())
                        job.thread = None
                        self.queue.task_done()
                        continue

                    resolved["files"] = unique_files
                    if (
                        unique_files
                        and original_first_file
                        and unique_files[0] != original_first_file
                    ):
                        resolved["url"] = unique_files[0]["url"]
                        resolved["filename"] = (
                            unique_files[0].get("name", "")
                            or unique_files[0].get("filename", "")
                        )
                        resolved["file_size"] = unique_files[0].get("size")
                        resolved["rel_dir"] = unique_files[0].get("rel_dir", "")
                        for key in ("headers", "cookies", "referer"):
                            if key in unique_files[0]:
                                resolved[key] = unique_files[0][key]

                    if any(str(f.get("rel_dir") or "").strip() for f in unique_files):
                        job.options["group_base_dir"] = base_group_dir
                    primary_rel_dir = str(
                        unique_files[0].get("rel_dir")
                        or resolved.get("rel_dir")
                        or ""
                    ).strip()
                    if primary_rel_dir and not job.options.get("rel_dir_applied"):
                        job.download_dir = self._join_safe_rel_dir(
                            base_group_dir, primary_rel_dir
                        )
                        os.makedirs(job.download_dir, exist_ok=True)
                else:
                    r_url = resolved.get("url") or job.original_url
                    r_name = resolved.get("filename") or job.filename
                    fn_ok, fn_reason = _check_filename_filter(r_name)
                    if not fn_ok:
                        logger.info(
                            "작업 %s 파일명 필터 제외 (%s): %s",
                            job.id,
                            fn_reason,
                            r_name,
                        )
                        with self._lock:
                            job.filename = r_name or job.filename
                            job.status = "cancelled"
                            job.error_message = f"파일명 필터 제외: {fn_reason} ({r_name})"
                            job.speed_bps = 0.0
                            job.speed_str = "필터 제외"
                            self._save_jobs()
                            self._broadcast("job_updated", job.to_dict())
                            self._broadcast("stats_updated", self.get_stats())
                        self._cleanup_gdrive_temp_copy_async(
                            resolved.get("gdrive_temp_copy_id")
                        )
                        job.thread = None
                        self.queue.task_done()
                        continue
                    primary_rel_dir = (
                        ""
                        if job.options.get("rel_dir_applied")
                        else str(resolved.get("rel_dir") or "").strip()
                    )
                    target_dir = (
                        self._join_safe_rel_dir(base_group_dir, primary_rel_dir)
                        if primary_rel_dir
                        else base_group_dir
                    )
                    if self._is_duplicate_in_group(
                        group_id,
                        r_url,
                        filename=r_name,
                        dest_dir=target_dir,
                        exclude_job_id=job.id,
                    ):
                        logger.info(
                            "작업 %s가 동일 다운로드 내 이미 처리된 중복 링크입니다 (%s) -> 다운로드 스킵 및 완료 처리",
                            job.id,
                            r_url,
                        )
                        with self._lock:
                            job.status = "completed"
                            job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            job.error_message = "동일 다운로드 내 이미 완료된 중복 링크로 자동 제외됨"
                            job.progress = 100.0
                            job.speed_bps = 0.0
                            job.speed_str = "완료"
                            self._save_jobs()
                            self._broadcast("job_updated", job.to_dict())
                            self._broadcast("stats_updated", self.get_stats())
                        job.thread = None
                        self.queue.task_done()
                        continue
                    if primary_rel_dir:
                        job.options["group_base_dir"] = base_group_dir
                        job.download_dir = target_dir
                        os.makedirs(job.download_dir, exist_ok=True)

                # 자동 다운로드 대용량 승인 대기 검사 (설정된 GB 이상이면 자동 시작하지 않고 일시정지)
                max_auto_gb = int(settings.get("auto_download_max_gb", 0) or 0)
                if (
                    job.is_auto
                    and max_auto_gb > 0
                    and not job.options.get("size_limit_approved")
                ):
                    if resolved.get("files"):
                        estimated_total_bytes = sum(
                            int(f.get("size") or f.get("file_size") or 0)
                            for f in resolved["files"]
                        )
                    else:
                        estimated_total_bytes = int(
                            resolved.get("file_size") or resolved.get("size") or 0
                        )
                    limit_bytes = max_auto_gb * (1024**3)
                    if estimated_total_bytes >= limit_bytes:
                        size_str = format_bytes(estimated_total_bytes)
                        file_cnt_suffix = (
                            f", 총 {len(resolved['files'])}개 파일"
                            if resolved.get("files") and len(resolved["files"]) > 1
                            else ""
                        )
                        approval_msg = (
                            f"🛡️ 대용량 자동 다운로드 승인 대기 ({size_str}{file_cnt_suffix} ≥ 제한 {max_auto_gb} GB) "
                            "— ▶ 재개 버튼을 누르면 다운로드를 시작합니다."
                        )
                        logger.info(
                            "작업 %s 대용량 자동 다운로드 승인 대기 전환: %s (%s >= %d GB)",
                            job.id,
                            resolved.get("filename") or job.filename,
                            size_str,
                            max_auto_gb,
                        )
                        with self._lock:
                            job.service_name = resolved.get("source_service", job.service_name)
                            if resolved.get("filename"):
                                job.filename = resolved["filename"]
                            job.total_bytes = estimated_total_bytes
                            job.status = "paused"
                            job.options["awaiting_size_approval"] = True
                            job.error_message = approval_msg
                            job.speed_bps = 0.0
                            job.speed_str = "승인 대기"
                            self._save_jobs()
                            self._broadcast("job_updated", job.to_dict())
                            self._broadcast("stats_updated", self.get_stats())
                        self._cleanup_gdrive_temp_copy_async(
                            resolved.get("gdrive_temp_copy_id")
                        )
                        job.thread = None
                        self.queue.task_done()
                        continue

                aborted_after_resolve = False
                with self._lock:
                    if (
                        self._stop_event.is_set()
                        or self.jobs.get(job_id) is not job
                        or job.status != "resolving"
                    ):
                        job.thread = None
                        self.queue.task_done()
                        aborted_after_resolve = True
                    else:
                        job.service_name = resolved.get("source_service", "Direct")
                        job.resolved_url = resolved["url"]
                        if resolved.get("filename"):
                            job.filename = resolved["filename"]
                        resolved_source_title = str(
                            resolved.get("article_title") or ""
                        ).strip()
                        resolved_source_url = str(
                            resolved.get("source_page_url") or ""
                        ).strip()
                        if resolved_source_title and not job.source_title:
                            job.source_title = resolved_source_title
                            job.options["source_title"] = resolved_source_title
                        if resolved_source_url and not job.source_url:
                            job.source_url = resolved_source_url
                            job.options["source_url"] = resolved_source_url
                        if resolved.get("options"):
                            job.options.update(resolved["options"])
                        if resolved.get("method"):
                            job.options["method"] = resolved["method"]
                        if resolved.get("post_data"):
                            job.options["post_data"] = resolved["post_data"]
                        for key in (
                            "allow_parallel",
                            "max_connections",
                            "headers",
                            "cookies",
                            "referer",
                            "proxy",
                            "gdrive_temp_copy_id",
                        ):
                            if key in resolved:
                                job.options[key] = resolved[key]
                        job.status = "downloading"
                        job.error_message = ""
                        self._broadcast("job_updated", job.to_dict())
                if aborted_after_resolve:
                    self._cleanup_gdrive_temp_copy_async(
                        resolved.get("gdrive_temp_copy_id")
                    )
                    continue

                self._enqueue_extra_items(job_id, job, resolved)

            except Exception as e:
                logger.exception(f"작업 {job_id} 링크 분석 실패: {e}")
                with self._lock:
                    if self.jobs.get(job_id) is job and job.status in (
                        "resolving",
                        "downloading",
                    ):
                        job.status = "failed"
                        job.completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        job.error_message = f"링크 분석 실패: {e}"
                        self._save_jobs()
                        self._broadcast("job_updated", job.to_dict())
                job.thread = None
                self.queue.task_done()
                continue

            # 2. 다운로드 수행 (Downloading)
            on_progress = self._make_progress_callback(job_id, job)
            on_status = self._make_status_callback(job_id, job)

            task_exc = None
            policy = None
            active_task = None
            result: dict = {}
            is_gofile = self._is_gofile_job(job, resolved)
            gofile_lock_acquired = False
            try:
                if is_gofile:
                    if not self._gofile_transfer_lock.acquire(blocking=False):
                        on_status("GoFile 순차 다운로드 대기 중 (동시 1개 정책)...")
                        while not self._stop_event.is_set():
                            with self._lock:
                                if self.jobs.get(job_id) is not job or job.status != "downloading":
                                    break
                            if self._gofile_transfer_lock.acquire(timeout=0.3):
                                gofile_lock_acquired = True
                                break
                    else:
                        gofile_lock_acquired = True

                    if not gofile_lock_acquired:
                        job.thread = None
                        self.queue.task_done()
                        continue

                    elapsed_since_last = time.time() - self._gofile_last_finished_at
                    cooldown_left = self._gofile_cooldown_sec - elapsed_since_last
                    if self._gofile_last_finished_at > 0 and cooldown_left > 0:
                        on_status(f"GoFile 요청 간격 조절 중 ({cooldown_left:.1f}초 대기)...")
                        deadline = time.time() + cooldown_left
                        while time.time() < deadline and not self._stop_event.is_set():
                            with self._lock:
                                if self.jobs.get(job_id) is not job or job.status != "downloading":
                                    break
                            time.sleep(0.1)

                task, policy, use_aria2 = self._build_download_task(
                    job, resolved, settings, on_progress, on_status
                )
                active_task = task
                aborted_copy_id = None
                with self._lock:
                    if (
                        self._stop_event.is_set()
                        or self.jobs.get(job_id) is not job
                        or job.status != "downloading"
                    ):
                        job.task = None
                        job.thread = None
                        aborted_copy_id = job.options.pop("gdrive_temp_copy_id", None)
                        self.queue.task_done()
                        aborted_early = True
                    else:
                        aborted_early = False
                        job.task = active_task
                        self._save_jobs()
                if aborted_early:
                    self._cleanup_gdrive_temp_copy_async(aborted_copy_id)
                    continue
                result = active_task.run()
                if not isinstance(result, dict):
                    raise ValueError("Download task returned an invalid result")

                # aria2c 고속 분할 다운로드 실패 시 표준 DownloadTask로 자동 전환 (Fallback)
                is_html_error = "웹페이지(HTML)" in (
                    result.get("error") or ""
                ) or self._is_gdrive_quota_error(result.get("error"))
                if (
                    use_aria2
                    and policy is not None
                    and result.get("status") == "failed"
                    and not is_html_error
                    and not getattr(active_task, "_is_stopped", False)
                ):
                    logger.warning(
                        f"[Aria2HTTP] 고속 분할 다운로드 실패 ({result.get('error')}). "
                        f"파이썬 내장 다운로드 엔진으로 자동 전환(Fallback)합니다: {job.filename or job.resolved_url}"
                    )
                    on_status("고속 분할 다운로드 실패 -> 표준 엔진으로 자동 전환 중...")
                    fallback_task = DownloadTask(
                        **policy.standard_kwargs,
                        progress_callback=on_progress,
                        status_callback=on_status,
                    )
                    with self._lock:
                        if self.jobs.get(job_id) is not job or job.status != "downloading":
                            job.task = None
                            job.thread = None
                            aborted_copy_id = job.options.pop("gdrive_temp_copy_id", None)
                            self.queue.task_done()
                            aborted_early = True
                        else:
                            aborted_early = False
                            active_task = fallback_task
                            job.task = active_task
                    if aborted_early:
                        self._cleanup_gdrive_temp_copy_async(aborted_copy_id)
                        continue
                    result = active_task.run()
                    if isinstance(result, dict) and result.get("success"):
                        from .aria2_http_engine import Aria2HttpDownloadTask

                        try:
                            Aria2HttpDownloadTask.cleanup_partial(job.download_dir, job.id)
                        except OSError as cleanup_error:
                            logger.warning("aria2 임시 파일 정리 실패: %s", cleanup_error)
                if not isinstance(result, dict):
                    raise ValueError("Download task returned an invalid result")

                # 'on_failure' 모드: 직접 다운로드가 연결/전송 장애로 실패한 경우 보조 프록시로 1회 이어받기 재시도
                if (
                    result.get("status") == "failed"
                    and policy is not None
                    and not getattr(active_task, "_is_stopped", False)
                    and not job.options.get("_fallback_proxy_tried")
                    and not (policy.request_kwargs.get("proxy") or "")
                ):
                    from config import get_fallback_proxy, mask_proxy_url

                    fb_proxy = get_fallback_proxy(settings)
                    if fb_proxy and self._is_proxy_fallback_eligible_error(
                        result.get("error") or ""
                    ):
                        job.options["_fallback_proxy_tried"] = True
                        logger.warning(
                            "작업 %s 직접 다운로드 실패(%s) -> 보조 프록시(%s)로 이어받기 재시도합니다.",
                            job_id,
                            result.get("error"),
                            mask_proxy_url(fb_proxy),
                        )
                        on_status("직접 다운로드 실패 감지 -> 보조 프록시로 재시도 중...")
                        proxy_kwargs = dict(policy.standard_kwargs)
                        proxy_kwargs["proxy"] = fb_proxy
                        proxy_task = DownloadTask(
                            **proxy_kwargs,
                            progress_callback=on_progress,
                            status_callback=on_status,
                        )
                        with self._lock:
                            if self.jobs.get(job_id) is not job or job.status != "downloading":
                                job.task = None
                                job.thread = None
                                aborted_copy_id = job.options.pop("gdrive_temp_copy_id", None)
                                self.queue.task_done()
                                aborted_early = True
                            else:
                                aborted_early = False
                                active_task = proxy_task
                                job.task = active_task
                        if aborted_early:
                            self._cleanup_gdrive_temp_copy_async(aborted_copy_id)
                            continue
                        result = active_task.run()
                        if not isinstance(result, dict):
                            raise ValueError("Download task returned an invalid result")

                if (
                    result.get("status") == "failed"
                    and not getattr(active_task, "_is_stopped", False)
                    and self._is_gdrive_quota_error(result.get("error"))
                ):
                    gdrive_res = self._try_gdrive_oauth_quota_fallback(
                        job_id,
                        job,
                        resolved,
                        resolve_opts,
                        settings,
                        on_progress,
                        on_status,
                    )
                    if gdrive_res is not None:
                        if gdrive_res.get("_aborted"):
                            self.queue.task_done()
                            continue
                        result = gdrive_res

                if result.get("status") == "failed" and "웹페이지(HTML)" in result.get(
                    "error", ""
                ):
                    raise ValueError(result["error"])
            except Exception as exc:
                # 전송 단계에서 Google Drive 할당량 초과 예외(PermissionError) 발생 시 공식 API 임시 사본으로 자동 전환
                recovered_via_gdrive = False
                if (
                    not getattr(active_task, "_is_stopped", False)
                    and self._is_gdrive_quota_error(exc)
                ):
                    try:
                        gdrive_res = self._try_gdrive_oauth_quota_fallback(
                            job_id,
                            job,
                            resolved,
                            resolve_opts,
                            settings,
                            on_progress,
                            on_status,
                        )
                        if gdrive_res is not None:
                            if gdrive_res.get("_aborted"):
                                self.queue.task_done()
                                continue
                            result = gdrive_res
                            task_exc = None
                            recovered_via_gdrive = True
                    except Exception as gdrive_exc:
                        exc = gdrive_exc

                # 예외로 중단된 다운로드도 'on_failure' 보조 프록시 대상이면 1회 이어받기 재시도
                recovered_via_proxy = False
                if (
                    not recovered_via_gdrive
                    and policy is not None
                    and not getattr(active_task, "_is_stopped", False)
                    and not job.options.get("_fallback_proxy_tried")
                    and not (policy.request_kwargs.get("proxy") or "")
                    and self._is_proxy_fallback_eligible_error(exc)
                ):
                    from config import get_fallback_proxy, mask_proxy_url

                    fb_proxy = get_fallback_proxy(settings)
                    if fb_proxy:
                        job.options["_fallback_proxy_tried"] = True
                        logger.warning(
                            "작업 %s 다운로드 중 예외(%s) -> 보조 프록시(%s)로 이어받기 재시도합니다.",
                            job_id,
                            exc,
                            mask_proxy_url(fb_proxy),
                        )
                        on_status("직접 다운로드 예외 감지 -> 보조 프록시로 재시도 중...")
                        proxy_kwargs: dict[str, Any] = dict(policy.standard_kwargs)
                        proxy_kwargs["proxy"] = fb_proxy
                        proxy_task = DownloadTask(
                            **proxy_kwargs,
                            progress_callback=on_progress,
                            status_callback=on_status,
                        )
                        aborted_early = False
                        aborted_copy_id = None
                        with self._lock:
                            if self.jobs.get(job_id) is not job or job.status != "downloading":
                                job.task = None
                                job.thread = None
                                aborted_copy_id = job.options.pop("gdrive_temp_copy_id", None)
                                self.queue.task_done()
                                aborted_early = True
                            else:
                                active_task = proxy_task
                                job.task = active_task
                        if aborted_early:
                            self._cleanup_gdrive_temp_copy_async(aborted_copy_id)
                            continue
                        try:
                            retry_res = proxy_task.run()
                            if isinstance(retry_res, dict):
                                result = retry_res
                                task_exc = None
                                recovered_via_proxy = True
                        except Exception as proxy_exc:
                            exc = proxy_exc

                if not recovered_via_gdrive and not recovered_via_proxy:
                    task_exc = exc
                    if (
                        "웹페이지(HTML)" in str(exc)
                        and resolved.get("source_service") == "Direct"
                        and not job.options.get("_webpage_fallback_tried")
                        and self._try_webpage_fallback(job_id, job, resolve_opts)
                    ):
                        self.queue.task_done()
                        continue
                    logger.exception("작업 %s 다운로드 실패", job_id)
                    part_size = 0
                    p_file = self._find_part_path(job)
                    if p_file and os.path.exists(p_file):
                        try:
                            part_size = os.path.getsize(p_file)
                        except OSError:
                            pass
                    result = {
                        "status": "failed",
                        "error": str(exc),
                        "downloaded_bytes": part_size or job.downloaded_bytes,
                        "total_bytes": job.total_bytes,
                    }
            finally:
                if gofile_lock_acquired:
                    self._gofile_last_finished_at = time.time()
                    self._gofile_transfer_lock.release()

            self._finalize_job_result(job_id, job, result, task_exc)
            self.queue.task_done()

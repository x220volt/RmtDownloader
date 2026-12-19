"""HTTP 스트리밍 및 이어받기 지원 내장 다운로드 엔진."""

import glob
import logging
import mimetypes
import os
import re
import threading
import time
import unicodedata
from collections.abc import Mapping
from email.utils import parsedate_to_datetime
from typing import Any, Optional
from urllib.parse import quote, unquote, urlparse

import requests

from .callbacks import safe_callback

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
DEFAULT_CHUNK_SIZE = 256 * 1024  # 256 KB
REQUEST_TIMEOUT = (15, 60)

_FINALIZE_LOCK = threading.Lock()

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_MIME_MAP = {
    "application/vnd.rar": ".rar",
    "application/x-rar": ".rar",
    "application/x-rar-compressed": ".rar",
    "application/x-7z-compressed": ".7z",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/x-gzip": ".gz",
    "application/x-tar": ".tar",
    "application/x-bzip2": ".bz2",
    "application/x-xz": ".xz",
    "application/pdf": ".pdf",
}


def fix_mojibake(text: str) -> str:
    """ISO-8859-1(latin-1)로 잘못 디코딩되어 깨진 UTF-8 문자열을 원본으로 복원하고 NFC로 정규화합니다."""
    if not text:
        return ""

    result = text
    # latin-1 범위(U+0000~U+00FF) 내의 문자들로만 구성되고, UTF-8 멀티바이트 선행 바이트(0xC2~0xF4)를 포함하는 경우 복원 시도
    if all(ord(c) <= 0xFF for c in text) and any(0xC2 <= ord(c) <= 0xF4 for c in text):
        candidate: str | None = None
        try:
            decoded = text.encode("latin1").decode("utf-8")
            if decoded != text:
                candidate = decoded
        except UnicodeDecodeError:
            # 공백 치환(\s+ -> ' ')으로 인해 0x85(NEL) 바이트가 공백(0x20)으로 바뀐 깨진 UTF-8 문자열 복원 시도
            # (예: NFD 한글 모음 0xE1 0x85 0xA0~BF, 호환 자모 0xE3 0x85 0x80~BF, 3번째 바이트 0x85 등)
            if any(0x80 <= ord(c) <= 0x9F for c in text):
                repaired = re.sub(r"([\xe0-\xef]) ([\x80-\xbf])", "\\1\x85\\2", text)
                repaired = re.sub(
                    r"([\xe0-\xef][\x80-\xbf]) (?=[\x00-\x7f\xc2-\xf4]|$)",
                    "\\1\x85",
                    repaired,
                )
            elif "ã " in text:
                repaired = re.sub(r"ã ([\x80-\xbf])", "ã\x85\\1", text)
            else:
                repaired = text

            if repaired != text:
                try:
                    decoded = repaired.encode("latin1").decode("utf-8")
                    if decoded != text:
                        candidate = decoded
                except UnicodeDecodeError:
                    pass

        # 순수 2바이트 오탐 방지:
        # 원문에 C1 제어문자(0x80~0x9F)가 있거나, 복원 결과에 U+0800+ 문자(한글/한자/일본어/기호/이모지 등)가 있거나,
        # Latin-1 UTF-8 2바이트 모지바케 선행 문자(Â/Ã)가 포함된 경우에만 복원 결과를 채택
        if candidate is not None and (
            any(0x80 <= ord(c) <= 0x9F for c in text)
            or any(ord(c) >= 0x0800 for c in candidate)
            or any(c in text for c in ("Â", "Ã"))
        ):
            result = candidate

    return unicodedata.normalize("NFC", result)


def _get_env_byte_limit(env_name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(env_name, "").strip()
    if raw:
        try:
            return max(low, min(high, int(raw)))
        except ValueError:
            pass
    return default


def _truncate_utf8_bytes(text: str, max_bytes: int) -> str:
    """멀티바이트 UTF-8 문자를 깨뜨리지 않고 지정된 바이트 길이 이하로 문자열을 자릅니다."""
    if max_bytes <= 0:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip(". ")


def sanitize_filename(name: str) -> str:
    """원격 파일명을 안전한 로컬 파일명으로 정제합니다 (Linux/NAS UTF-8 바이트 제한 포함)."""
    name = fix_mojibake(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    raw = re.sub(r"\s+", " ", (name or ""))
    cleaned = _INVALID_FILENAME_CHARS.sub("_", raw).strip().rstrip(". ")
    if not cleaned or cleaned in (".", ".."):
        cleaned = "download.dat"
    root, ext = os.path.splitext(cleaned)
    if root.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
        root, ext = os.path.splitext(cleaned)
    if len(cleaned) > 220:
        root = root[:200]
        ext = ext[:19]
        cleaned = f"{root}{ext}"
    # Linux ext4/btrfs(255바이트) 및 시놀로지 암호화 공유폴더(eCryptfs ~143바이트) 대응
    max_bytes = _get_env_byte_limit("MAX_FILENAME_BYTES", 200, 64, 230)
    if len(cleaned.encode("utf-8")) > max_bytes:
        ext_safe = _truncate_utf8_bytes(ext, min(32, max_bytes // 3))
        ext_bytes = len(ext_safe.encode("utf-8"))
        root_budget = max(16, max_bytes - ext_bytes)
        root_safe = _truncate_utf8_bytes(root, root_budget) or "download"
        cleaned = f"{root_safe}{ext_safe}"
    return cleaned


def sanitize_folder_name(name: str) -> str:
    """원격 게시글 제목이나 패키지명을 안전한 폴더명으로 정제합니다 (Linux/NAS UTF-8 바이트 제한 포함)."""
    raw = re.sub(r"\s+", " ", fix_mojibake(name or ""))
    cleaned = _INVALID_FILENAME_CHARS.sub("_", raw).strip().rstrip(". ")
    if not cleaned or cleaned in (".", ".."):
        cleaned = "Package"
    root = cleaned.split(".")[0]
    if root.upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    if len(cleaned) > 70:
        cleaned = cleaned[:70].strip().rstrip(". ")
    default_folder_bytes = min(_get_env_byte_limit("MAX_FILENAME_BYTES", 200, 64, 230), 140)
    max_folder_bytes = _get_env_byte_limit("MAX_FOLDER_BYTES", default_folder_bytes, 48, 200)
    if len(cleaned.encode("utf-8")) > max_folder_bytes:
        cleaned = _truncate_utf8_bytes(cleaned, max_folder_bytes).strip().rstrip(". ") or "Package"
    return cleaned


def extract_filename_from_headers(
    headers: Mapping[str, Any] | None = None,
    fallback_url: str | None = "",
) -> str:
    """Content-Disposition 헤더 또는 URL 경로에서 파일명을 추출합니다."""
    if headers:
        cd = headers.get("Content-Disposition") or headers.get(
            "content-disposition", ""
        )
        if cd:
            # RFC 5987/6266: filename*=UTF-8''... (언어 태그 포함 허용)
            star_match = re.search(
                r"filename\*\s*=\s*utf-8'[^']*'([^;\r\n]+)", cd, re.IGNORECASE
            )
            if star_match:
                try:
                    return fix_mojibake(
                        unquote(star_match.group(1).strip(" \t\r\n\"'"))
                    ).strip()
                except Exception:
                    pass

            # filename="..." or filename=... (비따옴표 값에서 \x85/\xa0 UTF-8 바이트가 \s로 잘리지 않도록 보호)
            name_match = re.search(
                r'filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;\r\n]+)',
                cd,
                re.IGNORECASE,
            )
            if name_match:
                raw = name_match.group(1) or name_match.group(2)
                if raw:
                    cleaned_raw = raw.strip(" \t\r\n\"'")
                    try:
                        return fix_mojibake(unquote(cleaned_raw)).strip()
                    except Exception:
                        return fix_mojibake(cleaned_raw).strip()

    if fallback_url:
        parsed = urlparse(fallback_url)
        path = unquote(parsed.path or "")
        base = os.path.basename(path)
        if base and "." in base:
            return fix_mojibake(base)

    return ""


def get_unique_filename(dest_dir: str, filename: str) -> str:
    """대상 디렉토리에 같은 이름의 파일이 이미 있을 경우 (1), (2) 형태로 유니크한 이름을 반환합니다."""
    base_name, ext = os.path.splitext(filename)
    candidate = filename
    counter = 1
    while os.path.exists(os.path.join(dest_dir, candidate)):
        candidate = f"{base_name} ({counter}){ext}"
        counter += 1
    return candidate


def format_bytes(num_bytes: int | float | None) -> str:
    """바이트 수를 사람이 읽기 쉬운 단위(B, KB, MB, GB, TB)로 변환합니다."""
    if num_bytes is None or num_bytes < 0:
        return "알 수 없음"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num_bytes)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} PB"


def format_speed(bytes_per_sec: float | None) -> str:
    """초당 바이트 속도를 문자열로 변환합니다."""
    if not bytes_per_sec or bytes_per_sec <= 0:
        return "0 KB/s"
    return f"{format_bytes(bytes_per_sec)}/s"


def format_eta(seconds: float | None) -> str:
    """남은 시간(초)을 HH:MM:SS 또는 MM:SS로 변환합니다."""
    if seconds is None or seconds < 0 or seconds > 86400 * 30:
        return "--:--"
    total_sec = int(seconds)
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def _parse_content_range(header_val: str):
    """Content-Range 헤더를 파싱합니다. bytes start-end/total"""
    match = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", header_val or "")
    if not match:
        return None
    start, end, total = match.groups()
    start_val = int(start)
    end_val = int(end)
    total_val = None if total == "*" else int(total)
    if end_val < start_val or (total_val is not None and end_val >= total_val):
        return None
    return start_val, end_val, total_val


def _is_html_filename(name: str) -> bool:
    """파일명 또는 경로가 명시적 HTML 파일(.html/.htm)인지 확인합니다."""
    if not name:
        return False
    clean_name = name.split("?")[0].split("#")[0].strip().lower()
    return clean_name.endswith((".html", ".htm"))


def parse_retry_after_seconds(
    headers: Mapping[str, Any] | None, max_seconds: float = 300.0
) -> Optional[float]:
    """HTTP Retry-After 헤더(초 단위 숫자 또는 HTTP-date)를 파싱해 대기 시간(초)을 반환합니다."""
    if not headers:
        return None
    raw_val = None
    for k, v in headers.items():
        if k.lower() == "retry-after":
            raw_val = str(v or "").strip()
            break
    if not raw_val:
        return None
    try:
        secs = float(raw_val)
        if secs >= 0:
            return min(secs, max_seconds)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw_val)
        if dt is not None:
            delta = dt.timestamp() - time.time()
            return min(max(0.0, delta), max_seconds)
    except Exception:
        pass
    return None


def _extract_quota_limit_message(resp: Any, url: str = "") -> Optional[str]:
    """HTTP 429 응답 본문에서 월간/일간 다운로드 한도 초과 및 사용량 안내 메시지를 추출합니다."""
    if getattr(resp, "status_code", 0) != 429:
        return None
    body_text = ""
    try:
        raw_obj = getattr(resp, "raw", None)
        read_fn = getattr(raw_obj, "read", None) if raw_obj is not None else None
        if callable(read_fn):
            try:
                raw_bytes = read_fn(1024, decode_content=True)
            except TypeError:
                raw_bytes = read_fn(1024)
            if isinstance(raw_bytes, (bytes, bytearray)):
                body_text = bytes(raw_bytes).decode("utf-8", errors="replace").strip()
        if not body_text:
            raw_text = getattr(resp, "text", None)
            if isinstance(raw_text, str):
                body_text = raw_text[:1024].strip()
    except Exception:
        body_text = ""

    if not body_text:
        return None

    low = body_text.lower()
    quota_markers = (
        "monthly download limit exceeded",
        "daily download limit exceeded",
        "download limit exceeded",
        "bandwidth limit exceeded",
        "quota exceeded",
        "upgrade to premium",
    )
    if not any(m in low for m in quota_markers):
        return None

    is_gofile = "gofile.io" in str(url or getattr(resp, "url", "") or "").lower()
    usage_match = re.search(r"\(([^)]{3,120})\)", body_text)
    usage_detail = usage_match.group(1).strip() if usage_match else ""

    if is_gofile:
        if usage_detail:
            return (
                f"GoFile 월간 무료 다운로드 한도 초과 ({usage_detail}). "
                "설정에서 GoFile 프리미엄 계정 토큰(gofile_token)을 입력하거나 한도 초기화 후 이용해 주세요."
            )
        return (
            f"GoFile 무료 다운로드 한도 초과: {body_text} "
            "(설정에서 GoFile 프리미엄 계정 토큰을 입력하거나 한도 초기화 후 이용해 주세요.)"
        )

    if usage_detail:
        return f"서버 다운로드 한도 초과 ({usage_detail}): {body_text}"
    return f"서버 다운로드 한도 초과: {body_text}"


def _validate_file_response(
    response, url, filename: str = "", allow_html: bool = False
):
    """Validate every response, including replacements after a range failure."""
    if response.status_code not in (200, 206):
        raise ValueError(f"Unexpected download response: HTTP {response.status_code}")
    length = response.headers.get("Content-Length")
    if length is not None and not str(length).isdigit():
        raise ValueError("Invalid download Content-Length")
    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    is_html_ct = content_type in ("text/html", "application/xhtml+xml")

    cd_raw = str(
        response.headers.get("Content-Disposition")
        or response.headers.get("content-disposition")
        or ""
    )
    is_attachment = cd_raw.strip().lower().startswith("attachment")
    header_filename = extract_filename_from_headers(response.headers, None)

    explicit_html = allow_html or (is_attachment and _is_html_filename(header_filename))
    if is_html_ct and not explicit_html:
        html_sample = ""
        try:
            for chunk in response.iter_content(chunk_size=4096):
                html_sample = chunk.decode("utf-8", errors="ignore")
                break
        except Exception:
            pass

        if (
            "Too many users" in html_sample
            or "Quota exceeded" in html_sample
            or "최근에 너무 많은 사용자" in html_sample
            or "용량 초과" in html_sample
        ):
            raise PermissionError(
                "Google Drive 일일 다운로드 할당량(24시간)이 초과되어 현재 직접 다운로드할 수 없습니다. "
                "(최근에 너무 많은 사용자가 이 파일을 보거나 다운로드했습니다.)\n\n"
                "💡 [자동 해결 방법]:\n"
                "- 설정 > 외부 플랫폼 연동에서 'Google Drive 공식 API (OAuth 2.0)'를 연결하고 "
                "'할당량 초과 시 자동 사본 생성'을 켜면 자동으로 내 드라이브 임시 사본 생성 → 다운로드 → 삭제까지 처리됩니다.\n\n"
                "💡 [수동 방법 - 사본 만들기]:\n"
                "1. 웹 브라우저에서 본인 구글 계정으로 로그인한 상태로 해당 파일 링크를 엽니다.\n"
                "2. 메뉴에서 '사본 만들기(Make a copy)'를 실행해 내 드라이브에 사본을 생성합니다.\n"
                "3. 생성된 사본의 공유 링크를 원격 다운로더에 입력하시면 즉시 다운로드됩니다."
            )
        if (
            "infected with a virus" in html_sample.lower()
            or "감염된 파일" in html_sample
        ):
            raise PermissionError(
                "Google Drive 파일 다운로드 불가: 구글 바이러스 검사에서 악성 파일로 감지되어 소유자 계정으로만 다운로드가 허용됩니다."
            )
        if "액세스 권한 필요" in html_sample or "You need access" in html_sample:
            raise PermissionError(
                "Google Drive 파일 접근 권한이 필요합니다. 공유 설정을 확인하세요."
            )
        if "challenges.cloudflare.com" in html_sample or "cf-turnstile" in html_sample:
            raise ValueError(
                "다운로드 대상이 Cloudflare 보안 확인(보안 캡차) 페이지입니다. 직링크를 확인해주세요."
            )

        raise ValueError("다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다.")

    is_json_ct = content_type in ("application/json", "text/json")
    target_name = header_filename or filename or ""
    clean_target = target_name.split("?")[0].split("#")[0].strip().lower()
    explicit_json = allow_html or clean_target.endswith(".json")
    if is_json_ct and not explicit_json:
        err_msg = ""
        try:
            err_data = response.json()
            if isinstance(err_data, dict) and "message" in err_data:
                err_msg = f": {err_data['message']}"
        except Exception:
            pass
        raise ValueError(f"다운로드 파일 대신 서버 API 응답(JSON)이 수신되었습니다{err_msg}.")

    return content_type, explicit_html


class DownloadTask:
    """단일 다운로드를 수행하고 실시간 이벤트를 콜백으로 전달하는 태스크."""

    def __init__(
        self,
        url: str,
        dest_dir: str,
        filename: str = "",
        headers: dict | None = None,
        cookies: str | dict | None = None,
        referer: str | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        progress_callback=None,
        status_callback=None,
        partial_id: str = "",
        method: str = "GET",
        post_data: dict | None = None,
        max_retries: int = 5,
        retry_delay_base: float = 0.5,
        allow_html: bool = False,
        proxy: str | None = None,
    ):
        self.partial_id = re.sub(r"[^a-zA-Z0-9_-]", "", partial_id)
        self.url = url
        self.dest_dir = dest_dir
        self.filename = sanitize_filename(filename) if filename else ""
        self.headers = dict(headers or {})
        self.cookies = cookies or ""
        self.referer = referer or ""
        self.chunk_size = chunk_size
        self.progress_callback = safe_callback(progress_callback)
        self.status_callback = safe_callback(status_callback)
        self.method = (method or "GET").upper()
        self.post_data = post_data
        self.max_retries = max(0, max_retries)
        self.retry_delay_base = max(0.0, retry_delay_base)
        self.allow_html = allow_html
        self.proxy = (proxy or "").strip()

        self._is_stopped = False
        self._is_paused = False
        self.final_file_path = ""

    def stop(self):
        """다운로드를 중지/취소합니다."""
        self._is_paused = False
        self._is_stopped = True

    def pause(self):
        """다운로드를 일시 중지합니다 (이어받기 파일 보존)."""
        self._is_paused = True
        self._is_stopped = True

    def run(self) -> dict:
        """다운로드를 시작하고 완료 시 결과 딕셔너리를 반환합니다."""
        os.makedirs(self.dest_dir, exist_ok=True)

        req_headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept-Encoding": "identity",
        }
        req_headers.update(self.headers)
        if self.referer:
            req_headers["Referer"] = self.referer
        if self.cookies:
            if isinstance(self.cookies, dict):
                req_headers["Cookie"] = "; ".join(
                    f"{k}={v}" for k, v in self.cookies.items()
                )
            else:
                req_headers["Cookie"] = self.cookies

        # HTTP 헤더 값은 latin-1 인코딩만 허용되므로 비-ASCII 문자가 포함된 헤더(Referer 등)를 안전하게 퍼센트 인코딩
        safe_req_headers: dict[str, str] = {}
        for hk, hv in req_headers.items():
            if hv is None:
                continue
            val_str = hv if isinstance(hv, str) else str(hv)
            try:
                val_str.encode("latin-1")
            except UnicodeEncodeError:
                val_str = quote(val_str, safe=":/?#[]@!$&'()*+,;=%-._~ ")
            safe_req_headers[hk] = val_str
        req_headers = safe_req_headers

        # 1. 요청 세션 및 재개할 임시 파일 확인
        def _build_session() -> requests.Session:
            s = requests.Session()
            s.headers.update(
                {k: v for k, v in req_headers.items() if k.lower() != "range"}
            )
            if self.proxy:
                s.proxies = {"http": self.proxy, "https": self.proxy}
            return s

        session = _build_session()

        def _request_stream(req_h: dict):
            if self.method == "POST":
                return session.post(
                    self.url,
                    data=self.post_data,
                    headers=req_h,
                    stream=True,
                    timeout=REQUEST_TIMEOUT,
                    allow_redirects=True,
                )
            return session.get(
                self.url,
                headers=req_h,
                stream=True,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=True,
            )

        # A fresh GET already supplies filename/size headers. Only probe when
        # an unnamed resumed task may need to locate a previously named partial.
        partial_suffix = f".{self.partial_id}.part" if self.partial_id else ".part"
        needs_resume_probe = not self.filename and bool(
            glob.glob(os.path.join(glob.escape(self.dest_dir), "*" + partial_suffix))
        )
        if needs_resume_probe and self.method == "GET":
            try:
                head_resp = session.head(
                    self.url,
                    timeout=REQUEST_TIMEOUT,
                    allow_redirects=True,
                )
                if head_resp.status_code in (405, 501):  # HEAD 미지원 서버
                    head_resp.close()
                    head_resp = session.get(
                        self.url,
                        timeout=REQUEST_TIMEOUT,
                        allow_redirects=True,
                        stream=True,
                    )
                discovered = extract_filename_from_headers(
                    head_resp.headers, head_resp.url or self.url
                )
                if discovered:
                    self.filename = sanitize_filename(discovered)
                head_resp.close()
            except Exception as e:
                logger.warning(f"HEAD 요청 실패, URL에서 파일명 추정: {e}")

        if not self.filename:
            parsed = urlparse(self.url)
            self.filename = sanitize_filename(
                os.path.basename(parsed.path) or "download.dat"
            )

        # 대상 파일명 및 .part 임시 파일 경로 결정
        dest_filename = self.filename
        target_path = os.path.join(self.dest_dir, dest_filename)
        part_path = target_path + (
            f".{self.partial_id}.part" if self.partial_id else ".part"
        )
        # 2. 스트리밍 다운로드 및 자동 이어받기 재시도 루프
        MAX_RETRIES = self.max_retries
        stream_retry_count = 0
        total_bytes = None
        downloaded_bytes = 0
        header_resolved = False
        resp = None

        try:
            while not self._is_stopped:
                resp = None
                is_partial = False
                attempt_start_bytes = (
                    os.path.getsize(part_path) if os.path.exists(part_path) else 0
                )
                existing_size = attempt_start_bytes
                downloaded_bytes = existing_size

                # 이미 전체 파일 크기만큼 다운로드되어 있다면 완료로 진행
                if total_bytes is not None and existing_size >= total_bytes:
                    break

                if existing_size > 0:
                    req_headers["Range"] = f"bytes={existing_size}-"
                    logger.info(f"이어받기 시도: {existing_size} bytes ({dest_filename})")
                else:
                    req_headers.pop("Range", None)

                try:
                    resp = _request_stream(req_headers)

                    # 서버가 416 Range Not Satisfiable 반환 시 처음부터 재시도
                    if resp.status_code == 416 and existing_size > 0:
                        logger.warning("Range 416 오류: 처음부터 다시 다운로드합니다.")
                        resp.close()
                        req_headers.pop("Range", None)
                        existing_size = 0
                        attempt_start_bytes = 0
                        downloaded_bytes = 0
                        resp = _request_stream(req_headers)

                    if resp.status_code == 429:
                        quota_msg = _extract_quota_limit_message(resp, self.url)
                        if quota_msg:
                            raise PermissionError(quota_msg)

                    resp.raise_for_status()

                    ct, is_explicit_html = _validate_file_response(
                        resp, self.url, self.filename, allow_html=self.allow_html
                    )

                    # 첫 번째 요청 시 응답 헤더에서 더 정확한 파일명이 있으면 업데이트
                    if not header_resolved:
                        header_filename = extract_filename_from_headers(
                            resp.headers, None if self.filename else resp.url
                        )
                        if (
                            header_filename
                            and sanitize_filename(header_filename) != self.filename
                        ):
                            new_sanitized = sanitize_filename(header_filename)
                            new_target = os.path.join(self.dest_dir, new_sanitized)
                            new_part = new_target + (
                                f".{self.partial_id}.part" if self.partial_id else ".part"
                            )
                            if not os.path.exists(part_path) or existing_size == 0:
                                self.filename = new_sanitized
                                dest_filename = self.filename
                                target_path = new_target
                                part_path = new_part

                        # 확장자가 없는 파일명인 경우 Content-Type 헤더로 확장자 보완
                        if "." not in self.filename and existing_size == 0:
                            mime_ext = _MIME_MAP.get(ct) or mimetypes.guess_extension(ct)
                            if mime_ext:
                                self.filename = f"{self.filename}{mime_ext}"
                                dest_filename = self.filename
                                target_path = os.path.join(self.dest_dir, dest_filename)
                                part_path = target_path + (
                                    f".{self.partial_id}.part"
                                    if self.partial_id
                                    else ".part"
                                )
                        header_resolved = True

                    # 3. 이어받기 성공 여부 확인
                    is_partial = resp.status_code == 206
                    if is_partial:
                        cr = _parse_content_range(resp.headers.get("Content-Range", ""))
                        if not cr or cr[0] != existing_size:
                            logger.warning("서버 Content-Range 불일치로 처음부터 재시도합니다.")
                            resp.close()
                            req_headers.pop("Range", None)
                            existing_size = 0
                            attempt_start_bytes = 0
                            downloaded_bytes = 0
                            resp = _request_stream(req_headers)
                            if resp.status_code == 429:
                                quota_msg = _extract_quota_limit_message(resp, self.url)
                                if quota_msg:
                                    raise PermissionError(quota_msg)
                            resp.raise_for_status()
                            if resp.status_code == 206:
                                retry_range = _parse_content_range(
                                    resp.headers.get("Content-Range", "")
                                )
                                if not retry_range or retry_range[0] != 0:
                                    raise ValueError(
                                        "Invalid Content-Range on full download retry"
                                    )
                            is_partial = resp.status_code == 206

                    ct, is_explicit_html = _validate_file_response(
                        resp, self.url, self.filename, allow_html=self.allow_html
                    )
                    content_range = None
                    if is_partial:
                        content_range = _parse_content_range(resp.headers.get("Content-Range", ""))
                        if not content_range or content_range[2] is None:
                            raise ValueError("Cannot verify partial response total size")
                        length = resp.headers.get("Content-Length")
                        if length and (not length.isdigit() or int(length) != content_range[1] - content_range[0] + 1):
                            raise ValueError("Content-Length does not match Content-Range")
                        if total_bytes is not None and total_bytes != content_range[2]:
                            raise ValueError("Remote file size changed during resume")

                    if is_partial:
                        file_mode = "ab" if existing_size > 0 else "wb"
                        downloaded_bytes = existing_size
                        cr = _parse_content_range(resp.headers.get("Content-Range", ""))
                        if total_bytes is None:
                            total_bytes = cr[2] if cr else None
                            if total_bytes is None:
                                cl = resp.headers.get("Content-Length")
                                if cl and cl.isdigit():
                                    total_bytes = int(cl) + existing_size
                    else:
                        if existing_size > 0:
                            logger.warning("서버가 이어받기(Range)를 지원하지 않아 처음부터 다시 다운로드합니다.")
                        file_mode = "wb"
                        downloaded_bytes = 0
                        attempt_start_bytes = 0
                        cl = resp.headers.get("Content-Length")
                        total_bytes = int(cl) if cl and cl.isdigit() else None

                    # 4. 스트리밍 다운로드 루프
                    response_bytes = 0
                    response_limit = (
                        content_range[1] - content_range[0] + 1
                        if is_partial and content_range is not None
                        else total_bytes
                    )
                    from collections import deque

                    last_report_time = time.time()
                    speed_calc_start = last_report_time
                    speed_samples: deque[tuple[float, int]] = deque(
                        [(last_report_time, downloaded_bytes)]
                    )
                    current_speed = 0.0

                    with open(part_path, file_mode) as f:
                        for chunk in resp.iter_content(chunk_size=self.chunk_size):
                            if self._is_stopped:
                                resp.close()
                                session.close()
                                if self._is_paused:
                                    logger.info(f"다운로드 일시중지됨: {dest_filename}")
                                    return {
                                        "success": False,
                                        "status": "paused",
                                        "message": "일시중지되었습니다.",
                                        "downloaded_bytes": downloaded_bytes,
                                        "total_bytes": total_bytes,
                                    }
                                else:
                                    logger.info(f"다운로드 취소됨: {dest_filename}")
                                    f.close()
                                    if os.path.exists(part_path):
                                        try:
                                            os.remove(part_path)
                                        except Exception:
                                            pass
                                    return {
                                        "success": False,
                                        "status": "cancelled",
                                        "message": "다운로드가 취소되었습니다.",
                                    }

                            if not chunk:
                                continue

                            # 첫 번째 청크에서 HTML 태그 및 Cloudflare 보안 페이지 감지
                            if downloaded_bytes == 0 and not self.allow_html:
                                prefix = chunk[:512].lstrip().lower()
                                if prefix.startswith((b"<!doctype html", b"<html")):
                                    is_cf = (
                                        b"challenges.cloudflare.com" in chunk
                                        or b"just a moment..." in chunk.lower()
                                        or b"cf-browser-verification" in chunk.lower()
                                    )
                                    if not is_explicit_html or is_cf:
                                        resp.close()
                                        raise ValueError(
                                            "다운로드 대상이 웹페이지(HTML) 또는 보안 확인(Cloudflare) 페이지입니다. 직링크를 확인해주세요."
                                        )

                            chunk_len = len(chunk)
                            response_bytes += chunk_len
                            if response_limit is not None and response_bytes > response_limit:
                                raise ValueError("Download response exceeds declared length")
                            f.write(chunk)
                            downloaded_bytes += chunk_len

                            now = time.time()
                            elapsed = now - speed_calc_start
                            if elapsed >= 0.5:
                                speed_samples.append((now, downloaded_bytes))
                                # 최근 6초 슬라이딩 윈도우 유지 (최소 2개 샘플 보존)
                                while (
                                    len(speed_samples) > 2
                                    and (now - speed_samples[0][0]) > 6.0
                                ):
                                    speed_samples.popleft()
                                win_elapsed = now - speed_samples[0][0]
                                win_bytes = downloaded_bytes - speed_samples[0][1]
                                if win_elapsed > 0:
                                    win_speed = max(0.0, win_bytes / win_elapsed)
                                    current_speed = (
                                        win_speed
                                        if current_speed <= 0.0
                                        else (0.35 * win_speed + 0.65 * current_speed)
                                    )
                                speed_calc_start = now

                            if now - last_report_time >= 0.3:
                                last_report_time = now
                                if self.progress_callback:
                                    percent = (
                                        (downloaded_bytes / total_bytes * 100.0)
                                        if total_bytes and total_bytes > 0
                                        else 0.0
                                    )
                                    remaining_sec = (
                                        (total_bytes - downloaded_bytes) / current_speed
                                        if (total_bytes and current_speed > 0)
                                        else None
                                    )
                                    self.progress_callback(
                                        downloaded_bytes=downloaded_bytes,
                                        total_bytes=total_bytes,
                                        speed_bps=current_speed,
                                        progress=percent,
                                        eta_seconds=remaining_sec,
                                        transfer_info={
                                            "engine": "http",
                                            "split": 1,
                                            "connections": 1,
                                            "piece_map": None,
                                        },
                                    )

                    if self._is_stopped:
                        if not self._is_paused and os.path.exists(part_path):
                            os.remove(part_path)
                        return {
                            "success": False,
                            "status": "paused" if self._is_paused else "cancelled",
                        }

                    if (response_limit is not None and response_bytes != response_limit) or (
                        total_bytes is not None and downloaded_bytes != total_bytes
                    ):
                        raise ValueError(
                            f"Incomplete download: expected {total_bytes}, received {downloaded_bytes}"
                        )

                    # 정상적으로 스트리밍 완료되었으므로 재시도 루프 탈출
                    resp.close()
                    break

                except Exception as stream_err:
                    if resp is not None:
                        try:
                            resp.close()
                        except Exception:
                            pass

                    if self._is_stopped:
                        session.close()
                        return {
                            "success": False,
                            "status": "paused" if self._is_paused else "cancelled",
                        }

                    # 영구적인 오류는 재시도 없이 상위로 전달
                    if isinstance(stream_err, PermissionError):
                        session.close()
                        raise stream_err

                    is_html_error = (
                        isinstance(stream_err, ValueError)
                        and "웹페이지(HTML)" in str(stream_err)
                    )
                    if is_html_error:
                        session.close()
                        raise stream_err

                    if isinstance(stream_err, requests.HTTPError):
                        code = getattr(stream_err.response, "status_code", 0)
                        if code in (401, 403, 404, 410):
                            session.close()
                            raise stream_err

                    # 이번 시도에서 파일 크기가 증가(진전)했는지 확인
                    curr_part_size = (
                        os.path.getsize(part_path)
                        if os.path.exists(part_path)
                        else downloaded_bytes
                    )
                    bytes_gained = curr_part_size - attempt_start_bytes
                    if is_partial and bytes_gained > 0:
                        stream_retry_count = 0
                        logger.info(
                            f"이어받기 진행 중 {bytes_gained} bytes 수신됨. 재시도 카운트 초기화."
                        )

                    stream_retry_count += 1
                    if stream_retry_count > MAX_RETRIES:
                        logger.error(
                            f"최대 연속 재시도 횟수({MAX_RETRIES}회) 초과로 다운로드 실패: {stream_err}"
                        )
                        session.close()
                        raise stream_err

                    rate_limit_resp = (
                        stream_err.response
                        if isinstance(stream_err, requests.HTTPError)
                        else None
                    )
                    is_rate_limited = (
                        rate_limit_resp is not None
                        and getattr(rate_limit_resp, "status_code", 0) == 429
                    )
                    if is_rate_limited:
                        retry_after = parse_retry_after_seconds(
                            getattr(rate_limit_resp, "headers", None)
                        )
                        if self.retry_delay_base <= 0:
                            wait_sec = retry_after if retry_after is not None else 0.0
                        else:
                            backoff = min(
                                max(self.retry_delay_base, 1.0)
                                * 10.0
                                * (2 ** (stream_retry_count - 1)),
                                120.0,
                            )
                            wait_sec = max(retry_after or 0.0, backoff)
                        logger.warning(
                            f"서버 요청 한도 초과(HTTP 429) 감지 ({stream_err}). "
                            f"{wait_sec:.1f}초 대기 후 재시도 ({stream_retry_count}/{MAX_RETRIES})..."
                        )
                        if self.status_callback:
                            try:
                                self.status_callback(
                                    f"서버 요청 한도 초과(429): {round(wait_sec)}초 대기 후 재시도 ({stream_retry_count}/{MAX_RETRIES})"
                                )
                            except Exception:
                                pass
                    else:
                        wait_sec = min(self.retry_delay_base * (0.5 * stream_retry_count), 5.0)
                        logger.warning(
                            f"다운로드 중단 발생 ({stream_err}). {wait_sec:.1f}초 후 이어받기 재시도 ({stream_retry_count}/{MAX_RETRIES})..."
                        )
                        if self.status_callback:
                            try:
                                self.status_callback(
                                    f"연결 끊김 감지: {wait_sec:.0f}초 후 이어받기 재시도 ({stream_retry_count}/{MAX_RETRIES})"
                                )
                            except Exception:
                                pass

                    try:
                        session.close()
                    except Exception:
                        pass
                    session = _build_session()

                    if wait_sec > 0:
                        steps = int(wait_sec / 0.1)
                        for _ in range(max(1, steps)):
                            if self._is_stopped:
                                break
                            time.sleep(0.1)

                    if self._is_stopped:
                        session.close()
                        return {
                            "success": False,
                            "status": "paused" if self._is_paused else "cancelled",
                        }

            if self._is_stopped:
                if not self._is_paused and os.path.exists(part_path):
                    os.remove(part_path)
                return {"success": False,
                        "status": "paused" if self._is_paused else "cancelled"}

            # 5. 다운로드 완료 후 .part -> 최종 파일명으로 rename
            if resp is not None:
                resp.close()
            session.close()

            # 파일명 충돌 방지
            with _FINALIZE_LOCK:
                unique_name = get_unique_filename(self.dest_dir, dest_filename)
                final_target_path = os.path.join(self.dest_dir, unique_name)
                os.replace(part_path, final_target_path)
            self.final_file_path = final_target_path
            self.filename = unique_name

            if self.progress_callback:
                self.progress_callback(
                    downloaded_bytes=downloaded_bytes,
                    total_bytes=downloaded_bytes,
                    speed_bps=0.0,
                    progress=100.0,
                    eta_seconds=0,
                )

            logger.info(f"다운로드 성공 완료: {final_target_path}")
            return {
                "success": True,
                "status": "completed",
                "filename": self.filename,
                "file_path": final_target_path,
                "total_bytes": downloaded_bytes,
            }

        except Exception as e:
            logger.exception(f"다운로드 중 오류 발생: {e}")
            if resp is not None:
                resp.close()
            session.close()
            actual_downloaded = (
                os.path.getsize(part_path)
                if (part_path and os.path.exists(part_path))
                else downloaded_bytes
            )
            # 웹페이지(HTML) 오인 또는 다운로드된 데이터가 없는(0바이트) 실패인 경우 불필요한 .part 파일 정리
            is_html_error = isinstance(e, ValueError) and "웹페이지(HTML)" in str(e)
            if (
                part_path
                and os.path.exists(part_path)
                and (is_html_error or actual_downloaded == 0)
            ):
                try:
                    os.remove(part_path)
                except Exception:
                    pass
                actual_downloaded = 0

            return {
                "success": False,
                "status": "failed",
                "error": str(e),
                "downloaded_bytes": actual_downloaded,
                "total_bytes": total_bytes,
            }

        finally:
            if resp is not None:
                resp.close()
            session.close()

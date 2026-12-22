"""Cloudflare Turnstile 우회 및 웹페이지 전체 화면 캡처(Full-Page Screenshot)를 위한 브라우저 헬퍼 모듈.

DrissionPage와 시스템에 설치된 Chromium 계열 브라우저(Chrome / Edge)를
화면 밖(-2400, -2400) 가상 위치에서 무음으로 구동하여 안전하고 일관된 환경을 제공합니다.
"""

import logging
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from typing import Any, Generator, Optional
from urllib.parse import unquote, urlparse

logger = logging.getLogger(__name__)

# 동시 브라우저 기동 시 포트/초기화 경합 방지용 락 및 페이지 캡처 직렬화 세마포어
_BROWSER_LAUNCH_LOCK = threading.Lock()
_PAGE_CAPTURE_SEMAPHORE = threading.Semaphore(1)

_DIRECT_DOWNLOAD_EXTENSIONS = frozenset(
    {
        ".nsp",
        ".xci",
        ".nsz",
        ".xcz",
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".iso",
        ".bin",
        ".img",
        ".exe",
        ".msi",
        ".apk",
        ".xapk",
        ".ipa",
        ".dmg",
        ".pkg",
        ".deb",
        ".rpm",
        ".cia",
        ".3ds",
        ".nds",
        ".gba",
        ".gbc",
        ".gb",
        ".sfc",
        ".smc",
        ".nes",
        ".n64",
        ".z64",
        ".v64",
        ".chd",
        ".rvz",
        ".wbfs",
        ".cso",
        ".pbp",
        ".vpk",
        ".nro",
        ".xdelta",
        ".ips",
        ".bps",
        ".ups",
        ".ppf",
        ".mp4",
        ".mkv",
        ".avi",
        ".mov",
        ".mp3",
        ".flac",
        ".wav",
        ".ogg",
        ".pdf",
        ".torrent",
        ".dat",
        ".nup",
        ".wotvpack",
        ".elf",
        ".dll",
        ".so",
        ".part",
        ".001",
        ".r00",
        ".z01",
    }
)


def is_direct_download_url(url: str) -> bool:
    """웹페이지가 아닌 직접 파일 다운로드 URL인지 판별합니다."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https"):
            return False
        path = unquote(parsed.path or "").lower()
        if "/releases/download/" in path:
            return True
        leaf = path.rsplit("/", 1)[-1]
        if not leaf or "." not in leaf:
            return False
        _, ext = os.path.splitext(leaf)
        return ext in _DIRECT_DOWNLOAD_EXTENSIONS
    except Exception:
        return False


def _deny_browser_downloads(page: Any) -> None:
    """캡처/HTML 조회용 브라우저 세션에서 파일 자동 다운로드를 원천 차단합니다."""
    for cmd in ("Browser.setDownloadBehavior", "Page.setDownloadBehavior"):
        try:
            page.run_cdp(cmd, behavior="deny")
            return
        except Exception:
            continue


def find_browser_path() -> Optional[str]:
    """시스템에 설치된 Chrome 또는 Edge 브라우저 실행 경로를 탐색합니다."""
    env_browser = os.environ.get("CHROME_PATH") or os.environ.get("BROWSER_PATH")
    if env_browser and os.path.exists(env_browser):
        return env_browser

    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    for exe in ("chrome", "google-chrome", "chromium", "chromium-browser", "msedge"):
        p = shutil.which(exe)
        if p and os.path.exists(p):
            return p
    return None


def _find_free_local_port() -> Optional[int]:
    """OS로부터 충돌 없는 127.0.0.1 임시 포트를 할당받아 반환합니다."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])
    except OSError:
        return None


def _is_browser_connect_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "connect" in name
        or "浏览器连接失败" in str(exc)
        or "cannot connect" in msg
        or "failed to connect" in msg
    )


@contextmanager
def stealth_browser_session(
    prefix: str = "stealth_browser_",
    window_size: str = "800,600",
    window_position: str = "-2400,-2400",
    headless: Optional[bool] = None,
    max_connect_retries: int = 2,
    extra_args: Optional[list[str]] = None,
) -> Generator[Any, None, None]:
    """DrissionPage ChromiumPage를 임시 디렉터리 및 스레드 안전한 포트/옵션으로 생성하고 정리합니다."""
    from DrissionPage import ChromiumOptions, ChromiumPage

    browser_path = find_browser_path()
    use_headless = (
        headless
        if headless is not None
        else (sys.platform.startswith("linux") and not os.environ.get("DISPLAY"))
    )

    page = None
    temp_dir = ""
    attempts = max(1, max_connect_retries)
    last_err: Optional[Exception] = None

    for attempt in range(1, attempts + 1):
        temp_dir = tempfile.mkdtemp(prefix=prefix)
        try:
            co = ChromiumOptions(read_file=False)
        except TypeError:
            co = ChromiumOptions()

        co.headless(use_headless)
        if browser_path:
            co.set_browser_path(browser_path)
        co.set_user_data_path(temp_dir)
        free_port = _find_free_local_port()
        if free_port and hasattr(co, "set_local_port"):
            co.set_local_port(free_port)
        else:
            co.auto_port()
        if not use_headless:
            co.set_argument(f"--window-position={window_position}")
        co.set_argument(f"--window-size={window_size}")
        co.set_argument("--mute-audio")
        co.set_argument("--no-first-run")
        co.set_argument("--no-default-browser-check")
        co.set_argument("--lang=ko-KR,ko,en-US,en")
        # Docker 및 Linux/Windows 백그라운드 환경 호환 옵션
        co.set_argument("--no-sandbox")
        co.set_argument("--disable-dev-shm-usage")
        co.set_argument("--disable-gpu")
        for extra_arg in extra_args or ():
            if extra_arg:
                co.set_argument(extra_arg)

        try:
            with _BROWSER_LAUNCH_LOCK:
                page = ChromiumPage(co)
            last_err = None
            break
        except Exception as e:
            last_err = e
            shutil.rmtree(temp_dir, ignore_errors=True)
            temp_dir = ""
            if attempt < attempts and _is_browser_connect_error(e):
                logger.warning(
                    "브라우저 연결 실패 (시도 %d/%d, port=%s) -> 1초 후 새 포트로 재시도합니다: %s",
                    attempt,
                    attempts,
                    free_port,
                    str(e).splitlines()[0] if str(e) else e,
                )
                time.sleep(1.0)
                continue
            raise

    if page is None and last_err is not None:
        raise last_err

    try:
        yield page
    finally:
        if page:
            try:
                page.quit()
            except Exception as e:
                logger.debug(f"브라우저 종료 중 예외 (무시됨): {e}")
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


def capture_full_page_screenshot(
    url: str,
    dest_dir: str,
    title_hint: str = "",
) -> Optional[str]:
    """주어진 웹페이지(게시글 등) 전체를 스크롤하며 렌더링한 뒤 전체 화면 스크린샷(.png)으로 저장합니다."""
    if not url or not url.lower().startswith(("http://", "https://")):
        return None

    if is_direct_download_url(url):
        logger.info("직접 파일 다운로드 URL이므로 페이지 캡처를 생략합니다: %s", url)
        return None

    from .engine import fix_mojibake

    clean_hint = fix_mojibake(title_hint or "")
    os.makedirs(dest_dir, exist_ok=True)
    safe_base = re.sub(
        r'[\\/*?:"<>|\r\n\t]+', "_", (clean_hint or "page_capture")
    ).strip(" ._")
    if len(safe_base) > 90:
        safe_base = safe_base[:90].rstrip(" ._")
    screenshot_name = f"[페이지캡처] {safe_base or 'page'}.png"
    target_path = os.path.join(dest_dir, screenshot_name)

    if os.path.exists(target_path) and os.path.getsize(target_path) > 0:
        logger.info("페이지 캡처가 이미 존재하여 생략합니다: %s", target_path)
        return target_path

    logger.info("원본 페이지 전체 캡처 시작: %s -> %s", url, target_path)
    try:
        with _PAGE_CAPTURE_SEMAPHORE:
            if os.path.exists(target_path) and os.path.getsize(target_path) > 0:
                logger.info("페이지 캡처가 이미 존재하여 생략합니다: %s", target_path)
                return target_path
            with stealth_browser_session(
                prefix="page_capture_",
                window_size="1280,1080",
                headless=True,
                max_connect_retries=2,
            ) as page:
                # 브라우저 기본 다운로드 폴더(Downloads)로 파일이 중복 다운로드되지 않도록 차단
                _deny_browser_downloads(page)

                # 광고/트래커/외부 위젯 리소스 지연으로 window.onload가 30초 타임아웃되는 현상(티스토리 등)을 방지
                try:
                    page.set.load_mode.eager()
                    page.set.timeouts(page_load=20)
                except Exception:
                    pass

                # retry=0: 다운로드 응답 등으로 네비게이션이 중단되었을 때 DrissionPage의 4회 자동 재시도 방지
                nav_ok = page.get(url, retry=0)

                current_url = getattr(page, "url", "")
                if isinstance(current_url, str) and current_url.startswith(
                    ("about:blank", "chrome-error://")
                ):
                    logger.info(
                        "빈 페이지/오류 페이지(%s)이므로 캡처를 생략합니다: %s",
                        current_url,
                        url,
                    )
                    return None

                if nav_ok is False:
                    # 일부 외부 리소스 타임아웃으로 False를 반환했더라도 실제 페이지가 로드된 경우 캡처 계속 진행
                    has_rendered_page = bool(
                        isinstance(current_url, str)
                        and current_url.lower().startswith(("http://", "https://"))
                        and (getattr(page, "title", "") or getattr(page, "html", ""))
                    )
                    if not has_rendered_page:
                        logger.info("페이지 탐색이 중단되어 캡처를 생략합니다: %s", url)
                        return None
                    logger.info(
                        "일부 리소스 로딩 지연이 감지되었으나 본문이 로드되어 캡처를 계속 진행합니다: %s",
                        url,
                    )
                    try:
                        page.stop_loading()
                    except Exception:
                        pass

                # Cloudflare / 로딩 대기 (최대 10초)
                for _ in range(10):
                    title = (page.title or "").lower()
                    if "just a moment" not in title and "잠시만" not in title:
                        break
                    time.sleep(1.0)

                time.sleep(1.5)

                # 네이버 블로그 프레임(mainFrame) 구조인 경우 내부 프레임 URL로 이동하여 전체 본문 캡처
                try:
                    frame_el = page.ele("#mainFrame", timeout=0.5)
                    if frame_el:
                        frame_src = frame_el.attr("src")
                        if frame_src:
                            page.get(frame_src, retry=0)
                            time.sleep(1.5)
                except Exception:
                    pass

                # 페이지 하단까지 단계별 스크롤하여 지연 로딩(lazy-load) 이미지 깨우기
                try:
                    page.run_js(
                        """
                        (async () => {
                            const delay = ms => new Promise(r => setTimeout(r, ms));
                            const maxScroll = Math.min(document.documentElement.scrollHeight || 4000, 15000);
                            for (let y = 0; y < maxScroll; y += 900) {
                                window.scrollTo(0, y);
                                await delay(120);
                            }
                            window.scrollTo(0, 0);
                        })();
                        """
                    )
                    time.sleep(1.2)
                except Exception:
                    pass

                # 제목 힌트가 비어 있었다면 실제 브라우저 타이틀 활용
                if not title_hint and page.title:
                    clean_t = re.sub(
                        r'[\\/*?:"<>|\r\n\t]+', "_", fix_mojibake(page.title)
                    ).strip(" ._")
                    if clean_t:
                        if len(clean_t) > 90:
                            clean_t = clean_t[:90].rstrip(" ._")
                        screenshot_name = f"[페이지캡처] {clean_t}.png"
                        target_path = os.path.join(dest_dir, screenshot_name)

                saved = page.get_screenshot(
                    path=dest_dir, name=screenshot_name, full_page=True
                )
                if saved and os.path.exists(target_path):
                    logger.info("원본 페이지 전체 캡처 저장 완료: %s", target_path)
                    return target_path
    except Exception as e:
        logger.warning("원본 페이지 전체 캡처 실패 (%s): %s", url, e)

    return None


class StealthBrowserSolver:
    """스텔스 브라우저 기반 HTML 패치 및 캡처 유틸리티 래퍼."""

    @staticmethod
    def fetch_html(
        url: str,
        flaresolverr_url: str = "",
        wait_selector: str = "body",
        extra_wait_sec: float = 2.0,
        headless: bool = True,
    ) -> str:
        with stealth_browser_session(
            prefix="webpage_solver_",
            window_size="1280,900",
            headless=headless,
            max_connect_retries=2,
        ) as page:
            _deny_browser_downloads(page)
            page.get(url, retry=0)
            for _ in range(12):
                title = (page.title or "").lower()
                if "just a moment" not in title and "잠시만" not in title:
                    break
                time.sleep(1.0)
            time.sleep(max(0.5, extra_wait_sec))
            return page.html or ""

"""Proton Drive (drive.proton.me/urls/...) 공개 공유 링크 리졸버 및 브라우저 복호화 다운로더 모듈."""

import logging
import os
import re
import shutil
import tempfile
import time
from typing import Any
from urllib.parse import parse_qs, urlparse, urlunparse

from ..callbacks import safe_callback
from ..engine import (
    _FINALIZE_LOCK,
    format_bytes,
    get_unique_filename,
    sanitize_filename,
)
from .base import BaseResolver

logger = logging.getLogger(__name__)

PROTON_DRIVE_HOSTS = (
    "drive.proton.me",
    "drive.protonmail.com",
)

_PROTON_URLS_PATH_RE = re.compile(r"^/urls/([A-Za-z0-9_-]{4,})(?:/.*)?$")

_SIZE_PAIR_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(바이트|bytes?|b|kb|kib|mb|mib|gb|gib|tb|tib)\s*/\s*"
    r"(\d+(?:[.,]\d+)?)\s*(바이트|bytes?|b|kb|kib|mb|mib|gb|gib|tb|tib)",
    re.IGNORECASE,
)

_SIZE_UNIT_MULT = {
    "b": 1,
    "byte": 1,
    "bytes": 1,
    "바이트": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
    "tb": 1000**4,
    "tib": 1024**4,
}


def is_proton_drive_url(url: str) -> bool:
    """주어진 URL이 Proton Drive 공개 공유 링크인지 판별합니다."""
    if not url or not isinstance(url, str):
        return False
    raw = url.strip()
    if re.match(r"^(?:drive\.proton\.me|drive\.protonmail\.com)/urls/", raw, re.I):
        raw = "https://" + raw
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
        if host not in PROTON_DRIVE_HOSTS:
            return False
        return bool(_PROTON_URLS_PATH_RE.match(parsed.path or ""))
    except Exception:
        return False


def normalize_proton_drive_url(url: str) -> tuple[str, str, str, str]:
    """Proton Drive 공개 공유 URL을 정규화하고 (정규화 URL, 토큰, 프래그먼트 키, 쿼리 비밀번호)를 반환합니다."""
    raw = (url or "").strip()
    if re.match(r"^(?:drive\.proton\.me|drive\.protonmail\.com)/urls/", raw, re.I):
        raw = "https://" + raw
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host not in PROTON_DRIVE_HOSTS:
        raise ValueError(f"지원하지 않는 Proton Drive 도메인입니다: {url}")

    m = _PROTON_URLS_PATH_RE.match(parsed.path or "")
    if not m:
        raise ValueError(f"올바른 Proton Drive 공유 링크 형식이 아닙니다: {url}")

    token = m.group(1)
    fragment = (parsed.fragment or "").strip()

    # 외부 추출 과정에서 붙은 ?pwd= 쿼리 파라미터는 별도 커스텀 비밀번호 후보로 분리하고
    # Proton Drive 공유 URL 자체는 깔끔하게 유지 (프래그먼트 복호화 키는 반드시 보존)
    query_pwd = ""
    if parsed.query:
        qs = parse_qs(parsed.query)
        for key in ("pwd", "password", "code", "key"):
            vals = qs.get(key)
            if vals and vals[0].strip():
                query_pwd = vals[0].strip()
                break

    clean_path = f"/urls/{token}"
    normalized = urlunparse(("https", host, clean_path, "", "", fragment))
    return normalized, token, fragment, query_pwd


def _parse_human_size(value_str: str, unit_str: str) -> int:
    try:
        num = float(value_str.replace(",", "."))
        mult = _SIZE_UNIT_MULT.get(unit_str.strip().lower(), 1)
        return max(0, int(num * mult))
    except Exception:
        return 0


def _parse_proton_progress_lines(lines: list[str]) -> tuple[int, int]:
    """Proton Drive UI 텍스트 라인 목록에서 (다운로드 바이트, 전체 바이트)를 추출합니다."""
    for line in reversed(lines):
        m = _SIZE_PAIR_RE.search(line)
        if m:
            dl_b = _parse_human_size(m.group(1), m.group(2))
            tot_b = _parse_human_size(m.group(3), m.group(4))
            if tot_b > 0:
                return min(dl_b, tot_b), tot_b
    return 0, 0


def _extract_title_filename(title: str) -> str:
    """브라우저 탭 제목('파일명 - Proton Drive')에서 파일명을 추출합니다."""
    raw = (title or "").strip()
    if not raw:
        return ""
    cleaned = re.sub(r"\s*[-–|]\s*Proton\s+Drive\s*$", "", raw, flags=re.I).strip()
    if not cleaned or cleaned.lower() in ("proton drive", "proton"):
        return ""
    return sanitize_filename(cleaned)


def _is_chrome_internal_artifact(file_path: str, file_name: str) -> bool:
    """Chrome 임시 파일(.crdownload/.tmp) 및 내부 컴포넌트 업데이터(Cr24/downloads.htm) 아티팩트 여부를 판별합니다."""
    low = file_name.lower()
    if low.endswith((".crdownload", ".tmp", ".part")):
        return True
    if low == "downloads.htm" or low.startswith("downloads.htm") or low == "downloads.html":
        return True
    try:
        with open(file_path, "rb") as fp:
            head = fp.read(4)
        if head == b"Cr24":
            return True
    except OSError:
        return True
    return False


class ProtonDriveDownloadTask:
    """헤드리스 Chromium을 통해 Proton Drive E2EE 공개 공유 파일을 복호화·다운로드하는 태스크."""

    def __init__(
        self,
        url: str,
        dest_dir: str,
        filename: str = "",
        password_candidates: list[str] | None = None,
        proxy: str = "",
        progress_callback=None,
        job_ref: Any = None,
        partial_id: str = "",
        stall_timeout_sec: float = 180.0,
        max_wait_sec: float = 21600.0,
    ):
        self.url = url
        self.dest_dir = dest_dir
        self.filename: str = filename
        self.password_candidates: list[str] = list(password_candidates or [])
        self.proxy = (proxy or "").strip()
        self.progress_callback = safe_callback(progress_callback)
        self.job_ref = job_ref
        self.partial_id = re.sub(r"[^a-zA-Z0-9_-]", "", partial_id)
        self.stall_timeout_sec = stall_timeout_sec
        self.max_wait_sec = max_wait_sec

        self._is_paused = False
        self._is_stopped = False

    def pause(self):
        self._is_paused = True
        self._is_stopped = True

    def resume(self):
        self._is_paused = False
        self._is_stopped = False

    def cancel(self):
        self._is_paused = False
        self._is_stopped = True

    def stop(self):
        self.cancel()

    def _update_filename(self, name: str) -> None:
        cleaned = sanitize_filename(name)
        if not cleaned:
            return
        self.filename = cleaned
        if self.job_ref is not None:
            try:
                self.job_ref.filename = cleaned
            except Exception:
                pass

    def _wait_and_trigger_download(self, page: Any) -> str:
        """페이지 로딩 및 필요 시 커스텀 비밀번호 입력 후 다운로드 버튼을 클릭합니다."""
        tried_pwds: set[str] = set()
        load_deadline = time.monotonic() + 35.0

        while time.monotonic() < load_deadline:
            if self._is_stopped:
                return ""

            state = page.run_js(
                """
                const title = document.title || '';
                const bodyText = (document.body ? document.body.innerText : '').trim();
                const pwdInput = document.querySelector('input[type="password"]');
                const visibleBtns = Array.from(document.querySelectorAll('button'))
                    .filter(b => b.offsetParent !== null && !b.disabled);
                const bodyDl = visibleBtns.find(b => {
                    const tid = b.getAttribute('data-testid') || '';
                    const txt = (b.innerText || '').trim();
                    return tid !== 'dropdown-download-button'
                        && (/^(다운로드|모두\\s*다운로드|download|download\\s*all)$/i.test(txt)
                            || tid === 'toolbar-download-button');
                });
                const ddDl = document.querySelector('[data-testid="dropdown-download-button"]');
                const hasDd = !!(ddDl && ddDl.offsetParent !== null && !ddDl.disabled);
                return {
                    title,
                    bodyText: bodyText.slice(0, 1200),
                    hasPwdInput: !!(pwdInput && pwdInput.offsetParent !== null),
                    hasBodyDl: !!bodyDl,
                    hasDd,
                };
                """
            ) or {}

            title_name = _extract_title_filename(str(state.get("title") or ""))
            if title_name and not self.filename:
                self._update_filename(title_name)

            body_text = str(state.get("bodyText") or "")
            body_low = body_text.lower()

            # 만료·삭제·유효하지 않은 링크 즉시 감지
            if not state.get("hasBodyDl") and not state.get("hasDd") and not state.get("hasPwdInput"):
                if any(
                    kw in body_low
                    for kw in (
                        "does not exist",
                        "link has expired",
                        "no longer available",
                        "invalid url",
                        "링크가 만료",
                        "존재하지 않",
                        "찾을 수 없",
                        "유효하지 않은",
                        "삭제되었",
                    )
                ):
                    raise FileNotFoundError(
                        "Proton Drive 공유 링크가 만료되었거나 존재하지 않습니다."
                    )

            # 별도 커스텀 비밀번호 입력 화면인 경우
            if state.get("hasPwdInput"):
                next_pwd = next(
                    (p for p in self.password_candidates if p and p not in tried_pwds),
                    None,
                )
                if next_pwd is None:
                    raise ValueError(
                        "이 Proton Drive 링크는 별도의 공유 비밀번호가 필요합니다. "
                        "링크 입력 시 비밀번호를 함께 입력하거나 설정의 공통 비밀번호에 등록해 주세요."
                    )
                tried_pwds.add(next_pwd)
                logger.info("[Proton Drive] 커스텀 비밀번호 입력 시도 중...")
                page.run_js(
                    """
                    const pwd = arguments[0];
                    const input = document.querySelector('input[type="password"]');
                    if (input) {
                        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        setter.call(input, pwd);
                        input.dispatchEvent(new Event('input', { bubbles: true }));
                        input.dispatchEvent(new Event('change', { bubbles: true }));
                        const form = input.closest('form');
                        const submitBtn = (form && form.querySelector('button[type="submit"]'))
                            || Array.from(document.querySelectorAll('button[type="submit"]')).find(b => b.offsetParent !== null);
                        if (submitBtn) submitBtn.click();
                    }
                    """,
                    next_pwd,
                )
                time.sleep(2.0)
                continue

            # 다운로드 버튼 준비 완료 -> 클릭 실행
            if state.get("hasBodyDl") or state.get("hasDd"):
                clicked = page.run_js(
                    """
                    const visibleBtns = Array.from(document.querySelectorAll('button'))
                        .filter(b => b.offsetParent !== null && !b.disabled);
                    const bodyDl = visibleBtns.find(b => {
                        const tid = b.getAttribute('data-testid') || '';
                        const txt = (b.innerText || '').trim();
                        return tid !== 'dropdown-download-button'
                            && (/^(다운로드|모두\\s*다운로드|download|download\\s*all)$/i.test(txt)
                                || tid === 'toolbar-download-button');
                    });
                    if (bodyDl) {
                        bodyDl.click();
                        return { mode: 'body', text: (bodyDl.innerText || '').trim() };
                    }
                    const ddDl = document.querySelector('[data-testid="dropdown-download-button"]');
                    if (ddDl && ddDl.offsetParent !== null && !ddDl.disabled) {
                        ddDl.click();
                        return { mode: 'dropdown', text: (ddDl.innerText || '').trim() };
                    }
                    return null;
                    """
                )
                if clicked:
                    if clicked.get("mode") == "dropdown":
                        time.sleep(0.6)
                        page.run_js(
                            """
                            const items = Array.from(
                                document.querySelectorAll('[role="menuitem"], .dropdown-item-button, .dropdown button')
                            ).filter(el => el.offsetParent !== null && !el.disabled);
                            const plain = items.find(
                                el => /^(다운로드|모두\\s*다운로드|download|download\\s*all)$/i.test((el.innerText || '').trim())
                            ) || items[0];
                            if (plain) plain.click();
                            """
                        )
                    logger.info(
                        "[Proton Drive] 다운로드 트리거 완료 (%s): %s",
                        clicked.get("mode"),
                        self.filename or self.url,
                    )
                    return self.filename

            time.sleep(0.6)

        raise TimeoutError(
            "Proton Drive 페이지에서 다운로드 버튼을 찾지 못했습니다 (로딩 시간 초과)."
        )

    def run(self) -> dict[str, Any]:
        """Proton Drive 파일을 브라우저로 복호화 다운로드해 dest_dir에 저장합니다."""
        from ..browser_solver import stealth_browser_session

        os.makedirs(self.dest_dir, exist_ok=True)
        staging_dir = tempfile.mkdtemp(prefix=".proton_dl_", dir=self.dest_dir)

        extra_args = [
            "--disable-component-update",
            "--disable-background-networking",
        ]
        if self.proxy:
            extra_args.append(f"--proxy-server={self.proxy}")

        try:
            with stealth_browser_session(
                prefix="proton_dl_",
                headless=True,
                extra_args=extra_args,
            ) as page:
                cdp_ok = False
                for cmd in ("Browser.setDownloadBehavior", "Page.setDownloadBehavior"):
                    try:
                        page.run_cdp(cmd, behavior="allow", downloadPath=staging_dir)
                        cdp_ok = True
                        break
                    except Exception:
                        continue
                if not cdp_ok:
                    raise RuntimeError("브라우저 다운로드 경로(CDP) 설정에 실패했습니다.")

                logger.info("[Proton Drive] 공유 페이지 접속 중: %s", self.url.split("#")[0])
                page.get(self.url, timeout=35)

                self._wait_and_trigger_download(page)
                if self._is_stopped:
                    return {
                        "status": "paused" if self._is_paused else "cancelled",
                        "downloaded_bytes": 0,
                        "total_bytes": None,
                    }

                start_ts = time.monotonic()
                last_activity_ts = start_ts
                last_reported_bytes = 0
                last_total_bytes = 0
                prev_sample_ts = start_ts
                prev_sample_bytes = 0
                stable_candidate: tuple[str, int] | None = None

                while True:
                    if self._is_stopped:
                        return {
                            "status": "paused" if self._is_paused else "cancelled",
                            "downloaded_bytes": last_reported_bytes,
                            "total_bytes": last_total_bytes or None,
                        }

                    now = time.monotonic()
                    if now - start_ts > self.max_wait_sec:
                        raise TimeoutError("Proton Drive 다운로드 최대 허용 시간을 초과했습니다.")

                    # 1. 스테이징 폴더 내 실제 다운로드 파일 검사 (Chrome 내부 Cr24/downloads.htm 제외)
                    try:
                        entries = os.listdir(staging_dir)
                    except OSError:
                        entries = []

                    active_crdl_size = 0
                    has_real_crdl = False
                    real_finished: list[tuple[str, str, int]] = []

                    for entry in entries:
                        fpath = os.path.join(staging_dir, entry)
                        if not os.path.isfile(fpath):
                            continue
                        low = entry.lower()
                        try:
                            fsize = os.path.getsize(fpath)
                        except OSError:
                            continue

                        if low.endswith(".crdownload"):
                            if not low.startswith("downloads.htm"):
                                has_real_crdl = True
                                active_crdl_size = max(active_crdl_size, fsize)
                            continue

                        if _is_chrome_internal_artifact(fpath, entry):
                            continue

                        if fsize > 0:
                            real_finished.append((entry, fpath, fsize))

                    # 완료된 실제 파일이 존재하고 진행 중인 .crdownload가 없을 때 크기 안정성 확인
                    if real_finished and not has_real_crdl:
                        real_finished.sort(key=lambda x: x[2], reverse=True)
                        cand_name, cand_path, cand_size = real_finished[0]
                        if stable_candidate == (cand_name, cand_size):
                            final_base = sanitize_filename(cand_name or self.filename or "proton_download")
                            with _FINALIZE_LOCK:
                                final_name = get_unique_filename(self.dest_dir, final_base)
                                final_path = os.path.join(self.dest_dir, final_name)
                                shutil.move(cand_path, final_path)
                            final_size = os.path.getsize(final_path)
                            self._update_filename(final_name)
                            elapsed = max(0.01, time.monotonic() - start_ts)
                            if self.progress_callback:
                                self.progress_callback(
                                    final_size,
                                    final_size,
                                    final_size / elapsed,
                                    100.0,
                                    0.0,
                                )
                            logger.info(
                                "[Proton Drive] 다운로드 완료: %s (%s, %.1f초)",
                                final_name,
                                format_bytes(final_size),
                                elapsed,
                            )
                            return {
                                "status": "completed",
                                "file_path": final_path,
                                "filename": final_name,
                                "total_bytes": final_size,
                                "downloaded_bytes": final_size,
                            }
                        stable_candidate = (cand_name, cand_size)
                        last_activity_ts = now
                        time.sleep(0.5)
                        continue
                    else:
                        stable_candidate = None

                    # 2. Proton Drive 페이지 UI에서 실시간 복호화·다운로드 진행률 파싱
                    ui_lines: list[str] = []
                    try:
                        raw_lines = page.run_js(
                            """
                            const t = document.body ? document.body.innerText : '';
                            return t.split('\\n').map(s => s.trim()).filter(Boolean).slice(-12);
                            """
                        )
                        if isinstance(raw_lines, list):
                            ui_lines = [str(x) for x in raw_lines]
                    except Exception:
                        pass

                    ui_joined_low = " ".join(ui_lines).lower()
                    if any(
                        err_kw in ui_joined_low
                        for err_kw in (
                            "download failed",
                            "failed to download",
                            "다운로드 실패",
                            "전송 실패",
                        )
                    ):
                        raise RuntimeError(
                            "Proton Drive 브라우저 복호화 다운로드 중 오류가 발생했습니다."
                        )

                    ui_dl, ui_tot = _parse_proton_progress_lines(ui_lines)
                    cur_dl = max(ui_dl, active_crdl_size)
                    cur_tot = max(ui_tot, cur_dl) if ui_tot > 0 else 0

                    if cur_dl > last_reported_bytes or cur_tot > last_total_bytes:
                        last_activity_ts = now
                        dt = max(0.2, now - prev_sample_ts)
                        delta = max(0, cur_dl - prev_sample_bytes)
                        speed_bps = delta / dt if delta > 0 else (cur_dl / max(0.5, now - start_ts))
                        if dt >= 1.0:
                            prev_sample_ts = now
                            prev_sample_bytes = cur_dl
                        last_reported_bytes = cur_dl
                        if cur_tot > 0:
                            last_total_bytes = cur_tot
                        pct = (
                            min(99.5, (cur_dl / last_total_bytes) * 100.0)
                            if last_total_bytes > 0
                            else 0.0
                        )
                        eta = (
                            max(0.0, (last_total_bytes - cur_dl) / speed_bps)
                            if (last_total_bytes > cur_dl and speed_bps > 0)
                            else 0.0
                        )
                        if self.progress_callback:
                            self.progress_callback(
                                cur_dl,
                                last_total_bytes or None,
                                speed_bps,
                                pct,
                                eta,
                            )
                    elif any(
                        kw in ui_joined_low
                        for kw in ("로딩 중", "다운로드 중", "downloading", "decrypting", "복호화")
                    ):
                        # 진행 중 텍스트가 표시되지만 아직 초기 버퍼링 중인 경우 여유 부여
                        if now - last_activity_ts > self.stall_timeout_sec:
                            raise TimeoutError(
                                "Proton Drive 다운로드 응답이 장시간 정체되어 중단되었습니다."
                            )
                    elif now - last_activity_ts > self.stall_timeout_sec:
                        raise TimeoutError(
                            "Proton Drive 다운로드가 시작되지 않거나 응답이 정체되었습니다."
                        )

                    time.sleep(0.5)
        except Exception as e:
            if self._is_stopped:
                return {
                    "status": "paused" if self._is_paused else "cancelled",
                    "downloaded_bytes": 0,
                    "total_bytes": None,
                }
            return {
                "status": "failed",
                "error": str(e),
                "downloaded_bytes": 0,
                "total_bytes": None,
            }
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)


class ProtonDriveResolver(BaseResolver):
    """Proton Drive (drive.proton.me/urls/...) 공개 공유 링크 리졸버."""

    name = "Proton Drive"

    def can_handle(self, url: str) -> bool:
        return is_proton_drive_url(url)

    def resolve(self, url: str, options: dict | None = None) -> dict[str, Any]:
        from ..url_helper import get_candidate_passwords

        opts = options or {}
        normalized_url, token, _fragment, query_pwd = normalize_proton_drive_url(url)

        pwd_candidates = get_candidate_passwords(url, opts)
        if query_pwd and query_pwd not in pwd_candidates:
            pwd_candidates.insert(0, query_pwd)

        proxy = str(opts.get("proxy") or "").strip()
        if not proxy:
            try:
                import config

                proxy = config.get_active_always_proxy(config.load_settings())
            except Exception:
                pass

        logger.info(
            "[Proton Drive] 공개 공유 링크 해석 완료 (token=%s)",
            token,
        )

        return {
            "url": normalized_url,
            "filename": "",
            "source_service": "Proton Drive",
            "source_page_url": normalized_url,
            "options": {
                "proton_url": normalized_url,
                "proton_token": token,
            },
            "task_factory": lambda job, dest_dir, progress_cb: ProtonDriveDownloadTask(
                url=normalized_url,
                dest_dir=dest_dir,
                filename=getattr(job, "filename", "") or "",
                password_candidates=pwd_candidates,
                proxy=proxy,
                progress_callback=progress_cb,
                job_ref=job,
                partial_id=getattr(job, "id", "") or "",
            ),
        }

"""aria2c 기반 HTTP/HTTPS 고속 분할(멀티 커넥션) 다운로드 엔진."""

import collections
import logging
import os
import re
import subprocess
import threading
import uuid
from typing import Any, Callable, Mapping, Optional

from .aria2_manager import get_aria2_path
from .engine import DEFAULT_USER_AGENT, _FINALIZE_LOCK, get_unique_filename, sanitize_filename
from .torrent_engine import parse_aria2_summary_line

from .callbacks import safe_callback
from .process_utils import reap_process

logger = logging.getLogger(__name__)


class Aria2HttpDownloadTask:
    """aria2c 멀티 커넥션을 활용하여 HTTP/HTTPS 파일을 분할 다운로드하는 태스크."""

    def __init__(
        self,
        url: str,
        dest_dir: str,
        filename: str = "",
        partial_id: str = "",
        headers: Mapping[str, Any] | None = None,
        cookies: str | dict | None = None,
        referer: str | None = None,
        split: int = 8,
        progress_callback: Optional[Callable] = None,
        status_callback: Optional[Callable] = None,
        allow_html: bool = False,
        proxy: str | None = None,
    ):
        self.url = url
        self.dest_dir = dest_dir
        self.filename = sanitize_filename(filename) if filename else ""
        self.partial_id = re.sub(r"[^a-zA-Z0-9_-]", "", partial_id)
        self._work_id = self.partial_id or uuid.uuid4().hex
        self._work_dir = os.path.join(dest_dir, f".aria2-{self._work_id}")
        self.headers = dict(headers or {})
        self.cookies = cookies or ""
        self.referer = referer or ""
        self.split = max(1, min(16, split))
        self.progress_callback = safe_callback(progress_callback)
        self.status_callback = safe_callback(status_callback)
        self.allow_html = allow_html
        self.proxy = (proxy or "").strip()

        self._process: Optional[subprocess.Popen] = None
        self._is_stopped = False
        self._is_paused = False
        self._lock = threading.Lock()
        self.final_file_path = ""

    def pause(self):
        """다운로드를 일시중지합니다 (이어받기 파일 보존)."""
        with self._lock:
            self._is_paused = True
            self._is_stopped = True
            if self._process and self._process.poll() is None:
                try:
                    self._process.terminate()
                except Exception:
                    pass

    def stop(self):
        """다운로드를 취소/중지합니다."""
        with self._lock:
            self._is_paused = False
            self._is_stopped = True
            if self._process and self._process.poll() is None:
                try:
                    self._process.terminate()
                except Exception:
                    pass
        # The run thread cleans private files after reaping the process.
        # Deleting while aria2 still writes can corrupt resumable state.

    @staticmethod
    def cleanup_partial(dest_dir: str, partial_id: str):
        """Remove files only inside this job's private aria2 directory."""
        if not partial_id or not re.fullmatch(r"[a-zA-Z0-9_-]+", partial_id):
            return
        folder = os.path.join(dest_dir, f".aria2-{partial_id}")
        if not os.path.isdir(folder) or os.path.islink(folder):
            return
        for entry in os.scandir(folder):
            if entry.is_file(follow_symlinks=False):
                os.remove(entry.path)
        os.rmdir(folder)

    def run(self) -> dict:
        """aria2c 프로세스를 구동하여 고속 분할 다운로드를 수행합니다."""
        with self._lock:
            if self._is_stopped:
                return {
                    "success": False,
                    "status": "paused" if self._is_paused else "cancelled",
                    "message": "다운로드가 시작 전 중지되었습니다.",
                }

        os.makedirs(self.dest_dir, exist_ok=True)
        os.makedirs(self._work_dir, exist_ok=True)

        try:
            aria2_exe = get_aria2_path()
        except Exception as e:
            logger.error(f"aria2c 실행 파일 획득 실패: {e}")
            return {
                "success": False,
                "status": "failed",
                "error": f"aria2c 실행 파일을 찾을 수 없습니다: {e}",
            }

        cmd = [
            aria2_exe,
            f"--dir={self._work_dir}",
            "--summary-interval=1",
            "--console-log-level=notice",
            "--file-allocation=none",
            "--continue=true",
            "--allow-overwrite=true",
            "--auto-file-renaming=false",
            f"--split={self.split}",
            f"--max-connection-per-server={self.split}",
            "--min-split-size=1M",
            "--stream-piece-selector=default",
            f"--user-agent={DEFAULT_USER_AGENT}",
            "--check-certificate=false",
            "--disable-ipv6=true",
        ]

        if self.filename:
            cmd.append(f"--out={self.filename}")

        if self.referer:
            cmd.append(f"--referer={self.referer}")

        if self.proxy and self.proxy.lower().startswith(("http://", "https://")):
            cmd.append(f"--all-proxy={self.proxy}")

        if self.cookies:
            if isinstance(self.cookies, str):
                c_str = self.cookies
            elif isinstance(self.cookies, dict):
                c_str = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            else:
                c_str = ""
            if c_str:
                cmd.append(f"--header=Cookie: {c_str}")

        if self.headers:
            for k, v in self.headers.items():
                k_lower = k.lower()
                if (k_lower == "cookie" and self.cookies) or (
                    k_lower == "referer" and self.referer
                ):
                    continue
                cmd.append(f"--header={k}: {v}")

        cmd.append("--")
        cmd.append(self.url)

        logger.info(
            f"[Aria2HTTP] 고속 분할 다운로드 시작 (분할 수: {self.split}): {self.filename or self.url}"
        )

        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            with self._lock:
                if self._is_stopped:
                    try:
                        self._process.terminate()
                    except Exception:
                        pass
        except Exception as e:
            logger.exception(f"aria2c 프로세스 실행 실패: {e}")
            return {
                "success": False,
                "status": "failed",
                "error": f"aria2c 구동 실패: {e}",
            }

        if not self._process or not self._process.stdout:
            reap_process(self._process)
            return {
                "success": False,
                "status": "failed",
                "error": "aria2c stdout 스트림을 열 수 없습니다.",
            }

        proc_stdout = self._process.stdout
        last_dl_bytes = 0
        last_tot_bytes = 0
        recent_lines = collections.deque(maxlen=15)

        readline_func = getattr(proc_stdout, "readline", None)
        lines_iter = iter(readline_func, "") if callable(readline_func) else proc_stdout

        try:
            for raw_line in lines_iter:
                if self._is_stopped:
                    with self._lock:
                        if self._process and self._process.poll() is None:
                            try:
                                self._process.terminate()
                            except Exception:
                                pass
                    break

                line = str(raw_line).strip()
                if not line:
                    continue
                recent_lines.append(line)

                # 1. 파일명 감지 (FILE: path/filename 또는 Download complete: path)
                if line.startswith("FILE:"):
                    clean_name = re.sub(
                        r"^FILE:\s*(\[MEMORY\])?(\[METADATA\])?", "", line
                    ).strip()
                    extracted_base = os.path.basename(clean_name)
                    if extracted_base and extracted_base != self.filename:
                        # 이미 지정된 유효 파일명이 있고, aria2가 감지한 이름이 [_] ___ 등 ASCII 언더스코어 치환형이면 보존
                        is_ascii_fallback = ("[_]" in extracted_base or "___" in extracted_base) and not ("[_]" in (self.filename or "") or "___" in (self.filename or ""))
                        if not self.filename or (not is_ascii_fallback and "." not in self.filename and "." in extracted_base):
                            self.filename = sanitize_filename(extracted_base)
                            logger.info(f"[Aria2HTTP] 파일명 감지 (FILE): {self.filename}")
                elif "Download complete:" in line:
                    m_comp = re.search(r"Download complete:\s*(.+)$", line)
                    if m_comp:
                        extracted_base = os.path.basename(
                            m_comp.group(1).strip().replace("\\", "/")
                        )
                        if extracted_base and extracted_base != self.filename:
                            is_ascii_fallback = ("[_]" in extracted_base or "___" in extracted_base) and not ("[_]" in (self.filename or "") or "___" in (self.filename or ""))
                            if not self.filename or (not is_ascii_fallback and "." not in self.filename and "." in extracted_base):
                                self.filename = sanitize_filename(extracted_base)
                                logger.info(f"[Aria2HTTP] 파일명 감지 (Complete): {self.filename}")

                # 2. 진행 상태 요약 파싱
                parsed = parse_aria2_summary_line(line)
                if parsed:
                    last_dl_bytes = parsed["dl_bytes"]
                    if parsed["total_bytes"] > 0:
                        last_tot_bytes = parsed["total_bytes"]

                    pct = parsed["progress"]
                    if pct is None and last_tot_bytes > 0:
                        pct = (last_dl_bytes / last_tot_bytes) * 100.0
                    elif pct is None:
                        pct = 0.0

                    if self.progress_callback:
                        self.progress_callback(
                            downloaded_bytes=last_dl_bytes,
                            total_bytes=last_tot_bytes,
                            speed_bps=parsed["speed_bps"],
                            progress=pct,
                            eta_seconds=parsed["eta_seconds"],
                        )

            try:
                proc_stdout.close()
            except Exception:
                pass

            try:
                ret = self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if self._process.poll() is None:
                    try:
                        self._process.kill()
                    except Exception:
                        pass
                ret = self._process.wait(timeout=3)
        except Exception as e:
            logger.exception(f"[Aria2HTTP] 스트림 처리 중 오류: {e}")
            return {"success": False, "status": "failed", "error": str(e)}
        finally:
            reap_process(self._process)
            try:
                proc_stdout.close()
            except (AttributeError, OSError):
                pass

        if self._is_stopped:
            if self._is_paused:
                logger.info(f"[Aria2HTTP] 다운로드 일시중지됨: {self.filename}")
                return {
                    "success": False,
                    "status": "paused",
                    "message": "일시중지되었습니다.",
                    "downloaded_bytes": last_dl_bytes,
                    "total_bytes": last_tot_bytes,
                }
            else:
                logger.info(f"[Aria2HTTP] 다운로드 취소됨: {self.filename}")
                try:
                    self.cleanup_partial(self.dest_dir, self._work_id)
                except OSError as error:
                    logger.warning("aria2 cancellation cleanup failed: %s", error)
                return {
                    "success": False,
                    "status": "cancelled",
                    "message": "다운로드가 취소되었습니다.",
                }

        if ret == 0:
            final_path = (
                os.path.join(self._work_dir, self.filename) if self.filename else ""
            )
            # Only a single completed output in this private directory is
            # unambiguous. A control file means the corresponding file is partial.
            if not final_path or not os.path.isfile(final_path):
                candidates = [
                    entry.path for entry in os.scandir(self._work_dir)
                    if entry.is_file(follow_symlinks=False)
                    and not entry.name.endswith(".aria2")
                    and not os.path.exists(entry.path + ".aria2")
                ]
                if len(candidates) == 1:
                    final_path = candidates[0]
                    self.filename = sanitize_filename(os.path.basename(final_path))

            if not self.filename or not os.path.isfile(final_path) or os.path.exists(final_path + ".aria2"):
                return {
                    "success": False,
                    "status": "failed",
                    "error": "aria2c completed without the expected output file",
                }

            # HTML 응답 감지 (직접 다운로드 링크가 아닌 일반 웹페이지나 안내 페이지인 경우; 강제 다운로드 시 생략)
            is_html = False
            if not self.allow_html:
                lower_name = (self.filename or "").lower()
                if lower_name.endswith((".html", ".htm")):
                    is_html = True
                else:
                    try:
                        with open(final_path, "rb") as f:
                            chunk = f.read(2048).lstrip().lower()
                        if chunk.startswith((b"<!doctype html", b"<html")):
                            is_html = True
                        elif b"<html" in chunk and (
                            b"<head" in chunk
                            or b"<body" in chunk
                            or b"challenges.cloudflare.com" in chunk
                        ):
                            is_html = True
                    except OSError:
                        pass

            if is_html:
                html_sample = ""
                try:
                    with open(final_path, "r", encoding="utf-8", errors="ignore") as f:
                        html_sample = f.read(4096)
                except Exception:
                    pass

                logger.warning(
                    f"[Aria2HTTP] 다운로드 결과물이 웹페이지(HTML)로 감지되어 삭제합니다: {self.filename}"
                )
                try:
                    self.cleanup_partial(self.dest_dir, self._work_id)
                except OSError as err:
                    logger.warning("aria2 cleanup failed for html download: %s", err)

                if (
                    "Too many users" in html_sample
                    or "Quota exceeded" in html_sample
                    or "최근에 너무 많은 사용자" in html_sample
                    or "용량 초과" in html_sample
                ):
                    return {
                        "success": False,
                        "status": "failed",
                        "error": (
                            "Google Drive 일일 다운로드 할당량(24시간)이 초과되어 현재 직접 다운로드할 수 없습니다. "
                            "(최근에 너무 많은 사용자가 이 파일을 보거나 다운로드했습니다.)\n\n"
                            "💡 [자동 해결 방법]:\n"
                            "- 설정 > 외부 플랫폼 연동에서 'Google Drive 공식 API (OAuth 2.0)'를 연결하고 "
                            "'할당량 초과 시 자동 사본 생성'을 켜면 자동으로 내 드라이브 임시 사본 생성 → 다운로드 → 삭제까지 처리됩니다.\n\n"
                            "💡 [수동 방법 - 사본 만들기]:\n"
                            "1. 웹 브라우저에서 본인 구글 계정으로 로그인한 상태로 해당 파일 링크를 엽니다.\n"
                            "2. 메뉴에서 '사본 만들기(Make a copy)'를 실행해 내 드라이브에 사본을 생성합니다.\n"
                            "3. 생성된 사본의 공유 링크를 원격 다운로더에 입력하시면 즉시 다운로드됩니다."
                        ),
                    }
                if (
                    "infected with a virus" in html_sample.lower()
                    or "감염된 파일" in html_sample
                ):
                    return {
                        "success": False,
                        "status": "failed",
                        "error": "Google Drive 파일 다운로드 불가: 구글 바이러스 검사에서 악성 파일로 감지되어 소유자 계정으로만 다운로드가 허용됩니다.",
                    }
                if (
                    "You need access" in html_sample
                    or "액세스 권한 필요" in html_sample
                ):
                    return {
                        "success": False,
                        "status": "failed",
                        "error": "Google Drive 파일 접근 권한이 필요합니다. 공유 설정을 확인하세요.",
                    }

                return {
                    "success": False,
                    "status": "failed",
                    "error": "다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다.",
                }
            with _FINALIZE_LOCK:
                self.filename = get_unique_filename(self.dest_dir, self.filename)
                target = os.path.join(self.dest_dir, self.filename)
                os.replace(final_path, target)
                final_path = target
            try:
                os.rmdir(self._work_dir)
            except OSError:
                pass
            last_tot_bytes = os.path.getsize(final_path)

            self.final_file_path = final_path
            if self.progress_callback:
                self.progress_callback(
                    downloaded_bytes=last_tot_bytes or last_dl_bytes,
                    total_bytes=last_tot_bytes or last_dl_bytes,
                    speed_bps=0.0,
                    progress=100.0,
                    eta_seconds=0,
                )

            logger.info(
                f"[Aria2HTTP] 고속 분할 다운로드 성공 완료: {self.filename} -> {final_path}"
            )
            return {
                "success": True,
                "status": "completed",
                "filename": self.filename,
                "file_path": final_path,
                "total_bytes": last_tot_bytes or last_dl_bytes,
            }
        else:
            err_details = " | ".join(recent_lines) if recent_lines else "내용 없음"
            logger.error(
                f"[Aria2HTTP] aria2c 프로세스가 오류 코드 {ret}로 종료되었습니다. (세부: {err_details})"
            )
            return {
                "success": False,
                "status": "failed",
                "error": f"aria2c 프로세스 종료 오류 (코드 {ret}): {err_details}",
            }

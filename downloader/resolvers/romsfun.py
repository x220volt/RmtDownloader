"""romsfun.com 게임 ROM 다운로드 링크 리졸버."""

import html
import logging
import re
import time
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..engine import sanitize_filename, sanitize_folder_name
from .base import BaseResolver

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
REQUEST_TIMEOUT = 15


def _is_romsfun_host(hostname: str | None) -> bool:
    host = (hostname or "").lower().rstrip(".")
    return host in ("romsfun.com", "www.romsfun.com") or host.endswith(".romsfun.com")


class RomsfunResolver(BaseResolver):
    """Romsfun.com의 게임 소개 및 다운로드 페이지를 해석하여 최신 직링크를 발급하는 리졸버."""

    name: str = "Romsfun"

    def can_handle(self, url: str) -> bool:
        if not url:
            return False
        try:
            parsed = urlparse(url)
            if not _is_romsfun_host(parsed.hostname):
                return False
            path = parsed.path or ""
            return bool(re.search(r"^/download/", path) or re.search(r"^/roms/", path))
        except Exception:
            return False

    def resolve(self, url: str, options: dict | None = None) -> dict:
        parsed = urlparse(url)
        if not _is_romsfun_host(parsed.hostname):
            raise ValueError(f"지원하지 않는 Romsfun URL 형태입니다: {url}")

        session = requests.Session()
        try:
            return self._resolve_with_session(session, url, parsed, options)
        finally:
            session.close()

    def _resolve_with_session(
        self, session: requests.Session, url: str, parsed, options: dict | None
    ) -> dict:
        headers = {
            "User-Agent": USER_AGENT,
            "Referer": url,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        }

        # 1. /roms/<console>/<slug>.html 형태인 경우 -> 내부의 /download/ 링크 탐색
        if "/roms/" in parsed.path:
            logger.info(f"[Romsfun] 게임 상세 페이지에서 다운로드 링크 탐색 중: {url}")
            resp = session.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
            if not resp.ok:
                raise ValueError(
                    f"Romsfun 게임 페이지 접속 실패 (HTTP {resp.status_code}): {url}"
                )

            soup = BeautifulSoup(resp.text, "html.parser")
            dl_link = None
            for a in soup.find_all("a", href=True):
                href_str = str(a.get("href") or "")
                if "/download/" in href_str:
                    dl_link = urljoin(url, href_str)
                    break
            if not dl_link:
                raise ValueError(
                    f"Romsfun 게임 페이지에서 다운로드 링크를 찾을 수 없습니다: {url}"
                )
            logger.info(f"[Romsfun] 다운로드 페이지 링크 발견: {dl_link}")
            url = dl_link
            parsed = urlparse(url)

        # 2. /download/<slug> (하위 번호 없음) 형태인 경우 -> /1, /2 등 하위 다운로드 옵션 탐색
        path = parsed.path.rstrip("/")
        m_sub = re.search(r"/download/[^/]+/(\d+)$", path)
        if not m_sub:
            logger.info(f"[Romsfun] 다운로드 버전 선택 목록 확인 중: {url}")
            resp = session.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
            if resp.status_code == 404:
                raise FileNotFoundError(
                    f"Romsfun 다운로드 페이지를 찾을 수 없습니다 (404): {url}"
                )
            if not resp.ok:
                raise ValueError(
                    f"Romsfun 다운로드 목록 페이지 접속 실패 (HTTP {resp.status_code}): {url}"
                )

            soup = BeautifulSoup(resp.text, "html.parser")
            sub_links: list[tuple[str, str]] = []
            for a in soup.find_all("a", href=True):
                href_str = str(a.get("href") or "")
                full_a = urljoin(url, href_str)
                if re.search(r"/download/[^/]+/\d+", full_a):
                    if not any(item[0] == full_a for item in sub_links):
                        sub_links.append((full_a, a.get_text(strip=True)))

            if sub_links:
                first_url, _first_text = sub_links[0]
                logger.info(
                    f"[Romsfun] {len(sub_links)}개의 다운로드 버전 발견. 첫 번째 버전({first_url}) 해석 시작"
                )
                first_result = self.resolve(first_url, options=options)
                if len(sub_links) > 1:
                    extra_jobs = []
                    for extra_u, extra_t in sub_links[1:]:
                        extra_jobs.append(
                            {
                                "url": extra_u,
                                "filename": "",
                                "options": {"referer": url},
                            }
                        )
                    first_result["extra_jobs"] = extra_jobs
                return first_result

        # 3. /download/<slug>/<num> 개별 다운로드 페이지 처리
        logger.info(f"[Romsfun] 다운로드 페이지 처리 시작: {url}")
        resp = session.get(url, headers=headers, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 404:
            raise FileNotFoundError(
                f"Romsfun 다운로드 페이지를 찾을 수 없습니다 (404): {url}"
            )
        if not resp.ok:
            raise ValueError(
                f"Romsfun 다운로드 페이지 요청 실패 (HTTP {resp.status_code}): {url}"
            )

        soup = BeautifulSoup(resp.text, "html.parser")

        # 게임 제목 및 서브폴더 추출
        raw_title = (
            soup.title.string.strip() if (soup.title and soup.title.string) else ""
        )
        clean_title = re.sub(r"^(?:Download\s+)+", "", raw_title, flags=re.I).strip()
        clean_title = re.sub(r"\s*[-|].*$", "", clean_title).strip()

        container = soup.find(id="download-container")
        ajax_url = "https://romsfun.com/wp-admin/admin-ajax.php"
        countdown_sec = 7
        if container:
            if container.get("data-ajax-url"):
                ajax_url = urljoin(url, str(container["data-ajax-url"]))
            raw_cd = container.get("data-countdown")
            if raw_cd is not None:
                try:
                    countdown_sec = max(0, min(30, int(str(raw_cd).strip())))
                except ValueError:
                    countdown_sec = 7

        def _extract_valid_href(raw_html: str) -> str:
            if not raw_html:
                return ""
            dl_soup = BeautifulSoup(raw_html, "html.parser")
            for a_tag in dl_soup.find_all("a", href=True):
                cand = html.unescape(str(a_tag["href"])).strip()
                if cand.lower().startswith(("http://", "https://")):
                    return cand
            return ""

        fresh_url = ""
        # Romsfun은 AJAX (action=k_get_download)로 1단계 티켓 발급 -> 카운트다운 대기 -> 2단계 티켓 교환으로 직링크를 발급합니다.
        try:
            ajax_headers = dict(headers)
            ajax_headers["Content-Type"] = (
                "application/x-www-form-urlencoded; charset=UTF-8"
            )
            ajax_headers["X-Requested-With"] = "XMLHttpRequest"
            ajax_headers["Referer"] = url

            ajax_resp = session.post(
                ajax_url,
                data={"action": "k_get_download"},
                headers=ajax_headers,
                timeout=REQUEST_TIMEOUT,
            )
            if ajax_resp.ok:
                data = ajax_resp.json()
                payload = data.get("data") if isinstance(data, dict) else None
                if data.get("success") and isinstance(payload, dict):
                    if payload.get("html"):
                        fresh_url = _extract_valid_href(str(payload["html"]))
                        if fresh_url:
                            logger.info("[Romsfun] AJAX를 통한 동적 직링크 발급 성공")
                    elif payload.get("ticket"):
                        ticket = str(payload["ticket"]).strip()
                        wait_s = max(0, countdown_sec)
                        if wait_s > 0:
                            logger.info(
                                "[Romsfun] 2단계 다운로드 티켓 발급 완료 -> %d초 카운트다운 대기 중...",
                                wait_s,
                            )
                            time.sleep(wait_s)
                        for attempt in range(4):
                            step2_resp = session.post(
                                ajax_url,
                                data={"action": "k_get_download", "ticket": ticket},
                                headers=ajax_headers,
                                timeout=REQUEST_TIMEOUT,
                            )
                            if not step2_resp.ok:
                                break
                            step2_data = step2_resp.json()
                            step2_payload = (
                                step2_data.get("data")
                                if isinstance(step2_data, dict)
                                else None
                            )
                            if (
                                step2_data.get("success")
                                and isinstance(step2_payload, dict)
                                and step2_payload.get("html")
                            ):
                                fresh_url = _extract_valid_href(str(step2_payload["html"]))
                                if fresh_url:
                                    logger.info("[Romsfun] 2단계 티켓 교환으로 직링크 발급 성공")
                                    break
                            if (
                                isinstance(step2_payload, dict)
                                and step2_payload.get("code") == "too_early"
                                and attempt < 3
                            ):
                                extra_wait = max(
                                    1, min(10, int(step2_payload.get("wait_left") or 1))
                                )
                                logger.info(
                                    "[Romsfun] 서버 대기 시간 미충족(too_early) -> %d초 추가 대기 후 재시도 (%d/3)",
                                    extra_wait,
                                    attempt + 1,
                                )
                                time.sleep(extra_wait)
                                continue
                            break
        except Exception as e:
            logger.warning(
                f"[Romsfun] AJAX 직링크 발급 예외 (초기 HTML 링크로 대체 시도): {e}"
            )

        # AJAX 발급 실패 시 초기 HTML에 렌더링된 유효한 http(s) 링크로 대체 ('#' 플레이스홀더 제외)
        if not fresh_url:
            dl_link_tag = soup.find(id="download-link")
            if dl_link_tag and dl_link_tag.get("href"):
                cand = html.unescape(str(dl_link_tag["href"])).strip()
                if cand.lower().startswith(("http://", "https://")):
                    fresh_url = cand

        if not fresh_url:
            raise ValueError(f"Romsfun 다운로드 직링크를 추출할 수 없습니다: {url}")

        # 파일명 추출 (URL 경로의 마지막 파일명)
        filename = ""
        parsed_dl = urlparse(fresh_url)
        path_leaf = unquote(parsed_dl.path).split("/")[-1].strip()
        if path_leaf and "." in path_leaf:
            filename = sanitize_filename(path_leaf)

        if not filename and clean_title:
            filename = sanitize_filename(f"{clean_title}.zip")

        logger.info(f"[Romsfun] 직링크 해석 완료: {filename} -> {fresh_url[:60]}...")
        return {
            "url": fresh_url,
            "filename": filename,
            "source_service": self.name,
            "headers": {
                "User-Agent": USER_AGENT,
                "Referer": url,
            },
            "subfolder": sanitize_folder_name(clean_title) if clean_title else "",
            "article_title": clean_title,
        }

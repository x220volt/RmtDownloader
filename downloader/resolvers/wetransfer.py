"""WeTransfer (we.tl / wetransfer.com) 파일 다운로드 링크 리졸버."""

import json
import logging
import re
from typing import Any, Optional
from urllib.parse import unquote, urlparse

import requests

from ..engine import fix_mojibake
from .base import BaseResolver

logger = logging.getLogger(__name__)

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def _is_wetransfer_short_host(hostname: Optional[str]) -> bool:
    host = (hostname or "").strip().lower()
    return host in ("we.tl", "www.we.tl")


def _is_wetransfer_main_host(hostname: Optional[str]) -> bool:
    host = (hostname or "").strip().lower()
    return host in ("wetransfer.com", "www.wetransfer.com")


def _is_wetransfer_direct_host(hostname: Optional[str]) -> bool:
    host = (hostname or "").strip().lower()
    return host == "download.wetransfer.com" or host.endswith(".wetransfer.com") and host.startswith("download")


def _parse_wetransfer_download_path(path: str) -> tuple[str, str, str]:
    """`/downloads/{transfer_id}/{security_hash}` 또는
    `/downloads/{transfer_id}/{recipient_id}/{security_hash}` 경로를 파싱합니다.
    """
    parts = [p for p in (path or "").split("/") if p]
    if len(parts) < 3 or parts[0].lower() != "downloads":
        return "", "", ""
    if len(parts) >= 4:
        return parts[1], parts[2], parts[3]
    return parts[1], "", parts[2]


def _extract_next_data_metadata(html: str) -> dict[str, Any]:
    """WeTransfer 다운로드 페이지 HTML의 __NEXT_DATA__에서 메타데이터를 추출합니다."""
    if not html:
        return {}
    m = re.search(
        r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
        html,
        re.S | re.I,
    )
    if not m:
        return {}
    try:
        payload = json.loads(m.group(1))
    except Exception:
        return {}
    page_props = ((payload.get("props") or {}).get("pageProps")) or {}
    meta = page_props.get("metadata") or page_props.get("transfer") or {}
    return meta if isinstance(meta, dict) else {}


def _extract_filename_from_direct_url(direct_url: str, fallback: str = "") -> str:
    try:
        path = unquote(urlparse(direct_url).path or "")
        tail = path.rstrip("/").rsplit("/", 1)[-1]
        if tail:
            return fix_mojibake(tail)
    except Exception:
        pass
    return fallback


class WeTransferResolver(BaseResolver):
    """WeTransfer (we.tl / wetransfer.com) 공유 링크에서 직링크를 추출하는 리졸버."""

    name: str = "WeTransfer"

    def can_handle(self, url: str) -> bool:
        try:
            parsed = urlparse((url or "").strip())
            host = (parsed.hostname or "").lower()
            path = parsed.path or ""
            if _is_wetransfer_short_host(host):
                return bool(re.match(r"^/t-[A-Za-z0-9_-]+/?$", path))
            if _is_wetransfer_main_host(host):
                tid, _, shash = _parse_wetransfer_download_path(path)
                return bool(tid and shash)
            if _is_wetransfer_direct_host(host):
                return len([p for p in path.split("/") if p]) >= 2
            return False
        except Exception:
            return False

    def _collect_password_candidates(self, options: dict[str, Any]) -> list[str]:
        candidates: list[str] = []
        seen: set[str] = set()

        def _add(val: Any) -> None:
            if not isinstance(val, str):
                return
            pw = val.strip()
            if pw and pw not in seen:
                seen.add(pw)
                candidates.append(pw)

        _add(options.get("password"))
        _add(options.get("wetransfer_password"))

        auto_pws = options.get("auto_passwords")
        if isinstance(auto_pws, list):
            for pw in auto_pws:
                _add(pw)
        elif isinstance(auto_pws, str):
            for line in auto_pws.splitlines():
                _add(line)

        try:
            from config import load_settings

            cfg_pws = load_settings().get("auto_passwords") or []
            if isinstance(cfg_pws, list):
                for pw in cfg_pws:
                    _add(pw)
            elif isinstance(cfg_pws, str):
                for line in cfg_pws.splitlines():
                    _add(line)
        except Exception:
            pass

        return candidates

    def resolve(self, url: str, options: Optional[dict] = None) -> dict:
        opts = options or {}
        clean_url = (url or "").strip()
        parsed = urlparse(clean_url)
        host = (parsed.hostname or "").lower()

        # 1. 이미 발급된 download.wetransfer.com 직링크인 경우 즉시 반환
        if _is_wetransfer_direct_host(host):
            fname = _extract_filename_from_direct_url(clean_url, "wetransfer_download.zip")
            return {
                "url": clean_url,
                "filename": fname,
                "file_size": None,
                "headers": {
                    "User-Agent": _DEFAULT_UA,
                    "Referer": "https://wetransfer.com/",
                },
                "source_service": self.name,
                "source_page_url": "https://wetransfer.com/",
            }

        session = requests.Session()
        session.headers.update({"User-Agent": _DEFAULT_UA})
        proxy_url = (opts.get("proxy") or "").strip()
        if proxy_url:
            session.proxies = {"http": proxy_url, "https": proxy_url}

        logger.info("[WeTransfer] 공유 페이지 조회 시작: %s", clean_url)
        resp = session.get(clean_url, allow_redirects=True, timeout=20)
        if resp.status_code in (404, 410):
            raise FileNotFoundError(f"WeTransfer 링크를 찾을 수 없거나 만료되었습니다 ({resp.status_code}): {clean_url}")
        resp.raise_for_status()

        final_url = resp.url or clean_url
        final_parsed = urlparse(final_url)
        transfer_id, recipient_id, security_hash = _parse_wetransfer_download_path(
            final_parsed.path or ""
        )
        if not transfer_id or not security_hash:
            raise FileNotFoundError(
                f"WeTransfer 링크가 만료되었거나 유효한 다운로드 경로를 찾을 수 없습니다: {final_url}"
            )

        meta = _extract_next_data_metadata(resp.text or "")
        state = str(meta.get("state") or "").strip().lower()
        if state in ("expired", "deleted", "revoked", "removed"):
            raise FileNotFoundError(
                f"WeTransfer 전송이 만료되었거나 삭제되었습니다 (상태: {state}): {clean_url}"
            )

        meta_filename = ""
        for key in ("display_name", "title", "name"):
            val = meta.get(key)
            if isinstance(val, str) and val.strip():
                meta_filename = fix_mojibake(val.strip())
                break
        if not meta_filename and isinstance(meta.get("items"), list) and len(meta["items"]) == 1:
            item0 = meta["items"][0]
            if isinstance(item0, dict) and item0.get("name"):
                meta_filename = fix_mojibake(str(item0["name"]).strip())

        meta_size = meta.get("size")
        file_size = int(meta_size) if isinstance(meta_size, (int, float)) and meta_size > 0 else None

        api_url = f"https://wetransfer.com/api/v4/transfers/{transfer_id}/download"
        api_headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": "https://wetransfer.com",
            "Referer": final_url,
            "X-Requested-With": "XMLHttpRequest",
        }
        csrf_match = re.search(r'name="csrf-token"\s+content="([^"]+)"', resp.text or "")
        if csrf_match:
            api_headers["X-CSRF-Token"] = csrf_match.group(1)

        base_payload: dict[str, Any] = {
            "intent": "entire_transfer",
            "security_hash": security_hash,
        }
        if recipient_id:
            base_payload["recipient_id"] = recipient_id

        pw_candidates = self._collect_password_candidates(opts)
        need_pw = bool(meta.get("password_protected") or meta.get("is_password_protected"))

        def _request_direct_link(password: Optional[str] = None) -> tuple[int, dict[str, Any], str]:
            payload = dict(base_payload)
            if password:
                payload["password"] = password
            r = session.post(api_url, json=payload, headers=api_headers, timeout=20)
            try:
                body = r.json() if r.content else {}
            except Exception:
                body = {}
            return r.status_code, (body if isinstance(body, dict) else {}), (r.text or "")

        direct_link = ""
        last_status = 0
        last_msg = ""

        if not need_pw:
            status_code, data, raw_text = _request_direct_link(None)
            last_status = status_code
            last_msg = str(data.get("message") or data.get("error") or raw_text[:200]).strip()
            if status_code == 200 and data.get("direct_link"):
                direct_link = str(data["direct_link"]).strip()
            elif status_code in (404, 410):
                raise FileNotFoundError(
                    f"WeTransfer 파일이 만료되었거나 삭제되었습니다 ({status_code}): {clean_url}"
                )
            elif status_code in (401, 403) or "password" in last_msg.lower():
                need_pw = True

        if not direct_link and need_pw:
            if not pw_candidates:
                raise ValueError(
                    "이 WeTransfer 링크는 비밀번호가 필요합니다. 비밀번호를 입력하거나 자동 비밀번호 목록에 등록해 주세요."
                )
            for idx, cand in enumerate(pw_candidates, start=1):
                logger.info(
                    "[WeTransfer] 비밀번호 인증 시도 (%d/%d): %s",
                    idx,
                    len(pw_candidates),
                    transfer_id[:12],
                )
                status_code, data, raw_text = _request_direct_link(cand)
                last_status = status_code
                last_msg = str(data.get("message") or data.get("error") or raw_text[:200]).strip()
                if status_code == 200 and data.get("direct_link"):
                    direct_link = str(data["direct_link"]).strip()
                    logger.info("[WeTransfer] 비밀번호 인증 성공")
                    break
            if not direct_link:
                raise ValueError(
                    f"WeTransfer 비밀번호 인증에 실패했습니다 ({len(pw_candidates)}개 후보 시도): {last_msg or f'HTTP {last_status}'}"
                )

        if not direct_link:
            raise RuntimeError(
                f"WeTransfer 직링크 발급에 실패했습니다 (HTTP {last_status}): {last_msg or 'direct_link 누락'}"
            )

        filename = (
            meta_filename
            or _extract_filename_from_direct_url(direct_link)
            or f"wetransfer_{transfer_id[:8]}.zip"
        )
        logger.info("[WeTransfer] 직링크 발급 성공: %s", filename)
        return {
            "url": direct_link,
            "filename": filename,
            "file_size": file_size,
            "headers": {
                "User-Agent": _DEFAULT_UA,
                "Referer": "https://wetransfer.com/",
            },
            "source_service": self.name,
            "source_page_url": final_url,
        }

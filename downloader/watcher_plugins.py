"""JSON 선언형 자동 다운로드 감시 플러그인 엔진 및 매니저.

임의의 Python 코드를 실행하지 않고 순수 JSON 명세만으로 게시판·API·RSS 등을
주기적으로 감시하고 신규 게시글의 다운로드 링크를 자동으로 수집합니다.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from config import CONFIG_DIR, get_outbound_proxy, load_settings
from downloader.engine import fix_mojibake, sanitize_folder_name
from downloader.kone_watcher import (
    B64_URL_REGEX,
    extract_kone_ssr_strings_from_soup,
)
from downloader.storage import atomic_write_json
from downloader.url_helper import (
    decode_base64_string,
    is_shortened_url,
    parse_download_candidates,
    unshorten_url,
)

logger = logging.getLogger("remote_downloader.watcher_plugins")

PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
VALID_LIST_PARSERS = {"html", "json_api", "rss", "regex"}
VALID_DETAIL_PARSERS = {"html", "rsc_tlv", "json_api", "regex", "browser", "none"}
MAX_SEEN_CACHE = 1000
MAX_RECENT_LOGS = 50

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def get_bundled_templates_dir() -> Path:
    """앱에 포함된 공식 레퍼런스 플러그인 템플릿 폴더 경로를 반환합니다."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "watcher_plugin_templates"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent.parent / "watcher_plugin_templates"


def validate_plugin_manifest(manifest: Any) -> tuple[bool, str]:
    """JSON 워처 플러그인 명세의 구조와 필수 필드를 검증합니다."""
    if not isinstance(manifest, dict):
        return False, "플러그인 JSON은 최상위 객체({ ... })여야 합니다."

    plugin_id = str(manifest.get("id") or "").strip()
    if not PLUGIN_ID_RE.match(plugin_id):
        return (
            False,
            "id는 소문자 영문/숫자/하이픈/밑줄로 이루어진 2~48자 문자열이어야 합니다. (예: my_board)",
        )

    name = str(manifest.get("name") or "").strip()
    if not name:
        return False, "플러그인 이름(name)이 필요합니다."

    list_cfg = manifest.get("list")
    if not isinstance(list_cfg, dict):
        return False, "목록 파서 설정(list 객체)이 필요합니다."

    list_parser = str(list_cfg.get("parser") or "").strip().lower()
    if list_parser not in VALID_LIST_PARSERS:
        return (
            False,
            f"지원하지 않는 list.parser 값입니다: '{list_parser}' (지원: {', '.join(sorted(VALID_LIST_PARSERS))})",
        )

    if list_parser == "html":
        if not (list_cfg.get("item_selector") or list_cfg.get("link_regex")):
            return (
                False,
                "html 목록 파서는 item_selector 또는 link_regex 중 하나 이상이 필요합니다.",
            )
    elif list_parser == "json_api":
        if not list_cfg.get("id_field"):
            return False, "json_api 목록 파서는 id_field가 필요합니다."
    elif list_parser == "regex":
        pattern = str(list_cfg.get("pattern") or "")
        if not pattern:
            return False, "regex 목록 파서는 pattern 정규식이 필요합니다."
        try:
            re.compile(pattern)
        except re.error as e:
            return False, f"list.pattern 정규식 오류: {e}"

    detail_cfg = manifest.get("detail")
    if detail_cfg is not None:
        if not isinstance(detail_cfg, dict):
            return False, "detail 필드는 객체여야 합니다."
        detail_parser = str(detail_cfg.get("parser") or "html").strip().lower()
        if detail_parser not in VALID_DETAIL_PARSERS:
            return (
                False,
                f"지원하지 않는 detail.parser 값입니다: '{detail_parser}' (지원: {', '.join(sorted(VALID_DETAIL_PARSERS))})",
            )
        if detail_parser == "regex":
            dpat = str(detail_cfg.get("pattern") or "")
            if not dpat:
                return False, "detail.parser가 regex일 때 detail.pattern이 필요합니다."
            try:
                re.compile(dpat)
            except re.error as e:
                return False, f"detail.pattern 정규식 오류: {e}"

    schema = manifest.get("settings_schema")
    if schema is not None:
        if not isinstance(schema, list):
            return False, "settings_schema는 배열이어야 합니다."
        for item in schema:
            if not isinstance(item, dict) or not str(item.get("key") or "").strip():
                return False, "settings_schema 각 항목에는 key가 필요합니다."

    return True, ""


def render_template_str(template: str, variables: dict[str, Any]) -> str:
    """`{{key}}` 플레이스홀더를 안전하게 치환합니다."""
    if not template or "{{" not in template:
        return template

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        val = variables.get(key)
        return "" if val is None else str(val)

    return TEMPLATE_VAR_RE.sub(_replace, template)


def _get_nested_path(obj: Any, path: str) -> Any:
    """점(`.`) 표기 경로로 dict/list 내부 값을 안전하게 조회합니다."""
    if not path:
        return obj
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list):
            try:
                idx = int(part)
                cur = cur[idx] if 0 <= idx < len(cur) else None
            except ValueError:
                return None
        else:
            return None
    return cur


def _split_keywords(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip().lower() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [x.strip().lower() for x in raw.split(",") if x.strip()]
    return []


def _default_config_from_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    default_base = sanitize_folder_name(
        str(manifest.get("name") or manifest.get("id") or "").strip()
    )
    cfg: dict[str, Any] = {
        "enabled": False,
        "board_url": "",
        "interval_sec": 180,
        "max_posts_per_check": 0,
        "base_subfolder": default_base,
        "subfolder": True,
        "include_keywords": "",
        "exclude_keywords": "",
        "file_include_keywords": "",
        "file_exclude_keywords": "",
    }
    for field in manifest.get("settings_schema") or []:
        if not isinstance(field, dict):
            continue
        key = str(field.get("key") or "").strip()
        if not key:
            continue
        if "default" in field:
            cfg[key] = field["default"]
        elif key not in cfg:
            ftype = str(field.get("type") or "text")
            if ftype == "checkbox":
                cfg[key] = False
            elif ftype == "number":
                cfg[key] = 0
            else:
                cfg[key] = ""
    return cfg


IGNORED_LINK_DOMAINS = (
    "mittere.io",
    "turnstile",
    "sentry.io",
    "cloudflare",
    "youtu.be",
    "youtube.com",
    "twitch.tv",
    "chzzk.naver.com",
    "namu.wiki",
    "x.com",
    "twitter.com",
    "discord.gg",
    "discord.com",
    "store.steampowered.com",
    "steamcommunity.com",
)


def _extract_links_from_text_blob(
    text: str,
    *,
    source_url: str = "",
    decode_base64: bool = True,
    unshorten_urls: bool = True,
    only_downloadable: bool = True,
) -> list[dict[str, Any]]:
    """텍스트에서 일반 링크 및 Base64 인코딩 링크를 추출해 실제 다운로드 가능한 후보만 반환합니다."""
    if not text:
        return []

    candidates: list[dict[str, Any]] = []
    seen_b64_tokens: set[str] = set()
    if decode_base64:
        for b64_m in B64_URL_REGEX.finditer(text):
            tok = b64_m.group(0)
            if "=" in tok:
                tok = tok[: tok.rfind("=") + 1]
            if tok in seen_b64_tokens:
                continue
            seen_b64_tokens.add(tok)
            decoded = decode_base64_string(tok)
            if decoded and decoded != tok and (
                "http://" in decoded or "https://" in decoded or "magnet:" in decoded
            ):
                candidates.extend(parse_download_candidates(decoded))
        plain_text = B64_URL_REGEX.sub(" ", text)
    else:
        plain_text = text

    candidates.extend(parse_download_candidates(plain_text))

    source_host = (urlparse(source_url).hostname or "").lower() if source_url else ""
    if only_downloadable:
        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.webpage import (
            _has_downloadable_extension,
            _is_image_url_or_name,
        )

        specialized_resolvers = [
            r
            for r in default_dispatcher.resolvers
            if r.name not in ("WebPage Post", "Direct Link")
        ]
    else:
        specialized_resolvers = []
        _has_downloadable_extension = None
        _is_image_url_or_name = None

    resolved: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for c in candidates:
        u = str(c.get("url") or "").strip() if isinstance(c, dict) else ""
        if not u:
            continue
        if unshorten_urls and is_shortened_url(u):
            try:
                u = unshorten_url(u) or u
            except Exception:
                pass
        if u in seen_urls:
            continue

        from downloader.url_helper import is_ignored_url

        if is_ignored_url(u):
            continue

        u_lower = u.lower()
        host = (urlparse(u).hostname or "").lower()
        # 게시글 자체 도메인(네비게이션/사이드바/카테고리/페이지네이션 링크)은 다운로드 대상에서 제외
        if source_host and (host == source_host or host.endswith("." + source_host)):
            if not (_has_downloadable_extension and _has_downloadable_extension(u)):
                continue
        if any(
            host == ig
            or host.endswith("." + ig)
            or (ig in ("turnstile", "cloudflare") and ig in u_lower)
            for ig in IGNORED_LINK_DOMAINS
        ):
            continue

        if only_downloadable:
            if _is_image_url_or_name and _is_image_url_or_name(u):
                continue
            is_supported_cloud = u_lower.startswith("magnet:") or any(
                r.can_handle(u) for r in specialized_resolvers
            )
            if not is_supported_cloud and not (
                _has_downloadable_extension and _has_downloadable_extension(u)
            ):
                continue

        seen_urls.add(u)
        item = dict(c)
        item["url"] = u
        resolved.append(item)
    return resolved


class PluginWatcherInstance:
    """단일 JSON 워처 플러그인의 감시 루프·상태·파싱을 담당하는 실행 인스턴스."""

    def __init__(
        self,
        manifest: dict[str, Any],
        config_getter: Callable[[], dict[str, Any]],
        download_manager: Any,
        state_dir: Path,
        on_new_jobs_callback: Callable[[list[dict[str, Any]]], None] | None = None,
    ):
        self.manifest = copy.deepcopy(manifest)
        self.plugin_id: str = str(manifest["id"]).strip()
        self.config_getter = config_getter
        self.download_manager = download_manager
        self.state_dir = state_dir
        self.on_new_jobs_callback = on_new_jobs_callback

        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._running = False
        self._is_checking = False

        self._seen_posts: dict[str, None] = {}
        self._last_check_time: float = 0.0
        self._next_check_time: float = 0.0
        self._progress: dict[str, Any] = {}
        self._recent_logs: list[dict[str, Any]] = []
        self._last_checked_post: dict[str, Any] | None = None
        self._last_status: dict[str, Any] = {
            "status": "idle",
            "last_check_time": None,
            "new_posts_count": 0,
            "downloads_added": 0,
            "message": "대기 중",
        }
        self._load_state()

    def _state_file(self) -> Path:
        return self.state_dir / f"{self.plugin_id}.json"

    def _load_state(self) -> None:
        sf = self._state_file()
        if not sf.exists():
            return
        try:
            with open(sf, encoding="utf-8") as f:
                state = json.load(f)
            if not isinstance(state, dict):
                return
            seen = state.get("seen_posts")
            if isinstance(seen, list):
                self._seen_posts = {str(k): None for k in seen if k}
            last_post = state.get("last_checked_post")
            if isinstance(last_post, dict):
                self._last_checked_post = dict(last_post)
            logs = state.get("recent_logs")
            if isinstance(logs, list):
                self._recent_logs = [dict(x) for x in logs[-MAX_RECENT_LOGS:] if isinstance(x, dict)]
            if isinstance(state.get("last_check_time"), (int, float)):
                self._last_check_time = float(state["last_check_time"])
            if isinstance(state.get("last_status"), dict):
                self._last_status = dict(state["last_status"])
        except Exception as e:
            logger.warning("[%s] 플러그인 상태 파일 로드 실패: %s", self.plugin_id, e)

    def _save_state(self) -> None:
        with self._lock:
            if len(self._seen_posts) > MAX_SEEN_CACHE:
                keys = list(self._seen_posts.keys())[-MAX_SEEN_CACHE:]
                self._seen_posts = {k: None for k in keys}
            payload = {
                "seen_posts": list(self._seen_posts.keys()),
                "last_checked_post": self._last_checked_post,
                "recent_logs": self._recent_logs[-MAX_RECENT_LOGS:],
                "last_check_time": self._last_check_time,
                "last_status": self._last_status,
            }
            try:
                self.state_dir.mkdir(parents=True, exist_ok=True)
                atomic_write_json(self._state_file(), payload)
            except Exception as e:
                logger.warning("[%s] 플러그인 상태 파일 저장 실패: %s", self.plugin_id, e)

    def _add_log(self, entry: dict[str, Any]) -> None:
        with self._lock:
            if "title" in entry:
                entry["title"] = fix_mojibake(str(entry["title"]))
            pid = entry.get("id")
            if pid:
                self._recent_logs = [x for x in self._recent_logs if x.get("id") != pid]
            self._recent_logs.append(entry)
            if len(self._recent_logs) > MAX_RECENT_LOGS:
                self._recent_logs = self._recent_logs[-MAX_RECENT_LOGS:]

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._stop_event = threading.Event()
            self._thread = threading.Thread(
                target=self._run_loop,
                name=f"WatcherPlugin-{self.plugin_id}",
                daemon=True,
            )
            self._thread.start()
            logger.info("[%s] 자동 감시 플러그인 시작됨", self.plugin_id)

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
            stop_event = self._stop_event
            stop_event.set()
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive():
            thread.join(timeout=5)
        logger.info("[%s] 자동 감시 플러그인 중지됨", self.plugin_id)

    def restart(self) -> None:
        self.stop()
        cfg = self.config_getter()
        if cfg.get("enabled", False):
            self.start()

    def _run_loop(self) -> None:
        stop_event = self._stop_event
        with self._lock:
            self._next_check_time = time.time() + 4.0
        if stop_event.wait(timeout=4):
            with self._lock:
                self._next_check_time = 0.0
            return
        while not stop_event.is_set():
            cfg = self.config_getter()
            if not cfg.get("enabled", False):
                with self._lock:
                    self._next_check_time = 0.0
                if stop_event.wait(timeout=10):
                    break
                continue
            with self._lock:
                self._next_check_time = 0.0
            try:
                self.check_board(is_manual=False)
            except Exception as e:
                logger.error("[%s] 감시 루프 오류: %s", self.plugin_id, e, exc_info=True)
            interval = max(30, min(86400, int(cfg.get("interval_sec") or 180)))
            with self._lock:
                self._next_check_time = time.time() + interval
            if stop_event.wait(timeout=interval):
                break
        with self._lock:
            self._next_check_time = 0.0

    def _build_headers(self, cfg: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, str]:
        headers: dict[str, str] = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        fetch_cfg = self.manifest.get("fetch") or {}
        if isinstance(fetch_cfg.get("headers"), dict):
            for k, v in fetch_cfg["headers"].items():
                rendered = render_template_str(str(v), cfg).strip()
                if rendered:
                    headers[str(k)] = rendered
        if isinstance(extra, dict):
            for k, v in extra.items():
                rendered = render_template_str(str(v), cfg).strip()
                if rendered:
                    headers[str(k)] = rendered
        cookie_val = str(cfg.get("cookie") or "").strip()
        if cookie_val:
            cookie_val = re.sub(r"^\s*cookie\s*:\s*", "", cookie_val, flags=re.IGNORECASE).strip()
        if cookie_val and "Cookie" not in headers:
            headers["Cookie"] = cookie_val
        return headers

    def _http_get_text(self, url: str, headers: dict[str, str], timeout: int = 15) -> tuple[int, str, bytes]:
        try:
            res = requests.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as direct_err:
            proxy_url = ""
            try:
                proxy_url = get_outbound_proxy(load_settings())
            except Exception:
                proxy_url = ""
            if not proxy_url:
                raise
            logger.info(
                "[%s] 직접 접속 실패(%s) -> 아웃바운드 프록시로 재시도: %s",
                self.plugin_id,
                type(direct_err).__name__,
                url,
            )
            res = requests.get(
                url,
                headers=headers,
                timeout=max(timeout, 20),
                proxies={"http": proxy_url, "https": proxy_url},
            )
        raw = getattr(res, "content", b"") or b""
        if isinstance(raw, (bytes, bytearray)) and raw:
            text = bytes(raw).decode("utf-8", errors="replace")
        else:
            res.encoding = "utf-8"
            text = res.text or ""
        return int(res.status_code), text, bytes(raw) if isinstance(raw, (bytes, bytearray)) else b""

    def fetch_posts(self, config_override: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], str]:
        """게시판/API/RSS에서 게시글 목록을 가져와 표준 구조로 파싱합니다."""
        cfg = dict(self.config_getter())
        if config_override:
            cfg.update(config_override)

        fetch_cfg = self.manifest.get("fetch") or {}
        url_template = str(fetch_cfg.get("url") or "{{board_url}}")
        target_url = render_template_str(url_template, cfg).strip()
        if not target_url:
            return [], "감시할 URL(board_url)이 비어 있습니다."

        headers = self._build_headers(cfg)
        timeout = max(5, min(60, int(fetch_cfg.get("timeout_sec") or 15)))
        status_code, text, _raw = self._http_get_text(target_url, headers, timeout=timeout)
        if status_code != 200:
            return [], f"게시판 접속 실패 (HTTP {status_code})"

        list_cfg = self.manifest.get("list") or {}
        parser_type = str(list_cfg.get("parser") or "html").lower()

        if parser_type == "html":
            posts = self._parse_list_html(text, target_url, list_cfg)
        elif parser_type == "json_api":
            posts = self._parse_list_json(text, target_url, list_cfg, cfg)
        elif parser_type == "rss":
            posts = self._parse_list_rss(text, target_url, list_cfg)
        elif parser_type == "regex":
            posts = self._parse_list_regex(text, target_url, list_cfg)
        else:
            return [], f"지원하지 않는 목록 파서: {parser_type}"

        return posts, ""

    def _is_notice_post(self, title: str, category: str, list_cfg: dict[str, Any]) -> bool:
        notice_cats = {
            str(x).strip().lower()
            for x in (list_cfg.get("notice_categories") or ["공지", "notice"])
            if str(x).strip()
        }
        notice_prefixes = [
            str(x).strip()
            for x in (list_cfg.get("notice_title_prefixes") or ["[공지]", "[Notice]"])
            if str(x).strip()
        ]
        if category and category.strip().lower() in notice_cats:
            return True
        for pref in notice_prefixes:
            if title.startswith(pref):
                return True
        return False

    def _parse_list_html(
        self, html_text: str, base_url: str, list_cfg: dict[str, Any]
    ) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html_text, "html.parser")
        item_selector = str(list_cfg.get("item_selector") or "").strip()
        link_selector = str(list_cfg.get("link_selector") or "a").strip()
        link_regex_str = str(list_cfg.get("link_regex") or "").strip()
        link_re = re.compile(link_regex_str) if link_regex_str else None
        id_regex_str = str(list_cfg.get("id_regex") or "").strip()
        id_re = re.compile(id_regex_str) if id_regex_str else link_re
        id_attr = str(list_cfg.get("id_attr") or "").strip()
        title_selector = str(list_cfg.get("title_selector") or "").strip()
        title_attr = str(list_cfg.get("title_attr") or "").strip()
        category_selector = str(list_cfg.get("category_selector") or "").strip()
        time_selector = str(list_cfg.get("time_selector") or "").strip()

        posts: list[dict[str, Any]] = []
        seen_in_page: set[str] = set()

        if item_selector:
            elements = soup.select(item_selector)
        elif link_re is not None:
            elements = soup.find_all("a", href=link_re)
        else:
            elements = []

        for el in elements:
            link_el = el if el.name == "a" else (el.select_one(link_selector) if link_selector else el.find("a"))
            if not link_el:
                continue
            raw_href = link_el.get("href")
            if not isinstance(raw_href, str) or not raw_href.strip():
                continue
            href = raw_href.strip()
            if link_re is not None and not link_re.search(href):
                continue

            full_url = urljoin(base_url, href)

            post_id = ""
            if id_attr and el.get(id_attr):
                post_id = str(el.get(id_attr)).strip()
            elif id_attr and link_el.get(id_attr):
                post_id = str(link_el.get(id_attr)).strip()
            if not post_id and id_re is not None:
                m = id_re.search(href) or id_re.search(full_url)
                if m:
                    post_id = m.group(1) if m.lastindex and m.lastindex >= 1 else m.group(0)
            if not post_id:
                post_id = full_url
            if post_id in seen_in_page:
                continue

            title = ""
            if title_selector:
                t_el = el.select_one(title_selector)
                if t_el:
                    if title_attr and t_el.get(title_attr):
                        title = str(t_el.get(title_attr)).strip()
                    else:
                        title = t_el.get_text(separator=" ", strip=True)
            if not title and title_attr:
                t_el2 = el.select_one(f"[{title_attr}]")
                if t_el2 and t_el2.get(title_attr):
                    title = str(t_el2.get(title_attr)).strip()
                elif link_el.get(title_attr):
                    title = str(link_el.get(title_attr)).strip()
            if not title:
                title = link_el.get_text(separator=" ", strip=True)
            title = fix_mojibake(title)
            if not title and bool(list_cfg.get("skip_empty_title", False)):
                continue
            seen_in_page.add(post_id)
            title = title or f"{self.plugin_id}_{post_id}"

            category = ""
            if category_selector:
                c_el = el.select_one(category_selector)
                if c_el:
                    category = fix_mojibake(c_el.get_text(separator=" ", strip=True))
            elif el.name == "a":
                # Kone.gg style anchor with pipe-separated parts
                parts = [
                    fix_mojibake(p.strip())
                    for p in el.get_text(separator="|", strip=True).split("|")
                    if p.strip()
                ]
                if parts and parts[0] != title and len(parts[0]) <= 10:
                    category = parts[0]

            post_time = ""
            if time_selector:
                tm_el = el.select_one(time_selector)
                if tm_el:
                    post_time = fix_mojibake(tm_el.get_text(separator=" ", strip=True))

            posts.append(
                {
                    "id": post_id,
                    "url": full_url,
                    "title": title,
                    "category": category,
                    "post_time": post_time,
                    "is_notice": self._is_notice_post(title, category, list_cfg),
                }
            )
        return posts

    def _parse_list_json(
        self,
        json_text: str,
        base_url: str,
        list_cfg: dict[str, Any],
        cfg: dict[str, Any],
    ) -> list[dict[str, Any]]:
        data = json.loads(json_text)
        items_path = str(list_cfg.get("items_path") or "").strip()
        items = _get_nested_path(data, items_path) if items_path else data
        if not isinstance(items, list):
            return []

        id_field = str(list_cfg.get("id_field") or "id")
        title_field = str(list_cfg.get("title_field") or "title")
        url_field = str(list_cfg.get("url_field") or "url")
        url_template = str(list_cfg.get("url_template") or "")
        category_field = str(list_cfg.get("category_field") or "")
        time_field = str(list_cfg.get("time_field") or "")
        notice_field = str(list_cfg.get("notice_field") or "")

        posts: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_id = _get_nested_path(item, id_field)
            if raw_id is None or str(raw_id).strip() == "":
                continue
            post_id = str(raw_id).strip()
            if post_id in seen:
                continue
            seen.add(post_id)

            raw_title = _get_nested_path(item, title_field)
            title = fix_mojibake(str(raw_title or "").strip()) or f"{self.plugin_id}_{post_id}"

            if url_template:
                tpl_vars = dict(cfg)
                tpl_vars.update({"id": post_id, "post_id": post_id, "title": title})
                for k, v in item.items():
                    if isinstance(v, (str, int, float)):
                        tpl_vars[k] = v
                full_url = urljoin(base_url, render_template_str(url_template, tpl_vars))
            else:
                raw_url = str(_get_nested_path(item, url_field) or "").strip()
                if not raw_url:
                    continue
                full_url = urljoin(base_url, raw_url)

            category = str(_get_nested_path(item, category_field) or "").strip() if category_field else ""
            post_time = str(_get_nested_path(item, time_field) or "").strip() if time_field else ""
            is_notice = bool(_get_nested_path(item, notice_field)) if notice_field else False
            if not is_notice:
                is_notice = self._is_notice_post(title, category, list_cfg)

            posts.append(
                {
                    "id": post_id,
                    "url": full_url,
                    "title": title,
                    "category": category,
                    "post_time": post_time,
                    "is_notice": is_notice,
                }
            )
        return posts

    def _parse_list_rss(
        self, xml_text: str, base_url: str, list_cfg: dict[str, Any]
    ) -> list[dict[str, Any]]:
        root = ET.fromstring(xml_text.strip())
        posts: list[dict[str, Any]] = []
        seen: set[str] = set()

        def _strip_ns(tag: str) -> str:
            return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()

        entries = [el for el in root.iter() if _strip_ns(el.tag) in ("item", "entry")]
        for entry in entries:
            title = ""
            link = ""
            guid = ""
            pub_date = ""
            category = ""
            for child in entry:
                t = _strip_ns(child.tag)
                if t == "title" and child.text:
                    title = child.text.strip()
                elif t == "link":
                    href = child.attrib.get("href")
                    if href:
                        link = href.strip()
                    elif child.text and not link:
                        link = child.text.strip()
                elif t in ("guid", "id") and child.text:
                    guid = child.text.strip()
                elif t in ("pubdate", "updated", "published") and child.text:
                    pub_date = child.text.strip()
                elif t == "category":
                    category = (child.attrib.get("term") or child.text or "").strip()

            if not link:
                continue
            full_url = urljoin(base_url, link)
            post_id = guid or full_url
            if post_id in seen:
                continue
            seen.add(post_id)

            clean_title = fix_mojibake(title) or f"{self.plugin_id}_{post_id}"
            posts.append(
                {
                    "id": post_id,
                    "url": full_url,
                    "title": clean_title,
                    "category": category,
                    "post_time": pub_date,
                    "is_notice": self._is_notice_post(clean_title, category, list_cfg),
                }
            )
        return posts

    def _parse_list_regex(
        self, text: str, base_url: str, list_cfg: dict[str, Any]
    ) -> list[dict[str, Any]]:
        pattern = re.compile(str(list_cfg.get("pattern") or ""))
        posts: list[dict[str, Any]] = []
        seen: set[str] = set()
        for m in pattern.finditer(text):
            gd = m.groupdict()
            raw_url = str(gd.get("url") or "").strip()
            if not raw_url:
                continue
            full_url = urljoin(base_url, raw_url)
            post_id = str(gd.get("id") or full_url).strip()
            if post_id in seen:
                continue
            seen.add(post_id)
            title = fix_mojibake(str(gd.get("title") or "").strip()) or f"{self.plugin_id}_{post_id}"
            category = str(gd.get("category") or "").strip()
            posts.append(
                {
                    "id": post_id,
                    "url": full_url,
                    "title": title,
                    "category": category,
                    "post_time": str(gd.get("time") or "").strip(),
                    "is_notice": self._is_notice_post(title, category, list_cfg),
                }
            )
        return posts

    def extract_links_from_post(
        self,
        post: dict[str, Any],
        config_override: dict[str, Any] | None = None,
        page_html: str = "",
    ) -> list[dict[str, Any]]:
        """게시글 상세 페이지에서 다운로드 후보 링크 목록을 추출합니다."""
        cfg = dict(self.config_getter())
        if config_override:
            cfg.update(config_override)

        detail_cfg = self.manifest.get("detail") or {"parser": "html"}
        detail_parser = str(detail_cfg.get("parser") or "html").lower()
        post_url = str(post.get("url") or "").strip()
        if not post_url:
            return []

        if detail_parser == "none":
            return [{"url": post_url, "options": {}}]

        decode_b64 = bool(detail_cfg.get("decode_base64", True))
        unshorten = bool(detail_cfg.get("unshorten_urls", True))

        if page_html and isinstance(page_html, str) and page_html.strip():
            text = page_html
        else:
            detail_url_tpl = str(detail_cfg.get("url_template") or "")
            fetch_url = (
                render_template_str(
                    detail_url_tpl,
                    {**cfg, "post_url": post_url, "post_id": post.get("id", "")},
                ).strip()
                if detail_url_tpl
                else post_url
            )

            headers = self._build_headers(
                cfg,
                extra=detail_cfg.get("headers") if isinstance(detail_cfg.get("headers"), dict) else None,
            )
            headers.setdefault("Referer", str(cfg.get("board_url") or post_url))

            if detail_parser == "browser" or bool(detail_cfg.get("use_browser", False)):
                from .browser_solver import StealthBrowserSolver

                wait_sel = str(
                    detail_cfg.get("wait_selector")
                    or detail_cfg.get("content_selector")
                    or "body"
                )
                try:
                    wait_sec = max(0.5, min(15.0, float(detail_cfg.get("wait_sec") or 3.0)))
                except (TypeError, ValueError):
                    wait_sec = 3.0
                text = StealthBrowserSolver.fetch_html(
                    fetch_url,
                    wait_selector=wait_sel,
                    extra_wait_sec=wait_sec,
                    headless=True,
                )
                if not text:
                    raise RuntimeError(f"브라우저 페이지 로드 실패: {fetch_url}")
            else:
                status_code, text, _raw = self._http_get_text(fetch_url, headers, timeout=15)
                if status_code == 429:
                    raise RuntimeError(
                        f"서버 요청 제한(HTTP 429): 다음 주기에 자동으로 다시 시도합니다 ({fetch_url})"
                    )
                if status_code != 200 or not text:
                    return []

        if detail_parser == "regex":
            pat = re.compile(str(detail_cfg.get("pattern") or ""))
            urls: list[str] = []
            for m in pat.finditer(text):
                u = m.group(1) if m.lastindex and m.lastindex >= 1 else m.group(0)
                if u and u not in urls:
                    urls.append(u.strip())
            return _extract_links_from_text_blob(
                "\n".join(urls),
                source_url=post_url,
                decode_base64=decode_b64,
                unshorten_urls=unshorten,
                only_downloadable=bool(detail_cfg.get("only_downloadable", True)),
            )

        if detail_parser == "json_api":
            try:
                data = json.loads(text)
            except Exception:
                return []
            content_path = str(detail_cfg.get("content_path") or "").strip()
            val = _get_nested_path(data, content_path) if content_path else data
            blob = json.dumps(val, ensure_ascii=False) if not isinstance(val, str) else val
            return _extract_links_from_text_blob(
                blob,
                source_url=post_url,
                decode_base64=decode_b64,
                unshorten_urls=unshorten,
                only_downloadable=bool(detail_cfg.get("only_downloadable", True)),
            )

        # html or rsc_tlv
        soup = BeautifulSoup(text, "html.parser")
        collected_texts: list[str] = []

        if detail_parser == "rsc_tlv":
            ssr_strings = extract_kone_ssr_strings_from_soup(soup)
            if ssr_strings:
                collected_texts.append("\n".join(ssr_strings))

        content_selector = str(detail_cfg.get("content_selector") or "").strip()
        target_node = soup.select_one(content_selector) if content_selector else soup
        if target_node is not None:
            hrefs = [
                str(a.get("href")).strip()
                for a in target_node.find_all("a", href=True)
                if isinstance(a.get("href"), str) and str(a.get("href")).strip().startswith(("http://", "https://", "magnet:"))
            ]
            if hrefs:
                collected_texts.append("\n".join(hrefs))
            collected_texts.append(target_node.get_text(separator="\n", strip=True))

        extracted = _extract_links_from_text_blob(
            "\n".join(collected_texts),
            source_url=post_url,
            decode_base64=decode_b64,
            unshorten_urls=unshorten,
            only_downloadable=bool(detail_cfg.get("only_downloadable", True)),
        )
        if bool(detail_cfg.get("first_link_only", False)) and len(extracted) > 1:
            return extracted[:1]
        return extracted

    def _check_keyword_filter(
        self, title: str, cfg: dict[str, Any], category: str = ""
    ) -> tuple[bool, str]:
        """키워드 화이트/블랙리스트 일치 여부와 구체적 제외 사유를 반환합니다."""
        haystack = f"{category} {title}".strip().lower()
        inc = _split_keywords(cfg.get("include_keywords"))
        exc = _split_keywords(cfg.get("exclude_keywords"))
        if exc:
            for k in exc:
                if k in haystack:
                    return False, f"제외 키워드('{k}') 일치"
        if inc and not any(k in haystack for k in inc):
            preview = ", ".join(inc[:4]) + ("…" if len(inc) > 4 else "")
            return False, f"포함 키워드 미포함 ({preview})"
        return True, ""

    def _matches_keywords(self, title: str, cfg: dict[str, Any], category: str = "") -> bool:
        ok, _reason = self._check_keyword_filter(title, cfg, category=category)
        return ok

    def check_board(self, is_manual: bool = False, dry_run: bool = False) -> dict[str, Any]:
        """게시판을 확인하여 새 글의 다운로드 링크를 자동으로 큐에 등록합니다.

        dry_run=True일 경우 다운로드 큐에 추가하거나 기준점(seen_posts)을 변경하지 않고
        감지 결과와 다운로드 후보 개수만 미리보기 로그로 기록하여 반환합니다.
        """
        with self._lock:
            if self._is_checking:
                return {"success": False, "message": "이미 확인 작업이 진행 중입니다."}
            self._is_checking = True
            self._progress = {
                "phase": "fetching_list",
                "current": 0,
                "total": 0,
                "message": "게시판 목록 불러오는 중...",
            }

        try:
            cfg = self.config_getter()
            posts, err = self.fetch_posts(cfg)
            if err:
                with self._lock:
                    self._last_check_time = time.time()
                    self._last_status = {
                        "status": "error",
                        "last_check_time": self._last_check_time,
                        "new_posts_count": 0,
                        "downloads_added": 0,
                        "message": err,
                    }
                    self._save_state()
                return {"success": False, "error": err}

            if not posts:
                with self._lock:
                    self._last_check_time = time.time()
                    self._last_status = {
                        "status": "ok",
                        "last_check_time": self._last_check_time,
                        "new_posts_count": 0,
                        "downloads_added": 0,
                        "message": "게시글 목록 없음",
                    }
                    self._save_state()
                return {
                    "success": True,
                    "new_posts_count": 0,
                    "downloads_added": 0,
                    "message": "게시글 목록 없음",
                }

            non_notice = [p for p in posts if not p.get("is_notice")]
            newest_post = non_notice[0] if non_notice else posts[0]
            now_str = time.strftime("%H:%M:%S")

            # 최초 백그라운드 실행 시 과거 글 폭주 방지를 위해 기존 글을 기준점으로 시딩
            if not self._seen_posts and not is_manual and not dry_run:
                with self._lock:
                    for p in posts:
                        self._seen_posts[p["id"]] = None
                    for p in reversed((non_notice or posts)[:20]):
                        h_status, h_msg = self._lookup_dm_history_for_post(p["url"])
                        self._add_log(
                            {
                                "id": p["id"],
                                "title": p["title"],
                                "url": p["url"],
                                "category": p.get("category", ""),
                                "post_time": p.get("post_time", ""),
                                "status": h_status,
                                "links_count": 0,
                                "message": h_msg,
                                "time": now_str,
                            }
                        )
                    self._last_checked_post = {
                        "id": newest_post["id"],
                        "title": newest_post["title"],
                        "url": newest_post["url"],
                        "category": newest_post.get("category", ""),
                        "post_time": newest_post.get("post_time", ""),
                        "checked_at": now_str,
                        "status": "seeded",
                        "message": "초기 감시 기준점 설정 완료",
                    }
                    self._last_check_time = time.time()
                    self._last_status = {
                        "status": "ok",
                        "last_check_time": self._last_check_time,
                        "new_posts_count": 0,
                        "downloads_added": 0,
                        "message": f"기준점 초기화 완료 (기존 글 {len(posts)}개 기록)",
                    }
                    self._save_state()
                return {
                    "success": True,
                    "seeded_count": len(posts),
                    "new_posts_count": 0,
                    "downloads_added": 0,
                    "message": f"기준점 초기화 완료 (기존 글 {len(posts)}개 기록)",
                }

            with self._lock:
                new_posts = [
                    p for p in posts if p["id"] not in self._seen_posts and not p.get("is_notice")
                ]

            # 드라이런 모드에서 기준점이 아직 비어 있다면 최신 글 최대 5건만 빠르게 미리보기
            if dry_run and not self._seen_posts and len(new_posts) > 5:
                new_posts = new_posts[:5]

            total_added = 0
            dry_run_candidates_total = 0
            processed_info: list[dict[str, Any]] = []
            use_subfolder = bool(cfg.get("subfolder", True))
            base_subfolder = sanitize_folder_name(
                str(cfg.get("base_subfolder") or "").strip()
            )

            # 오래된 새 글부터 순서대로 처리하여 기준점이 최신 글에 정확히 멈추도록 함
            try:
                max_per_check = max(0, int(cfg.get("max_posts_per_check") or 0))
            except (TypeError, ValueError):
                max_per_check = 0

            posts_to_process = list(reversed(new_posts))
            deferred_count = 0
            if not dry_run and max_per_check > 0 and len(posts_to_process) > max_per_check:
                deferred_count = len(posts_to_process) - max_per_check
                posts_to_process = posts_to_process[:max_per_check]

            total_new = len(posts_to_process)
            for idx_post, post in enumerate(posts_to_process, start=1):
                post_id = post["id"]
                post_title = post["title"]
                post_url = post["url"]
                check_time_str = time.strftime("%H:%M:%S")
                with self._lock:
                    self._progress = {
                        "phase": "scanning_posts",
                        "current": idx_post,
                        "total": total_new,
                        "post_title": post_title,
                        "message": f"새 글 {idx_post}/{total_new} 분석 중: {post_title[:36]}",
                    }

                kw_ok, kw_reason = self._check_keyword_filter(
                    post_title, cfg, category=str(post.get("category") or "")
                )
                if not kw_ok:
                    filter_msg = (
                        f"🧪 [드라이런] {kw_reason}" if dry_run else kw_reason
                    )
                    self._add_log(
                        {
                            "id": post_id,
                            "title": post_title,
                            "url": post_url,
                            "category": post.get("category", ""),
                            "post_time": post.get("post_time", ""),
                            "status": "filtered",
                            "links_count": 0,
                            "message": filter_msg,
                            "time": check_time_str,
                        }
                    )
                    if not dry_run:
                        with self._lock:
                            self._seen_posts[post_id] = None
                            self._last_checked_post = {
                                "id": post_id,
                                "title": post_title,
                                "url": post_url,
                                "category": post.get("category", ""),
                                "post_time": post.get("post_time", ""),
                                "checked_at": check_time_str,
                                "status": "filtered",
                                "message": kw_reason,
                            }
                            self._save_state()
                    continue

                try:
                    candidates = self.extract_links_from_post(post, cfg)
                    if candidates:
                        if dry_run:
                            dry_run_candidates_total += len(candidates)
                            status_code = "dry_run"
                            status_msg = f"🧪 [드라이런] 다운로드 후보 {len(candidates)}개 발견 (미다운로드)"
                        else:
                            file_inc = str(cfg.get("file_include_keywords") or "").strip()
                            file_exc = str(cfg.get("file_exclude_keywords") or "").strip()
                            for c in candidates:
                                if isinstance(c, dict):
                                    c_opts = c.setdefault("options", {})
                                    c_opts["source_title"] = post_title
                                    c_opts["source_url"] = post_url
                                    c_opts["is_auto"] = True
                                    if file_inc:
                                        c_opts["file_include_keywords"] = file_inc
                                    if file_exc:
                                        c_opts["file_exclude_keywords"] = file_exc
                            post_folder = sanitize_folder_name(post_title) if use_subfolder else ""
                            folder_parts = [p for p in (base_subfolder, post_folder) if p]
                            subfolder_name = "/".join(folder_parts)
                            added_jobs = self.download_manager.add_urls(
                                candidates, subfolder=subfolder_name, is_auto=True
                            )
                            added_count = len(added_jobs)
                            skipped_dups = len(candidates) - added_count
                            total_added += added_count
                            if added_count > 0:
                                status_code = "success"
                                status_msg = f"{added_count}개 다운로드 추가" + (
                                    f" (중복 {skipped_dups}개 제외)" if skipped_dups else ""
                                )
                                processed_info.append(
                                    {
                                        "title": post_title,
                                        "url": post_url,
                                        "links_count": added_count,
                                        "skipped_dups": skipped_dups,
                                    }
                                )
                            else:
                                status_code = "duplicate"
                                status_msg = f"{len(candidates)}개 링크 모두 중복 제외됨"
                    else:
                        status_code = "no_links"
                        status_msg = (
                            "🧪 [드라이런] 다운로드 링크 미발견 (일반 게시글)"
                            if dry_run
                            else "다운로드 링크 미발견 (일반 게시글)"
                        )

                    self._add_log(
                        {
                            "id": post_id,
                            "title": post_title,
                            "url": post_url,
                            "status": status_code,
                            "links_count": len(candidates),
                            "message": status_msg,
                            "time": check_time_str,
                        }
                    )
                    if not dry_run:
                        with self._lock:
                            self._seen_posts[post_id] = None
                            self._last_checked_post = {
                                "id": post_id,
                                "title": post_title,
                                "url": post_url,
                                "category": post.get("category", ""),
                                "post_time": post.get("post_time", ""),
                                "checked_at": check_time_str,
                                "status": status_code,
                                "message": status_msg,
                            }
                            self._save_state()
                except Exception as e:
                    logger.warning("[%s] 게시글 [%s] 처리 오류: %s", self.plugin_id, post_title, e)
                    self._add_log(
                        {
                            "id": post_id,
                            "title": post_title,
                            "url": post_url,
                            "status": "failed",
                            "links_count": 0,
                            "message": f"처리 오류: {e}",
                            "time": check_time_str,
                        }
                    )

            # 기준점이 비어 있으면 최신 글로 동기화 + 최근 게시판 글 20건 이력 보충
            with self._lock:
                existing_log_ids = {str(lg.get("id") or "") for lg in self._recent_logs}
                for p in reversed((non_notice or posts)[:20]):
                    if str(p["id"]) not in existing_log_ids:
                        h_status, h_msg = self._lookup_dm_history_for_post(p["url"])
                        self._add_log(
                            {
                                "id": p["id"],
                                "title": p["title"],
                                "url": p["url"],
                                "category": p.get("category", ""),
                                "post_time": p.get("post_time", ""),
                                "status": h_status,
                                "links_count": 0,
                                "message": h_msg,
                                "time": now_str,
                            }
                        )
                if not self._last_checked_post and newest_post:
                    self._last_checked_post = {
                        "id": newest_post["id"],
                        "title": newest_post["title"],
                        "url": newest_post["url"],
                        "category": newest_post.get("category", ""),
                        "post_time": newest_post.get("post_time", ""),
                        "checked_at": now_str,
                        "status": "ok",
                        "message": "최신 게시글 확인 완료",
                    }
                self._last_check_time = time.time()
                if dry_run:
                    summary_msg = (
                        f"🧪 드라이런 완료: 새 글 {len(new_posts)}개 확인 · 다운로드 후보 {dry_run_candidates_total}개 (다운로드 안 함)"
                        if new_posts
                        else "🧪 드라이런 완료: 새 글 없음 (최신 상태)"
                    )
                else:
                    if posts_to_process:
                        defer_txt = f" (남은 새 글 {deferred_count}건 다음 주기 처리)" if deferred_count > 0 else ""
                        summary_msg = f"새 글 {len(posts_to_process)}개 처리 · 다운로드 {total_added}개 추가{defer_txt}"
                    else:
                        summary_msg = "새 글 없음 (최신 상태)"
                self._last_status = {
                    "status": "ok",
                    "last_check_time": self._last_check_time,
                    "new_posts_count": len(posts_to_process),
                    "deferred_posts_count": deferred_count,
                    "downloads_added": total_added,
                    "dry_run": dry_run,
                    "dry_run_candidates": dry_run_candidates_total,
                    "message": summary_msg,
                }
                self._save_state()

            if not dry_run and processed_info and self.on_new_jobs_callback:
                try:
                    self.on_new_jobs_callback(processed_info)
                except Exception:
                    pass

            return {
                "success": True,
                "dry_run": dry_run,
                "new_posts_count": len(new_posts),
                "downloads_added": total_added,
                "dry_run_candidates": dry_run_candidates_total,
                "message": summary_msg,
            }
        finally:
            with self._lock:
                self._is_checking = False
                self._progress = {}

    def reset_watermark(self, rescan_latest: bool = False) -> dict[str, Any]:
        """감시 기준점을 재설정하거나 최신 글 1개를 다시 스캔합니다."""
        posts, err = self.fetch_posts()
        if err:
            return {"success": False, "error": err}
        if not posts:
            return {"success": False, "error": "게시글 목록을 찾지 못했습니다."}

        non_notice = [p for p in posts if not p.get("is_notice")]
        target_posts = non_notice or posts
        newest = target_posts[0]

        with self._lock:
            self._seen_posts = {p["id"]: None for p in posts}
            if rescan_latest:
                self._seen_posts.pop(newest["id"], None)
                self._save_state()
            else:
                now_str = time.strftime("%H:%M:%S")
                self._recent_logs = []
                for p in reversed(target_posts[:20]):
                    h_status, h_msg = self._lookup_dm_history_for_post(p["url"])
                    self._add_log(
                        {
                            "id": p["id"],
                            "title": p["title"],
                            "url": p["url"],
                            "category": p.get("category", ""),
                            "post_time": p.get("post_time", ""),
                            "status": h_status,
                            "links_count": 0,
                            "message": h_msg,
                            "time": now_str,
                        }
                    )
                self._last_checked_post = {
                    "id": newest["id"],
                    "title": newest["title"],
                    "url": newest["url"],
                    "category": newest.get("category", ""),
                    "post_time": newest.get("post_time", ""),
                    "checked_at": now_str,
                    "status": "seeded",
                    "message": "기준점 재설정 완료",
                }
                self._last_check_time = time.time()
                self._last_status = {
                    "status": "ok",
                    "last_check_time": self._last_check_time,
                    "new_posts_count": 0,
                    "downloads_added": 0,
                    "message": f"기준점 재설정 완료 ({newest['title']})",
                }
                self._save_state()

        if rescan_latest:
            return self.check_board(is_manual=True)

        return {
            "success": True,
            "message": f"기준점이 최신 글({newest['title']})로 재설정되었습니다.",
            "last_checked_post": self._last_checked_post,
        }

    def _lookup_dm_history_for_post(self, post_url: str) -> tuple[str, str]:
        """DownloadManager의 현재 작업/완료 이력에서 해당 게시글의 다운로드 여부를 조회합니다."""
        dm = self.download_manager
        if not dm or not post_url:
            return "unprocessed", "미다운로드 (기준점 이전/대기)"
        try:
            jobs = getattr(dm, "jobs", None)
            if isinstance(jobs, dict):
                completed = 0
                active = 0
                failed = 0
                cancelled = 0
                last_err = ""
                for j in list(jobs.values()):
                    s_url = getattr(j, "source_url", "") or (
                        j.options.get("source_url", "") if isinstance(getattr(j, "options", None), dict) else ""
                    )
                    o_url = getattr(j, "original_url", "")
                    if post_url in (s_url, o_url):
                        st = getattr(j, "status", "")
                        if st == "completed":
                            completed += 1
                        elif st in ("queued", "resolving", "downloading", "paused"):
                            active += 1
                        elif st == "failed":
                            failed += 1
                            err_txt = str(getattr(j, "error_message", "") or "").strip()
                            if err_txt:
                                last_err = err_txt
                        elif st == "cancelled":
                            cancelled += 1
                if active > 0:
                    return "success", f"진행/대기 중 ({active}건)"
                if completed > 0 and failed == 0:
                    return "success", f"다운로드 완료 ({completed}건)"
                if completed > 0 and failed > 0:
                    return "failed", f"일부 실패 (완료 {completed} / 실패 {failed})"
                if failed > 0:
                    err_short = f": {last_err[:60]}" if last_err else ""
                    return "failed", f"다운로드 실패 ({failed}건){err_short}"
                if cancelled > 0:
                    return "unprocessed", "다운로드 취소됨"
        except Exception:
            pass
        return "unprocessed", "미다운로드"

    def download_post_by_url(
        self, post_url: str, post_title: str = "", post_id: str = ""
    ) -> dict[str, Any]:
        """특정 게시글 URL에서 링크를 추출해 즉시 수동 다운로드 큐에 추가합니다."""
        post_url = (post_url or "").strip()
        if not post_url:
            return {"success": False, "error": "게시글 주소가 비어 있습니다."}
        cfg = self.config_getter()
        post_obj = {"id": post_id or post_url, "url": post_url, "title": post_title or post_url}
        try:
            candidates = self.extract_links_from_post(post_obj, cfg)
            if not candidates:
                return {"success": False, "error": "해당 게시글에서 다운로드 가능한 링크를 찾지 못했습니다."}
            clean_title = fix_mojibake(post_title.strip()) if post_title else ""
            file_inc = str(cfg.get("file_include_keywords") or "").strip()
            file_exc = str(cfg.get("file_exclude_keywords") or "").strip()
            for c in candidates:
                if isinstance(c, dict):
                    c_opts = c.setdefault("options", {})
                    if clean_title:
                        c_opts["source_title"] = clean_title
                    c_opts["source_url"] = post_url
                    c_opts["is_auto"] = False
                    if file_inc:
                        c_opts["file_include_keywords"] = file_inc
                    if file_exc:
                        c_opts["file_exclude_keywords"] = file_exc
            use_subfolder = bool(cfg.get("subfolder", True))
            base_subfolder = sanitize_folder_name(str(cfg.get("base_subfolder") or "").strip())
            post_folder = sanitize_folder_name(clean_title) if (clean_title and use_subfolder) else ""
            subfolder_name = "/".join([p for p in (base_subfolder, post_folder) if p])
            added_jobs = self.download_manager.add_urls(
                candidates, subfolder=subfolder_name, force=True, is_auto=False
            )
            added_count = len(added_jobs)
            now_str = time.strftime("%H:%M:%S")
            target_id = post_id or post_url
            with self._lock:
                self._seen_posts[target_id] = None
                self._add_log(
                    {
                        "id": target_id,
                        "title": clean_title or post_url,
                        "url": post_url,
                        "status": "success",
                        "links_count": len(candidates),
                        "message": f"{added_count}개 다운로드 추가 (수동 실행)",
                        "time": now_str,
                    }
                )
                self._save_state()
            return {
                "success": True,
                "links_count": len(candidates),
                "downloads_added": added_count,
                "message": f"{added_count}개 다운로드를 추가했습니다.",
            }
        except Exception as e:
            return {"success": False, "error": f"게시글 다운로드 처리 오류: {e}"}

    def process_post_from_html(
        self,
        post_url: str,
        page_html: str,
        post_title: str = "",
        post_id: str = "",
        category: str = "",
        post_time: str = "",
    ) -> dict[str, Any]:
        """브라우저에서 전달받은 게시글 HTML을 감시 플러그인 규칙으로 분석·기록·자동 다운로드합니다."""
        post_url = (post_url or "").strip()
        if not post_url or not page_html or not page_html.strip():
            return {"success": False, "error": "게시글 주소와 본문 HTML이 필요합니다."}

        cfg = self.config_getter()
        clean_title = fix_mojibake(post_title.strip()) if post_title else post_url
        target_id = str(post_id or post_url).strip()
        post_obj = {
            "id": target_id,
            "url": post_url,
            "title": clean_title,
            "category": category or "",
            "post_time": post_time or "",
        }
        now_str = time.strftime("%H:%M:%S")

        def _should_advance_watermark(new_id: str) -> bool:
            prev = self._last_checked_post
            if not isinstance(prev, dict) or not prev.get("id"):
                return True
            prev_id = str(prev.get("id") or "").strip()
            if new_id.isdigit() and prev_id.isdigit():
                return int(new_id) >= int(prev_id)
            return True

        try:
            candidates = self.extract_links_from_post(post_obj, cfg, page_html=page_html)
            if not candidates:
                msg = "다운로드 링크 미발견 (일반 게시글 · 브라우저 스캔)"
                with self._lock:
                    self._seen_posts[target_id] = None
                    self._last_check_time = time.time()
                    self._add_log(
                        {
                            "id": target_id,
                            "title": clean_title,
                            "url": post_url,
                            "category": category or "",
                            "post_time": post_time or "",
                            "status": "no_links",
                            "links_count": 0,
                            "message": msg,
                            "time": now_str,
                        }
                    )
                    if _should_advance_watermark(target_id):
                        self._last_checked_post = {
                            "id": target_id,
                            "title": clean_title,
                            "url": post_url,
                            "category": category or "",
                            "post_time": post_time or "",
                            "checked_at": now_str,
                            "status": "no_links",
                            "message": msg,
                        }
                    self._last_status = {
                        "status": "ok",
                        "last_check_time": self._last_check_time,
                        "new_posts_count": 1,
                        "downloads_added": 0,
                        "message": f"브라우저 스캔 완료 ({clean_title})",
                    }
                    self._save_state()
                return {
                    "success": True,
                    "status": "no_links",
                    "links_count": 0,
                    "downloads_added": 0,
                    "message": "다운로드 링크 없음 (일반 게시글)",
                }

            file_inc = str(cfg.get("file_include_keywords") or "").strip()
            file_exc = str(cfg.get("file_exclude_keywords") or "").strip()
            for c in candidates:
                if isinstance(c, dict):
                    c_opts = c.setdefault("options", {})
                    if clean_title:
                        c_opts["source_title"] = clean_title
                    c_opts["source_url"] = post_url
                    c_opts["is_auto"] = True
                    if file_inc:
                        c_opts["file_include_keywords"] = file_inc
                    if file_exc:
                        c_opts["file_exclude_keywords"] = file_exc

            use_subfolder = bool(cfg.get("subfolder", True))
            base_subfolder = sanitize_folder_name(str(cfg.get("base_subfolder") or "").strip())
            post_folder = sanitize_folder_name(clean_title) if (clean_title and use_subfolder) else ""
            subfolder_name = "/".join([p for p in (base_subfolder, post_folder) if p])

            added_jobs = self.download_manager.add_urls(
                candidates, subfolder=subfolder_name, force=False, is_auto=True
            )
            added_count = len(added_jobs)
            log_status = "success" if added_count > 0 else "duplicate"
            log_msg = (
                f"{added_count}개 다운로드 추가 (브라우저 스캔)"
                if added_count > 0
                else f"링크 {len(candidates)}개 감지 (이미 다운로드됨 · 브라우저 스캔)"
            )
            with self._lock:
                self._seen_posts[target_id] = None
                self._last_check_time = time.time()
                self._add_log(
                    {
                        "id": target_id,
                        "title": clean_title,
                        "url": post_url,
                        "category": category or "",
                        "post_time": post_time or "",
                        "status": log_status,
                        "links_count": len(candidates),
                        "message": log_msg,
                        "time": now_str,
                    }
                )
                if _should_advance_watermark(target_id):
                    self._last_checked_post = {
                        "id": target_id,
                        "title": clean_title,
                        "url": post_url,
                        "category": category or "",
                        "post_time": post_time or "",
                        "checked_at": now_str,
                        "status": log_status,
                        "message": log_msg,
                    }
                self._last_status = {
                    "status": "ok",
                    "last_check_time": self._last_check_time,
                    "new_posts_count": 1,
                    "downloads_added": added_count,
                    "message": f"브라우저 스캔 완료 ({clean_title})",
                }
                self._save_state()
            return {
                "success": True,
                "status": log_status,
                "links_count": len(candidates),
                "downloads_added": added_count,
                "message": log_msg,
            }
        except Exception as e:
            return {"success": False, "error": f"게시글 스캔 처리 오류: {e}"}

    def matches_board_url(self, url: str) -> bool:
        """현재 브라우저 탭 URL이 이 플러그인의 감시 대상 게시판(board_url)과 일치하는지 판별합니다."""
        if not url:
            return False
        cfg = self.config_getter()
        board_url = str(cfg.get("board_url") or "").strip()
        if not board_url:
            return False
        try:
            pb = urlparse(board_url)
            pu = urlparse(url.strip())
            hb = (pb.hostname or "").lower().removeprefix("www.")
            hu = (pu.hostname or "").lower().removeprefix("www.")
            if not hb or hb != hu:
                return False
            path_b = (pb.path or "/").rstrip("/") or "/"
            path_u = (pu.path or "/").rstrip("/") or "/"
            if path_b != path_u:
                return False
            qs_b = parse_qs(pb.query)
            qs_u = parse_qs(pu.query)
            for k, vals in qs_b.items():
                if k.lower() in ("page", "p"):
                    continue
                if k not in qs_u:
                    return False
                if vals and vals[0] not in qs_u[k]:
                    return False
            return True
        except Exception:
            return False

    def scan_list_from_html(self, page_html: str, page_url: str) -> dict[str, Any]:
        """브라우저에서 전달받은 게시판 목록 HTML을 플러그인 규칙(공지/기준점/키워드 필터)으로 분석합니다."""
        cfg = self.config_getter()
        list_cfg = self.manifest.get("list") or {}
        list_parser = str(list_cfg.get("parser") or "html").strip().lower()
        if list_parser != "html":
            return {
                "success": False,
                "error": f"HTML 목록 파서만 브라우저 스캔을 지원합니다 (현재: {list_parser}).",
            }
        posts = self._parse_list_html(page_html or "", page_url, list_cfg)
        if not posts:
            return {
                "success": False,
                "error": "열린 페이지에서 플러그인 규칙과 일치하는 게시글 목록을 찾지 못했습니다.",
            }

        non_notice = [p for p in posts if not p.get("is_notice")]
        new_posts: list[dict[str, Any]] = []
        seen_count = 0
        filtered_count = 0
        with self._lock:
            seen_snapshot = set(self._seen_posts.keys())

        for p in non_notice:
            pid = str(p.get("id") or "")
            if pid in seen_snapshot:
                seen_count += 1
                continue
            kw_ok, _kw_reason = self._check_keyword_filter(
                str(p.get("title") or ""), cfg, category=str(p.get("category") or "")
            )
            if not kw_ok:
                filtered_count += 1
                continue
            new_posts.append(p)

        if not new_posts:
            with self._lock:
                self._last_check_time = time.time()
                self._last_status = {
                    "status": "ok",
                    "last_check_time": self._last_check_time,
                    "new_posts_count": 0,
                    "downloads_added": 0,
                    "message": f"브라우저 스캔 완료 · 새 글 없음 (기존 {seen_count}건)",
                }
                self._save_state()

        return {
            "success": True,
            "plugin_id": self.plugin_id,
            "plugin_name": str(self.manifest.get("name") or self.plugin_id),
            "base_subfolder": sanitize_folder_name(str(cfg.get("base_subfolder") or "").strip()),
            "subfolder": bool(cfg.get("subfolder", True)),
            "total_posts": len(non_notice),
            "seen_count": seen_count,
            "filtered_count": filtered_count,
            "new_posts": new_posts,
        }

    def mark_post_seen(self, post_id_or_url: str) -> None:
        if not post_id_or_url:
            return
        list_cfg = self.manifest.get("list") or {}
        id_regex_str = str(list_cfg.get("id_regex") or list_cfg.get("link_regex") or "").strip()
        post_id = ""
        if id_regex_str:
            try:
                m = re.search(id_regex_str, post_id_or_url)
                if m:
                    post_id = m.group(1) if m.lastindex and m.lastindex >= 1 else m.group(0)
            except re.error:
                pass
        if not post_id:
            post_id = post_id_or_url.strip()
        if not post_id:
            return
        with self._lock:
            if post_id not in self._seen_posts:
                self._seen_posts[post_id] = None
                self._save_state()

    def matches_url(self, url: str) -> bool:
        if not url:
            return False
        cfg = self.config_getter()
        board_url = str(cfg.get("board_url") or "").strip()
        if board_url and url.startswith(board_url.rstrip("/")):
            return True
        list_cfg = self.manifest.get("list") or {}
        link_regex = str(list_cfg.get("link_regex") or "").strip()
        if link_regex:
            try:
                if re.search(link_regex, url):
                    return True
            except re.error:
                pass
        return False

    def get_status(self) -> dict[str, Any]:
        cfg = self.config_getter()
        enabled = bool(cfg.get("enabled", False))
        interval_sec = max(30, min(86400, int(cfg.get("interval_sec") or 180)))
        with self._lock:
            raw_recent = list(reversed(self._recent_logs[-25:]))
            last_st = copy.deepcopy(self._last_status)
            if self._is_checking:
                health = "checking"
            elif (last_st or {}).get("status") == "error":
                health = "error"
            elif enabled and self._running:
                health = "active"
            else:
                health = "paused"

        # DownloadManager의 실제 작업 상태와 최근 글 상태를 동기화
        # (큐 등록 직후 success로 기록되었으나 실제 다운로드가 실패/취소된 경우 즉시 반영)
        recent: list[dict[str, Any]] = []
        for lg in raw_recent:
            entry = dict(lg)
            p_url = str(entry.get("url") or "").strip()
            cur_st = str(entry.get("status") or "")
            if p_url and cur_st in ("success", "failed", "unprocessed", "seeded", ""):
                dm_st, dm_msg = self._lookup_dm_history_for_post(p_url)
                if dm_st == "failed":
                    entry["status"] = "failed"
                    entry["message"] = dm_msg
                elif dm_st == "success" and cur_st in ("failed", "unprocessed", "seeded", ""):
                    entry["status"] = "success"
                    entry["message"] = dm_msg
                elif dm_st == "unprocessed" and dm_msg == "다운로드 취소됨" and cur_st == "success":
                    entry["status"] = "unprocessed"
                    entry["message"] = dm_msg
            recent.append(entry)

        with self._lock:
            summary_counts = {
                "total": len(recent),
                "downloaded": sum(1 for lg in recent if lg.get("status") in ("success", "duplicate")),
                "filtered": sum(1 for lg in recent if lg.get("status") == "filtered"),
                "dry_run": sum(1 for lg in recent if lg.get("status") == "dry_run"),
                "failed": sum(1 for lg in recent if lg.get("status") == "failed"),
                "no_links": sum(1 for lg in recent if lg.get("status") in ("no_links", "seeded", "")),
            }
            return {
                "plugin_id": self.plugin_id,
                "enabled": enabled,
                "running": self._running,
                "is_checking": self._is_checking,
                "health": health,
                "interval_sec": interval_sec,
                "next_check_time": self._next_check_time or None,
                "progress": copy.deepcopy(self._progress),
                "summary_counts": summary_counts,
                "seen_posts_count": len(self._seen_posts),
                "last_check_time": self._last_check_time or None,
                "last_checked_post": copy.deepcopy(self._last_checked_post),
                "last_status": last_st,
                "recent_logs": recent,
            }


class WatcherPluginManager:
    """JSON 자동 감시 플러그인의 설치·삭제·설정·실행을 총괄하는 매니저."""

    def __init__(
        self,
        settings_getter: Callable[[], dict[str, Any]],
        download_manager: Any,
        *,
        plugins_dir: Path | None = None,
        state_dir: Path | None = None,
        config_file: Path | None = None,
        templates_dir: Path | None = None,
        on_new_jobs_callback: Callable[[list[dict[str, Any]]], None] | None = None,
    ):
        self.settings_getter = settings_getter
        self.download_manager = download_manager
        self.plugins_dir = plugins_dir or (CONFIG_DIR / "watcher_plugins")
        self.state_dir = state_dir or (CONFIG_DIR / "watcher_plugins_state")
        self.config_file = config_file or (CONFIG_DIR / "watcher_plugins_config.json")
        self.templates_dir = templates_dir or get_bundled_templates_dir()
        self.on_new_jobs_callback = on_new_jobs_callback

        self._lock = threading.RLock()
        self._configs: dict[str, Any] = {}
        self._instances: dict[str, PluginWatcherInstance] = {}

        self._load_configs()
        self._migrate_legacy_kone_if_needed()
        self._load_installed_plugins()

    def _load_configs(self) -> None:
        if not self.config_file.exists():
            self._configs = {}
            return
        try:
            with open(self.config_file, encoding="utf-8") as f:
                data = json.load(f)
            self._configs = data if isinstance(data, dict) else {}
        except Exception as e:
            logger.warning("워처 플러그인 설정 파일 로드 실패: %s", e)
            self._configs = {}

    def _save_configs(self) -> None:
        try:
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.config_file, self._configs)
        except Exception as e:
            logger.warning("워처 플러그인 설정 파일 저장 실패: %s", e)

    def _migrate_legacy_kone_if_needed(self) -> None:
        """기존 내장 Kone.gg 감시 설정/이력이 있는 사용자를 kone_watcher.json 플러그인으로 자동 마이그레이션합니다."""
        if self._configs.get("_migrated_legacy_kone"):
            return
        target_manifest = self.plugins_dir / "kone_watcher.json"
        if target_manifest.exists():
            self._configs["_migrated_legacy_kone"] = True
            self._save_configs()
            return

        settings = self.settings_getter() or {}
        legacy_seen = CONFIG_DIR / "kone_seen_posts.json"
        legacy_state = CONFIG_DIR / "kone_watcher_state.json"
        has_legacy_usage = bool(
            settings.get("kone_auto_check")
            or legacy_seen.exists()
            or legacy_state.exists()
        )
        if not has_legacy_usage:
            return

        tpl_path = self.templates_dir / "kone_watcher.json"
        if not tpl_path.exists():
            return

        try:
            with open(tpl_path, encoding="utf-8") as f:
                manifest = json.load(f)
            self.plugins_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(target_manifest, manifest)

            migrated_cfg = _default_config_from_manifest(manifest)
            migrated_cfg["enabled"] = bool(settings.get("kone_auto_check", False))
            migrated_cfg["board_url"] = str(
                settings.get("kone_board_url") or migrated_cfg.get("board_url") or ""
            ).strip()
            migrated_cfg["interval_sec"] = int(settings.get("kone_check_interval_sec") or 180)
            migrated_cfg["subfolder"] = bool(settings.get("kone_subfolder", True))
            self._configs["kone_watcher"] = migrated_cfg
            self._configs["_migrated_legacy_kone"] = True
            self._save_configs()

            # 상태/확인 이력 마이그레이션
            migrated_state: dict[str, Any] = {}
            if legacy_seen.exists():
                try:
                    with open(legacy_seen, encoding="utf-8") as f:
                        seen_list = json.load(f)
                    if isinstance(seen_list, list):
                        migrated_state["seen_posts"] = seen_list[-MAX_SEEN_CACHE:]
                except Exception:
                    pass
            if legacy_state.exists():
                try:
                    with open(legacy_state, encoding="utf-8") as f:
                        st = json.load(f)
                    if isinstance(st, dict):
                        for k in ("last_checked_post", "recent_logs", "last_check_time", "last_status"):
                            if k in st:
                                migrated_state[k] = st[k]
                except Exception:
                    pass
            if migrated_state:
                self.state_dir.mkdir(parents=True, exist_ok=True)
                atomic_write_json(self.state_dir / "kone_watcher.json", migrated_state)

            logger.info("기존 Kone.gg 감시 설정을 kone_watcher.json 플러그인으로 자동 마이그레이션했습니다.")
        except Exception as e:
            logger.warning("기존 Kone.gg 플러그인 마이그레이션 실패: %s", e)

    def _load_installed_plugins(self) -> None:
        if not self.plugins_dir.exists():
            return
        for path in sorted(self.plugins_dir.glob("*.json")):
            try:
                with open(path, encoding="utf-8") as f:
                    manifest = json.load(f)
                ok, err = validate_plugin_manifest(manifest)
                if not ok:
                    logger.warning("유효하지 않은 플러그인 건너뜀 (%s): %s", path.name, err)
                    continue
                self._register_instance(manifest)
            except Exception as e:
                logger.warning("플러그인 로드 실패 (%s): %s", path.name, e)

    def _register_instance(self, manifest: dict[str, Any]) -> PluginWatcherInstance:
        pid = str(manifest["id"]).strip()
        with self._lock:
            existing = self._instances.get(pid)
            if existing:
                existing.stop()
            if pid not in self._configs or not isinstance(self._configs.get(pid), dict):
                self._configs[pid] = _default_config_from_manifest(manifest)
                self._save_configs()
            else:
                defaults = _default_config_from_manifest(manifest)
                for k, v in defaults.items():
                    self._configs[pid].setdefault(k, v)

            inst = PluginWatcherInstance(
                manifest=manifest,
                config_getter=lambda p=pid: copy.deepcopy(self._configs.get(p, {})),
                download_manager=self.download_manager,
                state_dir=self.state_dir,
                on_new_jobs_callback=self.on_new_jobs_callback,
            )
            self._instances[pid] = inst
            return inst

    def start_all(self) -> None:
        with self._lock:
            instances = list(self._instances.values())
        for inst in instances:
            cfg = self._configs.get(inst.plugin_id, {})
            if isinstance(cfg, dict) and cfg.get("enabled", False):
                inst.start()

    def stop_all(self) -> None:
        with self._lock:
            instances = list(self._instances.values())
        for inst in instances:
            inst.stop()

    def list_templates(self) -> list[dict[str, Any]]:
        templates: list[dict[str, Any]] = []
        if not self.templates_dir.exists():
            return templates
        for path in sorted(self.templates_dir.glob("*.json")):
            try:
                with open(path, encoding="utf-8") as f:
                    manifest = json.load(f)
                ok, _ = validate_plugin_manifest(manifest)
                if ok:
                    pid = str(manifest["id"]).strip()
                    templates.append(
                        {
                            "id": pid,
                            "name": manifest.get("name", pid),
                            "version": manifest.get("version", "1.0.0"),
                            "description": manifest.get("description", ""),
                            "installed": pid in self._instances,
                            "manifest": manifest,
                        }
                    )
            except Exception:
                continue
        return templates

    def list_plugins(self) -> dict[str, Any]:
        with self._lock:
            installed = []
            for pid, inst in self._instances.items():
                installed.append(
                    {
                        "id": pid,
                        "manifest": copy.deepcopy(inst.manifest),
                        "config": copy.deepcopy(self._configs.get(pid, {})),
                        "status": inst.get_status(),
                    }
                )
        return {
            "installed": installed,
            "templates": self.list_templates(),
        }

    def get_instance(self, plugin_id: str) -> PluginWatcherInstance | None:
        with self._lock:
            return self._instances.get(plugin_id)

    def install_plugin(
        self,
        manifest: dict[str, Any],
        initial_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ok, err = validate_plugin_manifest(manifest)
        if not ok:
            return {"success": False, "error": err}

        pid = str(manifest["id"]).strip()
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.plugins_dir / f"{pid}.json", manifest)

        with self._lock:
            cfg = _default_config_from_manifest(manifest)
            if isinstance(self._configs.get(pid), dict):
                cfg.update(self._configs[pid])
            if isinstance(initial_config, dict):
                cfg.update(initial_config)
            self._configs[pid] = cfg
            self._save_configs()

        inst = self._register_instance(manifest)
        if self._configs[pid].get("enabled", False):
            inst.start()

        return {
            "success": True,
            "plugin_id": pid,
            "message": f"플러그인 '{manifest.get('name', pid)}'이(가) 설치되었습니다.",
            "plugin": {
                "id": pid,
                "manifest": copy.deepcopy(inst.manifest),
                "config": copy.deepcopy(self._configs.get(pid, {})),
                "status": inst.get_status(),
            },
        }

    def install_template(self, template_id: str) -> dict[str, Any]:
        tid = str(template_id or "").strip()
        if not PLUGIN_ID_RE.match(tid):
            return {"success": False, "error": "유효하지 않은 템플릿 ID입니다."}
        tpl_path = self.templates_dir / f"{tid}.json"
        if not tpl_path.exists():
            return {"success": False, "error": f"공식 템플릿을 찾을 수 없습니다: {tid}"}
        try:
            with open(tpl_path, encoding="utf-8") as f:
                manifest = json.load(f)
        except Exception as e:
            return {"success": False, "error": f"템플릿 로드 실패: {e}"}
        return self.install_plugin(manifest)

    def uninstall_plugin(self, plugin_id: str) -> dict[str, Any]:
        pid = str(plugin_id or "").strip()
        with self._lock:
            inst = self._instances.pop(pid, None)
            if inst:
                inst.stop()
            self._configs.pop(pid, None)
            if pid == "kone_watcher":
                self._configs["_migrated_legacy_kone"] = True
            self._save_configs()

        pfile = self.plugins_dir / f"{pid}.json"
        if pfile.exists():
            try:
                pfile.unlink()
            except Exception as e:
                return {"success": False, "error": f"플러그인 파일 삭제 실패: {e}"}
        return {"success": True, "message": f"플러그인 '{pid}'이(가) 삭제되었습니다."}

    def update_plugin_config(self, plugin_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        pid = str(plugin_id or "").strip()
        with self._lock:
            inst = self._instances.get(pid)
            if not inst:
                return {"success": False, "error": f"설치되지 않은 플러그인입니다: {pid}"}
            cfg = dict(self._configs.get(pid) or _default_config_from_manifest(inst.manifest))
            for k, v in updates.items():
                if k == "interval_sec":
                    try:
                        cfg[k] = max(30, min(86400, int(v)))
                    except (TypeError, ValueError):
                        cfg[k] = 180
                elif k == "max_posts_per_check":
                    try:
                        cfg[k] = max(0, min(100, int(v)))
                    except (TypeError, ValueError):
                        cfg[k] = 0
                elif k in ("enabled", "subfolder"):
                    cfg[k] = bool(v)
                else:
                    cfg[k] = v
            self._configs[pid] = cfg
            self._save_configs()

        inst.restart()
        return {
            "success": True,
            "plugin_id": pid,
            "config": copy.deepcopy(self._configs[pid]),
            "status": inst.get_status(),
        }

    def check_now(self, plugin_id: str, dry_run: bool = False) -> dict[str, Any]:
        inst = self.get_instance(plugin_id)
        if not inst:
            return {"success": False, "error": f"설치되지 않은 플러그인입니다: {plugin_id}"}
        return inst.check_board(is_manual=True, dry_run=dry_run)

    def reset_plugin(self, plugin_id: str, rescan_latest: bool = False) -> dict[str, Any]:
        inst = self.get_instance(plugin_id)
        if not inst:
            return {"success": False, "error": f"설치되지 않은 플러그인입니다: {plugin_id}"}
        return inst.reset_watermark(rescan_latest=rescan_latest)

    def download_post(
        self, plugin_id: str, post_url: str, post_title: str = "", post_id: str = ""
    ) -> dict[str, Any]:
        inst = self.get_instance(plugin_id)
        if not inst:
            return {"success": False, "error": f"설치되지 않은 플러그인입니다: {plugin_id}"}
        return inst.download_post_by_url(post_url=post_url, post_title=post_title, post_id=post_id)

    def test_plugin_manifest(
        self,
        manifest: dict[str, Any],
        config_override: dict[str, Any] | None = None,
        inspect_first_post: bool = False,
    ) -> dict[str, Any]:
        """플러그인 JSON을 설치 전 드라이런 테스트하여 파싱된 게시글 미리보기를 반환합니다."""
        ok, err = validate_plugin_manifest(manifest)
        if not ok:
            return {"success": False, "error": err}

        cfg = _default_config_from_manifest(manifest)
        if isinstance(config_override, dict):
            cfg.update(config_override)

        temp_inst = PluginWatcherInstance(
            manifest=manifest,
            config_getter=lambda: cfg,
            download_manager=self.download_manager,
            state_dir=self.state_dir,
        )
        try:
            posts, fetch_err = temp_inst.fetch_posts(cfg)
            if fetch_err:
                return {"success": False, "error": fetch_err}
            sample_links: list[str] = []
            if inspect_first_post and posts:
                non_notice = [p for p in posts if not p.get("is_notice")]
                first_post = non_notice[0] if non_notice else posts[0]
                cands = temp_inst.extract_links_from_post(first_post, cfg)
                sample_links = [
                    str(c.get("url") or "") for c in cands if isinstance(c, dict) and c.get("url")
                ]
            return {
                "success": True,
                "total_posts": len(posts),
                "posts": posts[:10],
                "sample_links": sample_links[:10],
            }
        except Exception as e:
            return {"success": False, "error": f"테스트 실행 오류: {e}"}

    def export_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        inst = self.get_instance(plugin_id)
        if not inst:
            return None
        return copy.deepcopy(inst.manifest)

    def find_matching_board_plugins(self, url: str, enabled_only: bool = True) -> list[dict[str, Any]]:
        """주어진 URL이 등록된 감시 플러그인의 게시판 목록(board_url)과 일치하는 목록을 반환합니다."""
        if not url:
            return []
        matched: list[tuple[int, dict[str, Any]]] = []
        with self._lock:
            instances = list(self._instances.values())
        for inst in instances:
            try:
                cfg = inst.config_getter()
                if enabled_only and not bool(cfg.get("enabled", False)):
                    continue
                if inst.matches_board_url(url):
                    b_url = str(cfg.get("board_url") or "").strip()
                    qs_count = len([k for k in parse_qs(urlparse(b_url).query) if k.lower() not in ("page", "p")])
                    matched.append(
                        (
                            qs_count,
                            {
                                "id": inst.plugin_id,
                                "name": str(inst.manifest.get("name") or inst.plugin_id),
                                "enabled": bool(cfg.get("enabled", False)),
                                "base_subfolder": sanitize_folder_name(
                                    str(cfg.get("base_subfolder") or "").strip()
                                ),
                                "subfolder": bool(cfg.get("subfolder", True)),
                            },
                        )
                    )
            except Exception:
                continue
        matched.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in matched]

    def scan_board_page_html(
        self, url: str, page_html: str, plugin_id: str = ""
    ) -> dict[str, Any]:
        """브라우저에서 전달받은 게시판 목록 HTML을 일치하는 감시 플러그인으로 스캔합니다."""
        inst = self.get_instance(plugin_id) if plugin_id else None
        if inst is None:
            matches = self.find_matching_board_plugins(url)
            if not matches:
                return {
                    "success": False,
                    "error": "현재 페이지 주소와 일치하는 감시 플러그인이 등록되어 있지 않습니다.",
                }
            # 활성 플러그인 우선, 없으면 첫 번째 일치 플러그인 사용
            chosen = next((m for m in matches if m.get("enabled")), matches[0])
            inst = self.get_instance(chosen["id"])
        if inst is None:
            return {"success": False, "error": "감시 플러그인 인스턴스를 찾을 수 없습니다."}
        return inst.scan_list_from_html(page_html=page_html, page_url=url)

    def process_board_post_html(
        self,
        plugin_id: str,
        post_url: str,
        page_html: str,
        post_title: str = "",
        post_id: str = "",
        category: str = "",
        post_time: str = "",
    ) -> dict[str, Any]:
        """브라우저에서 전달받은 게시글 HTML을 해당 감시 플러그인으로 처리(필터·기록·자동 다운로드)합니다."""
        inst = self.get_instance(plugin_id) if plugin_id else None
        if inst is None:
            return {"success": False, "error": "감시 플러그인 인스턴스를 찾을 수 없습니다."}
        return inst.process_post_from_html(
            post_url=post_url,
            page_html=page_html,
            post_title=post_title,
            post_id=post_id,
            category=category,
            post_time=post_time,
        )

    def mark_url_seen_across_plugins(self, url: str) -> None:
        if not url:
            return
        with self._lock:
            instances = list(self._instances.values())
        for inst in instances:
            try:
                if inst.matches_url(url):
                    inst.mark_post_seen(url)
            except Exception:
                pass

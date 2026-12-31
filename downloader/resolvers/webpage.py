"""웹페이지 및 커뮤니티 게시글(디시인사이드, 아카라이브, 코네, 네이버 블로그, 루리웹 등) 내 다운로드 링크 자동 검출 리졸버."""

import json
import logging
import re
from urllib.parse import parse_qs, unquote, unquote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..engine import fix_mojibake, sanitize_filename, sanitize_folder_name
from ..url_helper import (
    PASSWORD_REGEX,
    canonical_url_key,
    clean_url,
    decode_base64_string,
    normalize_obfuscated_cloud_urls,
    parse_download_candidates,
    unwrap_youtube_redirect,
    with_password,
)
from .base import BaseResolver
from .tistory import _text_excluding_size

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 커뮤니티/블로그/포럼 게시글 호스트 목록
COMMUNITY_HOSTS = (
    "dcinside.com",
    "kone.gg",
    "arca.live",
    "ruliweb.com",
    "blog.naver.com",
    "post.naver.com",
    "clien.net",
    "fmkorea.com",
    "inven.co.kr",
    "ppomppu.co.kr",
    "quasarzone.com",
    "coolenjoy.net",
    "dogdrip.net",
    "humoruniv.com",
    "etoland.co.kr",
    "tcafe2a.com",
    "reddit.com",
    "itch.io",
    "gamebanana.com",
    "kemono.su",
    "blogspot.com",
    "blogspot.kr",
    "blogger.com",
    "tistory.com",
    "velog.io",
    "brunch.co.kr",
    "medium.com",
    "github.io",
    "gitlab.io",
    "notion.site",
    "gitbook.io",
    "wordpress.com",
    "wixsite.com",
    "youtube.com",
    "youtu.be",
)

# 일반 웹사이트에서 게시글/문서 뷰어로 판단할 경로 패턴
ARTICLE_PATH_REGEX = re.compile(
    r"/(?:board/view|mgallery/board/view|mini/board/view|bbs/board\.php|article|articles|post|posts|entry|threads|topic|project|projects|patch|patches|release|releases|download|downloads|game|games|view|\d{4}/\d{2})(?:/|$|\?)",
    re.I,
)

# 직다운로드 파일로 인정할 확장자 목록
DOWNLOADABLE_EXTENSIONS = (
    ".zip",
    ".7z",
    ".rar",
    ".tar",
    ".gz",
    ".bz2",
    ".xz",
    ".zst",
    ".tgz",
    ".tbz2",
    ".alz",
    ".egg",
    ".z01",
    ".z02",
    ".z03",
    ".z04",
    ".z05",
    ".z06",
    ".z07",
    ".z08",
    ".z09",
    ".z10",
    ".001",
    ".002",
    ".003",
    ".004",
    ".005",
    ".006",
    ".007",
    ".008",
    ".009",
    ".010",
    ".r00",
    ".r01",
    ".r02",
    ".r03",
    ".r04",
    ".r05",
    ".a00",
    ".a01",
    ".a02",
    ".a03",
    ".iso",
    ".bin",
    ".cue",
    ".img",
    ".chd",
    ".rvz",
    ".wbfs",
    ".wad",
    ".mdf",
    ".mds",
    ".nsp",
    ".nsz",
    ".xci",
    ".xcz",
    ".nca",
    ".nro",
    ".ovl",
    ".3ds",
    ".cia",
    ".nds",
    ".gba",
    ".gbc",
    ".gb",
    ".sfc",
    ".smc",
    ".nes",
    ".fds",
    ".md",
    ".gen",
    ".pce",
    ".cdi",
    ".gdi",
    ".vpk",
    ".pbp",
    ".cso",
    ".pkg",
    ".apk",
    ".apks",
    ".xapk",
    ".ipa",
    ".exe",
    ".msi",
    ".dmg",
    ".deb",
    ".rpm",
    ".appimage",
    ".ips",
    ".bps",
    ".ups",
    ".xdelta",
    ".ppf",
    ".ct",
    ".pak",
    ".mod",
    ".unitypackage",
    ".torrent",
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".webm",
    ".mp3",
    ".flac",
    ".wav",
    ".ogg",
    ".pdf",
    ".epub",
    ".cbz",
    ".cbr",
)

# 웹페이지 HTML 파싱 대상에서 제외해 DirectLinkResolver로 직행해야 할 텍스트/패치/문서 확장자
NON_WEBPAGE_DIRECT_EXTENSIONS = (
    ".txt",
    ".pnach",
    ".cht",
    ".ini",
    ".cfg",
    ".conf",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".csv",
    ".tsv",
    ".log",
    ".nfo",
    ".srt",
    ".ass",
    ".ssa",
    ".smi",
    ".sub",
    ".vtt",
    ".sav",
    ".srm",
    ".mcr",
    ".mcd",
    ".doc",
    ".docx",
    ".hwp",
    ".hwpx",
    ".rtf",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".patch",
    ".diff",
)

# 분할 압축 파일 확장자 정규식 (.z01~.z999, .r00~.r99, .s00~.s99, .a00~.a99, .001~.9999 등)
SPLIT_ARCHIVE_REGEX = re.compile(
    r"\.(?:z\d{2,3}|r\d{2,3}|s\d{2,3}|a\d{2,3}|c\d{2,3}|\d{3,4})$",
    re.I,
)


def _is_naver_attachment_url(url: str) -> bool:
    """네이버 블로그/카페 등 전용 첨부파일 다운로드 도메인 여부를 판별합니다."""
    if not url:
        return False
    try:
        host = (urlparse(url).hostname or "").lower()
        return host in (
            "download.blog.naver.com",
            "blogfiles.pstatic.net",
            "attach.mail.naver.com",
        )
    except Exception:
        return False


IMAGE_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".svg",
    ".ico",
    ".avif",
)

# 게시글 제목 뒤에 붙는 사이트 접미사 제거 패턴
TITLE_SUFFIX_REGEX = re.compile(
    r"\s*(?:"
    r"-\s*[^-|]+\s*\|\s*(?:Kone|코네).*|"
    r"[-|:]\s*(?:[^-|:]*(?:갤러리|디시인사이드|dcinside|아카라이브|arca\.live|루리웹|네이버\s*블로그|클리앙|에펨코리아|인벤|퀘이사존|Kone|코네|YouTube).*)"
    r")$",
    re.I,
)


def _is_youtube_page_url(url: str) -> bool:
    if not url:
        return False
    try:
        host = (urlparse(url.strip()).hostname or "").lower()
        return (
            host == "youtube.com"
            or host.endswith(".youtube.com")
            or host == "youtu.be"
            or host.endswith(".youtu.be")
        )
    except Exception:
        return False


def _extract_youtube_info(html_text: str) -> tuple[str, str, list[str]]:
    """YouTube 페이지 HTML에서 (영상 제목, 설명 텍스트, 설명란 리다이렉트 해제 URL 목록)을 추출합니다."""
    yt_title = ""
    yt_desc = ""
    redirect_urls: list[str] = []

    if not html_text:
        return yt_title, yt_desc, redirect_urls

    # 1. ytInitialPlayerResponse JSON 안전 파싱 (videoDetails.title / shortDescription)
    decoder = json.JSONDecoder()
    for m_pr in re.finditer(r"ytInitialPlayerResponse\s*=\s*\{", html_text):
        brace_idx = m_pr.end() - 1
        try:
            obj, _end = decoder.raw_decode(html_text, brace_idx)
            if isinstance(obj, dict):
                vd = obj.get("videoDetails") or {}
                if isinstance(vd, dict):
                    yt_title = str(vd.get("title") or "").strip()
                    yt_desc = str(vd.get("shortDescription") or "").strip()
                    if yt_title or yt_desc:
                        break
        except Exception:
            continue

    # 2. 영상 설명(event=video_description) 내 youtube.com/redirect?q=... 링크 추출
    seen_redir: set[str] = set()
    for m_redir in re.finditer(
        r"https?://(?:www\.|m\.)?youtube\.com/redirect\?[^\"'<>\s]+",
        html_text,
        re.I,
    ):
        raw_redir = (
            m_redir.group(0)
            .replace("\\u0026", "&")
            .replace("&amp;", "&")
            .rstrip("\\")
        )
        if "event=video_description" not in raw_redir:
            continue
        target = unwrap_youtube_redirect(raw_redir)
        if target and target != raw_redir and target not in seen_redir:
            seen_redir.add(target)
            redirect_urls.append(target)

    return yt_title, yt_desc, redirect_urls

# 게시글 본문 설치 안내 등에 참고용으로 자주 링크되는 범용 보조 패처/에뮬레이터 유틸리티 도구 패턴
UTILITY_TOOL_REGEX = re.compile(
    r"(?:/xdelta(?:-gpl)?(?:/|$)|/DeltaPatcher(?:/|$)|/CheatDevice|/flips(?:/|$)|/Lunar-IPS(?:/|$)|/pcsx2(?:/|$)|/rpcs3(?:/|$)|/yuzu(?:/|$)|/ryujinx(?:/|$)|/citra(?:/|$)|/dolphin(?:/|$))",
    re.I,
)


def _decode_response_html(resp: requests.Response) -> str:
    """Content-Type에 charset이 누락되어 ISO-8859-1로 오판된 응답도 UTF-8로 안전하게 디코딩합니다."""
    enc = (resp.encoding or "").lower()
    if not enc or enc in ("iso-8859-1", "latin-1", "latin1", "ascii"):
        for candidate in ("utf-8", "cp949", "euc-kr"):
            try:
                return resp.content.decode(candidate)
            except Exception:
                pass
    return fix_mojibake(resp.text)


def _has_downloadable_extension(url_or_name: str) -> bool:
    if not url_or_name:
        return False
    lower = unquote(url_or_name).lower().split("#")[0]
    path_part = lower.split("?")[0]
    if (
        any(path_part.endswith(ext) for ext in DOWNLOADABLE_EXTENSIONS)
        or bool(SPLIT_ARCHIVE_REGEX.search(path_part))
        or _is_naver_attachment_url(url_or_name)
    ):
        return True
    parsed = urlparse(url_or_name)
    if parsed.query:
        qs = parse_qs(parsed.query)
        for key in ("f_no", "filename", "file", "name", "knm", "attach"):
            for val in qs.get(key, []):
                val_lower = unquote(val).lower()
                if any(
                    val_lower.endswith(ext) for ext in DOWNLOADABLE_EXTENSIONS
                ) or bool(SPLIT_ARCHIVE_REGEX.search(val_lower)):
                    return True
    return False


def _is_image_url_or_name(url_or_name: str) -> bool:
    if not url_or_name:
        return False
    lower = unquote(url_or_name).lower().split("#")[0]
    path_part = lower.split("?")[0]
    if any(path_part.endswith(ext) for ext in IMAGE_EXTENSIONS):
        return True
    parsed = urlparse(url_or_name)
    if parsed.query:
        qs = parse_qs(parsed.query)
        for key in ("f_no", "filename", "file", "name", "knm"):
            for val in qs.get(key, []):
                if any(unquote(val).lower().endswith(ext) for ext in IMAGE_EXTENSIONS):
                    return True
    return False


def _extract_post_title(soup: BeautifulSoup, url: str = "") -> str:
    """다양한 커뮤니티/블로그 HTML에서 게시글 제목을 정제하여 추출합니다."""
    selectors = (
        ".title_subject",  # 디시인사이드 PC
        ".gallview-tit-box .tit",  # 디시인사이드 모바일
        ".article-head .title-row .title",  # 아카라이브
        ".se-title-text",  # 네이버 블로그 SmartEditor ONE
        "#postViewArea .pcol1",  # 네이버 블로그 구형
        ".subject_inner_text",  # 루리웹
        ".np_18px_span",  # 에펨코리아
        ".post_subject span",  # 클리앙
        "article h1",
        "main h1",
        ".entry-title",
        ".post-title",
        ".view_title",
        "h1",
    )
    for sel in selectors:
        el = soup.select_one(sel)
        if el:
            txt = fix_mojibake(el.get_text(" ", strip=True))
            if txt and len(txt) >= 2:
                cleaned = TITLE_SUFFIX_REGEX.sub("", txt).strip()
                return sanitize_folder_name(cleaned or txt)

    for meta_sel in ('meta[property="og:title"]', 'meta[name="twitter:title"]'):
        meta = soup.select_one(meta_sel)
        if meta and meta.get("content"):
            txt = fix_mojibake(str(meta.get("content")).strip())
            if txt:
                cleaned = TITLE_SUFFIX_REGEX.sub("", txt).strip()
                return sanitize_folder_name(cleaned or txt)

    if soup.title and soup.title.string:
        txt = fix_mojibake(soup.title.string.strip())
        cleaned = TITLE_SUFFIX_REGEX.sub("", txt).strip()
        return sanitize_folder_name(cleaned or txt)

    return "Web_Post"


def _find_content_containers(soup: BeautifulSoup) -> list:
    """게시글 본문 영역 컨테이너들을 우선순위에 따라 반환합니다."""
    selectors = (
        "#post-article",  # Kone.gg 본문 컨테이너
        ".write_div",  # 디시인사이드 PC 본문
        ".thum-txtin",  # 디시인사이드 모바일 본문
        ".gallview-contents",  # 디시인사이드 모바일 전체
        ".article-body .fr-view",  # 아카라이브 본문
        ".article-body",
        ".se-main-container",  # 네이버 블로그 본문
        "#postViewArea",
        ".view_content",  # 루리웹 본문
        ".board_main_view",
        "article .xe_content",  # 에펨코리아 / XE 본문
        ".rd_body",
        ".post_article",  # 클리앙 본문
        ".post_content",
        ".entry-content",  # 티스토리 / 워드프레스
        ".post-body",  # 블로그스팟(Blogger) 본문
        ".post-entry",
        ".tt_article_useless_p_margin",
        ".article_skin",
        ".article-view",
        ".markdown-body",  # GitHub
        ".prose",  # Kone.gg / Tailwind prose
        "article",
        "main",
        '[role="main"]',
    )
    containers = []
    for sel in selectors:
        found = soup.select(sel)
        if found:
            containers.extend(found)
            break
    if not containers:
        containers = [soup.body or soup]
    return containers


def _html_to_lined_text(element) -> str:
    """HTML 요소의 줄바꿈(<br>, <p>, <div>, <li>)을 보존하여 텍스트로 변환합니다."""
    clone = BeautifulSoup(str(element), "html.parser")
    for br in clone.find_all("br"):
        br.replace_with("\n")
    for block in clone.find_all(
        ["p", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote", "pre"]
    ):
        block.append("\n")
    return clone.get_text()


class _DirectFileResponse(Exception):
    """WebPageResolver가 가져온 응답이 HTML 웹페이지가 아닌 직접 다운로드 파일일 때 전달하는 내부 신호."""

    def __init__(self, resolved: dict):
        super().__init__("direct file response")
        self.resolved = resolved


_SECONDARY_DIST_HOST_PATTERNS = (
    re.compile(r"^[a-z0-9-]+\.tistory\.com/(?:m/)?\d+", re.I),
    re.compile(r"^[a-z0-9-]+\.blogspot\.com/\d{4}/\d{2}/", re.I),
    re.compile(r"^(?:m\.)?blog\.naver\.com/[A-Za-z0-9_-]+/\d+", re.I),
    re.compile(r"^(?:m\.)?cafe\.naver\.com/(?:[A-Za-z0-9_-]+/\d+|ca-fe/cafes/\d+/articles/\d+)", re.I),
    re.compile(r"^(?:www\.)?kone\.gg/s/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+", re.I),
    re.compile(r"^(?:www\.)?postype\.com/post/\d+", re.I),
    re.compile(r"^gall\.dcinside\.com/(?:m?gallery/)?board/view/", re.I),
)
_SECONDARY_DIST_KEYWORDS_RE = re.compile(
    r"(?:다운|패치|배포|받기|자료|링크|download|patch|release)",
    re.I,
)
_SECONDARY_REF_SKIP_RE = re.compile(
    r"(?:참고\s*(?:했|하였|하고|하셔|용|링크|문서|자료|페이지)|원본\s*출처|레퍼런스|리뷰|공략|\breference\b)",
    re.I,
)
_SECONDARY_IGNORED_HOSTS = (
    "youtube.com",
    "youtu.be",
    "twitter.com",
    "x.com",
    "namu.wiki",
    "wikipedia.org",
    "discord.gg",
    "discord.com",
    "store.steampowered.com",
    "steamcommunity.com",
    "twitch.tv",
    "chzzk.naver.com",
    "instagram.com",
    "facebook.com",
    "retrodb.info",
    "redb.me",
)


def _extract_secondary_distribution_links(html_text: str, page_url: str) -> list[str]:
    """1차 게시글 본문에 직접 클라우드/첨부 링크가 없을 때 2차 배포처 게시글 링크(블로그/카페/티스토리 등)를 지능적으로 탐색합니다."""
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    containers = _find_content_containers(soup)
    page_clean = (page_url or "").split("#")[0].rstrip("/")
    page_host = (urlparse(page_url).hostname or "").lower()

    scored: list[tuple[int, str]] = []
    seen: set[str] = set()

    for container in containers:
        for a in container.find_all("a", href=True):
            raw_href = str(a.get("href") or "").strip()
            if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            full_u = urljoin(page_url, raw_href).split("#")[0].strip()
            if not full_u.lower().startswith(("http://", "https://")):
                continue
            if full_u.rstrip("/") == page_clean or full_u in seen:
                continue
            parsed = urlparse(full_u)
            host = (parsed.hostname or "").lower()
            if not host or any(host == ig or host.endswith("." + ig) for ig in _SECONDARY_IGNORED_HOSTS):
                continue
            if _is_image_url_or_name(full_u):
                continue

            host_and_path = f"{host}{parsed.path or ''}"
            is_known_post = any(pat.search(host_and_path) for pat in _SECONDARY_DIST_HOST_PATTERNS)

            anchor_txt = a.get_text(" ", strip=True)
            parent_el = a.find_parent(["p", "div", "li", "td"]) or a
            ctx_txt = parent_el.get_text(" ", strip=True)[:200]
            if _SECONDARY_REF_SKIP_RE.search(ctx_txt) and not _SECONDARY_DIST_KEYWORDS_RE.search(anchor_txt):
                continue

            score = 0
            if is_known_post:
                score += 3
            if _SECONDARY_DIST_KEYWORDS_RE.search(anchor_txt):
                score += 3
            elif _SECONDARY_DIST_KEYWORDS_RE.search(ctx_txt):
                score += 2
            if host != page_host:
                score += 1

            # 같은 도메인이면서 배포/다운로드 키워드도 없고 알려진 배포처 패턴도 아니면 제외
            if score < 4:
                continue
            seen.add(full_u)
            scored.append((score, full_u))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [u for _, u in scored[:2]]


class WebPageResolver(BaseResolver):
    """커뮤니티 게시글이나 일반 웹페이지 내부에 포함된 다운로드 링크를 검출하여 해석하는 리졸버."""

    name = "WebPage Post"

    def can_handle(self, url: str) -> bool:
        if not url:
            return False
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False

        # 이미 명백한 바이너리/텍스트/문서 파일 확장자를 가진 직링크는 DirectResolver로 넘김
        if _has_downloadable_extension(url):
            return False
        path_lower = (parsed.path or "").lower()
        if any(path_lower.endswith(ext) for ext in NON_WEBPAGE_DIRECT_EXTENSIONS):
            return False
        if "image.dcinside.com/download.php" in url.lower():
            return False

        host = (parsed.hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in COMMUNITY_HOSTS):
            return True

        if path_lower.endswith((".html", ".htm", ".php", ".asp", ".aspx", ".jsp")):
            return True

        if ARTICLE_PATH_REGEX.search(parsed.path or ""):
            return True

        # 경로 끝이 디렉터리(/)이거나 확장자가 없는 일반 웹 페이지 경로인 경우
        if not _is_image_url_or_name(url):
            clean_path = path_lower.rstrip("/")
            leaf = clean_path.split("/")[-1] if clean_path else ""
            if path_lower.endswith("/") or (leaf and "." not in leaf):
                return True

        return False

    def _fetch_html(
        self,
        url: str,
        options: dict | None = None,
        *,
        detect_direct_file: bool = False,
    ) -> tuple[str, str]:
        """대상 웹페이지의 HTML을 가져옵니다 (필요 시 네이버 블로그 프레임 추적 및 스텔스 브라우저 폴백)."""
        opts = options or {}
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        if opts.get("referer"):
            headers["Referer"] = str(opts["referer"])

        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()

        is_kone = "kone.gg" in host
        if is_kone:
            headers["User-Agent"] = (
                "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
            )

        need_browser = False
        html_text = ""
        final_url = url

        def _has_kone_content(doc_text: str) -> bool:
            if not doc_text:
                return False
            if "api.kone.gg/v1/article/get" in doc_text:
                return True
            return 'id="post-article"' in doc_text

        if not need_browser:
            try:
                with requests.Session() as session:
                    session.headers.update(headers)
                    resp = session.get(url, allow_redirects=True, timeout=20)
                    if is_kone and (
                        resp.status_code in (403, 429, 503)
                        or (resp.ok and not _has_kone_content(resp.text))
                    ):
                        resp_chrome = session.get(
                            url,
                            headers={"User-Agent": DEFAULT_USER_AGENT},
                            allow_redirects=True,
                            timeout=20,
                        )
                        if resp_chrome.ok and (
                            _has_kone_content(resp_chrome.text) or not resp.ok
                        ):
                            resp = resp_chrome

                    final_url = resp.url
                    if (
                        resp.status_code in (403, 429, 503)
                        or "Just a moment..." in resp.text
                        or "cf-browser-verification" in resp.text
                    ):
                        need_browser = True
                    else:
                        resp.raise_for_status()
                        if detect_direct_file:
                            ct_low = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                            cd_low = (resp.headers.get("Content-Disposition") or "").lower()
                            is_attachment = "attachment" in cd_low
                            is_non_html = bool(ct_low) and ct_low not in (
                                "text/html",
                                "application/xhtml+xml",
                            )
                            if is_attachment or is_non_html:
                                from ..engine import extract_filename_from_headers

                                direct_fn = extract_filename_from_headers(
                                    resp.headers, None
                                ) or sanitize_filename(
                                    unquote(urlparse(final_url).path.split("/")[-1])
                                )
                                direct_res: dict[str, object] = {
                                    "url": final_url,
                                    "filename": direct_fn or None,
                                    "source_service": "Direct",
                                }
                                cl_val = resp.headers.get("Content-Length") or ""
                                if cl_val.isdigit() and int(cl_val) > 0:
                                    direct_res["size"] = int(cl_val)
                                if opts.get("referer"):
                                    direct_res["referer"] = str(opts["referer"])
                                raise _DirectFileResponse(direct_res)
                        html_text = _decode_response_html(resp)
                        if is_kone and not _has_kone_content(html_text):
                            need_browser = True

                        # 네이버 블로그 mainFrame 언래핑
                        if (
                            "blog.naver.com"
                            in (urlparse(final_url).hostname or "").lower()
                        ):
                            soup_frame = BeautifulSoup(html_text, "html.parser")
                            main_frame = soup_frame.find(
                                ["iframe", "frame"], id="mainFrame"
                            )
                            if main_frame and main_frame.get("src"):
                                frame_url = urljoin(
                                    final_url, str(main_frame.get("src"))
                                )
                                resp_inner = session.get(
                                    frame_url,
                                    headers={"Referer": final_url},
                                    timeout=20,
                                )
                                if resp_inner.ok:
                                    html_text = _decode_response_html(resp_inner)
                                    final_url = resp_inner.url
            except _DirectFileResponse:
                raise
            except Exception as e:
                logger.warning(
                    f"[WebPageResolver] 일반 HTTP 요청 실패 ({e}) -> 브라우저 폴백 시도"
                )
                need_browser = True

        if need_browser or not html_text:
            try:
                from ..browser_solver import StealthBrowserSolver

                flaresolverr_url = str(opts.get("flaresolverr_url") or "")
                wait_sel = (
                    "#post-article, .prose, article, main"
                    if is_kone
                    else ".write_div, .article-body, .prose, article, main, body"
                )
                browser_html = StealthBrowserSolver.fetch_html(
                    url,
                    flaresolverr_url=flaresolverr_url,
                    wait_selector=wait_sel,
                    extra_wait_sec=2.5,
                    headless=True,
                )
                if browser_html:
                    html_text = browser_html
            except _DirectFileResponse:
                raise
            except Exception as e:
                logger.warning(f"[WebPageResolver] 스텔스 브라우저 패치 실패: {e}")

        if not html_text:
            raise ValueError(f"웹페이지 내용을 가져올 수 없습니다: {url}")

        return html_text, final_url

    def extract_candidates_from_html(
        self,
        html_text: str,
        page_url: str,
        options: dict | None = None,
    ) -> tuple[str, list[dict]]:
        """HTML 문서에서 게시글 제목과 다운로드 가능한 후보 링크 목록(우선순위 정렬)을 추출합니다."""
        from .dispatcher import default_dispatcher

        soup = BeautifulSoup(html_text, "html.parser")
        post_title = _extract_post_title(soup, page_url)
        containers = _find_content_containers(soup)

        specialized_resolvers = [
            r
            for r in default_dispatcher.resolvers
            if r.name not in ("WebPage Post", "Direct Link", "Tistory", "NaverCafe")
        ]

        from ..url_helper import (
            is_shortened_url,
            trim_url_trailing_prose,
            unshorten_url,
        )

        _REFERENCE_CITATION_RE = re.compile(
            r"(?:참고\s*(?:했|하였|하고|하셔|용|링크|문서|자료|페이지)|원본\s*출처|레퍼런스|\breference\b)",
            re.IGNORECASE,
        )

        def _is_github_single_file_url(u: str) -> bool:
            try:
                p = urlparse(u)
                h = (p.hostname or "").lower()
                if h == "raw.githubusercontent.com":
                    return True
                if h in ("github.com", "www.github.com"):
                    parts = [seg for seg in p.path.split("/") if seg]
                    if len(parts) >= 4 and parts[2].lower() in ("blob", "raw"):
                        return True
            except Exception:
                pass
            return False

        def _is_reference_citation_context(ctx: str) -> bool:
            if not ctx:
                return False
            return bool(_REFERENCE_CITATION_RE.search(ctx))

        def _find_line_context(full_text: str, target_url: str) -> str:
            if not full_text or not target_url:
                return ""
            needle = target_url.split("?")[0].split("#")[0]
            if len(needle) > 64:
                needle = needle[:64]
            for ln in full_text.splitlines():
                if needle in ln:
                    return ln.strip()
            return ""

        def _is_cloud_service_url(u: str) -> bool:
            if not u:
                return False
            if u.lower().startswith("magnet:"):
                return True
            if any(r.can_handle(u) for r in specialized_resolvers):
                return True
            if is_shortened_url(u):
                expanded = unshorten_url(u)
                if expanded and expanded != u:
                    return any(
                        r.can_handle(expanded) for r in specialized_resolvers
                    ) or _has_downloadable_extension(expanded)
            return False

        cloud_candidates: list[dict] = []
        direct_file_candidates: list[dict] = []
        seen_urls: set[str] = set()

        def _add_candidate(
            target_list: list[dict],
            u: str,
            name: str = "",
            pwd: str = "",
            extra_opts: dict | None = None,
            is_reference: bool = False,
        ):
            u_clean = clean_url(u)
            if not u_clean:
                return
            if is_shortened_url(u_clean):
                expanded = unshorten_url(u_clean)
                if expanded and expanded != u_clean:
                    u_clean = expanded
            # 현재 게시글 자기 자신 링크는 제외
            if u_clean.rstrip("/") == page_url.rstrip("/"):
                return
            # 사용자가 무시 목록(ignored_urls)에 등록한 주소/저장소는 자동 추출에서 제외
            from ..url_helper import is_ignored_url

            if is_ignored_url(u_clean):
                logger.info(f"[WebPageResolver] 무시 목록에 등록된 링크 제외: {u_clean}")
                return
            dedup_key = canonical_url_key(u_clean) or u_clean.split("#")[0]
            if dedup_key in seen_urls:
                return
            seen_urls.add(dedup_key)

            cand_opts = dict(options or {})
            cand_opts["referer"] = page_url
            if extra_opts:
                cand_opts.update(extra_opts)
            if pwd:
                cand_opts["password"] = pwd
                parsed_u = urlparse(u_clean)
                qs_u = parse_qs(parsed_u.query)
                if not any(
                    k in qs_u for k in ("pwd", "password", "dlkey", "code", "key")
                ):
                    u_clean = with_password(u_clean, pwd)

            target_list.append(
                {
                    "url": u_clean,
                    "name": name,
                    "options": cand_opts,
                    "_is_reference": is_reference,
                }
            )

        # 0. YouTube 영상 페이지인 경우 영상 제목, 설명(shortDescription), 설명란 리다이렉트(q=...) 링크 우선 추출
        if _is_youtube_page_url(page_url):
            yt_title, yt_desc, yt_redirect_urls = _extract_youtube_info(html_text)
            if yt_title:
                post_title = sanitize_folder_name(fix_mojibake(yt_title)) or post_title
            yt_pwd = ""
            if yt_desc:
                yt_pwd_m = PASSWORD_REGEX.search(yt_desc)
                yt_pwd = yt_pwd_m.group(1).strip() if yt_pwd_m else ""
                for yc in parse_download_candidates(
                    raw_text=yt_desc, single_referer=page_url
                ):
                    yc_url = unwrap_youtube_redirect(str(yc.get("url") or "").strip())
                    if not yc_url or _is_youtube_page_url(yc_url):
                        continue
                    yc_opts = dict(yc.get("options") or {})
                    yc_pwd = yc_opts.get("password") or yt_pwd
                    if _is_cloud_service_url(yc_url):
                        _add_candidate(
                            cloud_candidates,
                            yc_url,
                            name=yc.get("name", ""),
                            pwd=yc_pwd,
                            extra_opts=yc_opts,
                        )
                    elif _has_downloadable_extension(
                        yc_url
                    ) and not _is_image_url_or_name(yc_url):
                        _add_candidate(
                            direct_file_candidates,
                            yc_url,
                            name=yc.get("name", ""),
                            pwd=yc_pwd,
                            extra_opts=yc_opts,
                        )
            for redir_target in yt_redirect_urls:
                if _is_youtube_page_url(redir_target):
                    continue
                if _is_cloud_service_url(redir_target):
                    _add_candidate(cloud_candidates, redir_target, pwd=yt_pwd)
                elif _has_downloadable_extension(
                    redir_target
                ) and not _is_image_url_or_name(redir_target):
                    _add_candidate(direct_file_candidates, redir_target, pwd=yt_pwd)
            return post_title, cloud_candidates + direct_file_candidates

        # 1. 본문 컨테이너 내부의 <a> 태그 및 텍스트(Base64/난독화 링크/암호 포함) 정밀 스캔
        for container in containers:
            body_text = _html_to_lined_text(container)
            # 본문 전체에서 기본 암호 후보 추출 (링크 주변에 암호가 따로 적힌 경우 대비)
            global_pwd_match = PASSWORD_REGEX.search(body_text)
            fallback_body_pwd = (
                global_pwd_match.group(1).strip() if global_pwd_match else ""
            )

            # (a) <a> 태그 스캔
            for a in container.find_all("a", href=True):
                raw_href = str(a.get("href") or "").strip()
                if not raw_href or raw_href.startswith(
                    ("#", "javascript:", "mailto:", "tel:")
                ):
                    continue
                full_href = trim_url_trailing_prose(
                    normalize_obfuscated_cloud_urls(urljoin(page_url, raw_href))
                )

                # 주변 문맥(부모 블록 텍스트)에서 암호 및 참고/인용 문맥 탐색
                parent_block = a.find_parent(["p", "div", "li", "td"]) or a
                context_text = parent_block.get_text(" ", strip=True)
                is_ref_ctx = _is_reference_citation_context(context_text)
                ctx_pwd_m = PASSWORD_REGEX.search(context_text)
                link_pwd = (
                    ctx_pwd_m.group(1).strip() if ctx_pwd_m else fallback_body_pwd
                )

                link_text = _text_excluding_size(a)
                attr_fn = (
                    a.get("download")
                    or a.get("data-ke-file-name")
                    or a.get("data-filename")
                    or ""
                )
                explicit_name = attr_fn.strip() if isinstance(attr_fn, str) else ""

                if not explicit_name:
                    # 스마트에디터 ONE 및 티스토리 fileblock 등 첨부파일 모듈 구조 탐색
                    file_mod = a.find_parent(
                        class_=re.compile(
                            r"se-module-file|file_attach|attach_file|fileblock|file-block|file_box|tt-file",
                            re.I,
                        )
                    )
                    if file_mod:
                        fn_el = file_mod.select_one(
                            ".filename .name, span.name"
                        ) or file_mod.find(
                            class_=re.compile(r"se-file-name|file_name|filename", re.I)
                        )
                        ext_el = file_mod.find(
                            class_=re.compile(
                                r"se-file-extension|file_ext|file-extension", re.I
                            )
                        )
                        if fn_el and ext_el:
                            fn_str = _text_excluding_size(fn_el)
                            ext_str = ext_el.get_text(strip=True)
                            if ext_str and not fn_str.lower().endswith(ext_str.lower()):
                                explicit_name = f"{fn_str}{ext_str}"
                            else:
                                explicit_name = fn_str
                        elif fn_el:
                            explicit_name = _text_excluding_size(fn_el)

                if not explicit_name:
                    path_leaf = unquote(urlparse(full_href).path).split("/")[-1].strip()
                    if path_leaf and _has_downloadable_extension(path_leaf):
                        explicit_name = path_leaf

                if _is_cloud_service_url(full_href):
                    _add_candidate(
                        cloud_candidates,
                        full_href,
                        pwd=link_pwd,
                        is_reference=is_ref_ctx and _is_github_single_file_url(full_href),
                    )
                elif (
                    a.has_attr("download")
                    or explicit_name
                    or _has_downloadable_extension(full_href)
                ):
                    if not _is_image_url_or_name(full_href):
                        fn = explicit_name or (
                            link_text
                            if "." in link_text and not link_text.startswith("http")
                            else ""
                        )
                        _add_candidate(
                            direct_file_candidates,
                            full_href,
                            name=fn,
                            pwd=link_pwd,
                            is_reference=is_ref_ctx and not a.has_attr("download"),
                        )

            # (b) 본문 텍스트 전체에서 URL, Base64 인코딩 링크, ttps:// 난독화 링크, 암호 추출
            parsed_text_cands = parse_download_candidates(
                raw_text=body_text,
                single_referer=page_url,
            )
            for tc in parsed_text_cands:
                tc_url = tc.get("url", "")
                tc_opts = tc.get("options") or {}
                tc_pwd = tc_opts.get("password") or fallback_body_pwd
                tc_line_ctx = _find_line_context(body_text, tc_url)
                tc_is_ref = _is_reference_citation_context(tc_line_ctx)
                if _is_cloud_service_url(tc_url):
                    _add_candidate(
                        cloud_candidates,
                        tc_url,
                        name=tc.get("name", ""),
                        pwd=tc_pwd,
                        extra_opts=tc_opts,
                        is_reference=tc_is_ref and _is_github_single_file_url(tc_url),
                    )
                elif _has_downloadable_extension(tc_url) and not _is_image_url_or_name(
                    tc_url
                ):
                    _add_candidate(
                        direct_file_candidates,
                        tc_url,
                        name=tc.get("name", ""),
                        pwd=tc_pwd,
                        extra_opts=tc_opts,
                        is_reference=tc_is_ref,
                    )

            # (c) 줄바꿈으로 쪼개진 멀티라인 Base64 블록(aHR0cHM6, bWFnbmV0 등) 추가 탐지
            compact_text = re.sub(r"[\r\n\t ]+", "", body_text)
            for b64_m in re.finditer(
                r"(?:aHR0c|bWFnbmV0)[A-Za-z0-9+/_-]{8,}={0,2}|[A-Za-z0-9+/_-]{16,}={1,2}",
                compact_text,
            ):
                decoded_b64 = decode_base64_string(b64_m.group(0))
                if decoded_b64 and decoded_b64 != b64_m.group(0):
                    for sub_c in parse_download_candidates(
                        raw_text=decoded_b64, single_referer=page_url
                    ):
                        sub_u = sub_c.get("url", "")
                        sub_opts = sub_c.get("options") or {}
                        sub_pwd = sub_opts.get("password") or fallback_body_pwd
                        if _is_cloud_service_url(sub_u):
                            _add_candidate(
                                cloud_candidates,
                                sub_u,
                                pwd=sub_pwd,
                                extra_opts=sub_opts,
                            )
                        elif _has_downloadable_extension(
                            sub_u
                        ) or not _is_image_url_or_name(sub_u):
                            _add_candidate(
                                direct_file_candidates,
                                sub_u,
                                pwd=sub_pwd,
                                extra_opts=sub_opts,
                            )

        # 1-1. 특정 사이트에서 본문 외곽(사이드바/aside 등)에 다운로드 링크가 위치하여 컨테이너 스캔에서 누락된 경우 body 전체 보완 스캔
        if not cloud_candidates and not direct_file_candidates and soup.body and soup.body not in containers:
            for a in soup.body.find_all("a", href=True):
                raw_href = str(a.get("href") or "").strip()
                if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:", "tel:")):
                    continue
                full_href = normalize_obfuscated_cloud_urls(urljoin(page_url, raw_href))
                if _is_cloud_service_url(full_href):
                    _add_candidate(cloud_candidates, full_href)
                elif a.has_attr("download") or _has_downloadable_extension(full_href):
                    if not _is_image_url_or_name(full_href):
                        _add_candidate(direct_file_candidates, full_href)

        # 2. 디시인사이드 첨부파일 박스 (.appending_file li a) 확인
        for a in soup.select(".appending_file li a[href]"):
            href = urljoin(page_url, str(a.get("href") or "").strip())
            fn = a.get_text(strip=True)
            # 본문에 이미 클라우드/압축파일 링크가 있으면 단순 게시글 짤방(.png/.jpg 등)은 제외하고 실제 압축/실행 첨부파일만 포함
            if not _is_image_url_or_name(fn) and not _is_image_url_or_name(href):
                _add_candidate(direct_file_candidates, href, name=sanitize_filename(fn))

        # 3. 네이버 블로그 첨부파일 메타데이터 (encodedAttachFileData 및 aPostFiles[N]) 확인
        def _collect_naver_blog_attach_items(items_obj) -> None:
            if not isinstance(items_obj, list):
                return
            for item in items_obj:
                if not isinstance(item, dict):
                    continue
                f_url = (
                    item.get("encodedAttachFileUrl")
                    or item.get("attachFileUrl")
                    or item.get("encodedAttachFileUrlByMS949")
                )
                f_name = (
                    item.get("encodedAttachFileNameByUTF8")
                    or item.get("encodedAttachFileName")
                    or item.get("attachFileName")
                    or ""
                )
                if f_url:
                    _add_candidate(
                        direct_file_candidates,
                        str(f_url).strip(),
                        name=sanitize_filename(unquote_plus(str(f_name))) if f_name else "",
                    )

        m_naver_files = re.search(r"encodedAttachFileData\s*=\s*'([^']+)'", html_text)
        if m_naver_files:
            try:
                _collect_naver_blog_attach_items(
                    json.loads(unquote(m_naver_files.group(1)))
                )
            except Exception:
                pass

        for q_char, raw_json in re.findall(
            r"aPostFiles\[\d+\]\s*=\s*JSON\.parse\(\s*(['\"])((?:\\.|(?!\1).)*)\1",
            html_text,
            re.S,
        ):
            parsed_items = None
            candidates_to_try = [raw_json]
            if q_char == "'":
                candidates_to_try.append(raw_json.replace("\\'", "'"))
                candidates_to_try.append(raw_json.replace("\\'", ""))
                candidates_to_try.append(
                    raw_json.replace('\\"', '"').replace("\\/", "/").replace("\\'", "'")
                )
                candidates_to_try.append(
                    raw_json.replace('\\"', '"').replace("\\/", "/").replace("\\'", "")
                )
            else:
                candidates_to_try.append(raw_json.replace('\\"', '"').replace("\\/", "/"))
            for candidate_str in candidates_to_try:
                try:
                    parsed_items = json.loads(candidate_str)
                    break
                except Exception:
                    continue
            if parsed_items:
                _collect_naver_blog_attach_items(parsed_items)

        # 4. Kone.gg SSR 바이너리 데이터 (api.kone.gg/v1/article/get) 확인
        from ..kone_watcher import extract_kone_ssr_strings_from_soup

        ssr_strings = extract_kone_ssr_strings_from_soup(soup)
        if ssr_strings:
            ssr_text = "\n".join(ssr_strings)
            ssr_pwd_m = PASSWORD_REGEX.search(ssr_text)
            ssr_pwd = ssr_pwd_m.group(1).strip() if ssr_pwd_m else ""
            for sc in parse_download_candidates(
                raw_text=ssr_text, single_referer=page_url
            ):
                sc_url = sc.get("url", "")
                sc_opts = sc.get("options") or {}
                sc_pwd = sc_opts.get("password") or ssr_pwd
                if _is_cloud_service_url(sc_url):
                    _add_candidate(
                        cloud_candidates,
                        sc_url,
                        name=sc.get("name", ""),
                        pwd=sc_pwd,
                        extra_opts=sc_opts,
                    )
                elif _has_downloadable_extension(
                    sc_url
                ) and not _is_image_url_or_name(sc_url):
                    _add_candidate(
                        direct_file_candidates,
                        sc_url,
                        name=sc.get("name", ""),
                        pwd=sc_pwd,
                        extra_opts=sc_opts,
                    )

        # GitHub 릴리스 태그 페이지와 해당 태그의 개별 에셋 직링크가 공존하는 경우,
        # 릴리스 태그 페이지가 모든 에셋을 포함하므로 중복 다운로드를 방지하기 위해 태그 페이지를 우선 유지
        from ..url_helper import is_github_release_asset_of_tag

        # 전용 파일 호스팅/릴리스 클라우드 링크를 단일 GitHub blob/raw 파일 링크보다 우선 배치
        primary_cloud = [
            c for c in cloud_candidates if not _is_github_single_file_url(c.get("url", ""))
        ]
        github_single_files = [
            c for c in cloud_candidates if _is_github_single_file_url(c.get("url", ""))
        ]
        has_primary_download = bool(primary_cloud)

        raw_candidates = primary_cloud + github_single_files + direct_file_candidates
        tag_urls = [
            c["url"]
            for c in raw_candidates
            if "/releases/tag/" in c.get("url", "").lower()
        ]
        filtered_candidates = []
        for c in raw_candidates:
            c_url = c.get("url", "")
            if has_primary_download and c.get("_is_reference"):
                logger.info(
                    f"[WebPageResolver] 주요 클라우드 다운로드 링크가 존재하므로 본문 참고용 인용 링크 제외: {c_url}"
                )
                continue
            if "/releases/download/" in c_url.lower():
                if any(
                    is_github_release_asset_of_tag(c_url, t_url) for t_url in tag_urls
                ):
                    logger.info(
                        f"[WebPageResolver] 릴리스 태그 페이지가 이미 존재하므로 중복 에셋 링크 제외: {c_url}"
                    )
                    continue
            c.pop("_is_reference", None)
            filtered_candidates.append(c)

        return post_title, filtered_candidates

    def resolve_from_html(
        self,
        html_text: str,
        page_url: str,
        options: dict | None = None,
    ) -> dict:
        """주어진 HTML에서 다운로드 후보 링크들을 추출하고 첫 번째 유효한 작업을 해석하여 반환합니다."""
        from .dispatcher import default_dispatcher

        post_title, all_candidates = self.extract_candidates_from_html(
            html_text, page_url, options=options
        )
        if not all_candidates:
            low_html = (html_text or "").lower()
            is_cf_challenge = (
                "<title>just a moment...</title>" in low_html
                or "challenges.cloudflare.com" in low_html
                or "cf-browser-verification" in low_html
                or "_cf_chl_opt" in low_html
            )
            if is_cf_challenge:
                host_label = (urlparse(page_url).hostname or post_title or "대상 사이트")
                raise PermissionError(
                    f"Cloudflare 보안 확인(봇 차단)으로 인해 서버에서 '{host_label}' 본문을 읽을 수 없습니다. "
                    "브라우저에서 게시글을 직접 연 뒤 크롬 확장 프로그램으로 전송하거나, 본문의 다운로드 링크를 직접 입력해 주세요."
                )

            # 2차 배포처 링크 자동 추적 (최대 1홉): 본문에 클라우드/첨부 없이 다른 블로그·카페 배포글 링크만 있는 경우
            hop_depth = int((options or {}).get("_hop_depth") or 0)
            if hop_depth < 1:
                secondary_links = _extract_secondary_distribution_links(html_text, page_url)
                for sec_url in secondary_links:
                    logger.info(
                        "[WebPageResolver] 1차 게시글 '%s'에서 2차 배포처 링크 감지 -> 자동 추적: %s",
                        post_title,
                        sec_url,
                    )
                    sec_opts = dict(options or {})
                    sec_opts.pop("page_html", None)
                    sec_opts["_hop_depth"] = hop_depth + 1
                    sec_opts["referer"] = page_url
                    try:
                        sec_res = default_dispatcher.resolve(sec_url, options=sec_opts)
                        if isinstance(sec_res, dict) and sec_res.get("url"):
                            if options and options.get("subfolder"):
                                sec_res["subfolder"] = options["subfolder"]
                            elif post_title and post_title != "Web_Post" and not sec_res.get("subfolder"):
                                sec_res["subfolder"] = post_title
                            sec_res.setdefault("source_page_url", sec_url)
                            return sec_res
                    except Exception as sec_err:
                        logger.warning(
                            "[WebPageResolver] 2차 배포처 링크 추적 실패 (%s): %s",
                            sec_url,
                            sec_err,
                        )

            raise FileNotFoundError(
                f"게시글 '{post_title}' 본문에서 다운로드 가능한 클라우드 링크나 첨부파일을 찾을 수 없습니다."
            )

        logger.info(
            f"[WebPageResolver] 게시글 '{post_title}'에서 {len(all_candidates)}개의 다운로드 링크 감지: "
            f"{[c['url'] for c in all_candidates]}"
        )

        last_err = None
        primary_candidate_failed = False
        primary_err = None

        for idx, cand in enumerate(all_candidates):
            cand_url = cand["url"]
            is_utility = bool(UTILITY_TOOL_REGEX.search(cand_url))

            # 주 배포 파일(클라우드 드라이브 등)이 실패했을 때, 단순 가이드용 보조 패처/유틸리티 툴로 잘못 폴백되지 않도록 방어
            if primary_candidate_failed and is_utility:
                logger.info(
                    f"[WebPageResolver] 주 배포 파일 해석 실패 후 보조 유틸리티 도구({cand_url})로의 잘못된 폴백 방지"
                )
                continue

            cand_opts = dict(cand.get("options") or {})
            if cand.get("name") and not cand_opts.get("filename"):
                cand_opts["filename"] = cand["name"]

            try:
                # 자기 자신(WebPageResolver)으로 무한 재귀하지 않도록 리졸버 선택
                resolver = next(
                    (
                        r
                        for r in default_dispatcher.resolvers
                        if r.name != "WebPage Post" and r.can_handle(cand_url)
                    ),
                    None,
                )
                if not resolver:
                    continue
                resolved = resolver.resolve(cand_url, cand_opts)
                if cand.get("name") and (
                    not resolved.get("filename")
                    or resolved.get("filename") == "download.php"
                ):
                    resolved["filename"] = cand["name"]
                resolved_hdr_ref = ""
                if isinstance(resolved.get("headers"), dict):
                    for hk, hv in resolved["headers"].items():
                        if str(hk).lower() == "referer" and hv:
                            resolved_hdr_ref = str(hv)
                            break
                if not resolved.get("referer"):
                    resolved["referer"] = resolved_hdr_ref or page_url
                if (
                    isinstance(resolved.get("headers"), dict)
                    and not resolved_hdr_ref
                ):
                    resolved["headers"]["Referer"] = resolved["referer"]

                resolved["source_page_url"] = page_url
                if post_title and post_title != "Web_Post":
                    resolved["article_title"] = post_title
                    if options and options.get("subfolder"):
                        resolved["subfolder"] = options["subfolder"]
                    else:
                        resolved["subfolder"] = post_title
                else:
                    resolved.setdefault("article_title", post_title)
                    resolved.setdefault("subfolder", post_title)

                # 게시글 내 추가 다운로드 링크가 더 있다면 extra_jobs로 함께 큐에 등록 (중복 제거)
                remaining = all_candidates[idx + 1 :]
                if remaining:
                    from ..url_helper import canonical_url_key

                    extra_jobs = list(resolved.get("extra_jobs") or [])
                    seen_urls_in_post = {
                        canonical_url_key(cand_url) or cand_url,
                        canonical_url_key(resolved.get("url", ""))
                        or resolved.get("url", ""),
                    }
                    for ej in extra_jobs:
                        ej_u = ej.get("url", "")
                        seen_urls_in_post.add(canonical_url_key(ej_u) or ej_u)

                    for rem in remaining:
                        rem_u = rem.get("url", "")
                        rem_key = canonical_url_key(rem_u) or rem_u
                        if rem_key in seen_urls_in_post:
                            continue
                        seen_urls_in_post.add(rem_key)
                        rem_options = dict(rem.get("options") or {})
                        rem_options.pop("page_html", None)
                        rem_options["source_page_url"] = page_url
                        if post_title and post_title != "Web_Post":
                            rem_options.setdefault("article_title", post_title)
                        if options and options.get("subfolder"):
                            rem_options.setdefault("subfolder", options["subfolder"])
                        extra_jobs.append(
                            {
                                "url": rem_u,
                                "filename": rem.get("name", ""),
                                "options": rem_options,
                            }
                        )
                    resolved["extra_jobs"] = extra_jobs

                return resolved
            except _DirectFileResponse:
                raise
            except Exception as e:
                logger.warning(
                    f"[WebPageResolver] 후보 링크 해석 실패 ({cand_url}): {e}"
                )
                last_err = e
                if not is_utility and primary_err is None:
                    primary_candidate_failed = True
                    primary_err = e

        if primary_err:
            raise primary_err
        if last_err:
            raise last_err
        raise FileNotFoundError(
            f"게시글 '{post_title}' 내 다운로드 링크를 해석하지 못했습니다."
        )

    def resolve(self, url: str, options: dict | None = None) -> dict:
        preloaded_html = (
            options.get("page_html")
            if isinstance(options, dict) and isinstance(options.get("page_html"), str)
            else ""
        )
        if preloaded_html.strip():
            logger.info(
                "[WebPageResolver] 브라우저 전달 page_html(%d bytes)을 사용해 서버 재요청 없이 본문 파싱: %s",
                len(preloaded_html),
                url,
            )
            try:
                return self.resolve_from_html(preloaded_html, url, options=options)
            except FileNotFoundError:
                # 네이버 블로그/카페 등 외곽 iframe 껍데기 HTML이 전달된 경우 서버 측 언래핑 요청으로 자동 폴백
                logger.info(
                    "[WebPageResolver] 전달된 page_html에서 링크 미발견 -> 서버 측 페이지 조회(iframe 언래핑 포함)로 폴백: %s",
                    url,
                )

        try:
            html_text, final_url = self._fetch_html(
                url, options=options, detect_direct_file=True
            )
        except _DirectFileResponse as direct_sig:
            return direct_sig.resolved
        return self.resolve_from_html(html_text, final_url, options=options)

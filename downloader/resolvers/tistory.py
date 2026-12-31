"""티스토리 (Tistory) 및 카카오/다음 CDN 첨부파일 리졸버."""

import logging
import mimetypes
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from bs4.element import NavigableString

from ..engine import _MIME_MAP, DEFAULT_USER_AGENT, extract_filename_from_headers
from .base import BaseResolver

logger = logging.getLogger(__name__)


# 첨부파일 직링크 URL 패턴
_ATTACH_URL_PATTERN = re.compile(
    r"(?:daumcdn\.net/(?:cfile|tfile)/|(?:blog\.)?kakaocdn\.net/dna?/|/attachment/|cfile\d+\.uf\.(?:tistory|daum)\.net/)"
)

# 이미지 확장자 (첨부파일이 아닌 본문 뷰어/라이트박스 필터링용)
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp")

# 파일명 끝에 용량 배지 문자열(예: 19.53MB, 11.86MB)이 붙어 있는 경우 정리
_TRAILING_FILESIZE_RE = re.compile(
    r"(\.[a-zA-Z0-9]{1,8}(?:\.\d{3})?)(?:\s*\d+(?:\.\d+)?\s*[KMGTPE]i?B|\s+\d+(?:\.\d+)?\s*B)$",
    re.I,
)


def _strip_trailing_filesize(text: str) -> str:
    """파일명 뒤에 잘못 결합된 용량 문자열(예: .7z.06511.86MB -> .7z.065)을 제거합니다."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return ""
    return _TRAILING_FILESIZE_RE.sub(r"\1", cleaned).strip()


def _text_excluding_size(node: Any) -> str:
    """요소 내부 텍스트 중 .size / .file-size 등 용량 배지 요소를 제외한 순수 텍스트를 추출합니다."""
    if node is None:
        return ""
    parts: list[str] = []
    for desc in node.descendants:
        if not isinstance(desc, NavigableString):
            continue
        in_size = False
        parent = desc.parent
        while parent is not None and parent is not node:
            classes = parent.get("class") or []
            if any("size" in str(c).lower() for c in classes):
                in_size = True
                break
            parent = parent.parent
        if not in_size:
            parts.append(str(desc))
    return _strip_trailing_filesize("".join(parts))


def _extract_clean_link_filename(a_tag: Any, parent_fig: Any = None) -> str:
    """티스토리 첨부파일 <a> 및 부모 컨테이너에서 용량 문자열 없이 순수 파일명을 추출합니다."""
    for attr_name in ("download", "data-ke-file-name", "data-filename"):
        attr_val = a_tag.get(attr_name)
        if isinstance(attr_val, str) and attr_val.strip():
            return _strip_trailing_filesize(attr_val)

    containers = [c for c in (a_tag, parent_fig) if c is not None]
    selectors = (
        ".filename .name",
        "span.name",
        ".se-file-name",
        ".file_name",
        ".filename",
        ".name",
    )
    for container in containers:
        for sel in selectors:
            el = container.select_one(sel)
            if el is not None:
                candidate = _text_excluding_size(el)
                if candidate:
                    return candidate

    raw_a = _text_excluding_size(a_tag)
    if raw_a and not raw_a.startswith(("http://", "https://")):
        return raw_a

    if parent_fig is not None:
        raw_fig = _text_excluding_size(parent_fig)
        if raw_fig and not raw_fig.startswith(("http://", "https://")):
            return raw_fig

    return ""


def _extract_filename_from_url(url_str: str) -> str:
    """URL 경로(실제 파일명) 또는 knm 쿼리 파라미터에서 파일명을 추출합니다."""
    parsed_u = urlparse(url_str)
    base = unquote(parsed_u.path.split("/")[-1]).strip()
    if base and "." in base and not base.lower().startswith("tfile."):
        return base
    qs = parse_qs(parsed_u.query)
    if "knm" in qs and qs["knm"]:
        knm_val = unquote(qs["knm"][0].strip())
        if knm_val:
            return knm_val
    return base if base and "." in base else ""


def _extract_filename_from_fragment(fragment: str) -> str:
    """URL의 해시 프래그먼트(#filename=foo.rar 또는 #foo.rar)에서 파일명을 추출합니다."""
    if not fragment:
        return ""
    frag = fragment.strip()
    if frag.lower().startswith("filename="):
        return unquote(frag[9:].strip().strip("\"'"))
    if "." in frag and not frag.startswith("/"):
        return unquote(frag)
    return ""


class TistoryResolver(BaseResolver):
    """티스토리 블로그 게시글 첨부파일 및 다음/카카오 CDN 직링크 리졸버."""

    name = "Tistory"

    def can_handle(self, url: str) -> bool:
        if not url:
            return False
        try:
            p = urlparse(url.strip())
        except Exception:
            return False

        host = (p.hostname or "").lower()

        # 1. 티스토리 블로그 게시글/첨부파일 도메인 (*.tistory.com, 포털 메인/관리/카테고리 제외)
        if host.endswith(".tistory.com") and host not in ("www.tistory.com", "m.tistory.com"):
            path_low = (p.path or "").strip().lower()
            if path_low in ("", "/", "/m", "/m/", "/rss", "/rss/", "/manage", "/manage/", "/guestbook", "/guestbook/"):
                return False
            if path_low.startswith(("/auth/", "/member/", "/manage/", "/category/", "/tag/", "/search/", "/archive/")):
                return False
            return True

        # 2. 다음 CDN 파일 링크 (*.daumcdn.net/cfile/ 또는 /tfile/)
        if host.endswith(".daumcdn.net") and (
            "/cfile/" in p.path or "/tfile/" in p.path
        ):
            return True

        # 3. 카카오 CDN 파일 링크 (*.kakaocdn.net/dn/ 또는 /dna/)
        if (
            host == "blog.kakaocdn.net" or host.endswith(".kakaocdn.net")
        ) and p.path.startswith(("/dn/", "/dna/")):
            return True

        # 4. 구형 cfile 서버 (cfile*.uf.tistory.com, cfile*.uf.daum.net)
        if host.startswith("cfile") and (
            host.endswith(".tistory.com") or host.endswith(".daum.net")
        ):
            return True

        return False

    def is_direct_attachment_url(self, url: str) -> bool:
        """주어진 URL이 블로그 게시글이 아닌 파일 다운로드 직링크인지 판별합니다."""
        p = urlparse(url.strip())
        host = (p.hostname or "").lower()
        if host.endswith(".daumcdn.net") and (
            "/cfile/" in p.path or "/tfile/" in p.path
        ):
            return True
        if (
            host == "blog.kakaocdn.net" or host.endswith(".kakaocdn.net")
        ) and p.path.startswith(("/dn/", "/dna/")):
            return True
        if host.startswith("cfile") and (
            host.endswith(".tistory.com") or host.endswith(".daum.net")
        ):
            return True
        if "/attachment/" in p.path:
            return True
        return False

    def resolve(self, url: str, options: dict | None = None) -> dict:
        url = url.strip()
        p = urlparse(url)
        options = options or {}

        # 1. URL fragment(#filename=...)에서 명시된 파일명 확인
        frag_filename = _extract_filename_from_fragment(p.fragment)
        clean_url = url.split("#")[0] if "#" in url else url

        with requests.Session() as session:
            session.headers.update(
                {
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Referer": options.get("referer") or "https://tistory.com/",
                }
            )

            # 2. 직링크(daumcdn, kakaocdn, attachment)인 경우
            if self.is_direct_attachment_url(clean_url):
                filename = frag_filename or options.get("filename") or ""

                # URL 패스(실제 파일명) 우선 추출 후 knm 파라미터 폴백
                if not filename:
                    filename = _extract_filename_from_url(clean_url)

                # 파일명이 없거나 확장자가 없는 경우 HEAD(미지원/404 시 GET)로 메타데이터 확인
                if not filename or "." not in filename:
                    try:
                        head_resp = session.head(
                            clean_url, timeout=10, allow_redirects=True
                        )
                        if head_resp.status_code in (404, 405, 501):
                            head_resp.close()
                            head_resp = session.get(
                                clean_url,
                                timeout=10,
                                allow_redirects=True,
                                stream=True,
                            )
                        try:
                            extracted_cd_fn = extract_filename_from_headers(
                                head_resp.headers, None
                            )
                            if extracted_cd_fn:
                                filename = extracted_cd_fn

                            # Content-Disposition이 없으면 Content-Type을 통해 확장자 보완
                            if not filename or "." not in filename:
                                ct = (
                                    head_resp.headers.get("Content-Type", "")
                                    .split(";")[0]
                                    .strip()
                                    .lower()
                                )
                                ext = (
                                    _MIME_MAP.get(ct)
                                    or mimetypes.guess_extension(ct)
                                    or ""
                                )
                                if ext:
                                    base_name = (
                                        filename
                                        or unquote(p.path.split("/")[-1])
                                        or "attachment"
                                    )
                                    if not base_name.endswith(ext):
                                        filename = f"{base_name}{ext}"
                        finally:
                            head_resp.close()
                    except Exception as e:
                        logger.warning(f"직링크 메타데이터 확인 실패: {e}")

                return {
                    "url": clean_url,
                    "filename": filename,
                    "headers": {
                        "User-Agent": DEFAULT_USER_AGENT,
                        "Referer": options.get("referer") or "https://tistory.com/",
                    },
                    "cookies": "",
                    "referer": options.get("referer") or "https://tistory.com/",
                    "source_service": "Tistory",
                }

            # 3. 티스토리 게시글 URL인 경우 크롤링하여 첨부파일 목록 추출
            logger.info(f"티스토리 게시글 분석 시작: {clean_url}")
            resp = session.get(clean_url, timeout=15)
            resp.raise_for_status()

            soup = BeautifulSoup(resp.text, "html.parser")

            # 게시글 제목 추출
            og_title = soup.find("meta", property="og:title")
            og_content = og_title.get("content") if og_title else None
            post_title = (
                og_content.strip()
                if isinstance(og_content, str) and og_content.strip()
                else (
                    soup.title.get_text(strip=True) if soup.title else "티스토리_게시글"
                )
            )

            # 본문 영역 탐색
            article = (
                soup.find("div", class_="entry-content")
                or soup.find("div", class_="article")
                or soup.find("div", class_="tt_article_useless_p_margin")
                or soup.find("div", class_="article_skin")
                or soup.find("div", class_="article-view")
                or soup.find("div", class_="post-content")
                or soup.find("div", class_="contents_style")
                or soup.find("div", class_="content")
                or soup.find("article")
                or soup
            )

            file_items = []
            seen_urls = set()

            for a in article.find_all("a", href=True):
                raw_href = a.get("href")
                if not raw_href or not isinstance(raw_href, str):
                    continue
                href = raw_href.strip()
                if not href or href.startswith("#") or href.startswith("javascript:"):
                    continue

                full_url = urljoin(clean_url, href)
                # 해시 제거된 순수 URL 기준 중복 방지
                url_no_hash = full_url.split("#")[0]
                if url_no_hash in seen_urls:
                    continue

                filename = ""
                is_attach = False

                # (1) 부모 파일 블록 컨테이너 확인 (modern tistory: figure.fileblock 등)
                parent_fig = a.find_parent(
                    class_=re.compile(
                        r"file-attachment|file_box|file-block|fileblock|tt-file"
                    )
                )
                if parent_fig:
                    is_attach = True

                # (2) 첨부파일 URL 패턴 확인 (daumcdn / kakaocdn dn|dna / cfile)
                if not is_attach and _ATTACH_URL_PATTERN.search(full_url):
                    is_attach = True

                # (3) 명시적 파일명 속성 확인 (download, data-ke-file-name, data-filename)
                for attr_name in ("download", "data-ke-file-name", "data-filename"):
                    attr_val = a.get(attr_name)
                    if isinstance(attr_val, str) and attr_val.strip():
                        is_attach = True
                        break

                if not is_attach:
                    continue

                # (4) 속성 -> .filename .name -> .size 제외 텍스트 순으로 순수 파일명 추출
                filename = _extract_clean_link_filename(a, parent_fig)

                # (5) URL 경로 또는 쿼리스트링(knm)에서 파일명 추출
                if not filename or filename in (
                    "다운로드",
                    "내려받기",
                    "download",
                    "FILE",
                ):
                    filename = _extract_filename_from_url(full_url)

                # (6) 단순 이미지 뷰어 링크 필터링 (아이콘이거나 명시적 첨부파일인 경우는 보존)
                if any(filename.lower().endswith(ext) for ext in _IMAGE_EXTENSIONS):
                    img_inside = a.find("img")
                    is_icon = img_inside and any(
                        k in (img_inside.get("src") or "")
                        for k in ("extension", "icon", "file")
                    )
                    if not is_icon and not a.has_attr("download") and not parent_fig:
                        continue

                if filename:
                    seen_urls.add(url_no_hash)
                    file_items.append(
                        {
                            "name": filename,
                            "url": full_url,
                            "referer": clean_url,
                        }
                    )

            if not file_items:
                from ..url_helper import (
                    is_ignored_url,
                    is_shortened_url,
                    parse_download_candidates,
                    unshorten_url,
                )
                from .dispatcher import default_dispatcher
                from .webpage import _has_downloadable_extension

                EXCLUDED_RESOLVER_NAMES = (
                    "Tistory",
                    "Direct",
                    "Direct Link",
                    "WebPage",
                    "WebPage Post",
                    "Naver Cafe",
                )

                # (1) 본문 영역(article) 내 <a> 태그에서 외부 다운로드 링크 수집 (본문 외 사이드바/태그/카테고리 탐색 방지)
                cand_items: list[dict] = []
                seen_cand_urls = set()

                target_container = article if article else soup

                for a in target_container.find_all("a", href=True):
                    raw_href = a.get("href")
                    if not raw_href or not isinstance(raw_href, str):
                        continue
                    href = raw_href.strip()
                    if not href or href.startswith("#") or href.startswith("javascript:"):
                        continue
                    full_u = urljoin(clean_url, href)
                    u_no_hash = full_u.split("#")[0]
                    if u_no_hash in seen_cand_urls or u_no_hash == clean_url:
                        continue

                    # 티스토리 내부 페이지(/tag/, /category/, 다른 글 등)는 외부 다운로드 후보에서 배제
                    try:
                        p_u = urlparse(full_u)
                        host_u = (p_u.hostname or "").lower()
                        if host_u == "tistory.com" or host_u.endswith(".tistory.com"):
                            if not _ATTACH_URL_PATTERN.search(full_u):
                                continue
                    except Exception:
                        pass

                    raw_txt = (
                        _extract_clean_link_filename(a)
                        or a.get("title")
                        or a.get("download")
                        or ""
                    )
                    link_txt = str(raw_txt).strip() if raw_txt else ""
                    link_txt = re.sub(r"^[\s▼▶▷►\-_]+", "", link_txt).strip()

                    cand_items.append({"url": full_u, "name": link_txt})
                    seen_cand_urls.add(u_no_hash)

                # (2) 본문 텍스트 내 평문 및 Base64 인코딩 링크 파싱
                raw_body_text = target_container.get_text("\n")
                text_cands = parse_download_candidates(
                    raw_text=raw_body_text, single_referer=clean_url
                )
                for tc in text_cands:
                    t_url = tc.get("url", "")
                    if not t_url or t_url == clean_url:
                        continue
                    t_no_hash = t_url.split("#")[0]
                    if t_no_hash in seen_cand_urls:
                        continue
                    try:
                        p_tu = urlparse(t_url)
                        host_tu = (p_tu.hostname or "").lower()
                        if host_tu == "tistory.com" or host_tu.endswith(".tistory.com"):
                            if not _ATTACH_URL_PATTERN.search(t_url):
                                continue
                    except Exception:
                        pass
                    cand_items.append(tc)
                    seen_cand_urls.add(t_no_hash)

                # (3) 외부 클라우드 리졸버 매칭 및 해석 (다중 링크는 extra_jobs로 큐잉)
                resolved_first = None
                extra_jobs = []
                last_cloud_err: Exception | None = None
                last_cloud_service = ""
                last_cloud_url = ""

                for cand in cand_items:
                    cand_url = cand.get("url", "")
                    if not cand_url:
                        continue
                    if is_ignored_url(cand_url):
                        logger.info(f"[TistoryResolver] 무시 목록에 등록된 링크 제외: {cand_url}")
                        continue
                    if is_shortened_url(cand_url):
                        expanded = unshorten_url(cand_url)
                        if expanded and expanded != cand_url:
                            cand_url = expanded

                    # 전문 클라우드 리졸버 매칭 확인
                    matched_resolver = next(
                        (
                            r
                            for r in default_dispatcher.resolvers
                            if r.name not in EXCLUDED_RESOLVER_NAMES
                            and r.can_handle(cand_url)
                        ),
                        None,
                    )
                    # 전문 클라우드가 아닐 경우 명시적인 파일 확장자(.zip, .rar 등) 직링크인지 확인
                    if not matched_resolver and _has_downloadable_extension(cand_url):
                        direct_res = next(
                            (r for r in default_dispatcher.resolvers if r.name == "Direct Link"),
                            None,
                        )
                        if direct_res:
                            matched_resolver = direct_res

                    if not matched_resolver:
                        continue

                    merged_opts = dict(options or {})
                    merged_opts.update(cand.get("options") or {})
                    if cand.get("name") and not merged_opts.get("filename"):
                        merged_opts["filename"] = cand["name"]
                    merged_opts.setdefault("referer", clean_url)
                    merged_opts.setdefault("subfolder", post_title)
                    merged_opts.setdefault("article_title", post_title)

                    if resolved_first is None:
                        try:
                            logger.info(
                                f"티스토리 본문에서 외부 클라우드 링크({matched_resolver.name}) 감지 및 해석: {cand_url}"
                            )
                            resolved_first = matched_resolver.resolve(cand_url, merged_opts)
                            resolved_first["source_page_url"] = clean_url
                            resolved_first.setdefault("article_title", post_title)
                            resolved_first.setdefault("subfolder", post_title)
                            resolved_fn = resolved_first.get("filename")
                            if cand.get("name") and (
                                not resolved_fn or resolved_fn.startswith("gdrive_")
                            ):
                                resolved_first["filename"] = cand["name"]
                        except Exception as e:
                            logger.warning(
                                f"티스토리 외부 클라우드 링크 해석 실패 ({cand_url}): {e}"
                            )
                            if last_cloud_err is None:
                                last_cloud_err = e
                                last_cloud_service = matched_resolver.name
                                last_cloud_url = cand_url
                            continue
                    else:
                        extra_jobs.append(
                            {
                                "url": cand_url,
                                "filename": cand.get("name", ""),
                                "options": merged_opts,
                            }
                        )

                if resolved_first:
                    if extra_jobs:
                        existing_extras = list(resolved_first.get("extra_jobs") or [])
                        existing_extras.extend(extra_jobs)
                        resolved_first["extra_jobs"] = existing_extras
                    return resolved_first

                try:
                    from .webpage import WebPageResolver

                    wp_res = WebPageResolver().resolve_from_html(
                        resp.text, clean_url, options=options
                    )
                    wp_res.setdefault("article_title", post_title)
                    wp_res.setdefault("subfolder", post_title)
                    wp_res["source_page_url"] = clean_url
                    return wp_res
                except Exception:
                    pass
                if last_cloud_err is not None:
                    raise type(last_cloud_err)(
                        f"티스토리 글 '{post_title}' 본문의 {last_cloud_service} 링크({last_cloud_url}) 해석 실패: {last_cloud_err}"
                    ) from last_cloud_err
                raise FileNotFoundError(
                    f"티스토리 글 '{post_title}'에서 다운로드 가능한 첨부파일을 찾을 수 없습니다."
                )

            logger.info(
                f"티스토리 게시글에서 {len(file_items)}개의 첨부파일을 발견했습니다."
            )

            first_file = file_items[0]
            return {
                "url": first_file["url"],
                "filename": first_file["name"],
                "headers": {
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Referer": clean_url,
                },
                "cookies": "",
                "referer": clean_url,
                "source_service": "Tistory",
                "files": file_items,
                "article_title": post_title,
                "subfolder": post_title,
            }

"""URL 및 Base64 인코딩 링크 처리 유틸리티 모듈."""

import base64
import ipaddress
import logging
import os
import re
import socket
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests

from .text_codec import (
    decode_encoded_blocks_in_text,
    try_smart_decrypt_token,
)

logger = logging.getLogger(__name__)

URL_REGEX = re.compile(r"https?://[^\s<>\"']+|magnet:\?[^\s<>\"']+")

# 커뮤니티 게시판 필터 우회를 위해 도메인의 '.'을 '?' / '/?' / '[.]' 등으로 치환하거나
# 'https://' 스킴을 생략해 올린 주요 클라우드/다운로드 공유 URL 자동 복원 규칙
_OBFUSCATED_DOT_SEP = r"(?:\.|/\?|\?\.|\.\?|\?|,|\[\.\]|\[dot\]|\(\.\)|\(dot\)|점)"


def _compile_obfuscated_cloud_rules() -> list[tuple[re.Pattern[str], str, bool]]:
    # (도메인 라벨 튜플, 필수 경로 접두 정규식, 숫자 서브도메인 허용 여부)
    specs: tuple[tuple[tuple[str, ...], str, bool], ...] = (
        (("drive", "proton", "me"), r"/urls/", False),
        (("drive", "protonmail", "com"), r"/urls/", False),
        (
            ("drive", "google", "com"),
            r"/(?:file/d/|drive/(?:u/\d+/)?folders/|open\?id=|uc\?)",
            False,
        ),
        (("mega", "nz"), r"/(?:file|folder)/", False),
        (("gofile", "io"), r"/d/", False),
        (("1024terabox", "com"), r"/s/", False),
        (("1024tera", "com"), r"/s/", False),
        (("terabox", "com"), r"/s/", False),
        (("terabox", "app"), r"/s/", False),
        (("mediafire", "com"), r"/(?:file|folder)/", False),
        (("pixeldrain", "com"), r"/[ul]/", False),
        (("transfer", "it"), r"/t/", False),
        (("we", "tl"), r"/t-", False),
        (("wetransfer", "com"), r"/downloads/", False),
        (("kio", "ac"), r"/[cf]/", False),
        (("akirabox", "to"), r"/", False),
        (("buzzheavier", "com"), r"/", False),
        (("vikingfile", "com"), r"/[fd]/", False),
        (("rootz", "so"), r"/d/", False),
        (("gigafile", "nu"), r"/", True),
        (("mybox", "naver", "com"), r"/share/", False),
        (("1fichier", "com"), r"/\?", False),
    )
    compiled: list[tuple[re.Pattern[str], str, bool]] = []
    for labels, path_prefix, allow_num_sub in specs:
        canonical_host = ".".join(labels)
        joined_labels = _OBFUSCATED_DOT_SEP.join(re.escape(lbl) for lbl in labels)
        if allow_num_sub:
            sub_prefix = rf"(?:(?P<sub>\d+){_OBFUSCATED_DOT_SEP})?"
        else:
            sub_prefix = rf"(?:www{_OBFUSCATED_DOT_SEP})?"
        pattern = re.compile(
            rf"(?<![a-zA-Z0-9._/@-])"
            rf"(?P<scheme>(?:h\s*)?ttps?://)?"
            rf"(?P<host>{sub_prefix}{joined_labels})"
            rf"(?P<rest>{path_prefix}[^\s<>\"']*)",
            re.IGNORECASE,
        )
        compiled.append((pattern, canonical_host, allow_num_sub))
    return compiled


_OBFUSCATED_CLOUD_PATTERNS = _compile_obfuscated_cloud_rules()


def normalize_obfuscated_cloud_urls(text: str) -> str:
    """'https://' 생략 또는 도메인 점('.')을 '?'/'/?' 등으로 난독화한 대표 클라우드 공유 링크를 정상 URL로 복원합니다."""
    if not text or not isinstance(text, str):
        return ""
    result = text
    for pattern, canonical_host, allow_num_sub in _OBFUSCATED_CLOUD_PATTERNS:
        def _repl(
            m: re.Match[str],
            host: str = canonical_host,
            has_num_sub: bool = allow_num_sub,
        ) -> str:
            raw_scheme = m.group("scheme") or ""
            raw_host = m.group("host") or ""
            # 이미 정상적인 http(s):// 스킴과 정상 도메인 문자만 사용한 경우 원문 보존 (www. 등 유지)
            if raw_scheme.lower() in ("http://", "https://") and re.fullmatch(
                r"[a-zA-Z0-9.-]+", raw_host
            ):
                return m.group(0)
            scheme_norm = raw_scheme.lower().replace(" ", "")
            scheme = "http://" if scheme_norm in ("http://", "ttp://") else "https://"
            sub = m.group("sub") if has_num_sub else None
            full_host = f"{sub}.{host}" if sub else host
            return f"{scheme}{full_host}{m.group('rest')}"

        result = pattern.sub(_repl, result)
    return result


def normalize_schemeless_cloud_urls(text: str) -> str:
    """하위 호환 별칭: 스킴 생략 및 도메인 점('.' -> '?'/'/?') 난독화 클라우드 링크를 복원합니다."""
    return normalize_obfuscated_cloud_urls(text)


def _contains_known_cloud_url(text: str) -> bool:
    if not text:
        return False
    return any(pat.search(text) for pat, _, _ in _OBFUSCATED_CLOUD_PATTERNS)

SHORTENER_DOMAINS = {
    "xgf.nu",
    "bit.ly",
    "tinyurl.com",
    "is.gd",
    "v.gd",
    "t.ly",
    "url.kr",
    "me2.do",
    "vo.la",
    "shorturl.at",
    "cutt.ly",
    "rb.gy",
    "clck.ru",
    "short.gy",
    "rebrand.ly",
    "linkvertise.com",
    "ow.ly",
    "buff.ly",
    "soo.gd",
}


def is_shortened_url(url: str) -> bool:
    """주어진 URL이 잘 알려진 단축 URL 서비스의 링크인지 확인합니다."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if any(host == d or host.endswith("." + d) for d in SHORTENER_DOMAINS):
            return True
        path = parsed.path.strip("/")
        if (
            len(host.split(".")) == 2
            and len(host) <= 10
            and 2 <= len(path) <= 12
            and "/" not in path
        ):
            return True
        return False
    except Exception:
        return False


def is_safe_public_url(url: str) -> bool:
    """URL이 로컬/사설망(SSRF 공격) 주소가 아닌 유효한 http/https 주소인지 검증합니다."""
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            return False
        hostname = parsed.hostname
        if not hostname:
            return False
        hostname_clean = hostname.strip("[]").lower()
        if hostname_clean in ("localhost", "0.0.0.0", "127.0.0.1", "::1"):
            return False

        try:
            ip = ipaddress.ip_address(hostname_clean)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_unspecified
            ):
                return False
        except ValueError:
            # 도메인 네임 해석 후 IP 검증 (공격자가 127.0.0.1로 매핑된 도메인을 사용하는 DNS Rebinding 방지)
            try:
                addr_info = socket.getaddrinfo(hostname_clean, None)
                for item in addr_info:
                    resolved_ip_str = item[4][0]
                    ip = ipaddress.ip_address(resolved_ip_str)
                    if (
                        ip.is_private
                        or ip.is_loopback
                        or ip.is_link_local
                        or ip.is_reserved
                        or ip.is_unspecified
                    ):
                        return False
            except Exception:
                return False
        return True
    except Exception:
        return False


def unshorten_url(url: str, timeout: int = 10) -> str:
    """단축 URL 또는 리다이렉트 링크의 최종 목적지 URL을 안전하게 조회합니다."""
    if not url or not isinstance(url, str):
        return url
    if not is_shortened_url(url):
        return url
    if not is_safe_public_url(url):
        logger.warning(f"사설망 또는 안전하지 않은 단축 URL 전개 차단: {url}")
        return url
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        with requests.get(
            url, headers=headers, allow_redirects=True, stream=True, timeout=timeout
        ) as resp:
            final_u = resp.url
            if final_u and final_u != url:
                if not is_safe_public_url(final_u):
                    logger.warning(
                        f"단축 URL이 사설망 주소로 리다이렉트되어 차단됨: {final_u}"
                    )
                    return url
                logger.info(f"단축 URL 전개 성공: {url} -> {final_u}")
                return final_u
    except Exception as e:
        logger.debug(f"단축 URL 전개 실패 ({url}): {e}")
    return url


def detect_url_service_type(url: str) -> tuple[str, str]:
    """
    URL의 도메인, 경로 및 리다이렉트 정보를 분석하여 어떤 다운로드 서비스/형식인지 판별합니다.
    단축 URL인 경우 전개하여 대상 서비스를 분석합니다.
    반환값: (서비스명 또는 형식, 최종 분석된 URL)
    예: ('GigaFile', 'https://23.gigafile.nu/...'), ('TeraBox', ...), ('Google Drive', ...), ('Direct File', ...)
    """
    if not url:
        return ("Unknown", "")

    current_u = url.strip()
    if current_u.lower().startswith("magnet:"):
        return ("Magnet", current_u)

    if is_shortened_url(current_u):
        expanded = unshorten_url(current_u)
        if expanded and expanded != current_u:
            current_u = expanded

    from .resolvers.dispatcher import default_dispatcher

    for r in default_dispatcher.resolvers:
        if r.name not in (
            "WebPage Post",
            "Direct Link",
            "Tistory",
            "NaverCafe",
        ) and r.can_handle(current_u):
            return (r.name, current_u)

    from .resolvers.webpage import _has_downloadable_extension

    if _has_downloadable_extension(current_u):
        return ("Direct File", current_u)

    return ("WebPage", current_u)


def decode_base64_string(raw: str) -> str:
    """
    단일 문자열이 Base64 인코딩된 링크인 경우 디코딩하여 반환합니다.
    - 패딩 생략(= 부재), URL-safe Base64(-, _) 지원
    - common prefix (base64:, b64:, data:...;base64,) 자동 제거
    - 2중/3중 중첩 Base64 인코딩 재귀 디코딩 지원
    - UTF-8, CP949, EUC-KR 인코딩 지원
    """
    current = (raw or "").strip()
    if not current:
        return ""

    # 접두사 및 둘러싼 따옴표/괄호 제거
    cleaned = re.sub(
        r"^(?:base64:|b64:|data:[^;]+;base64,)", "", current, flags=re.I
    ).strip()
    cleaned = cleaned.strip("\"'<>[]()")

    # 이미 명백한 URL/magnet 형태인 경우
    if re.match(r"^(https?://|magnet:\?)", cleaned, re.I):
        unwrapped = unwrap_url_parameter_base64(cleaned)
        if unwrapped and unwrapped != cleaned:
            return unwrapped
        return cleaned

    # 인코딩된 암호화 블록(KC1 / AES-CBC) 선행 복호화 시도 (2차 Base64 중첩 시 아래 루프에서 자동 해제)
    smart_dec = try_smart_decrypt_token(cleaned)
    if smart_dec:
        smart_clean = smart_dec.strip()
        if any(
            sch in smart_clean for sch in ("http://", "https://", "magnet:")
        ) or _contains_known_cloud_url(smart_clean):
            return smart_clean
        cleaned = smart_clean

    # 문자열 내부에 Base64 토큰이 포함되어 있는 경우 (예: "다운로드: aHR0cHM6Ly94Z2YubnUvM2NNOG8= 비번:1234")
    # 토큰 부분만 안전하게 디코딩하여 원본 문맥을 유지한 채 치환
    replaced_cleaned = cleaned
    has_replacement = False
    for m in re.finditer(
        r"(?<![a-zA-Z0-9/])(?:(?:aHR0c|bWFnbmV0)[A-Za-z0-9+/_-]{4,}={0,2}|[A-Za-z0-9+/_-]{12,}={1,2})(?![a-zA-Z0-9/])",
        cleaned,
    ):
        tok = m.group(0)
        pad = (4 - (len(tok) % 4)) % 4
        padded = tok + ("=" * pad)
        for fn in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                dec_bytes = fn(padded)
                for enc in ("utf-8", "cp949", "euc-kr", "latin-1"):
                    try:
                        dec_text = dec_bytes.decode(enc).strip()
                        if any(
                            sch in dec_text
                            for sch in (
                                "http://",
                                "https://",
                                "magnet:",
                                "xgf.nu",
                                "bit.ly",
                            )
                        ) or _contains_known_cloud_url(dec_text):
                            logger.info(
                                f"Base64 링크 디코딩 성공: {tok[:30]}... -> {dec_text[:60]}..."
                            )
                            replaced_cleaned = replaced_cleaned.replace(tok, dec_text)
                            has_replacement = True
                        break
                    except Exception:
                        pass
            except Exception:
                pass
    if has_replacement:
        return replaced_cleaned

    for _ in range(3):
        # Base64 문자열 내 줄바꿈/공백 제거
        cand = re.sub(r"\s+", "", cleaned)
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", cand) or len(cand) < 8:
            break

        # 패딩 보정
        pad = (4 - (len(cand) % 4)) % 4
        padded = cand + ("=" * pad)

        decoded_str = None
        for fn in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw_bytes = fn(padded)
                for enc in ("utf-8", "cp949", "euc-kr", "latin-1"):
                    try:
                        decoded_str = raw_bytes.decode(enc)
                        break
                    except Exception:
                        pass
                if decoded_str:
                    break
            except Exception:
                continue

        if not decoded_str:
            break

        decoded_clean = decoded_str.strip()
        # 디코딩 결과에 URL이나 magnet 스킴이 포함되어 있는 경우
        if any(
            scheme in decoded_clean for scheme in ("http://", "https://", "magnet:")
        ) or _contains_known_cloud_url(decoded_clean):
            logger.info(
                f"Base64 링크 디코딩 성공: {cand[:30]}... -> {decoded_clean[:60]}..."
            )
            return decoded_clean
        # 디코딩 결과가 또 다른 Base64 문자열인 경우 루프 진행 (다중 인코딩 해제)
        elif (
            re.fullmatch(r"[A-Za-z0-9+/=_\s-]+", decoded_clean)
            and len(decoded_clean) >= 8
        ):
            cleaned = decoded_clean
            continue
        else:
            break

    return current


def unwrap_url_parameter_base64(url: str) -> str:
    """URL의 쿼리 스트링 또는 프래그먼트에 Base64로 감싸진 다운로드 링크가 있는 경우 추출합니다."""
    try:
        parsed = urlparse(url)
        # 1. 쿼리 파라미터 검사 (?url=..., ?link=..., ?target=..., ?b64=...)
        if parsed.query:
            qs = parse_qs(parsed.query)
            for key in (
                "url",
                "link",
                "target",
                "download",
                "file",
                "dest",
                "b64",
                "data",
                "to",
            ):
                if key in qs:
                    for val in qs[key]:
                        decoded = decode_base64_string(val)
                        if decoded and re.match(
                            r"^(https?://|magnet:\?)", decoded, re.I
                        ):
                            logger.info(
                                f"URL 쿼리 파라미터({key})에서 Base64 링크 추출: {decoded}"
                            )
                            return decoded

        # 2. 프래그먼트 검사 (#aHR0cHM6...)
        if parsed.fragment:
            decoded = decode_base64_string(parsed.fragment)
            if decoded and re.match(r"^(https?://|magnet:\?)", decoded, re.I):
                logger.info(f"URL 프래그먼트에서 Base64 링크 추출: {decoded}")
                return decoded
    except Exception:
        pass
    return url


PASSWORD_REGEX = re.compile(
    r"(?:(?:추출\s*코드|추출코드|비밀\s*번호|비밀번호|비번|암호|패스워드|pwd|pw|password|dlkey|提取码|密码|パスワード|合言葉|합言葉|아이코토바)[\s:=：]+|(?:코드|code|key|pass)\s*[:=：]\s*)"
    r"([a-zA-Z0-9_-]{3,16})",
    re.IGNORECASE,
)


def trim_url_trailing_prose(url: str) -> str:
    """URL 끝에 잘못 붙은 NBSP(%C2%A0) 문장, 짝 없는 닫는 괄호()[]{} 및 뒤따르는 조사/구두점을 제거합니다.

    정상적인 균형 괄호(예: Game_(Japan).zip)는 보존합니다.
    """
    if not url or not isinstance(url, str):
        return ""
    s = url.strip()
    if not s.lower().startswith(("http://", "https://")):
        return s.rstrip(".,;!?'\"<>\\")

    # 네이버 카페/블로그 에디터 자동링크가 &nbsp;(%C2%A0) 뒤 문장까지 href로 흡수한 경우 절단
    nbsp_m = re.search(r"%c2%a0", s, re.IGNORECASE)
    if nbsp_m:
        s = s[: nbsp_m.start()]

    # scheme://host 이후 구간에서 짝 없는 닫는 괄호 (), [], {} (문자 및 %29/%5D/%7D 인코딩 포함) 탐지
    scheme_end = s.find("://")
    if scheme_end != -1:
        path_start = s.find("/", scheme_end + 3)
        if path_start == -1:
            path_start = len(s)
        counts = {"(": 0, "[": 0, "{": 0}
        i = path_start
        n = len(s)
        cut_at: int | None = None
        while i < n:
            ch = s[i]
            if ch == "%" and i + 2 < n:
                pct = s[i : i + 3].upper()
                if pct == "%28":
                    counts["("] += 1
                    i += 3
                    continue
                if pct == "%29":
                    if counts["("] == 0:
                        cut_at = i
                        break
                    counts["("] -= 1
                    i += 3
                    continue
                if pct == "%5B":
                    counts["["] += 1
                    i += 3
                    continue
                if pct == "%5D":
                    if counts["["] == 0:
                        cut_at = i
                        break
                    counts["["] -= 1
                    i += 3
                    continue
                if pct == "%7B":
                    counts["{"] += 1
                    i += 3
                    continue
                if pct == "%7D":
                    if counts["{"] == 0:
                        cut_at = i
                        break
                    counts["{"] -= 1
                    i += 3
                    continue
            if ch in counts:
                counts[ch] += 1
            elif ch == ")":
                if counts["("] == 0:
                    cut_at = i
                    break
                counts["("] -= 1
            elif ch == "]":
                if counts["["] == 0:
                    cut_at = i
                    break
                counts["["] -= 1
            elif ch == "}":
                if counts["{"] == 0:
                    cut_at = i
                    break
                counts["{"] -= 1
            i += 1
        if cut_at is not None:
            s = s[:cut_at]

    return s.rstrip(".,;!?'\"<>\\")


def extract_urls_and_passwords_from_text(text: str) -> list[tuple[str, str]]:
    """
    텍스트 내에 포함된 모든 URL과 각 URL에 대응되는 비밀번호/추출코드를 순서대로 추출합니다.
    URL이 여러 개 있을 때 각 URL 주변(직후 또는 직전)의 암호를 독립적으로 매핑합니다.
    """
    if not text:
        return []

    text = normalize_schemeless_cloud_urls(text)
    matches = list(URL_REGEX.finditer(text))
    if not matches:
        return []

    results = []
    for i, m in enumerate(matches):
        raw_u = trim_url_trailing_prose(m.group(0))

        # 해당 URL 주변 텍스트 범위 (이전 URL 끝 ~ 다음 URL 시작)
        prev_end = matches[i - 1].end() if i > 0 else 0
        next_start = matches[i + 1].start() if i + 1 < len(matches) else len(text)

        pwd = ""
        # 1. URL 직후부터 다음 URL 전까지의 텍스트 탐색 (예: "https://... 추출코드:1234")
        after_text = text[m.end() : next_start]
        pwd_match = PASSWORD_REGEX.search(after_text)
        if pwd_match:
            pwd = pwd_match.group(1).strip()
        else:
            # 2. URL 직전 텍스트 탐색 (예: "비번:1234 https://...")
            before_text = text[prev_end : m.start()]
            pwd_match_before = PASSWORD_REGEX.search(before_text)
            if pwd_match_before:
                pwd = pwd_match_before.group(1).strip()

        # 암호 뒤에 https나 http가 섞여 들어가지 않도록 보호
        if pwd and re.search(r"https?://", pwd, re.I):
            pwd = re.sub(r"https?://.*$", "", pwd).strip()

        # 파이프 구분 암호 fallback (예: "https://... | 1234")
        if not pwd and " | " in after_text:
            parts = after_text.split(" | ")
            for p in parts[1:]:
                p_strip = p.strip().split()[0] if p.strip() else ""
                if (
                    3 <= len(p_strip) <= 12
                    and not ("." in p_strip)
                    and not ("/" in p_strip)
                ):
                    pwd = p_strip
                    break

        results.append((raw_u, pwd))

    return results


def extract_clean_url_and_password(text: str) -> tuple[str, str]:
    """
    URL과 설명 텍스트, 추출 코드 등이 혼합된 문자열에서 순수 URL과 비밀번호를 분리 추출합니다.
    예: 'https://1024terabox.com/s/1MH2QsQ4CzHumsqiYaI_eag 추출 코드:dao5'
       -> ('https://1024terabox.com/s/1MH2QsQ4CzHumsqiYaI_eag', 'dao5')
    """
    extracted = extract_urls_and_passwords_from_text(text)
    if extracted:
        return extracted[0]
    return "", ""


def parse_password_list(pwds_input: Any) -> list[str]:
    """문자열(쉼표, 세미콜론, 줄바꿈 또는 공백 구분) 또는 시퀀스로부터 비밀번호 후보 목록을 순서대로 추출합니다."""
    if not pwds_input:
        return []
    if isinstance(pwds_input, (list, tuple, set)):
        raw_list = [str(x).strip() for x in pwds_input if str(x).strip()]
    else:
        text = str(pwds_input).strip()
        if not text:
            return []
        # 쉼표, 세미콜론, 줄바꿈이 있는 경우 해당 구분자로 먼저 분리
        if re.search(r"[,;\n\r\t]", text):
            raw_list = [p.strip() for p in re.split(r"[,;\n\r\t]+", text) if p.strip()]
        else:
            # 구분자가 없다면 공백으로 분리
            raw_list = [p.strip() for p in text.split() if p.strip()]

    seen = set()
    result = []
    for p in raw_list:
        if p and p not in seen:
            seen.add(p)
            result.append(p)
    return result


def get_candidate_passwords(
    url: str = "",
    options: dict | None = None,
    max_short_len: int = 16,
) -> list[str]:
    """
    URL(주변 텍스트, 쿼리, 해시, 파이프), options 및 서버 설정에 등록된 비밀번호 후보군 전체를
    우선순위 순서대로 중복 없이 반환합니다.

    우선순위:
    1. URL에서 명시적으로 파싱된 단일/복수 비밀번호 (?pwd=, #pwd=, | pwd:, PASSWORD_REGEX 등)
    2. options에 직접 전달된 수동 암호 또는 목록 ('password', 'pwd', 'code', 'auto_passwords', 'candidate_passwords')
    3. 서버 전역 설정에 사전 등록된 공통 비밀번호 ('auto_passwords', 'terabox_password')
    """
    candidates: list[str] = []

    # 1. URL 자체(텍스트, 파이프, 쿼리, 해시 프래그먼트)에서 추출된 비밀번호
    if url:
        pure_u, found_pwd = extract_clean_url_and_password(url)
        url_pwd = found_pwd
        if not url_pwd:
            m = PASSWORD_REGEX.search(url)
            if m:
                url_pwd = m.group(1).strip()
        if " | " in url:
            _, name_or_pwd = url.split(" | ", 1)
            name_or_pwd = name_or_pwd.strip()
            if name_or_pwd.lower().startswith("pwd:"):
                url_pwd = name_or_pwd[4:].strip()
            elif name_or_pwd.lower().startswith("pw:"):
                url_pwd = name_or_pwd[3:].strip()
            elif not url_pwd and len(name_or_pwd) <= max_short_len and not ("." in name_or_pwd):
                url_pwd = name_or_pwd
        target_u = pure_u if pure_u else url.strip()
        if " | " in target_u:
            target_u = target_u.split(" | ", 1)[0].strip()
        parsed = urlparse(target_u)
        if parsed.query and not url_pwd:
            qs = parse_qs(parsed.query)
            for k in ("pwd", "password", "p", "pass", "code", "key"):
                if k in qs and qs[k]:
                    url_pwd = qs[k][0].strip()
                    break
        if parsed.fragment and not url_pwd:
            frag = parsed.fragment.strip()
            if "=" in frag:
                f_qs = parse_qs(frag)
                for k in ("pwd", "password", "p", "code"):
                    if k in f_qs and f_qs[k]:
                        url_pwd = f_qs[k][0].strip()
                        break
            elif len(frag) <= max_short_len and not ("/" in frag):
                url_pwd = frag

        if url_pwd:
            candidates.extend(parse_password_list(url_pwd))

    # 2. options 파라미터에 전달된 비밀번호
    if options and isinstance(options, dict):
        for key in (
            "candidate_passwords",
            "auto_passwords",
            "passwords",
            "password",
            "pwd",
            "code",
        ):
            if key in options and options[key]:
                candidates.extend(parse_password_list(options[key]))
        if "terabox_password" in options and options["terabox_password"]:
            candidates.extend(parse_password_list(options["terabox_password"]))

    # 3. 서버 전역 설정(auto_passwords, terabox_password)에 사전 등록된 비밀번호 목록
    try:
        import config

        settings = config.load_settings()
        if settings:
            if settings.get("auto_passwords"):
                candidates.extend(parse_password_list(settings.get("auto_passwords")))
            if settings.get("terabox_password"):
                candidates.extend(parse_password_list(settings.get("terabox_password")))
    except Exception:
        pass

    # 순서 유지 중복 제거
    seen = set()
    unique_candidates: list[str] = []
    for cand in candidates:
        if cand and cand not in seen:
            seen.add(cand)
            unique_candidates.append(cand)

    return unique_candidates


def extract_service_password(
    url: str,
    options: dict | None = None,
    max_short_len: int = 16,
) -> tuple[str, str]:
    """URL(주변 텍스트, 파이프, 쿼리, 해시 프래그먼트) 및 옵션/설정에서 비밀번호와 순수 URL을 추출합니다."""
    pure_u, found_pwd = extract_clean_url_and_password(url)
    clean_u = pure_u if pure_u else url.strip()
    pwd = found_pwd

    if not pwd:
        m = PASSWORD_REGEX.search(url)
        if m:
            pwd = m.group(1).strip()

    if " | " in clean_u:
        u_part, name_or_pwd = clean_u.split(" | ", 1)
        clean_u = u_part.strip()
        name_or_pwd = name_or_pwd.strip()
        if name_or_pwd.lower().startswith("pwd:"):
            pwd = name_or_pwd[4:].strip()
        elif name_or_pwd.lower().startswith("pw:"):
            pwd = name_or_pwd[3:].strip()
        elif not pwd and len(name_or_pwd) <= max_short_len and not ("." in name_or_pwd):
            pwd = name_or_pwd

    parsed = urlparse(clean_u)
    if parsed.query:
        qs = parse_qs(parsed.query)
        for k in ("pwd", "password", "p", "pass", "code", "key"):
            if k in qs and qs[k]:
                pwd = qs[k][0].strip()
                break

    if parsed.fragment and not pwd:
        frag = parsed.fragment.strip()
        if "=" in frag:
            f_qs = parse_qs(frag)
            for k in ("pwd", "password", "p", "code"):
                if k in f_qs and f_qs[k]:
                    pwd = f_qs[k][0].strip()
                    break
        elif len(frag) <= max_short_len and not ("/" in frag):
            pwd = frag

    if not pwd and options and isinstance(options, dict):
        for k in ("password", "pwd", "code", "auto_passwords", "terabox_password"):
            val = options.get(k)
            if val:
                pwds = parse_password_list(val)
                if pwds:
                    pwd = pwds[0]
                    break

    if not pwd and (
        options is None
        or (
            "password" not in options
            and "auto_passwords" not in options
            and "terabox_password" not in options
        )
    ):
        try:
            import config

            settings = config.load_settings()
            for k in ("auto_passwords", "terabox_password"):
                val = settings.get(k)
                if val:
                    pwds = parse_password_list(val)
                    if pwds:
                        pwd = pwds[0]
                        break
        except Exception:
            pass

    return clean_u, pwd


def with_password(url: str, password: str) -> str:
    parsed = urlparse(url)
    if any(
        key in parse_qs(parsed.query)
        for key in ("pwd", "password", "dlkey", "code", "key")
    ):
        return url
    host = (parsed.hostname or "").lower()
    key = (
        "dlkey"
        if (
            host in ("gigafile.nu", "xgf.nu")
            or host.endswith(".gigafile.nu")
            or host.endswith(".xgf.nu")
        )
        else "pwd"
    )
    query = parsed.query + ("&" if parsed.query else "") + urlencode({key: password})
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, query, parsed.fragment)
    )


def unwrap_youtube_redirect(url: str) -> str:
    """YouTube 설명/댓글 리다이렉트 URL(youtube.com/redirect?...&q=...)에서 실제 대상 URL을 추출합니다."""
    if not url or not isinstance(url, str):
        return url
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "").rstrip("/").lower()
        if (host == "youtube.com" or host.endswith(".youtube.com")) and path == "/redirect":
            qs = parse_qs(parsed.query)
            q_vals = qs.get("q")
            if q_vals and q_vals[0]:
                target = q_vals[0].strip()
                if target.lower().startswith(("http://", "https://", "magnet:")):
                    return target
    except Exception:
        pass
    return url


def clean_url(url: Any) -> str:
    """단일 URL 문자열을 검사하여 Base64 해제 및 주변 텍스트/비밀번호 분리를 수행합니다."""
    if not isinstance(url, str):
        return ""
    url = url.strip()
    if not url:
        return ""
    decoded = decode_base64_string(url)
    unwrapped = unwrap_youtube_redirect(unwrap_url_parameter_base64(decoded).strip()).strip()

    # URL과 주변 텍스트(설명, 추출 코드 등)가 섞여 있는 경우 정제
    clean_u, extracted_pwd = extract_clean_url_and_password(unwrapped)
    if not clean_u:
        # unwrapped 내에 Base64 토큰이 남아 있는 경우 (예: "aHR0cHM6Ly94Z2YubnUvM2NNOG8= 비번: 1234")
        for tok_m in re.finditer(r"[A-Za-z0-9+/_-]{12,}={0,2}", unwrapped):
            tok = tok_m.group(0)
            d_tok = decode_base64_string(tok)
            if (
                d_tok
                and d_tok != tok
                and ("http://" in d_tok or "https://" in d_tok or "magnet:" in d_tok)
            ):
                replaced = unwrapped.replace(tok, d_tok)
                clean_u, extracted_pwd = extract_clean_url_and_password(replaced)
                if clean_u:
                    break
    if clean_u:
        clean_u = unwrap_youtube_redirect(clean_u)
        if not extracted_pwd and isinstance(url, str):
            orig_pwd_m = PASSWORD_REGEX.search(url)
            if orig_pwd_m:
                extracted_pwd = orig_pwd_m.group(1).strip()
        if extracted_pwd:
            parsed = urlparse(clean_u)
            qs = parse_qs(parsed.query)
            # URL에 아직 암호 파라미터가 없다면 안전하게 쿼리스트링으로 병합
            if not any(k in qs for k in ("pwd", "password", "dlkey", "code", "key")):
                clean_u = with_password(clean_u, extracted_pwd)
        return clean_u

    # .torrent 로컬 파일 경로 또는 file:// 링크 지원
    if unwrapped.lower().endswith(".torrent"):
        cand_path = (
            re.sub(r"^file://[a-zA-Z]:?", "", unwrapped)
            if unwrapped.startswith("file://")
            else unwrapped
        )
        cand_path = (
            cand_path.lstrip("/\\") if unwrapped.startswith("file://") else cand_path
        )
        if os.path.exists(unwrapped):
            return str(Path(unwrapped).resolve())
        elif os.path.exists(cand_path):
            return str(Path(cand_path).resolve())
        return unwrapped

    return ""


def parse_download_candidates(
    raw_text: str = "",
    raw_urls: list | None = None,
    raw_items: list | None = None,
    single_filename: str = "",
    single_referer: str = "",
    single_password: str = "",
    single_terabox_mode: str = "",
    single_source_title: str = "",
    single_source_url: str = "",
    single_is_auto: bool | None = None,
    single_cookies: str = "",
) -> list:
    """
    다양한 형태(일반 URL, Base64 문자열, 텍스트 라인, 다중 객체 등)로부터
    유효한 다운로드 후보 항목 목록을 정제하여 추출합니다.
    """
    if (
        not isinstance(raw_text, str)
        or not isinstance(raw_urls or [], list)
        or not isinstance(raw_items or [], list)
    ):
        raise ValueError("Invalid download input types")
    candidates = []

    def _make_opts(base_opts: dict | None = None) -> dict:
        if base_opts is not None and not isinstance(base_opts, dict):
            raise ValueError("options must be a JSON object")
        opts = dict(base_opts or {})
        if single_referer and "referer" not in opts:
            opts["referer"] = single_referer
        if single_password and "password" not in opts:
            opts["password"] = single_password
        if single_terabox_mode and "terabox_mode" not in opts:
            opts["terabox_mode"] = single_terabox_mode
        if single_source_title and "source_title" not in opts:
            opts["source_title"] = single_source_title
        if single_source_url and "source_url" not in opts:
            opts["source_url"] = single_source_url
        if single_is_auto is not None and "is_auto" not in opts:
            opts["is_auto"] = single_is_auto
        if single_cookies and "cookies" not in opts:
            opts["cookies"] = single_cookies
        return opts

    # 1. raw_items (딕셔너리 리스트)
    if raw_items:
        for it in raw_items:
            if isinstance(it, dict) and it.get("url"):
                u = clean_url(it["url"])
                if u:
                    opts_item = (
                        {"referer": it.get("referer", "")} if it.get("referer") else {}
                    )
                    if it.get("password"):
                        opts_item["password"] = it["password"]
                    if "is_auto" in it:
                        opts_item["is_auto"] = it["is_auto"]
                    if it.get("cookies"):
                        opts_item["cookies"] = it["cookies"]
                    candidates.append(
                        {
                            "url": u,
                            "name": it.get("filename") or it.get("name") or "",
                            "options": _make_opts(opts_item),
                        }
                    )

    # 2. raw_text (문자열 라인들 또는 통째로 인코딩된 Base64)
    if raw_text:
        predecoded_raw = decode_encoded_blocks_in_text(raw_text)
        trimmed = predecoded_raw.strip()
        # 텍스트 전체가 Base64 블록으로 인코딩되어 있는지 검사
        decoded_entire = decode_base64_string(trimmed)
        text_to_process = (
            decoded_entire
            if (
                decoded_entire != trimmed
                and (
                    "\n" in decoded_entire
                    or "http" in decoded_entire
                    or "magnet:" in decoded_entire
                )
            )
            else predecoded_raw
        )

        pending_pwd = ""
        for line in text_to_process.splitlines():
            line_str = line.strip()
            if not line_str or line_str.startswith("#"):
                continue

            line_str = re.sub(
                r"(?<![a-zA-Z0-9])h?\s*ttps://", "https://", line_str, flags=re.I
            )
            name_part = single_filename
            # 'URL | 파일명' 형식 분리
            if " | " in line_str:
                u_part, n_part = line_str.split(" | ", 1)
                line_str = u_part.strip()
                name_part = n_part.strip()

            # 라인 단위 Base64 디코딩 시도
            decoded_line = decode_base64_string(line_str)
            if " | " in decoded_line and not name_part:
                u_part, n_part = decoded_line.split(" | ", 1)
                decoded_line = u_part.strip()
                name_part = n_part.strip()

            # 라인 내에서 암호/추출코드 패턴 탐지
            line_pwd_match = PASSWORD_REGEX.search(
                decoded_line
            ) or PASSWORD_REGEX.search(line_str)
            line_pwd = line_pwd_match.group(1).strip() if line_pwd_match else ""

            # URL 및 개별 비밀번호 정밀 매칭
            urls_with_pwds = extract_urls_and_passwords_from_text(decoded_line)

            # 만약 디코딩된 라인에 URL이 없는데, 라인 내에 공백으로 구분된 여러 개의 개별 Base64 토큰이 있거나
            # 한국어/기호와 붙어 있는 Base64 URL 패턴(예: aHR0c..., bWFnbmV0...)이 존재하는 경우 처리
            if not urls_with_pwds:
                # 1) 공백 분리 토큰 검사
                if " " in line_str:
                    for token in line_str.split():
                        token = token.strip().strip("\"'<>[]()")
                        if len(token) >= 8:
                            d_tok = decode_base64_string(token)
                            if d_tok and d_tok != token:
                                urls_with_pwds.extend(
                                    extract_urls_and_passwords_from_text(d_tok)
                                )

                # 2) 텍스트에 붙어 있는 Base64 인코딩 URL 패턴 탐지 (범용 Base64 포함)
                for b64_match in re.finditer(r"[A-Za-z0-9+/_-]{12,}={0,2}", line_str):
                    cand_b64 = b64_match.group(0)
                    if "=" in cand_b64:
                        cand_b64 = cand_b64[: cand_b64.rfind("=") + 1]
                    d_b64 = decode_base64_string(cand_b64)
                    if (
                        d_b64
                        and d_b64 != cand_b64
                        and (
                            "http://" in d_b64
                            or "https://" in d_b64
                            or "magnet:" in d_b64
                            or is_shortened_url(d_b64)
                        )
                    ):
                        urls_with_pwds.extend(
                            extract_urls_and_passwords_from_text(d_b64)
                        )

            if urls_with_pwds:
                for u, item_pwd in urls_with_pwds:
                    effective_pwd = item_pwd or line_pwd or pending_pwd
                    pending_pwd = ""
                    u_clean = clean_url(u)
                    cand_opts = {}
                    if effective_pwd:
                        cand_opts["password"] = effective_pwd
                        parsed_u = urlparse(u_clean)
                        qs_u = parse_qs(parsed_u.query)
                        if not any(
                            k in qs_u
                            for k in ("pwd", "password", "dlkey", "code", "key")
                        ):
                            u_clean = with_password(u_clean, effective_pwd)

                    candidates.append(
                        {
                            "url": u_clean,
                            "name": name_part if len(urls_with_pwds) == 1 else "",
                            "options": _make_opts(cand_opts),
                        }
                    )
            else:
                if line_pwd:
                    if candidates and not candidates[-1]["options"].get("password"):
                        candidates[-1]["options"]["password"] = line_pwd
                        prev_u = candidates[-1]["url"]
                        parsed_prev = urlparse(prev_u)
                        qs_prev = parse_qs(parsed_prev.query)
                        if not any(
                            k in qs_prev
                            for k in ("pwd", "password", "dlkey", "code", "key")
                        ):
                            candidates[-1]["url"] = with_password(prev_u, line_pwd)
                    else:
                        pending_pwd = line_pwd
                cleaned_line_u = clean_url(decoded_line)
                if re.match(
                    r"^(https?://|magnet:\?)", cleaned_line_u, re.I
                ) or cleaned_line_u.lower().endswith(".torrent"):
                    cand_opts = {}
                    if line_pwd:
                        cand_opts["password"] = line_pwd
                    candidates.append(
                        {
                            "url": cleaned_line_u,
                            "name": name_part,
                            "options": _make_opts(cand_opts),
                        }
                    )

    # 3. raw_urls (리스트)
    if raw_urls:
        for item in raw_urls:
            if isinstance(item, dict):
                u = clean_url(item.get("url", ""))
                if u:
                    candidates.append(
                        {
                            "url": u,
                            "name": item.get("name") or item.get("filename") or "",
                            "options": _make_opts(item.get("options") or {}),
                        }
                    )
            else:
                cleaned_item = clean_url(str(item))
                urls = URL_REGEX.findall(cleaned_item)
                if urls:
                    for u in urls:
                        candidates.append(
                            {"url": u, "name": "", "options": _make_opts()}
                        )
                elif re.match(r"^(https?://|magnet:\?)", cleaned_item, re.I):
                    candidates.append(
                        {"url": cleaned_item, "name": "", "options": _make_opts()}
                    )

    # 중복 제거 (URL 기준, 입력 순서 보존)
    seen = set()
    deduped = []
    for c in candidates:
        u = c["url"] if isinstance(c, dict) else str(c)
        if u and u not in seen:
            seen.add(u)
            deduped.append(c)

    return deduped


def canonical_url_key(url: str) -> str:
    """
    동일한 다운로드 대상을 가리키는 서로 다른 URL 변형(파라미터 차이, 도메인 별칭 등)을
    단일한 고유 정규화 키로 변환하여 중복 다운로드를 방지합니다.
    """
    if not isinstance(url, str):
        return ""
    cleaned = clean_url(url)
    if not cleaned:
        return ""

    # 마그넷 링크: BTIH 해시값 기반 고유 키 생성
    if cleaned.lower().startswith("magnet:"):
        m_btih = re.search(r"xt=urn:btih:([a-zA-Z0-9]+)", cleaned, re.IGNORECASE)
        if m_btih:
            return f"magnet:btih:{m_btih.group(1).lower()}"
        return cleaned.split("&")[0].lower()

    try:
        parsed = urlparse(cleaned)
        host = (parsed.hostname or "").lower()
        path = parsed.path.rstrip("/")

        # 구글 드라이브 (공유 링크, 직접 다운로드 링크, 파일 뷰어 링크, 공유 폴더 링크 등)
        if "drive.google.com" in host:
            m_folder = re.search(r"/(?:drive/)?(?:u/\d+/)?folders/([a-zA-Z0-9_-]+)", path)
            if m_folder:
                return f"gdrive_folder:{m_folder.group(1)}"
            m_gd = re.search(r"/d/([a-zA-Z0-9_-]+)", path)
            if m_gd:
                return f"gdrive:{m_gd.group(1)}"
            qs = parse_qs(parsed.query)
            if "id" in qs and qs["id"]:
                return f"gdrive:{qs['id'][0]}"

        # 테라박스 계열 (1024terabox, terabox.com, teraboxapp, mirrobox, nephobox, 4funbox 등)
        if any(
            k in host
            for k in (
                "terabox",
                "1024tera",
                "teraboxapp",
                "teraboxlink",
                "4funbox",
                "mirrobox",
                "nephobox",
                "momerybox",
            )
        ):
            m_tb = re.search(r"/s/([a-zA-Z0-9_-]+)", path)
            if m_tb:
                skey = m_tb.group(1)
                return f"terabox:{skey}"
            qs = parse_qs(parsed.query)
            if "surl" in qs and qs["surl"]:
                surl = qs["surl"][0]
                if not surl.startswith("1"):
                    surl = "1" + surl
                return f"terabox:{surl}"

        # Proton Drive (drive.proton.me/urls/<token>#<key>)
        if host in ("drive.proton.me", "drive.protonmail.com"):
            m_pd = re.search(r"/urls/([a-zA-Z0-9_-]+)", path)
            if m_pd:
                return f"protondrive:{m_pd.group(1)}"

        # 메가 (mega.nz / mega.co.nz)
        if "mega.nz" in host or "mega.co.nz" in host:
            m_mega = re.search(r"/(?:file|folder)/([a-zA-Z0-9_-]+)", path)
            if m_mega:
                return f"mega:{m_mega.group(1)}"

        # GoFile (gofile.io/d/<contentId>)
        if "gofile.io" in host:
            m_gf = re.search(r"/d/([a-zA-Z0-9_-]+)", path)
            if m_gf:
                return f"gofile:{m_gf.group(1)}"

        # GitHub (저장소 기본 주소, /releases, /releases/latest를 동일 최신 릴리즈 키로 통합)
        if host in ("github.com", "www.github.com"):
            from .resolvers.github import _RESERVED_OWNERS, _normalize_repo

            segs = [s for s in path.split("/") if s]
            if len(segs) >= 2:
                gh_owner = segs[0].lower()
                gh_repo = _normalize_repo(segs[1]).lower()
                if (
                    gh_owner
                    and gh_repo
                    and not gh_owner.startswith(".")
                    and gh_owner not in _RESERVED_OWNERS
                ):
                    if (
                        len(segs) == 2
                        or (len(segs) == 3 and segs[2].lower() == "releases")
                        or (
                            len(segs) == 4
                            and segs[2].lower() == "releases"
                            and segs[3].lower() == "latest"
                        )
                    ):
                        return f"github:{gh_owner}/{gh_repo}:latest"
                    if len(segs) == 4 and segs[2].lower() == "releases" and segs[3].lower() == "tag":
                        pass
                    elif len(segs) == 5 and segs[2].lower() == "releases" and segs[3].lower() == "tag":
                        return f"github:{gh_owner}/{gh_repo}:tag:{segs[4].lower()}"
                    elif len(segs) >= 6 and segs[2].lower() == "releases" and segs[3].lower() == "download":
                        return f"github:{gh_owner}/{gh_repo}:dl:{segs[4].lower()}:{segs[5].lower()}"

        # 네이버 블로그 첨부파일 (download.blog.naver.com/open/<가변서명>/<고정파일키>/<파일명>)
        # 본문 <a> 태그와 aPostFiles[N] JSON 또는 재조회 시 가변 서명 해시만 달라지므로 고정 파일키+파일명으로 정규화
        if host == "download.blog.naver.com":
            segs = [s for s in path.split("/") if s]
            if (
                len(segs) >= 4
                and segs[0].lower() == "open"
                and re.fullmatch(r"[0-9a-fA-F]{32,64}", segs[1])
            ):
                stable_rest = "/".join(segs[2:])
                return f"naver_blog_attach:{stable_rest}"

        # TeeTeeTee 한글패치
        if "teeteetee-korean.com" in host:
            m_proj = re.search(r"/projects/([a-zA-Z0-9_\-]+)", path)
            if m_proj:
                return f"teeteetee:{m_proj.group(1).lower()}"

        # 한글터 (hangulteo.com)
        if "hangulteo.com" in host:
            clean_path = path.strip("/")
            if clean_path:
                patch_id = clean_path.split("/")[0].lower()
                return f"hangulteo:{patch_id}"

        # 일반 웹 다운로드 URL: 트래킹/불필요 쿼리 파라미터 제외하고 정규화
        if parsed.query:
            qs = parse_qs(parsed.query)
            filtered_query = sorted(
                (k, v[0])
                for k, v in qs.items()
                if not k.startswith("utm_")
                and k not in ("usp", "ref", "source", "fbclid", "gclid")
            )
            query_str = "&".join(f"{k}={v}" for k, v in filtered_query)
            return f"{host}{path}" + (f"?{query_str}" if query_str else "")

        return f"{host}{path}"
    except Exception:
        return cleaned.lower()


def is_github_release_asset_of_tag(asset_url: str, tag_url: str) -> bool:
    """GitHub 에셋 다운로드 링크(releases/download/<tag>/<file>)가 특정 릴리스 태그 페이지(releases/tag/<tag>)에 속하는지 확인합니다."""
    if not asset_url or not tag_url:
        return False
    try:
        p1 = urlparse(clean_url(asset_url))
        p2 = urlparse(clean_url(tag_url))
        if "github.com" not in (p1.hostname or "").lower() or "github.com" not in (
            p2.hostname or ""
        ).lower():
            return False
        m1 = re.match(r"^/([^/]+)/([^/]+)/releases/download/([^/]+)/", p1.path)
        m2 = re.match(r"^/([^/]+)/([^/]+)/releases/tag/([^/]+)", p2.path)
        if m1 and m2:
            o1, r1, t1 = m1.groups()
            o2, r2, t2 = m2.groups()
            return (
                o1.lower() == o2.lower()
                and r1.lower() == r2.lower()
                and t1.lower() == t2.lower()
            )
    except Exception:
        pass
    return False


def parse_ignored_urls(raw: Any) -> list[str]:
    """줄바꿈/쉼표/세미콜론으로 구분된 무시 URL 패턴 목록을 정규화해 반환합니다."""
    if not raw:
        return []
    if isinstance(raw, (list, tuple, set)):
        items = [str(x) for x in raw]
    else:
        items = re.split(r"[\r\n,;]+", str(raw))
    patterns: list[str] = []
    for item in items:
        s = item.strip()
        if not s or s.startswith("#"):
            continue
        s = re.sub(r"^https?://", "", s, flags=re.I)
        s = re.sub(r"^www\.", "", s, flags=re.I)
        s = s.rstrip("/").lower()
        if s and s not in patterns:
            patterns.append(s)
    return patterns


def is_ignored_url(url: str, ignored_urls: Any = None) -> bool:
    """주어진 URL이 사용자의 자동 추출 무시 목록(ignored_urls)에 해당하는지 판별합니다."""
    if not url or not isinstance(url, str):
        return False
    if ignored_urls is None:
        try:
            import config

            ignored_urls = config.load_settings().get("ignored_urls", "")
        except Exception:
            return False
    patterns = parse_ignored_urls(ignored_urls)
    if not patterns:
        return False

    cleaned = clean_url(url) or url.strip()
    norm = re.sub(r"^https?://", "", cleaned, flags=re.I)
    norm = re.sub(r"^www\.", "", norm, flags=re.I)
    norm_lower = norm.rstrip("/").lower()
    try:
        host = (urlparse(cleaned).hostname or "").lower().removeprefix("www.")
    except Exception:
        host = norm_lower.split("/", 1)[0].split("?", 1)[0]

    for pat in patterns:
        if "/" not in pat:
            if host == pat or host.endswith("." + pat):
                return True
        else:
            if (
                norm_lower == pat
                or norm_lower.startswith(pat + "/")
                or norm_lower.startswith(pat + "?")
                or norm_lower.startswith(pat + "#")
            ):
                return True
    return False

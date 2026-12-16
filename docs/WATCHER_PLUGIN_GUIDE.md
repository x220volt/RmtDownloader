# 자동 다운로드 감시 플러그인 제작 가이드 (JSON Reference)

Remote Downloader `v0.3.0`부터 게시판·API·RSS 등을 주기적으로 감시하여 신규 게시글의 다운로드 링크를 자동 수집하는 기능이 **100% 선언형 JSON 플러그인** 구조로 확장되었습니다.

- **보안 안전**: 임의 Python 코드를 실행하지 않고 순수 `.json` 명세만 해석합니다.
- **UI 자동 생성**: `settings_schema`에 항목을 선언하면 웹 대시보드 설정 화면이 자동으로 만들어집니다.
- **영구 보관**: 설치된 플러그인은 `CONFIG_DIR/watcher_plugins/`(Docker NAS의 경우 `/config/watcher_plugins/`)에 저장되어 앱이나 컨테이너를 업데이트해도 그대로 유지됩니다.

---

## 1. 기본 JSON 구조

```json
{
  "id": "my_board",
  "name": "내 게시판 자동 감시",
  "version": "1.0.0",
  "description": "게시판 새 글에서 클라우드 다운로드 링크를 자동 수집합니다.",
  "fetch": {
    "url": "{{board_url}}",
    "timeout_sec": 15,
    "headers": {
      "Referer": "{{board_url}}"
    }
  },
  "list": {
    "parser": "html",
    "item_selector": "tr.post-row",
    "link_selector": "a.title",
    "id_regex": "/posts/([0-9]+)",
    "title_selector": "a.title",
    "category_selector": "td.category",
    "notice_categories": ["공지", "Notice"],
    "notice_title_prefixes": ["[공지]"]
  },
  "detail": {
    "parser": "html",
    "content_selector": ".post-content",
    "decode_base64": true,
    "unshorten_urls": true
  },
  "settings_schema": [
    { "key": "board_url", "label": "감시할 게시판 URL", "type": "url", "default": "" },
    { "key": "interval_sec", "label": "확인 주기 (초)", "type": "number", "min": 30, "max": 86400, "default": 180 },
    { "key": "subfolder", "label": "글 제목으로 하위폴더 분리", "type": "checkbox", "default": true },
    { "key": "include_keywords", "label": "포함 키워드 (쉼표 구분)", "type": "text", "default": "" },
    { "key": "exclude_keywords", "label": "제외 키워드 (쉼표 구분)", "type": "text", "default": "" }
  ]
}
```

### 최상위 필수 필드
| 필드 | 설명 |
|---|---|
| `id` | 플러그인 고유 ID (`a-z`, `0-9`, `-`, `_`, 2~48자). 파일명과 설정 키로 사용됩니다. |
| `name` | 웹 대시보드에 표시할 플러그인 이름 |
| `version` | 버전 문자열 (예: `"1.0.0"`) |
| `description` | 플러그인 설명 |
| `fetch` | 목록 페이지 HTTP 요청 설정 (`url`, `timeout_sec`, `headers`) |
| `list` | 게시글 목록 파서 설정 |
| `detail` | 개별 게시글 본문 링크 추출 설정 (생략 시 기본 `html` 파서 적용) |
| `settings_schema` | 웹 UI에 자동 생성될 설정 입력 필드 목록 |

### 템플릿 변수 (`{{...}}`)
`fetch.url`, `fetch.headers`, `list.url_template`, `detail.url_template` 등에서 `{{설정키}}` 형태로 사용자 설정값을 치환할 수 있습니다.
- 공통 변수: `{{board_url}}`, `{{cookie}}` 및 `settings_schema`에 정의한 모든 `key`
- 상세 페이지 전용 변수: `{{post_url}}`, `{{post_id}}`

---

## 2. 지원 목록 파서 (`list.parser`)

### ① `html` (일반 웹 게시판)
CSS 선택자 또는 링크 정규식으로 게시글 목록을 추출합니다.
- `item_selector`: 각 게시글 행 요소 (예: `"tr.post-row"`, `"ul.list > li"`)
- `link_selector`: 행 내부의 링크 요소 (기본값 `"a"`)
- `link_regex`: 특정 패턴의 `href`만 매칭할 때 사용 (예: `"/posts/([a-zA-Z0-9_-]+)"`). `item_selector` 없이 `link_regex`만 지정해도 동작합니다.
- `id_attr` / `id_regex`: 게시글 고유 ID 추출용 속성명 또는 정규식 (캡처 그룹 1 우선)
- `title_selector` / `title_attr`: 제목 요소 또는 속성명 (예: `"title"`)
- `category_selector` / `time_selector`: 말머리/작성일 선택자
- `notice_categories` / `notice_title_prefixes`: 공지글 제외 기준

### ② `json_api` (REST / JSON API)
- `items_path`: 배열 위치 점(`.`) 경로 (예: `"data.items"`, 최상위가 배열이면 `""`)
- `id_field`: 고유 ID 필드 경로 (필수)
- `title_field`: 제목 필드 경로
- `url_field` 또는 `url_template`: 게시글 URL 필드 또는 템플릿 (예: `"https://example.com/p/{{id}}"`)
- `category_field` / `time_field` / `notice_field`: 선택 메타데이터

### ③ `rss` (RSS 2.0 / Atom 피드)
별도 선택자 없이 `<item>` / `<entry>`에서 `<title>`, `<link>`, `<guid>`/`<id>`, `<pubDate>`를 자동 파싱합니다.

### ④ `regex` (정규식 추출)
- `pattern`: 이름 있는 캡처 그룹 `(?P<url>...)`, `(?P<id>...)`, `(?P<title>...)` 등을 포함한 정규식

---

## 3. 지원 상세 본문 추출기 (`detail.parser`)

| `detail.parser` | 동작 설명 |
|---|---|
| `html` (기본) | `content_selector` 영역(미지정 시 전체 페이지)에서 링크·텍스트를 수집해 코어의 클라우드 링크 추출기 + Base64 디코더 + 단축 URL 해제 실행 |
| `rsc_tlv` | SSR 바이너리/TLV 페이로드 내 문자열을 디코딩한 뒤 HTML 본문과 함께 링크 추출 |
| `json_api` | 상세 API 응답 JSON의 `content_path` 값에서 링크 추출 (`detail.url_template`과 함께 사용) |
| `regex` | `detail.pattern` 정규식 매칭 결과에서 URL 추출 |
| `none` | 상세 페이지를 열지 않고 목록의 `post.url` 자체를 다운로드 링크로 바로 큐에 등록 |

---

## 4. 설치 및 테스트 방법

1. 웹 대시보드 → **설정(⚙)** → **자동화** 탭을 엽니다.
2. **📋 JSON 직접 작성 / 테스트** 버튼을 눌러 작성한 JSON을 붙여넣은 뒤 **🧪 테스트 실행**을 클릭하면, 실제 다운로드 큐에 넣지 않고 파싱된 게시글 목록(최대 10건)을 즉시 미리볼 수 있습니다.
3. 정상 확인 후 **💾 설치**를 누르거나, `.json` 파일을 **📂 JSON 파일 업로드**로 바로 설치할 수 있습니다.
4. 레퍼런스 템플릿은 저장소의 `watcher_plugin_templates/` 폴더(`example_html_board.json`, `example_rss_feed.json`, `example_json_api.json`)를 참고하세요.

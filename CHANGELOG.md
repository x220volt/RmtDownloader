# 📋 변경 내역 (Changelog)

원격 다운로더 (Remote Downloader)의 버전별 주요 변경 사항 및 기능 개선 내역입니다.

---

## [v0.4.23] - 2026-12-31
- **🚫 자동 추출 무시 주소(`ignored_urls`) 설정 추가 (`config.py`, `app.py`, `downloader/url_helper.py`, `downloader/resolvers/webpage.py`, `downloader/watcher_plugins.py`, `templates/index.html`, `static/js/app.js`)**:
  - 웹 대시보드 **⚙️ 설정 → 다운로드 설정**에 무시할 URL/도메인/저장소 경로 목록(줄바꿈 구분, `#` 주석 지원)을 등록할 수 있는 입력란 추가.
  - 블로그/게시글 본문 분석 및 자동 감시 플러그인에서 폰트 라이선스 저장소(`github.com/orioncactus/pretendard`, `github.com/notofonts/noto-cjk` 등)처럼 불필요한 링크가 자동으로 다운로드되는 것을 방지.
- **⚡ 크롬 확장 다중 새 창 빠른 전송 및 전체 파일 완료 후 탭 자동 닫기 강화 (`extension/background.js`)**:
  - 새 창으로 여러 배포처 링크를 빠르게 열 때 전역 컨텍스트 덮어쓰기·조기 삭제로 전송이 누락되던 문제를 해결하기 위해 `chrome.tabs.onCreated` 기반 **탭별 1:1 컨텍스트 바인딩(FIFO 큐 + `tabId` 맵)** 구조로 개편.
  - 일시적 네트워크 오류 시 1초 후 1회 자동 재시도 및 최종 실패 시 해당 탭에 경고 토스트 표시.
  - 자동 탭 닫기가 단일 파일 시작 시점이 아니라 **같은 게시글에서 파생된 모든 파일(`group_id`)이 `completed`될 때까지 대기**한 뒤 닫히도록 개선하고, 일부 파일이라도 실패하면 탭을 유지하며 실패 요약 알림 표시.

---

## [v0.4.22] - 2026-12-31
- **🎨 자동화 감시 탭 마스터-디테일 UI 전면 개편 (`templates/index.html`, `static/css/style.css`, `static/js/app.js`)**:
  - 기존 접이식 아코디언 구조를 제거하고, 상단에 **플러그인 선택 바(상태 점 + 바로 켜고 끄는 토글 스위치)**를 배치해 활성 플러그인이 항상 펼쳐진 상태로 보이도록 개편.
  - 선택된 플러그인 내부를 **`📋 감시 목록`**(기본 표시 · 기준점 바 + 넓은 게시글 리스트 + 필터)과 **`⚙️ 설정`**(기본 감시·저장 / 키워드·파일 필터 2단 섹션) 서브탭으로 분리해 설정 입력칸을 스크롤하지 않고도 감시 내역을 바로 확인 가능.
  - 헤더에 **`🌐 게시판`** 원클릭 열기 버튼을 추가하고, 레퍼런스 템플릿 영역은 접이식으로 정리.

---

## [v0.4.21] - 2026-12-31
- **📋 크롬 확장 자동화 감시 게시판 자동 감지 & 자동 스캔 팝업 (`app.py`, `downloader/watcher_plugins.py`, `extension/*`)**:
  - 활성화(체크)된 자동화 감시 플러그인의 게시판 페이지를 크롬에서 열면 **페이지 우측 하단에 스캔 팝업 카드가 자동으로 표시**되며, 확장 팝업 상단에도 **`📋 [플러그인명] 새 글 스캔`** 버튼이 표시됩니다(설정에서 ON/OFF 가능).
  - 열린 탭의 목록 HTML을 서버로 전달해 플러그인의 기존 선택자·공지 제외·중복 기준점·키워드 필터로 새 글만 걸러내고, 선택한 항목을 브라우저 세션으로 본문 HTML과 함께 일괄 전송합니다.
- **🔔 크롬 확장 전송 완료 알림 표시 시간 단축 (`extension/content.js`, `extension/background.js`)**:
  - 웹페이지 우측 하단 전송 완료 토스트 자동 닫힘 시간을 `1.8초` → **`0.5초`**로 단축하고, Windows 시스템 알림은 단일 ID 덮어쓰기 및 **`2초`** 뒤 자동 닫기로 개선해 연속 전송 시 알림이 쌓이지 않도록 수정.

---

## [v0.4.20] - 2026-12-29
- **⚡ 크롬 확장 자동 전송 & 성공 확인 후 탭 자동 닫기 옵션 추가 (`extension/*`)**:
  - 확장 프로그램 설정에 **`배포처 페이지 도착 시 자동 전송`** 및 **`다운로드 시작/완료 확인 후 전송 탭 자동 닫기`** ON/OFF 토글을 추가(기본 OFF).
  - 실제 다운로드가 `downloading`/`completed` 상태에 진입한 경우에만 탭을 닫고, `failed` 시에는 탭을 유지하며 경고 알림과 폴더 컨텍스트를 보존.
  - 기종 태그가 포함된 자동 폴더명을 `[기종] 제목` 대신 **`기종/제목 v버전 (제작자)`** 계층 폴더 구조로 자동 정리되도록 개선.
- **🔗 2차 배포처 게시글 링크 지능형 1-Hop 자동 추적 (`downloader/resolvers/webpage.py`)**:
  - 1차 게시글 본문에 직접 클라우드/첨부 링크가 없고 다른 배포처 게시글(티스토리·블로그스팟·네이버 블로그/카페·코네·포스타입·디시 등) 링크만 포함된 경우, 자동으로 1단계 더 추적해 실제 다운로드 파일을 추출하도록 개선.
- **🧹 코드 정리 (`app.py`)**:
  - `desktop_local_login()`의 불필요한 `str()` 타입 변환 제거.

---

## [v0.4.19] - 2026-12-28
- **🔧 네이버 블로그·카페 `#mainFrame` `page_html` 추출 및 서버 자동 폴백 수정 (`extension/*`, `downloader/resolvers/webpage.py`)**:
  - 크롬 확장이 `page_html`을 수집할 때 `#mainFrame` 내부 프레임이 존재하면 겉 껍데기 대신 실제 내부 본문(`mainFrame.contentDocument.body`)을 추출하도록 수정.
  - 서버 `WebPageResolver`에서도 전달받은 `page_html`에서 다운로드 링크를 찾지 못하면 서버 측 페이지 조회(`iframe` 언래핑 포함)로 자동 폴백하도록 보강.

---

## [v0.4.18] - 2026-12-28
- **🧩 크롬 확장 도착 토스트 버튼(`이 폴더로 현재 페이지 다운로드`)에도 `page_html` 전달 추가 (`extension/content.js`, `extension/background.js`)**:
  - 페이지 도착 토스트의 원클릭 다운로드 버튼과 `background.js`의 `sendUrl` 핸들러에도 현재 열린 탭의 본문 HTML(`page_html`) 전달을 연결해, 팝업·우클릭·토스트 3개 경로 모두 서버 재접속 없이 본문을 파싱하도록 완성.

---

## [v0.4.17] - 2026-12-28
- **🧩 크롬 확장 우클릭 메뉴(`현재 페이지 보내기`)에도 `page_html` 전달 추가 (`extension/background.js`)**:
  - 팝업 버튼뿐 아니라 페이지 빈 곳 우클릭 **`📥 현재 페이지를 원격 다운로더로 보내기`** 실행 시에도 현재 열려 있는 탭의 본문 HTML(`page_html`)과 제목·출처를 함께 전달하도록 보강(전송 타임아웃 6초 확장).

---

## [v0.4.16] - 2026-12-28
- **🧩 크롬 확장 현재 탭 HTML(`page_html`) 직접 전달 지원 (`extension/popup.js`, `app.py`, `downloader/resolvers/webpage.py`, `downloader/manager.py`)**:
  - 크롬 확장에서 **`현재 페이지 전송`** 실행 시 이미 브라우저에 렌더링된 본문 HTML을 서버로 함께 전달해, 디시인사이드 등 서버 재접속 시 Cloudflare 보안 확인에 막히는 페이지도 재요청 없이 즉시 본문의 다운로드 링크·Base64·첨부파일을 추출하도록 개선. (`jobs.json` 저장 시 `page_html` 자동 제외)
- **🛡️ Cloudflare 차단 페이지 안내 메시지 개선 (`downloader/resolvers/webpage.py`)**:
  - 서버 측 요청에서 Cloudflare 봇 차단 페이지(`Just a moment...`)가 반환될 때 *"본문에서 링크를 찾을 수 없습니다"* 대신 정확한 Cloudflare 차단 사유와 브라우저 확장 전송 안내를 표시하도록 개선.
- **🔧 자동화 감시 최근 글 목록의 실제 실패/취소 상태 실시간 동기화 (`downloader/watcher_plugins.py`)**:
  - 큐 등록 직후 `받음`으로 표시되었던 게시글의 실제 다운로드가 `DownloadManager`에서 실패하거나 취소될 경우, 감시 현황 목록과 요약 카운트에 즉시 **`실패`**로 반영되도록 수정.

---

## [v0.4.15] - 2026-12-27
- **⏱️ 자동화 감시 플러그인 처리 속도 제한 및 동적 페이지 파서 지원 (`downloader/watcher_plugins.py`, `static/js/app.js`, `desktop_gui.py`)**:
  - 모든 감시 플러그인에 **`1회 최대 처리 글 수(max_posts_per_check)`** 설정을 추가해(웹 대시보드·데스크톱 GUI 공통), 새 글이 한꺼번에 올라와도 지정한 건수(예: 주기당 1건)씩 순차 처리하고 남은 글은 다음 주기에 이어서 처리하도록 개선.
  - 자바스크립트로 본문 링크가 동적 로딩되는 페이지를 위한 **`detail.parser: "browser"`** 파서, 최신 링크 1건만 추출하는 **`first_link_only`**, 빈 썸네일 앵커를 건너뛰는 **`skip_empty_title`** 옵션 및 **`HTTP 429`** 응답 시 자동 재시도(미처리 유지) 지원 추가.

---

## [v0.4.14] - 2026-12-26
- **🔧 Romsfun (`romsfun.com`) 2단계 티켓 교환 다운로드 방식 대응 (`downloader/resolvers/romsfun.py`)**:
  - Romsfun 사이트 변경(v2.9.149+)으로 초기 `#download-link`가 `"#"` 플레이스홀더로 바뀌고 `action=k_get_download`가 2단계 티켓 교환 방식으로 전환됨에 따라, 1단계 티켓 발급 → `data-countdown`초 대기 → 2단계 티켓 교환(`too_early` 시 `wait_left`초 추가 대기 재시도) 흐름을 구현.
  - `"#"` 등 비정상 플레이스홀더 `href`가 직링크로 반환되지 않도록 `http(s)://` URL 검증 보강.

---

## [v0.4.13] - 2026-12-26
- **🔧 네이버 카페(`cafe.naver.com`) PC 신형 `iframe_url_utf8` 주소 파싱 수정 (`downloader/resolvers/naver_cafe.py`, `extension/*`)**:
  - `iframe_url` / `iframe_url_utf8` 파라미터 내부에 이중 URL 인코딩(`%253F`)이나 신형 경로(`/ca-fe/cafes/{club_id}/articles/{article_id}`)가 포함된 경우 `NaverCafeResolver`가 인식하지 못하던 문제를 수정.
  - 크롬 확장 프로그램에서도 `cafe.naver.com/{카페명}?iframe_url...` 패턴을 네이버 카페 게시글 링크로 자동 감지하도록 보강.

---

## [v0.4.12] - 2026-12-24
- **📎 네이버 블로그(`blog.naver.com`) `aPostFiles` 첨부파일 자동 추출 지원 (`downloader/resolvers/webpage.py`)**:
  - 네이버 블로그 `PostView` HTML의 `<script>` 내부 `aPostFiles[...] = JSON.parse(...)` 변수에 저장된 첨부파일 직링크(`download.blog.naver.com/open/...`)와 원본 파일명을 자동으로 파싱해 다운로드하도록 보강.

---

## [v0.4.11] - 2026-12-24
- **☁️ WeTransfer (`we.tl` / `wetransfer.com`) 전용 리졸버 및 애드온 추가 (`downloader/resolvers/wetransfer.py`, `downloader/addons/services/wetransfer.py`, `downloader/url_helper.py`, `static/js/app.js`, `extension/*`)**:
  - 단축 링크(`we.tl/t-...`), 일반 공유 링크(`wetransfer.com/downloads/...`), 이미 발급된 직링크(`download.wetransfer.com/...`)를 WeTransfer v4 API로 브라우저·캡차 없이 직링크 추출.
  - 비밀번호 보호 링크의 수동/자동 비밀번호(`auto_passwords`) 순차 인증, 만료·삭제 링크 감지, 난독화 URL(`we?tl/t-...`) 복원, 자동 감시·웹 대시보드·크롬 확장 프로그램 감지 및 배지 연동 지원.

---

## [v0.4.10] - 2026-12-22
- **📸 티스토리 등 외부 리소스 지연 페이지 캡처 실패 수정 (`downloader/browser_solver.py`)**:
  - 페이지 전체 캡처 시 `load_mode.eager()`(`DOMContentLoaded` 기준) 및 `page_load=20` 타임아웃을 적용해, 외부 광고·트래커·위젯 지연으로 `window.onload`가 30초 타임아웃되며 캡처가 실패하던 문제 해결.
  - 일부 외부 리소스 타임아웃으로 `page.get()`이 `False`를 반환하더라도 실제 본문이 로드된 경우에는 `stop_loading()` 후 스크롤·캡처를 이어서 완료하도록 보강.

---

## [v0.4.9] - 2026-12-21
- **📸 원본 페이지 캡처 진행 상태 실시간 표시 (`downloader/manager.py`, `static/js/app.js`, `static/css/style.css`, `desktop_gui.py`)**:
  - 빠른 다운로드가 먼저 완료된 뒤 백그라운드에서 실행되는 원본 웹페이지 전체 캡처 상태를 `capture_status`(`capturing` / `done` / `failed`)로 추적하고 SSE(`job_updated`)로 즉시 브로드캐스트.
  - 웹 대시보드(단일 카드·다중 파일 그룹 헤더·하위 파일 행)와 로컬 PyQt6 데스크톱 GUI 모두에서 **`📸 캡처 중...`** / **`📸 캡처 완료`** / **`📸 캡처 실패`**(실패 사유 툴팁 포함)를 실시간 표시.
  - 캡처 상태를 작업 저장소(`jobs.json`)에 영속화하고, 실패한 캡처가 있는 작업을 재시도할 때 캡처도 함께 다시 수행되도록 개선.

---

## [v0.4.8] - 2026-12-19
- **📊 실시간 분할 다운로드 연결 배지 & IDM 스타일 32칸 조각 진행 맵 추가 (`downloader/aria2_http_engine.py`, `downloader/torrent_engine.py`, `downloader/manager.py`, `static/js/app.js`, `static/css/style.css`, `desktop_gui.py`)**:
  - `aria2c` 출력의 활성 분할 연결 수(`CN:N`)와 `.aria2` 컨트롤 파일 바이너리 비트필드(완료·수신 중·대기 조각)를 32칸 배열로 파싱해 SSE(`job_progress`) 및 API로 실시간 전달.
  - 웹 대시보드와 로컬 데스크톱 GUI 모두에서 **`⚡ aria2 N분할 · 활성 N연결`** / **`🌐 HTTP 단일`** 배지와 **32칸 IDM 스타일 조각 진행 맵**을 실시간 시각화.
- **📈 다운로드 속도·남은 시간(ETA) 6초 이동평균(EMA) 스무딩 적용 (`downloader/engine.py`)**:
  - 기존 0.5초 순간 속도 계산으로 인해 TCP/디스크 버퍼 타이밍에 따라 표시 속도와 남은 시간이 크게 출렁이던 현상을 개선하여, 최근 6초 슬라이딩 윈도우 + EMA 스무딩으로 안정적으로 표시되도록 수정.

---

## [v0.4.7] - 2026-12-19
- **📊 자동화 감시 실시간 진행 상태 · 다음 확인 카운트다운 · 상세 제외 사유 강화 (`downloader/watcher_plugins.py`, `desktop_gui.py`, `static/js/app.js`)**:
  - 백엔드에 다음 자동 확인 시각(`next_check_time`), 실시간 스캔 진행률(`progress`: `새 글 N/M 분석 중`), 구체적 키워드 필터 제외 사유(`제외 키워드('...') 일치` / `포함 키워드 미포함`), 상태 요약(`health`, `summary_counts`) 추가.
  - 데스크톱 GUI 및 웹 대시보드에 1초 단위 다음 확인 카운트다운, 실시간 스캔 진행 배너, 결과 요약 칩, **`🚫 필터 제외`** 필터 버튼 추가. 데스크톱 GUI는 즉시 ON/OFF 토글과 `📋 감시 현황 · 최근 글` 기본 첫 탭 적용.
- **🔧 Romspure 외부 파일 호스팅(1fichier 등) 자동 위임 & 게임 제목 파싱 수정 (`downloader/resolvers/romspure.py`)**:
  - Romspure AJAX가 1fichier 등 외부 파일 호스팅 링크를 반환할 때 전용 리졸버로 자동 위임해 정상 직다운로드되도록 수정하고, 사이트 슬로건 대신 실제 게임명을 제목/서브폴더로 사용.
- **🔧 네이버 카페 본문 내부 게시글 링크 오탐 차단 (`downloader/resolvers/naver_cafe.py`)**:
  - 네이버 카페 게시글 본문에 포함된 다른 카페 게시글 링크(리뷰·양식·안내 글 등)가 `extra_jobs` 다운로드 대상으로 잘못 등록되어 `일부 실패`로 표시되던 문제 수정.

---

## [v0.4.6] - 2026-12-18
- **🛡️ TeraBox 순차 처리 및 요청 간격 조절 정책 추가 (`downloader/manager.py`, `downloader/resolvers/terabox.py`)**:
  - 자동 감시나 일괄 등록 시 여러 테라박스 링크가 병렬로 몰려 보안 인증(`errno: 460030`)이 유발되는 빈도를 완화하기 위해, 테라박스 분석/클라우드 저장을 동시 1개 직렬화하고 요청 간 3초 쿨다운 및 하위 폴더 조회 간 0.5초 간격 조절 적용.
- **⚡ Waitress 스레드 풀 고갈(`Task queue depth` 급증) 방지 (`app.py`, `static/js/app.js`)**:
  - Docker(Waitress) 환경에서 좀비 SSE(`/api/events`) 연결이 워커 스레드를 점유해 웹 UI·API가 지연되던 현상을 해결하기 위해, 동시 SSE 상한(`web_threads // 2` 초과 시 가장 오래된 연결 자동 회수), 180초 최대 수명 및 10초 하트비트(`retry: 1500`), 기본 `WEB_THREADS=32`, `channel_timeout=120`, 브라우저 `pagehide` 시 SSE 즉시 종료 적용.

---

## [v0.4.5] - 2026-12-18
- **🔧 원본 페이지 캡처 & `.url` 바로가기 대상 URL 우선순위 수정 (`downloader/manager.py`, `downloader/resolvers/tistory.py`)**:
  - 커뮤니티/블로그 게시글(Kone, DC, 네이버 카페, 티스토리 등)에 포함된 테라박스·구글 드라이브·MEGA 링크 다운로드 시, 클라우드 리졸버가 반환한 `resolved["source_page_url"]`이 원본 게시글 주소(`job.source_url`)를 덮어써 클라우드 페이지가 캡처·저장되던 버그를 수정.
  - 이제 페이지 전체 캡처와 `.url` 바로가기 모두 원본 게시글 주소(`job.source_url`)와 원본 게시글 제목(`job.source_title`)을 최우선으로 사용.

---

## [v0.4.4] - 2026-12-18
- **🔧 티스토리 본문 외부 클라우드 링크 오류 전파 & 비게시글 URL 필터링 수정 (`downloader/resolvers/tistory.py`)**:
  - 티스토리 게시글 본문에서 감지된 외부 클라우드 링크(TeraBox 등) 해석이 실패할 때, 실제 클라우드 오류(쿠키 만료, 보안 인증 등)를 삼키고 *"다운로드 가능한 첨부파일을 찾을 수 없습니다"* 로 덮어써 표시하던 문제 수정.
  - `TistoryResolver.can_handle()`이 `www.tistory.com`, `/auth/login`, `/manage`, `/rss`, `/category/...` 등 비게시글 내비게이션 URL을 다운로드 대상 링크로 오탐하지 않도록 필터링 강화.

---

## [v0.4.3] - 2026-12-17
- **🎨 데스크톱 GUI 메인 화면 & 자동화 감시 플러그인 UI 전면 재구성 (`desktop_gui.py`)**:
  - **메인 창 버튼 재배치**: 상단 헤더(`📂 저장 폴더`, `🤖 자동 감시` 바로가기, `🌐 웹 UI`, `⚙️ 환경설정`), 새 다운로드 추가 카드(입력 도우미 / URL 입력 / 옵션·시작 분리), 목록 탐색 바(상태 탭 + 출처 필터 + 검색), 하단 제어 바(좌: 선택 항목 제어 + 구분선 + 미선택 시 자동 비활성화 / 우: 목록 일괄 정리)로 역할별 완전 분리.
  - **자동화 감시 플러그인 UI 개편**: 좌측 전체 설치/목록 패널과 우측 개별 플러그인 워크스페이스 분리. 개별 제어 버튼(`⚡ 지금 확인`, `🔁 최신 글 재스캔`, `📌 기준점 재설정`, `⬇ 내보내기`, `🗑 삭제`)을 선택한 플러그인 헤더 카드 안으로 이동하고, 하단을 `⚙️ 플러그인 설정`(전체 높이 스크롤 + 세로 스택 3개 그룹) / `📋 최근 확인 글 (20건)` 2개 탭으로 분리해 설정 가림 현상 완전 해소.
- **🧪 자동화 감시 플러그인 드라이런(`dry_run`) 모드 추가 (`downloader/watcher_plugins.py`, `app.py`, `desktop_gui.py`, `static/js/app.js`)**:
  - 각 플러그인의 `⚡ 지금 확인` 옆에 **`🧪 드라이런`** 체크박스를 추가해, 실제 다운로드 큐 등록이나 기준점(`seen_posts`) 변경 없이 새 글과 다운로드 후보 개수만 미리 확인(`🧪 미리보기`) 가능.
  - 비활성화 상태의 플러그인은 실수 다운로드 방지를 위해 **`🧪 드라이런`이 자동 기본 체크**되도록 적용(웹 대시보드 & 로컬 데스크톱 GUI 동시 지원).

---

## [v0.4.2] - 2026-12-16
- **🔧 후속 작업(`extra_jobs`)의 타 서비스 옵션 누수 및 중복 다운로드 버그 수정 (`downloader/manager.py`, `downloader/addons/registry.py`)**:
  - 게시글 내 첫 번째 링크가 MEGA/Proton Drive/Transfer.it 등 특수 태스크로 해석된 뒤, 같은 게시글의 두 번째 링크(예: 네이버 카페 `.txt` 첨부파일)를 후속 작업으로 등록할 때 부모의 `mega_*` / `proton_*` / `node_*` 옵션이 누수되어 두 번째 파일에 첫 번째 대용량 파일이 중복 다운로드되던 치명적 버그 수정.
  - `addon_registry.find_task_addon()`에서 이미 확정된 서비스(`Naver Cafe`, `GoFile` 등)가 다른 서비스의 커스텀 태스크 애드온으로 가로채기되지 않도록 2중 방어 적용.
- **🔧 웹페이지 다중 링크(`extra_jobs`) HTML 누수 및 서브폴더 불일치 수정 (`downloader/resolvers/webpage.py`, `downloader/manager.py`)**:
  - 크롬 확장 등에서 `page_html`이 전달될 때 후속 작업 옵션으로 전체 HTML이 복사되어 `jobs.json`이 비대해지던 문제 수정.
  - 자동 서브폴더 미사용 시 첫 번째 파일과 후속 파일의 저장 서브폴더 표기가 어긋나던 문제 통일.

---

## [v0.4.1] - 2026-12-16
- **🖥️ 순수 PyQt6 네이티브 Windows 데스크톱 앱 구현 & 웹 대시보드 100% 기능 동등성 확보 (`desktop_gui.py`, `tray_app.py`, `build.py`)**:
  - 기존 웹앱 래퍼 대신 **순수 PyQt6 네이티브 데스크톱 앱(`RemoteDownloaderWindow`, `SettingsDialog`, `PluginEditorDialog`)**으로 전환: 다크 테마, URL/`.torrent` 드래그 앤 드롭, `Ctrl+Enter` 전송, 실시간 속도/여유 공간 표시, 탭·출처·검색 필터, 단일/다중 파일 트리, 우클릭 메뉴, 창 `X` 닫기 시 트레이 최소화 지원.
  - 웹 대시보드 기능 전면 동기화: **자동 감시 플러그인 JSON 에디터·참고 템플릿 3종 불러오기·비동기 Dry-run 테스트·내보내기·최근 20건 로그 필터(`전체/받음/미받음`)·개별 받기**, **Google Drive OAuth 연결/해제**, **API 토큰 확인·복사·재생성**, **아웃바운드 프록시 출구 IP 비교**, **GitHub 최신 버전 확인** 지원.
  - 플러그인 즉시 확인·기준점 재설정·개별 받기·프록시 IP 확인·버전 확인을 모두 백그라운드 비동기 스레드로 처리하여 UI 멈춤 제거.
- **🔧 레거시 워처 제거 & 번들 참고 템플릿 분리 리팩토링 (`app.py`, `downloader/watcher_plugins.py`, `watcher_plugin_templates/`)**:
  - `app.py`에서 구형 `kone_watcher` 자동 시작 호출을 완전히 제거하여, 사용자가 설치한 JSON 자동 감시 플러그인만 실행되도록 정리.
  - 번들 참고 템플릿 3종을 `watcher_plugin_templates/` 디렉터리로 분리하여 소스 실행 환경(`CONFIG_DIR == 프로젝트 루트`)에서 템플릿이 설치된 플러그인으로 잘못 등록되던 문제 해결.

---

## [v0.4.0] - 2026-12-16
- **🖥️ Windows 시스템 트레이 상주 서버 & 독립 데스크톱 GUI 앱 지원 (`tray_app.py`, `app.py`, `build.py`)**:
  - Windows 실행 파일(`RemoteDownloader.exe`)을 커맨드창 없는 `--windowed` 트레이 상주 앱으로 전환하고 실행 파일 아이콘 적용.
  - 실행 시 주소창·탭이 없는 **독립 데스크톱 GUI 창**이 자동 실행되며, 루프백(`127.0.0.1`) 전용 메모리 부트스트랩 토큰(`/desktop/login`)으로 로그인 없이 즉시 모든 기능 사용 가능 *(외부 IP 및 무효 토큰은 403 차단)*.
  - 창을 닫아도 서버는 트레이에 계속 상주하며, 트레이 클릭/우클릭 메뉴에서 **🖥️ 데스크톱 GUI 열기**, **🌐 기본 브라우저로 열기**, **📂 다운로드 폴더 열기**, **📋 접속 주소 복사**, **📄 서버 로그 보기**(`remote_downloader.log` 회전 저장), **🚀 Windows 시작 시 자동 실행**(`--minimized`), **❌ 서버 종료** 지원.
  - NAS Docker / Linux 환경 및 Windows `--console` 플래그 실행과 100% 호환 유지.

---

## [v0.3.9] - 2026-12-16
- **🧩 크롬 확장 `현재 탭 전송` + `페이지 링크 스캔` 스마트 단일 버튼 통합 (`extension/popup.html`, `extension/popup.css`, `extension/popup.js`)**:
  - 기존 2개 버튼을 **`현재 페이지 다운로드`** 단일 버튼으로 통합하여, 클라우드 직링크 탭이면 즉시 전송하고 일반 게시글이면 DOM 링크·Base64·암호 자동 스캔(미발견 시 서버 폴백 전송)으로 동작하도록 개선.

---

## [v0.3.8] - 2026-12-16
- **🔧 JSON 워처 플러그인과 레거시 워처 중복 실행 방지 (`app.py`)**:
  - `kone_watcher` JSON 플러그인이 설치된 상태에서 전역 설정 저장·플러그인 설치·설정 변경 시 구버전 내장 `KoneWatcher`가 함께 동작해 전용 저장 폴더(`base_subfolder`) 대신 다운로드 루트에 저장되던 문제를 수정.

---

## [v0.3.7] - 2026-12-15
- **🧩 크롬 확장 직접 입력란 상시 펼침 고정 (`extension/popup.html`, `extension/popup.js`)**:
  - `➕ 링크 직접 추가 / 드래그` 영역이 접히지 않고 항상 펼쳐져 있도록 변경.
- **⚡ 목록/작업 삭제 확인창 제거 (`static/js/app.js`)**:
  - 웹 대시보드의 `완료 비우기`, `실패 비우기`, 개별 작업 삭제, 그룹 삭제 시 번거로운 `confirm` 확인창 없이 즉시 삭제되도록 개선 *(크롬 확장과 동작 통일)*.

---

## [v0.3.6] - 2026-12-14
- **🛡️ 자동 다운로드 대용량 승인 대기(`auto_download_max_gb`) 추가 (`config.py`, `app.py`, `downloader/manager.py`, `templates/index.html`, `static/js/app.js`)**:
  - 설정한 용량(GB, `0 = 제한 없음`) 이상인 자동 다운로드 작업(단일 파일 또는 다중 파일 폴더 합산 용량)이 감지되면 자동 시작하지 않고 `일시정지(승인 대기)` 상태로 멈추며, 사용자가 **▶ 재개**를 누를 때만 다운로드 시작.
- **📋 자동 감시 최근 게시글 20건 이력 조회 · 필터 · 개별 수동 받기 추가 (`downloader/watcher_plugins.py`, `app.py`, `static/js/app.js`)**:
  - 각 플러그인 카드에서 최신 글 1개뿐 아니라 **최근 게시글 최대 20건**의 다운로드 상태(`✅ 받음`, `🔁 중복`, `🚫 필터`, `❌ 실패`, `📄 미받음`)를 확인하고 `전체 / ✅ 받음 / 📄 미받음` 필터 및 개별 **`⬇️ 받기`** 버튼으로 원하는 글만 즉시 수동 다운로드 가능.
- **🔧 설정 모달 하단 버튼 찌그러짐 수정 (`static/css/style.css`)**:
  - `.settings-modal-footer`가 기존 `.modal-actions`의 `position: sticky; bottom: -22px; margin-bottom: -6px;`을 상속해 하단이 잘리던 문제를 수정.

---

## [v0.3.5] - 2026-12-14
- **🎨 웹 대시보드 설정 모달 2-Pane 사이드바 레이아웃 전면 개편 (`templates/index.html`, `static/css/style.css`, `static/js/app.js`)**:
  - 설정 모달을 넓은 2단 구조(`980px`, 좌측 고정 사이드바 + 우측 독립 스크롤 본문 + 하단 고정 저장 바)로 개편하고, 모든 설정 영역을 명확한 카드 계층으로 통일 *(모바일은 기존 가로 스와이프 탭 자동 전환)*.
  - 자동화 감시 플러그인 목록을 **기본 접힘 2줄 요약 카드 + 펼침 시 2열 설정 그리드**로 재구성하여 다수의 플러그인을 한눈에 관리 가능.
- **🔎 메인 대시보드 실시간 검색 · 출처 필터 · 실패 일괄 재시도 추가 (`templates/index.html`, `static/css/style.css`, `static/js/app.js`)**:
  - 작업 목록에 파일명·제목·폴더 실시간 검색창과 `전체 / 🤖 자동 / 👤 수동` 퀵 필터, `🔄 실패 재시도` 일괄 버튼, 입력창 `✕ 지우기` 버튼 및 `Ctrl+Enter` 즉시 시작 단축키 추가.
- **🧩 크롬 확장 프로그램 팝업 UX 개선 (`extension/popup.html`, `extension/popup.css`, `extension/popup.js`)**:
  - 상단 요약 바에 **`🧲 가로채기 ON/OFF`** 원클릭 토글 칩 추가, 직접 입력란 스마트 접힘(클립보드 링크 감지 시 자동 펼침), 설정 모달 섹션 구분선 정리.

---

## [v0.3.4] - 2026-12-14
- **🛡️ JSON 자동 감시 플러그인 아웃바운드 프록시 자동 폴백 및 쿠키 정제 (`downloader/watcher_plugins.py`, `watcher_plugins/`)**:
  - 워처 플러그인 HTTP 요청이 SNI 차단·연결 오류(`ConnectionError`/`Timeout` 등)로 실패할 때 설정된 아웃바운드 프록시(WARP/SOCKS5)로 자동 재시도하도록 보강 (`on_failure` 모드 포함).
  - 플러그인 `cookie` 설정에 개발자 도구에서 복사한 `Cookie:` 헤더 접두어가 포함되어도 자동 제거 후 적용.
  - 공개 레퍼런스 템플릿 3종(`example_html_board.json`, `example_json_api.json`, `example_rss_feed.json`)에 `base_subfolder` 및 파일명 화이트·블랙리스트 스키마 반영.

---

## [v0.3.3] - 2026-12-14
- **📂 자동 감시 플러그인별 전용 상위 저장 폴더(`base_subfolder`) 및 중첩 서브폴더 지원 (`downloader/watcher_plugins.py`, `downloader/manager.py`, `static/js/app.js`)**:
  - 각 워처 플러그인마다 **플러그인 전용 저장 폴더**를 지정할 수 있도록 추가하여, 어느 감시 플러그인에서 수집된 파일인지 `<다운로드 폴더>/<플러그인 폴더>/<글 제목>/` 형태로 깔끔하게 구분 저장 가능 *(비워두면 다운로드 루트 저장)*.
  - `DownloadManager`가 `/` 구분 중첩 서브폴더 경로를 세그먼트별로 안전하게 정제(`..` 경로 이탈 차단)해 생성하도록 보강.

---

## [v0.3.2] - 2026-12-14
- **🔧 워처 플러그인 설정 저장 400 오류(`문자열 필드의 형식이 올바르지 않습니다`) 수정 (`app.py`)**:
  - 전역 JSON 검증 미들웨어(`validate_json_body`)가 워처 플러그인 설정의 `subfolder`(불리언 체크박스)를 문자열 필드로 오검증해 화이트·블랙리스트 등 플러그인 설정 저장이 차단되던 버그를 수정.

---

## [v0.3.1] - 2026-12-14
- **🛡️ JSON 자동 감시 플러그인 비-다운로드 링크 오탐 수정 (`downloader/watcher_plugins.py`)**:
  - 게시글 상세 페이지에서 게시판 자체 도메인(카테고리·페이지네이션·사이드바 다른 글), SNS·영상·이미지 링크가 다운로드 후보로 잘못 등록되던 문제를 수정하고, 지원 클라우드 호스터 · `magnet:` · 다운로드 가능한 파일 확장자만 추출하도록 보강.
- **🎯 자동 감시 파일명 화이트리스트·블랙리스트 및 말머리 필터 추가 (`downloader/watcher_plugins.py`, `downloader/manager.py`, `static/js/app.js`, `watcher_plugins/`)**:
  - 글 제목 필터(`include_keywords`, `exclude_keywords`)가 게시판 말머리(`category`)까지 함께 검사하도록 개선.
  - 파일명 기준 화이트리스트(`file_include_keywords`) 및 블랙리스트(`file_exclude_keywords`, 예: `apk, exe`)를 추가하여, 단일 파일 및 다중 파일 폴더(테라박스·고파일·MEGA 등) 해석 시 원치 않는 파일만 자동 제외하고 나머지만 다운로드.
- **🔔 크롬 확장 다운로드 가로채기 확인 알림창(기본값) 추가 (`extension/background.js`, `extension/popup.html`, `extension/popup.js`)**:
  - 다운로드 감지 시 로컬 다운로드를 잠시 일시정지한 뒤 시스템 알림창(**🚀 원격 서버로 전송** / **💻 브라우저로 계속 받기**)으로 사용자 확인을 받도록 기본 동작을 개선 *(알림창을 닫으면 로컬 다운로드 자동 재개, 확장 설정에서 기존 즉시 전송 모드도 선택 가능)*.

---

## [v0.3.0] - 2026-12-14
- **🧩 JSON 선언형 자동 다운로드 감시 플러그인 시스템 도입 (`downloader/watcher_plugins.py`, `app.py`, `templates/index.html`, `static/js/app.js`, `watcher_plugins/`, `docs/WATCHER_PLUGIN_GUIDE.md`)**:
  - 특정 사이트에 고정되어 있던 자동 감시 기능을 **임의 코드 실행 없는 순수 JSON 플러그인** 아키텍처로 전면 개편.
  - `html`(CSS 선택자/정규식), `json_api`(점 경로), `rss`(RSS 2.0/Atom), `regex` 목록 파서 및 `html`, `rsc_tlv`, `json_api`, `regex`, `none` 상세 링크 추출기를 코어에 내장하여, JSON 명세 작성만으로 원하는 사이트의 새 글·다운로드 링크(Base64·단축 URL 포함)를 자동 수집 가능.
  - 웹 대시보드 **⚙️ 설정 → 자동화** 탭에서 **📂 JSON 파일 업로드**, **✏️ JSON 직접 작성/드라이런 테스트(미리보기)**, **포함/제외 키워드 필터**, **기준점 재설정·최신 글 재스캔**, **⬇ JSON 내보내기** 및 삭제를 모두 지원.
  - 설치된 플러그인은 `CONFIG_DIR/watcher_plugins/`(Docker NAS `/config/watcher_plugins/`)에 영구 보관되어 앱·컨테이너 업데이트 후에도 유지됨.
  - 레퍼런스 템플릿 3종(`example_html_board.json`, `example_rss_feed.json`, `example_json_api.json`) 및 제작 가이드(`docs/WATCHER_PLUGIN_GUIDE.md`) 제공.
- **🧲 크롬 확장 프로그램 브라우저 다운로드 자동 가로채기 추가 (`extension/manifest.json`, `extension/background.js`, `extension/popup.html`, `extension/popup.css`, `extension/popup.js`)**:
  - `storage.to`(`cdn.filehosting.io`) 등 브라우저 확인·Turnstile 통과 후 발급되는 직링크를 크롬이 다운로드 시작하는 즉시 확장이 가로채 로컬 다운로드를 자동 취소하고 원격 다운로더 서버(PC/NAS)로 전송 *(전송 실패 시 로컬 다운로드 자동 재개)*.
  - 확장 설정 모달에 **브라우저 다운로드 자동 가로채기** ON/OFF 토글 및 적용 범위 선택(`파일 호스팅·클라우드 및 50MB+ 파일만` / `모든 HTTP/HTTPS 다운로드`) 추가.

---

## [v0.2.14] - 2026-12-13
- **🔎 게시글 자동링크 깨짐(`%C2%A0`·짝 없는 괄호/조사) 정제 및 참고용 인용 링크 필터링 (`downloader/url_helper.py`, `downloader/resolvers/webpage.py`, `downloader/engine.py`, `downloader/resolvers/github.py`)**:
  - 에디터 자동링크가 URL 뒤에 붙은 괄호·조사·`&nbsp;(%C2%A0)` 문장까지 `href`로 흡수해 `404` 오류 및 중복 작업을 만들던 문제를 `trim_url_trailing_prose()`로 정제 *(균형 괄호 파일명은 보존)*.
  - `Referer` 등 HTTP 요청 헤더에 비-ASCII 문자가 포함되어도 `'latin-1' codec can't encode` 예외 없이 퍼센트 인코딩되도록 보강.
  - 전용 클라우드 링크를 GitHub 단일 파일(`blob`/`raw`)보다 우선 배치하고, 주요 클라우드 다운로드가 존재하는 게시글에서는 `참고했습니다`/`참고하고` 등 인용 문맥의 보조 링크를 자동 제외.
- **📄 `.txt`·`.pnach` 등 직접 파일 및 비-HTML 응답 `WebPageResolver` 오인식 수정 (`downloader/resolvers/webpage.py`)**:
  - `github.io` 등 정적 호스팅 도메인의 `.txt`, `.pnach`, `.cht`, `.ini`, `.json`, `.nfo`, `.srt` 등 직접 파일 URL을 `WebPageResolver`가 가로채 HTML 게시글로 파싱하려던 문제를 수정하고, 확장자가 없는 URL이라도 비-HTML(`text/plain`, `attachment` 등) 응답이면 즉시 직링크 다운로드로 전환하도록 보강.

---

## [v0.2.13] - 2026-12-13
- **📄 HTML 파일 다운로드 허용 전역 설정 추가 (`config.py`, `app.py`, `downloader/transfer_policy.py`, `downloader/manager.py`, `templates/index.html`, `static/js/app.js`)**:
  - 웹 대시보드 **⚙️ 설정 → 기본/다운로드 설정**에 **`📄 HTML 파일 다운로드 허용 (웹 패처 .html 등 차단 해제)`**(`allow_html_downloads`, 기본 `false`) 옵션을 추가해, HTML 형식의 웹 패처·문서 파일을 차단 없이 즉시 저장할 수 있도록 지원 *(기본값 해제 시 기존 HTML 차단 및 개별 `⚡ 강제 다운로드` 동작 유지)*.
- **📋 크롬 확장 프로그램 입력창 클립보드 붙여넣기 버튼 추가 (`extension/popup.html`, `extension/popup.js`, `extension/popup.css`)**:
  - 크롬 확장 팝업의 **링크 직접 추가** 영역에 **`📋 붙여넣기`** 버튼을 추가해 클릭 한 번으로 시스템 클립보드 텍스트를 입력창에 붙여넣고, 추출 암호 힌트가 포함된 경우 암호 입력칸까지 자동 채워지도록 개선.

---

## [v0.2.12] - 2026-12-12
- **☁️ Google Drive 할당량 초과 자동 OAuth 사본 우회 안정화 (`downloader/resolvers/gdrive.py`, `downloader/manager.py`, `downloader/engine.py`, `downloader/aria2_http_engine.py`)**:
  - `GoogleDriveResolver`의 사전 직링크 검증(`chk_resp`) 도중 OAuth API 오류(`RuntimeError` 등)가 `except Exception`에 삼켜져 할당량 초과 링크가 그대로 전송 단계로 넘어가던 버그를 수정하고, `#uc-download-link` 경로에도 사전 할당량 검증을 확장.
  - 전송 단계(`DownloadTask` / `Aria2HttpDownloadTask`)에서 Google Drive 24시간 할당량 초과가 감지된 경우에도 `DownloadManager`가 런타임으로 Google Drive 공식 API 임시 사본 생성 → 다운로드 → 완료/중단 시 임시 사본 자동 삭제를 수행하도록 폴백 추가.
  - `options`에 빈 문자열(`""`)로 넘어온 `gdrive_refresh_token` 등이 `settings.json`의 정상 연결 토큰을 덮어쓰지 않도록 보강.
- **🧩 크롬 확장 프로그램 다중 파일 그룹 하위 폴더 경로 표시 반영 (`extension/popup.js`, `extension/popup.css`)**:
  - 웹 대시보드(`v0.2.11`)와 동일하게 크롬 확장 팝업 그룹 목록에서도 공통 루트 폴더 헤더, 하위 파일 **`📁 하위폴더/`** 상대 경로 배지, `(하위 폴더 경로, 파일명)` 정렬을 적용.

---

## [v0.2.11] - 2026-12-12
- **📂 다중 파일 그룹 하위 폴더 경로 표시 및 폴더순 정렬 개선 (`static/js/app.js`, `static/css/style.css`)**:
  - 중첩 폴더 다운로드 그룹 내 하위 파일들이 서로 다른 하위 폴더에 저장되는 경우 파일명 앞에 **`📁 하위폴더/`** 상대 경로 배지를 표시해 동일/유사 파일명이 중복 다운로드로 오인되지 않도록 개선.
  - 그룹 카드 헤더의 폴더 태그 및 제목이 첫 번째 파일의 하위 폴더 대신 그룹 전체의 공통 루트 폴더를 표시하도록 보정하고, 그룹 내부 파일 목록을 `(하위 폴더 경로, 파일명)` 순으로 정렬.

---

## [v0.2.10] - 2026-12-12
- **🍪 테라박스 설정 UI·가이드·파서 전체 쿠키 입력 기준 개편 (`templates/index.html`, `downloader/resolvers/terabox.py`, `README.md`)**:
  - 설정 라벨 및 가이드를 기존 `ndus` 단일 값 중심에서 **개발자 도구 `Network` 탭 `Request Headers → cookie` 전체 쿠키 문자열 입력** 기준으로 개편하고, `HttpOnly` 쿠키를 읽지 못하던 콘솔 가이드를 제거.
  - `Cookie:` / `cookie:` 헤더 접두어가 함께 복사된 문자열도 자동 정리해 모든 쿠키 키를 세션에 적용하도록 파서를 보강 *(기존 `ndus` 단일 값 입력도 하위 호환 유지)*.

---

## [v0.2.9] - 2026-12-12
- **🔧 테라박스(TeraBox) 쿠키 인증 회귀 복원 및 `errno: 400136` 암호 재전송 차단 (`downloader/resolvers/terabox.py`, `downloader/error_classifier.py`)**:
  - `v0.2.7`에서 도입된 PC 직다운로드(`download`) 모드 비로그인 선시도가 테라박스 서버의 비로그인 보안 차단(`errno: 400136`/`460030`)을 유발하던 회귀를 제거하고, `v0.2.0`과 동일하게 등록된 `ndus` 쿠키가 있으면 단일 세션에 즉시 적용(미설정 시 비로그인 단일 세션)하도록 복원 *(중첩 폴더 재귀 지원 및 `460030` 안내 메시지는 유지)*.
  - `/share/verify`에서 `errno: 400136` 또는 `460030`이 반환되면 남은 후보 비밀번호(`auto_passwords`)를 추가 전송하지 않고 즉시 중단하도록 수정하고, `400136`을 영구/비폴백 오류 분류에 명시 추가.
- **🛡️ 아웃바운드 프록시 미사용 시 `requests.Session` 훅 지연 설치 (`config.py`)**:
  - 전역 프록시(`always`) 또는 장애 보조 프록시(`temporary_outbound_proxy`)가 실제로 활성화될 때만 `requests.Session.merge_environment_settings` 훅을 설치해, 프록시 미사용 시 순정 `requests` 동작을 그대로 유지하도록 개선.

---

## [v0.2.8] - 2026-12-12
- **🔧 작업 옵션(`job.options`) 전역 설정 스냅샷 박제 버그 수정 (`downloader/manager.py`)**:
  - `add_url()`에서 전역 설정(`settings`) 전체를 `job.options`에 복사하던 문제를 제거해, 설정 변경(`terabox_mode`, `terabox_cookie`, `outbound_proxy_mode`, `outbound_proxy_enabled`, `gofile_token`, `gdrive_*` 등) 후 기존 작업을 재시도(`🔄 다시 다운로드`)할 때 항상 최신 설정이 즉시 반영되도록 수정.
  - 기존 `jobs.json`에 저장된 구버전 작업도 복원·재시도 시 전역 설정 스냅샷을 자동 정리하고, `auth_password`·`secret_key`·`api_token` 등이 `jobs.json`에 중복 기록되지 않도록 보안 보강.

---

## [v0.2.7] - 2026-12-12
- **🔑 테라박스 자동 지연 인증(비로그인 우선 → 로그인 필수 시 자동 쿠키 적용) (`downloader/resolvers/terabox.py`)**:
  - `PC 직접 다운로드(download)` 모드에서 비로그인 공개 조회를 먼저 시도해 `dlink`가 발급되면 `ndus` 쿠키를 전송하지 않고 즉시 다운로드하고, 파일 목록 조회 후 `dlink` 발급에 로그인이 필요한 경우에만 등록된 `ndus` 쿠키를 자동 적용하도록 개선 *(클라우드 저장 `save` 모드는 기존처럼 `ndus` 즉시 사용)*.
  - 중첩 하위 폴더 재귀 탐색 중 `errno: 460030 (dragdrop)` 보안 인증 응답이 반환될 때 `"파일 없음"`으로 오표시되지 않고 정확한 보안 인증 안내를 전파하도록 보완.

---

## [v0.2.6] - 2026-12-12
- **🛡️ 아웃바운드 프록시 기본 모드 및 보조 프록시 고착 버그 수정 (`config.py`, `app.py`, `downloader/manager.py`, `downloader/resolvers/gofile.py`, `static/js/app.js`)**:
  - `outbound_proxy_mode` 기본값을 `"on_failure"`로 통일하고, 해당 키가 없던 기존 `settings.json` 로드 시 `OUTBOUND_PROXY_MODE` 환경변수(또는 `"on_failure"`)가 무시된 채 `"always"`로 덮어써지던 버그를 수정.
  - `on_failure` 모드에서 보조 프록시가 1회 적용된 작업의 수동 재시도(`retry_job`) 및 파생 후속 작업(`extra_jobs`)에서 주입된 `proxy` 키가 남지 않도록 정리해 다시 직접 연결부터 시도하도록 보완.
- **🔎 테라박스 보안 인증(`errno: 460030 / dragdrop`) 진단 및 오류 분류 개선 (`downloader/resolvers/terabox.py`, `downloader/error_classifier.py`)**:
  - 테라박스 `/share/list`·`/share/transfer`의 `460030 (dragdrop)` 보안 인증 응답이 `"파일 없음"` 또는 `"암호 불일치"`로 오표시되던 문제를 수정하고, 영구/비폴백 오류로 분류해 불필요한 자동 재시도 및 보조 프록시 폴백을 차단.

---

## [v0.2.5] - 2026-12-12
- **🔐 Proton Drive 공개 공유 링크 정식 지원 (`downloader/resolvers/protondrive.py`, `downloader/addons/services/protondrive.py`, `downloader/browser_solver.py`)**:
  - `drive.proton.me/urls/...#<key>` 공개 공유 링크 전용 리졸버 및 헤드리스 Chromium 기반 E2EE 복호화 다운로드 태스크(`ProtonDriveDownloadTask`) 추가.
  - 프래그먼트 복호화 키 보존, 커스텀 공유 비밀번호 후보 자동 입력, 실시간 UI 진행률(`XX MB / YY MB`) 대시보드 연동, Chrome 내부 컴포넌트 업데이터 아티팩트(`Cr24`/`downloads.htm`) 자동 필터링, 웹 대시보드·크롬 확장 프로그램 배지/패턴 연동을 지원.
- **🔎 스킴 생략 및 도메인 난독화 클라우드 링크 자동 복원 (`downloader/url_helper.py`, `downloader/resolvers/webpage.py`)**:
  - 커뮤니티 게시글 본문·`<a>` 태그·Base64·수동 입력에 `https://`가 생략되었거나(`drive.proton.me/urls/...`), 도메인의 `.`이 `?`, `/?`, `.?`, `?.`, `,`, `[.]`, `[dot]`, `(.)`, `(dot)`, `점` 등으로 치환된 주요 클라우드 링크(`transfer?it/t/...`, `transfer/?it/t/...` 등)를 자동 검출·복원하도록 개선.
- **🌐 Transfer.it SOCKS5 프록시 스트리밍 호환성 보완 (`downloader/resolvers/transferit.py`)**:
  - 전역 SOCKS5 프록시 활성화 상태에서 `httpx`의 `socksio` 미설치 `ImportError` 발생 시 `PySocks` 기반 `requests` 스트리밍으로 자동 폴백되도록 수정.

---

## [v0.2.4] - 2026-12-12
- **📦 테라박스(TeraBox) 중첩 공유 폴더 직다운로드 지원 및 하위 폴더 구조 보존 (`downloader/resolvers/terabox.py`, `downloader/manager.py`)**:
  - 다단계 중첩 폴더로 공유된 테라박스 링크에서 PC 직접 다운로드(`download`) 시 하위 폴더를 재귀적으로 탐색(페이지네이션 포함)해 모든 파일 직링크와 상대 경로(`rel_dir`)를 추출하도록 개선 *(클라우드 저장 `save`/`transfer` 모드는 기존처럼 루트 폴더 1회 전송 유지)*.
  - 암호 인증 후 `BOXCLND`/`BDCLND` 쿠키가 `1024terabox.com`을 포함한 전체 테라박스 도메인에 일관 적용되도록 보완.
  - 다중 파일 다운로드 그룹의 파일별 상대 하위 폴더(`rel_dir`) 계층을 안전하게 보존하고, 그룹 중복 검사 기준을 `(대상 폴더, 파일명)`으로 보강해 서로 다른 하위 폴더의 동일 파일명이 중복으로 제외되지 않도록 수정.
- **🔧 정적 타입 검사(Pyrefly·Pyright) 전면 정리 (`app.py`, `auth.py`, `config.py`, `downloader/`, `tests/`)**:
  - 프로젝트 전반의 타입 주석 불일치 및 불필요한 타입 변환 경고를 해소해 Pyrefly·Pyright 진단 0건 달성.

---

## [v0.2.3] - 2026-12-10
- **🐳 Docker 업데이트 배너 분기 및 보조 프록시 전송 실패 재시도 확장**:
  - **Docker/NAS 환경 전용 업데이트 안내 UI (`app.py`, `static/js/app.js`)**:
    - `/api/app/update/check` 응답에 `is_docker`·`docker_image` 필드를 추가해 Docker/NAS 환경에서는 Windows용 실행 파일 자가 업데이트 문구 대신 Container Manager / `docker compose pull && docker compose up -d` 안내와 `📋 업데이트 명령 복사` 버튼을 표시하도록 개선.
  - **보조 프록시(`on_failure`) 다운로드 전송 실패 재시도 범위 확장 (`downloader/error_classifier.py`, `downloader/manager.py`, `templates/index.html`, `README.md`)**:
    - 연결 타임아웃·DNS/SSL 오류뿐 아니라 다운로드 중 스트림·청크 중단(`ChunkedEncodingError`/`IncompleteRead`/`EOF`), 오리진 5xx(`500`/`520`~`526`), `aria2` 전송 실패 및 실행 중 예외로 중단된 경우까지 보조 프록시로 1회 자동 이어받기 재시도하도록 확장 *(할당량·429·권한·404·비밀번호·HTML 차단·디스크 부족은 서비스 정책 준수 및 안전을 위해 제외 유지)*.
    - 수동 재시도(`retry_job`) 시 이전 `_fallback_proxy_tried` 플래그를 초기화해 보조 프록시 재시도가 다시 정상 동작하도록 보완.

---

## [v0.2.2] - 2026-12-10
- **🧹 전체 코드베이스 리팩토링 및 보안·동시성 안정화**:
  - **공용 저장소·오류 분류 모듈 분리 및 설정 직렬화 단일화 (`downloader/storage.py`, `downloader/error_classifier.py`, `config.py`, `app.py`)**:
    - 중복되던 원자적 JSON 저장(`atomic_write_json`), 프록시 URL 스킴 검증(`validate_proxy_url`), 영구/재시도/보조 프록시 적합 오류 판별, 설정 응답 직렬화(`serialize_public_settings`)를 공용 모듈로 추출·통합.
    - Google Drive OAuth 콜백 HTML의 스크립트 이탈 XSS 방지 및 `postMessage` 오리진 제한, 확장 업데이트 API의 `X-Forwarded-For` 스푸핑 차단, 릴리즈 태그 파라미터 검증, 스토리지 캐시·종료 시퀀스 락 보강, `IS_DOCKER=0` 오탐 수정.
  - **작업 생명주기·리졸버 리소스 누수 해소 (`downloader/manager.py`, `downloader/kone_watcher.py`, `downloader/resolvers/`)**:
    - 완료 작업에 대한 `cancel_job()` 덮어쓰기 방지, `clear_jobs()` 시 Google Drive 임시 사본 정리 누락 및 중복 `stop()` 해소, 자동 재시도 타이머 추적·취소, `aria2` 폴백 후 보조 프록시 중지 플래그 검증 보완.
    - 다수 리졸버의 미종료 `requests.Session()` 및 `stream=True` 응답 정리, `MEGA`/`Transfer.it` 스트리밍 전역 프록시 연동, `GoFile`/`MYBOX` `can_handle()` 불필요한 설정 파일 I/O 제거.
  - **웹 프론트엔드 및 크롬 확장 프로그램 버그·XSS·데드코드 정리 (`static/js/app.js`, `static/css/style.css`, `templates/index.html`, `templates/login.html`, `extension/`)**:
    - 웹 대시보드 토스트 레벨(`info`/`success`) 오표시 및 설정 저장 직후 토큰 갱신 버그 수정, 인라인 클릭 핸들러 이스케이프 강화, `safeLinkUrl`·`event.origin` 검증 및 HTTP LAN 클립보드 폴백 추가, `pagehide` SSE 정리 및 숨김 탭 폴링 중지.
    - 크롬 확장 대시보드 감지 버그(`#jobsList`), 팝업 그룹 액션 일괄 처리, `safeLinkUrl` 적용, URL 패턴 동기화, 미사용 CSS/JS/매니페스트 권한 정리.
- **📖 매뉴얼 전면 리뉴얼 (`README.md`)**:
  - 아키텍처 다이어그램, Windows·시놀로지 NAS(Docker/WARP/Gluetun VPN/역방향 프록시/Tailscale/환경변수 레퍼런스), 아웃바운드 보안 프록시, Google Drive OAuth 2.0, 크롬 확장 프로그램, 스마트폰 연동, 문제 해결 FAQ를 최신 기준으로 전면 개편.

---

## [v0.2.1] - 2026-12-10
- **✨ 신규 기능 및 보안·안정성 개선**:
  - **전역 아웃바운드 보안 프록시(ON/OFF · 동작 모드) 및 출구 IP 확인 UI/API (`config.py`, `app.py`, `downloader/transfer_policy.py`, `downloader/manager.py`, `templates/index.html`, `static/js/app.js`)**:
    - 웹 설정 **보안** 탭에 전역 아웃바운드 프록시(`HTTP`/`HTTPS`/`SOCKS5`/`SOCKS5H`, `PySocks` 포함)와 주소를 보존한 채 켜고 끌 수 있는 **ON/OFF 스위치(`outbound_proxy_enabled`)**, **원클릭 프리셋(Windows WARP · NAS Docker WARP · NAS gluetun)**, **출구 IP 연결 확인(`/api/network/egress-test`)**을 추가.
    - `always`(항상 프록시 경유 — 모든 리졸버 HTTP 요청 및 파일 다운로드에 적용, `localhost`/사설 LAN/Tailscale 자동 제외)와 `on_failure`(기본 직접 다운로드 · 네트워크 연결 장애/타임아웃/5xx 시에만 보조 프록시로 재시도) 두 가지 동작 모드를 지원.
  - **NAS / Docker 무손실 업데이트 및 Cloudflare WARP·VPN 사이드카 구성 (`.env.example`, `docker-compose.yml`, `docker-compose.warp.yml`, `docker-compose.vpn.yml`)**:
    - `.env` 기반 경로·환경변수 분리와 `/config/settings.json` 우선 보존 로직으로 `docker compose pull && docker compose up -d` 업데이트 시 기존 설정과 작업 기록이 손실되지 않도록 정비.
    - 시놀로지 DSM 구형 커널(`nftables` 미지원)에서도 특수 권한 없이 동작하는 순수 유저스페이스 Cloudflare WARP 로컬 프록시 구성(`ghcr.io/kingcc/warproxy`, `docker-compose.warp.yml` 및 `--profile warp`)과 `gluetun` 전체 격리 VPN(Kill Switch + DNS-over-TLS) 템플릿(`docker-compose.vpn.yml`)을 추가.
  - **GoFile 정책 준수 다운로드 안정화 및 월간 무료 한도 사용량 즉시 표시 (`downloader/resolvers/gofile.py`, `downloader/engine.py`, `downloader/manager.py`)**:
    - GoFile 링크에 단일 연결(`allow_parallel=False`, `max_connections=1`) 및 동시 1개 순차 다운로드(파일 간 2초 쿨다운) 정책을 적용해 `429` 빈도를 완화.
    - `HTTP 429` 응답 시 `Retry-After` 헤더 존중 및 지수 백오프를 적용하고, 월간/일간 무료 다운로드 한도 초과 본문 감지 시 불필요한 재시도 없이 현재 사용량(예: `1009.96GB/1000GB per 30 days`)을 UI에 즉시 안내하도록 개선.

---

## [v0.2.0] - 2026-12-10
- **🐳 NAS / Docker 운용 고도화 및 공식 GHCR 이미지 자동 배포**:
  - **경량 멀티아키텍처 Docker 이미지 및 안전 엔트리포인트 (`Dockerfile`, `requirements-docker.txt`, `docker-entrypoint.sh`, `docker-compose.yml`)**:
    - Docker 전용 의존성(`requirements-docker.txt`)에서 불필요한 `PyQt6`를 제거해 이미지 용량을 대폭 경량화하고 `linux/amd64` + `linux/arm64` 빌드를 지원.
    - `tini`(PID 1 좀비 프로세스 회수 및 `SIGTERM` 정상 전파), `tzdata`(`TZ=Asia/Seoul`), `waitress` 프로덕션 WSGI 서버(16스레드, SSE 장시간 연결 지원)를 적용.
    - 컨테이너 기동 시 `/downloads` 전체에 `chown -R`을 반복 실행해 대용량 NAS 볼륨에서 지연·권한 손상을 일으키던 문제를 제거하고, 최상위 쓰기 권한만 빠르게 점검하도록 개선(`HOME`/`XDG_CACHE_HOME`을 `/config`로 격리).
    - `docker-compose.yml`을 시놀로지 Container Manager(`PUID=1026`, `PGID=100`, `ghcr.io/x220volt/rmtdownloader:latest`, 로그 로테이션 `10m × 3`, `init: true`, `stop_grace_period: 30s`) 기준으로 정비.
  - **역방향 프록시(HTTPS)·Tailscale·NAS 파일시스템 대응 (`app.py`, `config.py`, `downloader/engine.py`, `static/js/app.js`)**:
    - `Werkzeug ProxyFix`(`TRUST_PROXY_COUNT`) 및 `PUBLIC_URL` 환경변수를 지원해 역방향 프록시·Tailscale 환경에서도 스마트폰 단축어·북마클릿 주소와 클라이언트 IP·프로토콜이 정확히 반영되도록 개선.
    - `/api/events` SSE 응답에서 WSGI 금지 헤더(`Connection: keep-alive`)를 제거해 Waitress 및 역방향 프록시 호환성 확보.
    - `sanitize_filename()`·`sanitize_folder_name()`에 UTF-8 바이트 길이 제한(`MAX_FILENAME_BYTES`, 기본 200바이트 / 암호화 공유폴더용 120바이트 대응)을 추가해 긴 한글 파일명 저장 시 Linux `Errno 36` 오류 방지.
    - `STORAGE_SCAN_TTL_SEC`(Docker 기본 120초) 및 `SKIP_FOLDER_SCAN=1`(HDD 절전 보호), `/api/health` 디렉터리 쓰기 권한 진단, `AUTH_USERNAME`/`AUTH_PASSWORD` 초기 부트스트랩, `GDRIVE_REDIRECT_URI` 환경변수 지원 추가.
  - **GitHub Actions 자동 빌드 워크플로우 (`.github/workflows/docker-publish.yml`)**:
    - `main` 푸시 및 `v*` 태그 릴리즈 시 `ghcr.io/x220volt/rmtdownloader` 멀티아키텍처 이미지를 자동 빌드·배포해 NAS에서 `docker compose pull && docker compose up -d`로 간편 업데이트 가능.

---

## [v0.1.91] - 2026-12-09
- **✨ 신규 기능**:
  - **차단된 파일 강제 다운로드(`⚡ 강제 다운로드`) 기능 추가 (`downloader/engine.py`, `downloader/aria2_http_engine.py`, `downloader/transfer_policy.py`, `downloader/manager.py`, `app.py`, `static/js/app.js`, `extension/popup.js`)**:
    - HTML 웹패처(`.html`/`.htm`) 등 콘텐츠 차단 검사(`다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다.` 등)로 실패한 파일을 사용자가 직접 내려받을 수 있도록 `allow_html` 강제 허용 옵션을 `requests` / `aria2c` 양쪽 엔진과 `POST /api/jobs/<id>/retry` (`force: true`) API에 추가.
    - 웹 대시보드 및 크롬 확장프로그램 팝업의 단일 작업 카드, 그룹 헤더, 그룹 내 개별 파일 오류 행에 `⚡ 강제 다운로드` 버튼을 제공해 차단된 항목만 선택·일괄 강제 다운로드할 수 있도록 개선.

---

## [v0.1.90] - 2026-12-08
- **🐛 버그 수정 및 안정화**:
  - **페이지 캡처(`PageCapture`) 및 내장 브라우저 연결 실패 안정화 (`downloader/browser_solver.py`)**:
    - `ChromiumOptions(read_file=False)`와 OS 빈 포트 직접 할당(`_find_free_local_port`), 브라우저 기동 락(`_BROWSER_LAUNCH_LOCK`)을 적용해 동시 실행 시 포트·설정 파일 경합으로 발생하던 브라우저 연결 실패를 방지.
    - 연결 실패 시 임시 프로필을 정리하고 새 포트로 1회 자동 재시도하도록 보강.
    - `PageCapture`에 동시 실행 직렬화(`Semaphore(1)`)와 `--headless=new` 모드를 적용해 다중 다운로드 동시 시작·화면 잠금·원격 데스크톱 환경에서도 안정적으로 캡처하도록 개선.
  - **특정 개인 사이트 UI·매니페스트 노출 비공개 처리 (`downloader/addons/`, `templates/index.html`, `CHANGELOG.md`)**:
    - `HostingAddon.hidden` 플래그를 추가해 특정 개인 사이트 애드온이 UI 지원 플랫폼 목록·`/api/addons` 매니페스트·체인지로그에 노출되지 않도록 숨김 처리(기존 다운로드 기능은 유지).

---

## [v0.1.89] - 2026-12-08
- **🐛 버그 수정**:
  - **AkiraBox 다운로드 `403 Forbidden (Access denied.)` 오류 수정 (`downloader/resolvers/akirabox.py`, `downloader/transfer_policy.py`, `downloader/resolvers/webpage.py`)**:
    - 외부 게시판/포럼에서 넘어온 AkiraBox 작업이 `download.akirabox.com` CDN 요청 시 출처 페이지 주소로 `Referer`가 덮어씌워져 `403 Forbidden`이 발생하던 문제를 수정.
    - `AkiraBoxResolver`가 최상위 `"referer": page_url`을 명시 반환하도록 수정하고, `HttpTransferPolicy.from_job()`과 `WebPageResolver`가 리졸버의 `headers["Referer"]`를 출처 페이지 `referer`보다 우선 보존하도록 보완.

---

## [v0.1.88] - 2026-12-07
- **🐛 버그 수정**:
  - **네이버 블로그 첨부파일 중복 다운로드 수정 (`downloader/url_helper.py`, `downloader/resolvers/webpage.py`)**:
    - 본문 `<a>` 태그와 스크립트 `aPostFiles[N]`에 같은 첨부파일이 서로 다른 가변 서명 해시(`download.blog.naver.com/open/<가변서명>/<고정파일키>/<파일명>`)로 중복 존재할 때 `canonical_url_key()`가 가변 서명 세그먼트를 제외하고 `<고정파일키>/<파일명>` 기준으로 정규화해 중복 다운로드를 차단.
    - 네이버 블로그 `aPostFiles` 파일명 디코딩을 `unquote_plus()`로 변경해 공백이 `+`로 인코딩된 파일명도 정확히 복원.

---

## [v0.1.87] - 2026-12-06
- **🐛 버그 수정**:
  - **기가파일(GigaFile) 표시 파일명 치환 시 원본 파일명 복원 (`downloader/resolvers/gigafile.py`)**:
    - 웹 페이지 및 파일명 조회 API(`get_uploaded_file_name_jx.php`)가 `●ファイル名が置換されました※DLしたファイルは、原題まま表示されます。●` 같은 치환 안내 문구를 반환할 때 무효 표시명으로 필터링하도록 개선.
    - 표시 파일명이 치환·마스킹되거나 조회에 실패한 경우 `download.php` / `dl_zip.php` 응답의 `Content-Disposition`(`filename*=UTF-8''...` 우선) 헤더에서 실제 원본 파일명을 자동 추출하도록 수정.

---

## [v0.1.86] - 2026-12-06
- **✨ 신규 기능**:
  - **YouTube 영상 설명란 다운로드 링크 추출 및 리다이렉트 자동 언래핑 지원 (`downloader/url_helper.py`, `downloader/resolvers/webpage.py`, `extension/popup.js`)**:
    - `youtube.com/watch`, `youtu.be` 등 유튜브 영상 URL 입력 시 `ytInitialPlayerResponse`의 영상 제목(서브폴더명)·설명란(`shortDescription`) 및 `event=video_description` 리다이렉트 링크에서 Google Drive·클라우드·압축파일 다운로드 링크를 자동 추출해 다운로드하도록 지원.
    - `youtube.com/redirect?...&q=...` 리다이렉트 링크를 직접 입력하거나 크롬 확장 프로그램으로 스캔할 때도 실제 대상 URL(`q`)로 자동 전개되도록 개선.

---

## [v0.1.85] - 2026-12-05
- **🐛 버그 수정**:
  - **네이버 블로그 `aPostFiles[N]` 첨부파일 추출 누락 수정 (`downloader/resolvers/webpage.py`)**:
    - 기존 `encodedAttachFileData` 외에 `aPostFiles[N] = JSON.parse('...'.replace(/\\'/g, ''))` 형태로 제공되는 네이버 블로그 첨부파일 메타데이터도 파싱하도록 추가(`encodedAttachFileNameByUTF8` 우선 적용).

---

## [v0.1.84] - 2026-12-05
- **🐛 버그 수정**:
  - **네이버 카페 게시글에 직접 첨부파일과 본문 외부 링크(Google Drive 등)가 함께 있을 때 본문 링크가 누락되던 문제 수정 (`downloader/resolvers/naver_cafe.py`, `downloader/manager.py`)**:
    - 직접 첨부파일이 존재하더라도 게시글 본문(`contentHtml`)을 함께 스캔해 중복을 제외한 외부 클라우드/다운로드 링크를 `extra_jobs`로 같은 그룹·폴더에 자동 등록하도록 개선.
    - 본문 외부 링크 탐색 및 `_enqueue_extra_items()` 단계에서 부모 작업(네이버 카페 등)의 `cookies`/`headers`/`gdrive_temp_copy_id`가 다른 호스트의 후속 작업으로 누수되지 않도록 차단.

---

## [v0.1.83] - 2026-12-05
- **✨ 신규 기능 및 개선**:
  - **Google Drive 공식 API v3 (OAuth 2.0) 연동 및 할당량 초과 시 자동 사본 다운로드 (`downloader/gdrive_api.py`, `downloader/resolvers/gdrive.py`, `downloader/manager.py`, `app.py`, `templates/index.html`, `static/js/app.js`)**:
    - 24시간 공유 할당량이 초과된 Google Drive 파일 감지 시 본인 구글 드라이브에 임시 사본을 자동 생성(`files.copy`)해 공식 API(`files.get?alt=media`)로 다운로드하고, 완료·취소·실패 시 임시 사본을 자동 영구 삭제(`files.delete`)하도록 구현.
    - 설정 > 외부 플랫폼 연동의 Google Drive 카드를 OAuth 2.0 공식 API 연동 UI(`credentials.json` 불러오기, 원클릭 Google 계정 연결, 원격/모바일 접속용 리다이렉트 URL 붙여넣기 폴백, 연결/여유 용량 확인, 연결 해제, 자동 사본 생성·삭제 옵션)로 개편.
    - 비공개/권한 필요 파일은 사본 생성 없이 본인 OAuth 토큰으로 직접 API 다운로드를 시도하며, 기존 쿠키 폴백 경로의 `session.cookies` 주입 및 다운로드 엔진 쿠키 전달 누락 버그도 함께 수정.

---

## [v0.1.82] - 2026-12-05
- **🐛 버그 수정**:
  - **구글 드라이브 쿠키(`SID`/`HSID`/`SSID`) 저장 및 재조회 누락 수정 (`app.py`, `downloader/resolvers/gdrive.py`)**:
    - `GET /api/settings` 및 `POST /api/settings` 응답에 `gdrive_sid`, `gdrive_hsid`, `gdrive_ssid`(및 `gofile_token`)를 포함해 설정 창 재오픈 시 입력값이 비어 보이거나 다른 설정 저장 시 기존 쿠키가 빈 문자열로 덮어씌워지던 문제를 수정.
    - `POST /api/settings`에서 쿠키/토큰 문자열 필드의 앞뒤 공백 제거 및 `None` 방지 정규화 적용.
    - `GoogleDriveResolver`에서 쿠키 값 자체에 `=`(Base64 패딩 등)가 포함된 경우 `SID=`/`HSID=`/`SSID=` 접두어가 누락되지 않도록 판별 로직 보완.

---

## [v0.1.81] - 2026-12-05
- **✨ 기능 개선**:
  - **다중 파일 다운로드 그룹 카드 통합 표시 (`downloader/manager.py`, `static/js/app.js`, `static/css/style.css`, `extension/popup.js`, `extension/popup.css`)**:
    - 한 번의 요청·게시글에서 여러 분할/첨부 파일(`.zip`, `.z01`, `.z02`, `.z03` 등)이 동시에 다운로드될 때 각각 별도의 카드로 나열되지 않고 하나의 접기/펼치기 그룹 카드로 묶어 표시하도록 개선.
    - `DownloadJob.to_dict()`에 `group_id`를 노출하고, `DownloadManager.add_urls()`에서 동일 `source_url`로 일괄 등록된 항목에도 공통 `group_id`를 부여.
    - 웹 대시보드와 크롬 확장 팝업 모두 그룹 합산 진행률·용량·속도·남은 시간·파일 개수 배지 표시, 개별 파일 목록 접기/펼치기 토글, 그룹 전체 일시정지/재개/재시도/취소/삭제 및 개별 파일 액션을 지원.

---

## [v0.1.80] - 2026-12-03
- **🐛 버그 수정**:
  - **원본 페이지 캡처(`PageCapture`)가 바이너리 직링크를 크롬으로 열어 4회 중복 다운로드하던 문제 수정 (`downloader/manager.py`, `downloader/browser_solver.py`)**:
    - `capture_target_url` 우선순위에 `job.source_url`과 `resolved["headers"]["Referer"]`를 추가해 Kone.gg 게시글이나 GitHub 릴리즈 태그 페이지를 정상 캡처하도록 수정(`capture_title`에 `job.source_title` 반영).
    - `is_direct_download_url()`을 추가해 `/releases/download/` 및 `.nsp`, `.zip`, `.7z`, `.xci` 등 직접 파일 다운로드 URL은 브라우저 실행 전 즉시 페이지 캡처를 생략하도록 차단.
    - 캡처·HTML 조회용 브라우저 세션에 CDP `Browser.setDownloadBehavior(behavior="deny")`와 `page.get(..., retry=0)`을 적용해 크롬 기본 다운로드 폴더로의 중복 다운로드 및 4회 자동 재시도를 원천 방지.

---

## [v0.1.79] - 2026-12-01
- **🐛 버그 수정 및 개선**:
  - **크롬 확장 프로그램 원클릭 셀프 업데이트 멈춤 현상 수정 (`extension/popup.js`)**:
    - 원격 PC에서 `⚡ 원클릭 업데이트` 클릭 시 팝업 내부에서 IndexedDB·권한·네트워크 대기로 `"⏳ GitHub 업데이트 중..."` 상태에 고착되던 문제를 해결하고, 즉시 전용 업데이트 탭(`popup.html?standaloneUpdate=1`)을 열도록 수정(로컬 PC는 서버 `/api/extension/update` 고속 경로 우선 시도 후 폴백).
    - IndexedDB(`openUpdaterDb`/`getSavedExtDirHandle`), `queryPermission`, `fetch`+`arrayBuffer`(20초), 파일별 쓰기(15초)에 모두 타임아웃과 `onblocked`/`onabort` 예외 처리를 추가하고, GitHub 다운로드 실패 시 연결된 서버(`/api/extension/download`) 폴백 복구.
    - 기존 파일 덮어쓰기 시 `getFileHandle(name, { create: false })`를 우선 사용하고, 다운로드/파일 쓰기 오류(`AbortError` 포함)가 `"폴더 선택이 취소되었습니다."`로 숨겨지지 않도록 단계별 진행률(`1/4`~`4/4`)과 실제 오류 메시지를 정확히 표시하도록 개선.

---

## [v0.1.78] - 2026-12-01
- **🐛 버그 수정**:
  - **macOS NFD 한글 및 UTF-8 파일명 깨짐 복원·NFC 정규화 (`downloader/engine.py`, `downloader/resolvers/gdrive.py`, `terabox.py`, `tistory.py` 등)**:
    - `fix_mojibake()`가 NFC 한글 선행 바이트(`ê`~`í`)만 검사해 macOS NFD 자소 분리 한글(`0xE1` = `á`)·한자/일본어(`0xE4`~`0xE9`) 등이 깨지던 문제를 해결하고, 모든 UTF-8 멀티바이트 모지바케 복원 및 공백 치환으로 훼손된 `\x85`(NEL) 바이트 복원을 지원.
    - 복원된 파일명과 정상 NFD 한글 파일명 모두 `unicodedata.normalize("NFC", ...)`로 정규화해 Windows에서 자소가 분리되지 않고 정상 파일명으로 저장되도록 개선.
    - `extract_filename_from_headers()`에서 RFC 5987 `filename*=` 우선 파싱 및 `\x85`/`\xa0` 바이트 잘림 방지 처리를 적용하고, Google Drive·TeraBox·Tistory 등 주요 리졸버의 `Content-Disposition` 파싱을 공통 함수로 통일.

---

## [v0.1.77] - 2026-12-01
- **🐛 버그 수정 및 개선**:
  - **크롬 확장 프로그램 서버 무관 GitHub 직접 셀프 업데이트 전면 개편 (`extension/popup.js`, `extension/popup.html`, `extension/popup.css`)**:
    - 서버 `/api/extension/update` 의존성을 완전히 제거하고, 모든 PC(로컬·원격·오프라인 서버)에서 브라우저가 직접 GitHub 최신 릴리즈 ZIP을 다운로드·압축 해제하여 해당 PC의 확장 폴더에 덮어쓰도록 개편.
    - 클릭 제스처(User Activation) 만료로 폴더 선택 창이 열리지 않던 문제를 해결하기 위해 저장된 폴더 핸들을 사전 로드하고 클릭 직후 첫 `await` 이전에 `requestPermission()` / `showDirectoryPicker()`를 동기 호출하도록 수정.
    - 크롬 메모리 캐시(`chrome.runtime.getURL("manifest.json")`) 대신 실제 디스크 핸들에서 기록된 `manifest.json` 버전을 직접 검증한 뒤 `chrome.runtime.reload()`를 실행하도록 수정.
    - 전용 업데이트 브라우저 탭(`chrome.tabs.create`) 및 모달 내 실시간 단계별 진행·오류 상태 표시 UI 추가.

---

## [v0.1.76] - 2026-12-01
- **🐛 버그 수정**:
  - **Google Drive 구형 공유 링크 `resourcekey` 파라미터 유지 지원 (`downloader/resolvers/gdrive.py`)**:
    - `0B...` 등 구형 Google Drive 공유 파일·폴더 URL에 포함된 `resourcekey` 파라미터를 추출해 `view`, `download`, 대용량 확인 폼, 폴더 요청 모두에 유지·전달하도록 수정하여 접근 거부(로그인 페이지 리다이렉트) 오류를 해결.

---

## [v0.1.75] - 2026-12-01
- **🐛 버그 수정 및 개선**:
  - **도메인·원격 브라우저 크롬 확장 GitHub 직접 업데이트 개선 (`extension/popup.js`)**:
    - `localhost`/`127.0.0.1` 직접 접속이 아닌 도메인·역방향 프록시·원격 IP 환경에서는 서버 `/api/extension/update`를 거치지 않고 브라우저가 **GitHub 릴리즈 ZIP을 직접 다운로드**해 해당 PC의 확장 폴더를 갱신하도록 변경 (GitHub 접속 실패 시 서버 `/api/extension/download` 자동 폴백).
    - `applyExtensionUpdate()`에 `try / finally` 복구 처리를 추가해 `⏳ 업데이트 중...` 버튼 고착을 원천 방지하고, 독립 업데이트 창 모달 즉시 표시 및 업데이트 확인 캐시를 `20분 → 3분`으로 단축.

---

## [v0.1.74] - 2026-12-01
- **🐛 버그 수정 및 개선**:
  - **전 호스트·플랫폼 자동 서브폴더 생성 일관화 (`downloader/manager.py`)**:
    - `Pixeldrain`, `1Fichier`, `MegaUp`, `VikingFile`, `Transfer.it`, `TeraBox`, `Direct` 및 `Google Drive`/`GoFile`/`MEGA`/`GigaFile` 단일 파일 등 리졸버가 `subfolder`·`article_title`을 반환하지 않는 경우에도 `auto_subfolder` 기본 규칙(`package_or_title`)이 정상 동작하도록 4단계 폴백(`subfolder` → `article_title` → `source_title` → 파일명 기반 스템)을 추가.
    - `.part01.rar`, `.7z.001`, `.zip.001`, `.tar.gz`, `.r00`, `.z01` 등 분할 압축 접미사를 자동 제거하여 동일 분할 파일들이 하나의 폴더로 모이도록 처리 (`Torrent` 이중 폴더 및 임시 파일명 자동 제외).

---

## [v0.1.73] - 2026-12-01
- **🐛 버그 수정 및 개선**:
  - **원격 PC 크롬 확장 프로그램 독립 업데이트 수정 (`app.py`, `extension/popup.js`)**:
    - `/api/extension/update`에서 클라이언트 IP를 판별하여 로컬(`127.0.0.1`/`::1`) 요청일 때만 서버 PC의 확장 폴더를 갱신하고, 원격 PC 요청일 때는 서버 폴더를 건드리지 않고 원격 클라이언트 전달용 파일 맵(`is_local_client: false`, `files`)만 반환하도록 수정.
    - 확장 프로그램 업데이트 API 타임아웃을 `2.5초 → 25초`로 늘리고, 독립 업데이트 창(`standaloneUpdate=1`) 전환 시 서버에서 받아둔 패키지 데이터를 `chrome.storage.local`로 안전하게 전달해 각 원격 PC가 자기 확장 폴더를 즉시 덮어쓰고 재로드하도록 개선.

---

## [v0.1.72] - 2026-11-30
- **✨ 주요 기능 및 버그 수정**:
  - **GoFile 다중 파일 공유 폴더 다운로드 지원 (`downloader/resolvers/gofile.py`)**:
    - `gofile.io/d/{id}` 공유 링크에 복수의 파일이나 하위 폴더가 포함된 경우 모든 파일을 재귀 탐색하여 `files` 큐로 수집.
    - 폴더명 또는 파일명들의 공통 접두사를 산출하여 통합 서브폴더를 자동 생성하고 동일 폴더 내에 순차적으로 다운로드되도록 개선.
  - **Google Drive 인증 쿠키 분할 입력 지원 (`templates/index.html`, `static/js/app.js`, `downloader/resolvers/gdrive.py`, `config.py`)**:
    - 브라우저 확장 프로그램 등에서 쉽게 추출할 수 있도록 Google 계정 쿠키(`SID`, `HSID`, `SSID`)를 개별 필드로 입력할 수 있는 UI 제공.
    - 단일 전체 쿠키 문자열 또는 개별 필드 입력 모두 지원하며, 다운로드 시 안전하게 결합하여 인증 요청 수행.

---

## [v0.1.71] - 2026-11-27
- **✨ 주요 기능 및 버그 수정**:
  - **AkiraBox 파일 호스팅 다운로드 지원 및 파일명 정밀 추출 (`downloader/resolvers/akirabox.py`, `downloader/addons/services/akirabox.py`)**:
    - `akirabox.to`, `akirabox.com`, `akirabox.net` URL 패턴 및 CDN 직링크 파싱 지원.
    - DrissionPage 스텔스 브라우저 세션을 통해 Cloudflare Turnstile을 자동 통과하여 고속 직링크 및 세션 쿠키 추출.
    - Next.js 내부 컴포넌트(`Next.MetadataOutlet`) 오인식을 방지하고 `og:title`, `twitter:title`, `<h1>`, Next.js 파일 객체에서 파일명, 크기, SHA-256을 정밀 추출하도록 개선.
    - 직링크 경로의 `+` 공백 복원(`unquote_plus`), 게스트 해시 접두사 및 중복 확장자(`.zip.zip` → `.zip`) 자동 정리.
  - **Google Drive 할당량 초과 감지 및 안내 개선 (`downloader/resolvers/gdrive.py`, `downloader/engine.py`, `downloader/aria2_http_engine.py`)**:
    - 구글 드라이브 일일 다운로드 할당량 초과 오류를 정확히 식별하고 '내 드라이브에 사본 만들기' 가이드 메시지 안내.
    - 구글 드라이브 계정 쿠키 설정 UI 및 인증 다운로드 연동 지원.
  - **aria2c 엔진 한글 파일명 덮어쓰기 방어 (`downloader/aria2_http_engine.py`)**:
    - 서버 응답 헤더의 ASCII 대체 파일명(`filename="[_] ___ __.zip"`)으로 인해 aria2 완료 시 유효한 한글 파일명이 훼손되지 않도록 보호.
  - **Chrome 확장 프로그램 AkiraBox 지원 (`extension/`)**:
    - AkiraBox 도메인 인식 및 [현재 탭 전송] 시 실제 파일명과 직링크 동시 전송 지원, 태그 뱃지 스타일 추가.

---

## [v0.1.70] - 2026-11-26
- **✨ 주요 기능 및 버그 수정**:
  - **MEGA 공유 폴더 및 다중 파일 실시간 복호화 다운로드 지원 (`downloader/resolvers/mega.py`, `downloader/addons/services/mega.py`)**:
    - MEGA 공유 폴더 링크(`/folder/{folder_id}#{folder_key}`, `/#F!{folder_id}!{folder_key}`) 파싱 및 리졸브 지원.
    - 폴더 마스터 키(AES-128-ECB)를 통해 노드 트리 및 파일 속성을 복호화하고, 최상위 폴더명을 서브폴더로 자동 지정.
    - 폴더 내 복수 파일들을 `extra_jobs`로 자동 큐잉하여 동일 서브폴더에 순차 다운로드되도록 연계.
    - 후속 작업 처리 시 폴더 전체 재조회 없이 지정 노드 직링크를 즉시 발급하는 고속 경로(Fast-path) 적용.
    - 일시중지/재개 및 서버 재시작 시 `mega_folder_id`를 보존하여 다운로드 작업이 정상 복원되도록 개선.
  - **패치 아카이브·프로젝트 페이지 다운로드 링크 자동 추출 지원 (`downloader/resolvers/`, `downloader/addons/`)**:
    - 외부 프로젝트 페이지 및 연결된 GitHub 릴리즈·직접 다운로드 링크 자동 추출 및 서브폴더 다운로드 지원 보강.
  - **Vikingfile 도메인 및 다운로드 연동 보강 (`downloader/resolvers/vikingfile.py`, `downloader/addons/services/vikingfile.py`)**:
    - 최신 도메인(`vik1ngf1le.online`) 지원 및 파일 다운로드 분석 안정화.

---

## [v0.1.69] - 2026-11-21
- **✨ 주요 기능 및 버그 수정**:
  - **네이버 카페 모바일 웹/앱 공유 링크 지원 및 파싱 강화 (`downloader/resolvers/naver_cafe.py`, `downloader/addons/services/naver_cafe.py`)**:
    - 모바일 웹/앱 '공유하기' 링크(`/ca-fe/web/cafes/{cafe_name}/articles/{article_id}`) 및 `/{cafe_name}/articles/{article_id}` 형식을 정식 지원하도록 개선했습니다.
    - 공유 URL의 `art` JWT 토큰에서 `cafeId`(고유 숫자 club_id)와 `articleId`를 자동 추출하여 별도 네트워크 오버헤드 없이 신속하게 API 조회가 이루어지도록 최적화했습니다.
    - `iframe_url`, `iframe_url_utf8`이 포함된 PC 프레임 링크 파싱 및 게시글 제목의 HTML 엔티티, 한글 모지바케 방어 정제 로직을 보강했습니다.
  - **MediaFire 및 웹페이지 한글 파일명/스크린샷 캡처 깨짐(모지바케) 자동 복원 (`downloader/engine.py`, `downloader/resolvers/mediafire.py`, `downloader/resolvers/webpage.py`, `downloader/browser_solver.py`, `downloader/manager.py`)**:
    - MediaFire 등 일부 CDN 서버가 `Content-Disposition` 헤더에 Latin-1(ISO-8859-1)로 응답하여 발생하는 UTF-8 한글 깨짐을 `fix_mojibake()`로 원본 한글로 자동 복원합니다.
    - `WebPageResolver`에서 외부 클라우드 링크를 거치더라도 원본 블로그/커뮤니티 게시글 제목을 최우선으로 `article_title`과 `subfolder`에 유지하고, `source_page_url`을 고정하도록 수정했습니다.
    - 전체 페이지 스크린샷 캡처 및 바로가기 파일 생성 시 한글 타이틀이 깨지지 않도록 복원 처리를 추가했습니다.
  - **x-share.net 다중 파일 묶음(/b/) 다운로드 지원 및 번들 처리 개선 (`downloader/resolvers/xshare.py`)**:
    - x-share.net 폴더 및 묶음 링크 처리 시 내부 파일 목록을 안정적으로 순회 분석하여 일괄 큐잉되도록 개선했습니다.
  - **웹페이지 내 클라우드 다운로드 링크 자동 탐색 및 라우팅 강화 (`downloader/resolvers/webpage.py`, `downloader/resolvers/gdrive.py`)**:
    - 커뮤니티 게시글 본문 내 첨부파일 및 구글 드라이브 링크 추출과 다운로드 연동을 안정화했습니다.

---

## [v0.1.68] - 2026-11-19
- **✨ 주요 기능 및 버그 수정**:
  - **GitHub Pages 및 일반 웹페이지 프로젝트 URL의 실제 릴리즈 파일 자동 추출 지원 (`downloader/resolvers/webpage.py`)**:
    - `github.io`, `gitlab.io`, `notion.site`, `gitbook.io`, `wordpress.com`, `wixsite.com`을 커뮤니티 호스트에 추가하고, `/projects/`, `/patches/`, `/releases/` 등의 경로 및 확장자가 없는 웹페이지 URL을 `WebPageResolver`가 자동 감지하도록 개선했습니다.
    - 웹페이지 본문에 연결된 GitHub 릴리즈 에셋(`.xdelta`, `.zip`, `.txt` 등)을 파싱하여 실제 배포 파일들을 추출하고 서브폴더로 일괄 다운로드하도록 지원했습니다.
  - **aria2c 엔진의 HTML 웹페이지 수신 방어 및 자동 폴백 연동 (`downloader/aria2_http_engine.py`, `downloader/manager.py`)**:
    - `aria2_http_enabled` 활성화 환경에서 다운로드 완료된 결과물이 HTML 웹페이지(`.html`, `.htm` 또는 `<!doctype html`, `<html` 헤더)인 경우 파일을 삭제하고 실패 처리하도록 방어 검증을 추가했습니다.
    - 다운로드 관리자(`manager.py`)에서 aria2 엔진이 HTML 웹페이지를 감지했을 때 불필요한 표준 엔진 재시도를 건너뛰고 즉시 `_try_webpage_fallback`으로 넘어가 웹페이지 내 실제 배포 링크를 자동 탐색하여 재큐잉하도록 개선했습니다.

---

## [v0.1.67] - 2026-11-19
- **✨ 주요 기능 및 버그 수정**:
  - **네이버 MYBOX 공유 폴더 및 다중 파일 다운로드 지원 (`downloader/resolvers/naver_mybox.py`, `downloader/resolvers/direct.py`, `downloader/engine.py`, `downloader/manager.py`)**:
    - 네이버 MYBOX 공유 폴더(`resourceType == "folder"`, `mybox.naver.com/share/list?shareKey=...`) 링크 감지 시 `folder/list` API를 재귀적으로 호출하여 폴더 내 하위 파일 전체를 자동 수집하고 폴더명 서브폴더로 묶음 다운로드하도록 지원했습니다.
    - 다운로드 API(`download.api`) 호출 시 필수적인 `NDV_SHARE` 세션 쿠키 및 파일별 `authToken`을 큐 작업과 다운로드 요청에 보존하여 `1206 Auth Fail` 다운로드 실패를 해결했습니다.
    - `DirectResolver`가 큐 작업의 `cookies`, `headers`, `referer` 옵션을 유지하도록 개선했습니다.
    - 다운로드 엔진에서 바이너리 파일 다운로드 시 수신되는 서버 `application/json` 오류 응답을 감지하여 비정상 파일이 생성되지 않도록 차단했습니다.
  - **동일 다운로드 내 중복 링크/파일 자동 제외 (`downloader/manager.py`, `downloader/resolvers/webpage.py`, `downloader/url_helper.py`)**:
    - 한 건의 다운로드 요청(단일 게시글/패키지)에서 파생된 하위 작업 전체에 `group_id`를 부여하고, 동일 그룹 내에서 이미 대기, 다운로드 중이거나 완료된 링크 및 대상 폴더 내 동일 파일명이 감지되면 큐 등록을 건너뛰거나 다운로드를 스킵하도록 구현했습니다.
    - `WebPageResolver`에서 본문에 GitHub 릴리스 태그 페이지와 해당 태그에 속한 개별 다운로드 에셋 링크가 공존할 경우 릴리스 태그 페이지를 우선 유지하여 중복 큐잉을 원천 방지했습니다.

---

## [v0.1.66] - 2026-11-17
- **✨ 주요 기능 및 버그 수정**:
  - **네이버 카페 회원 전용 첨부파일 다운로드 및 브라우저 세션 직접 추출 지원 (`downloader/resolvers/naver_cafe.py`, `config.py`, `extension/popup.js`, `templates/index.html`, `static/js/app.js`)**:
    - 네이버 카페 회원 전용 첨부파일(`downapi.cafe.naver.com`) 다운로드를 위해 `naver_cafe_cookie` 설정을 지원하고, 미인증 시 친절한 가이드를 제공합니다.
    - 크롬 확장 프로그램 팝업에서 네이버 카페 게시글 탭인 경우 브라우저 탭 세션을 활용해 `apis.naver.com` 및 본문 내 첨부파일 링크를 직접 스캔·추출하여 원클릭으로 일괄 전송할 수 있도록 개선했습니다.
  - **블로그스팟(Blogspot) 및 일반 웹페이지 HTML 다운로드 오류 방지 및 실제 파일 링크 자동 폴백 (`downloader/engine.py`, `downloader/resolvers/webpage.py`, `extension/popup.js`)**:
    - `.html` URL이나 `text/html` 응답 수신 시 단순 파일로 오인 다운로드하지 않고, 즉시 `WebPageResolver`로 폴백하여 페이지 내 실제 구글 드라이브나 첨부파일 다운로드 링크를 추출하도록 개선했습니다.
  - **RetroDB 도착 안내 토스트 반복 표시 해결 (`extension/content.js`)**:
    - RetroDB 링크 클릭 후 대상 페이지에 표시되는 도착 토스트에서 `다운로드`, `닫기(×)`, `닫기 버튼`을 누르거나 15초 자동 소멸 시 저장소의 `pendingRetroDbContext`를 즉시 삭제하여, 이후 다른 창이나 탭을 열 때 토스트가 계속해서 뜨는 문제를 해결했습니다.
  - **폴더 이름 자동 지정 1회성(One-shot) 적용 (`extension/popup.js`, `extension/background.js`)**:
    - 팝업 입력창에 자동 채워진 폴더명을 1회성으로 즉시 소비하고, 전송 완료(현재 탭, 직접 링크, 스캔 링크) 시 입력창을 초기화하여 이후 다운로드에 이전 폴더명이 지속적으로 잘못 적용되던 문제를 해결했습니다.

---

## [v0.1.65] - 2026-11-16
- **🐛 버그 수정**:
  - **원격 데스크톱(RDP) 및 미설정 상태에서 크롬 확장 팝업 프리징/입력 멈춤 해결 (`extension/offscreen.js`, `extension/background.js`, `extension/content.js`, `extension/popup.js`)**:
    - 팝업과 동일한 확장 렌더러 프로세스를 공유하던 `offscreen.js`의 800ms 주기 `area.focus()` + `document.execCommand("paste")` 클립보드 폴링을 제거하고, `background.js` 기동 시 기존 `offscreen.html` 문서를 닫도록 수정해 RDP(`rdpclip.exe`) 환경에서도 팝업 입력창 프리징·포커스 탈취가 발생하지 않도록 했습니다.
    - `popup.js`의 `navigator.clipboard.readText()` 직접 호출 대신 `content.js`의 `copy` 이벤트 시 `chrome.storage.local`(`lastCopiedClipboardText`)에 캐시한 복사 링크를 안전하게 읽어오도록 전환했습니다.
    - 비밀번호 미입력 초기 상태에서는 `#settingsModal`을 즉시 열어 바로 서버 주소·아이디·비밀번호를 입력할 수 있게 했으며, `checkConnection()` 기본 로컬 URL 타임아웃을 `800ms`(원격 `1500ms`)로 단축해 연결 확인 중 입력이 덮어씌워지거나 멈추지 않도록 개선했습니다.

---

## [v0.1.64] - 2026-11-16
- **🐛 버그 수정 및 개선**:
  - **원격/다중 경로 크롬 확장 프로그램 원클릭 업데이트 개선 (`app.py`, `extension/popup.html`, `extension/popup.css`, `extension/popup.js`)**:
    - 브라우저 프로필(`_find_all_extension_dirs_in_browser_preferences`)의 실제 로드 경로를 `config.json`의 구 경로보다 우선 탐색해 다중 유효 폴더(`_get_all_target_extension_dirs`)를 함께 동기화하고, `/api/extension/update` 응답에 파일 Base64 맵(`files`, `_extract_extension_files_map`)을 포함하도록 개선했습니다.
    - 확장에서 `getDiskManifestVersion()`으로 디스크 `manifest.json` 버전 변경 여부를 직접 검증하고, 원격 서버이거나 경로 불일치로 로컬 디스크가 갱신되지 않은 경우 File System Access API(`showDirectoryPicker`) + `DecompressionStream("deflate-raw")` 기반 독립 업데이트 모달(`popup.html?standaloneUpdate=1`)로 내 PC 확장 폴더를 직접 덮어쓴 뒤 재로드하도록 구현했습니다.
  - **잘못된 서버 IP 및 아이디·비밀번호 미입력 상태에서의 확장 무반응 문제 수정 (`extension/popup.js`, `extension/background.js`)**:
    - `fetchWithTimeout()` 및 클립보드 읽기 `400ms` 제한을 적용해 접속 불가 서버에서 버튼과 팝업이 ~21초간 멈추는 현상을 제거했습니다.
    - 미연결/미인증 상태에서는 원클릭 업데이트가 응답 없는 서버 호출을 건너뛰고 즉시 클라이언트 업데이트로 전환되며, 전송·새로고침 실패 및 백그라운드 `401`/접속 실패 시 설정 모달 및 `openSettingsPopupWindow()`로 바로 안내합니다.

---

## [v0.1.63] - 2026-11-16
- **✨ 주요 기능 추가**:
  - **GitHub 다운로드 지원 (`GitHubResolver`, `GitHubAddon`)**:
    - GitHub 릴리즈 페이지(`/releases/latest`, `/releases/tag/<tag>`, `/releases`, `/releases/expanded_assets/<tag>`), 직접 에셋(`/releases/download/...`), 아카이브(`zipball`, `tarball`, `codeload`), `/blob/`·`/raw/`·`gist` URL을 해석하고 다운로드할 수 있도록 지원합니다.
    - 저장소 루트 URL(`https://github.com/<owner>/<repo>`) 및 `README` 링크 입력 시 최신 릴리즈 에셋을 우선 조회하고(`archive/HEAD.zip` 폴백 포함), `canonical_url_key()` 통합으로 중복 수집을 방지하며, 웹 UI 및 크롬 확장 프로그램과 연동했습니다.
  - **다운로드 URL 바로가기(`.url`) 저장 옵션 (`save_source_url_link`, `save_url_shortcut_file`)**:
    - 설정 UI(`#settingSaveSourceUrlLink`) 및 API(`/api/settings`, `/api/jobs`, `/add`)에 원본 페이지 또는 다운로드 URL 링크 파일(`[다운로드링크] {제목}.url`)을 다운로드 폴더에 함께 보관하는 옵션을 추가했습니다.
  - **RetroDB (`retrodb.info/krpatch`) `[바로가기]` 폴더명 자동 추출 연동**:
    - 크롬 확장에서 RetroDB 목록 및 상세 페이지의 `[바로가기]` 클릭을 감지해 `[기종] 제목 v버전 (제작자)` 형식의 하위 폴더명을 자동 생성(`pendingRetroDbContext`)하고, 이동한 대상 페이지의 원클릭 토스트·백그라운드 폴백·팝업 자동 입력과 연동했습니다.

---

## [v0.1.62] - 2026-11-15

### 🐛 Bug Fixes
- **티스토리(`<figure class="fileblock">`) 및 Kakao CDN(`/dna/`) 첨부파일 파일명 오염 수정**:
  - `TistoryResolver` (`downloader/resolvers/tistory.py`)가 `blog.kakaocdn.net/dna/` 링크 및 `<figure class="fileblock">` 블록을 정상 인식하도록 패턴(`_ATTACH_URL_PATTERN`, `can_handle()`, `is_direct_attachment_url()`)과 부모 블록 탐색을 확장하고, `.size` 요소(`11.86MB` 등) 및 말미 파일 크기 문자열이 분할 압축 파일명(`.7z.001`~`.7z.065`)에 붙지 않도록 `_text_excluding_size` / `_strip_trailing_filesize`를 도입했습니다.
  - `/dna/` 첨부파일 URL에서 `HEAD` 요청이 `404`를 반환하는 경우 `GET (stream=True)` 폴백으로 `Content-Disposition` 및 `Content-Length`를 조회하도록 개선했습니다.
  - 일반 웹페이지 리졸버(`downloader/resolvers/webpage.py`) 및 Chrome 확장 프로그램 페이지 링크 스캐너(`extension/popup.js`)에서도 `.filename .name` / `span.name` 우선 추출 및 `.size` 텍스트·말미 크기 표기 제거를 적용하고 회귀 테스트(`tests/test_tistory_gdrive.py`)를 추가했습니다.

---

## [v0.1.61] - 2026-11-14

### 📋 크롬 확장 프로그램 오프스크린 클립보드 감시 및 알림 토스트 보완
* **오프스크린 클립보드 감시 도입 (`extension/manifest.json`, `extension/offscreen.html`, `extension/offscreen.js`)**:
  * `"offscreen"` 권한 및 백그라운드 오프스크린 모니터(`POLL_INTERVAL_MS = 800`ms)를 추가하여 우클릭 **링크 주소 복사**, 웹사이트 **복사 버튼(`navigator.clipboard.writeText`)**, 브라우저 주소창 복사 등 웹페이지 `copy` 이벤트가 발생하지 않는 복사 동작도 자동 감지하도록 개선.
* **백그라운드 기존 탭 자동 주입 및 시스템 알림 폴백 (`extension/background.js`)**:
  * `ensureOffscreenDocument()` 및 `injectContentScriptToExistingTabs()`를 통해 확장 설치·업데이트·브라우저 시작 시 이미 열려 있던 HTTP/HTTPS 탭에도 새로고침(`F5`) 없이 `content.js`를 자동 주입.
  * 토스트를 띄울 수 없는 특수 탭(`chrome://`, 새 탭 등)에서는 `[📥 원격 다운로드]` / `[닫기]` 버튼이 포함된 Chrome 시스템 알림(`showClipboardPromptNotification`)으로 폴백 지원.
* **콘텐츠 스크립트 링크 추출 및 재주입 안전성 강화 (`extension/content.js`)**:
  * `copy`, `click`, `contextmenu` 이벤트 직후 백그라운드 클립보드 즉시 검사(`checkClipboardNow`)를 호출하고, 선택 영역 내 `<a href="...">` 링크 추출 및 Tistory 패턴 동기화 적용.
  * `window.__rdClipboardMonitorCleanup()`으로 재주입 시 기존 리스너·타이머를 안전하게 정리하도록 개선.

---

## [v0.1.60] - 2026-11-14

### 📦 GigaFile 묶음 파일(まとめ) 지원 및 크롬 확장 프로그램 클립보드 자동 감지
* **GigaFile(`gigafile.nu` / `xgf.nu`) 다중 파일 묶음 다운로드 지원 (`downloader/resolvers/gigafile.py`)**:
  * 여러 파일이 묶음(`matomete` / `var files = [...]`)으로 업로드된 페이지에서 개별 파일 목록(`file` ID·크기·파일명)을 파싱하고, 각 하위 파일을 `download.php?file=<id>` 기반 개별 큐(`extra_items`)로 자동 등록하도록 개선.
  * 단일 자식 파일의 직접 다운로드 URL 재해석 및 `dl_zip.php`(`is_zip=1`) 일괄 ZIP 폴백 경로 추가.
* **크롬 확장 프로그램 클립보드 자동 감지·안내 토스트·자동 입력 (`extension/content.js`, `extension/background.js`, `extension/popup.js`, `extension/popup.html`, `extension/popup.css`, `extension/manifest.json`)**:
  * 웹페이지에서 다운로드 가능 링크·Base64 코드·비밀번호를 복사(`copy`)하면 우측 하단에 Shadow DOM 플로팅 토스트(`📥 원격 다운로드` / `닫기`)를 띄워 즉시 원격 다운로드를 요청할 수 있는 기능 추가.
  * 확장 프로그램 팝업을 열 때 클립보드(`clipboardRead`)의 다운로드 가능 주소 및 비밀번호를 자동 분석하여 입력창(`#manualUrlInput` / `#manualPasswordInput`)에 자동 채우기(`tryAutoFillFromClipboard`) 및 `lastSentClipboardText` 중복 입력 방지 적용.
  * 설정 모달에 두 기능(`#clipboardAutoFillCheck`, `#clipboardCopyPromptCheck`)의 ON/OFF 토글 체크박스 추가.

---

## [v0.1.59] - 2026-11-14

### 🛠 전체 코드베이스 리팩토링, 정적 타입 안정성 강화 및 지원 플랫폼 UI 동기화
* **다운로드 매니저(`DownloadManager._worker_loop`) 모듈화 및 클로저 캡처 버그 수정 (`downloader/manager.py`)**:
  * 약 600줄의 워커 루프를 역할별 헬퍼 메서드(`_make_progress_callback`, `_make_status_callback`, `_apply_subfolder_and_capture`, `_enqueue_extra_items`, `_build_download_task`, `_try_webpage_fallback`, `_schedule_job_retry`, `_finalize_job_result`, `_sync_job_progress_from_part`)로 분리하고 루프 변수 클로저 캡처 이슈(`B023`) 전량 해결.
* **중복 로직 제거 및 리소스 누수 방지 (`app.py`, `downloader/kone_watcher.py`, `downloader/resolvers/webpage.py`, `downloader/resolvers/torrent.py`)**:
  * Kone.gg SSR 바이너리 추출 로직을 `extract_kone_ssr_strings_from_soup()` 헬퍼로 통합.
  * `quick_add()` 중복 후보 파싱 제거, `NamedTemporaryFile` 컨텍스트 매니저 적용 및 단일 인스턴스 락 예외 처리 시 파일 핸들 누수 방지.
* **정적 타입 검사(Pyright / Pyrefly) 오류 전량 해결 (`downloader/transfer_policy.py`, `downloader/engine.py`, `downloader/torrent_engine.py`, `downloader/resolvers/*`)**:
  * `HttpTransferPolicy.standard_kwargs` 타입 명시, bencode 리스트/딕셔너리 디코더 분기 분리, 쿠키/헤더 `None` 안전성 강화로 Pyright/Pyrefly 진단 `0 errors` 달성.
* **지원 플랫폼 안내 UI·확장 프로그램·문서 동기화 (`templates/index.html`, `static/css/style.css`, `static/js/app.js`, `extension/popup.js`, `extension/popup.css`, `README.md`)**:
  * 설정 ➔ 지원 플랫폼 안내 탭, 확장 프로그램 스캐너/태그, `README.md`에 `Vimm's Lair`, `Pixeldrain`, `MediaFire`, `FileKeeper`, `DataNodes`, `Buzzheavier` 배지 및 매핑 추가.

---

## [v0.1.58] - 2026-11-11

### 🩹 HTML 첨부파일 다운로드 허용 및 Kone.gg 직접 링크 해석 안정화
* **명시적 `.html`/`.htm` 첨부파일 다운로드 지원 (`downloader/engine.py`)**:
  * GigaFile, Google Drive 등 동적 다운로드 엔드포인트(`/download.php` 등)에서 `Content-Disposition: attachment` 파일명 또는 리졸버가 확정한 `.html`/`.htm` 파일이 `<!doctype html>`로 시작할 때 웹페이지/Cloudflare 오류로 오탐 차단하던 문제 수정.
  * Cloudflare 챌린지 페이지 및 `attachment` 없는 `text/html` 오류 페이지는 기존과 동일하게 안전 차단 유지.
* **Kone.gg 직접 링크 해석 폴백 강화 (`downloader/resolvers/webpage.py`)**:
  * Googlebot 요청 시 빈 SPA 셸 또는 429/403 응답이 반환되면 일반 Chrome User-Agent 재시도 및 `#post-article` 대기 스텔스 브라우저 폴백으로 자동 전환.
* **다중 링크(`extra_jobs`) 출처 메타데이터 유지 (`downloader/manager.py`)**:
  * 웹페이지 리졸버로 게시글 내 여러 파일을 등록할 때 원글 제목(`source_title`) 및 출처 URL(`source_url`)이 모든 후속 작업에 함께 전파되도록 개선.

---

## [v0.1.57] - 2026-11-10

### 🛡️ GoFile 무설정 완전 자동 우회 (Auto-Proxy Fallback) 및 토큰 영구 저장 안정화
* **무설정 실시간 자동 프록시 우회 (`downloader/resolvers/gofile.py`)**:
  * 공인 IP 차단(TCP SYN Timeout) 또는 요청 속도 한도 초과(`HTTP 429 error-rateLimit`) 발생 시, 1~2초 내에 글로벌 무료 엘리트 프록시를 실시간 병렬 탐색하여 무인 자동 우회.
  * API 메타데이터 분석만 경량 프록시로 우회하고, 실제 대용량 파일 다운로드는 GoFile 고속 CDN 스토리지 서버를 통해 회선 최고 속도로 직접 다운로드.
* **게스트 토큰 디스크 영구 저장 (`gofile_session.json`)**:
  * 게스트 계정 토큰을 디스크에 24시간 동안 보존하여 재시작이나 동시 요청 시 API 과호출로 인한 429 Rate Limit 원천 방지.
* **토큰 만료 감지 및 셀프 힐링 (Self-Healing Auto-Retry)**:
  * 장시간 가동 중 `error-wrongToken`, `error-token`, `error-accountId` 또는 401 반환 시 만료된 토큰을 자동 파기하고 즉시 새 토큰으로 재발급받아 자동 재시도.
* **웹 토큰 Secret 불일치/타임아웃 자동 복구**:
  * `error-notPremium` 발생 시 Secret 강제 갱신 후 재시도하며, 메인 웹페이지 연결 지연 시 안전한 백업 Secret(`DEFAULT_WT_SECRET`)으로 자동 폴백.
* **설정 프록시(`gofile_proxy`) 실연동 및 429 친화적 안내**:
  * 수동 설정된 프록시 옵션 실연동 및 작업 실패 상태의 실시간 `jobs.json` 동기화 보장.

---

## [v0.1.49] - 2026-11-07

### 🩹 Linux/NAS 도커 환경 GoFile 토큰 추출 3단계 안전 폴백 탑재 (`downloader/resolvers/gofile.py`)
* **`libEGL.so.1` 누락 및 PyQt6 미지원 환경 자동 극복**:
  * Linux/Docker 환경에서 `libEGL.so.1` 등 그래픽 런타임 공유 라이브러리가 없는 경우 `QJSEngine` 초기화 시 크래시되던 문제 해결.
  * **3단계 다중 폴백 엔진 구축**:
    1. Tier 1: `PyQt6 QJSEngine` (Windows 및 풀 데스크톱 환경)
    2. Tier 2: `Node.js` CLI (경량 서버/컨테이너 환경)
    3. Tier 3: `DrissionPage` / Chromium 무음 세션 (`about:blank` 가상 컨텍스트에서 JS 안전 평가)
  * 브라우저/Node 환경별 다양한 User-Agent 및 Language 문자열과 무관하게 `WT_PROBE_TOKEN` 기반으로 secret을 유연하게 추출하도록 파싱 로직 개선.

---

## [v0.1.48] - 2026-11-07

### 🔑 공유 링크 비밀번호 다중 자동 시도 (Auto Passwords) 및 클라우드 설정 UI 개편
* **사전 등록 암호 다중 순차 자동 대입 (`config.py`, `downloader/url_helper.py`)**:
  * 모바일 단축어(iOS Shortcut / Android 공유) 등으로 공유 시 비밀번호를 수동 입력하기 어려운 환경을 위해, 설정에 여러 암호를 사전 등록(`auto_passwords`)해 두면 링크 해석 시 자동으로 순차 대입.
  * 지원 리졸버: `TeraBox`, `GoFile`, `GigaFile`, `Transfer.it`, `FileKeeper`.
  * 암호 해석 우선순위 체계화: 링크 텍스트 암호(?pwd=...) ➔ 수동 옵션 암호 ➔ 사전 등록 자동 시도 암호 순 적용.
* **설정 UI 분리 및 직관화 (`templates/index.html`, `static/js/app.js`)**:
  * 기존 `☁️ 클라우드 계정` 탭 명칭을 `☁️ 클라우드 & 공유 암호`로 변경.
  * 테라박스 전용 카드에서 공유 링크 비밀번호 영역을 독립된 별도 카드(동작 원리 및 지원 서비스 뱃지 포함)로 깔끔하게 분리.
  * 대시보드 암호 입력란 힌트 문구 개선.

### 🐳 도커(Docker) 및 시놀로지 NAS(Synology DSM Container Manager) 완벽 지원
* **공식 Docker 배포 구성 파일 제공 (`Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh`, `.dockerignore`)**:
  * `python:3.11-slim-bookworm` 기반 경량 고효율 컨테이너 이미지.
  * `aria2`, `chromium`, `chromium-driver`, `xvfb`, `fonts-nanum`, `fonts-noto-cjk`, `gosu`, `nodejs`, Qt6 런타임 라이브러리 내장.
* **시놀로지 NAS 전용 권한 및 환경 최적화**:
  * `PUID` / `PGID` 환경 변수와 `gosu` 권한 강등을 통해 NAS 파일 스테이션/SMB 공유 폴더 권한 충돌 완벽 방지.
  * 헤드리스(모니터 없는) NAS에서도 가상 X11 버퍼(`Xvfb`) 및 CJK 나눔 글꼴 탑재로 Cloudflare Turnstile 우회 및 웹페이지 캡처 정상 작동.
  * `CONFIG_DIR=/config`, `DOWNLOAD_DIR=/downloads` 환경 변수 매핑 지원 및 Windows 경로 자동 보정.
  * 도커 환경 감지 시 서버 업데이트 및 파일 탐색기 열기 예외 안내 처리.
  * GoFile 웹 토큰 해석 시 PyQt6 QJSEngine 외에 `nodejs` 백엔드 폴백 지원.

### 🧪 단위 테스트 검증
* 공유 비밀번호 다중 시도 및 우선순위 검증 단위 테스트 8건 추가 (`tests/test_auto_passwords.py`).
* 전체 단위 테스트 205건 100% 통과 (`OK (skipped=13)`).

---

## [v0.1.47] - 2026-11-07

### ☁️ 신규 해외 클라우드 호스팅 Buzzheavier 지원
* **Buzzheavier (buzzheavier.com, bzzhr.to) 다운로드 지원 (`downloader/resolvers/buzzheavier.py`)**:
  * `buzzheavier.com/[코드]`, `bzzhr.to/[코드]`, `ts.buzzheavier.com/d/[코드]` 직링크 다운로드 완벽 지원.
  * 빠른 HTML 파싱(`ts.*` 다운로드 엔드포인트 추출) 및 Cloudflare Turnstile/차단 시 DrissionPage 스텔스 브라우저 세션 자동 폴백.
  * 호스팅 애드온 `BuzzheavierAddon` 등록 및 오렌지 배지 스타일(`.badge-buzzheavier`, `.tag-buzzheavier`) 추가.

### 🛡️ 서버 중복 실행 방지 및 다운로드 엔진 안정화
* **Windows 단일 인스턴스 뮤텍스 적용 (`app.py`)**:
  * `Local\RemoteDownloader_SingleInstance_Mutex` 커널 뮤텍스를 등록하여 서버 프로세스가 백그라운드나 터미널에서 이중 실행되는 현상 방지.
  * 이미 서버가 실행 중인 경우 포트 충돌 및 작업 파일 덮어쓰기 없이 즉시 종료.
* **특수문자(대괄호 `[...]`) 포함 디렉터리 이어받기 경로 버그 수정 (`downloader/manager.py`)**:
  * 폴더명에 `[NSW]` 등 대괄호가 포함되었을 때 `glob.glob`이 정규식 문자셋으로 해석하여 기존 `.part` 파일을 감지하지 못하고 파일명 중복(`(1).ext`)이 발생하던 문제를 `os.listdir` 기반 탐색으로 교체하여 완벽 해결.
* **기존 부분 다운로드(.part) 파일 자동 수용 (`downloader/engine.py`)**:
  * 다운로드 재개 시 작업 디렉터리에 남아있는 동일 파일명의 `.part` 파일을 자동 감지하여 이어받기(`Range: bytes=...`)로 즉시 연결.
* **aria2c 엔진 안정성 개선 (`downloader/aria2_http_engine.py`)**:
  * IPv6 연결 실패로 인한 지연 방지를 위해 `--disable-ipv6=true` 옵션 추가.
  * 다운로드 완료 후 `.aria2` 디렉터리 내 실제 생성된 결과 파일명을 자동 매칭하여 안전하게 대상 디렉터리로 이동.
* **KoneWatcher 중복 URL 등록 방지 강화 (`downloader/kone_watcher.py`)**:
  * 이미 활성 다운로드 중인 URL에 대해 중복 작업 등록을 차단하여 불필요한 이중 다운로드 방지.

### 🧪 단위 테스트 검증
* Buzzheavier 파서, URL 유효성 검사, Direct URL 추출 및 호스팅 애드온 단위 테스트 6건 추가.
* 전체 단위 테스트 197건 100% 통과 (`OK (skipped=13)`).

---

## [v0.1.46] - 2026-11-04

### ⚡ 다운로드 전송 엔진 최적화 및 모듈 구조 리팩토링
* **다운로드 전송 정책 통합 (`downloader/transfer_policy.py`)**:
  * 기본 엔진 및 실패 시 자동 Fallback 엔진의 옵션 조립 로직을 `HttpTransferPolicy`로 단일화.
  * 리졸버 결과의 `allow_parallel`, `max_connections` 정책을 작업 및 서브 파일에 자동 전달.
  * aria2c 임시 다운로드 디렉터리 격리(`.aria2-<job_id>`)로 동일 파일명 다운로드 시 충돌 방지 및 안전한 파일 이동 보장.
* **불필요한 네트워크 사전 요청(HEAD) 제거 (`downloader/engine.py`)**:
  * 신규 HTTP 다운로드 시 파일명/크기 확인용 불필요한 HEAD 요청을 생략하고 실제 GET 응답 스트림에서 즉시 처리.
* **진행률 저장 I/O 주기 최적화 (`downloader/manager.py`)**:
  * 작업별 개별 15초 저장을 매니저 공통 15초 체크포인트 주기로 통합하여 N개 동시 작업 시 불필요한 전체 작업 파일 I/O 대폭 경감.
* **호스팅 애드온 정의 모듈 분리 (`downloader/addons/services/`)**:
  * 단일 파일에 집중되어 있던 27개 사이트 애드온을 개별 서비스 모듈로 깔끔하게 분리하고 기능 기반 특수 태스크 복원 연동.

### 🔄 다운로드 재개 시 오류 메시지 잔류 버그 수정 및 UI 동기화 개선
* **다운로드 재개 시 실패 메시지 박스 자동 제거 (`downloader/manager.py`, `static/js/app.js`, `extension/popup.js`)**:
  * 다운로드 중단 후 자동/수동 재시도로 작업이 재개(`downloading`)되었음에도 기존 실패 메시지("❌ 다운로드 실패")가 화면에 그대로 남아있던 현상 해결.
  * 작업이 큐에서 나와 분석(`resolving`), 다운로드 시작(`downloading`), 일시정지(`paused`), 재개(`resume`) 단계로 진입할 때 `error_message`를 즉시 초기화하도록 개선.
  * 데이터 수신 재개(`on_progress`) 시 이전 에러 존재 여부를 감지하여 `job_updated` 전체 갱신 브로드캐스트를 전송하고, `job_progress` 이벤트에도 `error_message: ""`를 포함하도록 강화.
  * 웹 대시보드 및 크롬 확장 프로그램에서 작업 상태가 `downloading` 진행 중일 때는 에러 박스를 숨기고, 진행률 갱신 시 기존 `.job-error-text` DOM 요소를 즉시 자동 삭제하도록 처리.
  * 재시도 카운트다운 대기 중인 `queued` 상태에서는 "❌ 다운로드 실패" 대신 "⚠️ 다운로드 일시 중단 (재시도 대기)"로 문구 명확화.

### 🛡️ 품질 검증 및 신뢰성 강화
* **전체 단위 테스트 187건 100% 통과** (`OK (skipped=13)`).

---

## [v0.1.45] - 2026-11-04

### ☁️ 신규 해외 클라우드 & 파일 호스팅 서비스 3종 지원
* **MediaFire (mediafire.com) 다운로드 지원 (`downloader/resolvers/mediafire.py`)**:
  * `mediafire.com/file/*`, `/download/*`, `/view/*`, 직링크(`download*.mediafire.com`) 완벽 지원.
  * 고속 직링크 파싱, 세션 헤더/쿠키 보존 및 Cloudflare 스텔스 브라우저 폴백.
  * 호스팅 애드온 `MediaFireAddon` 등록 및 전용 배지 스타일(`.badge-mediafire`, `.tag-mediafire`) 연동.
* **FileKeeper (filekeeper.net) 다운로드 지원 (`downloader/resolvers/filekeeper.py`)**:
  * `filekeeper.net/[코드]`, `filekeeper.net/[코드]/[파일명]`, `edge*.fetchio.cc` 직링크 완벽 지원.
  * `#download-countdown` 메타데이터 및 `op=download2` 자동 POST 전송을 통한 302 고속 직링크 즉시 발급.
  * 분할 압축 파일 서브폴더 자동 정리 및 스텔스 브라우저 폴백 지원.
  * 호스팅 애드온 `FileKeeperAddon` 등록 및 에메랄드 전용 배지 스타일(`.badge-filekeeper`, `.tag-filekeeper`) 연동.
* **DataNodes (datanodes.to) 다운로드 지원 (`downloader/resolvers/datanodes.py`)**:
  * `datanodes.to/[코드]`, `datanodes.to/[코드]/[파일명]`, `*.dlproxy.uk` 직링크 완벽 지원.
  * 2단계 양식 제출 및 네트워크 패킷 분석, DrissionPage 스텔스 세션을 통한 Cloudflare Turnstile 캡차 자동 통과.
  * 타이머 경과 후 브라우저 컨텍스트 직링크 발급 및 멀티 파트 서브폴더 자동 생성.
  * 호스팅 애드온 `DataNodesAddon` 등록 및 블루 전용 배지 스타일(`.badge-datanodes`, `.tag-datanodes`) 연동.

### 🧩 크롬 확장 프로그램 및 페이지 스캐너 기능 개선
* **`<form>` POST 제출 방식의 ROM/호스팅 페이지 자동 감지 (`extension/popup.js`)**:
  * PlanetEmu, Vimm's Lair, Romspure, WoWroms 등 폼 제출 버튼을 사용하는 다운로드 페이지를 페이지 스캐너가 즉시 감지하여 1클릭 다운로드 큐잉 지원.
  * PlanetEmu 게임 타이틀 및 서브폴더 경로 정제 로직 개선.

### 🛡️ 품질 검증 및 신뢰성 강화
* **Pyrefly 타입 검사 오류 0건 유지**.
* **전체 단위 테스트 178건 100% 통과** (`OK (skipped=13)`).

---

## [v0.1.44] - 2026-11-03

### 🎮 Vimm's Lair (vimm.net) 레트로 게임 ROM 다운로드 지원
* **Vimm's Lair 전용 리졸버 신설 (`downloader/resolvers/vimm.py`)**:
  * `vimm.net/vault/*` 및 `dl*.vimm.net` 게임 다운로드 페이지 완벽 지원.
  * Cloudflare Turnstile 보안 검증 자동 우회 및 `submitDL` 자바스크립트의 GET 쿼리 변환 처리.
  * 동적 발급된 토큰(`mediaId`, `token`) 및 세션 쿠키 연동을 통한 무결성 직링크 생성.
  * 서버 `Content-Disposition` 헤더 및 페이지 타이틀 기반의 파일명/서브폴더 자동 생성.
* **애드온 및 UI/확장 프로그램 연동 (`downloader/addons/definitions.py`, `extension/`, `static/`)**:
  * 호스팅 애드온 `VimmAddon` 등록 (`domains=["vimm.net"]`).
  * 웹 대시보드 배지 스타일(`.badge-vimm`) 및 크롬 확장 프로그램 서비스 감지 태그(`.tag-vimm`) 추가.

### 🌐 티스토리 및 구글 드라이브(Google Drive) 공유 링크 연동 개선
* **티스토리 본문 내 외부 클라우드 링크 자동 탐지 (`downloader/resolvers/tistory.py`)**:
  * 티스토리 포스팅 본문에 포함된 구글 드라이브(`drive.google.com`) 등 전문 클라우드 링크 자동 감지 및 큐잉.
  * 본문 외 사이드바/댓글/푸터 링크의 불필요한 과다 수집(수천 개 링크 폭주 버그) 방지 및 본문 영역(`article`, `.entry-content` 등) 엄격 격리.

### 🧩 크롬 확장 프로그램(Chrome Companion) 큐 취소(Cancel) 기능 추가
* **웹 UI와 큐 조작 동기화 (`extension/popup.js`, `extension/popup.html`)**:
  * 팝업 큐 목록에 일시정지, 재개, 삭제 외 '작업 취소' 버튼 추가 및 웹 대시보드와 동일한 `cancelled` 상태 실시간 동기화 지원.

### 🛡️ 전체 코드베이스 타입 안정성 및 테스트 통과
* **Pyrefly 타입 검사 오류 0건 달성**: 타입 힌트 및 `BeautifulSoup` 파싱 반환형 검증 강화.
* **단위 테스트 163건 전체 통과** (`OK (skipped=13)`).

---

### 💾 서버 저장 디렉터리 디스크 여유 공간 및 보관 용량 표시
* **저장 위치 하단 실시간 용량 모니터링 (`templates/index.html`, `static/css/style.css`, `static/js/app.js`, `app.py`)**:
  * 메인 대시보드 저장 위치 표시 아래쪽에 서버 디스크 여유 공간(`💾 여유: xxx GB / 전체 xxx GB`), 다운로드 폴더 보관 용량(`📁 폴더: xxx MB/GB (xx개)`), 미니 게이지 바 및 사용률(`%`)을 실시간 표시.
  * 디스크 사용률 구간별(정상 녹색, 75% 이상 주황색, 90% 이상 빨간색) 시각적 피드백 제공.
  * REST API 엔드포인트 `/api/server/storage` 신설 및 15초 주기 백그라운드 캐싱, 다운로드 완료/작업 삭제/설정 변경 시 자동 갱신 지원.

### 🎮 Romspure (romspure.cc) 레트로 게임 ROM 다운로드 지원
* **Romspure 전용 리졸버 신설 (`downloader/resolvers/romspure.py`)**:
  * `romspure.cc`의 게임 상세 페이지(`/roms/...`), 버전 선택 페이지(`/download/<slug>`), 개별 다운로드 페이지(`/download/<slug>/<index>`) 자동 인식 및 완벽 지원.
  * 워드프레스 AJAX 동적 보안 Nonce(`action=romspure_get_nonce`) 및 서명된 직링크(`action=app_get_download_link`) 발급 프로세스 구현.
  * Cloudflare 보호 저장소(`sto2.romsforever.co` 등) 자동 감지 및 스텔스 브라우저 연동 `cf_clearance` 보안 토큰 자동 통과 기능 지원.
  * 멀티 디스크/버전 분할 링크 자동 추출 및 순차 다운로드 큐잉(`extra_jobs`) 지원.
* **애드온 및 UI/확장 프로그램 연동 (`downloader/addons/definitions.py`, `templates/index.html`, `static/`, `extension/`)**:
  * 호스팅 애드온 `RomspureAddon` 등록 (`domains=["romspure.cc"]`).
  * 웹 대시보드 배지 스타일(`.badge-romspure`) 및 크롬 확장 프로그램 서비스 감지 태그(`.tag-romspure`) 추가.

---

## [v0.1.42] - 2026-11-01

### ⚡ aria2c 기반 HTTP/HTTPS 고속 분할 다운로드 가속 엔진 탑재
* **멀티 커넥션 분할 다운로드 (`downloader/aria2_http_engine.py`)**:
  * 기존 단일 TCP 연결 스트리밍 방식에서 벗어나, C++ 기반 내장 aria2c 엔진을 활용한 동시 청크 분할 다운로드(1~16개 세그먼트, 기본 8개)를 지원합니다.
  * 해외 호스팅(kio.ac, GoFile, MegaUp, 1fichier, Direct 등) 및 대용량 파일 다운로드 속도를 최대 3배~10배까지 대폭 가속합니다.
  * `.aria2` 제어 파일을 연동하여 일시중지 및 이어받기(Range Resume)를 완벽히 지원합니다.
* **무중단 자동 폴백(Fallback) 안전장치 (`downloader/manager.py`)**:
  * 원격 웹서버가 다중 연결을 차단(HTTP 403/429 등)하거나 aria2c 프로세스 오류가 발생하는 경우, 다운로드가 중단되지 않고 파이썬 표준 다운로드 엔진으로 즉시 자동 전환(Fallback)되어 안전하게 작업을 완료합니다.
* **환경설정 UI 및 분할 연결 수 조절 지원 (`templates/index.html`, `static/js/app.js`, `config.py`, `app.py`)**:
  * 웹 대시보드 [환경설정] ➔ [일반 설정] 탭에서 "⚡ aria2c 고속 분할 다운로드 가속"을 손쉽게 켜고 끌 수 있으며, 분할 연결 수(기본 8개)를 사용자 회선 환경에 맞춰 자유롭게 조절할 수 있습니다.

---

## [v0.1.41] - 2026-11-01

### 💾 다운로드 목록 영구 저장(Persistence) 및 서버 재부팅 시 자동 이어받기
* **작업 목록 영구 보존 (downloader/manager.py)**:
  * 서버를 종료하거나 재시작하더라도 대기 중(queued), 진행 중(downloading), 완료(done), 실패(ailed) 상태의 모든 작업 목록이 jobs.json에 안전하게 보존됩니다.
  * 불필요한 IO 지연을 최소화하기 위해 비동기 백그라운드 큐 방식으로 상태를 원자적(os.replace)으로 안전하게 디스크에 기록합니다.
* **미완료 작업 자동 재개**:
  * 서버 재시작 시 이전에 다운로드 중이던 작업을 감지하여 대기열 상단으로 복원하고, 기존에 임시 저장된 파일 크기부터 HTTP Range 기반 청크 이어받기를 자동으로 시작합니다.

### 🎮 PlanetEmu (planetemu.net) 레트로 게임 ROM 다운로드 지원
* **PlanetEmu 다운로드 리졸버 추가 (downloader/resolvers/planetemu.py)**:
  * planetemu.net의 ROM 상세 페이지(/rom/..., /roms/...) 및 발급된 직링크(/download/rom?token=...) 자동 감지 및 변환.
  * GET /download/quota 엔드포인트를 통한 쿼터 확인 및 일회용 인증 패스(pass) 자동 발급.
  * POST /download/rom 일회용 토큰 직링크 생성 및 Nginx 속도 제한(429) 감지 시 지수 백오프 자동 재시도 로직 적용.
* **UI 및 확장 프로그램 연동**:
  * 웹 대시보드 배지 스타일(.badge-planetemu) 및 크롬 확장 프로그램 서비스 태그(.tag-planetemu) 지원.

---

## [v0.1.40] - 2026-11-01

### 🛡️ 전체 소스코드 보안 강화 및 숨은 결함 리팩토링 (Security & Bug Fixes)
* **비트토렌트(aria2c) 프로세스 누수 및 스레드 무한 대기 방지 (`downloader/torrent_engine.py`)**:
  * 다운로드 시작 직후 또는 초기화 중 취소/일시중지 시 aria2c 프로세스가 종료되지 않아 `wait()`에서 스레드가 정체되던 현상 해결.
  * 커맨드라인 옵션 주입 방지를 위한 `--` 구분자 적용 및 프로세스 종료 대기 타임아웃(10초) 적용.
* **aria2c 실행 파일 원자적(Atomic) 설치 (`downloader/aria2_manager.py`)**:
  * 다중 스레드 동시 다운로드 시 파일 충돌 방지를 위한 스레드 락 적용 및 `.tmp` 파일 생성 후 `os.replace` 교체로 실행 바이너리 손상 방지.
* **Kone.gg 감시 캐시 순서 보존 및 스레드 안정화 (`downloader/kone_watcher.py`)**:
  * 비순서형 `set` 슬라이싱으로 인해 최신 확인 글이 유실되어 중복 다운로드가 발생하던 결함을 순서 보장 `dict` 구조로 전면 리팩토링.
  * 감시 주기 파싱 오류 대비 안전 fallback 및 예외 시 워처 스레드 상태 초기화 보장.
* **단축 URL 전개 SSRF(Server-Side Request Forgery) 방어 (`downloader/url_helper.py`)**:
  * 단축 URL 및 리다이렉트가 사설망/로컬 호스트(127.0.0.1, 10.x, 192.168.x 등)나 DNS Rebinding으로 연결되는 것을 사전에 검증 및 차단.
* **웹 대시보드 XSS 취약점 제거 (`static/js/app.js`)**:
  * 인라인 `onclick` 이벤트 내 문자열 이스케이프 우회 취약점을 제거하고 `data-copy-url` 이벤트 위임 방식으로 개선.
  * 허용된 안전 스킴(`http://`, `https://`, `magnet:?`) 외의 위험한 URI(`javascript:` 등) 렌더링 원천 차단.
* **브라우저 확장 프로그램 자격증명 보안 강화 (`extension/popup.js`, `extension/background.js`)**:
  * 비밀번호가 `chrome.storage.sync`를 통해 Google 클라우드 계정으로 동기화되지 않도록 로컬 저장소(`chrome.storage.local`)에만 격리 보관.
  * 백그라운드 서비스 워커의 `fetch` 통신에 타임아웃(`AbortSignal.timeout(8000)`)을 부여하여 서버 무응답 시 서비스 워커 정체 방지.

---

## [v0.1.39] - 2026-10-31

### 🔄 원클릭 자가 업데이트 프로세스 재시작 결함 수정 (`app.py`)
* **PyInstaller 원파일(Onefile) 부모 환경 상속 차단**:
  * Windows 단일 실행 파일 환경에서 자가 업데이트 배치 스크립트 실행 시 기존 프로세스의 임시 압축 해제 환경 변수(`_MEIPASS2`, `_PYI_*`)가 상속되어 새 실행 파일이 구 버전의 삭제된 임시 폴더를 참조하다 강제 종료되는 결함 해결.
  * `updater.bat` 및 `subprocess.Popen` 환경 변수에서 PyInstaller 내부 식별자를 초기화하고 `PYINSTALLER_RESET_ENVIRONMENT=1`을 설정하여 새 프로세스가 온전하게 자체 임시 디렉터리를 생성하고 자동 재시작되도록 수정.
  * 대상 실행 파일의 전체 절대 경로로 실행하여 작업 디렉터리 혼선 방지.

### ⚡ 웹 대시보드 실시간 진행률 브로드캐스트 복구 및 터미널 로깅 개선 (`downloader/manager.py`)
* **`on_progress` 실시간 브로드캐스트 복구**:
  * 스트리밍 다운로드 진행 중 웹 대시보드와 브라우저 확장 프로그램으로 `job_progress` 이벤트를 즉시 전파하도록 복원하여 다운로드 속도 및 진행률이 `0 B/s`로 멈춰 보이던 표시 결함 해결.
* **대용량 파일 터미널 콘솔 로그 추가**:
  * 30초 간격으로 현재 다운로드 중인 파일명, 수신 용량/전체 크기, 퍼센트, 전송 속도, 남은 예상 시간을 터미널에 주기적으로 출력하여 백그라운드 진행 상태를 직관적으로 확인 가능.

---

## [v0.1.38] - 2026-10-31

### 🐛 다운로드 엔진 및 매니저 안정화 (Bug Fixes)
* **다운로드 재시도 알림 스코프 결함 수정 (downloader/manager.py)**:
  * on_status 콜백 내 중복 삽입된 브로드캐스트 구문으로 인해 발생하던 NameError 결함을 제거하여 네트워크 끊김 알림 및 자동 이어받기가 중단 없이 안정적으로 동작하도록 수정.
* **다운로드 세션 종료 안전 가드 보강 (downloader/engine.py)**:
  * 스트리밍 요청 전 이미 완료된 파일 판정 등으로 세션이 종료될 때 
esp가 None인 상태에서 
esp.close()를 호출해 발생할 수 있던 AttributeError 예외 방지.
* **링크 분석 및 대기열 처리 안정화**:
  * 대용량 파일 및 복합 리졸버(GigaFile, WoWroms 등) 처리 시 큐 상태 전환 및 안정적인 다운로드 개시 보장.

---

## [v0.1.37] - 2026-10-31

### 🔄 대용량 파일 다운로드 자동 이어받기 및 재시도 (Auto-Resume & Retry)
* **2단계 자동 복구 메커니즘 탑재**:
  * **1단계 (인플라이트 스트리밍 이어받기)**: 다운로드 중 네트워크 순단(`ConnectionResetError`, `ReadTimeout`, `ChunkedEncodingError`, 패킷 손실 등) 발생 시 다운로드를 취소하지 않고, 기존 `.part` 크기를 확인하여 `Range: bytes={existing_size}-` (HTTP 206) 요청으로 즉시 이어받기 수행.
  * **진전도(Progress) 기반 연속 실패 카운트 리셋**: 수 GB ~ 수십 GB 대용량 파일이 여러 번 끊기더라도 1바이트라도 추가 수신된 진전이 있다면 재시도 카운트를 리셋하여 100% 끝까지 다운로드 완수.
  * **2단계 (워커 레벨 직링크 갱신 및 재시도)**: 장시간 다운로드로 직링크 토큰이 만료(403/401 등)되어 스트림이 종료되더라도, 기존 `.part` 파일을 보존한 채 리졸버를 재호출하여 새 직링크를 발급받아 이어받기 수행 (최대 3회).
  * **UI 실시간 알림**: 연결 끊김 발생 시 `"연결 끊김 감지: N초 후 이어받기 재시도 (N/M)..."` 상태를 대시보드에 실시간 브로드캐스트.

### 🧩 크롬 확장 프로그램 원클릭 업데이트 탐색 강화
* **브라우저 프로필 자동 탐색 (`_find_extension_in_browser_preferences`)**:
  * PyInstaller 단일 실행 파일의 일회성 임시 폴더(`%TEMP%\_MEI*`)를 설치 대상에서 원천 배제.
  * Chrome, Edge, Naver Whale, Brave 브라우저의 프로필 환경설정을 분석하여 사용자가 등록한 실제 확장 프로그램 폴더(`Documents/RemoteDownloader-Extension` 등)를 자동 감지 및 갱신하도록 개선.
  * 팝업 에러 메시지 프로퍼티 처리 강화 (`data.error || data.detail || data.message`).

---

## [v0.1.36] - 2026-10-31

### 🕹️ 신규 호스팅 서비스 지원
* **WoWroms (`wowroms.com`) 호스팅 서비스 추가**:
  * 레트로 게임 ROM, ISO, 에뮬레이터 다운로드 페이지 및 게임 소개 페이지 자동 직링크 발급 지원.
  * 9초 카운트다운 타이머 우회 및 동적 토큰 생성(`getKey()`, `getToken(t)`) 연동.
  * `DownloadTask`에 `method="POST"` 및 `post_data` 전송 지원을 탑재하여 폼 기반 직링크 파일 스트리밍 다운로드 지원.
  * 웹 대시보드 및 크롬 확장 프로그램에 WoWroms 골드 뱃지/태그 연동.

### ⚡ 호스팅 리졸버 개선 및 안정화
* **MegaUp (`megaup.net`) Cloudflare 우회 및 직링크 추출 고도화**:
  * CDP(`Network.setBlockedURLs`) 기반 악성 광고 납치 리다이렉트 스크립트 원천 차단.
  * `download.megaup.net/?url=...` 토큰 단독 URL 유입 시 원본 메인 URL 자동 복원 처리.
  * 카운트다운 완료 후 다운로드 버튼 자동 클릭 및 브라우저 네트워크 패킷 실시간 캡처(`page.listen`)를 통한 직링크 획득 구현.
  * `megaupdownup.org` 등 신규 CDN 도메인 감지 및 매핑 지원.

### 🔒 보안 및 UI 버그 수정
* **크롬 확장 프로그램 인증 간섭 방지**:
  * 연결 테스트 및 API 요청 시 브라우저 세션 쿠키 간섭을 방지하고 `X-Auth` 헤더를 우선 검증하도록 `credentials: "omit"` 옵션 강제 적용.
* **업데이트 알림 배너 조건 수정**:
  * 최신 버전을 이미 사용 중일 때 불필요하게 업데이트 배너가 노출되던 문제 해결.

---

## [v0.1.35] - 2026-10-31

### 🚀 본 프로그램 (Remote Downloader Core)
* **GitHub 최신 릴리즈 기반 본 프로그램 원클릭 자가 업데이트(In-Place Self Updater) 탑재**:
  * 웹 대시보드 접속 시 GitHub 공식 릴리즈를 백그라운드에서 자동 확인하여 상단 배너 및 설정창에 업데이트 안내.
  * **실행 바이너리(`RemoteDownloader.exe`) 무중단 자가 교체**:
    * 최신 바이너리를 스트리밍 다운로드 후 PE 매직넘버(`MZ`) 및 무결성 검증.
    * Windows의 파일 락(Lock)을 우회하는 독립 업데이터 배치 스크립트(`updater.bat`)를 통해 기존 exe를 최신 exe로 교체 후 자동 재실행.
    * 웹 UI에서 재시작 카운트다운 오버레이 노출 및 5초 후 자동 새로고침.
  * 개발자 환경(Git 저장소)에서는 `git pull origin main`을 통해 최신 코드 자동 동기화 지원.

### 🧩 크롬 확장 프로그램 (Chrome Extension)
* **GitHub Release 기반 안전한 원클릭 자동 업데이트(B방식) 탑재**:
  * 팝업 실행 시 GitHub 공식 최신 릴리즈를 실시간 감지하여 상단 배너 안내(`vX.X.X 출시`).
  * `[⚡ 원클릭 업데이트]` 클릭 시 파이썬 서버가 최신 `RemoteDownloader-Extension.zip`을 다운로드받아 로컬 확장 폴더에 자동 갱신.
  * **4대 보안 안전장치 적용**:
    1. GitHub 공식 HTTPS 도메인 출처 검증
    2. `@login_required` 인증 토큰 검증
    3. Zip Slip(상위 경로 조작) 방어
    4. 확장자 화이트리스트 검사(`.js`, `.html`, `.css`, `.json`, `.png` 등만 허용, `.exe`/`.bat`/`.dll` 차단)
  * 갱신 완료 즉시 `chrome.runtime.reload()`를 호출하여 브라우저 재시작 없이 즉각 새 버전 로드.

---

## [v0.1.34] - 2026-10-30

### 🏗️ 아키텍처 리팩토링 (Architecture Refactoring)
* **호스팅 및 클라우드 애드온(Addon) 모듈화 아키텍처 도입**:
  * 호스팅별 메타데이터, 리졸버, 커스텀 복원 태스크, UI 뱃지 스타일을 하나로 캡슐화하는 [`HostingAddon`](file:///c:/_coding/remote_downloader/downloader/addons/base.py) 추상 클래스 구현.
  * 전체 20개 플랫폼(BitTorrent, GoFile, MEGA, TeraBox, Naver MYBOX, Naver Cafe, Tistory, GigaFile, Transfer.it, 1fichier, kio.ac, Pixeldrain, Google Drive, X-Share, Romsfun, Rootz, VikingFile, MegaUp, WebPage, Direct)을 독립 애드온으로 등록 관리하는 [`AddonRegistry`](file:///c:/_coding/remote_downloader/downloader/addons/registry.py) 신설.
  * `ResolverDispatcher` 및 `DownloadManager`가 애드온 레지스트리를 통해 리졸버와 복원 태스크를 동적으로 주입받도록 디커플링 완료.
  * 프론트엔드 연동용 `/api/addons` API 엔드포인트 신설 및 동적 서비스 뱃지 매핑 지원.

### 🧩 크롬 확장 프로그램 (Chrome Extension)
* **현재 페이지 다운로드 링크 자동 스캔 및 선택 다운로드 기능 탑재**:
  * 확장 팝업 상단에 `[🔍 페이지 링크 스캔]` 버튼 추가.
  * 활성 탭의 `<a>` 태그, 본문 평문 링크, **Base64 인코딩 링크** 및 인접 **암호/추출코드** 자동 추출.
  * 스캔 결과 체크박스 리스트(서비스 뱃지, 제목, 암호 인풋 필드) 제공 및 **선택 일괄 다운로드** 기능 구현.

---

## [v0.1.33] - 2026-10-30

### ✨ 신규 기능 (New Features)
* **네이버 MYBOX (`mybox.naver.com`) 다운로드 지원**:
  * 네이버 MYBOX 공유 링크(`share/list?shareKey=...`) 및 폴더/파일 속성 API 분석 지원.
  * 고속 CDN 파일 다운로드 직링크(`fs.mybox.naver.com`) 자동 발급 및 이어받기 지원.

---

## [v0.1.32] - 2026-10-30

### ✨ 신규 기능 (New Features)
* **MEGA (`mega.nz` / `mega.co.nz`) 다운로드 지원**:
  * 파일 ID 및 Base64 키 파싱 (`/file/ID#KEY`, `/#ID!KEY`, `/#F!ID!KEY`).
  * 공식 MEGA 클라이언트 API 연동 및 직링크 발급.
  * 실시간 128-bit AES-CTR 블록 복호화 스트리밍 엔진 및 청크 이어받기 지원.

---

## [v0.1.31] - 2026-10-30

### 🔒 보안 및 기능 개선 (Improvements)
* **GoFile 패스워드 보호 링크 자동 해제 및 안내 강화**:
  * GoFile 보호 폴더(`passwordRequired`) 감지 시 수동 입력 암호 및 기본 TeraBox 비밀번호 자동 적용.
  * 비밀번호 불일치 시 명확한 에러 메시지("비밀번호가 보호되어 있거나 올바르지 않습니다") 표시.

---

## [v0.1.30] - 2026-10-30

### ✨ 신규 기능 (New Features)
* **Rootz (`rootz.so`) 다운로드 지원**:
  * `rootz.so/d/{id}` 공유 다운로드 페이지 프록시 API 자동 해석.
  * 고속 백본 CDN 직링크 추출 및 HTTP Range 기반 이어받기 지원.

---

## [v0.1.29] - 2026-10-30

### 🛡️ 네트워크 & 보안 개선 (Network)
* **SSL/TLS 인증서 검증 무시 (`ignore_ssl_certs`) 옵션 추가**:
  * 사내 프록시, 안티바이러스 SSL 검사, 사설 자체 서명 인증서 환경에서 발생하는 `SSLCertVerificationError` 해결.
  * 시스템 환경설정 ➔ 보안 & 연동 탭에서 On/Off 토글 지원.

---

## [v0.1.28] - 2026-10-30

### ✨ 신규 기능 (New Features)
* **Romsfun (`romsfun.com`) 레트로 롬 다운로드 지원**:
  * 게임 롬 상세 페이지 내 AJAX 동적 직링크 발급 로직 연동.
  * 대용량 멀티 파트 ROM 파일 직다운로드 지원.

---

## [v0.1.27] - 2026-10-30

### ⚡ 다운로드 엔진 개선 (Engine)
* **다운로드 유형 태그 구분 (자동 vs 수동)**:
  * 대시보드 진행/완료/실패 목록에 `[자동]`(KoneWatcher 감시) vs `[수동]`(웹/확장프로그램 직접 전송) 구분 배지 표기.
* **다운로드 이어받기 (Resume) 지원**:
  * 네트워크 끊김 또는 일시정지 후 재개 시 기존 임시 파일(`.part`)의 크기를 검사하여 `Range: bytes=N-` 헤더로 이어서 다운로드.

---

## [v0.1.26] - 2026-10-30

### 🛡️ 클라우드플레어 우회 개선 (Improvements)
* **VikingFile (`vikingfile.com`, `vik1ngfile.site`) 안정화**:
  * Cloudflare 세션 및 리다이렉트 추적 로직 개선으로 챌린지 실패 방지.

---

## [v0.1.20] ~ [v0.1.25] - 2026-10-29

### ✨ 신규 호스팅 지원 추가
* **X-Share (`x-share.net`)**: 단일 파일 및 번들(Bundle) 묶음 API 해석, 일괄 다운로드.
* **MegaUp (`megaup.net`)**: Cloudflare 우회 및 다운로드 토큰 자동 추출.
* **kio.ac (`kio.ac`)**: CBOR 인코딩 컬렉션/디렉터리 트리 파싱 및 비밀번호 해제.
* **Transfer.it (`transfer.it`)**: MEGA 기반 128-bit AES-CTR 스트리밍 복호화 다운로드.
* **GigaFile (`gigafile.nu`)**: 다운로드 키(`dlkey`) 및 만료 토큰 자동 파싱.

---

## [v0.1.10] ~ [v0.1.19] - 2026-10-28 ~ 2026-10-29

### 🤖 자동화 기능 (Automation)
* **Kone.gg 자동 게시판 감시 (`KoneWatcher`)**:
  * 주기적 백그라운드 크롤링, 신규 글 내 Base64 링크 자동 파싱 및 다운로드 큐 등록.
  * 중복 등록 방지 캐시 및 히스토리 관리.
* **네이버 카페 & 티스토리 첨부파일 추출**:
  * 게시글 본문 링크 분석을 통한 첨부파일 일괄 추출 및 제목별 하위 폴더 자동 분류.

---

## [v0.1.0] ~ [v0.1.9] - 2026-10-27 ~ 2026-10-28

### 🚀 최초 릴리즈 (Initial Release)
* **웹 기반 반응형 대시보드 & 모바일 PWA 지원**:
  * 실시간 SSE 속도/진행률/ETA 모니터링, 작업 일시정지/재개/취소.
* **TeraBox & Google Drive & 1fichier & BitTorrent 지원**:
  * TeraBox 직접 다운로드 및 내 클라우드 저장(`save` 모드).
  * 내장 `aria2c` 엔진 기반 고속 토렌트 및 마그넷 다운로드.
* **단축어 & 북마클릿 & 크롬 확장 프로그램 연동**:
  * iOS 공유 시트 단축어, 안드로이드 북마클릿/HTTP Shortcuts, Chrome Extension 연동 지원.
* **보안 인증**:
  * `scrypt` 비밀번호 해시, 세션 관리, API 전용 토큰 발급.


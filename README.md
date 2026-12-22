# 🚀 원격 다운로더 (Remote Downloader) `v0.4.10`

스마트폰(iOS / Android), 크롬 확장 프로그램, 외부 브라우저에서 웹 링크·토렌트·마그넷·Base64 문자열을 전송하면 **내 Windows PC 또는 시놀로지 NAS(Docker)**가 링크를 자동 해석하고 고속 다운로드·폴더 정리까지 처리해 주는 셀프 호스팅 원격 다운로드 센터입니다.

```mermaid
flowchart LR
    subgraph Client["전송 클라이언트"]
        W["웹 대시보드 / PWA"]
        E["크롬 확장 프로그램"]
        M["iOS 단축어 · Android"]
    end

    subgraph Server["Remote Downloader 서버 (Windows / NAS Docker)"]
        API["Flask + Waitress + SSE"]
        RES["자동 링크 리졸버 (30+ 서비스)"]
        ENG["전송 엔진 (HTTP / aria2c / BitTorrent / MEGA)"]
        PRX["선택적 아웃바운드 보안 프록시 (WARP / VPN)"]
    end

    W & E & M --> API --> RES --> ENG
    ENG -. "always / on_failure" .-> PRX
    ENG --> FS["다운로드 폴더 (자동 서브폴더 · 이어받기)"]
```

---

## 📑 목차

- [⚡ 빠른 시작 (3단계)](#-빠른-시작-3단계)
- [✨ 핵심 기능](#-핵심-기능)
- [🌐 지원 서비스 목록](#-지원-서비스-목록)
- [🪟 Windows 설치 및 실행](#-windows-설치-및-실행)
- [🐳 시놀로지 NAS / Docker 완전 가이드](#-시놀로지-nas--docker-완전-가이드)
  - [1) 실행 방식 비교 (기본 / WARP / 전체 격리 VPN)](#1-실행-방식-비교)
  - [2) PUID / PGID 확인 및 .env 준비](#2-puid--pgid-확인-및-env-준비)
  - [3) 시놀로지 Container Manager 일체형 실행 (WARP 포함)](#3-시놀로지-container-manager-일체형-실행-warp-포함)
  - [4) 설정 보존 무손실 업데이트](#4-설정-보존-무손실-업데이트)
  - [5) 시놀로지 역방향 프록시(HTTPS) & Tailscale 설정](#5-시놀로지-역방향-프록시https--tailscale-설정)
  - [6) Docker 환경변수 레퍼런스](#6-docker-환경변수-레퍼런스)
- [🔒 아웃바운드 보안 프록시 & 외부 플랫폼 연동](#-아웃바운드-보안-프록시--외부-플랫폼-연동)
  - [아웃바운드 프록시 (Windows / NAS 공통)](#아웃바운드-프록시-windows--nas-공통)
  - [Google Drive 공식 API (OAuth 2.0)](#google-drive-공식-api-oauth-20)
  - [TeraBox / 네이버 카페 / GoFile 연동](#terabox--네이버-카페--gofile-연동)
- [🧩 크롬 확장 프로그램](#-크롬-확장-프로그램)
- [📱 스마트폰 원격 연동 (iOS / Android)](#-스마트폰-원격-연동-ios--android)
- [❓ 문제 해결 (FAQ)](#-문제-해결-faq)
- [🧪 개발 · 아키텍처 · 테스트](#-개발--아키텍처--테스트)

---

## ⚡ 빠른 시작 (3단계)

1. **서버 실행**
   - **Windows**: [GitHub Releases](https://github.com/x220volt/RmtDownloader/releases/latest)에서 `RemoteDownloader.exe`를 내려받아 실행합니다.
   - **NAS / Docker**: `docker compose up -d` (또는 WARP 포함 시 `docker compose -f docker-compose.warp.yml up -d`).
2. **웹 대시보드 로그인**
   - 브라우저에서 `http://<서버IP>:7971` (로컬 PC는 `http://localhost:7971`) 접속
   - 초기 계정: **`admin`** / **`password1234`**
   - 로그인 후 우측 상단 **⚙️ 설정 ➔ 🔒 보안**에서 비밀번호를 즉시 변경하세요.
3. **다운로드 추가**
   - URL, 마그넷(`magnet:?`), `.torrent` 파일, 또는 본문과 비밀번호(`비번: 1234`)·Base64 코드가 섞인 텍스트를 통째로 붙여넣고 **[다운로드 추가]**를 누릅니다.

---

## ✨ 핵심 기능

| 영역 | 주요 기능 |
| :--- | :--- |
| **실시간 웹 대시보드 & PWA** | SSE(Server-Sent Events) 실시간 속도·진행률·남은 시간(ETA) 스트리밍, 모바일 홈 화면 추가(PWA), 디스크 여유 용량 실시간 모니터링 |
| **다중 파일 그룹화** | 게시글 첨부 분할 압축(`.zip`/`.z01`/`.z02`)이나 폴더 링크 등 한 번의 요청에서 생성된 여러 파일을 **단일 그룹 카드**로 묶어 합산 진행률 표시 및 그룹 일괄 일시정지·재개·재시도·취소·삭제 지원 |
| **지능형 링크 & 암호 해석** | 중첩 Base64 자동 디코딩, 단축 URL 전개, 본문 내 비밀번호 자동 추출 및 사전 등록 비밀번호 후보 자동 대입 |
| **고속 전송 & 이어받기** | 멀티 커넥션 `aria2c` 고속 분할 엔진(실패 시 표준 HTTP 엔진 자동 폴백), BitTorrent/Magnet 내장, `.part` 기반 자동 이어받기 및 서버 재시작 시 미완료 작업 자동 복원 |
| **⚡ 강제 다운로드** | 서버가 HTML 웹페이지나 예상치 못한 Content-Type을 반환해 안전 차단된 경우(예: HTML 패처 파일 등) 웹 대시보드·확장 팝업에서 **⚡ 강제 다운로드** 버튼으로 즉시 수신 |
| **Google Drive OAuth 2.0** | 일일 할당량 초과(`Quota exceeded`) 발생 시 본인 Google 계정의 공식 Drive API로 임시 사본 생성 ➔ 다운로드 ➔ 완료 후 임시 사본 자동 삭제 |
| **아웃바운드 트래픽 보안** | Windows/NAS 공통 SOCKS5/HTTP 전역 프록시 지원 (`항상 프록시` / `직접 다운로드 후 연결 장애 시에만 프록시 재시도`), 로컬/LAN/Tailscale 자동 제외, 대시보드 출구 IP 원클릭 확인 |
| **자동 정리 & 아카이빙** | 게시글 제목·패치명 기반 자동 서브폴더 생성, 원본 페이지 전체 스크린샷 캡처(선택), `.url` 다운로드 바로가기 자동 저장, 중복 URL 자동 제외 |
| **🧩 JSON 자동 감시 플러그인** | 임의 코드 실행 없는 순수 `.json` 플러그인으로 원하는 게시판·RSS·JSON API를 주기 감시하여 신규 글의 다운로드 링크(Base64 포함) 자동 수집, 웹 UI 드라이런 테스트 및 키워드 필터 지원 ([제작 가이드](docs/WATCHER_PLUGIN_GUIDE.md)) |
| **🧲 크롬 다운로드 자동 가로채기** | 크롬 확장 프로그램이 브라우저 확인 후 시작되는 파일 호스팅(`storage.to` 등)·대용량 다운로드를 즉시 가로채 로컬 다운로드를 취소하고 PC/NAS 원격 서버로 자동 전송 |

---

## 🌐 지원 서비스 목록

| 분류 | 지원 서비스 및 프로토콜 |
| :--- | :--- |
| **클라우드 스토리지** | **Google Drive** (단일 파일·폴더·공식 OAuth 2.0 할당량 자동 처리), **MEGA** (AES-CTR 실시간 스트리밍 복호화), **TeraBox** (직접 다운로드 / 내 클라우드 저장), **GoFile** (게스트·프리미엄 토큰, 비번 자동 풀이, 월간 한도 안내), **1fichier**, **Pixeldrain**, **MediaFire**, **kio.ac**, **Transfer.it**, **네이버 MYBOX** |
| **파일 호스팅** | **GigaFile** (`dlkey` 자동 처리 및 원본 파일명 복원), **AkiraBox** (스텔스 브라우저 & 확장 연동), **VikingFile**, **MegaUp**, **X-Share**, **FileKeeper**, **DataNodes**, **Buzzheavier**, **Rootz** |
| **코드 & 아카이브** | **GitHub** (Releases 에셋, 저장소 아카이브, Raw 파일), **Romsfun**, **Romspure**, **PlanetEmu**, **WoWroms**, **Vimm's Lair** |
| **포털 · 블로그 · 영상** | **네이버 카페** (회원 전용 첨부파일·본문 링크 자동 추출), **네이버 블로그**, **티스토리** (`kakaocdn`/`daumcdn` 분할 첨부), **블로그스팟(Blogspot)**, **YouTube** (영상 설명란 다운로드 링크 자동 추출) |
| **P2P & 범용** | **BitTorrent** (`.torrent` 업로드), **Magnet** (`magnet:?xt=`), **Direct HTTP/HTTPS**, **다중 중첩 Base64 인코딩 링크** |

---

## 🪟 Windows 설치 및 실행

### 방법 1. 단일 실행 파일 (권장, Python 불필요)
1. [GitHub 최신 릴리즈](https://github.com/x220volt/RmtDownloader/releases/latest)에서 `RemoteDownloader.exe`를 내려받습니다.
2. 원하는 폴더에 두고 더블 클릭해 실행합니다.
   - 시스템 트레이 아이콘으로 상주하며 브라우저 접속(`http://localhost:7971`)으로 제어합니다.
   - 새 버전 출시 시 웹 대시보드 상단 배너 또는 **⚙️ 설정 ➔ 업데이트 확인**에서 원클릭 자동 업데이트할 수 있습니다.

### 방법 2. Python 소스 코드 직접 실행
Python 3.10 이상 환경에서 실행합니다.

```powershell
git clone https://github.com/x220volt/RmtDownloader.git
cd RmtDownloader
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python app.py
```

또는 동봉된 `run.bat`을 더블 클릭하여 실행할 수 있습니다.

### Windows + Cloudflare WARP 로컬 프록시 연동 (선택)
1. [Cloudflare WARP](https://one.one.one.one/) 설치 후 로컬 프록시 모드 활성화:
   ```powershell
   warp-cli registration new
   warp-cli mode proxy
   warp-cli proxy port 40000
   warp-cli connect
   ```
2. 웹 대시보드 **⚙️ 설정 ➔ 🔒 보안 ➔ 아웃바운드 다운로드 트래픽 보안**에서:
   - 스위치 ON ➔ **`🪟 Windows WARP`** 프리셋 클릭 (`socks5h://127.0.0.1:40000`)
   - 동작 모드 선택 (`항상 프록시 경유` 또는 `기본 직접 다운로드 · 연결 장애 시 재시도`)
   - **`🌐 출구 IP 확인`** 버튼으로 연결 상태를 확인한 뒤 저장합니다.

---

## 🐳 시놀로지 NAS / Docker 완전 가이드

GitHub Container Registry(`ghcr.io/x220volt/rmtdownloader:latest`) 공식 멀티아키텍처(`linux/amd64`, `linux/arm64`) 이미지를 제공합니다.

### 1) 실행 방식 비교

| 구성 | 사용할 파일 | 특징 및 권장 대상 |
| :--- | :--- | :--- |
| **기본 단독 실행** | `docker-compose.yml` | 가장 가벼운 표준 NAS 구성 |
| **NAS + Cloudflare WARP** | `docker-compose.warp.yml` *(또는 `docker-compose.yml --profile warp`)* | 순수 유저스페이스(`ghcr.io/kingcc/warproxy`, `wgcf` + `wireproxy`) 사용. **시놀로지 DSM 구형 커널(`nftables` 미지원)에서도 `NET_ADMIN`/`/dev/net/tun` 등 특수 권한 없이 안정 동작** |
| **NAS 전체 격리 VPN** | `docker-compose.vpn.yml` | `gluetun` 기반 WireGuard/OpenVPN + 방화벽 Kill Switch + DNS-over-TLS로 모든 트래픽 강제 격리 |

### 2) `PUID` / `PGID` 확인 및 `.env` 준비

시놀로지 NAS에 SSH 접속해 본인의 UID/GID를 확인합니다.

```bash
id
# 예시: uid=1026(admin) gid=100(users) -> PUID=1026, PGID=100
```

저장소의 `.env.example`을 `.env`로 복사해 경로와 권한을 한 번만 지정해 두면, 이후 Compose 파일이나 이미지를 업데이트해도 개인 설정이 덮어쓰이지 않습니다.

```bash
cp .env.example .env
# .env 파일에서 PUID, PGID, CONFIG_PATH, DOWNLOAD_PATH, PUBLIC_URL 수정
```

### 3) 시놀로지 Container Manager 일체형 실행 (WARP 포함)

시놀로지 DSM **Container Manager ➔ 프로젝트 ➔ 생성**에서 아래 YAML을 그대로 붙여넣고 볼륨 좌측의 호스트 경로와 `PUBLIC_URL`만 본인 NAS에 맞게 수정하면 됩니다.

```yaml
services:
  warp:
    image: ghcr.io/kingcc/warproxy:latest
    container_name: remote-downloader-warp
    restart: unless-stopped
    environment:
      - PUID=1026
      - PGID=100
      - TZ=Asia/Seoul
      - SOCKS5_PORT=1080
      - DNS=1.1.1.1
      - WARP_PLUS=false
    volumes:
      - /volume1/docker/remote_downloader/warp-data:/config
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  remote-downloader:
    container_name: remote-downloader
    image: ghcr.io/x220volt/rmtdownloader:latest
    restart: unless-stopped
    init: true
    stop_grace_period: 30s
    depends_on:
      warp:
        condition: service_started
    ports:
      - "7971:7971"
    environment:
      - PUID=1026
      - PGID=100
      - TZ=Asia/Seoul
      - UMASK=022
      - CONFIG_DIR=/config
      - DOWNLOAD_DIR=/downloads
      - PORT=7971
      - PUBLIC_URL=https://dl.mynas.synology.me
      - TRUST_PROXY_COUNT=1
      - STORAGE_SCAN_TTL_SEC=120
      - SKIP_FOLDER_SCAN=0
      - MAX_FILENAME_BYTES=200
      - OUTBOUND_PROXY=socks5h://warp:1080
      - OUTBOUND_PROXY_MODE=on_failure
      - WSGI_SERVER=waitress
      - WEB_THREADS=16
    volumes:
      - /volume1/docker/remote_downloader/config:/config
      - /volume1/downloads:/downloads
    shm_size: "512mb"
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
    healthcheck:
      test: ["CMD-SHELL", "curl -fsS http://127.0.0.1:${PORT:-7971}/api/health || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 20s
```

> [!NOTE]
> `warp` 컨테이너의 `1080` 포트는 호스트 외부로 노출되지 않으며 Docker 내부 네트워크(`socks5h://warp:1080`)로만 안전하게 통신합니다. 웹 대시보드 **⚙️ 설정 ➔ 🔒 보안**에서 **`🐳 NAS Docker WARP`** 프리셋 선택 후 **`🌐 출구 IP 확인`**을 눌러 정상 동작을 확인할 수 있습니다.

### 4) 설정 보존 무손실 업데이트

모든 사용자 설정(`/config/settings.json`), 대기열(`/config/jobs.json`), 히스토리(`/config/download_history.json`)는 영구 볼륨에 보관되므로 아래 명령으로 데이터를 100% 보존한 채 최신 버전으로 업데이트합니다.

```bash
# 기본 구성
docker compose pull && docker compose up -d

# WARP 일체형 구성
docker compose -f docker-compose.warp.yml pull && docker compose -f docker-compose.warp.yml up -d
```

- **시놀로지 Container Manager GUI**: **프로젝트 ➔ 해당 프로젝트 선택 ➔ 작업 ➔ 빌드** (또는 **이미지 ➔ `ghcr.io/x220volt/rmtdownloader` 업데이트 사용 가능 클릭** 후 프로젝트 재시작).

### 5) 시놀로지 역방향 프록시(HTTPS) & Tailscale 설정

- **시놀로지 역방향 프록시** (`제어판 ➔ 로그인 포털 ➔ 고급 ➔ 역방향 프록시`):
  - **소스**: 프로토콜 `HTTPS`, 호스트 이름 `dl.mynas.synology.me`, 포트 `443`
  - **대상**: 프로토콜 `HTTP`, 호스트 이름 `localhost`, 포트 `7971`
  - **사용자 지정 헤더 탭**: **`생성` ➔ `WebSocket`** 추가 *(실시간 진행률 SSE 스트림 끊김 방지)*
  - Compose 환경변수에 `PUBLIC_URL=https://dl.mynas.synology.me`와 `TRUST_PROXY_COUNT=1`을 설정하면 스마트폰 가이드 주소와 접속 클라이언트 IP가 정확히 반영됩니다.
- **Tailscale 외부 접속**:
  - 공유기 포트포워딩 없이 NAS와 스마트폰에 Tailscale을 연결하고 `PUBLIC_URL=http://<NAS_Tailscale_IP>:7971`을 지정하면 외부 LTE/5G 환경에서도 안전하게 사용할 수 있습니다.

### 6) Docker 환경변수 레퍼런스

| 환경변수 | 기본값 | 설명 |
| :--- | :--- | :--- |
| `PUID` / `PGID` | `1026` / `100` | NAS 호스트 파일 소유자 UID/GID (다운로드된 파일 권한 일치) |
| `TZ` / `UMASK` | `Asia/Seoul` / `022` | 시간대 및 생성 파일 기본 권한 마스크 |
| `PORT` | `7971` | 웹 대시보드 및 API 수신 포트 |
| `PUBLIC_URL` | *(비어 있음)* | 역방향 프록시 HTTPS 도메인 또는 Tailscale 주소 (모바일 가이드/OAuth 콜백용) |
| `TRUST_PROXY_COUNT` | `1` | 앞단 리버스 프록시 홉 수 (`ProxyFix` 적용, `0`이면 비활성화) |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | `admin` / `password1234` | 최초 부팅 시(`settings.json` 미존재 시) 초기 로그인 계정 시드 |
| `STORAGE_SCAN_TTL_SEC` | `120` | 다운로드 폴더 크기 계산 캐시 주기(초). HDD 절전 중시 시 `600` 이상 권장 |
| `SKIP_FOLDER_SCAN` | `0` | `1`로 설정 시 폴더 전체 재귀 스캔을 건너뛰고 디스크 여유 용량만 즉시 표시 |
| `MAX_FILENAME_BYTES` | `200` | Linux UTF-8 파일명 최대 바이트. **시놀로지 암호화 공유폴더 사용 시 `120` 권장** |
| `OUTBOUND_PROXY` | *(비어 있음)* | 최초 부팅 시 시드될 아웃바운드 프록시 주소 (예: `socks5h://warp:1080`) |
| `OUTBOUND_PROXY_MODE` | `on_failure` | 최초 부팅 시 시드될 프록시 모드 (`always` 또는 `on_failure`) |
| `WEB_THREADS` | `16` | Waitress 프로덕션 WSGI 워커 스레드 수 (다중 SSE 탭 동시 접속 대응) |

---

## 🔒 아웃바운드 보안 프록시 & 외부 플랫폼 연동

### 아웃바운드 프록시 (Windows / NAS 공통)
웹 대시보드 **⚙️ 설정 ➔ 🔒 보안 ➔ 아웃바운드 다운로드 트래픽 보안**에서 설정합니다.

- **전역 ON/OFF 스위치**: 입력해 둔 프록시 주소를 지우지 않고 스위치만으로 즉시 켜고 끌 수 있습니다.
- **2가지 동작 모드**:
  - **기본 직접 다운로드 · 연결/전송 실패 시 보조 프록시 재시도 (`on_failure`, 권장)**: 평상시 최고 속도로 직접 다운로드하고, 연결 끊김·타임아웃·SSL/DNS 오류·스트림/청크 중단(`IncompleteRead`)·5xx/오리진 서버 오류 등 전송 실패 시 자동으로 보조 프록시로 1회 이어받기 재시도합니다. *(401/403/404/429·할당량 초과·비밀번호/HTML 차단은 정책 준수를 위해 제외됩니다.)*
  - **항상 프록시 경유 (`always`)**: 로컬호스트·사설 LAN(`192.168.x.x`, `10.x.x.x`, `172.16-31.x.x`)·Tailscale(`100.64.0.0/10`) 통신을 제외한 모든 외부 다운로드·링크 해석 트래픽을 프록시로 라우팅합니다.
- **원클릭 프리셋 & 검증**: `🪟 Windows WARP`, `🐳 NAS Docker WARP`, `🛡️ Gluetun HTTP` 버튼과 **`🌐 출구 IP 확인`** 테스트를 제공합니다.

### Google Drive 공식 API (OAuth 2.0)
대용량 공유 파일에서 Google Drive 24시간 일일 할당량 초과(`Quota exceeded`)가 발생해도 자동으로 다운로드할 수 있습니다.

1. [Google Cloud Console](https://console.cloud.google.com/)에서 프로젝트 생성 ➔ **Google Drive API** 사용 설정.
2. **OAuth 동의 화면** 구성(외부, 본인 계정을 테스트 사용자로 등록) 후 **사용자 인증 정보 ➔ OAuth 클라이언트 ID (웹 애플리케이션 또는 데스크톱 앱)** 생성.
   - 웹 애플리케이션 유형인 경우 승인된 리디렉션 URI에 `<서버주소>/api/gdrive/oauth/callback`을 등록합니다.
3. 웹 대시보드 **⚙️ 설정 ➔ ☁️ 외부 플랫폼 연동 ➔ Google Drive 공식 API**에서 `credentials.json`을 불러오거나 Client ID/Secret을 입력하고 **[Google 계정 연결]**을 완료합니다.
4. 이후 할당량 초과 파일 요청 시 **내 드라이브 임시 사본 생성 ➔ 공식 API 다운로드 ➔ 다운로드 종료 시 임시 사본 자동 삭제**까지 전 과정이 자동으로 처리됩니다.

### TeraBox / 네이버 카페 / GoFile 연동
- **TeraBox**: 웹 대시보드 설정 가이드에 따라 브라우저 개발자 도구 `Network` 탭의 **전체 쿠키(`Request Headers → cookie` 값)**를 입력하면 직접 다운로드 및 내 클라우드 저장 모드를 안정적으로 사용할 수 있습니다 *(기존 `ndus` 단일 값도 호환)*.
- **네이버 카페**: 회원 전용 게시판 첨부파일을 서버에서 직접 받으려면 브라우저 쿠키(`NID_AUT`, `NID_SES`)를 입력하거나, 크롬 확장 프로그램의 **[현재 페이지 스캔]** 기능을 활용하세요.
- **GoFile**: 토큰 없이도 무료 게스트 토큰을 자동 발급·유지하며, GoFile 프리미엄 계정 토큰이 있는 경우 설정에 입력하면 바로 적용됩니다.

---

## 🧩 크롬 확장 프로그램

웹 서핑 중 우클릭·복사·원클릭 팝업으로 원격 PC/NAS에 즉시 다운로드를 보낼 수 있습니다.

```mermaid
flowchart TD
    A["웹 서핑 중 링크 발견"] --> B{"전송 방식"}
    B -->|"우클릭 메뉴"| C["[원격 다운로더로 보내기]"]
    B -->|"Ctrl+C 복사"| D["우측 하단 원클릭 알림 토스트"]
    B -->|"확장 팝업"| E["[현재 탭 전송] 또는 [페이지 첨부 일괄 스캔]"]
    C & D & E --> F["PC / NAS 자동 다운로드 시작"]
```

1. **설치**
   - 웹 대시보드 **⚙️ 설정 ➔ 🧩 크롬 확장**에서 `RemoteDownloader-Extension.zip`을 내려받아 압축을 해제합니다(또는 저장소의 `extension/` 폴더 사용).
   - Chrome 주소창에 `chrome://extensions` 입력 ➔ 우측 상단 **[개발자 모드]** 활성화 ➔ **[압축해제된 확장 프로그램을 로드합니다]** 클릭 후 폴더 선택.
2. **서버 연결**
   - 확장 아이콘 클릭 ➔ **⚙️ 설정**에서 서버 주소(`http://127.0.0.1:7971` 또는 NAS HTTPS/Tailscale 주소)와 아이디/비밀번호 입력 ➔ 연결 테스트 후 저장.
3. **주요 기능**
   - **우클릭 컨텍스트 메뉴**: 링크·선택 텍스트 즉시 전송.
   - **스마트 클립보드 감지**: 지원 호스팅 URL 또는 Base64 텍스트 복사 시 화면 우측 하단에 원클릭 전송 토스트 표시(원격 다운로더 대시보드 페이지에서는 자동 비활성화).
   - **페이지 첨부 일괄 스캔**: 네이버 카페·블로그·티스토리·호스팅 페이지 내 다운로드 링크를 한 번에 스캔해 체크박스로 일괄 전송.
   - **그룹 카드 & 강제 다운로드**: 팝업 내에서도 다중 파일 그룹을 접기/펼치기·일괄 제어하고 HTML 차단 파일을 강제 다운로드할 수 있습니다.
   - **확장 원클릭 업데이트**: 새 버전이 출시되면 팝업 상단 배너에서 즉시 최신 확장 파일을 업데이트할 수 있습니다.

---

## 📱 스마트폰 원격 연동 (iOS / Android)

웹 대시보드 **⚙️ 설정 ➔ 📱 스마트폰 가이드**에서 본인 서버 주소와 API 토큰이 자동 채워진 URL·북마클릿 코드를 원클릭으로 복사할 수 있습니다.

### 🍎 iPhone / iPad (단축어 공유 시트)
1. **[단축어]** 앱 ➔ **`+`** 새 단축어 생성 ➔ 하단 **`(i)`**에서 **[공유 시트에서 보기]** 활성화.
2. **`URL의 콘텐츠 가져오기`** 동작 추가(GET) 후 URL 입력:
   ```text
   https://<서버주소>/add?token=<API토큰>&url=[단축어 입력]
   ```
3. Safari나 앱에서 **[공유] ➔ 단축어 선택**만으로 즉시 다운로드가 예약됩니다.

### 🤖 Android (북마클릿 & HTTP Shortcuts)
- **북마클릿**: 브라우저 북마크 URL에 대시보드의 북마클릿 코드를 저장하면 터치 한 번으로 현재 페이지나 선택 텍스트를 전송할 수 있습니다.
- **HTTP Shortcuts 앱**: Method `GET`, URL `https://<서버주소>/add?token=<API토큰>&url={text}` 설정 후 **Share into shortcut** 활성화 시 안드로이드 공유 메뉴에서 바로 전송됩니다.

### 📲 모바일 앱처럼 설치 (PWA)
스마트폰 브라우저로 대시보드 접속 후 **[홈 화면에 추가]**를 선택하면 독립 실행형 전체 화면 앱으로 동작합니다.

---

## ❓ 문제 해결 (FAQ)

<details>
<summary><strong>시놀로지 NAS에서 기존 WARP 컨테이너가 <code>nft exited with code 1</code> 오류로 실패합니다.</strong></summary>

시놀로지 DSM(Linux 커널 4.4 등)은 `nf_tables` 커널 모듈을 지원하지 않아 공식 `warp-svc` 기반 이미지가 방화벽 규칙 적용 단계에서 실패합니다. 이 프로젝트의 `docker-compose.warp.yml`은 순수 유저스페이스(`ghcr.io/kingcc/warproxy`, `wgcf` + `wireproxy`)를 사용하므로 시놀로지 DSM에서도 특수 권한 없이 안정적으로 동작합니다.
</details>

<details>
<summary><strong>시놀로지 암호화 공유폴더에 저장할 때 파일명이 길어 오류가 발생합니다.</strong></summary>

시놀로지 암호화 공유폴더(eCryptfs)는 파일명 길이가 UTF-8 기준 약 143바이트로 제한됩니다. Compose 환경변수에 `MAX_FILENAME_BYTES=120`을 설정하면 확장자를 보존하면서 파일명과 폴더명을 안전하게 자동 축약합니다.
</details>

<details>
<summary><strong>시놀로지 역방향 프록시(HTTPS) 뒤에서 실시간 진행률이 멈추거나 갱신되지 않습니다.</strong></summary>

시놀로지 제어판 ➔ 로그인 포털 ➔ 고급 ➔ 역방향 프록시 ➔ 해당 규칙 편집 ➔ **사용자 지정 헤더** 탭에서 **`생성` ➔ `WebSocket`** 헤더(`Upgrade`, `Connection`)를 추가하고 저장해 주세요.
</details>

<details>
<summary><strong><code>다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다</code> 오류로 HTML 파일이 차단됩니다.</strong></summary>

일반적으로 만료된 링크나 로그인 페이지를 오저장하지 않기 위한 안전장치이지만, 웹 패처 등 실제 `.html` 파일 자체가 필요한 경우 실패 카드의 **⚡ 강제 다운로드** 버튼을 누르면 해당 작업에 한해 HTML 콘텐츠 검사를 건너뛰고 정상 저장합니다.
</details>

<details>
<summary><strong>GoFile 다운로드 시 월간 무료 한도 초과(1000GB/30일) 오류가 표시됩니다.</strong></summary>

GoFile 무료 계정은 월간 전송 한도가 적용됩니다. GoFile 프리미엄/VIP 계정이 있다면 **⚙️ 설정 ➔ ☁️ 외부 플랫폼 연동**에 `GoFile API 계정 토큰`을 입력해 주세요.
</details>

<details>
<summary><strong>Google Drive 대용량 파일에서 일일 할당량 초과 오류가 발생합니다.</strong></summary>

Google Drive는 인기 파일에 24시간 다운로드 할당량을 적용합니다. **⚙️ 설정 ➔ ☁️ 외부 플랫폼 연동**에서 **Google Drive 공식 API (OAuth 2.0)**를 1회 연결해 두면 할당량 초과 시 자동으로 임시 사본 생성 ➔ 다운로드 ➔ 사본 삭제까지 처리됩니다.
</details>

---

## 🧪 개발 · 아키텍처 · 테스트

### 프로젝트 구조
```text
remote_downloader/
├── app.py                        # Flask 웹 서버, API 엔드포인트, SSE 브로드캐스트, OAuth 콜백
├── config.py                     # 설정 스키마/검증/공개 직렬화, 전역 requests 보안 프록시/SSL 훅
├── downloader/
│   ├── manager.py                # 작업 큐, 워커 풀, 다중 파일 그룹화, 재시도/이어받기 생명주기
│   ├── engine.py                 # 표준 HTTP/HTTPS 스트리밍 다운로드 엔진
│   ├── aria2_http_engine.py      # aria2c 고속 멀티 커넥션 분할 엔진
│   ├── torrent_engine.py         # BitTorrent / Magnet 엔진
│   ├── transfer_policy.py        # 작업별 전송 정책(aria2/단일연결/프록시) 결정
│   ├── error_classifier.py       # 영구 오류 / 재시도 가능 / 보조 프록시 적합 오류 분류기
│   ├── storage.py                # 원자적 JSON 파일 쓰기 및 프록시 URL 검증 유틸
│   ├── gdrive_api.py             # Google Drive 공식 OAuth 2.0 API 클라이언트
│   ├── kone_watcher.py           # 게시판 신규 게시글 자동 감시 워처
│   ├── browser_solver.py         # DrissionPage 스텔스 브라우저 세션 및 페이지 캡처
│   └── resolvers/                # 30+ 서비스별 전용 링크 리졸버 및 디스패처
├── templates/                    # Jinja2 웹 대시보드 및 로그인 페이지
├── static/                       # 대시보드 JS/CSS 및 PWA 리소스
├── extension/                    # Chrome Extension (MV3)
├── docker-compose*.yml           # 기본 / WARP / Gluetun VPN Docker Compose 구성
├── Dockerfile                    # 멀티아키텍처 Docker 이미지 빌드 정의
└── tests/                        # 오프라인 단위·회귀·헤드리스 Chrome UI DOM 테스트
```

### 테스트 및 빌드 명령
```powershell
# 전체 단위 · 회귀 · UI DOM 테스트 실행 (350+ 테스트)
.\.venv\Scripts\python.exe -m unittest discover -s tests -q

# Pyright 정적 타입 검사
.\.venv\Scripts\pyright.exe app.py config.py downloader

# 패키징 빌드 및 GitHub 릴리즈 (수동 실행)
.\.venv\Scripts\python.exe build.py --bump --release
```

- 버전별 상세 변경 이력은 [CHANGELOG.md](CHANGELOG.md)에서 확인할 수 있습니다.

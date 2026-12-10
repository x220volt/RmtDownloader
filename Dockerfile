# 원격 다운로더 (Remote Downloader) NAS / Docker 최적화 Dockerfile
FROM python:3.11-slim-bookworm

LABEL org.opencontainers.image.title="Remote Downloader" \
      org.opencontainers.image.description="Self-hosted remote download center optimized for NAS & Docker" \
      org.opencontainers.image.source="https://github.com/x220volt/RmtDownloader"

# 환경 변수 기본 설정
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Seoul \
    CONFIG_DIR=/config \
    DOWNLOAD_DIR=/downloads \
    HOME=/config \
    XDG_CACHE_HOME=/config/.cache \
    XDG_CONFIG_HOME=/config/.config \
    IS_DOCKER=1 \
    WSGI_SERVER=waitress \
    TRUST_PROXY_COUNT=1 \
    CHROME_PATH=/usr/bin/chromium \
    DISPLAY=:99 \
    PORT=7971

WORKDIR /app

# 시스템 필수 패키지 설치 (PyQt6/데스크톱 GL 의존성 제거로 경량화 + amd64/arm64 호환)
# - tini: PID 1 init 프로세스 (Chromium/aria2c 좀비 프로세스 회수 및 SIGTERM 정상 전파)
# - tzdata: TZ=Asia/Seoul 등 정확한 타임존 반영
# - aria2: 고속 멀티커넥션 분할 다운로드 및 비트토렌트 엔진
# - chromium, chromium-driver, xvfb: Cloudflare Turnstile 우회 및 웹페이지 전체 캡처
# - fonts-nanum, fonts-noto-cjk: 웹페이지 캡처 시 한글/CJK 글꼴 깨짐 방지
# - gosu: Synology/Linux NAS UID/GID 일치 및 안전한 권한 강등 실행
# - nodejs: GoFile 등 JS 기반 토큰 파싱
RUN apt-get update && apt-get install -y --no-install-recommends \
    tini \
    tzdata \
    aria2 \
    chromium \
    chromium-driver \
    xvfb \
    gosu \
    fonts-nanum \
    fonts-noto-cjk \
    nodejs \
    ca-certificates \
    curl \
    procps \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Docker 전용 경량 파이썬 의존성 설치 (PyQt6 제외, waitress 프로덕션 WSGI 포함)
COPY requirements-docker.txt /app/
RUN pip install --no-cache-dir -r requirements-docker.txt

# 애플리케이션 소스 복사
COPY . /app/

# 실행 권한 부여 및 CRLF 줄바꿈 호환성 보장
RUN chmod +x /app/docker-entrypoint.sh \
    && sed -i 's/\r$//' /app/docker-entrypoint.sh

# 영구 보존 볼륨 및 웹 서비스 포트 정의
VOLUME ["/config", "/downloads"]
EXPOSE 7971

# 컨테이너 상태 모니터링 (30초 주기 비인증 헬스체크, PORT 환경변수 반영)
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-7971}/api/health" || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/docker-entrypoint.sh"]

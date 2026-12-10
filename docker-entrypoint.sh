#!/bin/bash
set -e

PUID=${PUID:-1000}
PGID=${PGID:-1000}
UMASK=${UMASK:-022}
CONFIG_DIR=${CONFIG_DIR:-/config}
DOWNLOAD_DIR=${DOWNLOAD_DIR:-/downloads}
SKIP_CHOWN=${SKIP_CHOWN:-false}
ENABLE_XVFB=${ENABLE_XVFB:-true}
PORT=${PORT:-7971}

umask "$UMASK"

# 1. 타임존 적용 (tzdata 설치됨)
if [ -n "$TZ" ] && [ -f "/usr/share/zoneinfo/$TZ" ]; then
    ln -snf "/usr/share/zoneinfo/$TZ" /etc/localtime 2>/dev/null || true
    echo "$TZ" > /etc/timezone 2>/dev/null || true
fi

# 2. 필수 디렉터리 준비
mkdir -p "$CONFIG_DIR" "$CONFIG_DIR/.cache" "$CONFIG_DIR/.config" "$DOWNLOAD_DIR" /tmp/.X11-unix
chmod 1777 /tmp/.X11-unix 2>/dev/null || true

# 3. PUID / PGID 매핑 (Synology NAS 기본 PGID=100 users 그룹 등 기존 ID 충돌 안전 처리)
USER_NAME=""
GROUP_NAME=""
if [ "$(id -u)" = "0" ]; then
    if ! getent group "$PGID" >/dev/null 2>&1; then
        groupadd -g "$PGID" appgroup 2>/dev/null || true
    fi
    GROUP_NAME=$(getent group "$PGID" | cut -d: -f1)

    if ! getent passwd "$PUID" >/dev/null 2>&1; then
        useradd -u "$PUID" -g "$PGID" -d "$CONFIG_DIR" -s /bin/bash -M appuser 2>/dev/null || true
    fi
    USER_NAME=$(getent passwd "$PUID" | cut -d: -f1)

    if [ "${SKIP_CHOWN,,}" != "true" ] && [ "$SKIP_CHOWN" != "1" ]; then
        # /config는 설정/상태 파일만 보관하므로 소유권이 다를 때만 빠르게 보정
        CUR_CFG_OWNER=$(stat -c "%u:%g" "$CONFIG_DIR" 2>/dev/null || echo "")
        if [ "$CUR_CFG_OWNER" != "$PUID:$PGID" ]; then
            chown -R "$PUID:$PGID" "$CONFIG_DIR" 2>/dev/null || true
        else
            chown "$PUID:$PGID" "$CONFIG_DIR/.cache" "$CONFIG_DIR/.config" 2>/dev/null || true
        fi

        # [중요] /downloads는 대용량 NAS 공유폴더일 수 있으므로 절대 재귀(chown -R) 실행하지 않음!
        # 대상 UID로 쓰기 권한이 없을 때만 최상위 디렉터리 소유권 조정을 시도하고 안내 로그 출력
        if [ -n "$USER_NAME" ] && ! gosu "$USER_NAME" test -w "$DOWNLOAD_DIR" 2>/dev/null; then
            chown "$PUID:$PGID" "$DOWNLOAD_DIR" 2>/dev/null || true
            if ! gosu "$USER_NAME" test -w "$DOWNLOAD_DIR" 2>/dev/null; then
                echo "[WARNING] $DOWNLOAD_DIR 에 대한 쓰기 권한이 없습니다 (UID=$PUID, GID=$PGID)." >&2
                echo "          시놀로지 제어판 > 공유 폴더 권한 또는 docker-compose.yml의 PUID/PGID를 확인해 주세요." >&2
            fi
        fi
    fi
fi

# 4. 가상 X 디스플레이(Xvfb) 구동 (필요 시)
XVFB_PID=""
if [ "${ENABLE_XVFB,,}" != "false" ] && [ "$ENABLE_XVFB" != "0" ]; then
    export DISPLAY=:99
    rm -f /tmp/.X99-lock /tmp/.X11-unix/X99 2>/dev/null || true
    Xvfb :99 -screen 0 1280x800x24 -ac +extension RANDR >/dev/null 2>&1 &
    XVFB_PID=$!
else
    unset DISPLAY
fi

# 5. 환경 변수 정리 (non-root 실행 시 HOME=/root 쓰기 오류 방지)
export HOME="$CONFIG_DIR"
export XDG_CACHE_HOME="$CONFIG_DIR/.cache"
export XDG_CONFIG_HOME="$CONFIG_DIR/.config"
export CHROME_PATH="${CHROME_PATH:-/usr/bin/chromium}"
export IS_DOCKER=1
export CONFIG_DIR="$CONFIG_DIR"
export DOWNLOAD_DIR="$DOWNLOAD_DIR"
export PORT="$PORT"
export PYTHONUNBUFFERED=1

echo "======================================================================"
echo "🚀 Remote Downloader Starting in Docker Container"
echo "   User UID/GID  : $PUID:$PGID (${USER_NAME:-root}:${GROUP_NAME:-root})"
echo "   Timezone      : ${TZ:-UTC}"
echo "   Config Dir    : $CONFIG_DIR"
echo "   Download Dir  : $DOWNLOAD_DIR"
echo "   Port / WSGI   : $PORT (${WSGI_SERVER:-waitress})"
echo "   Public URL    : ${PUBLIC_URL:-(auto)}"
echo "   Display (Xvfb): ${DISPLAY:-disabled}"
echo "   Chrome Path   : $CHROME_PATH"
echo "======================================================================"

# 6. 우아한 종료(Graceful Shutdown) 시그널 전파:
# tini(PID 1) -> entrypoint -> python(SIGTERM으로 jobs.json 안전 저장) -> Xvfb 정리
APP_PID=""
shutdown_handler() {
    if [ -n "$APP_PID" ]; then
        kill -TERM "$APP_PID" 2>/dev/null || true
        wait "$APP_PID" 2>/dev/null || true
    fi
    if [ -n "$XVFB_PID" ]; then
        kill -TERM "$XVFB_PID" 2>/dev/null || true
        wait "$XVFB_PID" 2>/dev/null || true
    fi
    exit 0
}
trap shutdown_handler INT TERM

if [ "$(id -u)" = "0" ] && [ -n "$USER_NAME" ]; then
    gosu "$USER_NAME" python app.py "$@" &
    APP_PID=$!
else
    python app.py "$@" &
    APP_PID=$!
fi

wait "$APP_PID"
EXIT_CODE=$?
if [ -n "$XVFB_PID" ]; then
    kill -TERM "$XVFB_PID" 2>/dev/null || true
fi
exit "$EXIT_CODE"

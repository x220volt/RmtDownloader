"""Windows 시스템 트레이 상주 UI 모듈 (PyQt6).

Docker/Linux 또는 PyQt6 미설치 환경에서는 import되지 않거나 False를 반환하며,
Windows 데스크톱 환경에서만 트레이 아이콘·컨텍스트 메뉴·로그 열기·자동 실행 토글을 제공합니다.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

logger = logging.getLogger("remote_downloader.tray")

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_NAME = "RemoteDownloader"


def _resolve_icon_path() -> Path | None:
    """트레이 아이콘 PNG 경로를 탐색합니다 (PyInstaller _MEIPASS 호환)."""
    bases: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bases.append(Path(meipass))
    bases.append(Path(__file__).resolve().parent)

    for base in bases:
        for rel in (
            Path("extension") / "icons" / "icon128.png",
            Path("extension") / "icons" / "icon48.png",
            Path("static") / "icons" / "icon-192.png",
        ):
            p = base / rel
            if p.exists():
                return p
    return None


def _get_autostart_command() -> str:
    """Windows 시작프로그램에 등록할 실행 명령을 반환합니다 (트레이 최소화 시작)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    app_py = Path(__file__).resolve().parent / "app.py"
    return f'"{sys.executable}" "{app_py}" --minimized'


def is_windows_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_REG_NAME)
            return bool(str(val or "").strip())
    except OSError:
        return False


def set_windows_autostart(enabled: bool) -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Windows 환경에서만 지원됩니다."
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(
                    key, RUN_REG_NAME, 0, winreg.REG_SZ, _get_autostart_command()
                )
                return True, "Windows 시작 시 자동 실행이 활성화되었습니다."
            try:
                winreg.DeleteValue(key, RUN_REG_NAME)
            except FileNotFoundError:
                pass
            return True, "Windows 시작 시 자동 실행이 해제되었습니다."
    except OSError as e:
        return False, f"시작프로그램 설정 변경 실패: {e}"


def _open_path_in_explorer(path_str: str) -> None:
    try:
        target = Path(path_str)
        if not target.exists():
            target.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(target)])
    except Exception as e:
        logger.warning("폴더 열기 실패 (%s): %s", path_str, e)


def _open_log_file(log_file: Path) -> None:
    try:
        if not log_file.exists():
            log_file.parent.mkdir(parents=True, exist_ok=True)
            log_file.write_text("", encoding="utf-8")
        if sys.platform == "win32":
            os.startfile(str(log_file))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(log_file)])
    except Exception as e:
        logger.warning("로그 파일 열기 실패 (%s): %s", log_file, e)


def open_desktop_gui_window(
    port: int,
    desktop_token: str = "",
    profile_dir: Path | None = None,
) -> bool:
    """주소창·탭이 없는 독립 데스크톱 앱 창(Edge/Chrome --app 모드)으로 전체 GUI를 엽니다."""
    target_url = (
        f"http://127.0.0.1:{port}/desktop/login?token={desktop_token}"
        if desktop_token
        else f"http://127.0.0.1:{port}"
    )
    browser_path = None
    try:
        from downloader.browser_solver import find_browser_path

        browser_path = find_browser_path()
    except Exception:
        browser_path = None

    if browser_path and Path(browser_path).exists():
        cmd = [
            browser_path,
            f"--app={target_url}",
            "--window-size=1260,860",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if profile_dir is not None:
            try:
                profile_dir.mkdir(parents=True, exist_ok=True)
                cmd.append(f"--user-data-dir={profile_dir}")
            except Exception:
                pass
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(cmd, creationflags=creationflags)
            return True
        except Exception as e:
            logger.warning("데스크톱 GUI 앱 창 실행 실패, 기본 브라우저로 전환합니다: %s", e)

    webbrowser.open(target_url)
    return False


def _wait_and_open_desktop_gui(
    port: int, desktop_token: str, profile_dir: Path | None
) -> None:
    """로컬 웹 서버가 준비될 때까지 잠시 대기한 뒤 데스크톱 GUI 창을 자동으로 엽니다."""
    health_url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.time() + 8.0
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.2)
    open_desktop_gui_window(port, desktop_token=desktop_token, profile_dir=profile_dir)


def run_tray_server(
    *,
    server_target: Callable[[], None],
    app_version: str,
    port: int,
    local_ips: list[str],
    download_dir_getter: Callable[[], str],
    shutdown_callback: Callable[[], None],
    log_file: Path,
    download_manager: object = None,
    watcher_plugin_manager: object = None,
    on_settings_saved: Callable[[dict], None] | None = None,
    desktop_token: str = "",
    profile_dir: Path | None = None,
    start_minimized: bool = False,
) -> bool:
    """PyQt6 시스템 트레이 아이콘을 띄우고 백그라운드 스레드에서 웹 서버를 실행합니다.

    트레이 실행이 불가능한 환경이면 False를 반환해 호출자가 콘솔 모드로 폴백할 수 있게 합니다.
    """
    if sys.platform != "win32":
        return False
    try:
        from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
        from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
    except Exception as e:
        logger.warning("PyQt6 트레이 모듈 로드 실패, 콘솔 모드로 전환합니다: %s", e)
        return False

    qt_app = QApplication.instance()
    if qt_app is None:
        qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        logger.warning("시스템 트레이를 사용할 수 없어 콘솔 모드로 전환합니다.")
        return False

    # 웹 서버를 백그라운드 데몬 스레드에서 실행
    server_thread = threading.Thread(
        target=server_target,
        name="WebServerThread",
        daemon=True,
    )
    server_thread.start()

    # 트레이 아이콘 생성
    icon_path = _resolve_icon_path()
    if icon_path is not None:
        tray_icon = QIcon(str(icon_path))
    else:
        pm = QPixmap(64, 64)
        pm.fill(QColor("#4f46e5"))
        painter = QPainter(pm)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(pm.rect(), 0x0084, "RD")
        painter.end()
        tray_icon = QIcon(pm)

    local_url = f"http://127.0.0.1:{port}"
    lan_ip = local_ips[0] if local_ips else "127.0.0.1"
    lan_url = f"http://{lan_ip}:{port}"

    tray = QSystemTrayIcon(tray_icon, qt_app)
    tray.setToolTip(f"Remote Downloader v{app_version}\n{lan_url}")

    # 순수 PyQt6 네이티브 메인 데스크톱 윈도우 생성
    main_window = None
    try:
        from desktop_gui import RemoteDownloaderWindow

        main_window = RemoteDownloaderWindow(
            app_version=app_version,
            port=port,
            local_ips=local_ips,
            download_manager=download_manager,
            watcher_plugin_manager=watcher_plugin_manager,
            icon=tray_icon,
            on_hide_to_tray=lambda: tray.showMessage(
                f"Remote Downloader v{app_version}",
                "창을 닫아도 트레이에서 서버가 계속 실행됩니다. 아이콘을 클릭하면 다시 열립니다.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            ),
            on_settings_saved=on_settings_saved,
            log_file=log_file,
        )
    except Exception as gui_err:
        logger.warning("네이티브 PyQt6 메인 창 초기화 실패: %s", gui_err)

    def _open_native_or_fallback() -> None:
        if main_window is not None:
            main_window.show_and_focus()
        else:
            open_desktop_gui_window(
                port, desktop_token=desktop_token, profile_dir=profile_dir
            )

    menu = QMenu()

    title_action = QAction(f"Remote Downloader v{app_version} (:{port})", menu)
    title_action.setEnabled(False)
    menu.addAction(title_action)
    menu.addSeparator()

    open_gui_action = QAction("🖥️ 데스크톱 앱 열기", menu)
    font = open_gui_action.font()
    font.setBold(True)
    open_gui_action.setFont(font)
    open_gui_action.triggered.connect(_open_native_or_fallback)
    menu.addAction(open_gui_action)

    open_web_action = QAction(f"🌐 웹 대시보드 열기 (localhost:{port})", menu)
    open_web_action.triggered.connect(lambda: webbrowser.open(local_url))
    menu.addAction(open_web_action)

    open_dir_action = QAction("📂 다운로드 폴더 열기", menu)
    open_dir_action.triggered.connect(
        lambda: _open_path_in_explorer(download_dir_getter())
    )
    menu.addAction(open_dir_action)

    copy_url_action = QAction(f"📋 접속 주소 복사 ({lan_url})", menu)

    def _copy_lan_url() -> None:
        cb = qt_app.clipboard()
        if cb is not None:
            cb.setText(lan_url)
        tray.showMessage(
            "접속 주소 복사됨",
            f"{lan_url} 주소가 클립보드에 복사되었습니다.",
            QSystemTrayIcon.MessageIcon.Information,
            2500,
        )

    copy_url_action.triggered.connect(_copy_lan_url)
    menu.addAction(copy_url_action)

    open_log_action = QAction("📄 서버 로그 보기", menu)
    open_log_action.triggered.connect(lambda: _open_log_file(log_file))
    menu.addAction(open_log_action)

    menu.addSeparator()

    autostart_action = QAction("🚀 Windows 시작 시 자동 실행", menu)
    autostart_action.setCheckable(True)
    autostart_action.setChecked(is_windows_autostart_enabled())

    def _toggle_autostart(checked: bool) -> None:
        ok, msg = set_windows_autostart(checked)
        if not ok:
            autostart_action.setChecked(is_windows_autostart_enabled())
        tray.showMessage(
            "시작프로그램 설정",
            msg,
            QSystemTrayIcon.MessageIcon.Information if ok else QSystemTrayIcon.MessageIcon.Warning,
            2500,
        )

    autostart_action.triggered.connect(_toggle_autostart)
    menu.addAction(autostart_action)

    menu.addSeparator()

    quit_action = QAction("❌ 서버 종료", menu)

    def _quit_app() -> None:
        if main_window is not None:
            try:
                main_window.prepare_force_quit()
                main_window.close()
            except Exception:
                pass
        try:
            tray.hide()
        except Exception:
            pass
        try:
            shutdown_callback()
        except Exception as e:
            logger.warning("종료 콜백 오류: %s", e)
        qt_app.quit()

    quit_action.triggered.connect(_quit_app)
    menu.addAction(quit_action)

    tray.setContextMenu(menu)

    def _on_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            _open_native_or_fallback()

    tray.activated.connect(_on_activated)
    tray.show()

    if not start_minimized:
        if main_window is not None:
            main_window.show_and_focus()
        else:
            threading.Thread(
                target=_wait_and_open_desktop_gui,
                args=(port, desktop_token, profile_dir),
                name="DesktopGuiLauncher",
                daemon=True,
            ).start()

    tray.showMessage(
        f"Remote Downloader v{app_version} 실행 중",
        f"트레이에서 상주 실행 중입니다. 클릭하면 데스크톱 앱이 열립니다.\n원격 접속: {lan_url}",
        QSystemTrayIcon.MessageIcon.Information,
        3000,
    )

    qt_app.exec()
    os._exit(0)

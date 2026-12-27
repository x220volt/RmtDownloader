"""Remote Downloader 순수 PyQt6 네이티브 Windows 데스크톱 GUI 애플리케이션.

외부 브라우저(Chrome/Edge)를 띄우지 않고 단일 프로세스 네이티브 Qt 창으로
다운로드 추가·실시간 진행률·다중 파일 그룹·검색/필터·일괄 재시도·환경설정·
JSON 자동 감시 플러그인 관리까지 모든 핵심 기능을 직접 수행합니다.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import APP_VERSION, CONFIG_DIR, generate_api_token, load_settings, save_settings
from downloader.engine import format_bytes
from downloader.url_helper import parse_download_candidates

logger = logging.getLogger("remote_downloader.desktop_gui")

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0b1120;
    color: #e2e8f0;
    font-family: "Malgun Gothic", "Segoe UI", sans-serif;
    font-size: 9.5pt;
}
QWidget {
    color: #e2e8f0;
}
QFrame#card, QGroupBox {
    background-color: #111827;
    border: 1px solid #1f2937;
    border-radius: 8px;
}
QGroupBox {
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #93c5fd;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 8px;
    color: #f8fafc;
    selection-background-color: #4f46e5;
}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #6366f1;
}
QPushButton {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
    color: #e2e8f0;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton:disabled {
    color: #64748b;
    background-color: #0f172a;
    border-color: #1e293b;
}
QPushButton#primaryBtn {
    background-color: #4f46e5;
    border-color: #6366f1;
    color: #ffffff;
}
QPushButton#primaryBtn:hover {
    background-color: #4338ca;
}
QPushButton#dangerBtn {
    color: #fca5a5;
    border-color: #7f1d1d;
}
QPushButton#dangerBtn:hover {
    background-color: #450a0a;
}
QPushButton[tabActive="true"] {
    background-color: #312e81;
    border-color: #6366f1;
    color: #ffffff;
}
QTreeWidget, QListWidget {
    background-color: #0f172a;
    border: 1px solid #1e293b;
    border-radius: 6px;
    alternate-background-color: #131c31;
    outline: 0;
}
QTreeWidget::item, QListWidget::item {
    padding: 5px 4px;
    border-bottom: 1px solid #1e293b;
}
QTreeWidget::item:selected, QListWidget::item:selected {
    background-color: #1e3a8a;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #111827;
    color: #94a3b8;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}
QProgressBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 4px;
    text-align: center;
    color: #f8fafc;
    font-size: 8.5pt;
    min-height: 16px;
    max-height: 16px;
}
QProgressBar::chunk {
    background-color: #6366f1;
    border-radius: 3px;
}
QStatusBar {
    background-color: #0f172a;
    border-top: 1px solid #1e293b;
    color: #94a3b8;
}
QScrollArea {
    border: none;
    background: transparent;
}
QFrame#pluginHeaderCard {
    background-color: #111827;
    border: 1px solid #26354d;
    border-radius: 8px;
}
QTabWidget::pane {
    border: 1px solid #1f2937;
    border-radius: 6px;
    background-color: #0d1424;
    top: -1px;
}
QTabBar::tab {
    background-color: #111827;
    color: #94a3b8;
    border: 1px solid #1f2937;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 16px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1e293b;
    color: #f8fafc;
    border-color: #38bdf8;
}
QTabBar::tab:hover:!selected {
    background-color: #172033;
    color: #e2e8f0;
}
QLabel#fieldLabel {
    color: #cbd5e1;
    font-weight: 600;
    font-size: 9pt;
}
"""


def _open_folder(path_str: str) -> None:
    if not path_str:
        return
    try:
        p = Path(path_str)
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(p))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception as e:
        logger.warning("폴더 열기 실패 (%s): %s", path_str, e)


def _status_korean(status: str, job: dict[str, Any] | None = None) -> tuple[str, str]:
    opts = (job or {}).get("options") or {}
    if status == "paused" and opts.get("awaiting_size_approval"):
        return "🛡️ 승인 대기", "#f59e0b"
    mapping = {
        "queued": ("⏳ 대기 중", "#94a3b8"),
        "resolving": ("🔎 분석 중", "#38bdf8"),
        "downloading": ("⬇️ 다운로드 중", "#60a5fa"),
        "paused": ("⏸ 일시정지", "#f59e0b"),
        "completed": ("✅ 완료", "#34d399"),
        "failed": ("❌ 실패", "#f87171"),
        "cancelled": ("🚫 취소됨", "#94a3b8"),
    }
    return mapping.get(status, (status, "#cbd5e1"))


class PluginEditorDialog(QDialog):
    """JSON 자동 감시 플러그인 직접 작성 · 템플릿 불러오기 · 드라이런 테스트 다이얼로그."""

    _test_done_signal = pyqtSignal(dict)

    def __init__(self, parent: QWidget | None, watcher_plugin_manager: Any):
        super().__init__(parent)
        self.watcher_plugin_manager = watcher_plugin_manager
        self.installed_plugin_id: str | None = None
        self.setWindowTitle("✏️ JSON 플러그인 작성 & 테스트")
        self.resize(740, 600)
        self.setStyleSheet(DARK_STYLESHEET)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        tpl_row = QHBoxLayout()
        tpl_row.addWidget(QLabel("📦 레퍼런스 템플릿:"))
        self.cb_tpl = QComboBox()
        self.cb_tpl.addItem("-- 템플릿 선택하여 불러오기 --", None)
        for tpl in (watcher_plugin_manager.list_templates() if watcher_plugin_manager else []):
            self.cb_tpl.addItem(f"{tpl.get('name', tpl['id'])} ({tpl['id']})", tpl.get("manifest"))
        self.cb_tpl.currentIndexChanged.connect(self._on_template_picked)
        tpl_row.addWidget(self.cb_tpl, 1)
        lay.addLayout(tpl_row)

        self.ed_json = QPlainTextEdit()
        self.ed_json.setStyleSheet("font-family: Consolas, 'Courier New', monospace; font-size: 9pt;")
        self.ed_json.setPlaceholderText('{ "id": "my_board", "name": "내 게시판 감시", ... }')
        lay.addWidget(self.ed_json, 2)

        test_row = QHBoxLayout()
        self.ed_test_url = QLineEdit()
        self.ed_test_url.setPlaceholderText("(선택) 테스트용 게시판/피드 URL")
        self.btn_test = QPushButton("🧪 테스트 실행")
        self.btn_test.clicked.connect(self._run_dry_test)
        self.btn_install = QPushButton("💾 플러그인 설치")
        self.btn_install.setObjectName("primaryBtn")
        self.btn_install.clicked.connect(self._install)
        test_row.addWidget(self.ed_test_url, 1)
        test_row.addWidget(self.btn_test)
        test_row.addWidget(self.btn_install)
        lay.addLayout(test_row)

        self.ed_result = QPlainTextEdit()
        self.ed_result.setReadOnly(True)
        self.ed_result.setMaximumHeight(150)
        self.ed_result.setPlaceholderText("🧪 테스트 실행 결과가 여기에 표시됩니다.")
        lay.addWidget(self.ed_result, 1)

        self._test_done_signal.connect(self._on_test_done)

    def _on_template_picked(self) -> None:
        manifest = self.cb_tpl.currentData()
        if isinstance(manifest, dict):
            self.ed_json.setPlainText(json.dumps(manifest, indent=2, ensure_ascii=False))

    def _run_dry_test(self) -> None:
        try:
            manifest = json.loads(self.ed_json.toPlainText().strip())
        except Exception as e:
            self.ed_result.setPlainText(f"❌ JSON 문법 오류: {e}")
            return
        override = {"board_url": self.ed_test_url.text().strip()} if self.ed_test_url.text().strip() else None
        self.btn_test.setEnabled(False)
        self.ed_result.setPlainText("⏳ 게시글 목록을 조회하는 중...")

        def _worker() -> None:
            res = self.watcher_plugin_manager.test_plugin_manifest(manifest, config_override=override)
            self._test_done_signal.emit(res)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_test_done(self, res: dict[str, Any]) -> None:
        self.btn_test.setEnabled(True)
        if not res.get("success"):
            self.ed_result.setPlainText(f"❌ {res.get('error') or '테스트 실패'}")
            return
        lines = [f"✅ 파싱 성공 (총 {res.get('total_posts', 0)}건 감지, 상위 {len(res.get('posts') or [])}건 미리보기)"]
        for p in res.get("posts") or []:
            notice_tag = " [공지]" if p.get("is_notice") else ""
            lines.append(f"  [{p.get('id')}]{notice_tag} {p.get('title')} -> {p.get('url')}")
        self.ed_result.setPlainText("\n".join(lines))

    def _install(self) -> None:
        try:
            manifest = json.loads(self.ed_json.toPlainText().strip())
        except Exception as e:
            QMessageBox.critical(self, "JSON 문법 오류", str(e))
            return
        override = {"board_url": self.ed_test_url.text().strip()} if self.ed_test_url.text().strip() else None
        res = self.watcher_plugin_manager.install_plugin(manifest, initial_config=override)
        if res.get("success"):
            self.installed_plugin_id = str(res.get("plugin_id") or "")
            QMessageBox.information(self, "설치 완료", str(res.get("message") or "설치되었습니다."))
            self.accept()
        else:
            QMessageBox.warning(self, "설치 실패", str(res.get("error") or "오류"))


class SettingsDialog(QDialog):
    """네이티브 2-Pane 환경설정 & JSON 자동 감시 플러그인 관리 다이얼로그."""

    _bg_result_signal = pyqtSignal(str, bool, str, bool)  # title, ok, msg, refresh_plugins

    def __init__(
        self,
        parent: QWidget | None,
        download_manager: Any,
        watcher_plugin_manager: Any,
        on_settings_saved: Callable[[dict[str, Any]], None] | None = None,
        log_file: Path | None = None,
    ):
        super().__init__(parent)
        self.download_manager = download_manager
        self.watcher_plugin_manager = watcher_plugin_manager
        self.on_settings_saved = on_settings_saved
        self.log_file = log_file or (CONFIG_DIR / "remote_downloader.log")
        self._selected_plugin_id: str | None = None
        self._plugin_field_widgets: dict[str, QWidget] = {}

        self.setWindowTitle("⚙️ Remote Downloader 환경설정")
        self.resize(1100, 740)
        self.setMinimumSize(940, 640)
        self.setStyleSheet(DARK_STYLESHEET)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        body = QHBoxLayout()
        body.setSpacing(12)

        # 좌측 사이드바 메뉴
        self.nav_list = QListWidget()
        self.nav_list.setFixedWidth(195)
        for label in (
            "📁 일반 & 저장",
            "☁️ 클라우드 & 암호",
            "🤖 자동화 감시 플러그인",
            "🔒 보안 & 프록시",
            "🚀 시스템 & 로그",
        ):
            self.nav_list.addItem(QListWidgetItem(label))
        self.nav_list.setCurrentRow(0)
        body.addWidget(self.nav_list)

        # 우측 페이지 스택
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_general_page())
        self.pages.addWidget(self._build_cloud_page())
        self.pages.addWidget(self._build_plugins_page())
        self.pages.addWidget(self._build_security_page())
        self.pages.addWidget(self._build_system_page())
        body.addWidget(self.pages, 1)

        self.nav_list.currentRowChanged.connect(self.pages.setCurrentIndex)
        root.addLayout(body, 1)

        # 하단 저장/닫기 버튼
        footer = QHBoxLayout()
        footer.addStretch(1)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.reject)
        save_btn = QPushButton("💾 전역 설정 저장")
        save_btn.setObjectName("primaryBtn")
        save_btn.clicked.connect(self._save_global_settings)
        footer.addWidget(close_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

        self._plugin_was_checking: dict[str, bool] = {}
        self._load_global_settings()
        self._refresh_plugins_list()
        self._bg_result_signal.connect(self._on_bg_result)

        # 자동 감시 탭이 열려 있을 때 1초마다 카운트다운·실시간 스캔 진행 상태를 자동 갱신
        self._plugin_live_timer = QTimer(self)
        self._plugin_live_timer.setInterval(1000)
        self._plugin_live_timer.timeout.connect(self._tick_plugin_live_status)
        self._plugin_live_timer.start()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            self._plugin_live_timer.stop()
        except Exception:
            pass
        super().closeEvent(event)

    def _on_bg_result(self, title: str, ok: bool, msg: str, refresh_plugins: bool) -> None:
        if refresh_plugins:
            self._refresh_plugins_list()
        if ok:
            QMessageBox.information(self, title, msg)
        else:
            QMessageBox.warning(self, title, msg)

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(inner)
        return sa

    def _build_general_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        g1 = QGroupBox("📂 저장 경로 & 서버 기본 설정")
        f1 = QFormLayout(g1)

        dir_row = QHBoxLayout()
        self.ed_download_dir = QLineEdit()
        btn_browse = QPushButton("찾아보기...")
        btn_browse.clicked.connect(self._browse_download_dir)
        dir_row.addWidget(self.ed_download_dir, 1)
        dir_row.addWidget(btn_browse)
        f1.addRow("다운로드 저장 경로:", dir_row)

        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        f1.addRow("서버 포트 (재시작 시 적용):", self.sp_port)

        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 10)
        f1.addRow("동시 다운로드 개수:", self.sp_workers)

        self.cb_subfolder_rule = QComboBox()
        self.cb_subfolder_rule.addItem("게시글/패키지명 우선 (기본)", "package_or_title")
        self.cb_subfolder_rule.addItem("날짜별 (YYYY-MM-DD)", "date")
        self.cb_subfolder_rule.addItem("서비스별", "service")
        self.cb_subfolder_rule.addItem("단일 폴더에 모두 저장", "none")
        f1.addRow("자동 폴더 분류 규칙:", self.cb_subfolder_rule)

        self.sp_auto_max_gb = QSpinBox()
        self.sp_auto_max_gb.setRange(0, 10000)
        self.sp_auto_max_gb.setSuffix(" GB (0 = 제한 없음)")
        f1.addRow("🛡️ 자동 다운로드 용량 승인 기준:", self.sp_auto_max_gb)
        lay.addWidget(g1)

        g2 = QGroupBox("⚡ 다운로드 동작 & 엔진 옵션")
        v2 = QVBoxLayout(g2)
        self.chk_auto_subfolder = QCheckBox("게시글/패키지별 서브폴더 자동 생성")
        self.chk_dup = QCheckBox("다운로드 링크 중복 체크 (이미 완료/진행 중인 링크 제외)")
        self.chk_capture = QCheckBox("📸 원본 페이지 전체 스크린샷 함께 저장 (.png)")
        self.chk_save_url = QCheckBox("🔗 다운로드 출처 바로가기(.url) 함께 저장")
        self.chk_ignore_ssl = QCheckBox("🔓 SSL 인증서 오류 무시 (사설 인증서 등)")
        self.chk_allow_html = QCheckBox("📄 HTML 파일 다운로드 허용 (웹 패처 .html 등)")
        self.chk_aria2 = QCheckBox("⚡ aria2c 고속 분할 다운로드 가속 (HTTP/HTTPS)")
        for cb in (
            self.chk_auto_subfolder,
            self.chk_dup,
            self.chk_capture,
            self.chk_save_url,
            self.chk_ignore_ssl,
            self.chk_allow_html,
            self.chk_aria2,
        ):
            v2.addWidget(cb)

        split_row = QHBoxLayout()
        split_row.addWidget(QLabel("aria2c 분할 연결 수:"))
        self.sp_aria2_split = QSpinBox()
        self.sp_aria2_split.setRange(1, 16)
        split_row.addWidget(self.sp_aria2_split)
        split_row.addStretch(1)
        v2.addLayout(split_row)
        lay.addWidget(g2)
        lay.addStretch(1)
        return self._wrap_scroll(w)

    def _build_cloud_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        g_pw = QGroupBox("🔑 공통 공유 암호 자동 대입")
        v_pw = QVBoxLayout(g_pw)
        self.ed_auto_passwords = QPlainTextEdit()
        self.ed_auto_passwords.setMaximumHeight(68)
        self.ed_auto_passwords.setPlaceholderText("쉼표 또는 줄바꿈으로 구분 (예: 1234, abcd, 2026)")
        v_pw.addWidget(self.ed_auto_passwords)
        lay.addWidget(g_pw)

        g_tb = QGroupBox("☁️ TeraBox 설정")
        f_tb = QFormLayout(g_tb)
        self.cb_tb_mode = QComboBox()
        self.cb_tb_mode.addItem("📥 PC로 직접 다운로드", "download")
        self.cb_tb_mode.addItem("☁️ 내 테라박스 클라우드에 저장", "save")
        f_tb.addRow("기본 처리 방식:", self.cb_tb_mode)
        self.ed_tb_path = QLineEdit()
        self.ed_tb_path.setPlaceholderText("/")
        f_tb.addRow("클라우드 저장 경로:", self.ed_tb_path)
        self.ed_tb_cookie = QLineEdit()
        self.ed_tb_cookie.setPlaceholderText("개발자 도구 Request Headers → cookie 전체 붙여넣기")
        f_tb.addRow("TeraBox 전체 쿠키:", self.ed_tb_cookie)
        lay.addWidget(g_tb)

        g_other = QGroupBox("🌐 GoFile / 네이버 카페 / Google Drive")
        f_o = QFormLayout(g_other)
        self.ed_gofile_token = QLineEdit()
        self.ed_gofile_token.setPlaceholderText("GoFile 프리미엄 토큰 (선택)")
        f_o.addRow("GoFile 토큰:", self.ed_gofile_token)
        self.ed_nid_aut = QLineEdit()
        self.ed_nid_aut.setEchoMode(QLineEdit.EchoMode.Password)
        f_o.addRow("네이버 NID_AUT:", self.ed_nid_aut)
        self.ed_nid_ses = QLineEdit()
        self.ed_nid_ses.setEchoMode(QLineEdit.EchoMode.Password)
        f_o.addRow("네이버 NID_SES:", self.ed_nid_ses)
        self.ed_gdrive_cid = QLineEdit()
        self.ed_gdrive_cid.setPlaceholderText("Google Cloud OAuth 2.0 Client ID (선택)")
        f_o.addRow("Google Client ID:", self.ed_gdrive_cid)
        self.ed_gdrive_csec = QLineEdit()
        self.ed_gdrive_csec.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_gdrive_csec.setPlaceholderText("Google Cloud OAuth 2.0 Client Secret (선택)")
        f_o.addRow("Google Client Secret:", self.ed_gdrive_csec)
        self.chk_gdrive_copy = QCheckBox("Google Drive 할당량 초과 시 임시 사본 자동 우회")
        self.chk_gdrive_del = QCheckBox("완료 후 Google Drive 임시 사본 자동 삭제")
        f_o.addRow("", self.chk_gdrive_copy)
        f_o.addRow("", self.chk_gdrive_del)
        gd_row = QHBoxLayout()
        btn_gd_connect = QPushButton("🔗 Google 계정 연결 (브라우저)")
        btn_gd_connect.clicked.connect(self._open_gdrive_oauth_in_browser)
        btn_gd_disc = QPushButton("🔌 연결 해제")
        btn_gd_disc.clicked.connect(self._disconnect_gdrive_oauth)
        gd_row.addWidget(btn_gd_connect)
        gd_row.addWidget(btn_gd_disc)
        gd_row.addStretch(1)
        f_o.addRow("Google OAuth:", gd_row)
        lay.addWidget(g_other)
        lay.addStretch(1)
        return self._wrap_scroll(w)

    def _build_plugins_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(6)

        # --- 좌측: 전체 플러그인 목록 & 설치 전용 패널 ---
        left_panel = QWidget()
        llay = QVBoxLayout(left_panel)
        llay.setContentsMargins(0, 0, 4, 0)
        llay.setSpacing(8)

        left_hdr = QHBoxLayout()
        self.plugin_list_title_lbl = QLabel("🤖 설치된 플러그인 (0)")
        self.plugin_list_title_lbl.setStyleSheet("font-weight: 700; color: #93c5fd;")
        btn_refresh_plugins = QPushButton("🔄")
        btn_refresh_plugins.setToolTip("플러그인 목록 새로고침")
        btn_refresh_plugins.setFixedWidth(34)
        btn_refresh_plugins.clicked.connect(self._refresh_plugins_list)
        left_hdr.addWidget(self.plugin_list_title_lbl, 1)
        left_hdr.addWidget(btn_refresh_plugins)
        llay.addLayout(left_hdr)

        install_row = QHBoxLayout()
        install_row.setSpacing(6)
        btn_install = QPushButton("📂 JSON 설치")
        btn_install.setObjectName("primaryBtn")
        btn_install.clicked.connect(self._install_plugin_from_file)
        btn_editor = QPushButton("✏️ 작성/테스트")
        btn_editor.clicked.connect(self._open_plugin_editor)
        install_row.addWidget(btn_install, 1)
        install_row.addWidget(btn_editor, 1)
        llay.addLayout(install_row)

        self.plugin_list = QListWidget()
        self.plugin_list.setMinimumWidth(235)
        self.plugin_list.currentRowChanged.connect(self._on_plugin_selected)
        llay.addWidget(self.plugin_list, 1)

        splitter.addWidget(left_panel)

        # --- 우측: 선택한 개별 플러그인 전용 워크스페이스 ---
        self.plugin_detail_stack = QStackedWidget()

        # Page 0: 선택된 플러그인 없음 (안내 화면)
        empty_page = QFrame()
        empty_page.setObjectName("card")
        elay = QVBoxLayout(empty_page)
        elay.addStretch(1)
        empty_lbl = QLabel(
            "🤖 좌측 목록에서 플러그인을 선택하세요.\n\n"
            "설치된 플러그인이 없다면 좌측의 [📂 JSON 설치] 또는\n"
            "[✏️ 작성/테스트] 버튼으로 새 감시 플러그인을 추가할 수 있습니다."
        )
        empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lbl.setStyleSheet("color: #94a3b8; font-size: 10pt; line-height: 1.6;")
        empty_lbl.setWordWrap(True)
        elay.addWidget(empty_lbl)
        elay.addStretch(1)
        self.plugin_detail_stack.addWidget(empty_page)

        # Page 1: 선택된 개별 플러그인 상세 (헤더 카드 + 개별 액션 + 설정/이력 탭)
        detail_page = QWidget()
        rlay = QVBoxLayout(detail_page)
        rlay.setContentsMargins(6, 0, 0, 0)
        rlay.setSpacing(10)

        # 개별 플러그인 헤더 카드
        hdr_card = QFrame()
        hdr_card.setObjectName("pluginHeaderCard")
        hlay = QVBoxLayout(hdr_card)
        hlay.setContentsMargins(12, 10, 12, 10)
        hlay.setSpacing(8)

        title_row = QHBoxLayout()
        self.plugin_header_lbl = QLabel("플러그인 이름")
        self.plugin_header_lbl.setStyleSheet("font-size: 11pt; font-weight: 700; color: #38bdf8;")
        self.chk_plugin_enabled = QCheckBox("자동 감시 켜기")
        self.chk_plugin_enabled.setStyleSheet("font-weight: 700; color: #86efac;")
        self.chk_plugin_enabled.setToolTip("체크/해제 즉시 자동 감시가 켜지거나 꺼집니다.")
        self.chk_plugin_enabled.toggled.connect(self._on_plugin_enabled_toggled)
        title_row.addWidget(self.plugin_header_lbl, 1)
        title_row.addWidget(self.chk_plugin_enabled)
        hlay.addLayout(title_row)

        # 실시간 상태 / 카운트다운 / 진행 표시 배너
        self.plugin_live_banner = QLabel("⏸ 감시 꺼짐")
        self.plugin_live_banner.setWordWrap(True)
        self.plugin_live_banner.setStyleSheet(
            "background: #0f172a; border: 1px solid #1e293b; border-radius: 6px; "
            "padding: 6px 10px; color: #e2e8f0; font-size: 9pt; font-weight: 600;"
        )
        hlay.addWidget(self.plugin_live_banner)

        self.plugin_status_lbl = QLabel("")
        self.plugin_status_lbl.setWordWrap(True)
        self.plugin_status_lbl.setStyleSheet("color: #94a3b8; font-size: 8.6pt;")
        hlay.addWidget(self.plugin_status_lbl)

        # 이 플러그인 전용 개별 제어 버튼 바
        action_bar = QHBoxLayout()
        action_bar.setSpacing(6)
        self.btn_plugin_check = QPushButton("⚡ 지금 확인")
        self.btn_plugin_check.setToolTip("이 플러그인의 새 글을 지금 즉시 확인합니다.")
        self.btn_plugin_check.clicked.connect(self._check_selected_plugin)

        self.chk_plugin_dry_run = QCheckBox("🧪 드라이런")
        self.chk_plugin_dry_run.setToolTip(
            "체크하면 실제 다운로드를 시작하지 않고 새 글·링크 후보만 미리 확인합니다.\n"
            "(자동 감시가 비활성화된 플러그인은 안전을 위해 기본 체크됩니다.)"
        )
        self.chk_plugin_dry_run.setStyleSheet("color: #fcd34d; font-weight: 600;")

        self.btn_plugin_rescan = QPushButton("🔁 최신 글 재스캔")
        self.btn_plugin_rescan.setToolTip("이 플러그인의 최신 글을 처음부터 다시 스캔합니다.")
        self.btn_plugin_rescan.clicked.connect(lambda: self._reset_selected_plugin(True))

        self.btn_plugin_reset = QPushButton("📌 기준점 재설정")
        self.btn_plugin_reset.setToolTip("현재 최신 글을 기준점으로 재설정합니다 (이후 새 글부터 수집).")
        self.btn_plugin_reset.clicked.connect(lambda: self._reset_selected_plugin(False))

        self.btn_plugin_export = QPushButton("⬇ 내보내기")
        self.btn_plugin_export.setToolTip("이 플러그인의 JSON 파일을 내보냅니다.")
        self.btn_plugin_export.clicked.connect(self._export_selected_plugin)

        self.btn_plugin_del = QPushButton("🗑 삭제")
        self.btn_plugin_del.setObjectName("dangerBtn")
        self.btn_plugin_del.setToolTip("이 플러그인을 삭제합니다.")
        self.btn_plugin_del.clicked.connect(self._delete_selected_plugin)

        for b in (
            self.btn_plugin_check,
            self.chk_plugin_dry_run,
            self.btn_plugin_rescan,
            self.btn_plugin_reset,
            self.btn_plugin_export,
        ):
            action_bar.addWidget(b)
        action_bar.addStretch(1)
        action_bar.addWidget(self.btn_plugin_del)
        hlay.addLayout(action_bar)
        rlay.addWidget(hdr_card)

        # 개별 플러그인 서브 탭 (탭 1: 감시 현황 & 최근 글 · 탭 2: 상세 설정)
        self.plugin_tabs = QTabWidget()

        # 탭 1: 최근 확인 글 & 처리 사유 (기본 진입 화면)
        posts_tab = QWidget()
        posts_tab_lay = QVBoxLayout(posts_tab)
        posts_tab_lay.setContentsMargins(10, 10, 10, 10)
        posts_tab_lay.setSpacing(8)

        self.plugin_summary_chips_lbl = QLabel("")
        self.plugin_summary_chips_lbl.setStyleSheet(
            "color: #cbd5e1; font-size: 8.6pt; background: #111827; "
            "border: 1px solid #1f2937; border-radius: 6px; padding: 5px 10px;"
        )
        posts_tab_lay.addWidget(self.plugin_summary_chips_lbl)

        posts_hdr = QHBoxLayout()
        posts_hdr.addWidget(QLabel("필터:"))
        self.cb_log_filter = QComboBox()
        self.cb_log_filter.addItem("전체", "all")
        self.cb_log_filter.addItem("✅ 받음", "downloaded")
        self.cb_log_filter.addItem("🚫 필터 제외", "filtered")
        self.cb_log_filter.addItem("📄 미받음", "not_downloaded")
        self.cb_log_filter.currentIndexChanged.connect(self._apply_plugin_log_filter)
        posts_hdr.addWidget(self.cb_log_filter)
        self.plugin_log_count_lbl = QLabel("0건")
        self.plugin_log_count_lbl.setStyleSheet("color: #94a3b8; font-size: 8.8pt;")
        posts_hdr.addWidget(self.plugin_log_count_lbl)
        posts_hdr.addStretch(1)

        self.btn_open_post = QPushButton("🌐 원문 열기")
        self.btn_open_post.clicked.connect(self._open_selected_plugin_post_url)
        posts_hdr.addWidget(self.btn_open_post)

        self.btn_dl_post = QPushButton("⬇️ 선택한 글 즉시 받기")
        self.btn_dl_post.setObjectName("primaryBtn")
        self.btn_dl_post.clicked.connect(self._download_selected_plugin_post)
        posts_hdr.addWidget(self.btn_dl_post)
        posts_tab_lay.addLayout(posts_hdr)

        self.plugin_posts_tree = QTreeWidget()
        self.plugin_posts_tree.setHeaderLabels(["상태", "시각", "제목", "상세 결과 / 제외 사유"])
        self.plugin_posts_tree.setRootIsDecorated(False)
        self.plugin_posts_tree.setAlternatingRowColors(True)
        self.plugin_posts_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.plugin_posts_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.plugin_posts_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.plugin_posts_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.plugin_posts_tree.setColumnWidth(3, 210)
        self.plugin_posts_tree.itemDoubleClicked.connect(lambda *_: self._open_selected_plugin_post_url())
        posts_tab_lay.addWidget(self.plugin_posts_tree, 1)

        self.plugin_tabs.addTab(posts_tab, "📋 감시 현황 · 최근 글 (0)")

        # 탭 2: 플러그인 상세 설정 (충분한 전체 높이 스크롤 + 세로 스택 필드)
        cfg_tab = QWidget()
        cfg_tab_lay = QVBoxLayout(cfg_tab)
        cfg_tab_lay.setContentsMargins(10, 10, 10, 10)
        cfg_tab_lay.setSpacing(8)

        self.plugin_form_container = QWidget()
        self.plugin_form_layout = QVBoxLayout(self.plugin_form_container)
        self.plugin_form_layout.setContentsMargins(2, 2, 8, 8)
        self.plugin_form_layout.setSpacing(10)

        form_scroll = QScrollArea()
        form_scroll.setWidgetResizable(True)
        form_scroll.setWidget(self.plugin_form_container)
        cfg_tab_lay.addWidget(form_scroll, 1)

        save_row = QHBoxLayout()
        save_hint = QLabel("💡 설정 변경 후 아래 버튼을 눌러 이 플러그인에 즉시 반영하세요.")
        save_hint.setStyleSheet("color: #64748b; font-size: 8.5pt;")
        self.btn_save_plugin_cfg = QPushButton("💾 이 플러그인 설정 저장")
        self.btn_save_plugin_cfg.setObjectName("primaryBtn")
        self.btn_save_plugin_cfg.clicked.connect(self._save_selected_plugin_config)
        self.btn_save_plugin_cfg.setEnabled(False)
        save_row.addWidget(save_hint, 1)
        save_row.addWidget(self.btn_save_plugin_cfg)
        cfg_tab_lay.addLayout(save_row)

        self.plugin_tabs.addTab(cfg_tab, "⚙️ 상세 설정")

        rlay.addWidget(self.plugin_tabs, 1)
        self.plugin_detail_stack.addWidget(detail_page)

        splitter.addWidget(self.plugin_detail_stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([255, 620])
        lay.addWidget(splitter, 1)
        return w

    def _build_security_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        g_auth = QGroupBox("🔒 웹 대시보드 로그인 보안")
        f_a = QFormLayout(g_auth)
        self.chk_auth_enabled = QCheckBox("외부/웹 접속 시 로그인 인증 사용")
        f_a.addRow("", self.chk_auth_enabled)
        self.ed_auth_user = QLineEdit()
        f_a.addRow("아이디:", self.ed_auth_user)
        self.ed_auth_pass = QLineEdit()
        self.ed_auth_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_auth_pass.setPlaceholderText("변경할 때만 새 비밀번호 입력")
        f_a.addRow("새 비밀번호:", self.ed_auth_pass)

        tok_row = QHBoxLayout()
        self.ed_api_token = QLineEdit()
        self.ed_api_token.setReadOnly(True)
        btn_copy_tok = QPushButton("📋 복사")
        btn_copy_tok.clicked.connect(self._copy_api_token)
        btn_regen_tok = QPushButton("🔄 재발급")
        btn_regen_tok.clicked.connect(self._regen_api_token)
        tok_row.addWidget(self.ed_api_token, 1)
        tok_row.addWidget(btn_copy_tok)
        tok_row.addWidget(btn_regen_tok)
        f_a.addRow("외부 연동 API 토큰:", tok_row)
        lay.addWidget(g_auth)

        g_px = QGroupBox("🛡️ 전역 아웃바운드 보안 프록시 (WARP / SOCKS5)")
        f_p = QFormLayout(g_px)
        self.chk_proxy_enabled = QCheckBox("아웃바운드 프록시 사용 활성화")
        f_p.addRow("", self.chk_proxy_enabled)
        self.cb_proxy_mode = QComboBox()
        self.cb_proxy_mode.addItem("직접 다운로드 후 실패 시에만 프록시 재시도 (권장)", "on_failure")
        self.cb_proxy_mode.addItem("항상 프록시 경유", "always")
        f_p.addRow("동작 모드:", self.cb_proxy_mode)
        px_row = QHBoxLayout()
        self.ed_proxy_url = QLineEdit()
        self.ed_proxy_url.setPlaceholderText("socks5h://127.0.0.1:40000")
        btn_check_ip = QPushButton("🔍 출구 IP 확인")
        btn_check_ip.clicked.connect(self._check_proxy_exit_ip)
        px_row.addWidget(self.ed_proxy_url, 1)
        px_row.addWidget(btn_check_ip)
        f_p.addRow("프록시 주소:", px_row)
        lay.addWidget(g_px)
        lay.addStretch(1)
        return self._wrap_scroll(w)

    def _build_system_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        g_sys = QGroupBox("🚀 Windows 트레이 & 시스템 도구")
        v_s = QVBoxLayout(g_sys)
        self.chk_autostart = QCheckBox("Windows 시작 시 트레이로 자동 실행 (--minimized)")
        try:
            from tray_app import is_windows_autostart_enabled

            self.chk_autostart.setChecked(is_windows_autostart_enabled())
        except Exception:
            pass
        self.chk_autostart.toggled.connect(self._toggle_autostart)
        v_s.addWidget(self.chk_autostart)

        btn_row = QHBoxLayout()
        btn_cfg_dir = QPushButton("📂 설정 폴더 열기")
        btn_cfg_dir.clicked.connect(lambda: _open_folder(str(CONFIG_DIR)))
        btn_log = QPushButton("📄 서버 로그 파일 열기")
        btn_log.clicked.connect(self._open_log)
        btn_update = QPushButton(f"🔄 최신 버전 확인 (현재 v{APP_VERSION})")
        btn_update.clicked.connect(self._check_github_update)
        btn_row.addWidget(btn_cfg_dir)
        btn_row.addWidget(btn_log)
        btn_row.addWidget(btn_update)
        btn_row.addStretch(1)
        v_s.addLayout(btn_row)
        lay.addWidget(g_sys)
        lay.addStretch(1)
        return self._wrap_scroll(w)

    def _toggle_autostart(self, checked: bool) -> None:
        try:
            from tray_app import set_windows_autostart

            ok, msg = set_windows_autostart(checked)
            if not ok:
                QMessageBox.warning(self, "시작프로그램 설정", msg)
        except Exception as e:
            QMessageBox.warning(self, "시작프로그램 설정", str(e))

    def _open_log(self) -> None:
        try:
            if not self.log_file.exists():
                self.log_file.parent.mkdir(parents=True, exist_ok=True)
                self.log_file.write_text("", encoding="utf-8")
            if sys.platform == "win32":
                os.startfile(str(self.log_file))  # type: ignore[attr-defined]
        except Exception as e:
            QMessageBox.warning(self, "로그 열기 실패", str(e))

    def _browse_download_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "다운로드 저장 폴더 선택", self.ed_download_dir.text() or str(Path.home())
        )
        if chosen:
            self.ed_download_dir.setText(chosen)

    def _load_global_settings(self) -> None:
        s = load_settings()
        self.ed_download_dir.setText(str(s.get("download_dir") or ""))
        self.sp_port.setValue(int(s.get("port") or 7971))
        self.sp_workers.setValue(int(s.get("max_concurrent_downloads") or 3))
        idx = self.cb_subfolder_rule.findData(str(s.get("subfolder_rule") or "package_or_title"))
        if idx >= 0:
            self.cb_subfolder_rule.setCurrentIndex(idx)
        self.sp_auto_max_gb.setValue(int(s.get("auto_download_max_gb") or 0))
        self.chk_auto_subfolder.setChecked(bool(s.get("auto_subfolder", True)))
        self.chk_dup.setChecked(bool(s.get("check_duplicate_url", True)))
        self.chk_capture.setChecked(bool(s.get("capture_source_page", False)))
        self.chk_save_url.setChecked(bool(s.get("save_source_url_link", True)))
        self.chk_ignore_ssl.setChecked(bool(s.get("ignore_ssl_certs", False)))
        self.chk_allow_html.setChecked(bool(s.get("allow_html_downloads", False)))
        self.chk_aria2.setChecked(bool(s.get("use_aria2_http", True)))
        self.sp_aria2_split.setValue(int(s.get("aria2_http_split") or 8))

        self.ed_auto_passwords.setPlainText(str(s.get("auto_passwords") or ""))
        tb_idx = self.cb_tb_mode.findData(str(s.get("terabox_mode") or "download"))
        if tb_idx >= 0:
            self.cb_tb_mode.setCurrentIndex(tb_idx)
        self.ed_tb_path.setText(str(s.get("terabox_save_path") or "/"))
        self.ed_tb_cookie.setText(str(s.get("terabox_ndus") or ""))
        self.ed_gofile_token.setText(str(s.get("gofile_token") or ""))
        self.ed_nid_aut.setText(str(s.get("naver_nid_aut") or ""))
        self.ed_nid_ses.setText(str(s.get("naver_nid_ses") or ""))
        self.ed_gdrive_cid.setText(str(s.get("gdrive_client_id") or ""))
        self.ed_gdrive_csec.setText(str(s.get("gdrive_client_secret") or ""))
        self.chk_gdrive_copy.setChecked(bool(s.get("gdrive_auto_copy_on_quota", True)))
        self.chk_gdrive_del.setChecked(bool(s.get("gdrive_delete_temp_copy", True)))

        self.chk_auth_enabled.setChecked(bool(s.get("auth_enabled", True)))
        self.ed_auth_user.setText(str(s.get("auth_username") or "admin"))
        self.ed_auth_pass.setText("")
        self.ed_api_token.setText(str(s.get("api_token") or ""))

        self.chk_proxy_enabled.setChecked(bool(s.get("outbound_proxy_enabled", False)))
        px_idx = self.cb_proxy_mode.findData(str(s.get("outbound_proxy_mode") or "on_failure"))
        if px_idx >= 0:
            self.cb_proxy_mode.setCurrentIndex(px_idx)
        self.ed_proxy_url.setText(str(s.get("outbound_proxy") or ""))

    def _save_global_settings(self) -> None:
        payload: dict[str, Any] = {
            "download_dir": self.ed_download_dir.text().strip(),
            "port": int(self.sp_port.value()),
            "max_concurrent_downloads": int(self.sp_workers.value()),
            "subfolder_rule": str(self.cb_subfolder_rule.currentData() or "package_or_title"),
            "auto_download_max_gb": int(self.sp_auto_max_gb.value()),
            "auto_subfolder": self.chk_auto_subfolder.isChecked(),
            "check_duplicate_url": self.chk_dup.isChecked(),
            "capture_source_page": self.chk_capture.isChecked(),
            "save_source_url_link": self.chk_save_url.isChecked(),
            "ignore_ssl_certs": self.chk_ignore_ssl.isChecked(),
            "allow_html_downloads": self.chk_allow_html.isChecked(),
            "use_aria2_http": self.chk_aria2.isChecked(),
            "aria2_http_split": int(self.sp_aria2_split.value()),
            "auto_passwords": self.ed_auto_passwords.toPlainText().strip(),
            "terabox_mode": str(self.cb_tb_mode.currentData() or "download"),
            "terabox_save_path": self.ed_tb_path.text().strip() or "/",
            "terabox_ndus": self.ed_tb_cookie.text().strip(),
            "gofile_token": self.ed_gofile_token.text().strip(),
            "naver_nid_aut": self.ed_nid_aut.text().strip(),
            "naver_nid_ses": self.ed_nid_ses.text().strip(),
            "gdrive_client_id": self.ed_gdrive_cid.text().strip(),
            "gdrive_client_secret": self.ed_gdrive_csec.text().strip(),
            "gdrive_auto_copy_on_quota": self.chk_gdrive_copy.isChecked(),
            "gdrive_delete_temp_copy": self.chk_gdrive_del.isChecked(),
            "auth_enabled": self.chk_auth_enabled.isChecked(),
            "auth_username": self.ed_auth_user.text().strip() or "admin",
            "outbound_proxy_enabled": self.chk_proxy_enabled.isChecked(),
            "outbound_proxy_mode": str(self.cb_proxy_mode.currentData() or "on_failure"),
            "outbound_proxy": self.ed_proxy_url.text().strip(),
        }
        new_pw = self.ed_auth_pass.text().strip()
        if new_pw:
            from auth import hash_password

            payload["auth_password"] = hash_password(new_pw)
        try:
            updated = save_settings(payload)
            if self.download_manager is not None:
                self.download_manager.configure_workers(int(updated.get("max_concurrent_downloads", 3)))
            if self.on_settings_saved:
                self.on_settings_saved(updated)
            QMessageBox.information(self, "설정 저장", "환경설정이 저장되었습니다.")
        except Exception as e:
            QMessageBox.critical(self, "저장 실패", str(e))

    # --- 자동화 감시 플러그인 관리 ---
    def _clear_layout(self, layout: Any) -> None:
        while layout.count():
            child = layout.takeAt(0)
            if child is None:
                continue
            if child.widget() is not None:
                child.widget().deleteLater()
            elif child.layout() is not None:
                self._clear_layout(child.layout())

    @staticmethod
    def _format_countdown(target_ts: float | None) -> str:
        if not target_ts:
            return ""
        rem = int(max(0, round(float(target_ts) - time.time())))
        if rem <= 0:
            return "곧 실행"
        mins, secs = divmod(rem, 60)
        if mins >= 60:
            hrs, mins = divmod(mins, 60)
            return f"{hrs:d}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"

    def _render_plugin_live_banner(self, st: dict[str, Any]) -> None:
        health = str(st.get("health") or "paused")
        prog = st.get("progress") or {}
        last_st = st.get("last_status") or {}
        last_ts = st.get("last_check_time")
        last_str = time.strftime("%H:%M:%S", time.localtime(last_ts)) if last_ts else "아직 없음"

        if health == "checking":
            p_msg = str(prog.get("message") or "게시판 확인 중...")
            self.plugin_live_banner.setText(f"🔄 실시간 스캔 중 · {p_msg}")
            self.plugin_live_banner.setStyleSheet(
                "background: #172554; border: 1px solid #38bdf8; border-radius: 6px; "
                "padding: 6px 10px; color: #bae6fd; font-size: 9pt; font-weight: 700;"
            )
        elif health == "error":
            err_msg = str(last_st.get("message") or "오류 발생")
            self.plugin_live_banner.setText(f"❌ 오류 발생 · {err_msg} (마지막 확인: {last_str})")
            self.plugin_live_banner.setStyleSheet(
                "background: #450a0a; border: 1px solid #ef4444; border-radius: 6px; "
                "padding: 6px 10px; color: #fecaca; font-size: 9pt; font-weight: 700;"
            )
        elif health == "active":
            cd = self._format_countdown(st.get("next_check_time"))
            cd_txt = f" · 다음 확인까지 {cd}" if cd else ""
            st_msg = str(last_st.get("message") or "대기 중")
            self.plugin_live_banner.setText(
                f"🟢 자동 감시 실행 중{cd_txt} · 마지막 확인: {last_str} ({st_msg})"
            )
            self.plugin_live_banner.setStyleSheet(
                "background: #052e16; border: 1px solid #22c55e; border-radius: 6px; "
                "padding: 6px 10px; color: #bbf7d0; font-size: 9pt; font-weight: 700;"
            )
        else:
            st_msg = str(last_st.get("message") or "대기 중")
            self.plugin_live_banner.setText(
                f"⏸ 자동 감시 꺼짐 · 마지막 확인: {last_str} ({st_msg})"
            )
            self.plugin_live_banner.setStyleSheet(
                "background: #0f172a; border: 1px solid #334155; border-radius: 6px; "
                "padding: 6px 10px; color: #94a3b8; font-size: 9pt; font-weight: 600;"
            )

    def _on_plugin_enabled_toggled(self, checked: bool) -> None:
        if getattr(self, "_syncing_plugin_ui", False):
            return
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        pid = self._selected_plugin_id
        res = self.watcher_plugin_manager.update_plugin_config(pid, {"enabled": bool(checked)})
        if res.get("success"):
            self.chk_plugin_dry_run.setChecked(not checked)
            self._tick_plugin_live_status()
        else:
            QMessageBox.warning(self, "상태 변경 실패", str(res.get("error") or "오류"))

    def _tick_plugin_live_status(self) -> None:
        if self.watcher_plugin_manager is None:
            return
        if not self.isVisible() or self.pages.currentIndex() != 2:
            return
        data = self.watcher_plugin_manager.list_plugins()
        installed: list[dict[str, Any]] = data.get("installed") or []
        by_id = {p["id"]: p for p in installed}
        need_full_reload = False

        for i in range(self.plugin_list.count()):
            li = self.plugin_list.item(i)
            if li is None:
                continue
            pid = str(li.data(Qt.ItemDataRole.UserRole) or "")
            p = by_id.get(pid)
            if not p:
                continue
            m = p.get("manifest") or {}
            st = p.get("status") or {}
            health = str(st.get("health") or "paused")
            is_chk = bool(st.get("is_checking"))
            was_chk = self._plugin_was_checking.get(pid, False)
            self._plugin_was_checking[pid] = is_chk
            if was_chk and not is_chk and pid == self._selected_plugin_id:
                need_full_reload = True

            dot = (
                "🔄"
                if health == "checking"
                else "❌"
                if health == "error"
                else "🟢"
                if health == "active"
                else "⚪"
            )
            suffix = ""
            if health == "checking":
                suffix = " · 스캔 중"
            elif health == "active":
                cd = self._format_countdown(st.get("next_check_time"))
                if cd:
                    suffix = f" · {cd}"
            li.setText(f"{dot} {m.get('name', pid)}{suffix}")

        if need_full_reload:
            cur_row = self.plugin_list.currentRow()
            self._plugins_cache = installed
            if 0 <= cur_row < len(self._plugins_cache):
                self._on_plugin_selected(cur_row)
            return

        if self._selected_plugin_id and self._selected_plugin_id in by_id:
            self._render_plugin_live_banner(by_id[self._selected_plugin_id].get("status") or {})

    def _refresh_plugins_list(self) -> None:
        self.plugin_list.clear()
        if self.watcher_plugin_manager is None:
            self.plugin_list_title_lbl.setText("🤖 설치된 플러그인 (0)")
            self.plugin_detail_stack.setCurrentIndex(0)
            return
        data = self.watcher_plugin_manager.list_plugins()
        self._plugins_cache: list[dict[str, Any]] = data.get("installed") or []
        self.plugin_list_title_lbl.setText(f"🤖 설치된 플러그인 ({len(self._plugins_cache)})")
        select_idx = -1
        for i, p in enumerate(self._plugins_cache):
            pid = p["id"]
            m = p.get("manifest") or {}
            st = p.get("status") or {}
            health = str(st.get("health") or "paused")
            self._plugin_was_checking[pid] = bool(st.get("is_checking"))
            dot = (
                "🔄"
                if health == "checking"
                else "❌"
                if health == "error"
                else "🟢"
                if health == "active"
                else "⚪"
            )
            suffix = ""
            if health == "checking":
                suffix = " · 스캔 중"
            elif health == "active":
                cd = self._format_countdown(st.get("next_check_time"))
                if cd:
                    suffix = f" · {cd}"
            item = QListWidgetItem(f"{dot} {m.get('name', pid)}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, pid)
            if m.get("description"):
                item.setToolTip(str(m["description"]))
            self.plugin_list.addItem(item)
            if pid == self._selected_plugin_id:
                select_idx = i
        if select_idx >= 0:
            self.plugin_list.setCurrentRow(select_idx)
        elif self._plugins_cache:
            self.plugin_list.setCurrentRow(0)
        else:
            self._selected_plugin_id = None
            self.btn_save_plugin_cfg.setEnabled(False)
            self.plugin_posts_tree.clear()
            self.plugin_detail_stack.setCurrentIndex(0)

    def _on_plugin_selected(self, row: int) -> None:
        self._clear_layout(self.plugin_form_layout)
        self._plugin_field_widgets.clear()
        self.plugin_posts_tree.clear()

        if row < 0 or row >= len(getattr(self, "_plugins_cache", [])):
            self._selected_plugin_id = None
            self.btn_save_plugin_cfg.setEnabled(False)
            self.plugin_detail_stack.setCurrentIndex(0)
            return

        self.plugin_detail_stack.setCurrentIndex(1)
        item = self._plugins_cache[row]
        pid = item["id"]
        self._selected_plugin_id = pid
        self.btn_save_plugin_cfg.setEnabled(True)
        m = item.get("manifest") or {}
        cfg = item.get("config") or {}
        st = item.get("status") or {}
        last_st = st.get("last_status") or {}

        self.plugin_header_lbl.setText(
            f"{m.get('name', pid)}  v{m.get('version', '1.0.0')}"
        )
        is_enabled = bool(cfg.get("enabled", False))
        self._syncing_plugin_ui = True
        try:
            self.chk_plugin_enabled.setChecked(is_enabled)
        finally:
            self._syncing_plugin_ui = False
        self._plugin_field_widgets["enabled"] = self.chk_plugin_enabled
        # 비활성화 상태의 플러그인은 실수 다운로드 방지를 위해 드라이런을 기본 체크
        self.chk_plugin_dry_run.setChecked(not is_enabled)

        self._render_plugin_live_banner(st)
        self.plugin_status_lbl.setText(str(m.get("description") or ""))
        sc = st.get("summary_counts") or {}
        self.plugin_summary_chips_lbl.setText(
            f"최근 기록 요약 · 전체 {sc.get('total', 0)}건   |   "
            f"✅ 받음 {sc.get('downloaded', 0)}   ·   "
            f"🚫 필터 제외 {sc.get('filtered', 0)}   ·   "
            f"📄 링크없음 {sc.get('no_links', 0)}   ·   "
            f"🧪 미리보기 {sc.get('dry_run', 0)}   ·   "
            f"❌ 실패 {sc.get('failed', 0)}"
        )

        schema = list(m.get("settings_schema") or [])
        existing_keys = {f.get("key") for f in schema if isinstance(f, dict)}
        for default_f in (
            {"key": "board_url", "label": "감시할 게시판/피드 주소 (URL)", "type": "url", "default": ""},
            {"key": "interval_sec", "label": "새 글 확인 주기 (초)", "type": "number", "min": 30, "max": 86400, "default": 180},
            {"key": "max_posts_per_check", "label": "1회 최대 처리 글 수 (0=무제한, 예: 1)", "type": "number", "min": 0, "max": 100, "default": 0},
            {"key": "base_subfolder", "label": "전용 저장 폴더 (비우면 다운로드 루트)", "type": "text", "default": m.get("name", pid)},
            {"key": "subfolder", "label": "글 제목으로 하위폴더 분리", "type": "checkbox", "default": True},
            {"key": "include_keywords", "label": "글 제목/말머리 포함 키워드 (화이트리스트, 쉼표 구분)", "type": "text", "default": ""},
            {"key": "exclude_keywords", "label": "글 제목/말머리 제외 키워드 (블랙리스트, 쉼표 구분)", "type": "text", "default": ""},
            {"key": "file_include_keywords", "label": "파일명 포함 키워드 (화이트리스트, 쉼표 구분)", "type": "text", "default": ""},
            {"key": "file_exclude_keywords", "label": "파일명 제외 키워드 (블랙리스트, 쉼표 구분)", "type": "text", "default": ""},
        ):
            if default_f["key"] not in existing_keys:
                schema.append(default_f)

        basic_keys = {"board_url", "interval_sec", "max_posts_per_check", "base_subfolder", "subfolder"}
        filter_keys = {
            "include_keywords",
            "exclude_keywords",
            "file_include_keywords",
            "file_exclude_keywords",
        }
        basic_fields = [f for f in schema if f.get("key") in basic_keys]
        filter_fields = [f for f in schema if f.get("key") in filter_keys]
        extra_fields = [
            f
            for f in schema
            if f.get("key") and f.get("key") != "enabled" and f.get("key") not in basic_keys and f.get("key") not in filter_keys
        ]

        def _add_field_group(group_title: str, fields: list[dict[str, Any]]) -> None:
            if not fields:
                return
            grp = QGroupBox(group_title)
            glay = QVBoxLayout(grp)
            glay.setSpacing(8)
            for f in fields:
                key = str(f.get("key") or "").strip()
                if not key or key == "enabled":
                    continue
                label = str(f.get("label") or key)
                ftype = str(f.get("type") or "text")
                val = cfg.get(key, f.get("default", ""))
                if ftype == "checkbox":
                    cb = QCheckBox(label)
                    cb.setChecked(bool(val))
                    self._plugin_field_widgets[key] = cb
                    glay.addWidget(cb)
                elif ftype == "number":
                    row_w = QWidget()
                    row_l = QHBoxLayout(row_w)
                    row_l.setContentsMargins(0, 0, 0, 0)
                    row_l.setSpacing(8)
                    lbl = QLabel(label)
                    lbl.setObjectName("fieldLabel")
                    sp = QSpinBox()
                    sp.setRange(int(f.get("min", 0)), int(f.get("max", 86400)))
                    sp.setValue(int(val or 0))
                    sp.setMinimumWidth(110)
                    self._plugin_field_widgets[key] = sp
                    row_l.addWidget(lbl, 1)
                    row_l.addWidget(sp)
                    glay.addWidget(row_w)
                else:
                    lbl = QLabel(label)
                    lbl.setObjectName("fieldLabel")
                    lbl.setWordWrap(True)
                    ed = QLineEdit(str(val or ""))
                    if ftype == "password":
                        ed.setEchoMode(QLineEdit.EchoMode.Password)
                    if f.get("placeholder"):
                        ed.setPlaceholderText(str(f["placeholder"]))
                    self._plugin_field_widgets[key] = ed
                    glay.addWidget(lbl)
                    glay.addWidget(ed)
            self.plugin_form_layout.addWidget(grp)

        _add_field_group("📡 기본 감시 & 저장 설정", basic_fields)
        _add_field_group("🎯 키워드 & 파일명 필터", filter_fields)
        _add_field_group("🔐 인증 & 플러그인 전용 옵션", extra_fields)
        self.plugin_form_layout.addStretch(1)

        # 최근 게시글 목록 20건
        recent_logs = st.get("recent_logs") or []
        for lg in recent_logs:
            st_code = lg.get("status", "")
            badge = (
                "✅ 받음"
                if st_code == "success"
                else "🔁 중복"
                if st_code == "duplicate"
                else "🧪 미리보기"
                if st_code == "dry_run"
                else "🚫 필터"
                if st_code == "filtered"
                else "❌ 실패"
                if st_code == "failed"
                else "📄 미받음"
            )
            ti = QTreeWidgetItem(
                [
                    badge,
                    str(lg.get("post_time") or lg.get("time") or ""),
                    str(lg.get("title") or ""),
                    str(lg.get("message") or ""),
                ]
            )
            ti.setData(0, Qt.ItemDataRole.UserRole, lg)
            if lg.get("url"):
                ti.setToolTip(2, str(lg["url"]))
            self.plugin_posts_tree.addTopLevelItem(ti)
        self.plugin_tabs.setTabText(0, f"📋 감시 현황 · 최근 글 ({len(recent_logs)})")
        self._apply_plugin_log_filter()

    def _save_selected_plugin_config(self) -> None:
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        updates: dict[str, Any] = {}
        for k, widget in self._plugin_field_widgets.items():
            if isinstance(widget, QCheckBox):
                updates[k] = widget.isChecked()
            elif isinstance(widget, QSpinBox):
                updates[k] = widget.value()
            elif isinstance(widget, QLineEdit):
                updates[k] = widget.text().strip()
        res = self.watcher_plugin_manager.update_plugin_config(self._selected_plugin_id, updates)
        if res.get("success"):
            self._refresh_plugins_list()
            QMessageBox.information(self, "플러그인 설정", "설정이 저장되었습니다.")
        else:
            QMessageBox.warning(self, "저장 실패", str(res.get("error") or "오류"))

    def _install_plugin_from_file(self) -> None:
        if self.watcher_plugin_manager is None:
            return
        fpath, _ = QFileDialog.getOpenFileName(self, "JSON 플러그인 선택", "", "JSON Files (*.json)")
        if not fpath:
            return
        try:
            manifest = json.loads(Path(fpath).read_text(encoding="utf-8"))
            res = self.watcher_plugin_manager.install_plugin(manifest)
            if res.get("success"):
                self._selected_plugin_id = res.get("plugin_id")
                self._refresh_plugins_list()
                QMessageBox.information(self, "플러그인 설치", str(res.get("message") or "설치 완료"))
            else:
                QMessageBox.warning(self, "설치 실패", str(res.get("error") or "오류"))
        except Exception as e:
            QMessageBox.critical(self, "JSON 오류", str(e))

    def _open_plugin_editor(self) -> None:
        dlg = PluginEditorDialog(self, self.watcher_plugin_manager)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.installed_plugin_id:
            self._selected_plugin_id = dlg.installed_plugin_id
            self._refresh_plugins_list()

    def _export_selected_plugin(self) -> None:
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        manifest = self.watcher_plugin_manager.export_plugin(self._selected_plugin_id)
        if not manifest:
            return
        fpath, _ = QFileDialog.getSaveFileName(
            self, "플러그인 JSON 내보내기", f"{self._selected_plugin_id}.json", "JSON Files (*.json)"
        )
        if fpath:
            Path(fpath).write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
            QMessageBox.information(self, "내보내기 완료", f"저장됨: {fpath}")

    def _apply_plugin_log_filter(self) -> None:
        mode = str(self.cb_log_filter.currentData() or "all")
        visible = 0
        total = self.plugin_posts_tree.topLevelItemCount()
        for i in range(total):
            ti = self.plugin_posts_tree.topLevelItem(i)
            if ti is None:
                continue
            lg = ti.data(0, Qt.ItemDataRole.UserRole) or {}
            st_code = lg.get("status")
            is_done = st_code in ("success", "duplicate")
            hide = (
                (mode == "downloaded" and not is_done)
                or (mode == "filtered" and st_code != "filtered")
                or (mode == "not_downloaded" and is_done)
            )
            ti.setHidden(hide)
            if not hide:
                visible += 1
        if hasattr(self, "plugin_log_count_lbl"):
            self.plugin_log_count_lbl.setText(f"{visible} / {total}건")

    def _open_selected_plugin_post_url(self) -> None:
        cur = self.plugin_posts_tree.currentItem()
        if cur is None:
            return
        lg = cur.data(0, Qt.ItemDataRole.UserRole) or {}
        url = str(lg.get("url") or "").strip()
        if url:
            webbrowser.open(url)

    def _copy_api_token(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None and self.ed_api_token.text():
            cb.setText(self.ed_api_token.text())
            QMessageBox.information(self, "복사 완료", "API 토큰이 클립보드에 복사되었습니다.")

    def _regen_api_token(self) -> None:
        ans = QMessageBox.question(
            self,
            "API 토큰 재발급",
            "API 토큰을 재발급하시겠습니까? 기존 단축어/북마클릿의 이전 토큰은 무효화됩니다.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        new_tok = generate_api_token()
        save_settings({"api_token": new_tok})
        self.ed_api_token.setText(new_tok)
        QMessageBox.information(self, "재발급 완료", "새 API 토큰이 발급되었습니다.")

    def _check_proxy_exit_ip(self) -> None:
        proxy_url = self.ed_proxy_url.text().strip()

        def _worker() -> None:
            import requests

            lines: list[str] = []
            try:
                r1 = requests.get("https://api.ipify.org?format=json", timeout=8)
                lines.append(f"• 직접 연결 IP: {r1.json().get('ip', '확인 불가')}")
            except Exception as e:
                lines.append(f"• 직접 연결 실패: {e}")
            if proxy_url:
                try:
                    r2 = requests.get(
                        "https://api.ipify.org?format=json",
                        proxies={"http": proxy_url, "https": proxy_url},
                        timeout=12,
                    )
                    lines.append(f"• 프록시 출구 IP: {r2.json().get('ip', '확인 불가')}")
                except Exception as e:
                    lines.append(f"• 프록시 연결 실패: {e}")
            else:
                lines.append("• 프록시 주소가 비어 있습니다.")
            self._bg_result_signal.emit("출구 IP 확인", True, "\n".join(lines), False)

        threading.Thread(target=_worker, daemon=True).start()

    def _open_gdrive_oauth_in_browser(self) -> None:
        cid = self.ed_gdrive_cid.text().strip()
        csec = self.ed_gdrive_csec.text().strip()
        if not cid or not csec:
            QMessageBox.warning(self, "입력 필요", "Google Client ID와 Client Secret을 먼저 입력해 주세요.")
            return
        save_settings({"gdrive_client_id": cid, "gdrive_client_secret": csec})
        try:
            from downloader.gdrive_api import build_auth_url

            port = int(self.sp_port.value() or 7971)
            redirect_uri = f"http://127.0.0.1:{port}/api/gdrive/oauth/callback"
            auth_url = build_auth_url(cid, redirect_uri, state="desktop_gui")
            webbrowser.open(auth_url)
        except Exception as e:
            QMessageBox.warning(self, "OAuth 시작 실패", str(e))

    def _disconnect_gdrive_oauth(self) -> None:
        try:
            from downloader.gdrive_api import clear_token_cache

            clear_token_cache()
        except Exception:
            pass
        save_settings({"gdrive_refresh_token": "", "gdrive_user_email": ""})
        QMessageBox.information(self, "연결 해제", "Google Drive OAuth 연결이 해제되었습니다.")

    def _check_github_update(self) -> None:
        def _worker() -> None:
            import requests

            try:
                r = requests.get(
                    "https://api.github.com/repos/x220volt/RmtDownloader/releases/latest",
                    timeout=10,
                )
                if r.status_code != 200:
                    self._bg_result_signal.emit("업데이트 확인", False, f"GitHub 조회 실패 (HTTP {r.status_code})", False)
                    return
                data = r.json()
                latest = str(data.get("tag_name") or "").lstrip("v")
                if latest and latest != APP_VERSION:
                    self._bg_result_signal.emit(
                        "새 버전 출시",
                        True,
                        f"새 버전 v{latest}가 출시되었습니다! (현재: v{APP_VERSION})\nGitHub Releases에서 최신 실행 파일을 내려받으세요.",
                        False,
                    )
                else:
                    self._bg_result_signal.emit("최신 버전", True, f"현재 최신 버전(v{APP_VERSION})을 사용 중입니다.", False)
            except Exception as e:
                self._bg_result_signal.emit("업데이트 확인 실패", False, str(e), False)

        threading.Thread(target=_worker, daemon=True).start()

    def _check_selected_plugin(self) -> None:
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        pid = self._selected_plugin_id
        dry_run = bool(self.chk_plugin_dry_run.isChecked())

        def _worker() -> None:
            res = self.watcher_plugin_manager.check_now(pid, dry_run=dry_run)
            self._bg_result_signal.emit(
                "드라이런 확인" if dry_run else "즉시 확인",
                bool(res.get("success")),
                str(res.get("message") or res.get("error") or "완료"),
                True,
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _reset_selected_plugin(self, rescan_latest: bool) -> None:
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        pid = self._selected_plugin_id

        def _worker() -> None:
            res = self.watcher_plugin_manager.reset_plugin(pid, rescan_latest=rescan_latest)
            self._bg_result_signal.emit(
                "기준점 갱신",
                bool(res.get("success")),
                str(res.get("message") or res.get("error") or "완료"),
                True,
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _delete_selected_plugin(self) -> None:
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        ans = QMessageBox.question(
            self, "플러그인 삭제", f"'{self._selected_plugin_id}' 플러그인을 삭제하시겠습니까?"
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.watcher_plugin_manager.uninstall_plugin(self._selected_plugin_id)
            self._selected_plugin_id = None
            self._refresh_plugins_list()

    def _download_selected_plugin_post(self) -> None:
        if not self._selected_plugin_id or self.watcher_plugin_manager is None:
            return
        cur = self.plugin_posts_tree.currentItem()
        if not cur:
            return
        pid = self._selected_plugin_id
        lg = cur.data(0, Qt.ItemDataRole.UserRole) or {}

        def _worker() -> None:
            res = self.watcher_plugin_manager.download_post(
                pid,
                post_url=str(lg.get("url") or ""),
                post_title=str(lg.get("title") or ""),
                post_id=str(lg.get("id") or ""),
            )
            self._bg_result_signal.emit(
                "다운로드 추가",
                bool(res.get("success")),
                str(res.get("message") or res.get("error") or "완료"),
                True,
            )

        threading.Thread(target=_worker, daemon=True).start()


class PieceMapBar(QWidget):
    """aria2 분할 다운로드의 32칸 조각 완료 비트필드를 IDM 스타일 블록 바로 렌더링합니다."""

    def __init__(self, piece_map: list[int], parent: QWidget | None = None):
        super().__init__(parent)
        self._piece_map = piece_map
        self.setFixedHeight(7)
        self.setToolTip("분할 조각 진행 맵 (초록: 완료 · 하늘: 수신 중 · 어두움: 대기)")

    def paintEvent(self, event) -> None:  # type: ignore[override]
        if not self._piece_map:
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0f172a"))
        n = len(self._piece_map)
        w = max(1, self.width() - 2)
        h = max(1, self.height() - 2)
        cell_w = w / n
        colors = (QColor("#1e293b"), QColor("#38bdf8"), QColor("#10b981"))
        for i, val in enumerate(self._piece_map):
            x = int(1 + i * cell_w)
            cw = max(1, int(cell_w) - 1)
            c = colors[2 if val == 2 else (1 if val == 1 else 0)]
            painter.fillRect(x, 1, cw, h, c)
        painter.end()


def _format_transfer_badge(j: dict[str, Any]) -> str:
    if j.get("status") != "downloading":
        return ""
    ti = j.get("transfer_info")
    if not isinstance(ti, dict):
        return ""
    eng = str(ti.get("engine") or "").lower()
    if eng == "aria2":
        split = int(ti.get("split") or 1)
        conns = int(ti.get("connections") or 0)
        return f"⚡{split}분할({conns})" if conns > 0 else f"⚡{split}분할"
    if eng == "http":
        return "🌐단일"
    return ""


class RemoteDownloaderWindow(QMainWindow):
    """순수 PyQt6 네이티브 메인 데스크톱 윈도우."""

    _toast_signal = pyqtSignal(str)

    def __init__(
        self,
        *,
        app_version: str,
        port: int,
        local_ips: list[str],
        download_manager: Any,
        watcher_plugin_manager: Any,
        icon: QIcon | None = None,
        on_hide_to_tray: Callable[[], None] | None = None,
        on_settings_saved: Callable[[dict[str, Any]], None] | None = None,
        log_file: Path | None = None,
    ):
        super().__init__()
        self.app_version = app_version
        self.port = port
        self.local_ips = local_ips
        self.download_manager = download_manager
        self.watcher_plugin_manager = watcher_plugin_manager
        self.on_hide_to_tray = on_hide_to_tray
        self.on_settings_saved = on_settings_saved
        self.log_file = log_file or (CONFIG_DIR / "remote_downloader.log")

        self._force_quit = False
        self._notified_tray_once = False
        self._current_tab = "active"
        self._source_filter = "all"
        self._search_text = ""
        self._expanded_groups: set[str] = set()
        self._last_render_signature: str = ""

        self.setWindowTitle(f"Remote Downloader v{app_version}")
        if icon is not None and not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(1160, 780)
        self.setAcceptDrops(True)
        self.setStyleSheet(DARK_STYLESHEET)

        self._build_ui()
        self._toast_signal.connect(self._show_status_msg)

        # 실시간 작업 목록 갱신 타이머 (창이 보일 때만 500ms 주기로 갱신)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(500)
        self._refresh_timer.timeout.connect(self._tick_refresh)
        self._refresh_timer.start()

    def _make_vsep(self) -> QFrame:
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color: #334155; margin: 2px 2px;")
        return sep

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(14, 12, 14, 10)
        main_lay.setSpacing(10)

        # 1. 상단 헤더 바 (좌: 앱/상태 배지 · 우: 빠른 이동 메뉴)
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        title_lbl = QLabel(f"🚀 Remote Downloader  v{self.app_version}")
        title_lbl.setStyleSheet("font-size: 13pt; font-weight: 700; color: #f8fafc;")
        hdr.addWidget(title_lbl)

        lan_ip = self.local_ips[0] if self.local_ips else "127.0.0.1"
        self.lbl_server_addr = QLabel(f"🌐 http://{lan_ip}:{self.port}")
        self.lbl_server_addr.setStyleSheet(
            "background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 3px 10px; color: #38bdf8; font-size: 8.5pt;"
        )
        hdr.addWidget(self.lbl_server_addr)

        self.lbl_total_speed = QLabel("⚡ 0 B/s")
        self.lbl_total_speed.setStyleSheet(
            "background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 3px 10px; color: #34d399; font-weight: 700; font-size: 8.5pt;"
        )
        hdr.addWidget(self.lbl_total_speed)

        self.lbl_disk_free = QLabel("💾 여유 -")
        self.lbl_disk_free.setStyleSheet("color: #94a3b8; font-size: 8.5pt; padding-left: 2px;")
        hdr.addWidget(self.lbl_disk_free)

        hdr.addStretch(1)

        btn_open_dir = QPushButton("📂 저장 폴더")
        btn_open_dir.setToolTip("다운로드 저장 폴더를 탐색기로 엽니다.")
        btn_open_dir.clicked.connect(lambda: _open_folder(str(load_settings().get("download_dir") or "")))
        btn_watchers = QPushButton("🤖 자동 감시")
        btn_watchers.setToolTip("자동화 감시 플러그인 관리 창을 바로 엽니다.")
        btn_watchers.clicked.connect(lambda: self._open_settings(initial_tab=2))
        btn_open_web = QPushButton("🌐 웹 UI")
        btn_open_web.setToolTip("기본 브라우저로 웹 대시보드를 엽니다.")
        btn_open_web.clicked.connect(lambda: webbrowser.open(f"http://127.0.0.1:{self.port}"))
        btn_settings = QPushButton("⚙️ 환경설정")
        btn_settings.setObjectName("primaryBtn")
        btn_settings.clicked.connect(lambda: self._open_settings(initial_tab=0))
        for b in (btn_open_dir, btn_watchers, btn_open_web, btn_settings):
            hdr.addWidget(b)
        main_lay.addLayout(hdr)

        # 2. 새 다운로드 추가 카드 (상단: 입력 도우미 · 중단: URL 창 · 하단: 옵션 + 시작 버튼)
        add_card = QFrame()
        add_card.setObjectName("card")
        add_lay = QVBoxLayout(add_card)
        add_lay.setContentsMargins(12, 10, 12, 10)
        add_lay.setSpacing(8)

        in_hdr = QHBoxLayout()
        in_hdr.setSpacing(6)
        in_lbl = QLabel("📥 새 다운로드 추가")
        in_lbl.setStyleSheet("font-weight: 700; color: #93c5fd;")
        in_hdr.addWidget(in_lbl)
        in_hdr.addStretch(1)
        btn_paste = QPushButton("📋 클립보드 붙여넣기")
        btn_paste.clicked.connect(self._paste_clipboard)
        btn_torrent = QPushButton("🧲 .torrent 파일")
        btn_torrent.clicked.connect(self._pick_torrent_file)
        btn_clear_in = QPushButton("✕ 지우기")
        btn_clear_in.clicked.connect(self._clear_inputs)
        for b in (btn_paste, btn_torrent, btn_clear_in):
            in_hdr.addWidget(b)
        add_lay.addLayout(in_hdr)

        self.ed_urls = QPlainTextEdit()
        self.ed_urls.setMaximumHeight(64)
        self.ed_urls.setPlaceholderText(
            "다운로드할 URL, 마그넷(magnet:?xt=...) 또는 Base64 텍스트를 붙여넣거나 .torrent 파일을 드래그하세요 (Ctrl+Enter 즉시 시작)"
        )
        add_lay.addWidget(self.ed_urls)

        QShortcut(QKeySequence("Ctrl+Return"), self.ed_urls, activated=self._submit_urls)
        QShortcut(QKeySequence("Ctrl+Enter"), self.ed_urls, activated=self._submit_urls)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)
        self.ed_subfolder = QLineEdit()
        self.ed_subfolder.setPlaceholderText("📁 서브폴더 지정 (선택)")
        self.ed_password = QLineEdit()
        self.ed_password.setPlaceholderText("🔑 공유 암호 (선택)")
        self.ed_password.setMaximumWidth(230)

        btn_start = QPushButton("➕ 다운로드 시작")
        btn_start.setObjectName("primaryBtn")
        btn_start.setMinimumWidth(145)
        btn_start.clicked.connect(self._submit_urls)

        opt_row.addWidget(self.ed_subfolder, 1)
        opt_row.addWidget(self.ed_password)
        opt_row.addWidget(btn_start)
        add_lay.addLayout(opt_row)
        main_lay.addWidget(add_card)

        # 3. 필터 바 (좌: 상태 탭 · 우: 출처 필터 + 검색창 — 깔끔하게 탐색 전용으로 분리)
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(6)

        self.tab_btns: dict[str, QPushButton] = {}
        for key, text in (
            ("active", "진행/대기 (0)"),
            ("completed", "완료 (0)"),
            ("failed", "실패/취소 (0)"),
            ("all", "전체 (0)"),
        ):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, k=key: self._set_tab(k))
            self.tab_btns[key] = b
            filter_bar.addWidget(b)
        self._update_tab_styles()

        filter_bar.addStretch(1)

        self.cb_source = QComboBox()
        self.cb_source.addItem("전체 출처", "all")
        self.cb_source.addItem("🤖 자동", "auto")
        self.cb_source.addItem("👤 수동", "manual")
        self.cb_source.setMinimumWidth(105)
        self.cb_source.currentIndexChanged.connect(self._on_filter_changed)
        filter_bar.addWidget(self.cb_source)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("🔍 파일명, 제목, 폴더 검색...")
        self.ed_search.setMinimumWidth(260)
        self.ed_search.setMaximumWidth(360)
        self.ed_search.textChanged.connect(self._on_filter_changed)
        filter_bar.addWidget(self.ed_search)
        main_lay.addLayout(filter_bar)

        # 4. 작업 목록 트리 (단일 + 다중 파일 그룹 지원)
        self.jobs_tree = QTreeWidget()
        self.jobs_tree.setHeaderLabels(
            ["파일명 / 출처", "상태", "진행률", "크기", "속도 / 남은시간", "서비스"]
        )
        self.jobs_tree.setAlternatingRowColors(True)
        self.jobs_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.jobs_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.jobs_tree.customContextMenuRequested.connect(self._open_job_context_menu)
        self.jobs_tree.itemExpanded.connect(self._on_group_expanded)
        self.jobs_tree.itemCollapsed.connect(self._on_group_collapsed)
        self.jobs_tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.jobs_tree.itemSelectionChanged.connect(self._update_selection_buttons)

        header = self.jobs_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.jobs_tree.setColumnWidth(1, 115)
        self.jobs_tree.setColumnWidth(2, 130)
        self.jobs_tree.setColumnWidth(3, 145)
        self.jobs_tree.setColumnWidth(4, 150)
        self.jobs_tree.setColumnWidth(5, 110)
        main_lay.addWidget(self.jobs_tree, 1)

        # 5. 하단 작업 제어 바 (좌: 선택한 항목 제어 · 우: 목록 일괄 정리)
        act_bar = QHBoxLayout()
        act_bar.setSpacing(6)

        self._selection_action_btns: list[QPushButton] = []

        def _add_sel_btn(label: str, action: str, danger: bool = False, tip: str = "") -> None:
            b = QPushButton(label)
            if danger:
                b.setObjectName("dangerBtn")
            if tip:
                b.setToolTip(tip)
            b.clicked.connect(lambda _=False, a=action: self._act_on_selected(a))
            b.setEnabled(False)
            self._selection_action_btns.append(b)
            act_bar.addWidget(b)

        # 그룹 A: 재생/일시정지/취소
        _add_sel_btn("▶ 재개/승인", "resume", tip="선택한 작업을 재개하거나 대용량 승인을 진행합니다.")
        _add_sel_btn("⏸ 일시정지", "pause", tip="선택한 작업을 일시정지합니다.")
        _add_sel_btn("⏹ 취소", "cancel", tip="선택한 작업을 취소합니다.")
        act_bar.addWidget(self._make_vsep())
        # 그룹 B: 재시도/강제받기
        _add_sel_btn("🔄 재시도", "retry", tip="선택한 실패/취소 작업을 다시 시도합니다.")
        _add_sel_btn("⚡ 강제 받기", "force_retry", tip="HTML/콘텐츠 차단을 무시하고 강제로 다시 받습니다.")
        act_bar.addWidget(self._make_vsep())
        # 그룹 C: 폴더/삭제
        _add_sel_btn("📂 폴더 열기", "open_dir", tip="선택한 작업의 저장 폴더를 엽니다.")
        _add_sel_btn("🗑 삭제", "delete", danger=True, tip="선택한 작업을 목록에서 제거합니다.")

        act_bar.addStretch(1)

        # 우측: 목록 일괄 제어
        btn_retry_all = QPushButton("🔄 실패 전체 재시도")
        btn_retry_all.clicked.connect(self._retry_all_failed)
        btn_clr_done = QPushButton("✓ 완료 비우기")
        btn_clr_done.clicked.connect(lambda: self._clear_jobs("completed"))
        btn_clr_fail = QPushButton("✕ 실패 비우기")
        btn_clr_fail.setObjectName("dangerBtn")
        btn_clr_fail.clicked.connect(lambda: self._clear_jobs("failed"))
        for b in (btn_retry_all, btn_clr_done, btn_clr_fail):
            act_bar.addWidget(b)
        main_lay.addLayout(act_bar)

        # 6. 상태바
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("준비 완료 · 창을 닫아도 트레이에서 서버가 계속 실행됩니다.")

    def _update_selection_buttons(self) -> None:
        has_sel = bool(self.jobs_tree.selectedItems())
        for b in getattr(self, "_selection_action_btns", []):
            b.setEnabled(has_sel)

    # --- 드래그 앤 드롭 ---
    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        md = event.mimeData()
        if md and (md.hasUrls() or md.hasText()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # type: ignore[override]
        md = event.mimeData()
        if not md:
            return
        if md.hasUrls():
            for u in md.urls():
                local = u.toLocalFile()
                if local and local.lower().endswith(".torrent"):
                    self._add_torrent_path(local)
                    return
                if u.toString().startswith(("http://", "https://", "magnet:")):
                    cur = self.ed_urls.toPlainText().strip()
                    self.ed_urls.setPlainText((cur + "\n" if cur else "") + u.toString())
        elif md.hasText():
            txt = md.text().strip()
            if txt:
                cur = self.ed_urls.toPlainText().strip()
                self.ed_urls.setPlainText((cur + "\n" if cur else "") + txt)

    # --- 창 닫기 -> 트레이 최소화 ---
    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._force_quit:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._notified_tray_once and self.on_hide_to_tray:
            self._notified_tray_once = True
            self.on_hide_to_tray()

    def prepare_force_quit(self) -> None:
        self._force_quit = True
        self._refresh_timer.stop()

    def show_and_focus(self) -> None:
        self.showNormal()
        self.activateWindow()
        self.raise_()
        self._render_jobs(force=True)

    # --- 입력 & 다운로드 추가 ---
    def _paste_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            txt = cb.text().strip()
            if txt:
                self.ed_urls.setPlainText(txt)

    def _clear_inputs(self) -> None:
        self.ed_urls.clear()
        self.ed_subfolder.clear()
        self.ed_password.clear()

    def _pick_torrent_file(self) -> None:
        fpath, _ = QFileDialog.getOpenFileName(
            self, "토렌트 파일 선택", "", "Torrent Files (*.torrent)"
        )
        if fpath:
            self._add_torrent_path(fpath)

    def _add_torrent_path(self, fpath: str) -> None:
        try:
            subfolder = self.ed_subfolder.text().strip()
            self.download_manager.add_url(
                fpath, filename=Path(fpath).name, subfolder=subfolder, is_auto=False
            )
            self._show_status_msg(f"🧲 토렌트 작업 추가됨: {Path(fpath).name}")
            self._render_jobs(force=True)
        except Exception as e:
            QMessageBox.warning(self, "토렌트 추가 실패", str(e))

    def _submit_urls(self) -> None:
        raw = self.ed_urls.toPlainText().strip()
        if not raw:
            return
        subfolder = self.ed_subfolder.text().strip()
        pwd = self.ed_password.text().strip()
        try:
            candidates = parse_download_candidates(raw_text=raw, single_password=pwd)
            if not candidates:
                QMessageBox.warning(self, "링크 없음", "유효한 다운로드 링크를 찾지 못했습니다.")
                return
            added = self.download_manager.add_urls(
                candidates, subfolder=subfolder, force=False, is_auto=False
            )
            self._clear_inputs()
            self._set_tab("active")
            self._show_status_msg(f"➕ {len(added)}개 다운로드 작업을 추가했습니다.")
            self._render_jobs(force=True)
        except Exception as e:
            QMessageBox.warning(self, "추가 실패", str(e))

    # --- 탭 & 필터 ---
    def _set_tab(self, tab: str) -> None:
        self._current_tab = tab
        self._update_tab_styles()
        self._render_jobs(force=True)

    def _update_tab_styles(self) -> None:
        for k, b in self.tab_btns.items():
            b.setProperty("tabActive", k == self._current_tab)
            b.style().unpolish(b)
            b.style().polish(b)

    def _on_filter_changed(self) -> None:
        self._source_filter = str(self.cb_source.currentData() or "all")
        self._search_text = self.ed_search.text().strip().lower()
        self._render_jobs(force=True)

    def _on_group_expanded(self, item: QTreeWidgetItem) -> None:
        gid = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if gid:
            self._expanded_groups.add(str(gid))

    def _on_group_collapsed(self, item: QTreeWidgetItem) -> None:
        gid = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if gid:
            self._expanded_groups.discard(str(gid))

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        j = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(j, dict) and j.get("download_dir"):
            _open_folder(str(j["download_dir"]))

    # --- 작업 목록 갱신 ---
    def _tick_refresh(self) -> None:
        if not self.isVisible():
            return
        self._render_jobs(force=False)

    def _render_jobs(self, force: bool = False) -> None:
        if self.download_manager is None:
            return
        all_jobs: list[dict[str, Any]] = self.download_manager.get_all_jobs()

        # 디스크 여유 공간 & 총 속도 갱신
        total_bps = sum(
            float(j.get("speed_bps") or 0)
            for j in all_jobs
            if j.get("status") == "downloading"
        )
        self.lbl_total_speed.setText(f"⚡ {format_bytes(int(total_bps))}/s")
        try:
            dl_dir = str(load_settings().get("download_dir") or ".")
            usage = shutil.disk_usage(dl_dir if os.path.exists(dl_dir) else ".")
            self.lbl_disk_free.setText(f"💾 여유 {format_bytes(usage.free)}")
        except Exception:
            pass

        active_cnt = sum(
            1 for j in all_jobs if j.get("status") in ("queued", "resolving", "downloading", "paused")
        )
        done_cnt = sum(1 for j in all_jobs if j.get("status") == "completed")
        fail_cnt = sum(1 for j in all_jobs if j.get("status") in ("failed", "cancelled"))
        self.tab_btns["active"].setText(f"진행/대기 ({active_cnt})")
        self.tab_btns["completed"].setText(f"완료 ({done_cnt})")
        self.tab_btns["failed"].setText(f"실패/취소 ({fail_cnt})")
        self.tab_btns["all"].setText(f"전체 ({len(all_jobs)})")

        # 탭/출처/검색 필터링
        filtered: list[dict[str, Any]] = []
        for j in all_jobs:
            st = j.get("status", "")
            if self._current_tab == "active" and st not in ("queued", "resolving", "downloading", "paused"):
                continue
            if self._current_tab == "completed" and st != "completed":
                continue
            if self._current_tab == "failed" and st not in ("failed", "cancelled"):
                continue
            if self._source_filter == "auto" and not j.get("is_auto"):
                continue
            if self._source_filter == "manual" and j.get("is_auto"):
                continue
            if self._search_text:
                hay = " ".join(
                    str(x or "")
                    for x in (
                        j.get("filename"),
                        j.get("source_title"),
                        j.get("subfolder"),
                        j.get("download_dir"),
                        j.get("original_url"),
                        j.get("service_name"),
                    )
                ).lower()
                if self._search_text not in hay:
                    continue
            filtered.append(j)

        # 변경 감지 시그니처 (깜빡임 방지)
        sig = "|".join(
            f"{j.get('id')}:{j.get('status')}:{int(float(j.get('progress') or 0))}:{j.get('downloaded_bytes')}:{j.get('speed_str')}:{j.get('error_message')}:{j.get('capture_status')}"
            for j in filtered
        )
        if not force and sig == self._last_render_signature:
            return
        self._last_render_signature = sig

        # 선택된 작업 ID 기억
        selected_ids: set[str] = set()
        for sel in self.jobs_tree.selectedItems():
            jd = sel.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(jd, dict) and jd.get("id"):
                selected_ids.add(str(jd["id"]))

        self.jobs_tree.setUpdatesEnabled(False)
        self.jobs_tree.clear()

        # group_id 기준 묶기
        grouped: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for j in filtered:
            gid = str((j.get("options") or {}).get("group_id") or j.get("group_id") or j.get("id"))
            if gid not in grouped:
                grouped[gid] = []
                order.append(gid)
            grouped[gid].append(j)

        for gid in order:
            members = grouped[gid]
            if len(members) == 1:
                ti = self._make_job_tree_item(members[0])
                self.jobs_tree.addTopLevelItem(ti)
                self._attach_progress_bar(ti, members[0])
                if str(members[0].get("id")) in selected_ids:
                    ti.setSelected(True)
            else:
                primary = members[0]
                done_m = sum(1 for m in members if m.get("status") == "completed")
                tot_bytes = sum(int(m.get("total_bytes") or 0) for m in members)
                dl_bytes = sum(int(m.get("downloaded_bytes") or 0) for m in members)
                pct = (dl_bytes / tot_bytes * 100.0) if tot_bytes > 0 else (done_m / len(members) * 100.0)
                g_speed = sum(float(m.get("speed_bps") or 0) for m in members if m.get("status") == "downloading")
                title = str(primary.get("source_title") or primary.get("filename") or gid)
                g_cap_suffix = ""
                g_cap_statuses = [str(m.get("capture_status") or "").strip().lower() for m in members]
                if "capturing" in g_cap_statuses:
                    g_cap_suffix = " · 📸 캡처 중..."
                elif "done" in g_cap_statuses:
                    g_cap_suffix = " · 📸 캡처 완료"
                elif "failed" in g_cap_statuses:
                    g_cap_suffix = " · 📸 캡처 실패"
                g_item = QTreeWidgetItem(
                    [
                        f"📂 {title} ({len(members)}개 파일)",
                        f"{done_m}/{len(members)} 완료{g_cap_suffix}",
                        "",
                        f"{format_bytes(dl_bytes)} / {format_bytes(tot_bytes)}" if tot_bytes else f"{format_bytes(dl_bytes)}",
                        f"{format_bytes(int(g_speed))}/s" if g_speed > 0 else "-",
                        str(primary.get("service_name") or ""),
                    ]
                )
                g_item.setData(0, Qt.ItemDataRole.UserRole, {"_group_jobs": members, "download_dir": primary.get("download_dir")})
                g_item.setData(0, Qt.ItemDataRole.UserRole + 1, gid)
                self.jobs_tree.addTopLevelItem(g_item)
                self._attach_progress_bar(g_item, {"progress": pct, "status": "completed" if done_m == len(members) else "downloading"})

                for m in members:
                    ci = self._make_job_tree_item(m)
                    g_item.addChild(ci)
                    self._attach_progress_bar(ci, m)
                    if str(m.get("id")) in selected_ids:
                        ci.setSelected(True)
                if gid in self._expanded_groups:
                    g_item.setExpanded(True)

        self.jobs_tree.setUpdatesEnabled(True)

    def _make_job_tree_item(self, j: dict[str, Any]) -> QTreeWidgetItem:
        st_label, st_color = _status_korean(str(j.get("status") or ""), j)
        cap_st = str(j.get("capture_status") or "").strip().lower()
        if cap_st == "capturing":
            st_label = f"{st_label} · 📸 캡처 중..."
        elif cap_st == "done":
            st_label = f"{st_label} · 📸 캡처 완료"
        elif cap_st == "failed":
            st_label = f"{st_label} · 📸 캡처 실패"
        fname = str(j.get("filename") or j.get("original_url") or "알 수 없음")
        src = str(j.get("source_title") or "").strip()
        prefix = "🤖 " if j.get("is_auto") else ""
        disp = f"{prefix}{fname}" + (f"  [{src}]" if src and src != fname else "")
        dl_b = int(j.get("downloaded_bytes") or 0)
        tot_b = int(j.get("total_bytes") or 0)
        size_str = f"{format_bytes(dl_b)} / {format_bytes(tot_b)}" if tot_b > 0 else format_bytes(dl_b)
        t_badge = _format_transfer_badge(j)
        speed_eta = (
            " · ".join(
                p for p in (t_badge, str(j.get("speed_str") or ""), str(j.get("eta_str") or "")) if p
            )
            if j.get("status") == "downloading"
            else str(j.get("error_message") or "")[:60]
        )
        ti = QTreeWidgetItem(
            [disp, st_label, "", size_str, speed_eta, str(j.get("service_name") or "")]
        )
        ti.setForeground(1, QColor(st_color))
        if cap_st == "failed" and j.get("capture_error"):
            ti.setToolTip(1, f"페이지 캡처 실패: {j.get('capture_error')}")
        if j.get("error_message"):
            ti.setToolTip(0, str(j["error_message"]))
            ti.setToolTip(4, str(j["error_message"]))
        ti.setData(0, Qt.ItemDataRole.UserRole, j)
        return ti

    def _attach_progress_bar(self, item: QTreeWidgetItem, j: dict[str, Any]) -> None:
        pb = QProgressBar()
        pb.setRange(0, 100)
        val = max(0, min(100, int(round(float(j.get("progress") or 0)))))
        pb.setValue(val)
        st = j.get("status", "")
        if st == "completed":
            pb.setStyleSheet("QProgressBar::chunk { background-color: #10b981; }")
        elif st == "failed":
            pb.setStyleSheet("QProgressBar::chunk { background-color: #ef4444; }")
        elif st == "paused":
            pb.setStyleSheet("QProgressBar::chunk { background-color: #f59e0b; }")
        ti = j.get("transfer_info") if isinstance(j.get("transfer_info"), dict) else None
        pm = ti.get("piece_map") if (ti and st == "downloading") else None
        if isinstance(pm, list) and pm:
            box = QWidget()
            blay = QVBoxLayout(box)
            blay.setContentsMargins(0, 1, 0, 1)
            blay.setSpacing(2)
            blay.addWidget(pb)
            blay.addWidget(PieceMapBar(pm, box))
            self.jobs_tree.setItemWidget(item, 2, box)
        else:
            self.jobs_tree.setItemWidget(item, 2, pb)

    # --- 작업 제어 액션 ---
    def _selected_job_dicts(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in self.jobs_tree.selectedItems():
            data = item.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(data, dict):
                continue
            if "_group_jobs" in data:
                for m in data["_group_jobs"]:
                    jid = str(m.get("id") or "")
                    if jid and jid not in seen:
                        seen.add(jid)
                        out.append(m)
            elif data.get("id"):
                jid = str(data["id"])
                if jid not in seen:
                    seen.add(jid)
                    out.append(data)
        return out

    def _act_on_selected(self, action: str) -> None:
        jobs = self._selected_job_dicts()
        if not jobs:
            return
        for j in jobs:
            jid = str(j["id"])
            if action == "pause":
                self.download_manager.pause_job(jid)
            elif action == "resume":
                self.download_manager.resume_job(jid)
            elif action == "retry":
                self.download_manager.retry_job(jid, force_download=False)
            elif action == "force_retry":
                self.download_manager.retry_job(jid, force_download=True)
            elif action == "cancel":
                self.download_manager.cancel_job(jid)
            elif action == "delete":
                self.download_manager.remove_job(jid)
            elif action == "open_dir":
                _open_folder(str(j.get("download_dir") or ""))
                break
        self._render_jobs(force=True)

    def _open_job_context_menu(self, pos) -> None:
        if not self._selected_job_dicts():
            return
        menu = QMenu(self)
        for text, act in (
            ("⏸ 일시정지", "pause"),
            ("▶ 재개 / 대용량 승인", "resume"),
            ("🔄 재시도", "retry"),
            ("⚡ 강제 다운로드 (HTML 허용)", "force_retry"),
            ("⏹ 취소", "cancel"),
            ("📂 저장 폴더 열기", "open_dir"),
            ("🗑 목록에서 삭제", "delete"),
        ):
            a = QAction(text, menu)
            a.triggered.connect(lambda _=False, ac=act: self._act_on_selected(ac))
            menu.addAction(a)
        menu.exec(self.jobs_tree.viewport().mapToGlobal(pos))

    def _retry_all_failed(self) -> None:
        all_jobs = self.download_manager.get_all_jobs()
        cnt = 0
        for j in all_jobs:
            if j.get("status") == "failed":
                if self.download_manager.retry_job(str(j["id"]), force_download=False):
                    cnt += 1
        self._show_status_msg(f"🔄 실패 작업 {cnt}건을 다시 시도합니다.")
        self._render_jobs(force=True)

    def _clear_jobs(self, flt: str) -> None:
        removed = self.download_manager.clear_jobs(status_filter=flt)
        self._show_status_msg(f"목록 {removed}건을 비웠습니다.")
        self._render_jobs(force=True)

    def _open_settings(self, initial_tab: int = 0) -> None:
        dlg = SettingsDialog(
            self,
            download_manager=self.download_manager,
            watcher_plugin_manager=self.watcher_plugin_manager,
            on_settings_saved=self.on_settings_saved,
            log_file=self.log_file,
        )
        if 0 <= initial_tab < dlg.nav_list.count():
            dlg.nav_list.setCurrentRow(initial_tab)
        dlg.exec()

    def _show_status_msg(self, msg: str) -> None:
        self.status_bar.showMessage(msg, 4000)

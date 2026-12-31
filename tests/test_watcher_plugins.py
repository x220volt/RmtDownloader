"""JSON 선언형 자동 다운로드 감시 플러그인 시스템 단위 테스트."""

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from downloader.watcher_plugins import (
    WatcherPluginManager,
    render_template_str,
    validate_plugin_manifest,
)


class FakeResponse:
    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self.encoding = "utf-8"


class WatcherPluginTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.td.cleanup)
        base = Path(self.td.name)
        self.plugins_dir = base / "plugins"
        self.state_dir = base / "state"
        self.config_file = base / "config.json"
        self.templates_dir = Path(__file__).resolve().parent.parent / "watcher_plugin_templates"
        self.dm = MagicMock()
        self.dm.add_urls.side_effect = lambda cands, **kw: [
            {"id": f"job-{i}", "url": c["url"]} for i, c in enumerate(cands)
        ]

    def _make_manager(self):
        return WatcherPluginManager(
            settings_getter=lambda: {},
            download_manager=self.dm,
            plugins_dir=self.plugins_dir,
            state_dir=self.state_dir,
            config_file=self.config_file,
            templates_dir=self.templates_dir,
        )

    def test_validate_manifest_rules(self):
        ok, err = validate_plugin_manifest({"id": "Bad ID!", "name": "X", "list": {"parser": "html", "item_selector": "tr"}})
        self.assertFalse(ok)
        self.assertIn("id", err)

        ok, err = validate_plugin_manifest({"id": "good_id", "name": "Good", "list": {"parser": "unknown"}})
        self.assertFalse(ok)

        ok, err = validate_plugin_manifest({
            "id": "good_board",
            "name": "Good Board",
            "list": {"parser": "html", "item_selector": "tr.row"},
            "detail": {"parser": "html"},
        })
        self.assertTrue(ok, err)

    def test_render_template_str(self):
        out = render_template_str("https://api.example.com/{{board}}?p={{page}}", {"board": "games", "page": 2})
        self.assertEqual(out, "https://api.example.com/games?p=2")

    def test_bundled_reference_templates_are_valid_and_exclude_private_kone(self):
        mgr = self._make_manager()
        templates = mgr.list_templates()
        ids = {t["id"] for t in templates}
        self.assertIn("example_html_board", ids)
        self.assertIn("example_rss_feed", ids)
        self.assertIn("example_json_api", ids)
        self.assertNotIn("kone_watcher", ids)

    def test_html_board_install_seed_check_and_keyword_filter(self):
        mgr = self._make_manager()
        manifest = {
            "id": "test_html",
            "name": "HTML 테스트 게시판",
            "version": "1.0.0",
            "fetch": {"url": "{{board_url}}"},
            "list": {
                "parser": "html",
                "item_selector": "tr.post-row",
                "link_selector": "a.title",
                "id_regex": "/p/(\\d+)",
                "title_selector": "a.title",
                "category_selector": "td.cat",
            },
            "detail": {"parser": "html", "content_selector": ".body", "decode_base64": True},
        }
        res = mgr.install_plugin(
            manifest,
            initial_config={
                "board_url": "https://board.example.com/list",
                "include_keywords": "한글패치",
                "exclude_keywords": "질문",
            },
        )
        self.assertTrue(res["success"])

        board_html_v1 = """
        <table>
          <tr class="post-row"><td class="cat">공지</td><td><a class="title" href="/p/1">[공지] 필독</a></td></tr>
          <tr class="post-row"><td class="cat">정보</td><td><a class="title" href="/p/100">게임A 한글패치 v1.0</a></td></tr>
          <tr class="post-row"><td class="cat">질문</td><td><a class="title" href="/p/101">게임B 한글패치 질문</a></td></tr>
        </table>
        """
        b64_link = base64.b64encode(b"https://gofile.io/d/AbCdEf12").decode()
        detail_html = f'<div class="body"><p>다운로드: {b64_link}</p></div>'

        def fake_get(url, **kw):
            if url.endswith("/list"):
                return FakeResponse(board_html_v1)
            return FakeResponse(detail_html)

        with patch("downloader.watcher_plugins.requests.get", side_effect=fake_get):
            # Manual check processes post 100 (matches include) and filters out post 101 (matches exclude)
            check_res = mgr.check_now("test_html")
            self.assertTrue(check_res["success"])
            self.assertEqual(check_res["downloads_added"], 1)
            self.dm.add_urls.assert_called_once()
            added_cands = self.dm.add_urls.call_args[0][0]
            self.assertEqual(added_cands[0]["url"], "https://gofile.io/d/AbCdEf12")

            # Second check sees no new posts
            check_res2 = mgr.check_now("test_html")
            self.assertTrue(check_res2["success"])
            self.assertEqual(check_res2["new_posts_count"], 0)

    def test_json_api_and_rss_dry_run_preview(self):
        mgr = self._make_manager()

        api_manifest = {
            "id": "api_test",
            "name": "API Test",
            "fetch": {"url": "{{board_url}}"},
            "list": {
                "parser": "json_api",
                "items_path": "data.items",
                "id_field": "id",
                "title_field": "title",
                "url_template": "https://api.example.com/item/{{id}}",
            },
        }
        api_body = json.dumps({"data": {"items": [{"id": 42, "title": "Release v2"}]}})
        with patch("downloader.watcher_plugins.requests.get", return_value=FakeResponse(api_body)):
            res = mgr.test_plugin_manifest(api_manifest, {"board_url": "https://api.example.com/list"})
            self.assertTrue(res["success"])
            self.assertEqual(res["total_posts"], 1)
            self.assertEqual(res["posts"][0]["url"], "https://api.example.com/item/42")

        rss_manifest = {
            "id": "rss_test",
            "name": "RSS Test",
            "fetch": {"url": "{{board_url}}"},
            "list": {"parser": "rss"},
            "detail": {"parser": "none"},
        }
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>Feed</title>
          <item><guid>g1</guid><title>Patch ZIP</title><link>https://example.com/patch.zip</link></item>
        </channel></rss>"""
        with patch("downloader.watcher_plugins.requests.get", return_value=FakeResponse(rss_xml)):
            res = mgr.test_plugin_manifest(
                rss_manifest,
                {"board_url": "https://example.com/feed.xml"},
                inspect_first_post=True,
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["posts"][0]["title"], "Patch ZIP")
            self.assertEqual(res["sample_links"], ["https://example.com/patch.zip"])

    def test_export_and_uninstall(self):
        mgr = self._make_manager()
        res = mgr.install_template("example_rss_feed")
        self.assertTrue(res["success"])
        exported = mgr.export_plugin("example_rss_feed")
        self.assertIsNotNone(exported)
        assert exported is not None
        self.assertEqual(exported["id"], "example_rss_feed")

        del_res = mgr.uninstall_plugin("example_rss_feed")
        self.assertTrue(del_res["success"])
        self.assertIsNone(mgr.get_instance("example_rss_feed"))

    def test_filename_blacklist_filters_apk_in_download_manager(self):
        from downloader.manager import DownloadManager

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        dm = DownloadManager(
            settings_getter=lambda: {
                "download_dir": td.name,
                "max_concurrent_downloads": 1,
                "check_duplicate_url": False,
                "use_aria2_http": False,
            }
        )
        self.addCleanup(dm.stop)

        # Single-file .apk should be cancelled by file_exclude_keywords="apk"
        with patch("downloader.manager.default_dispatcher.resolve") as mock_resolve:
            mock_resolve.return_value = {
                "url": "https://cdn.example.com/Game-Elite.apk",
                "filename": "Game-Elite.apk",
                "source_service": "Direct Link",
            }
            job = dm.add_url(
                "https://cdn.example.com/Game-Elite.apk",
                options={"file_exclude_keywords": "apk"},
            )
            import time

            deadline = time.time() + 5
            while time.time() < deadline and job.status in ("queued", "resolving"):
                time.sleep(0.05)
            self.assertEqual(job.status, "cancelled")
            self.assertIn("파일명 필터 제외", job.error_message)
            self.assertIn("apk", job.error_message)

    def test_detail_link_filter_excludes_board_navigation_and_non_download_urls(self):
        mgr = self._make_manager()
        manifest = {
            "id": "nav_filter_test",
            "name": "Nav Filter Test",
            "fetch": {"url": "{{board_url}}"},
            "list": {"parser": "html", "item_selector": "a.post"},
            "detail": {"parser": "html", "content_selector": ""},
        }
        mgr.install_plugin(manifest, initial_config={"board_url": "https://board.example.com/s/test"})
        inst = mgr.get_instance("nav_filter_test")
        assert inst is not None

        noisy_html = """
        <html><body>
          <nav>
            <a href="https://board.example.com/s/test">Home</a>
            <a href="https://board.example.com/s/test?category=abc">Cat1</a>
            <a href="https://board.example.com/s/test/post123?p=1">Page1</a>
            <a href="https://board.example.com/s/test/otherPost999">Sidebar Post</a>
            <a href="https://youtu.be/dQw4w9WgXcQ">Video</a>
            <a href="https://cdn.example.com/banner.png">Banner</a>
          </nav>
          <main>
            <a href="https://gofile.io/d/RealDownload1">Download</a>
          </main>
        </body></html>
        """
        with patch("downloader.watcher_plugins.requests.get", return_value=FakeResponse(noisy_html)):
            cands = inst.extract_links_from_post({"id": "post123", "url": "https://board.example.com/s/test/post123"})
            self.assertEqual([c["url"] for c in cands], ["https://gofile.io/d/RealDownload1"])

    def test_flask_api_watcher_plugin_config_accepts_boolean_subfolder_and_keywords(self):
        import app as app_module

        mgr = self._make_manager()
        mgr.install_template("example_html_board")
        with (
            patch.object(app_module, "watcher_plugin_manager", mgr),
            patch.object(
                app_module,
                "load_settings",
                return_value={"auth_username": "admin", "auth_password": "pw"},
            ),
        ):
            client = app_module.app.test_client()
            resp = client.post(
                "/api/watcher-plugins/example_html_board/config",
                headers={"X-Auth-User": "admin", "X-Auth-Password": "pw"},
                json={
                    "enabled": False,
                    "board_url": "https://example.com/board",
                    "interval_sec": 300,
                    "subfolder": True,
                    "include_keywords": "한글, 패치",
                    "exclude_keywords": "질문",
                    "file_include_keywords": "zip",
                    "file_exclude_keywords": "apk",
                },
            )
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            body = resp.get_json()
            self.assertTrue(body["success"])
            self.assertEqual(body["config"]["include_keywords"], "한글, 패치")
            self.assertEqual(body["config"]["file_exclude_keywords"], "apk")
            self.assertTrue(body["config"]["subfolder"])

    def test_nested_base_subfolder_per_plugin_and_manager_path_join(self):
        import os
        from downloader.manager import DownloadJob, DownloadManager

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        dm = DownloadManager(settings_getter=lambda: {"download_dir": td.name})
        self.addCleanup(dm.stop)

        job = DownloadJob(
            url="https://gofile.io/d/AbCdEf12",
            download_dir=td.name,
            options={"subfolder": "DC_레트로게임기/../게임A 한글패치"},
        )
        dm._apply_subfolder_and_capture(job, {"filename": "patch.zip"}, {"auto_subfolder": True})
        expected = os.path.join(td.name, "DC_레트로게임기", "게임A 한글패치")
        self.assertEqual(os.path.normpath(job.download_dir), os.path.normpath(expected))
        self.assertTrue(os.path.isdir(expected))

    def test_cookie_prefix_strip_and_outbound_proxy_fallback(self):
        import requests as req_mod

        mgr = self._make_manager()
        mgr.install_template("example_html_board")
        inst = mgr.get_instance("example_html_board")
        assert inst is not None

        headers = inst._build_headers({"cookie": "Cookie: PHPSESSID=abc123; foo=bar"})
        self.assertEqual(headers["Cookie"], "PHPSESSID=abc123; foo=bar")

        call_proxies = []

        def fake_get(url, **kw):
            call_proxies.append(kw.get("proxies"))
            if not kw.get("proxies"):
                raise req_mod.ConnectionError("SNI reset")
            return FakeResponse("<html><body>ok</body></html>", 200)

        with (
            patch("downloader.watcher_plugins.requests.get", side_effect=fake_get),
            patch(
                "downloader.watcher_plugins.load_settings",
                return_value={"outbound_proxy_enabled": True, "outbound_proxy": "socks5h://127.0.0.1:40000"},
            ),
        ):
            code, text, _ = inst._http_get_text("https://blocked.example.com/", headers)
            self.assertEqual(code, 200)
            self.assertIn("ok", text)
            self.assertEqual(call_proxies[0], None)
            self.assertEqual(
                call_proxies[1],
                {"http": "socks5h://127.0.0.1:40000", "https": "socks5h://127.0.0.1:40000"},
            )

    def test_auto_download_max_gb_pauses_large_auto_job_until_resumed(self):
        import time
        from downloader.manager import DownloadManager

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        dm = DownloadManager(
            settings_getter=lambda: {
                "download_dir": td.name,
                "max_concurrent_downloads": 1,
                "check_duplicate_url": False,
                "use_aria2_http": False,
                "auto_download_max_gb": 100,
            }
        )
        self.addCleanup(dm.stop)

        with patch("downloader.manager.default_dispatcher.resolve") as mock_resolve:
            mock_resolve.return_value = {
                "url": "https://cdn.example.com/huge_collection.zip",
                "filename": "huge_collection.zip",
                "file_size": 120 * (1024**3),
                "source_service": "Direct Link",
            }
            job = dm.add_url(
                "https://cdn.example.com/huge_collection.zip",
                is_auto=True,
            )
            deadline = time.time() + 5
            while time.time() < deadline and job.status in ("queued", "resolving"):
                time.sleep(0.05)

            self.assertEqual(job.status, "paused")
            self.assertTrue(job.options.get("awaiting_size_approval"))
            self.assertIn("승인 대기", job.error_message)
            self.assertEqual(job.total_bytes, 120 * (1024**3))

            # User approves via resume_job -> marks size_limit_approved=True
            resumed = dm.resume_job(job.id)
            self.assertTrue(resumed)
            self.assertTrue(job.options.get("size_limit_approved"))
            self.assertFalse(job.options.get("awaiting_size_approval"))

    def test_check_now_dry_run_skips_downloads_and_preserves_seen_posts(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        dm = MagicMock()
        dm.add_urls.return_value = [{"id": "job1"}]
        dm.get_all_jobs.return_value = []
        dm.get_history.return_value = []

        mgr = WatcherPluginManager(
            settings_getter=lambda: {},
            download_manager=dm,
            plugins_dir=root / "plugins",
            state_dir=root / "state",
            config_file=root / "cfg.json",
        )
        manifest = {
            "id": "dryrun_board",
            "name": "DryRun Board",
            "version": "1.0.0",
            "fetch": {"url": "https://board.example.com/list"},
            "list": {
                "parser": "html",
                "item_selector": "li.post",
                "link_selector": "a",
                "title_selector": "a",
                "id_regex": r"/(\d+)$",
            },
            "detail": {"parser": "html", "content_selector": ".body"},
        }
        install_res = mgr.install_plugin(manifest)
        self.assertTrue(install_res["success"])

        list_html = '<ul><li class="post"><a href="/p/101">새 게임 패치</a></li></ul>'
        detail_html = '<div class="body"><a href="https://gofile.io/d/AbCdEf12">다운</a></div>'

        def fake_get(url, **kwargs):
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = lambda: None
            resp.text = list_html if "/list" in url else detail_html
            return resp

        with patch("downloader.watcher_plugins.requests.get", side_effect=fake_get):
            res = mgr.check_now("dryrun_board", dry_run=True)

        self.assertTrue(res["success"])
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["downloads_added"], 0)
        self.assertEqual(res["dry_run_candidates"], 1)
        dm.add_urls.assert_not_called()

        inst = mgr.get_instance("dryrun_board")
        self.assertIsNotNone(inst)
        assert inst is not None
        self.assertEqual(len(inst._seen_posts), 0)
        logs = inst.get_status()["recent_logs"]
        self.assertTrue(any(lg.get("status") == "dry_run" for lg in logs))

    def test_max_posts_per_check_paces_one_post_per_cycle_and_browser_detail(self):
        from downloader.watcher_plugins import validate_plugin_manifest

        # max_posts_per_check=1 + skip_empty_title + browser detail + first_link_only 동작 검증
        manifest = {
            "id": "paced_browser_board",
            "name": "Paced Browser Board",
            "version": "1.0.0",
            "fetch": {"url": "{{board_url}}"},
            "list": {
                "parser": "html",
                "item_selector": "a[href*='/posts/']",
                "id_regex": r"/posts/(\d+)/",
                "skip_empty_title": True,
            },
            "detail": {
                "parser": "browser",
                "content_selector": "#version-links",
                "wait_selector": "#version-links a[href]",
                "wait_sec": 1.0,
                "decode_base64": False,
                "unshorten_urls": False,
                "only_downloadable": False,
                "first_link_only": True,
            },
            "settings_schema": [
                {"key": "board_url", "type": "url", "default": "https://board.example.com/posts?sort=added"},
                {"key": "interval_sec", "type": "number", "default": 60},
                {"key": "max_posts_per_check", "type": "number", "default": 1},
            ],
        }
        ok, err = validate_plugin_manifest(manifest)
        self.assertTrue(ok, err)

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        dm = MagicMock()
        dm.add_urls.return_value = [{"id": "job1"}]
        dm.get_all_jobs.return_value = []
        dm.get_history.return_value = []

        mgr = WatcherPluginManager(
            settings_getter=lambda: {},
            download_manager=dm,
            plugins_dir=root / "plugins",
            state_dir=root / "state",
            config_file=root / "cfg.json",
        )
        self.assertTrue(mgr.install_plugin(manifest)["success"])

        list_html = """
        <div>
          <a href="https://board.example.com/posts/200/item-new"></a>
          <a href="https://board.example.com/posts/200/item-new">새 자료 게시물 v1.0</a>
          <a href="https://board.example.com/posts/100/item-old"></a>
          <a href="https://board.example.com/posts/100/item-old">이전 자료 게시물 v1.2</a>
        </div>
        """
        detail_htmls = {
            "https://board.example.com/posts/100/item-old": (
                '<div id="version-links">'
                '<a href="https://board.example.com/posts/100/item-old">내부링크</a>'
                '<a href="https://blog.naver.com/tester/111">v1.2 배포처</a>'
                '<a href="https://blog.naver.com/tester/110">v1.1 구버전</a>'
                "</div>"
            ),
            "https://board.example.com/posts/200/item-new": (
                '<div id="version-links">'
                '<a href="https://github.com/tester/patch-repo/releases/tag/v1.0">v1.0 배포처</a>'
                "</div>"
            ),
        }

        def fake_get(url, **kwargs):
            resp = MagicMock(status_code=200, text=list_html)
            resp.raise_for_status = lambda: None
            return resp

        browser_calls = []

        def fake_browser_fetch(url, **kwargs):
            browser_calls.append(url)
            return detail_htmls[url]

        with (
            patch("downloader.watcher_plugins.requests.get", side_effect=fake_get),
            patch(
                "downloader.browser_solver.StealthBrowserSolver.fetch_html",
                side_effect=fake_browser_fetch,
            ),
        ):
            # 1회차: 오래된 새 글(100) 1건만 처리, 200은 다음 주기로 보류
            res1 = mgr.check_now("paced_browser_board", dry_run=False)
            self.assertTrue(res1["success"])
            self.assertEqual(res1["downloads_added"], 1)
            self.assertEqual(browser_calls, ["https://board.example.com/posts/100/item-old"])
            added_cands1 = dm.add_urls.call_args_list[0].args[0]
            self.assertEqual(len(added_cands1), 1)
            self.assertEqual(added_cands1[0]["url"], "https://blog.naver.com/tester/111")
            self.assertIn("다음 주기 처리", res1["message"])

            # 2회차: 남은 새 글(200) 1건 처리
            res2 = mgr.check_now("paced_browser_board", dry_run=False)
            self.assertTrue(res2["success"])
            self.assertEqual(res2["downloads_added"], 1)
            self.assertEqual(
                browser_calls,
                [
                    "https://board.example.com/posts/100/item-old",
                    "https://board.example.com/posts/200/item-new",
                ],
            )
            added_cands2 = dm.add_urls.call_args_list[1].args[0]
            self.assertEqual(
                added_cands2[0]["url"],
                "https://github.com/tester/patch-repo/releases/tag/v1.0",
            )

    def test_recent_logs_reflect_failed_download_job_instead_of_downloaded(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        root = Path(td.name)

        fake_job = MagicMock()
        fake_job.source_url = "https://board.example.com/posts/999"
        fake_job.original_url = "https://board.example.com/posts/999"
        fake_job.options = {"source_url": "https://board.example.com/posts/999"}
        fake_job.status = "failed"
        fake_job.error_message = "링크 분석 실패: 다운로드 링크 없음"

        dm = MagicMock()
        dm.jobs = {"j1": fake_job}
        dm.add_urls.return_value = [{"id": "j1"}]

        mgr = WatcherPluginManager(
            settings_getter=lambda: {},
            download_manager=dm,
            plugins_dir=root / "plugins",
            state_dir=root / "state",
            config_file=root / "cfg.json",
        )
        manifest = {
            "id": "status_sync_board",
            "name": "Status Sync Board",
            "version": "1.0.0",
            "fetch": {"url": "https://board.example.com/list"},
            "list": {"parser": "html", "item_selector": "a"},
            "detail": {"parser": "none"},
        }
        self.assertTrue(mgr.install_plugin(manifest)["success"])
        res = mgr.download_post(
            "status_sync_board",
            "https://board.example.com/posts/999",
            post_title="테스트 글",
            post_id="999",
        )
        self.assertTrue(res["success"])

        inst = mgr.get_instance("status_sync_board")
        assert inst is not None
        st = inst.get_status()
        self.assertEqual(st["summary_counts"]["downloaded"], 0)
        self.assertEqual(st["summary_counts"]["failed"], 1)
        self.assertEqual(st["recent_logs"][0]["status"], "failed")
        self.assertIn("다운로드 실패", st["recent_logs"][0]["message"])

    def test_browser_board_match_and_scan_page_html_filters_seen_and_keywords(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        dm = MagicMock()
        mgr = WatcherPluginManager(
            settings_getter=lambda: {},
            download_manager=dm,
            plugins_dir=root / "plugins",
            state_dir=root / "state",
            config_file=root / "cfg.json",
        )
        manifest = {
            "id": "browser_scan_board",
            "name": "브라우저 스캔 게시판",
            "version": "1.0.0",
            "fetch": {"url": "{{board_url}}"},
            "list": {
                "parser": "html",
                "item_selector": "tr.row",
                "id_attr": "data-no",
                "link_selector": "a.tit",
                "title_selector": "a.tit",
                "category_selector": "td.cat",
                "notice_categories": ["공지"],
            },
            "detail": {"parser": "html"},
            "settings_schema": [
                {"key": "board_url", "type": "url", "default": "https://gall.example.com/board/lists/?id=retro&mode=rec"},
                {"key": "base_subfolder", "type": "text", "default": "BoardFolder"},
                {"key": "exclude_keywords", "type": "text", "default": "질문"},
            ],
        }
        self.assertTrue(mgr.install_plugin(manifest)["success"])

        # 페이지 번호(page=2)가 붙어도 일치해야 함
        matches = mgr.find_matching_board_plugins("https://gall.example.com/board/lists/?id=retro&mode=rec&page=2")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["id"], "browser_scan_board")
        self.assertEqual(mgr.find_matching_board_plugins("https://other.example.com/board"), [])

        # 기존 확인 글(101) 미리 등록
        inst = mgr.get_instance("browser_scan_board")
        assert inst is not None
        inst._seen_posts["101"] = None

        sample_html = """
        <table>
          <tr class="row" data-no="1"><td class="cat">공지</td><td><a class="tit" href="/board/view/?id=retro&no=1">필독 공지</a></td></tr>
          <tr class="row" data-no="103"><td class="cat">자료</td><td><a class="tit" href="/board/view/?id=retro&no=103">신규 한글패치 v1.0</a></td></tr>
          <tr class="row" data-no="102"><td class="cat">일반</td><td><a class="tit" href="/board/view/?id=retro&no=102">실행 질문드립니다</a></td></tr>
          <tr class="row" data-no="101"><td class="cat">자료</td><td><a class="tit" href="/board/view/?id=retro&no=101">이미 받은 패치</a></td></tr>
        </table>
        """
        scan_res = mgr.scan_board_page_html(
            "https://gall.example.com/board/lists/?id=retro&mode=rec&page=2",
            sample_html,
        )
        self.assertTrue(scan_res["success"])
        self.assertEqual(scan_res["seen_count"], 1)
        self.assertEqual(scan_res["filtered_count"], 1)
        self.assertEqual(len(scan_res["new_posts"]), 1)
        self.assertEqual(scan_res["new_posts"][0]["id"], "103")
        self.assertEqual(scan_res["base_subfolder"], "BoardFolder")


if __name__ == "__main__":
    unittest.main()

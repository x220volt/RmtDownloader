"""블로그스팟 및 HTML 다운로드 방지/웹페이지 리졸버 단위 테스트."""

import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import urlparse

from downloader.resolvers import default_dispatcher
from downloader.resolvers.webpage import WebPageResolver
from downloader.engine import _validate_file_response


class TestWebPageAndHtmlDownloadRejection(unittest.TestCase):
    def setUp(self):
        self.wp_resolver = WebPageResolver()

    def test_blogspot_url_routed_to_webpage_resolver(self):
        url = "https://rom-kor-patch.blogspot.com/2026/10/sfc-cyber-knight-korean-patch.html"
        self.assertTrue(self.wp_resolver.can_handle(url))

        resolver = default_dispatcher.get_resolver(url)
        self.assertIsInstance(resolver, WebPageResolver)

    def test_githubio_project_routed_to_webpage_resolver(self):
        url = "https://ievy3.github.io/projects/dunamis15/"
        self.assertTrue(self.wp_resolver.can_handle(url))

        resolver = default_dispatcher.get_resolver(url)
        self.assertIsInstance(resolver, WebPageResolver)

    def test_general_html_url_routed_to_webpage_resolver(self):
        # 일반 웹페이지 .html URL도 DirectResolver가 아닌 WebPageResolver로 라우팅됨
        url = "https://example.com/games/retro/patch-v1.html"
        self.assertTrue(self.wp_resolver.can_handle(url))
        resolver = default_dispatcher.get_resolver(url)
        self.assertIsInstance(resolver, WebPageResolver)

    def test_direct_zip_file_not_routed_to_webpage_resolver(self):
        # 실제 바이너리 다운로드 파일은 WebPageResolver가 아니라 DirectResolver 등으로 처리됨
        zip_url = "https://example.com/downloads/game_patch.zip"
        self.assertFalse(self.wp_resolver.can_handle(zip_url))

    def test_html_response_rejected_even_if_url_ends_with_html(self):
        # 사용자가 다운로드 파일로 html을 받는 경우는 없으므로, Content-Type: text/html이면 예외 발생
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.headers = {
            "Content-Type": "text/html; charset=UTF-8",
            "Content-Length": "35000",
        }
        url = "https://rom-kor-patch.blogspot.com/2026/10/sfc-cyber-knight-korean-patch.html"

        with self.assertRaises(ValueError) as ctx:
            _validate_file_response(mock_resp, url, filename="sfc-cyber-knight-korean-patch.html")

        self.assertIn("웹페이지(HTML)가 수신되었습니다", str(ctx.exception))

    def test_resolve_blogspot_mock_html_finds_google_drive_link(self):
        mock_html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>SFC 사이버 나이트 한글 패치</title>
            <meta property="og:title" content="SFC 사이버 나이트 한글 패치">
        </head>
        <body>
            <div class="post-title">SFC 사이버 나이트 한글 패치</div>
            <div class="post-body">
                <p>사이버 나이트 한글 패치 배포합니다.</p>
                <p><a href="https://drive.google.com/uc?export=download&id=1pGVDFmQ_-qY7A5BFahanUb524cFsUIk3">구글 드라이브 다운로드</a></p>
            </div>
        </body>
        </html>
        """
        page_url = "https://rom-kor-patch.blogspot.com/2026/10/sfc-cyber-knight-korean-patch.html"
        _, candidates = self.wp_resolver.extract_candidates_from_html(mock_html, page_url)

        self.assertTrue(len(candidates) >= 1)
        target_url = candidates[0]["url"]
        self.assertIn("drive.google.com", target_url)
        self.assertIn("1pGVDFmQ_-qY7A5BFahanUb524cFsUIk3", target_url)

    def test_resolve_from_html_preserves_post_title_and_page_url(self):
        mock_html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>[XBOX360] 어메이징 스파이더 맨 2 한글패치 배포 : 네이버 블로그</title>
            <meta property="og:title" content="[XBOX360] 어메이징 스파이더 맨 2 한글패치 배포">
        </head>
        <body>
            <div class="se-main-container">
                <a href="https://www.mediafire.com/file/3mq9ze7ivi6lw1h/file.zip">MediaFire 다운로드</a>
            </div>
        </body>
        </html>
        """
        page_url = "https://blog.naver.com/jsyhmju/224446546866"
        with patch("downloader.resolvers.mediafire.MediaFireResolver.resolve") as mock_mf_resolve:
            mock_mf_resolve.return_value = {
                "url": "https://download1593.mediafire.com/token/file.zip",
                "filename": "어메이징_스파이더맨2_한국어_패쳐_1.0.zip",
                "source_service": "MediaFire",
                "article_title": "어메이징_스파이더맨2_한국어_패쳐_1.0",
                "subfolder": "어메이징_스파이더맨2_한국어_패쳐_1.0",
            }
            resolved = self.wp_resolver.resolve_from_html(mock_html, page_url)
            self.assertEqual(resolved["article_title"], "[XBOX360] 어메이징 스파이더 맨 2 한글패치 배포")
            self.assertEqual(resolved["subfolder"], "[XBOX360] 어메이징 스파이더 맨 2 한글패치 배포")
            self.assertEqual(resolved["source_page_url"], page_url)
            self.assertEqual(resolved["filename"], "어메이징_스파이더맨2_한국어_패쳐_1.0.zip")

    def test_extra_jobs_strip_page_html_and_match_parent_subfolder(self):
        mock_html = """
        <!DOCTYPE html>
        <html>
        <head><title>파이널냥이 - 레트로게임기 마이너 갤러리</title></head>
        <body>
            <div class="write_div">
                <a href="https://www.mediafire.com/file/aaa111/part1.zip">Part1</a>
                <a href="https://gofile.io/d/6Z4UHKUD">Part2</a>
            </div>
        </body>
        </html>
        """
        page_url = "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=273180"
        with patch("downloader.resolvers.mediafire.MediaFireResolver.resolve") as mock_mf:
            mock_mf.return_value = {
                "url": "https://download.mediafire.com/part1.zip",
                "filename": "part1.zip",
                "source_service": "MediaFire",
            }
            resolved = self.wp_resolver.resolve_from_html(
                mock_html,
                page_url,
                options={"page_html": mock_html},
            )
            extra_jobs = resolved.get("extra_jobs") or []
            self.assertEqual(len(extra_jobs), 1)
            extra_opts = extra_jobs[0]["options"]
            self.assertNotIn("page_html", extra_opts)
            self.assertNotIn("subfolder", extra_opts)
            self.assertEqual(extra_opts.get("article_title"), "파이널냥이")

    def test_tistory_propagates_external_cloud_error_instead_of_file_not_found(self):
        from downloader.resolvers.tistory import TistoryResolver

        mock_html = """
        <!DOCTYPE html>
        <html>
        <head><title>레고 배트맨 3: 비욘드 고담 V1.0</title></head>
        <body>
            <div class="article-view">
                <p>다운로드: <a href="https://1024terabox.com/s/1-x68vzkRNphYMSWplZTwTA">https://1024terabox.com/s/1-x68vzkRNphYMSWplZTwTA</a></p>
            </div>
        </body>
        </html>
        """
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = mock_html
        mock_resp.raise_for_status = lambda: None

        with (
            patch("downloader.resolvers.tistory.requests.get", return_value=mock_resp),
            patch(
                "downloader.resolvers.terabox.TeraBoxResolver.resolve",
                side_effect=RuntimeError("테라박스 보안 인증(errno: 460030) 필요"),
            ),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                TistoryResolver().resolve("https://mystory38340.tistory.com/17")
            self.assertIn("TeraBox", str(ctx.exception))
            self.assertIn("460030", str(ctx.exception))

    def test_capture_and_shortcut_prefer_origin_post_url_over_cloud_source_page_url(self):
        import tempfile
        from pathlib import Path
        from downloader.manager import DownloadJob, DownloadManager

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        settings = {
            "download_dir": td.name,
            "capture_source_page": True,
            "save_source_url_link": True,
            "auto_subfolder": False,
        }
        dm = DownloadManager(lambda: settings, jobs_file=Path(td.name) / "jobs.json")
        self.addCleanup(dm.stop)

        job = DownloadJob(
            url="https://1024terabox.com/s/1testAbc",
            download_dir=td.name,
            options={
                "source_url": "https://kone.gg/s/retrogame/post123",
                "source_title": "코네 원본 게시글 제목",
            },
        )
        resolved = {
            "url": "https://d.terabox.app/file/xyz",
            "filename": "Game.zip",
            "source_service": "TeraBox",
            "source_page_url": "https://1024terabox.com/s/1testAbc",
            "article_title": "Game",
        }
        captured_args = []
        shortcut_args = []

        def fake_capture(url, dest_dir, title):
            captured_args.append((url, dest_dir, title))

        def fake_shortcut(shortcut_url, dest_dir, **kwargs):
            shortcut_args.append((shortcut_url, kwargs))

        with (
            patch("downloader.browser_solver.capture_full_page_screenshot", side_effect=fake_capture),
            patch("downloader.manager.save_url_shortcut_file", side_effect=fake_shortcut),
            patch("downloader.manager.threading.Thread") as mock_thread,
        ):
            mock_thread.side_effect = lambda target, args=(), **kw: MagicMock(start=lambda: target(*args))
            dm._apply_subfolder_and_capture(job, resolved, settings)

        self.assertEqual(len(captured_args), 1)
        self.assertEqual(captured_args[0][0], "https://kone.gg/s/retrogame/post123")
        self.assertEqual(captured_args[0][2], "코네 원본 게시글 제목")
        self.assertEqual(len(shortcut_args), 1)
        self.assertEqual(shortcut_args[0][0], "https://kone.gg/s/retrogame/post123")
        self.assertEqual(shortcut_args[0][1]["source_page_url"], "https://kone.gg/s/retrogame/post123")
        self.assertEqual(shortcut_args[0][1]["title_hint"], "코네 원본 게시글 제목")

    def test_capture_status_transitions_and_broadcasts(self):
        import tempfile
        from pathlib import Path
        from downloader.manager import DownloadJob, DownloadManager

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        settings = {
            "download_dir": td.name,
            "capture_source_page": True,
            "save_source_url_link": False,
            "auto_subfolder": False,
        }
        dm = DownloadManager(lambda: settings, jobs_file=Path(td.name) / "jobs.json")
        self.addCleanup(dm.stop)

        broadcasts = []
        orig_broadcast = dm._broadcast

        def record_broadcast(event_type, data):
            if event_type == "job_updated":
                broadcasts.append((data.get("id"), data.get("capture_status"), data.get("capture_error")))
            return orig_broadcast(event_type, data)

        dm._broadcast = record_broadcast

        # 1) 성공 케이스: capturing -> done
        job_ok = DownloadJob(
            url="https://example.com/file.zip",
            download_dir=td.name,
            options={"source_url": "https://kone.gg/s/retrogame/ok1", "source_title": "성공 글"},
        )
        with (
            patch("downloader.browser_solver.capture_full_page_screenshot", return_value=str(Path(td.name) / "ok.png")),
            patch("downloader.manager.threading.Thread") as mock_thread,
        ):
            mock_thread.side_effect = lambda target, args=(), **kw: MagicMock(start=lambda: target(*args))
            dm._apply_subfolder_and_capture(job_ok, {"filename": "file.zip"}, settings)

        self.assertEqual(job_ok.capture_status, "done")
        self.assertEqual(job_ok.capture_error, "")
        ok_events = [st for jid, st, _ in broadcasts if jid == job_ok.id]
        self.assertEqual(ok_events, ["capturing", "done"])
        restored_ok = DownloadJob.from_storage_dict(job_ok.to_storage_dict())
        self.assertEqual(restored_ok.capture_status, "done")

        # 2) 실패 케이스: capturing -> failed
        job_fail = DownloadJob(
            url="https://example.com/file2.zip",
            download_dir=td.name,
            options={"source_url": "https://kone.gg/s/retrogame/fail1", "source_title": "실패 글"},
        )
        with (
            patch("downloader.browser_solver.capture_full_page_screenshot", side_effect=RuntimeError("chrome timeout")),
            patch("downloader.manager.threading.Thread") as mock_thread,
        ):
            mock_thread.side_effect = lambda target, args=(), **kw: MagicMock(start=lambda: target(*args))
            dm._apply_subfolder_and_capture(job_fail, {"filename": "file2.zip"}, settings)

        self.assertEqual(job_fail.capture_status, "failed")
        self.assertIn("chrome timeout", job_fail.capture_error)
        fail_events = [st for jid, st, _ in broadcasts if jid == job_fail.id]
        self.assertEqual(fail_events, ["capturing", "failed"])

        # 3) 중단된 capturing 상태 복원 시 초기화
        raw_mid = job_ok.to_storage_dict()
        raw_mid["capture_status"] = "capturing"
        restored_mid = DownloadJob.from_storage_dict(raw_mid)
        self.assertEqual(restored_mid.capture_status, "")

    def test_naver_blog_apostfiles_attachment_extraction(self):
        html = (
            "<html><head><title>슈퍼로봇대전컴팩트 한글패치 : 네이버 블로그</title></head>"
            "<body><div class='se-main-container'>본문 내용</div>"
            "<script>"
            "aPostFiles = [];\n"
            r"""aPostFiles[1] = JSON.parse('[{\"encodedAttachFileName\": \"srw_compact__k-tuttle59.ips\",\"encodedAttachFileUrl\": \"https:\/\/download.blog.naver.com\/open\/abc\/def\/srw_compact__k-tuttle59.ips\",\"attachFileSize\": \"80,967\",\"encodedAttachFileNameByUTF8\": \"srw_compact__k-tuttle59.ips\"}]'.replace(/\\\\\\'/g, ''));"""
            "</script></body></html>"
        )
        resolver = WebPageResolver()
        title, cands = resolver.extract_candidates_from_html(
            html,
            "https://blog.naver.com/PostView.naver?blogId=tuttle59&logNo=62195434",
            {},
        )
        self.assertIn("슈퍼로봇대전컴팩트", title)
        self.assertEqual(len(cands), 1)
        self.assertEqual(
            cands[0]["url"],
            "https://download.blog.naver.com/open/abc/def/srw_compact__k-tuttle59.ips",
        )
        self.assertEqual(cands[0]["name"], "srw_compact__k-tuttle59.ips")

    def test_webpage_resolver_uses_preloaded_page_html_without_refetch_and_strips_on_save(self):
        from downloader.manager import DownloadJob

        dc_url = "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=277740"
        dc_html = (
            "<html><head><title>[FC] 쉐도우 오브 더 닌자 v0.9 - 레트로게임기 갤러리</title></head>"
            "<body><div class='write_div'>"
            "<p>한글패치 배포합니다</p>"
            "<a href='https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view'>다운로드</a>"
            "</div></body></html>"
        )
        resolver = WebPageResolver()
        fake_gd = MagicMock()
        fake_gd.name = "Google Drive"
        fake_gd.can_handle.side_effect = lambda u: "drive.google.com" in u
        fake_gd.resolve.return_value = {
            "url": "https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMnOpQrStUvWxYz",
            "filename": "ShadowOfTheNinja_KR.zip",
            "source_service": "Google Drive",
        }
        with (
            patch.object(resolver, "_fetch_html", side_effect=AssertionError("should not refetch")) as mock_fetch,
            patch("downloader.resolvers.dispatcher.default_dispatcher.resolvers", [fake_gd, resolver]),
        ):
            res = resolver.resolve(dc_url, options={"page_html": dc_html})

        mock_fetch.assert_not_called()
        self.assertEqual(res["filename"], "ShadowOfTheNinja_KR.zip")
        self.assertIn("쉐도우 오브 더 닌자", res["article_title"])

        # jobs.json 저장 시 page_html은 제외되어야 함
        job = DownloadJob(dc_url, "/tmp", options={"page_html": dc_html, "subfolder": "test"})
        stored = job.to_storage_dict()
        self.assertNotIn("page_html", stored["options"])
        self.assertEqual(stored["options"].get("subfolder"), "test")

    def test_cloudflare_challenge_html_raises_clear_permission_error(self):
        cf_html = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>cf-browser-verification</body></html>"
        resolver = WebPageResolver()
        with self.assertRaises(PermissionError) as ctx:
            resolver.resolve_from_html(
                cf_html,
                "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=277740",
            )
        self.assertIn("Cloudflare", str(ctx.exception))

    def test_empty_iframe_shell_page_html_falls_back_to_server_fetch(self):
        nb_url = "https://blog.naver.com/jsyhmju/224494466904"
        empty_shell = "<html><head><title>[XBOX360] 레고 마블 어벤져스 한글패치</title></head><body></body></html>"
        inner_html = (
            "<html><head><title>[XBOX360] 레고 마블 어벤져스 한글패치 배포</title></head>"
            "<body><div class='se-main-container'>"
            "<a href='https://download.blog.naver.com/open/abc/def/patch.xkreg'>patch.xkreg</a>"
            "</div></body></html>"
        )
        resolver = WebPageResolver()
        with patch.object(resolver, "_fetch_html", return_value=(inner_html, nb_url)) as mock_fetch:
            res = resolver.resolve(nb_url, options={"page_html": empty_shell})
        mock_fetch.assert_called_once()
        self.assertEqual(res["url"], "https://download.blog.naver.com/open/abc/def/patch.xkreg")

    def test_secondary_distribution_post_2hop_resolution(self):
        first_url = "https://blog.naver.com/hop1/100"
        first_html = (
            "<html><head><title>1차 안내글</title></head>"
            "<body><div class='se-main-container'>"
            "<p>패치 다운로드는 아래 티스토리 배포글에서 받으세요.</p>"
            "<a href='https://patchmaker.tistory.com/42'>한글패치 다운로드 바로가기</a>"
            "<p>참고 영상: <a href='https://youtu.be/abc123'>유튜브</a></p>"
            "</div></body></html>"
        )
        resolver = WebPageResolver()
        fake_second = {
            "url": "https://cdn.example.com/game_kr_v1.zip",
            "filename": "game_kr_v1.zip",
            "source_service": "Tistory",
        }
        with patch("downloader.resolvers.dispatcher.default_dispatcher.resolve", return_value=fake_second) as mock_disp:
            res = resolver.resolve_from_html(
                first_html, first_url, options={"subfolder": "[SFC] 테스트 게임"}
            )
        mock_disp.assert_called_once()
        self.assertEqual(mock_disp.call_args.args[0], "https://patchmaker.tistory.com/42")
        self.assertEqual(mock_disp.call_args.kwargs["options"]["_hop_depth"], 1)
        self.assertEqual(res["filename"], "game_kr_v1.zip")
        self.assertEqual(res["subfolder"], "[SFC] 테스트 게임")


if __name__ == "__main__":
    unittest.main()

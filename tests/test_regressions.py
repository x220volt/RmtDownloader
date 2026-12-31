"""Deterministic regression tests. No live services or user settings writes."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import config
from downloader.engine import DownloadTask, _parse_content_range
from downloader.manager import DownloadManager
from downloader.url_helper import clean_url, parse_download_candidates, with_password


class ConfigurationTests(unittest.TestCase):
    def test_atomic_save_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "settings.json"
            with patch.object(config, "CONFIG_FILE", target):
                config.save_settings(
                    {"download_dir": folder, "max_concurrent_downloads": 2}
                )
                original = target.read_bytes()
                for invalid in (0, -1, True, "3", None, 33):
                    with self.assertRaises(ValueError):
                        config.save_settings({"max_concurrent_downloads": invalid})
                    self.assertEqual(target.read_bytes(), original)
                self.assertEqual(config.load_settings()["max_concurrent_downloads"], 2)
                self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_invalid_file_and_read_without_directory_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "settings.json"
            target.write_text("[]")
            with (
                patch.object(config, "CONFIG_FILE", target),
                patch("config.os.makedirs") as mkdir,
            ):
                self.assertEqual(config.load_settings(), config.DEFAULT_SETTINGS)
                mkdir.assert_not_called()


class URLTests(unittest.TestCase):
    def test_reject_non_urls(self):
        for value in (None, 10, {}, "garbage", "file:///tmp/file"):
            self.assertEqual(clean_url(value), "")
        self.assertEqual(parse_download_candidates(raw_items=[{"url": "garbage"}]), [])

    def test_password_precedes_fragment(self):
        from urllib.parse import parse_qs, urlparse

        result = with_password("https://example.com/file#anchor", "a+b &")
        parsed = urlparse(result)
        self.assertEqual(parsed.fragment, "anchor")
        self.assertEqual(parse_qs(parsed.query)["pwd"], ["a+b &"])

    def test_service_hosts_are_exact(self):
        from downloader.resolvers.gdrive import GoogleDriveResolver
        from downloader.resolvers.gigafile import GigaFileResolver
        from downloader.resolvers.transferit import TransferitResolver

        for resolver, url in (
            (GoogleDriveResolver(), "https://drive.google.com.evil.test/file/d/abc"),
            (GigaFileResolver(), "https://evilgigafile.nu/file"),
            (TransferitResolver(), "https://transfer.it.evil.test/t/abc"),
        ):
            self.assertFalse(resolver.can_handle(url))


class EngineTests(unittest.TestCase):
    def response(self, status=200, headers=None, chunks=(b"abc",)):
        response = Mock(status_code=status, headers=headers or {})
        response.iter_content.return_value = iter(chunks)
        return response

    def test_incomplete_body_is_not_published(self):
        with tempfile.TemporaryDirectory() as folder:
            response = self.response(headers={"Content-Length": "10"})
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = response
                result = DownloadTask("https://example.com/a", folder, "a.bin").run()
                self.assertEqual(result["status"], "failed")
                self.assertFalse((Path(folder) / "a.bin").exists())
                factory.return_value.close.assert_called()

    def test_independent_partial_files_and_unique_final_names(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.bin").write_bytes(b"original")
            for identifier in ("one", "two"):
                with patch("downloader.engine.requests.Session") as factory:
                    factory.return_value.get.return_value = self.response(
                        headers={"Content-Length": "3"}
                    )
                    result = DownloadTask(
                        "https://example.com/a", folder, "a.bin", partial_id=identifier
                    ).run()
                    self.assertEqual(result["status"], "completed")
            self.assertEqual((Path(folder) / "a.bin").read_bytes(), b"original")
            self.assertEqual((Path(folder) / "a (1).bin").read_bytes(), b"abc")
            self.assertEqual((Path(folder) / "a (2).bin").read_bytes(), b"abc")

    def test_resume_keeps_extensionless_partial(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "file.id.part").write_bytes(b"ab")
            response = self.response(
                206,
                {"Content-Range": "bytes 2-2/3", "Content-Type": "application/zip"},
                (b"c",),
            )
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = response
                result = DownloadTask(
                    "https://example.com/a", folder, "file", partial_id="id"
                ).run()
            self.assertEqual(result["status"], "completed")
            self.assertEqual((Path(folder) / "file").read_bytes(), b"abc")

    def test_invalid_content_range(self):
        self.assertIsNone(_parse_content_range("bytes 10-5/20"))
        self.assertIsNone(_parse_content_range("bytes 0-20/20"))
        self.assertEqual(_parse_content_range("bytes 2-4/5"), (2, 4, 5))

    def test_html_content_type_fails_and_cleans_up(self):
        """Content-Type이 text/html인 경우 다운로드 실패로 처리되고 part 파일이 정리되어야 함."""
        with tempfile.TemporaryDirectory() as folder:
            response = self.response(
                200,
                {"Content-Type": "text/html; charset=utf-8", "Content-Length": "100"},
                (b"<html>error</html>",),
            )
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = response
                result = DownloadTask(
                    "https://example.com/file.zip", folder, "file.zip"
                ).run()
            self.assertEqual(result["status"], "failed")
            self.assertIn("HTML", result["error"])
            # .part 및 최종 파일이 디스크에 남아있지 않아야 함
            self.assertFalse((Path(folder) / "file.zip").exists())
            self.assertFalse((Path(folder) / "file.zip.part").exists())

    def test_html_chunk_body_fails_and_cleans_up(self):
        """Content-Type이 일반 octet-stream이더라도 첫 청크가 HTML/Cloudflare 챌린지면 실패해야 함."""
        with tempfile.TemporaryDirectory() as folder:
            html_body = b"<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>challenges.cloudflare.com</body></html>"
            response = self.response(
                200,
                {
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(len(html_body)),
                },
                (html_body,),
            )
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = response
                result = DownloadTask(
                    "https://example.com/data.bin", folder, "data.bin"
                ).run()
            self.assertEqual(result["status"], "failed")
            self.assertIn("Cloudflare", result["error"])
            self.assertFalse((Path(folder) / "data.bin").exists())
            self.assertFalse((Path(folder) / "data.bin.part").exists())


class ManagerTests(unittest.TestCase):
    def manager(self):
        settings = dict(
            config.DEFAULT_SETTINGS, download_dir="unused", max_concurrent_downloads=1
        )
        with patch.object(DownloadManager, "_start_workers"):
            manager = DownloadManager(lambda: settings)
        manager._max_workers = 1
        self.addCleanup(manager._stop_event.set)
        return manager

    def drain(self, manager):
        worker = threading.Thread(target=manager._worker_loop, daemon=True)
        worker.start()
        # Queue.join has no timeout: expose completion through an Event.
        finished = threading.Event()
        threading.Thread(
            target=lambda: (manager.queue.join(), finished.set()), daemon=True
        ).start()
        self.assertTrue(finished.wait(3), "worker failed to drain queue")
        manager._stop_event.set()
        worker.join(2)

    def test_cancel_during_resolve_stays_cancelled(self):
        manager = self.manager()
        job = manager.add_url("https://example.com/file")
        assert job is not None

        def resolve(*args, **kwargs):
            manager.cancel_job(job.id)
            self.assertFalse(manager.retry_job(job.id))
            return {"url": job.original_url}

        with (
            patch("downloader.manager.default_dispatcher.resolve", side_effect=resolve),
            patch("downloader.manager.DownloadTask") as task,
        ):
            self.drain(manager)
            task.assert_not_called()
        self.assertEqual(job.status, "cancelled")
        self.assertIsNone(job.thread)

    def test_task_exception_does_not_kill_worker(self):
        manager = self.manager()
        raw_jobs = [manager.add_url("https://example.com/file") for _ in range(2)]
        jobs = [j for j in raw_jobs if j is not None]
        self.assertEqual(len(jobs), 2)
        with (
            patch(
                "downloader.manager.default_dispatcher.resolve",
                return_value={"url": "https://example.com/a"},
            ),
            patch(
                "downloader.manager.DownloadTask",
                side_effect=RuntimeError("test failure"),
            ),
        ):
            self.drain(manager)
        self.assertEqual([j.status for j in jobs], ["failed", "failed"])

    def test_retry_rejects_running_job(self):
        manager = self.manager()
        job = manager.add_url("https://example.com/file")
        assert job is not None
        self.assertFalse(manager.retry_job(job.id))


class APITests(unittest.TestCase):
    def setUp(self):
        import app

        self.module = app
        self.client = app.app.test_client()
        self.settings = patch.object(
            app,
            "load_settings",
            return_value=dict(config.DEFAULT_SETTINGS, auth_enabled=False),
        )
        self.settings.start()
        self.addCleanup(self.settings.stop)

    def test_invalid_payload_returns_400(self):
        for data in ([], "text", {"url": 123}, {"urls": "text"}, {"url": None}):
            self.assertEqual(self.client.post("/api/jobs", json=data).status_code, 400)

    def test_bookmarklet_escapes_url(self):
        job = Mock(
            original_url="https://example.com/</script><script>alert(1)</script>"
        )
        with patch.object(self.module.download_manager, "add_url", return_value=job):
            response = self.client.get(
                "/add", query_string={"url": "https://example.com/file", "back": "1"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"<script>alert(1)", response.data)
        self.assertIn(b"\\u003c/script>", response.data)

    def test_sse_disconnect_unsubscribes(self):
        manager = self.module.download_manager
        count = len(manager._listeners)
        response = self.client.get("/api/events", buffered=False)
        self.assertEqual(len(manager._listeners), count + 1)
        response.close()
        self.assertEqual(len(manager._listeners), count)


class TransferTests(unittest.TestCase):
    def test_stop_interface(self):
        from downloader.resolvers.transferit import TransferitDownloadTask

        task = TransferitDownloadTask("https://transfer.it/t/example", ".")
        task.stop()
        self.assertTrue(task._is_stopped)
        self.assertFalse(task._is_paused)

    def test_ignored_range_restarts_cipher_and_keeps_original(self):
        from contextlib import contextmanager
        from types import SimpleNamespace

        from Cryptodome.Cipher import AES
        from Cryptodome.Util import Counter

        from downloader.resolvers.transferit import TransferitDownloadTask

        key = b"k" * 16
        nonce = b"n" * 8
        plain = b"complete plaintext body for range test"
        encrypted = AES.new(
            key, AES.MODE_CTR, counter=Counter.new(64, prefix=nonce, initial_value=0)
        ).encrypt(plain)
        api = Mock()
        api.get_download_url.return_value = {
            "g": "https://example.com/file",
            "s": len(plain),
        }
        modules = {
            "transferit": SimpleNamespace(MegaAPI=Mock(return_value=api)),
            "transferit._crypto": SimpleNamespace(
                a32_to_bytes=lambda _: nonce, attr_key=lambda _: key
            ),
            "transferit._models": SimpleNamespace(TransferNode=Mock()),
        }
        response = Mock(status_code=200, headers={})
        response.iter_bytes.return_value = iter([encrypted])

        @contextmanager
        def stream(*args, **kwargs):
            yield response

        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "file.bin").write_bytes(b"original")
            (Path(folder) / "file.bin.id.part").write_bytes(plain[:16])
            with (
                patch.dict("sys.modules", modules),
                patch("httpx.stream", side_effect=stream),
            ):
                result = TransferitDownloadTask(
                    "https://transfer.it/t/example",
                    folder,
                    "file.bin",
                    node_handle="node",
                    node_key=[0] * 8,
                    node_size=len(plain),
                    xh="xh",
                    partial_id="id",
                ).run()
            self.assertEqual(result["status"], "completed")
            self.assertEqual((Path(folder) / "file.bin").read_bytes(), b"original")
            self.assertEqual((Path(folder) / "file (1).bin").read_bytes(), plain)


class AuthenticationTests(unittest.TestCase):
    def test_password_change_invalidates_session(self):
        import app

        settings = dict(config.DEFAULT_SETTINGS)
        client = app.app.test_client()
        with patch.object(app, "load_settings", return_value=settings):
            response = client.post(
                "/login",
                data={
                    "username": settings["auth_username"],
                    "password": settings["auth_password"],
                },
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(client.get("/api/auth/test").status_code, 200)
            settings["auth_password"] = "changed-password"
            self.assertEqual(client.get("/api/auth/test").status_code, 401)

    def test_basic_auth_and_extension_headers(self):
        import app

        settings = dict(config.DEFAULT_SETTINGS)
        with patch.object(app, "load_settings", return_value=settings):
            client = app.app.test_client()
            self.assertEqual(client.get("/api/auth/test").status_code, 401)
            self.assertEqual(
                client.get(
                    "/api/auth/test",
                    headers={"X-Auth-User": "admin", "X-Auth-Password": "password1234"},
                ).status_code,
                200,
            )
            self.assertEqual(
                client.get(
                    "/api/auth/test", auth=("admin", "password1234")
                ).status_code,
                200,
            )


class ResolverLifecycleTests(unittest.TestCase):
    def test_drive_response_and_session_closed(self):
        from downloader.resolvers.gdrive import GoogleDriveResolver

        session = MagicMock()
        session.__enter__.return_value = session
        session.cookies.get_dict.return_value = {}
        view = Mock(status_code=200, text="<title>archive.zip - Google Drive</title>")
        response = MagicMock(
            status_code=200,
            headers={"Content-Length": "3", "Content-Type": "application/zip"},
            url="https://example.com/file",
        )
        response.__enter__.return_value = response
        session.get.side_effect = [view, response]
        with patch(
            "downloader.resolvers.gdrive.requests.Session", return_value=session
        ):
            result = GoogleDriveResolver().resolve(
                "https://drive.google.com/file/d/abc/view"
            )
        self.assertEqual(result["filename"], "archive.zip")
        self.assertEqual(result["size"], 3)
        response.__exit__.assert_called_once()
        session.__exit__.assert_called_once()

    def test_explicit_direct_filename(self):
        from downloader.resolvers.direct import DirectResolver

        result = DirectResolver().resolve(
            "https://example.com/a", {"filename": "custom.zip"}
        )
        self.assertEqual(result["filename"], "custom.zip")

    def test_xshare_resolver_bundle(self):
        from downloader.resolvers.xshare import XShareResolver

        bundle_resp = Mock(status_code=200, ok=True)
        bundle_resp.json.return_value = {
            "bundleId": "bundle123",
            "files": [
                {"id": "fileA", "name": "A.zip", "size": 100},
                {"id": "fileB", "name": "B.zip", "size": 200},
            ],
        }
        token_resp = Mock(status_code=200, ok=True)
        token_resp.json.return_value = {"key": "testkey123"}

        with (
            patch("downloader.resolvers.xshare.requests.get", return_value=bundle_resp),
            patch("downloader.resolvers.xshare.requests.post", return_value=token_resp),
        ):
            resolved = XShareResolver().resolve("https://x-share.net/b/bundle123")

        self.assertEqual(resolved["source_service"], "X-Share")
        self.assertEqual(resolved["filename"], "A.zip")
        self.assertIn("key=testkey123", resolved["url"])
        self.assertEqual(len(resolved["files"]), 2)
        self.assertEqual(resolved["files"][1]["name"], "B.zip")
        self.assertIn("api/download/fileA", resolved["files"][0]["url"])
        self.assertIn("key=testkey123", resolved["files"][0]["url"])
        self.assertIn("api/download/fileB", resolved["files"][1]["url"])
        self.assertIn("key=testkey123", resolved["files"][1]["url"])
        self.assertEqual(resolved["subfolder"], "xshare_bundle123")

    def test_xshare_resolver_single(self):
        from downloader.resolvers.xshare import XShareResolver

        file_resp = Mock(status_code=200, ok=True)
        file_resp.json.return_value = {"id": "fileX", "name": "single.rar", "size": 500}
        token_resp = Mock(status_code=200, ok=True)
        token_resp.json.return_value = {"key": "singlekey"}

        with (
            patch("downloader.resolvers.xshare.requests.get", return_value=file_resp),
            patch("downloader.resolvers.xshare.requests.post", return_value=token_resp),
        ):
            resolved = XShareResolver().resolve("https://x-share.net/s/fileX")

        self.assertEqual(resolved["source_service"], "X-Share")
        self.assertEqual(resolved["filename"], "single.rar")
        self.assertEqual(
            resolved["url"], "https://x-share.net/api/download/fileX?key=singlekey"
        )

    def test_xshare_turnstile_drission_multilingual(self):
        """영어 로케일(Docker/NAS 환경: 'Download') 환경에서도 Turnstile 완료 후 정상 다운로드 key를 추출해야 함."""
        from downloader.resolvers.xshare import _resolve_xshare_via_drission

        mock_page = MagicMock()
        mock_btn = MagicMock()
        mock_btn.attr.return_value = None
        mock_btn_text = MagicMock()
        mock_btn_text.text = "Download"

        def mock_ele(selector, timeout=None):
            if selector == "#dl-btn":
                return mock_btn
            if selector == "#dl-btn-text":
                return mock_btn_text
            return None

        mock_page.ele.side_effect = mock_ele
        mock_page.run_js.side_effect = [
            "mock_turnstile_token_123",
            {
                "ok": True,
                "status": 200,
                "data": {"key": "bypass_key_abc"},
                "filename": "english_locale.zip",
            },
        ]

        with patch("downloader.resolvers.xshare.stealth_browser_session") as mock_sess:
            mock_sess.return_value.__enter__.return_value = mock_page
            with patch("time.sleep", return_value=None):
                key, filename = _resolve_xshare_via_drission(
                    "https://x-share.net/s/file123", timeout=3
                )

        self.assertEqual(key, "bypass_key_abc")
        self.assertEqual(filename, "english_locale.zip")

    def test_xshare_turnstile_flaresolverr(self):
        """FlareSolverr 설정 시 x-share Turnstile 우회 및 다운로드 key 발급이 동작해야 함."""
        from downloader.resolvers.xshare import XShareResolver

        file_resp = Mock(status_code=200, ok=True)
        file_resp.json.return_value = {
            "id": "fileFS",
            "name": "flaresolverr.zip",
            "size": 100,
        }

        fail_token_resp = Mock(status_code=403, ok=False)
        fs_resp = Mock(status_code=200, ok=True)
        fs_resp.json.return_value = {
            "status": "ok",
            "solution": {
                "response": '<html><body><input name="cf-turnstile-response" value="fs_cf_token_xyz" /></body></html>',
                "cookies": [{"name": "cf_clearance", "value": "xyz"}],
                "userAgent": "FlareSolverr-UA",
            },
        }

        success_token_resp = Mock(status_code=200, ok=True)
        success_token_resp.json.return_value = {"key": "flaresolverr_key_456"}

        def mock_post(url, *args, **kwargs):
            if "localhost:8191" in url:
                return fs_resp
            if "api/download-token" in url:
                payload = kwargs.get("json", {})
                if payload.get("turnstileToken") == "fs_cf_token_xyz":
                    return success_token_resp
                return fail_token_resp
            return fail_token_resp

        with (
            patch("downloader.resolvers.xshare.requests.get", return_value=file_resp),
            patch("downloader.resolvers.xshare.requests.post", side_effect=mock_post),
        ):
            resolver = XShareResolver()
            res = resolver.resolve(
                "https://x-share.net/s/fileFS",
                options={"flaresolverr_url": "http://localhost:8191"},
            )

        self.assertEqual(
            res["url"],
            "https://x-share.net/api/download/fileFS?key=flaresolverr_key_456",
        )

    def test_torrent_engine_helpers(self):
        import os
        import tempfile

        from downloader.torrent_engine import (
            parse_aria2_summary_line,
            parse_bytes_string,
            parse_torrent_file,
        )

        # 1. parse_bytes_string
        self.assertEqual(parse_bytes_string("100B"), 100)
        self.assertEqual(parse_bytes_string("1KiB"), 1024)
        self.assertEqual(parse_bytes_string("2MiB"), 2 * 1024 * 1024)
        self.assertEqual(parse_bytes_string("1.5GiB"), int(1.5 * 1024 * 1024 * 1024))

        # 2. parse_aria2_summary_line
        line = "[#77e77b 50MiB/200MiB(25%) CN:8 DL:2.5MiB ETA:1m0s]"
        res = parse_aria2_summary_line(line)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res["progress"], 25.0)
        self.assertEqual(res["dl_bytes"], 50 * 1024 * 1024)
        self.assertEqual(res["total_bytes"], 200 * 1024 * 1024)
        self.assertEqual(res["speed_bps"], int(2.5 * 1024 * 1024))
        self.assertEqual(res["eta_seconds"], 60)

        # 3. bdecode & parse_torrent_file
        torrent_bytes = b"d4:infod4:name9:test.file6:lengthi1048576eee"
        with tempfile.NamedTemporaryFile(suffix=".torrent", delete=False) as tf:
            tf.write(torrent_bytes)
            tf_path = tf.name
        try:
            info = parse_torrent_file(tf_path)
            self.assertEqual(info["name"], "test.file")
            self.assertEqual(info["total_size"], 1048576)
        finally:
            if os.path.exists(tf_path):
                os.remove(tf_path)

    def test_torrent_resolver_magnet(self):
        from downloader.resolvers.torrent import TorrentResolver

        resolver = TorrentResolver()

        # Magnet with dn
        magnet_url = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=ArchLinux_2026.iso"
        self.assertTrue(resolver.can_handle(magnet_url))
        res = resolver.resolve(magnet_url)
        self.assertEqual(res["source_service"], "BitTorrent (마그넷)")
        self.assertEqual(res["filename"], "ArchLinux_2026.iso")
        self.assertTrue(callable(res["task_factory"]))

        # Magnet without dn (hash fallback)
        magnet_raw = "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98"
        res_raw = resolver.resolve(magnet_raw)
        self.assertEqual(res_raw["filename"], "Torrent_fedcba9876")

    def test_upload_torrent_endpoint(self):
        import io
        from unittest.mock import Mock, patch

        import app as app_module
        from app import app

        client = app.test_client()

        import config

        with patch.object(
            app_module,
            "load_settings",
            return_value=dict(config.DEFAULT_SETTINGS, auth_enabled=False),
        ):
            settings = app_module.load_settings()
        curr_user = settings.get("auth_username", "admin")
        curr_pw = settings.get("auth_password", "password1234")
        client.post("/login", data={"username": curr_user, "password": curr_pw})

        torrent_data = b"d4:infod4:name16:uploaded_pkg.zip6:lengthi2048eeee"
        data = {
            "file": (io.BytesIO(torrent_data), "uploaded_pkg.torrent"),
            "subfolder": "torrents_test",
        }

        mock_job = Mock()
        mock_job.to_dict.return_value = {"filename": "uploaded_pkg.zip"}

        with tempfile.TemporaryDirectory() as tmp_dir:
            with (
                patch.object(app_module, "TORRENTS_DIR", Path(tmp_dir)),
                patch.object(
                    app_module,
                    "load_settings",
                    return_value=dict(config.DEFAULT_SETTINGS, auth_enabled=False),
                ),
                patch.object(
                    app_module.download_manager, "add_url", return_value=mock_job
                ) as mock_add,
            ):
                res = client.post(
                    "/api/upload-torrent", data=data, content_type="multipart/form-data"
                )
                self.assertEqual(res.status_code, 200)
                json_data = res.get_json()
                self.assertTrue(json_data["success"])
                self.assertIn("job", json_data)
                self.assertEqual(json_data["job"]["filename"], "uploaded_pkg.zip")
                mock_add.assert_called_once()
                self.assertEqual(
                    mock_add.call_args[1].get("subfolder"), "torrents_test"
                )

    def test_change_username_and_password_hashed(self):
        import config
        from app import app
        from config import load_settings

        client = app.test_client()

        with tempfile.TemporaryDirectory() as folder:
            temp_config = Path(folder) / "settings.json"
            temp_config.write_text(
                json.dumps(config.DEFAULT_SETTINGS, ensure_ascii=False),
                encoding="utf-8",
            )
            with patch.object(config, "CONFIG_FILE", temp_config):
                # 1. 초기 계정으로 로그인
                login_res = client.post(
                    "/login", data={"username": "admin", "password": "password1234"}
                )
                self.assertEqual(login_res.status_code, 302)

                # 2. 아이디 및 비밀번호 변경
                change_payload = {
                    "auth_username": "custom_manager",
                    "auth_password": "super_secret_pw_777",
                }
                update_res = client.post("/api/settings", json=change_payload)
                self.assertEqual(update_res.status_code, 200)

                # 3. 임시 settings.json 저장 상태 검증 (단방향 해시 확인 및 평문 노출 방지)
                new_settings = load_settings()
                self.assertEqual(new_settings["auth_username"], "custom_manager")
                self.assertTrue(
                    str(new_settings["auth_password"]).startswith(
                        ("scrypt:", "pbkdf2:")
                    )
                )
                self.assertNotEqual(
                    new_settings["auth_password"], "super_secret_pw_777"
                )

                # 4. 설정 변경 직후 현재 세션이 끊기지 않고 유지되는지 확인
                test_res = client.get("/api/auth/test")
                self.assertEqual(test_res.status_code, 200)
                self.assertEqual(test_res.get_json()["username"], "custom_manager")

                # 5. 새 클라이언트가 변경된 아이디/비밀번호로 정상 로그인되는지 확인
                new_client = app.test_client()
                bad_login = new_client.post(
                    "/login", data={"username": "admin", "password": "password1234"}
                )
                self.assertEqual(bad_login.status_code, 200)  # 이전 정보는 실패

                good_login = new_client.post(
                    "/login",
                    data={
                        "username": "custom_manager",
                        "password": "super_secret_pw_777",
                    },
                )
                self.assertEqual(good_login.status_code, 302)

    def test_change_password_confirmation_validation(self):
        import config
        from app import app

        client = app.test_client()

        with tempfile.TemporaryDirectory() as folder:
            temp_config = Path(folder) / "settings.json"
            temp_config.write_text(
                json.dumps(config.DEFAULT_SETTINGS, ensure_ascii=False),
                encoding="utf-8",
            )
            with patch.object(config, "CONFIG_FILE", temp_config):
                client.post(
                    "/login", data={"username": "admin", "password": "password1234"}
                )

                # 불일치 시 400 반환
                mismatch_payload = {
                    "auth_password": "new_password_123",
                    "auth_password_confirm": "different_password_456",
                }
                res_mismatch = client.post("/api/settings", json=mismatch_payload)
                self.assertEqual(res_mismatch.status_code, 400)
                self.assertIn("일치하지 않습니다", res_mismatch.get_json()["error"])

                # 일치 시 200 성공
                match_payload = {
                    "auth_password": "new_password_123",
                    "auth_password_confirm": "new_password_123",
                }
                res_match = client.post("/api/settings", json=match_payload)
                self.assertEqual(res_match.status_code, 200)
                self.assertTrue(res_match.get_json()["success"])

    def test_port_setting_and_default(self):
        import config
        from app import app
        from config import load_settings

        client = app.test_client()

        # 1. 기본 포트 검증
        self.assertEqual(config.DEFAULT_SETTINGS["port"], 7971)

        with tempfile.TemporaryDirectory() as folder:
            temp_config = Path(folder) / "settings.json"
            temp_config.write_text(
                json.dumps(config.DEFAULT_SETTINGS, ensure_ascii=False),
                encoding="utf-8",
            )
            with patch.object(config, "CONFIG_FILE", temp_config):
                client.post(
                    "/login", data={"username": "admin", "password": "password1234"}
                )

                # 2. 기본 info 조회 시 7971 반환
                info_res = client.get("/api/info")
                self.assertEqual(info_res.status_code, 200)
                self.assertEqual(info_res.get_json()["port"], 7971)

                # 3. 잘못된 포트(범위 초과, 0, 음수, 문자열) 검증 실패 -> 400
                for bad_port in [0, -1, 65536, 99999, "invalid_port"]:
                    bad_res = client.post("/api/settings", json={"port": bad_port})
                    self.assertEqual(
                        bad_res.status_code, 400, f"Expected 400 for port: {bad_port}"
                    )

                # 4. 올바른 포트 변경 -> 200 성공
                good_res = client.post("/api/settings", json={"port": 8888})
                self.assertEqual(good_res.status_code, 200)
                self.assertEqual(good_res.get_json()["settings"]["port"], 8888)

                # 5. 저장된 settings.json 검증
                saved = load_settings()
                self.assertEqual(saved["port"], 8888)

    def test_chrome_extension_integrity_and_download(self):
        import io
        import re
        import zipfile

        from bs4 import BeautifulSoup

        from app import BASE_DIR, app

        ext_dir = Path(BASE_DIR) / "extension"
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("clipboardRead", manifest.get("permissions", []))
        self.assertIn("offscreen", manifest.get("permissions", []))
        self.assertTrue(
            any(
                "content.js" in cs.get("js", [])
                for cs in manifest.get("content_scripts", [])
            )
        )
        self.assertTrue((ext_dir / manifest["background"]["service_worker"]).is_file())
        self.assertTrue((ext_dir / manifest["action"]["default_popup"]).is_file())
        self.assertTrue((ext_dir / "content.js").is_file())
        self.assertTrue((ext_dir / "offscreen.html").is_file())
        self.assertTrue((ext_dir / "offscreen.js").is_file())

        popup_html = (ext_dir / "popup.html").read_text(encoding="utf-8")
        soup = BeautifulSoup(popup_html, "html.parser")
        html_ids = {str(el["id"]) for el in soup.find_all(id=True)}
        self.assertIn("clipboardAutoFillCheck", html_ids)
        self.assertIn("clipboardCopyPromptCheck", html_ids)
        self.assertEqual(len(soup.find_all(style=True)), 0)

        popup_js = (ext_dir / "popup.js").read_text(encoding="utf-8")
        js_ids = set(re.findall(r'getElementById\(\s*"([^"]+)"\s*\)', popup_js))
        self.assertEqual(js_ids - html_ids, set())

        for rel_js in (
            "extension/popup.js",
            "extension/background.js",
            "extension/content.js",
            "extension/offscreen.js",
            "static/js/app.js",
        ):
            code = (Path(BASE_DIR) / rel_js).read_text(encoding="utf-8")
            self.assertEqual(
                code.count("{"), code.count("}"), f"Unbalanced braces in {rel_js}"
            )

        # Verify web dashboard settings modal & button DOM structure
        index_html = (Path(BASE_DIR) / "templates" / "index.html").read_text(
            encoding="utf-8"
        )
        idx_soup = BeautifulSoup(index_html, "html.parser")
        for req_id in (
            "settingsBtn",
            "settingsModal",
            "closeSettingsModal",
            "cancelSettingsBtn",
            "settingsForm",
            "settingCaptureSourcePage",
            "settingSaveSourceUrlLink",
        ):
            self.assertIsNotNone(
                idx_soup.find(id=req_id), f"Missing #{req_id} in templates/index.html"
            )
        self.assertIsNone(
            idx_soup.find(id="capturePageCheck"),
            "capturePageCheck should only be in settings",
        )

        client = app.test_client()
        resp = client.get("/api/extension/download")
        self.assertEqual(resp.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(resp.data), "r") as zf:
            names = set(zf.namelist())
            for expected in (
                "manifest.json",
                "popup.html",
                "popup.css",
                "popup.js",
                "background.js",
                "content.js",
                "offscreen.html",
                "offscreen.js",
            ):
                self.assertIn(expected, names)
            self.assertEqual(
                zf.read("popup.html").decode("utf-8").replace("\r\n", "\n"),
                popup_html.replace("\r\n", "\n"),
            )

    def test_smartphone_quick_add_and_pwa_manifest(self):
        import base64
        from unittest.mock import Mock, patch

        import app as app_module
        import config
        from app import app

        client = app.test_client()
        mock_settings = dict(
            config.DEFAULT_SETTINGS,
            auth_enabled=True,
            api_token="mobile_test_token_123",
        )

        with patch.object(app_module, "load_settings", return_value=mock_settings):
            # 1. PWA manifest 엔드포인트 검증
            manifest_res = client.get("/manifest.webmanifest")
            self.assertEqual(manifest_res.status_code, 200)
            self.assertEqual(manifest_res.get_json()["display"], "standalone")

            # 2. 아이폰 단축어 / 안드로이드 HTTP Shortcuts: URL 인코딩 없이 내부 쿼리(&export=download)가 포함된 URL 전송 검증
            fake_job = Mock(
                original_url="https://drive.google.com/uc?id=abc123&export=download"
            )
            fake_job.to_dict.return_value = {"url": fake_job.original_url}
            with patch.object(
                app_module.download_manager, "add_url", return_value=fake_job
            ) as mock_add:
                res = client.get(
                    "/add?token=mobile_test_token_123&url=https://drive.google.com/uc?id=abc123&export=download"
                )
                self.assertEqual(res.status_code, 200)
                called_url = mock_add.call_args[0][0]
                self.assertIn("id=abc123", called_url)
                self.assertIn("export=download", called_url)

            # 3. 모바일 스마트 북마클릿: 드래그 선택한 Base64+비밀번호 텍스트 및 Referer 전달 검증
            raw_b64 = base64.b64encode(
                "https://1024terabox.com/s/1abcDEF 비번:9876".encode("utf-8")
            ).decode("ascii")
            with patch.object(
                app_module.download_manager, "add_url", return_value=fake_job
            ) as mock_add_b64:
                res_b64 = client.get(
                    "/add",
                    query_string={
                        "token": "mobile_test_token_123",
                        "referer": "https://kone.gg/s/retrogame/123",
                        "url": f"공유링크: {raw_b64}",
                    },
                )
                self.assertEqual(res_b64.status_code, 200)
                opts = mock_add_b64.call_args[1].get("options", {})
                self.assertEqual(opts.get("password"), "9876")
                self.assertEqual(opts.get("referer"), "https://kone.gg/s/retrogame/123")

    def test_terabox_passwordless_link_with_default_password(self):
        from unittest.mock import Mock, patch

        from downloader.resolvers.terabox import TeraBoxResolver

        fake_session = Mock()
        fake_session.__enter__ = Mock(return_value=fake_session)
        fake_session.__exit__ = Mock(return_value=False)
        fake_session.headers = {}
        fake_session.cookies = Mock()
        fake_session.cookies.get_dict.return_value = {}

        page_resp = Mock(
            status_code=200,
            ok=True,
            url="https://www.1024tera.com/sharing/link?surl=9e9HdA3oSkqVs4YyLHl0Cg",
            headers={"Content-Type": "text/html; charset=utf-8"},
            text='<script>var i18n={"msg":"Please input the extraction code"}; fn%28%22ABCDEF123456%22%29</script>',
        )
        list_resp = Mock(
            status_code=200,
            ok=True,
        )
        list_resp.json.return_value = {
            "errno": 0,
            "share_id": 12345,
            "uk": 67890,
            "list": [
                {
                    "fs_id": "999",
                    "isdir": "0",
                    "server_filename": "STEINS;GATE REBOOT 1.0.zip",
                    "size": "2146615188",
                    "dlink": "https://d.terabox.app/file/mock_direct_link",
                }
            ],
        }
        fake_session.get.side_effect = [page_resp, list_resp]

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=fake_session
        ):
            res = TeraBoxResolver().resolve(
                "https://1024terabox.com/s/19e9HdA3oSkqVs4YyLHl0Cg",
                options={"password": "dao5", "terabox_mode": "download"},
            )
            self.assertEqual(res["filename"], "STEINS;GATE REBOOT 1.0.zip")
            self.assertEqual(res["url"], "https://d.terabox.app/file/mock_direct_link")
            fake_session.post.assert_not_called()

    def test_webpage_post_extractor_dcinside_and_general(self):
        import base64
        from unittest.mock import patch

        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.webpage import WebPageResolver

        dc_url = "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=243625&exception_mode=recommend&page=1"
        self.assertIsInstance(default_dispatcher.get_resolver(dc_url), WebPageResolver)

        b64_kio = base64.b64encode("https://kio.ac/c/mock123".encode("utf-8")).decode(
            "ascii"
        )
        mock_html = f"""
        <html>
        <head><title>(nsw) 대해적 스토리 원피스 모드 업뎃 +apk(한정배포 8시까지) - 레트로게임 마이너 갤러리</title></head>
        <body>
          <span class="title_subject">(nsw) 대해적 스토리 원피스 모드 업뎃 +apk(한정배포 8시까지)</span>
          <div class="write_div">
            <p>주요 코드 검증을 진행했으며 다시 빌드하였습니다.</p>
            <p>스위치</p>
            <p><a href="https://52.gigafile.nu/0205-cca8ad736180d8807726292cfd439825d">https://52.gigafile.nu/0205-cca8ad736180d8807726292cfd439825d</a></p>
            <p>안드로이드 미러: {b64_kio}</p>
            <p>비번: 4321</p>
          </div>
          <ul class="appending_file">
            <li><a href="https://image.dcinside.com/download.php?no=1&f_no=screen.png">screen.png</a></li>
          </ul>
        </body>
        </html>
        """
        wp = WebPageResolver()
        title, cands = wp.extract_candidates_from_html(mock_html, dc_url)
        self.assertEqual(
            title, "(nsw) 대해적 스토리 원피스 모드 업뎃 +apk(한정배포 8시까지)"
        )
        self.assertEqual(len(cands), 2)
        self.assertIn(
            "52.gigafile.nu/0205-cca8ad736180d8807726292cfd439825d", cands[0]["url"]
        )
        self.assertIn("kio.ac/c/mock123", cands[1]["url"])
        self.assertEqual(cands[1]["options"].get("password"), "4321")

        with patch(
            "downloader.resolvers.gigafile.GigaFileResolver.resolve",
            return_value={
                "url": "https://52.gigafile.nu/download.php?file=0205-cca8ad736180d8807726292cfd439825d",
                "filename": "010077801A942000.zip",
                "source_service": "GigaFile",
            },
        ):
            resolved = wp.resolve_from_html(mock_html, dc_url)
            self.assertEqual(resolved["filename"], "010077801A942000.zip")
            self.assertEqual(
                resolved["subfolder"],
                "(nsw) 대해적 스토리 원피스 모드 업뎃 +apk(한정배포 8시까지)",
            )
            self.assertEqual(len(resolved.get("extra_jobs", [])), 1)
            self.assertIn("kio.ac/c/mock123", resolved["extra_jobs"][0]["url"])
            self.assertEqual(resolved.get("source_page_url"), dc_url)

    def test_capture_source_page_option_and_screenshot(self):
        from unittest.mock import MagicMock, Mock, patch

        import app as app_module
        from app import app
        from downloader.browser_solver import capture_full_page_screenshot

        client = app.test_client()
        mock_settings = dict(
            config.DEFAULT_SETTINGS, auth_enabled=False, capture_source_page=False
        )
        fake_job = Mock(
            original_url="https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=243625"
        )
        fake_job.to_dict.return_value = {"url": fake_job.original_url}

        with (
            patch.object(app_module, "load_settings", return_value=mock_settings),
            patch.object(
                app_module.download_manager, "add_urls", return_value=[fake_job]
            ) as mock_add_urls,
        ):
            res = client.post(
                "/api/jobs",
                json={
                    "url": "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=243625",
                    "capture_page": True,
                    "save_url_link": True,
                },
            )
            self.assertEqual(res.status_code, 200)
            passed_cands = mock_add_urls.call_args[0][0]
            self.assertTrue(passed_cands[0]["options"].get("capture_page"))
            self.assertTrue(passed_cands[0]["options"].get("save_url_link"))

        import os

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_cfg = Path(tmp_dir) / "settings.json"
            with patch.object(config, "CONFIG_FILE", temp_cfg):
                config.save_settings(
                    {
                        "download_dir": tmp_dir,
                        "auth_enabled": False,
                        "capture_source_page": False,
                        "save_source_url_link": False,
                    }
                )
                post_res = client.post(
                    "/api/settings",
                    json={"capture_source_page": True, "save_source_url_link": True},
                )
                self.assertEqual(post_res.status_code, 200)
                self.assertTrue(post_res.get_json()["settings"]["capture_source_page"])
                self.assertTrue(
                    post_res.get_json()["settings"]["save_source_url_link"]
                )

                get_res = client.get("/api/settings")
                self.assertEqual(get_res.status_code, 200)
                self.assertTrue(get_res.get_json()["capture_source_page"])
                self.assertTrue(get_res.get_json()["save_source_url_link"])

                info_res = client.get("/api/info")
                self.assertTrue(info_res.get_json()["capture_source_page"])
                self.assertTrue(info_res.get_json()["save_source_url_link"])

                auth_res = client.post("/api/auth/test")
                self.assertTrue(auth_res.get_json()["capture_source_page"])
                self.assertTrue(auth_res.get_json()["save_source_url_link"])
            fake_page = MagicMock()
            fake_page.title = "대해적 스토리 원피스 모드"

            def fake_shot(path=None, name=None, full_page=False):
                out_f = Path(str(path or "")) / str(name or "")
                out_f.write_bytes(b"\x89PNG\r\n\x1a\nmock")
                return str(out_f)

            fake_page.get_screenshot.side_effect = fake_shot

            from contextlib import contextmanager

            @contextmanager
            def fake_browser_ctx(*args, **kwargs):
                yield fake_page

            with (
                patch(
                    "downloader.browser_solver.stealth_browser_session",
                    side_effect=fake_browser_ctx,
                ),
                patch("downloader.browser_solver.time.sleep"),
            ):
                saved_path = capture_full_page_screenshot(
                    "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=243625",
                    tmp_dir,
                    title_hint="(nsw) 대해적 스토리 원피스 모드",
                )
                self.assertIsNotNone(saved_path)
                assert saved_path is not None
                self.assertTrue(os.path.exists(saved_path))
                self.assertIn("[페이지캡처]", os.path.basename(saved_path))

                # latin1 mojibake 복원 검증
                mojibake_hint = "어메이징 스파이더맨2".encode("utf-8").decode("latin1")
                saved_mojibake_path = capture_full_page_screenshot(
                    "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=243625",
                    tmp_dir,
                    title_hint=mojibake_hint,
                )
                self.assertIsNotNone(saved_mojibake_path)
                assert saved_mojibake_path is not None
                self.assertIn("어메이징 스파이더맨2", os.path.basename(saved_mojibake_path))

            from downloader.manager import DownloadJob, DownloadManager, save_url_shortcut_file

            shortcut_path = save_url_shortcut_file(
                "https://github.com/snake759494/opoona-wii-korean-patch/releases/tag/v1.0",
                tmp_dir,
                title_hint="opoona-wii-korean-patch v1.0",
                download_url="https://github.com/snake759494/opoona-wii-korean-patch",
                source_page_url="https://github.com/snake759494/opoona-wii-korean-patch/releases/tag/v1.0",
                filename="Opoona_Wii_KO_v1.0.xdelta",
                service_name="GitHub",
            )
            self.assertIsNotNone(shortcut_path)
            assert shortcut_path is not None
            self.assertTrue(os.path.exists(shortcut_path))
            self.assertEqual(
                os.path.basename(shortcut_path),
                "[다운로드링크] opoona-wii-korean-patch v1.0.url",
            )
            shortcut_text = Path(shortcut_path).read_text(encoding="utf-8")
            self.assertIn("[InternetShortcut]", shortcut_text)
            self.assertIn(
                "URL=https://github.com/snake759494/opoona-wii-korean-patch/releases/tag/v1.0",
                shortcut_text,
            )
            self.assertIn(
                "DownloadURL=https://github.com/snake759494/opoona-wii-korean-patch",
                shortcut_text,
            )
            self.assertIn(
                "SourcePageURL=https://github.com/snake759494/opoona-wii-korean-patch/releases/tag/v1.0",
                shortcut_text,
            )

            # DownloadManager._apply_subfolder_and_capture 연동 검증
            dm = DownloadManager(
                settings_getter=lambda: dict(
                    config.DEFAULT_SETTINGS,
                    download_dir=tmp_dir,
                    save_source_url_link=True,
                ),
                jobs_file=Path(tmp_dir) / "jobs.json",
            )
            try:
                job = DownloadJob(
                    "https://github.com/snake759494/opoona-wii-korean-patch",
                    tmp_dir,
                )
                dm._apply_subfolder_and_capture(
                    job,
                    {
                        "url": "https://github.com/snake759494/opoona-wii-korean-patch/releases/download/v1.0/Opoona_Wii_KO_v1.0.xdelta",
                        "filename": "Opoona_Wii_KO_v1.0.xdelta",
                        "subfolder": "opoona_test_folder",
                        "article_title": "Opoona Patch",
                        "source_page_url": "https://github.com/snake759494/opoona-wii-korean-patch/releases/tag/v1.0",
                        "source_service": "GitHub",
                    },
                    dict(config.DEFAULT_SETTINGS, save_source_url_link=True),
                )
                mgr_shortcut = Path(tmp_dir) / "opoona_test_folder" / "[다운로드링크] Opoona Patch.url"
                self.assertTrue(mgr_shortcut.is_file())
                mgr_content = mgr_shortcut.read_text(encoding="utf-8")
                self.assertIn(
                    "URL=https://github.com/snake759494/opoona-wii-korean-patch/releases/tag/v1.0",
                    mgr_content,
                )
            finally:
                dm.stop()

    def test_kone_ssr_binary_string_extraction_and_gofile_fallback(self):
        import base64

        from downloader.kone_watcher import KoneWatcher, extract_kone_ssr_strings
        from downloader.resolvers.gofile import GofileResolver

        # 1. Kone.gg TLV 바이너리 포맷 (1 + length + UTF-8 bytes + 1 + \x04type) 파싱 검증
        raw_tlv = (
            b"1\x04text1\x1chttps://gofile.io/d/Y0akDCRY1\x04type"
            b"1\x04text1\x1chttps://youtu.be/G0q59G_KsQs1\x04type"
        )
        extracted = extract_kone_ssr_strings(raw_tlv)
        self.assertIn("https://gofile.io/d/Y0akDCRY", extracted)
        self.assertNotIn("https://gofile.io/d/Y0akDCRY1", extracted)

        # 2. KoneWatcher._extract_download_links_from_post에서 유튜브는 제외하고 GoFile만 추출하는지 검증
        b64_body = base64.b64encode(raw_tlv).decode("ascii")
        fake_html = f'<html><body><script data-url="https://api.kone.gg/v1/article/get">{json.dumps({"body": b64_body})}</script></body></html>'
        mock_resp = Mock(status_code=200, text=fake_html)
        kw = KoneWatcher(lambda: dict(config.DEFAULT_SETTINGS), MagicMock())
        with patch("downloader.kone_watcher.requests.get", return_value=mock_resp):
            links = kw._extract_download_links_from_post(
                "https://kone.gg/s/retrogame/a6Oecb0oPNImf5z01HGQeb", {}
            )
            urls = [c["url"] for c in links]
            self.assertEqual(urls, ["https://gofile.io/d/Y0akDCRY"])

        # 3. GofileResolver가 끝자리 '1'이 붙은 ID(Y0akDCRY1)에 대해 자동으로 Y0akDCRY로 보정 재시도하는지 검증
        not_found_resp = Mock(status_code=200, ok=True)
        not_found_resp.json.return_value = {"status": "error-notFound", "data": {}}
        ok_resp = Mock(status_code=200, ok=True)
        ok_resp.json.return_value = {
            "status": "ok",
            "data": {
                "children": {
                    "f1": {
                        "type": "file",
                        "name": "mgr.zip",
                        "link": "https://store.gofile.io/download/web/f1/mgr.zip",
                    }
                }
            },
        }
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.side_effect = [not_found_resp, ok_resp]
        with (
            patch(
                "downloader.resolvers.gofile.requests.Session",
                return_value=fake_session,
            ),
            patch(
                "downloader.resolvers.gofile.get_guest_token", return_value="guest_tok"
            ),
            patch(
                "downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"
            ),
        ):
            resolved = GofileResolver().resolve("https://gofile.io/d/Y0akDCRY1")
            self.assertEqual(resolved["filename"], "mgr.zip")
            self.assertEqual(resolved["referer"], "https://gofile.io/d/Y0akDCRY")

    def test_mojibake_jamo_recovery_and_kone_watermark(self):
        import tempfile

        from bs4 import BeautifulSoup

        from downloader.engine import fix_mojibake, sanitize_folder_name
        from downloader.kone_watcher import KoneWatcher
        from downloader.resolvers.webpage import _extract_post_title

        # 1. 한글 자모(ㅌ, ㅇ, ㅈ)의 UTF-8 두 번째 바이트(0x85 NEL)가 공백으로 치환된 뒤 깨진 폴더명 복원 검증
        garbled = "ë©\x94ã \x8c ê¸°ã \x87 ë\x9d¼ã \x87ã \x88 - retrogame"
        self.assertEqual(fix_mojibake(garbled), "메ㅌ 기ㅇ 라ㅇㅈ - retrogame")
        self.assertEqual(sanitize_folder_name(garbled), "메ㅌ 기ㅇ 라ㅇㅈ - retrogame")

        # 2. Kone.gg 게시글 <title>에서 '- retrogame | Kone' 접미사 제거 및 깨진 인코딩 복원 검증
        html_bytes = "<title>메ㅌ 기ㅇ 라ㅇㅈ - retrogame | Kone</title>".encode(
            "utf-8"
        )
        latin1_decoded = html_bytes.decode("latin1")
        soup = BeautifulSoup(latin1_decoded, "html.parser")
        self.assertEqual(
            _extract_post_title(
                soup, "https://kone.gg/s/retrogame/a6Oecb0oPNImf5z01HGQeb"
            ),
            "메ㅌ 기ㅇ 라ㅇㅈ",
        )

        # 3. KoneWatcher 감시 기준점(last_checked_post)이 상단 공지글을 제외하고 최신 일반 게시글로 기록되는지 검증
        with tempfile.TemporaryDirectory() as tmp:
            seen_path = Path(tmp) / "kone_seen_posts.json"
            board_html = """
            <html><body>
              <a href="/s/retrogame/notice11111111"><span>공지</span><div title="[필독] 이용규칙">[필독] 이용규칙</div><span>1 year ago</span></a>
              <a href="/s/retrogame/a6Oecb0oPNImf5z01HGQeb"><span>정보</span><div title="메ㅌ 기ㅇ 라ㅇㅈ">메ㅌ 기ㅇ 라ㅇㅈ</div><span>28 minutes ago</span></a>
              <a href="/s/retrogame/older222222222"><span>일반</span><div title="이전 게시글">이전 게시글</div><span>1 hour ago</span></a>
            </body></html>
            """
            mock_resp = Mock(
                status_code=200, content=board_html.encode("utf-8"), text=board_html
            )
            with (
                patch("downloader.kone_watcher.SEEN_POSTS_FILE", seen_path),
                patch("downloader.kone_watcher.requests.get", return_value=mock_resp),
            ):
                watcher = KoneWatcher(
                    lambda: dict(config.DEFAULT_SETTINGS), MagicMock()
                )
                res = watcher.check_board(is_manual=False)
                self.assertTrue(res.get("initialized"))
                cp = watcher.get_status().get("last_checked_post")
                self.assertIsNotNone(cp)
                assert cp is not None
                self.assertEqual(cp["id"], "a6Oecb0oPNImf5z01HGQeb")
                self.assertEqual(cp["title"], "메ㅌ 기ㅇ 라ㅇㅈ")
                self.assertEqual(cp["category"], "정보")

            # 4. download_post_by_url('⬇️ 받기' 버튼) 호출 시 force=True로 정상 추가되는지 검증
            fake_dm = MagicMock()
            fake_dm.add_urls.return_value = [MagicMock()]
            post_html = "<html><body>https://1024terabox.com/s/1hDHRjw1ZRnfbdpOgHmlwig?pwd=dao5</body></html>"
            post_resp = Mock(
                status_code=200, content=post_html.encode("utf-8"), text=post_html
            )
            with (
                patch("downloader.kone_watcher.SEEN_POSTS_FILE", seen_path),
                patch("downloader.kone_watcher.requests.get", return_value=post_resp),
            ):
                watcher2 = KoneWatcher(lambda: dict(config.DEFAULT_SETTINGS), fake_dm)
                dl_res = watcher2.download_post_by_url(
                    post_url="https://kone.gg/s/retrogame/awhXmsiTh8KJvWkL5NGQeb",
                    post_title="ㄱㄹㅈㅇㅇ 누가 이거 필요 하다고 봤는뎅",
                    post_id="awhXmsiTh8KJvWkL5NGQeb",
                )
                self.assertTrue(dl_res.get("success"))
                self.assertEqual(dl_res.get("downloads_added"), 1)
                fake_dm.add_urls.assert_called_once()
                _, call_kwargs = fake_dm.add_urls.call_args
                self.assertTrue(call_kwargs.get("force"))

    def test_pixeldrain_resolver_and_job_origin_metadata(self):
        """Pixeldrain 리졸버 동작 및 작업 출처(source_title, source_url, referer) 메타데이터 검증."""
        from downloader.manager import DownloadJob
        from downloader.resolvers.pixeldrain import PixeldrainResolver
        from downloader.url_helper import parse_download_candidates

        # 1. PixeldrainResolver can_handle 검증
        resolver = PixeldrainResolver()
        self.assertTrue(resolver.can_handle("https://pixeldrain.com/u/eXJ4G"))
        self.assertTrue(resolver.can_handle("https://pixeldrain.net/u/abc12345"))
        self.assertFalse(resolver.can_handle("https://example.com/u/eXJ4G"))

        # 2. Pixeldrain resolve 성공 모의 테스트
        mock_info = Mock(status_code=200)
        mock_info.json.return_value = {
            "id": "eXJ4G",
            "name": "RetroGame_Rom.zip",
            "size": 1048576,
        }
        with patch(
            "downloader.resolvers.pixeldrain.requests.get", return_value=mock_info
        ):
            res = resolver.resolve("https://pixeldrain.com/u/eXJ4G")
            self.assertEqual(
                res["url"], "https://pixeldrain.com/api/file/eXJ4G?download"
            )
            self.assertEqual(res["filename"], "RetroGame_Rom.zip")
            self.assertEqual(res["service_name"], "Pixeldrain")

        # 3. Pixeldrain 404 시 의미 있는 에러 메시지 발생 검증
        mock_404 = Mock(status_code=404)
        with patch(
            "downloader.resolvers.pixeldrain.requests.get", return_value=mock_404
        ):
            with self.assertRaises(ValueError) as ctx:
                resolver.resolve("https://pixeldrain.com/u/missing123")
            self.assertIn("Pixeldrain 파일", str(ctx.exception))
            self.assertIn("404", str(ctx.exception))

        # 4. parse_download_candidates에서 source_title, source_url, referer 보존 검증
        cands = parse_download_candidates(
            raw_text="https://pixeldrain.com/u/eXJ4G",
            single_referer="https://kone.gg/s/retrogame/samplepost",
            single_source_title="테스트 레트로 게임 게시글",
            single_source_url="https://kone.gg/s/retrogame/samplepost",
        )
        self.assertEqual(len(cands), 1)
        opts = cands[0]["options"]
        self.assertEqual(opts.get("referer"), "https://kone.gg/s/retrogame/samplepost")
        self.assertEqual(opts.get("source_title"), "테스트 레트로 게임 게시글")
        self.assertEqual(
            opts.get("source_url"), "https://kone.gg/s/retrogame/samplepost"
        )

        # 5. DownloadJob 생성 및 to_dict 직렬화 시 출처 정보 포함 검증
        job = DownloadJob(
            url="https://pixeldrain.com/u/eXJ4G",
            download_dir="./downloads",
            options=opts,
        )
        job_dict = job.to_dict()
        self.assertEqual(job_dict["original_url"], "https://pixeldrain.com/u/eXJ4G")
        self.assertEqual(job_dict["source_title"], "테스트 레트로 게임 게시글")
        self.assertEqual(
            job_dict["source_url"], "https://kone.gg/s/retrogame/samplepost"
        )
        self.assertEqual(job_dict["referer"], "https://kone.gg/s/retrogame/samplepost")


class SplitArchiveAndNaverBlogTests(unittest.TestCase):
    def test_split_archive_extensions(self):
        from downloader.resolvers.webpage import _has_downloadable_extension

        # 다양한 분할 압축 확장자
        for ext in (
            ".z01",
            ".z05",
            ".z99",
            ".001",
            ".002",
            ".010",
            ".r00",
            ".r01",
            ".a00",
            ".a01",
        ):
            url = f"https://example.com/files/archive{ext}"
            self.assertTrue(_has_downloadable_extension(url), f"Failed for {ext}")

        # 쿼리 파라미터 내 분할 압축 파일명
        self.assertTrue(
            _has_downloadable_extension(
                "https://example.com/download?file=game.part01.rar"
            )
        )
        self.assertTrue(
            _has_downloadable_extension(
                "https://example.com/download?filename=patch.z01"
            )
        )

        # 비다운로드 확장자
        self.assertFalse(_has_downloadable_extension("https://example.com/page.html"))
        self.assertFalse(
            _has_downloadable_extension("https://example.com/article/12345")
        )

    def test_naver_blog_attachment_extraction(self):
        from downloader.resolvers.webpage import WebPageResolver

        sample_html = """
        <div class="se-main-container">
            <div class="se-component se-file">
                <div class="se-module se-module-file">
                    <div class="se-file-title">
                        <span class="se-file-name">Saikano_KO.z01</span>
                        <span class="se-file-extension">.z01</span>
                    </div>
                    <a class="se-file-save-button" href="https://download.blog.naver.com/open/abc1234/Saikano_KO.z01">내 PC 저장</a>
                </div>
            </div>
            <div class="se-component se-file">
                <div class="se-module se-module-file">
                    <div class="se-file-title">
                        <span class="se-file-name">Saikano_KO</span>
                        <span class="se-file-extension">.zip</span>
                    </div>
                    <a class="se-file-save-button" href="https://download.blog.naver.com/open/def5678/Saikano_KO.zip">내 PC 저장</a>
                </div>
            </div>
        </div>
        """
        resolver = WebPageResolver()
        title, candidates = resolver.extract_candidates_from_html(
            sample_html, "https://blog.naver.com/sample/12345"
        )

        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["name"], "Saikano_KO.z01")
        self.assertEqual(
            candidates[0]["url"],
            "https://download.blog.naver.com/open/abc1234/Saikano_KO.z01",
        )
        self.assertEqual(candidates[1]["name"], "Saikano_KO.zip")
        self.assertEqual(
            candidates[1]["url"],
            "https://download.blog.naver.com/open/def5678/Saikano_KO.zip",
        )


class RomsfunResolverTests(unittest.TestCase):
    def test_can_handle(self):
        from downloader.resolvers.romsfun import RomsfunResolver

        resolver = RomsfunResolver()

        self.assertTrue(
            resolver.can_handle(
                "https://romsfun.com/download/saishuu-heiki-kanojo-166134/1"
            )
        )
        self.assertTrue(
            resolver.can_handle(
                "https://romsfun.com/download/saishuu-heiki-kanojo-166134"
            )
        )
        self.assertTrue(
            resolver.can_handle(
                "https://romsfun.com/roms/playstation-2/saishuu-heiki-kanojo.html"
            )
        )
        self.assertTrue(
            resolver.can_handle("https://www.romsfun.com/download/pokemon-1234/1")
        )
        self.assertFalse(resolver.can_handle("https://google.com/download/test"))
        self.assertFalse(
            resolver.can_handle("https://example.com/saishuu-heiki-kanojo-166134/1")
        )
        self.assertFalse(resolver.can_handle(""))

    def test_resolve_direct_download(self):
        from downloader.resolvers.romsfun import RomsfunResolver

        resolver = RomsfunResolver()

        mock_page_html = """
        <html>
            <head><title>Download Saishuu Heiki Kanojo</title></head>
            <body>
                <div id="download-container" data-ajax-url="https://romsfun.com/wp-admin/admin-ajax.php">
                    <div id="download-button" class="hidden">
                        <a id="download-link" href="https://sto.romsfast.com/old/Saishuu%20Heiki%20Kanojo.zip">Download</a>
                    </div>
                </div>
            </body>
        </html>
        """
        mock_ajax_json = {
            "success": True,
            "data": {
                "html": '<a id="download-link" href="https://sto.romsfast.com/PS2-Redump/Saishuu%20Heiki%20Kanojo%20(Japan).zip?e=179999&s=abc">Download Now</a>'
            },
        }

        mock_page_resp = Mock(status_code=200, ok=True, text=mock_page_html)
        mock_ajax_resp = Mock(status_code=200, ok=True)
        mock_ajax_resp.json.return_value = mock_ajax_json

        with patch("downloader.resolvers.romsfun.requests.Session") as mock_session_cls:
            mock_session = mock_session_cls.return_value
            mock_session.get.return_value = mock_page_resp
            mock_session.post.return_value = mock_ajax_resp

            res = resolver.resolve(
                "https://romsfun.com/download/saishuu-heiki-kanojo-166134/1"
            )
            self.assertEqual(res["source_service"], "Romsfun")
            self.assertEqual(res["filename"], "Saishuu Heiki Kanojo (Japan).zip")
            self.assertEqual(
                res["url"],
                "https://sto.romsfast.com/PS2-Redump/Saishuu%20Heiki%20Kanojo%20(Japan).zip?e=179999&s=abc",
            )
            self.assertEqual(
                res["headers"]["Referer"],
                "https://romsfun.com/download/saishuu-heiki-kanojo-166134/1",
            )
            self.assertEqual(res["subfolder"], "Saishuu Heiki Kanojo")

    def test_resolve_404_raises_error(self):
        from downloader.resolvers.romsfun import RomsfunResolver

        resolver = RomsfunResolver()

        mock_404_resp = Mock(status_code=404, ok=False)
        with patch("downloader.resolvers.romsfun.requests.Session") as mock_session_cls:
            mock_session = mock_session_cls.return_value
            mock_session.get.return_value = mock_404_resp

            with self.assertRaises(FileNotFoundError):
                resolver.resolve(
                    "https://romsfun.com/download/non-existent-rom-999999/1"
                )


class DuplicateExclusionAndRetryTests(unittest.TestCase):
    def test_duplicate_registered_as_failed_and_retryable(self):
        from downloader.manager import DownloadManager, canonical_url_key

        mock_settings = {
            "download_dir": "./downloads",
            "max_concurrent_downloads": 2,
            "check_duplicate_url": True,
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            hist_path = Path(tmp_dir) / "completed_downloads.json"
            with patch("downloader.manager.HISTORY_FILE", hist_path):
                dm = DownloadManager(settings_getter=lambda: mock_settings)
                test_url = "https://blog.naver.com/sample/12345"

                # 1. 첫 번째 작업 등록 및 완료 시뮬레이션
                job1 = dm.add_url(test_url)
                self.assertIsNotNone(job1)
                assert job1 is not None
                job1.status = "completed"
                dm._record_completed_history(job1)

                key = canonical_url_key(test_url)
                self.assertIn(key, dm._completed_history)

                # 2. 동일 링크 재추가 (register_duplicate_as_failed=True)
                job2 = dm.add_url(
                    test_url, skip_duplicate=True, register_duplicate_as_failed=True
                )
                self.assertIsNotNone(job2)
                assert job2 is not None
                self.assertEqual(job2.status, "failed")
                self.assertIn("중복 다운로드 링크 자동 제외", job2.error_message)
                self.assertIn(job2.id, dm.jobs)

                # 3. 실패한 중복 작업 재시도 (retry_job)
                retry_ok = dm.retry_job(job2.id)
                self.assertTrue(retry_ok)
                self.assertEqual(job2.status, "queued")
                self.assertEqual(job2.error_message, "")
                # 완료 히스토리에서 해당 URL 제거 확인 (재다운로드 허용)
                self.assertNotIn(key, dm._completed_history)

                # 4. register_duplicate_as_failed=False인 경우 None 반환 확인
                job3 = dm.add_url(
                    test_url, skip_duplicate=True, register_duplicate_as_failed=False
                )
                # 현재 job2가 큐에 있으므로 중복 감지되어 None 반환
                self.assertIsNone(job3)

    def test_base64_detection_and_service_format_analysis(self):
        """Base64 인코딩 링크 검출 루틴 강화 및 단축 URL/다운로드 형식 분석 루틴 검증."""
        from downloader.resolvers.gigafile import GigaFileResolver
        from downloader.url_helper import (
            clean_url,
            decode_base64_string,
            detect_url_service_type,
            is_shortened_url,
            parse_download_candidates,
            unshorten_url,
        )

        # 1. GigaFileResolver can_handle 검증 (xgf.nu 지원)
        giga = GigaFileResolver()
        self.assertTrue(giga.can_handle("https://xgf.nu/3cM8o"))
        self.assertTrue(giga.can_handle("https://sub.xgf.nu/abcd"))
        self.assertTrue(
            giga.can_handle(
                "https://23.gigafile.nu/0206-b503f8d9b4200b001d63e95d91483137e"
            )
        )
        self.assertFalse(giga.can_handle("https://google.com/test"))

        # 2. 단축 URL 판별 (is_shortened_url)
        self.assertTrue(is_shortened_url("https://xgf.nu/3cM8o"))
        self.assertTrue(is_shortened_url("https://bit.ly/3xyz123"))
        self.assertTrue(is_shortened_url("https://url.kr/abc987"))
        self.assertFalse(
            is_shortened_url(
                "https://23.gigafile.nu/0206-b503f8d9b4200b001d63e95d91483137e"
            )
        )
        self.assertFalse(
            is_shortened_url("https://kone.gg/s/retrogame/c_eLH0X_KETbj9iVMIH6eb")
        )

        # 3. Base64 단일 문자열 및 주변 텍스트/암호 포함 검출
        # (a) 단일 Base64 문자열 (https://xgf.nu/3cM8o)
        b64_pure = "aHR0cHM6Ly94Z2YubnUvM2NNOG8="
        dec_pure = decode_base64_string(b64_pure)
        self.assertEqual(dec_pure, "https://xgf.nu/3cM8o")

        # (b) 한국어 문맥 + Base64 + 암호
        mixed_text = "다운로드 링크입니다: aHR0cHM6Ly94Z2YubnUvM2NNOG8= 비번: 5678"
        dec_mixed = decode_base64_string(mixed_text)
        self.assertIn("https://xgf.nu/3cM8o", dec_mixed)

        # (c) clean_url로 추출 및 암호 병합 (GigaFile dlkey)
        cleaned = clean_url(mixed_text)
        self.assertTrue(
            cleaned.startswith("https://xgf.nu/3cM8o?dlkey=5678")
            or "dlkey=5678" in cleaned
        )

        # 4. parse_download_candidates에서 본문 텍스트 내 Base64 링크 추출
        article_text = """
        안녕하세요. 파일 공유합니다.
        링크: aHR0cHM6Ly94Z2YubnUvM2NNOG8=
        비밀번호: 4321
        즐거운 하루 되세요!
        """
        cands = parse_download_candidates(raw_text=article_text)
        self.assertEqual(len(cands), 1)
        self.assertIn("xgf.nu/3cM8o", cands[0]["url"])
        self.assertEqual(cands[0]["options"].get("password"), "4321")

        # 5. unshorten_url 및 detect_url_service_type 검증 (Mock)
        mock_resp = Mock()
        mock_resp.url = "https://23.gigafile.nu/0206-b503f8d9b4200b001d63e95d91483137e"
        mock_resp.__enter__ = Mock(return_value=mock_resp)
        mock_resp.__exit__ = Mock(return_value=False)

        with patch("downloader.url_helper.requests.get", return_value=mock_resp):
            unshortened = unshorten_url("https://xgf.nu/3cM8o")
            self.assertEqual(
                unshortened,
                "https://23.gigafile.nu/0206-b503f8d9b4200b001d63e95d91483137e",
            )

            # 서비스 형식 분석
            svc_type, final_u = detect_url_service_type("https://xgf.nu/3cM8o")
            self.assertEqual(svc_type, "GigaFile")
            self.assertEqual(
                final_u, "https://23.gigafile.nu/0206-b503f8d9b4200b001d63e95d91483137e"
            )

        # 6. 다양한 URL 형식 분석 (detect_url_service_type)
        self.assertEqual(
            detect_url_service_type("magnet:?xt=urn:btih:abcdef")[0], "Magnet"
        )
        self.assertEqual(
            detect_url_service_type(
                "https://1024terabox.com/s/15yww7pCtsW_8JDTRelsMRw"
            )[0],
            "TeraBox",
        )
        self.assertEqual(
            detect_url_service_type("https://example.com/files/game.zip")[0],
            "Direct File",
        )
        self.assertEqual(
            detect_url_service_type("https://kone.gg/s/retrogame")[0], "WebPage"
        )

    def test_vikingfile_resolver_turnstile_bypass_and_s3_direct_link(self):
        """VikingFile 리졸버의 Cloudflare Turnstile 우회 및 S3 직링크 해석 검증."""
        from downloader.resolvers.vikingfile import VikingFileResolver

        resolver = VikingFileResolver()

        # 1. can_handle 검증
        self.assertTrue(resolver.can_handle("https://vikingfile.com/f/vAXzgTjLOu"))
        self.assertTrue(resolver.can_handle("https://vik1ngfile.site/f/vAXzgTjLOu"))
        self.assertTrue(resolver.can_handle("https://vik1ngf1le.online/f/SSkbCqs4D6"))
        self.assertTrue(
            resolver.can_handle("https://vikingfile.com/d/57Zu11aaT3/test.zip")
        )
        self.assertFalse(resolver.can_handle("https://example.com/f/vAXzgTjLOu"))

        # 2. 파일 삭제/404 시 FileNotFoundError 발생 검증
        mock_404_resp = Mock(status_code=404)
        with patch(
            "downloader.resolvers.vikingfile.requests.Session.get",
            return_value=mock_404_resp,
        ):
            with self.assertRaises(FileNotFoundError):
                resolver.resolve("https://vik1ngfile.site/f/nonexistent")

        # 3. FlareSolverr 우회 경로 검증
        mock_flare_resp = Mock(status_code=200)
        mock_flare_resp.json.return_value = {
            "solution": {
                "response": '<html><head><title>test.zip</title></head><body><a id="download-link" href="https://vikingfile.com/d/abc/test.zip">Download</a></body></html>',
                "cookies": [{"name": "cf_clearance", "value": "xyz123"}],
            }
        }
        mock_s3_resp = Mock()
        mock_s3_resp.status_code = 200
        mock_s3_resp.url = "https://s3.ovh.net/bucket/test.zip?signature=123"
        mock_s3_resp.headers = {
            "content-length": "1048576",
            "content-disposition": 'attachment; filename="test.zip"',
        }
        mock_s3_resp.__enter__ = Mock(return_value=mock_s3_resp)
        mock_s3_resp.__exit__ = Mock(return_value=False)

        with (
            patch(
                "downloader.resolvers.vikingfile.requests.post",
                return_value=mock_flare_resp,
            ),
            patch(
                "downloader.resolvers.vikingfile.requests.Session.get",
                return_value=mock_s3_resp,
            ),
        ):
            res = resolver.resolve(
                "https://vik1ngfile.site/f/vAXzgTjLOu",
                options={"flaresolverr_url": "http://localhost:8191"},
            )
            self.assertEqual(res["source_service"], "VikingFile")
            self.assertEqual(
                res["url"], "https://s3.ovh.net/bucket/test.zip?signature=123"
            )
            self.assertEqual(res["filename"], "test.zip")
            self.assertEqual(res["size"], 1048576)
            self.assertIn("cf_clearance=xyz123", res["cookies"])

        # 4. DrissionPage 스텔스 브라우저 우회 경로 검증 (Turnstile 감지 시)
        mock_turnstile_html = """
        <html>
            <head><title>코나츠.zip - VikingFile</title></head>
            <body>
                <div id="captcha-download">
                    <script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>
                </div>
            </body>
        </html>
        """
        mock_init_resp = Mock(
            status_code=200,
            text=mock_turnstile_html,
            url="https://vik1ngfile.site/f/vAXzgTjLOu",
        )
        with (
            patch("downloader.resolvers.vikingfile.requests.Session.get") as mock_get,
            patch(
                "downloader.resolvers.vikingfile._resolve_via_drission"
            ) as mock_drission,
        ):
            mock_get.side_effect = [mock_init_resp, mock_s3_resp]
            mock_drission.return_value = (
                "https://vikingfile.com/d/57Zu11aaT3/konatsu.zip",
                "코나츠.zip",
                "theme=light",
            )
            res = resolver.resolve("https://vik1ngfile.site/f/vAXzgTjLOu")
            self.assertEqual(res["source_service"], "VikingFile")
            self.assertEqual(
                res["url"], "https://s3.ovh.net/bucket/test.zip?signature=123"
            )
            self.assertEqual(res["filename"], "코나츠.zip")
            self.assertEqual(res["size"], 1048576)
            self.assertIn("theme=light", res["cookies"])
            mock_drission.assert_called_once()

    def test_auto_manual_download_distinction(self):
        """자동/수동 다운로드 구분 플래그 및 API/매니저 연동 검증."""
        import tempfile

        from downloader.manager import DownloadManager
        from downloader.url_helper import parse_download_candidates

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            dm = DownloadManager(
                settings_getter=lambda: {
                    "download_dir": tmp_dir,
                    "check_duplicate_url": False,
                }
            )
            try:
                # 1. 수동 작업 (기본값)
                job_manual = dm.add_url("https://example.com/manual.zip", is_auto=False)
                self.assertIsNotNone(job_manual)
                assert job_manual is not None
                self.assertFalse(job_manual.is_auto)
                self.assertEqual(job_manual.download_type, "manual")
                d_manual = job_manual.to_dict()
                self.assertFalse(d_manual["is_auto"])
                self.assertEqual(d_manual["download_type"], "manual")

                # 2. 자동 작업 (is_auto=True)
                job_auto = dm.add_url("https://example.com/auto.zip", is_auto=True)
                self.assertIsNotNone(job_auto)
                assert job_auto is not None
                self.assertTrue(job_auto.is_auto)
                self.assertEqual(job_auto.download_type, "auto")
                d_auto = job_auto.to_dict()
                self.assertTrue(d_auto["is_auto"])
                self.assertEqual(d_auto["download_type"], "auto")

                # 3. parse_download_candidates 옵션 연동
                cands = parse_download_candidates(
                    raw_text="https://example.com/item.zip",
                    single_is_auto=True,
                )
                self.assertEqual(len(cands), 1)
                self.assertTrue(cands[0]["options"]["is_auto"])

                # 4. add_urls 일괄 추가 시 상속
                jobs = dm.add_urls(cands, is_auto=True)
                self.assertEqual(len(jobs), 1)
                self.assertTrue(jobs[0].is_auto)
                self.assertEqual(jobs[0].download_type, "auto")

                # 5. 히스토리 기록 시 보존
                job_auto.status = "completed"
                job_auto.filename = "auto.zip"
                dm._record_completed_history(job_auto)
                hist = dm.get_history()
                auto_hist = [h for h in hist if h["url"] == "https://example.com/auto.zip"]
                self.assertTrue(len(auto_hist) > 0)
                self.assertTrue(auto_hist[0]["is_auto"])
                self.assertEqual(auto_hist[0]["download_type"], "auto")
            finally:
                dm.stop()

    def test_resume_download_part_file_preservation_and_range_request(self):
        """다운로드 중단/오류 발생 시 .part 임시 파일 보존 및 HTTP Range 이어받기 검증."""
        import os
        import tempfile
        from unittest.mock import Mock, patch

        from downloader.engine import DownloadTask

        with tempfile.TemporaryDirectory() as tmp_dir:
            task = DownloadTask(
                url="https://example.com/largefile.iso",
                dest_dir=tmp_dir,
                filename="largefile.iso",
                partial_id="task123",
            )
            part_path = os.path.join(tmp_dir, "largefile.iso.task123.part")

            # 1. 1차 다운로드 중 오류 발생 시뮬레이션:
            # 100바이트 스트리밍 도중 네트워크 에러 발생
            mock_resp_fail = Mock()
            mock_resp_fail.status_code = 200
            mock_resp_fail.headers = {
                "Content-Length": "1000",
                "Content-Type": "application/octet-stream",
            }
            mock_resp_fail.url = "https://example.com/largefile.iso"
            mock_resp_fail.raise_for_status = Mock()

            def fail_iter(chunk_size=1024):
                yield b"A" * 100
                raise ConnectionResetError("네트워크 연결 끊김 시뮬레이션")

            mock_resp_fail.iter_content = fail_iter

            with patch(
                "downloader.engine.requests.Session.get", return_value=mock_resp_fail
            ):
                result1 = task.run()

            # 오류 반환 확인
            self.assertFalse(result1["success"])
            self.assertEqual(result1["status"], "failed")
            self.assertEqual(result1["downloaded_bytes"], 100)

            # .part 파일이 삭제되지 않고 디스크에 보존되어 있어야 함!
            self.assertTrue(os.path.exists(part_path))
            self.assertEqual(os.path.getsize(part_path), 100)

            # 2. 2차 다운로드 (재시도) 시뮬레이션:
            # 보존된 100바이트 .part 파일이 있으므로 Range: bytes=100- 요청 전송 확인
            captured_headers = {}

            mock_resp_resume = Mock()
            mock_resp_resume.status_code = 206  # Partial Content
            mock_resp_resume.headers = {
                "Content-Range": "bytes 100-999/1000",
                "Content-Length": "900",
                "Content-Type": "application/octet-stream",
            }
            mock_resp_resume.url = "https://example.com/largefile.iso"
            mock_resp_resume.raise_for_status = Mock()

            def success_iter(chunk_size=1024):
                yield b"B" * 900

            mock_resp_resume.iter_content = success_iter

            def mock_get(url, headers=None, **kwargs):
                nonlocal captured_headers
                captured_headers = dict(headers or {})
                return mock_resp_resume

            with patch("downloader.engine.requests.Session.get", side_effect=mock_get):
                result2 = task.run()

            # Range 요청 헤더 확인
            self.assertEqual(captured_headers.get("Range"), "bytes=100-")
            # 다운로드 완료 확인
            self.assertTrue(result2["success"])
            self.assertEqual(result2["status"], "completed")
            final_file = os.path.join(tmp_dir, "largefile.iso")
            self.assertTrue(os.path.exists(final_file))
            self.assertEqual(os.path.getsize(final_file), 1000)
            with open(final_file, "rb") as f:
                content = f.read()
                self.assertEqual(content, b"A" * 100 + b"B" * 900)

    def test_retry_job_part_file_handling_and_cleanup(self):
        """매니저에서 retry_job 시 .part 크기 반영 및 remove_job/clear_jobs 시 .part 정리 검증."""
        import os
        import tempfile
        from unittest.mock import patch

        from downloader.manager import DownloadJob, DownloadManager

        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(DownloadManager, "_start_workers"):
                dm = DownloadManager(
                    settings_getter=lambda: {
                        "download_dir": tmp_dir,
                        "check_duplicate_url": False,
                    }
                )
            job = DownloadJob(
                url="https://example.com/test_resume.bin", download_dir=tmp_dir
            )
            job.filename = "test_resume.bin"
            job.status = "failed"
            job.total_bytes = 1024
            dm.jobs[job.id] = job

            # 임의로 임시 .part 파일 생성 (512바이트)
            part_path = os.path.join(tmp_dir, f"test_resume.bin.{job.id}.part")
            with open(part_path, "wb") as f:
                f.write(b"X" * 512)

            # 1. retry_job 호출 시 기존 .part 크기 감지 및 진행도 유지
            ok = dm.retry_job(job.id)
            self.assertTrue(ok)
            self.assertEqual(job.downloaded_bytes, 512)
            self.assertEqual(job.progress, 50.0)
            self.assertEqual(job.status, "queued")

            # 2. remove_job 호출 시 사용자의 명시적 삭제이므로 .part 파일 정리
            self.assertTrue(os.path.exists(part_path))
            rm_ok = dm.remove_job(job.id)
            self.assertTrue(rm_ok)
            self.assertFalse(os.path.exists(part_path))

    def test_ignore_ssl_certs_configuration(self):
        """SSL 인증서 검증 무시 설정 활성화/비활성화 및 requests/ssl 동작 검증."""
        import ssl

        import requests

        import config

        # 1. 설정 기본값 검증 (기본: False)
        self.assertIn("ignore_ssl_certs", config.DEFAULT_SETTINGS)
        self.assertFalse(config.DEFAULT_SETTINGS["ignore_ssl_certs"])

        # 2. 비활성화 상태 확인
        config.configure_ssl_verification(False)
        s_verify = requests.Session()
        self.assertTrue(s_verify.verify)
        ctx_verify = ssl.create_default_context()
        self.assertEqual(ctx_verify.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx_verify.check_hostname)

        # 3. 활성화 상태 확인 (SSL 검증 무시)
        config.configure_ssl_verification(True)
        s_noverify = requests.Session()
        self.assertFalse(s_noverify.verify)
        ctx_noverify = ssl.create_default_context()
        self.assertEqual(ctx_noverify.verify_mode, ssl.CERT_NONE)
        self.assertFalse(ctx_noverify.check_hostname)

        # 복구
        config.configure_ssl_verification(False)


class RootzResolverTests(unittest.TestCase):
    def test_can_handle(self):
        from downloader.resolvers.rootz import RootzResolver

        resolver = RootzResolver()
        self.assertTrue(resolver.can_handle("https://www.rootz.so/d/1wBzrE"))
        self.assertTrue(resolver.can_handle("http://rootz.so/d/test-file_123"))
        self.assertFalse(resolver.can_handle("https://rootz.so/"))
        self.assertFalse(resolver.can_handle("https://rootz.so/login"))
        self.assertFalse(resolver.can_handle("https://example.com/d/1wBzrE"))
        self.assertFalse(resolver.can_handle(""))

    def test_dispatcher_integration(self):
        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.rootz import RootzResolver

        resolver = default_dispatcher.get_resolver("https://www.rootz.so/d/1wBzrE")
        self.assertIsInstance(resolver, RootzResolver)

    def test_resolve_success(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.rootz import RootzResolver

        resolver = RootzResolver()
        sample_url = "https://www.rootz.so/d/1wBzrE"

        mock_page_resp = MagicMock()
        mock_page_resp.status_code = 200
        mock_page_resp.text = "<html><head><title>My_Archive_File.part1.rar - Rootz</title></head><body></body></html>"

        mock_proxy_resp = MagicMock()
        mock_proxy_resp.status_code = 302
        mock_proxy_resp.headers = {
            "Location": "https://cdn-files.alcyone.so/users/123/sample.rar?filename=My_Archive_File.part1.rar"
        }

        mock_head_resp = MagicMock()
        mock_head_resp.status_code = 200
        mock_head_resp.headers = {"Content-Length": "1048576"}

        with patch("downloader.resolvers.rootz.requests.Session") as mock_session_cls:
            mock_session = mock_session_cls.return_value
            mock_session.cookies.get_dict.return_value = {"cookie_key": "cookie_val"}
            mock_session.get.side_effect = [mock_page_resp, mock_proxy_resp]
            mock_session.head.return_value = mock_head_resp

            result = resolver.resolve(sample_url)

            self.assertEqual(
                result["url"],
                "https://cdn-files.alcyone.so/users/123/sample.rar?filename=My_Archive_File.part1.rar",
            )
            self.assertEqual(result["filename"], "My_Archive_File.part1.rar")
            self.assertEqual(result["file_size"], 1048576)
            self.assertEqual(result["source_service"], "Rootz")
            self.assertEqual(result["cookies"], {"cookie_key": "cookie_val"})
            self.assertIn("User-Agent", result["headers"])
            self.assertEqual(result["referer"], "https://www.rootz.so/")

    def test_resolve_404(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.rootz import RootzResolver

        resolver = RootzResolver()
        sample_url = "https://www.rootz.so/d/nonexistent"

        mock_page_resp = MagicMock()
        mock_page_resp.status_code = 404

        with patch("downloader.resolvers.rootz.requests.Session") as mock_session_cls:
            mock_session = mock_session_cls.return_value
            mock_session.get.return_value = mock_page_resp

            with self.assertRaises(ValueError) as cm:
                resolver.resolve(sample_url)
            self.assertIn("404", str(cm.exception))


class GofilePasswordTests(unittest.TestCase):
    def test_password_required_fallback_to_terabox_password_success(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        # 수동 비밀번호가 잘못 입력된 경우, terabox_password로 자동 재시도하여 성공하는 시나리오
        url = "https://gofile.io/d/WOP99VgW?pwd=wrong_manual"

        # 1차 시도 (수동 비밀번호 wrong_manual): passwordWrong 반환
        resp1 = MagicMock()
        resp1.status_code = 200
        resp1.json.return_value = {
            "status": "ok",
            "data": {
                "canAccess": False,
                "password": True,
                "passwordStatus": "passwordWrong",
            },
        }

        # 2차 시도 (기본 패스워드 terabox_password 'dao5' 자동 재시도): 성공 반환
        resp2 = MagicMock()
        resp2.status_code = 200
        resp2.json.return_value = {
            "status": "ok",
            "data": {
                "canAccess": True,
                "children": {
                    "f1": {
                        "type": "file",
                        "name": "RomForge.zip",
                        "link": "https://store.gofile.io/dl/RomForge.zip",
                    }
                },
            },
        }

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.side_effect = [resp1, resp2]

        with (
            patch(
                "downloader.resolvers.gofile.requests.Session",
                return_value=fake_session,
            ),
            patch(
                "downloader.resolvers.gofile.get_guest_token", return_value="guest_tok"
            ),
            patch(
                "downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"
            ),
        ):
            res = resolver.resolve(url, options={"terabox_password": "dao5"})
            self.assertEqual(res["filename"], "RomForge.zip")
            self.assertEqual(res["url"], "https://store.gofile.io/dl/RomForge.zip")
            self.assertEqual(fake_session.get.call_count, 2)

    def test_password_in_url_query_success(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/WOP99VgW?pwd=mypassword"

        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "status": "ok",
            "data": {
                "canAccess": True,
                "children": {
                    "f1": {
                        "type": "file",
                        "name": "RomForge.zip",
                        "link": "https://store.gofile.io/dl/RomForge.zip",
                    }
                },
            },
        }

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.return_value = resp

        with (
            patch(
                "downloader.resolvers.gofile.requests.Session",
                return_value=fake_session,
            ),
            patch(
                "downloader.resolvers.gofile.get_guest_token", return_value="guest_tok"
            ),
            patch(
                "downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"
            ),
        ):
            res = resolver.resolve(url)
            self.assertEqual(res["filename"], "RomForge.zip")
            self.assertEqual(fake_session.get.call_count, 1)

    def test_password_required_no_password_error_message(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/WOP99VgW"

        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "status": "ok",
            "data": {
                "canAccess": False,
                "password": True,
                "passwordStatus": "passwordRequired",
            },
        }

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.return_value = resp

        with (
            patch(
                "downloader.resolvers.gofile.requests.Session",
                return_value=fake_session,
            ),
            patch(
                "downloader.resolvers.gofile.get_guest_token", return_value="guest_tok"
            ),
            patch(
                "downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"
            ),
            patch("config.load_settings", return_value={"terabox_password": ""}),
        ):
            with self.assertRaises(ValueError) as cm:
                resolver.resolve(url, options={})
            self.assertIn("비밀번호로 보호되어 있는 링크입니다", str(cm.exception))

    def test_password_wrong_error_message(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/WOP99VgW"

        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "status": "ok",
            "data": {
                "canAccess": False,
                "password": True,
                "passwordStatus": "passwordWrong",
            },
        }

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.return_value = resp

        with (
            patch(
                "downloader.resolvers.gofile.requests.Session",
                return_value=fake_session,
            ),
            patch(
                "downloader.resolvers.gofile.get_guest_token", return_value="guest_tok"
            ),
            patch(
                "downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"
            ),
            patch("config.load_settings", return_value={"terabox_password": ""}),
        ):
            with self.assertRaises(ValueError) as cm:
                resolver.resolve(url, options={"password": "wrong_password"})
            self.assertIn("비밀번호가 일치하지 않습니다", str(cm.exception))
            self.assertIn("wrong_password", str(cm.exception))

    def test_gofile_wrong_token_auto_recovery(self):
        """GoFile API가 error-wrongToken을 반환하면 토큰을 재발급받아 자동으로 재시도하는지 검증."""
        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/TESTRETRY"

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        # 1차 시도: error-wrongToken, 2차 시도: 정상 파일 응답
        resp_fail = MagicMock()
        resp_fail.status_code = 401
        resp_fail.json.return_value = {"status": "error-wrongToken", "data": {}}

        resp_ok = MagicMock()
        resp_ok.status_code = 200
        resp_ok.json.return_value = {
            "status": "ok",
            "data": {
                "type": "file",
                "name": "Recovered.zip",
                "link": "https://store.gofile.io/dl/Recovered.zip",
            },
        }
        fake_session.get.side_effect = [resp_fail, resp_ok]

        with (
            patch("downloader.resolvers.gofile.requests.Session", return_value=fake_session),
            patch("downloader.resolvers.gofile.get_guest_token", side_effect=["old_token", "new_token"]) as mock_tok,
            patch("downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"),
            patch("downloader.resolvers.gofile._clear_guest_token") as mock_clear,
        ):
            res = resolver.resolve(url)
            self.assertEqual(res["url"], "https://store.gofile.io/dl/Recovered.zip")
            mock_clear.assert_called_once()
            self.assertEqual(mock_tok.call_count, 2)

    def test_gofile_rate_limit_friendly_error(self):
        """GoFile API가 error-rateLimit / HTTP 429를 반환하면 사용자 친화적인 메시지를 전달하는지 검증."""
        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/TESTRATE"

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        resp_429 = MagicMock()
        resp_429.status_code = 429
        resp_429.json.return_value = {"status": "error-rateLimit", "data": {}}
        fake_session.get.return_value = resp_429

        with (
            patch("downloader.resolvers.gofile.requests.Session", return_value=fake_session),
            patch("downloader.resolvers.gofile.get_guest_token", return_value="token123"),
            patch("downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"),
        ):
            with self.assertRaises(RuntimeError) as cm:
                resolver.resolve(url)
            self.assertIn("요청 한도 초과", str(cm.exception))
            self.assertIn("Rate Limit", str(cm.exception))

    def test_gofile_multi_file_folder_resolution(self):
        """GoFile 공유 폴더에 복수의 파일이 있을 때 모든 파일이 files 목록에 담기고 공통 접두사로 subfolder가 지정되는지 검증."""
        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/e5BFgLsj"

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        resp_ok = MagicMock()
        resp_ok.status_code = 200
        resp_ok.json.return_value = {
            "status": "ok",
            "data": {
                "id": "e5BFgLsj",
                "name": "e5BFgLsj",
                "type": "folder",
                "children": {
                    "id1": {
                        "id": "id1",
                        "name": "SpiderManTrilogy-data.nx2apak",
                        "type": "file",
                        "size": 16622271960,
                        "link": "https://store1.gofile.io/download/web/id1/SpiderManTrilogy-data.nx2apak",
                    },
                    "id2": {
                        "id": "id2",
                        "name": "SpiderManTrilogy.apk",
                        "type": "file",
                        "size": 71164810,
                        "link": "https://file-na-lax-1.gofile.io/download/web/id2/SpiderManTrilogy.apk",
                    },
                },
            },
        }
        fake_session.get.return_value = resp_ok

        with (
            patch("downloader.resolvers.gofile.requests.Session", return_value=fake_session),
            patch("downloader.resolvers.gofile.get_guest_token", return_value="token123"),
            patch("downloader.resolvers.gofile.get_gofile_secret", return_value="sec_123"),
        ):
            res = resolver.resolve(url)
            self.assertEqual(res["filename"], "SpiderManTrilogy-data.nx2apak")
            self.assertEqual(
                res["url"],
                "https://store1.gofile.io/download/web/id1/SpiderManTrilogy-data.nx2apak",
            )
            self.assertEqual(res["subfolder"], "SpiderManTrilogy")
            self.assertIn("files", res)
            self.assertEqual(len(res["files"]), 2)
            self.assertEqual(res["files"][0]["name"], "SpiderManTrilogy-data.nx2apak")
            self.assertEqual(res["files"][1]["name"], "SpiderManTrilogy.apk")
            self.assertEqual(
                res["files"][1]["url"],
                "https://file-na-lax-1.gofile.io/download/web/id2/SpiderManTrilogy.apk",
            )
            self.assertEqual(res["files"][1]["size"], 71164810)

    def test_gofile_token_persistence(self):
        """GoFile 게스트 토큰의 디스크 저장, 로드, 삭제가 정상 작동하는지 검증."""
        import tempfile
        from pathlib import Path
        from downloader.resolvers import gofile

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "data" / "gofile_session.json"
            with patch("downloader.resolvers.gofile._get_token_file_path", return_value=tmp_path):
                # 1. 초기 상태는 None
                self.assertIsNone(gofile._load_persisted_token())

                # 2. 저장 후 로드 성공
                gofile._save_persisted_token("persisted_test_token")
                self.assertTrue(tmp_path.exists())
                self.assertEqual(gofile._load_persisted_token(), "persisted_test_token")

                # 3. 토큰 삭제
                gofile._clear_guest_token()
                self.assertFalse(tmp_path.exists())
                self.assertIsNone(gofile._load_persisted_token())

    def test_gofile_fallback_secret_on_timeout(self):
        """GoFile 웹페이지 연결 시간 초과 시 기본 백업 secret으로 안전하게 폴백되는지 검증."""
        import requests
        from downloader.resolvers.gofile import get_gofile_secret, DEFAULT_WT_SECRET

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.side_effect = requests.exceptions.ConnectTimeout("Connection timed out")

        with patch("downloader.resolvers.gofile._cached_secret", None):
            secret = get_gofile_secret(fake_session, force_refresh=True)
            self.assertEqual(secret, DEFAULT_WT_SECRET)

    def test_gofile_proxy_applied(self):
        """GoFile 옵션에 프록시가 주어지면 requests.Session.proxies에 정상 설정되는지 검증."""
        from downloader.resolvers.gofile import GofileResolver

        resolver = GofileResolver()
        url = "https://gofile.io/d/TESTPROXY"

        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "status": "ok",
            "data": {"type": "file", "name": "f.zip", "link": "https://store.gofile.io/f.zip"},
        }
        fake_session.get.return_value = resp

        with (
            patch("downloader.resolvers.gofile.requests.Session", return_value=fake_session),
            patch("downloader.resolvers.gofile.get_guest_token", return_value="tok"),
            patch("downloader.resolvers.gofile.get_gofile_secret", return_value="sec"),
        ):
            resolver.resolve(url, options={"gofile_proxy": "http://127.0.0.1:8080"})
            self.assertEqual(fake_session.proxies, {"http": "http://127.0.0.1:8080", "https": "http://127.0.0.1:8080"})


class MegaResolverTests(unittest.TestCase):
    def test_can_handle(self):
        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.mega import MegaResolver

        resolver = MegaResolver()
        self.assertTrue(
            resolver.can_handle(
                "https://mega.nz/file/KV0U3RbY#LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
            )
        )
        self.assertTrue(
            resolver.can_handle(
                "https://mega.co.nz/#!KV0U3RbY!LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
            )
        )
        self.assertTrue(
            resolver.can_handle(
                "https://mega.io/file/KV0U3RbY#LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
            )
        )
        self.assertFalse(
            resolver.can_handle(
                "https://example.com/file/KV0U3RbY#LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
            )
        )
        self.assertFalse(resolver.can_handle(""))

        # dispatcher 매칭 검증
        disp_res = default_dispatcher.get_resolver(
            "https://mega.nz/file/KV0U3RbY#LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
        )
        self.assertIsInstance(disp_res, MegaResolver)

    def test_resolve_success(self):
        from unittest.mock import MagicMock, patch

        from transferit._crypto import b64_to_a32, encrypt_attr

        from downloader.resolvers.mega import MegaResolver

        resolver = MegaResolver()
        url = (
            "https://mega.nz/file/KV0U3RbY#LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
        )

        key_a32 = b64_to_a32("LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM")
        from transferit._crypto import b64url_encode

        enc_attr_b64 = b64url_encode(
            encrypt_attr({"n": "Tokyo_Bus_Guide.xdelta"}, key_a32)
        )

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [
            {
                "s": 16408976,
                "at": enc_attr_b64,
                "g": "https://gfs.mega.co.nz/dl/test_download_token",
            }
        ]

        with patch("downloader.resolvers.mega.requests.post", return_value=mock_resp):
            res = resolver.resolve(url)
            self.assertEqual(res["filename"], "Tokyo_Bus_Guide.xdelta")
            self.assertEqual(res["file_size"], 16408976)
            self.assertEqual(
                res["url"], "https://gfs.mega.co.nz/dl/test_download_token"
            )
            self.assertEqual(res["source_service"], "MEGA")
            self.assertTrue(callable(res.get("task_factory")))

    def test_resolve_error_code(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.mega import MegaResolver

        resolver = MegaResolver()
        url = (
            "https://mega.nz/file/KV0U3RbY#LzC0KbY97I3lzPVmH7cnPbm9UWDBX8c3qzLOHx2m_XM"
        )

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [-9]  # ENOENT: 삭제되거나 없음

        with patch("downloader.resolvers.mega.requests.post", return_value=mock_resp):
            with self.assertRaises(ValueError) as cm:
                resolver.resolve(url)
            self.assertIn("ENOENT", str(cm.exception))

    def test_can_handle_folder(self):
        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.mega import MegaResolver

        resolver = MegaResolver()
        folder_url = "https://mega.nz/folder/0Y8VjaTQ#bmjeUfx1mawqrLXQ4PLMfA"
        self.assertTrue(resolver.can_handle(folder_url))
        self.assertTrue(
            resolver.can_handle(
                "https://mega.nz/#F!0Y8VjaTQ!bmjeUfx1mawqrLXQ4PLMfA"
            )
        )
        self.assertTrue(
            resolver.can_handle(
                "https://mega.nz/folder/0Y8VjaTQ#bmjeUfx1mawqrLXQ4PLMfA/file/8Q9XSJII"
            )
        )
        disp = default_dispatcher.get_resolver(folder_url)
        self.assertIsInstance(disp, MegaResolver)

    def test_resolve_folder(self):
        import base64
        import struct
        from unittest.mock import MagicMock, patch
        from Cryptodome.Cipher import AES
        from transferit._crypto import a32_to_bytes, b64_to_a32, b64url_encode, encrypt_attr
        from downloader.resolvers.mega import MegaResolver

        resolver = MegaResolver()
        url = "https://mega.nz/folder/0Y8VjaTQ#bmjeUfx1mawqrLXQ4PLMfA"
        folder_key = "bmjeUfx1mawqrLXQ4PLMfA"
        master_key = a32_to_bytes(b64_to_a32(folder_key))
        cipher = AES.new(master_key, AES.MODE_ECB)

        # 1. Folder node
        f_key_a32 = [1, 2, 3, 4]
        enc_f_key = cipher.encrypt(struct.pack(">4I", *f_key_a32))
        enc_f_k_str = f"root:{b64url_encode(enc_f_key)}"
        enc_f_attr = b64url_encode(encrypt_attr({"n": "Sonic2_Folder"}, f_key_a32))

        # 2. File 1 node
        file1_key_a32 = [10, 20, 30, 40, 50, 60, 70, 80]
        enc_f1_key = cipher.encrypt(struct.pack(">8I", *file1_key_a32))
        enc_f1_k_str = f"root:{b64url_encode(enc_f1_key)}"
        enc_f1_attr = b64url_encode(encrypt_attr({"n": "Sonic2_Patch1.zip"}, file1_key_a32))

        # 3. File 2 node
        file2_key_a32 = [11, 21, 31, 41, 51, 61, 71, 81]
        enc_f2_key = cipher.encrypt(struct.pack(">8I", *file2_key_a32))
        enc_f2_k_str = f"root:{b64url_encode(enc_f2_key)}"
        enc_f2_attr = b64url_encode(encrypt_attr({"n": "Sonic2_Patch2.zip"}, file2_key_a32))

        folder_resp = MagicMock()
        folder_resp.status_code = 200
        folder_resp.json.return_value = [{
            "f": [
                {"h": "root", "p": "outer", "t": 1, "k": enc_f_k_str, "a": enc_f_attr},
                {"h": "file1", "p": "root", "t": 0, "k": enc_f1_k_str, "a": enc_f1_attr, "s": 2048},
                {"h": "file2", "p": "root", "t": 0, "k": enc_f2_k_str, "a": enc_f2_attr, "s": 4096},
            ]
        }]

        dl_resp = MagicMock()
        dl_resp.status_code = 200
        dl_resp.json.return_value = [{"g": "https://gfs.mega.co.nz/dl/file1_token", "s": 2048}]

        def mock_post(req_url, **kwargs):
            if "a=f" in req_url or (kwargs.get("json") and kwargs["json"][0].get("a") == "f"):
                return folder_resp
            return dl_resp

        with patch("downloader.resolvers.mega.requests.post", side_effect=mock_post):
            res = resolver.resolve(url)
            self.assertEqual(res["filename"], "Sonic2_Patch1.zip")
            self.assertEqual(res["size"], 2048)
            self.assertEqual(res["subfolder"], "Sonic2_Folder")
            self.assertEqual(res["url"], "https://gfs.mega.co.nz/dl/file1_token")
            self.assertIn("extra_jobs", res)
            self.assertEqual(len(res["extra_jobs"]), 1)
            extra = res["extra_jobs"][0]
            self.assertEqual(extra["filename"], "Sonic2_Patch2.zip")
            self.assertEqual(extra["size"], 4096)
            self.assertEqual(extra["options"]["mega_file_id"], "file2")
            self.assertEqual(extra["options"]["mega_folder_id"], "0Y8VjaTQ")
            self.assertEqual(extra["options"]["subfolder"], "Sonic2_Folder")

    def test_resolve_with_options_fast_path(self):
        from unittest.mock import MagicMock, patch
        from downloader.resolvers.mega import MegaResolver

        resolver = MegaResolver()
        url = "https://mega.nz/folder/0Y8VjaTQ#bmjeUfx1mawqrLXQ4PLMfA/file/file2"
        options = {
            "mega_file_id": "file2",
            "mega_key_a32": [1, 2, 3, 4, 5, 6, 7, 8],
            "mega_file_size": 4096,
            "mega_folder_id": "0Y8VjaTQ",
            "filename": "Sonic2_Patch2.zip",
            "subfolder": "Sonic2_Folder",
        }

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [{"g": "https://gfs.mega.co.nz/dl/file2_token", "s": 4096}]

        with patch("downloader.resolvers.mega.requests.post", return_value=mock_resp) as mock_post:
            res = resolver.resolve(url, options=options)
            self.assertEqual(res["filename"], "Sonic2_Patch2.zip")
            self.assertEqual(res["size"], 4096)
            self.assertEqual(res["url"], "https://gfs.mega.co.nz/dl/file2_token")
            self.assertEqual(res["subfolder"], "Sonic2_Folder")
            # Should only make 1 post call directly for download URL (not querying folder list)
            mock_post.assert_called_once()


class NaverMyBoxResolverTests(unittest.TestCase):
    def test_can_handle(self):
        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.naver_mybox import NaverMyBoxResolver

        resolver = NaverMyBoxResolver()
        self.assertTrue(
            resolver.can_handle(
                "https://mybox.naver.com/share/list?shareKey=_djQmZqy77-Jis-J1RabCXeAg7aU1TlgCf9F2q3RXRV9X7R-ZtBDHsMvLT0uu9kD1sWcmkHydfdoWuZxx3xaVgU%3D"
            )
        )
        self.assertTrue(
            resolver.can_handle("https://mybox.naver.com/share/file?fileKey=abc12345")
        )
        self.assertFalse(resolver.can_handle("https://cafe.naver.com/sample/123"))
        self.assertFalse(
            resolver.can_handle("https://example.com/share/list?shareKey=123")
        )
        self.assertFalse(resolver.can_handle(""))

        # Dispatcher integration
        disp = default_dispatcher.get_resolver(
            "https://mybox.naver.com/share/list?shareKey=_djQmZqy77-Jis-J1RabCXeAg7aU1TlgCf9F2q3RXRV9X7R-ZtBDHsMvLT0uu9kD1sWcmkHydfdoWuZxx3xaVgU%3D"
        )
        self.assertIsInstance(disp, NaverMyBoxResolver)

    def test_resolve_success(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.naver_mybox import NaverMyBoxResolver

        resolver = NaverMyBoxResolver()
        url = "https://mybox.naver.com/share/list?shareKey=testShareKey123"

        mock_prop_resp = MagicMock()
        mock_prop_resp.ok = True
        mock_prop_resp.json.return_value = {
            "code": "0",
            "result": {
                "resourceKey": "sampleResKeyXYZ",
                "resourceName": "SamplePatch.zip",
                "hasPassword": False,
            },
        }

        mock_file_prop_resp = MagicMock()
        mock_file_prop_resp.ok = True
        mock_file_prop_resp.json.return_value = {
            "code": "0",
            "result": {
                "fileName": "SamplePatch.zip",
                "resourceSize": 144660763,
                "resourceKey": "sampleResKeyXYZ",
            },
        }

        fake_session = MagicMock()
        fake_session.get.side_effect = [mock_prop_resp, mock_file_prop_resp]

        with patch(
            "downloader.resolvers.naver_mybox.requests.Session",
            return_value=fake_session,
        ):
            res = resolver.resolve(url)
            self.assertEqual(res["filename"], "SamplePatch.zip")
            self.assertEqual(res["file_size"], 144660763)
            self.assertEqual(res["source_service"], "Naver MYBOX")
            self.assertIn("fs.mybox.naver.com", res["url"])
            self.assertIn("sampleResKeyXYZ", res["url"])
            self.assertEqual(res["referer"], "https://mybox.naver.com/")

    def test_resolve_no_resource_key_error(self):
        from unittest.mock import MagicMock, patch

        from downloader.resolvers.naver_mybox import NaverMyBoxResolver

        resolver = NaverMyBoxResolver()
        url = "https://mybox.naver.com/share/list?shareKey=expiredKey"

        mock_resp = MagicMock()
        mock_resp.ok = True
        mock_resp.json.return_value = {"code": "2001", "message": "Expired"}

        fake_session = MagicMock()
        fake_session.get.return_value = mock_resp

        with patch(
            "downloader.resolvers.naver_mybox.requests.Session",
            return_value=fake_session,
        ):
            with self.assertRaises(ValueError) as cm:
                resolver.resolve(url)
            self.assertIn("리소스 키", str(cm.exception))


class ServerStorageEndpointTests(unittest.TestCase):
    """서버 다운로드 폴더 저장용량 및 디스크 정보 API 단위 테스트."""

    def test_get_storage_info_structure(self):
        import os
        import tempfile
        from app import get_storage_info

        with tempfile.TemporaryDirectory() as tmpdir:
            # 테스트 파일 2개 생성 (100바이트, 200바이트)
            f1 = os.path.join(tmpdir, "test1.bin")
            f2 = os.path.join(tmpdir, "test2.bin")
            with open(f1, "wb") as f:
                f.write(b"A" * 100)
            with open(f2, "wb") as f:
                f.write(b"B" * 200)

            info = get_storage_info(tmpdir, force_refresh=True)
            self.assertEqual(info["download_dir"], os.path.abspath(tmpdir))
            self.assertGreater(info["disk_total"], 0)
            self.assertGreater(info["disk_free"], 0)
            self.assertGreaterEqual(info["disk_percent"], 0.0)
            self.assertEqual(info["folder_size"], 300)
            self.assertEqual(info["file_count"], 2)

    def test_server_storage_api_endpoint(self):
        from app import app
        from config import get_or_create_api_token

        token = get_or_create_api_token()
        with app.test_client() as client:
            resp = client.get("/api/server/storage", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertIn("disk_total", data)
            self.assertIn("disk_free", data)
            self.assertIn("disk_percent", data)
            self.assertIn("folder_size", data)
            self.assertIn("file_count", data)

            info_resp = client.get("/api/info", headers={"Authorization": f"Bearer {token}"})
            self.assertEqual(info_resp.status_code, 200)
            info_data = info_resp.get_json()
            self.assertIn("storage", info_data)
            self.assertEqual(info_data["storage"]["download_dir"], data["download_dir"])


class HtmlAttachmentAndKonePageTests(unittest.TestCase):
    """동적 다운로드 엔드포인트의 .html 첨부파일 허용 및 Kone.gg 직접 링크 해석 테스트."""

    def test_explicit_html_attachment_download_succeeds(self):
        html_bytes = b"<!doctype html><html lang='ko'><head><title>Skill Guide</title></head><body>OK</body></html>"
        resp = Mock(
            status_code=200,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": 'attachment; filename="guide.html"',
                "Content-Length": str(len(html_bytes)),
            },
        )
        resp.iter_content.return_value = [html_bytes]
        resp.close = Mock()

        with tempfile.TemporaryDirectory() as folder:
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = resp
                result = DownloadTask(
                    "https://65.gigafile.nu/download.php?file=1234",
                    folder,
                    "guide.html",
                ).run()
            self.assertEqual(result["status"], "completed")
            self.assertEqual((Path(folder) / "guide.html").read_bytes(), html_bytes)

    def test_html_filename_with_text_html_without_attachment_still_fails(self):
        resp = Mock(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8", "Content-Length": "50"},
        )
        resp.iter_content.return_value = [b"<html><body>File expired</body></html>"]
        resp.close = Mock()

        with tempfile.TemporaryDirectory() as folder:
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = resp
                result = DownloadTask(
                    "https://65.gigafile.nu/download.php?file=1234",
                    folder,
                    "guide.html",
                ).run()
            self.assertEqual(result["status"], "failed")
            self.assertIn("HTML", result["error"])

    def test_html_attachment_with_cloudflare_challenge_still_fails(self):
        cf_bytes = b"<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>challenges.cloudflare.com</body></html>"
        resp = Mock(
            status_code=200,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": 'attachment; filename="guide.html"',
                "Content-Length": str(len(cf_bytes)),
            },
        )
        resp.iter_content.return_value = [cf_bytes]
        resp.close = Mock()

        with tempfile.TemporaryDirectory() as folder:
            with patch("downloader.engine.requests.Session") as factory:
                factory.return_value.get.return_value = resp
                result = DownloadTask(
                    "https://65.gigafile.nu/download.php?file=1234",
                    folder,
                    "guide.html",
                ).run()
            self.assertEqual(result["status"], "failed")
            self.assertIn("Cloudflare", result["error"])

    def test_webpage_resolver_kone_chrome_ua_fallback(self):
        from downloader.resolvers.webpage import WebPageResolver

        empty_bot_resp = Mock(
            status_code=200,
            ok=True,
            url="https://kone.gg/s/retrogame/post123",
            text="<html><body><div id='app'></div></body></html>",
            content=b"<html><body><div id='app'></div></body></html>",
            encoding="utf-8",
            headers={"Content-Type": "text/html; charset=utf-8"},
        )
        rich_chrome_html = (
            '<html><head><title>Sample Post - retrogame | 코네</title></head>'
            '<body><div id="post-article"><p>https://gofile.io/d/AbCdEf</p></div></body></html>'
        )
        chrome_resp = Mock(
            status_code=200,
            ok=True,
            url="https://kone.gg/s/retrogame/post123",
            text=rich_chrome_html,
            content=rich_chrome_html.encode("utf-8"),
            encoding="utf-8",
            headers={"Content-Type": "text/html; charset=utf-8"},
        )
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.get.side_effect = [empty_bot_resp, chrome_resp]

        resolver = WebPageResolver()
        with patch("downloader.resolvers.webpage.requests.Session", return_value=fake_session):
            html_text, final_url = resolver._fetch_html("https://kone.gg/s/retrogame/post123")
        self.assertEqual(final_url, "https://kone.gg/s/retrogame/post123")
        self.assertIn("gofile.io/d/AbCdEf", html_text)
        title, cands = resolver.extract_candidates_from_html(html_text, final_url)
        self.assertEqual(title, "Sample Post")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["url"], "https://gofile.io/d/AbCdEf")


class GigaFileBundleResolverTests(unittest.TestCase):
    """GigaFile 다중 파일 묶음(matomete) 및 자식 파일 재해석 검증."""

    @staticmethod
    def _make_fake_session():
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = False
        fake_session.headers = {}
        fake_session.cookies.get_dict.return_value = {"gfsid": "sess_token"}
        return fake_session

    def test_resolve_matomete_bundle_extracts_all_files(self):
        from downloader.resolvers.gigafile import GigaFileResolver

        bundle_html = """
        <html><body>
        <script>
        var server = "65.gigafile.nu";
        var dl_ajax_server = "65x.gigafile.nu";
        var files = [{"file": "0219-aaa", "size": 100, "bypasses": []}, {"file": "0219-bbb", "size": 200, "bypasses": []}];
        </script>
        <div id="contents_matomete">
            <div id="matomete_zip"><span id="matomete_zip_filename">bundle_pack.zip</span></div>
            <div class="matomete_file">
                <div class="matomete_file_info"><span>1</span><span class="matomete_file_name">A***.zip</span></div>
                <button class="download_panel_btn_dl" onclick="download(0, '0219-aaa', false)">DL</button>
            </div>
            <div class="matomete_file">
                <div class="matomete_file_info"><span>2</span><span class="matomete_file_name">B***.zip</span></div>
                <button class="download_panel_btn_dl" onclick="download(1, '0219-bbb', false)">DL</button>
            </div>
        </div>
        </body></html>
        """
        page_resp = Mock(
            status_code=200,
            ok=True,
            url="https://65.gigafile.nu/0219-bundle",
            text=bundle_html,
        )
        name_resp_1 = Mock(status_code=200, ok=True)
        name_resp_1.json.return_value = {"status": 0, "filename": "A.zip"}
        name_resp_2 = Mock(status_code=200, ok=True)
        name_resp_2.json.return_value = {"status": 0, "filename": "B.zip"}

        fake_session = self._make_fake_session()
        fake_session.get.side_effect = [page_resp, name_resp_1, name_resp_2]

        with patch(
            "downloader.resolvers.gigafile.requests.Session", return_value=fake_session
        ):
            resolved = GigaFileResolver().resolve("https://65.gigafile.nu/0219-bundle")

        self.assertEqual(resolved["source_service"], "GigaFile")
        self.assertEqual(
            resolved["url"], "https://65.gigafile.nu/download.php?file=0219-aaa"
        )
        self.assertEqual(resolved["filename"], "A.zip")
        self.assertEqual(resolved["size"], 100)
        self.assertEqual(resolved["subfolder"], "bundle_pack")
        self.assertIn("prog_key=", resolved["cookies"])
        self.assertEqual(resolved["headers"]["Referer"], "https://65.gigafile.nu/0219-bundle")
        self.assertEqual(len(resolved["files"]), 2)
        self.assertEqual(
            resolved["files"][0]["url"],
            "https://65.gigafile.nu/download.php?file=0219-aaa",
        )
        self.assertEqual(resolved["files"][0]["name"], "A.zip")
        self.assertEqual(
            resolved["files"][1]["url"],
            "https://65.gigafile.nu/download.php?file=0219-bbb",
        )
        self.assertEqual(resolved["files"][1]["name"], "B.zip")
        self.assertEqual(resolved["files"][1]["size"], 200)

    def test_re_resolve_child_download_php_url_without_recursive_files(self):
        from downloader.resolvers.gigafile import GigaFileResolver

        bundle_html = """
        <script>
        var server = "65.gigafile.nu";
        var dl_ajax_server = "65x.gigafile.nu";
        var files = [{"file": "0219-aaa", "size": 100}, {"file": "0219-bbb", "size": 200}];
        </script>
        <div id="contents_matomete">
            <div class="matomete_file"><button class="download_panel_btn_dl" onclick="download(0, '0219-aaa', false)">DL</button></div>
            <div class="matomete_file"><button class="download_panel_btn_dl" onclick="download(1, '0219-bbb', false)">DL</button></div>
        </div>
        """
        page_resp = Mock(
            status_code=200,
            ok=True,
            url="https://65.gigafile.nu/0219-bundle",
            text=bundle_html,
        )
        name_api_fail = Mock(status_code=500, ok=False)

        fake_session = self._make_fake_session()
        fake_session.get.side_effect = [page_resp, name_api_fail]

        with patch(
            "downloader.resolvers.gigafile.requests.Session", return_value=fake_session
        ):
            resolved = GigaFileResolver().resolve(
                "https://65.gigafile.nu/download.php?file=0219-bbb",
                options={
                    "referer": "https://65.gigafile.nu/0219-bundle",
                    "filename": "B.zip",
                },
            )

        self.assertEqual(
            fake_session.get.call_args_list[0].args[0],
            "https://65.gigafile.nu/0219-bundle",
        )
        self.assertEqual(
            resolved["url"], "https://65.gigafile.nu/download.php?file=0219-bbb"
        )
        self.assertEqual(resolved["filename"], "B.zip")
        self.assertEqual(resolved["size"], 200)
        self.assertNotIn("files", resolved)

    def test_resolve_password_protected_matomete_bundle(self):
        from downloader.resolvers.gigafile import GigaFileResolver

        bundle_html = """
        <script>
        var server = "65.gigafile.nu";
        var dl_ajax_server = "65x.gigafile.nu";
        var files = [{"file": "0219-aaa", "size": 100}, {"file": "0219-bbb", "size": 200}];
        </script>
        <div id="contents_matomete">
            <div class="matomete_file">
                <input type="text" class="matomete_dlkey">
                <button class="download_panel_btn_dl" onclick="download(0, '0219-aaa', true)">DL</button>
            </div>
            <div class="matomete_file">
                <input type="text" class="matomete_dlkey">
                <button class="download_panel_btn_dl" onclick="download(1, '0219-bbb', true)">DL</button>
            </div>
        </div>
        """
        page_resp = Mock(
            status_code=200,
            ok=True,
            url="https://65.gigafile.nu/0219-bundle",
            text=bundle_html,
        )
        check_wrong = Mock(status_code=200, ok=True)
        check_wrong.json.return_value = {"status": 1}
        check_ok_1 = Mock(status_code=200, ok=True)
        check_ok_1.json.return_value = {"status": 0}
        name_resp_1 = Mock(status_code=200, ok=True)
        name_resp_1.json.return_value = {"status": 0, "filename": "A.zip"}
        check_ok_2 = Mock(status_code=200, ok=True)
        check_ok_2.json.return_value = {"status": 0}
        name_resp_2 = Mock(status_code=200, ok=True)
        name_resp_2.json.return_value = {"status": 0, "filename": "B.zip"}

        fake_session = self._make_fake_session()
        fake_session.get.side_effect = [
            page_resp,
            check_wrong,
            check_ok_1,
            name_resp_1,
            check_ok_2,
            name_resp_2,
        ]

        with patch(
            "downloader.resolvers.gigafile.requests.Session", return_value=fake_session
        ):
            resolved = GigaFileResolver().resolve(
                "https://65.gigafile.nu/0219-bundle",
                options={"candidate_passwords": "wrong, 1234"},
            )

        self.assertIn("dlkey=1234", resolved["url"])
        self.assertEqual(len(resolved["files"]), 2)
        self.assertIn("dlkey=1234", resolved["files"][0]["url"])
        self.assertIn("dlkey=1234", resolved["files"][1]["url"])

    def test_resolve_matomete_zip_fallback(self):
        from downloader.resolvers.gigafile import GigaFileResolver

        zip_only_html = """
        <script>
        var server = "65.gigafile.nu";
        var dl_ajax_server = "65x.gigafile.nu";
        </script>
        <div id="contents_matomete">
            <div id="matomete_zip">
                <span id="matomete_zip_filename">archive_bundle</span>
                <input type="password" id="matomete_zip_dlkey">
                <button onclick="download_zip('0219-bundle', true)">ZIP DL</button>
            </div>
        </div>
        """
        page_resp = Mock(
            status_code=200,
            ok=True,
            url="https://65.gigafile.nu/0219-bundle",
            text=zip_only_html,
        )
        check_ok = Mock(status_code=200, ok=True)
        check_ok.json.return_value = {"status": 0}

        fake_session = self._make_fake_session()
        fake_session.get.side_effect = [page_resp, check_ok]

        with patch(
            "downloader.resolvers.gigafile.requests.Session", return_value=fake_session
        ):
            resolved = GigaFileResolver().resolve(
                "https://65.gigafile.nu/0219-bundle",
                options={"password": "4321"},
            )

        self.assertEqual(
            resolved["url"],
            "https://65.gigafile.nu/dl_zip.php?file=0219-bundle&dlkey=4321",
        )
        self.assertEqual(resolved["filename"], "archive_bundle.zip")
        self.assertEqual(check_ok_call := fake_session.get.call_args_list[1].kwargs["params"], {"file": "0219-bundle", "dlkey": "4321", "is_zip": 1})

    def test_extension_update_prefers_browser_dir_and_returns_files_map(self):
        import base64
        import io
        import os
        import tempfile
        import zipfile

        import app as app_module
        import config

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stale_dir = root / "stale_ext"
            browser_dir = root / "browser_ext"
            stale_dir.mkdir(parents=True, exist_ok=True)
            browser_dir.mkdir(parents=True, exist_ok=True)
            (stale_dir / "manifest.json").write_text(
                json.dumps({"name": "원격 다운로더 (Remote Downloader)", "version": "0.1.62"}),
                encoding="utf-8",
            )
            (browser_dir / "manifest.json").write_text(
                json.dumps({"name": "원격 다운로더 (Remote Downloader)", "version": "0.1.62"}),
                encoding="utf-8",
            )

            fake_localappdata = root / "localappdata"
            pref_dir = fake_localappdata / "Google" / "Chrome" / "User Data" / "Default"
            pref_dir.mkdir(parents=True, exist_ok=True)
            (pref_dir / "Preferences").write_text(
                json.dumps(
                    {
                        "extensions": {
                            "settings": {
                                "testid123456": {
                                    "path": str(browser_dir),
                                }
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "manifest.json",
                    json.dumps(
                        {
                            "manifest_version": 3,
                            "name": "원격 다운로더 (Remote Downloader)",
                            "version": "0.1.64",
                        }
                    ),
                )
                zf.writestr("icons/icon16.png", b"\x89PNG\r\n\x1a\n")
            zip_bytes = zip_buf.getvalue()

            files_map = app_module._extract_extension_files_map(zip_bytes)
            self.assertEqual(
                json.loads(base64.b64decode(files_map["manifest.json"]).decode("utf-8"))["version"],
                "0.1.64",
            )
            self.assertIn("icons/icon16.png", files_map)

            bad_zip = io.BytesIO()
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.js", b"alert(1)")
            with self.assertRaises(ValueError):
                app_module._extract_extension_files_map(bad_zip.getvalue())

            mock_settings = dict(
                config.DEFAULT_SETTINGS,
                auth_enabled=False,
                extension_dir=str(stale_dir),
            )
            mock_rel_resp = Mock(status_code=200)
            mock_rel_resp.json.return_value = {
                "tag_name": "v0.1.64",
                "assets": [
                    {
                        "name": "RemoteDownloader-Extension.zip",
                        "browser_download_url": "https://github.com/x220volt/RmtDownloader/releases/download/v0.1.64/RemoteDownloader-Extension.zip",
                    }
                ],
            }
            mock_zip_resp = Mock(status_code=200, content=zip_bytes)

            with patch.dict(os.environ, {"LOCALAPPDATA": str(fake_localappdata)}), patch.object(
                app_module, "load_settings", return_value=mock_settings
            ), patch.object(app_module, "save_settings"), patch.object(
                app_module,
                "_get_standard_extension_candidates",
                return_value=[stale_dir],
            ), patch("requests.get", side_effect=[mock_rel_resp, mock_zip_resp]):
                resolved_dir = app_module._get_extension_dir(ext_id="testid123456")
                self.assertEqual(resolved_dir, browser_dir.resolve())

                client = app_module.app.test_client()
                resp = client.post(
                    "/api/extension/update",
                    json={"extension_id": "testid123456"},
                )

            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["status"], "ok")
            self.assertEqual(body["version"], "v0.1.64")
            self.assertIn("manifest.json", body["files"])
            self.assertIn(str(browser_dir.resolve()), body["updated_dirs"])
            self.assertIn(str(stale_dir.resolve()), body["updated_dirs"])
            self.assertEqual(
                json.loads((browser_dir / "manifest.json").read_text(encoding="utf-8"))["version"],
                "0.1.64",
            )
            self.assertEqual(
                json.loads((stale_dir / "manifest.json").read_text(encoding="utf-8"))["version"],
                "0.1.64",
            )

    def test_nfd_hangul_and_utf8_mojibake_filename_recovery(self):
        import unicodedata

        from downloader.engine import (
            extract_filename_from_headers,
            fix_mojibake,
            sanitize_filename,
        )
        from downloader.resolvers.gdrive import GoogleDriveResolver

        expected = "과학닌자대갓챠맨_한글패치_v0.10.zip"
        nfd_name = unicodedata.normalize("NFD", expected)
        nfd_latin1_mojibake = nfd_name.encode("utf-8").decode("latin1")

        # 1. macOS NFD 한글(UTF-8 선행 바이트 0xE1 'á')이 latin-1로 깨진 경우 NFC로 복원
        self.assertEqual(fix_mojibake(nfd_latin1_mojibake), expected)
        self.assertEqual(sanitize_filename(nfd_latin1_mojibake), expected)

        # 2. 이미 \x85(NEL) 바이트가 공백으로 치환된 깨진 NFD 문자열도 복원
        mangled_nel = nfd_latin1_mojibake.replace("\x85", " ")
        self.assertEqual(fix_mojibake(mangled_nel), expected)
        self.assertEqual(sanitize_filename(mangled_nel), expected)

        # 3. 정상 UTF-8 NFD 문자열도 Windows 호환 NFC로 정규화
        self.assertEqual(sanitize_filename(nfd_name), expected)

        # 4. 일본어/한자 및 악센트 라틴 문자 UTF-8 모지바케 복원
        cjk = "東方紅魔郷_日本語.zip"
        self.assertEqual(fix_mojibake(cjk.encode("utf-8").decode("latin1")), cjk)
        accented = "Pokémon_Café.zip"
        self.assertEqual(
            fix_mojibake(accented.encode("utf-8").decode("latin1")), accented
        )

        # 5. 정상 유럽어 Latin-1 파일명은 오탐 없이 보존
        for valid_latin in (
            "Pokémon.zip",
            "Crème_Brûlée.zip",
            "Señor_Über.zip",
            "está ¿bien?.zip",
        ):
            self.assertEqual(fix_mojibake(valid_latin), valid_latin)

        # 6. Content-Disposition 헤더 파싱 (raw NFD UTF-8 bytes, 비따옴표, filename*= 우선)
        cd_raw = f'attachment; filename="{nfd_latin1_mojibake}"'
        self.assertEqual(
            extract_filename_from_headers({"Content-Disposition": cd_raw}, None),
            expected,
        )
        cd_unquoted = f"attachment; filename={nfd_latin1_mojibake}"
        self.assertEqual(
            extract_filename_from_headers({"Content-Disposition": cd_unquoted}, None),
            expected,
        )
        cd_both = (
            'attachment; filename="fallback.zip"; '
            "filename*=UTF-8''%EA%B3%BC%ED%95%99%EB%8B%8C%EC%9E%90.zip"
        )
        self.assertEqual(
            extract_filename_from_headers({"Content-Disposition": cd_both}, None),
            "과학닌자.zip",
        )

        # 7. GoogleDriveResolver가 raw NFD Content-Disposition을 정상 NFC 파일명으로 해석
        view_resp = Mock(
            status_code=200,
            text=f'<html><head><meta property="og:title" content="{nfd_name}"></head></html>',
        )
        dl_resp = MagicMock()
        dl_resp.__enter__.return_value = dl_resp
        dl_resp.__exit__.return_value = None
        dl_resp.status_code = 200
        dl_resp.url = "https://drive.usercontent.google.com/download?id=abc123&export=download"
        dl_resp.headers = {
            "Content-Type": "application/zip",
            "Content-Disposition": cd_raw,
            "Content-Length": "180651",
        }

        mock_session = MagicMock()
        mock_session.__enter__.return_value = mock_session
        mock_session.__exit__.return_value = None
        mock_session.headers = {}
        mock_session.cookies.get_dict.return_value = {}
        mock_session.get.side_effect = [view_resp, dl_resp]

        with patch("downloader.resolvers.gdrive.requests.Session", return_value=mock_session):
            resolved = GoogleDriveResolver().resolve(
                "https://drive.google.com/file/d/abc123/view"
            )
            self.assertEqual(resolved["filename"], expected)
            self.assertEqual(resolved["filename"], unicodedata.normalize("NFC", resolved["filename"]))

    def test_page_capture_skips_direct_download_and_uses_source_url(self):
        import tempfile
        from contextlib import contextmanager

        from downloader.browser_solver import (
            capture_full_page_screenshot,
            is_direct_download_url,
        )
        from downloader.manager import DownloadJob, DownloadManager

        direct_gh_asset = (
            "https://github.com/PlayerHJ/release-channel/releases/download/v1.8.0/app.nsp"
        )
        gh_tag_page = "https://github.com/PlayerHJ/release-channel/releases/tag/v1.8.0"
        kone_post = "https://kone.gg/s/retrogame/aa5FUI28jANZ5WDzaXoQib"

        self.assertTrue(is_direct_download_url(direct_gh_asset))
        self.assertTrue(is_direct_download_url("https://example.com/files/game.zip"))
        self.assertFalse(is_direct_download_url(gh_tag_page))
        self.assertFalse(is_direct_download_url(kone_post))

        with tempfile.TemporaryDirectory() as tmp_dir:
            # 1. 직접 파일 다운로드 URL은 브라우저를 띄우지 않고 즉시 캡처 생략
            with patch("downloader.browser_solver.stealth_browser_session") as mock_ctx:
                res = capture_full_page_screenshot(
                    direct_gh_asset, tmp_dir, title_hint="release-channel v1.8.0"
                )
                self.assertIsNone(res)
                mock_ctx.assert_not_called()

            # 2. 정상 웹페이지 캡처 시 다운로드 차단 CDP 및 retry=0 적용 검증
            fake_page = MagicMock()
            fake_page.title = "Release v1.8.0"
            fake_page.url = gh_tag_page
            fake_page.ele.return_value = None

            def fake_shot(path=None, name=None, full_page=False):
                out_f = Path(str(path or "")) / str(name or "")
                out_f.write_bytes(b"\x89PNG\r\n\x1a\nmock")
                return str(out_f)

            fake_page.get_screenshot.side_effect = fake_shot

            @contextmanager
            def fake_browser_ctx(*args, **kwargs):
                yield fake_page

            with (
                patch(
                    "downloader.browser_solver.stealth_browser_session",
                    side_effect=fake_browser_ctx,
                ),
                patch("downloader.browser_solver.time.sleep"),
            ):
                saved = capture_full_page_screenshot(
                    gh_tag_page, tmp_dir, title_hint="release-channel v1.8.0"
                )
                self.assertIsNotNone(saved)
                fake_page.run_cdp.assert_any_call(
                    "Browser.setDownloadBehavior", behavior="deny"
                )
                fake_page.get.assert_called_once_with(gh_tag_page, retry=0)

            # 3. DownloadManager._apply_subfolder_and_capture 대상 URL 우선순위 검증
            dm = DownloadManager(
                settings_getter=lambda: dict(
                    config.DEFAULT_SETTINGS,
                    download_dir=tmp_dir,
                    capture_source_page=True,
                ),
                jobs_file=Path(tmp_dir) / "jobs.json",
            )
            try:
                captured_calls: list[tuple[object, ...]] = []

                def fake_thread(target=None, args=(), **kwargs):
                    captured_calls.append(args)
                    m = MagicMock()
                    return m

                with patch("downloader.manager.threading.Thread", side_effect=fake_thread):
                    # Case A: Kone 게시글(source_url)에서 유입된 GitHub 직링크 -> Kone 게시글 캡처
                    job_kone = DownloadJob(
                        direct_gh_asset,
                        tmp_dir,
                        options={"capture_page": True, "source_url": kone_post},
                    )
                    job_kone.source_url = kone_post
                    job_kone.source_title = "TeraBox NV 1.8.0"
                    dm._apply_subfolder_and_capture(
                        job_kone,
                        {
                            "url": direct_gh_asset,
                            "filename": "app.nsp",
                            "headers": {"Referer": gh_tag_page},
                            "source_service": "GitHub",
                        },
                        dict(config.DEFAULT_SETTINGS, capture_source_page=True),
                    )
                    self.assertEqual(len(captured_calls), 1)
                    self.assertEqual(captured_calls[0][0], kone_post)

                    # Case B: source_url 없이 GitHub 직링크 직접 추가 -> Referer(릴리즈 태그 페이지) 캡처
                    captured_calls.clear()
                    job_direct_gh = DownloadJob(
                        direct_gh_asset,
                        tmp_dir,
                        options={"capture_page": True},
                    )
                    dm._apply_subfolder_and_capture(
                        job_direct_gh,
                        {
                            "url": direct_gh_asset,
                            "filename": "app.nsp",
                            "headers": {"Referer": gh_tag_page},
                            "source_service": "GitHub",
                        },
                        dict(config.DEFAULT_SETTINGS, capture_source_page=True),
                    )
                    self.assertEqual(len(captured_calls), 1)
                    self.assertEqual(captured_calls[0][0], gh_tag_page)

                    # Case C: source_url도 Referer도 없는 순수 바이너리 직링크 -> 캡처 스레드 생성 안 함
                    captured_calls.clear()
                    job_raw = DownloadJob(
                        "https://example.com/files/game.nsp",
                        tmp_dir,
                        options={"capture_page": True},
                    )
                    dm._apply_subfolder_and_capture(
                        job_raw,
                        {
                            "url": "https://example.com/files/game.nsp",
                            "filename": "game.nsp",
                            "headers": {},
                            "source_service": "Direct Link",
                        },
                        dict(config.DEFAULT_SETTINGS, capture_source_page=True),
                    )
                    self.assertEqual(len(captured_calls), 0)
            finally:
                dm.stop()

    def test_multi_file_download_group_id_and_batch_grouping(self):
        import tempfile

        from downloader.manager import DownloadJob, DownloadManager

        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(DownloadManager, "_start_workers"):
                dm = DownloadManager(
                    settings_getter=lambda: dict(
                        config.DEFAULT_SETTINGS,
                        download_dir=tmp_dir,
                        max_concurrent_downloads=1,
                    ),
                    jobs_file=Path(tmp_dir) / "jobs.json",
                )
            try:
                # 1. to_dict()에 group_id가 포함되는지 검증
                j1 = DownloadJob(
                    "https://example.com/a.zip",
                    tmp_dir,
                    options={"group_id": "grp-123"},
                )
                self.assertEqual(j1.to_dict()["group_id"], "grp-123")

                j_single = DownloadJob("https://example.com/solo.zip", tmp_dir)
                self.assertEqual(j_single.to_dict()["group_id"], j_single.id)

                # 2. 같은 source_url을 가진 배치 추가 항목들이 동일한 group_id를 공유하는지 검증
                post_url = "https://blog.naver.com/catdog77777/224479656272"
                added = dm.add_urls(
                    [
                        {
                            "url": "https://download.blog.naver.com/open/1/game.zip",
                            "filename": "game.zip",
                            "options": {"source_url": post_url, "source_title": "[PSP] 하야리가미"},
                        },
                        {
                            "url": "https://download.blog.naver.com/open/2/game.z01",
                            "filename": "game.z01",
                            "options": {"source_url": post_url, "source_title": "[PSP] 하야리가미"},
                        },
                        {
                            "url": "https://example.com/unrelated.zip",
                            "filename": "unrelated.zip",
                            "options": {},
                        },
                    ]
                )
                self.assertEqual(len(added), 3)
                g0 = added[0].to_dict()["group_id"]
                g1 = added[1].to_dict()["group_id"]
                g2 = added[2].to_dict()["group_id"]
                self.assertEqual(g0, g1)
                self.assertNotEqual(g0, g2)
            finally:
                dm.stop()

    def test_gdrive_cookie_fields_persist_in_settings_api(self):
        """POST /api/settings 및 GET /api/settings에서 gdrive_sid/hsid/ssid/cookie가 왕복 보존되어야 합니다."""
        import app as app_module
        import config as config_module

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_cfg = Path(tmpdir) / "settings.json"
            tmp_dl = Path(tmpdir) / "downloads"
            with (
                patch.object(config_module, "CONFIG_FILE", tmp_cfg),
                patch.object(app_module.kone_watcher, "restart"),
                patch.object(app_module.download_manager, "configure_workers"),
            ):
                config_module.save_settings(
                    {
                        "auth_enabled": False,
                        "download_dir": str(tmp_dl),
                    }
                )
                client = app_module.app.test_client()

                post_resp = client.post(
                    "/api/settings",
                    json={
                        "download_dir": str(tmp_dl),
                        "gdrive_sid": "  g.a000TEST_SID_VALUE  ",
                        "gdrive_hsid": "TEST_HSID==",
                        "gdrive_ssid": "TEST_SSID_123",
                        "gdrive_cookie": "SID=full_val; HSID=full_hsid",
                    },
                )
                self.assertEqual(post_resp.status_code, 200)
                post_data = post_resp.get_json()
                self.assertTrue(post_data["success"])
                self.assertEqual(post_data["settings"]["gdrive_sid"], "g.a000TEST_SID_VALUE")
                self.assertEqual(post_data["settings"]["gdrive_hsid"], "TEST_HSID==")
                self.assertEqual(post_data["settings"]["gdrive_ssid"], "TEST_SSID_123")
                self.assertEqual(
                    post_data["settings"]["gdrive_cookie"],
                    "SID=full_val; HSID=full_hsid",
                )

                get_resp = client.get("/api/settings")
                self.assertEqual(get_resp.status_code, 200)
                get_data = get_resp.get_json()
                self.assertEqual(get_data["gdrive_sid"], "g.a000TEST_SID_VALUE")
                self.assertEqual(get_data["gdrive_hsid"], "TEST_HSID==")
                self.assertEqual(get_data["gdrive_ssid"], "TEST_SSID_123")
                self.assertEqual(
                    get_data["gdrive_cookie"],
                    "SID=full_val; HSID=full_hsid",
                )

    def test_gdrive_resolver_merges_and_forwards_user_cookies(self):
        """GoogleDriveResolver가 gdrive_cookie + sid/hsid/ssid를 session.cookies에 적용하고 최종 cookies로 전달해야 합니다."""
        import config as config_module
        from downloader.resolvers.gdrive import (
            GoogleDriveResolver,
            apply_gdrive_cookies,
            load_gdrive_cookies,
            merge_cookie_header,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_cfg = Path(tmpdir) / "settings.json"
            with patch.object(config_module, "CONFIG_FILE", tmp_cfg):
                config_module.save_settings(
                    {
                        "download_dir": str(Path(tmpdir) / "downloads"),
                        "gdrive_cookie": "__Secure-1PSID=sec1==; OSID=osid_val",
                        "gdrive_sid": "g.a000TEST_SID",
                        "gdrive_hsid": "HSID=AwrhtNUN==",
                        "gdrive_ssid": "A455zSn",
                    }
                )
                loaded = load_gdrive_cookies()
                self.assertEqual(loaded["SID"], "g.a000TEST_SID")
                self.assertEqual(loaded["HSID"], "AwrhtNUN==")
                self.assertEqual(loaded["SSID"], "A455zSn")
                self.assertEqual(loaded["__Secure-1PSID"], "sec1==")
                self.assertEqual(loaded["OSID"], "osid_val")

                import requests

                sess = requests.Session()
                apply_gdrive_cookies(sess, loaded)
                self.assertNotIn("Cookie", sess.headers)
                jar_dict = dict(sess.cookies.items())
                self.assertEqual(jar_dict["SID"], "g.a000TEST_SID")
                self.assertEqual(jar_dict["__Secure-1PSID"], "sec1==")

                # 응답 Set-Cookie 시뮬레이션
                sess.cookies.set("NID", "nid_from_google", domain=".google.com", path="/")
                merged_str = merge_cookie_header(loaded, sess)
                self.assertIn("SID=g.a000TEST_SID", merged_str)
                self.assertIn("HSID=AwrhtNUN==", merged_str)
                self.assertIn("SSID=A455zSn", merged_str)
                self.assertIn("__Secure-1PSID=sec1==", merged_str)
                self.assertIn("NID=nid_from_google", merged_str)

                # resolve() 끝까지 사용자 쿠키가 resolved['cookies']로 전달되는지 검증
                fake_view = MagicMock(status_code=200, text="<html><title>pack.zip - Google Drive</title></html>")
                fake_dl = MagicMock(
                    status_code=200,
                    url="https://drive.usercontent.google.com/download?id=abc123&export=download",
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Content-Disposition": 'attachment; filename="pack.zip"',
                        "Content-Length": "1024",
                    },
                )
                fake_dl.__enter__.return_value = fake_dl
                fake_dl.__exit__.return_value = None

                with patch("requests.Session.get", side_effect=[fake_view, fake_dl]):
                    res = GoogleDriveResolver().resolve("https://drive.google.com/file/d/abc123/view")
                self.assertIn("SID=g.a000TEST_SID", res["cookies"])
                self.assertIn("HSID=AwrhtNUN==", res["cookies"])
                self.assertIn("SSID=A455zSn", res["cookies"])
                self.assertIn("__Secure-1PSID=sec1==", res["cookies"])

    def test_gdrive_official_api_oauth_and_auto_copy_cleanup(self):
        """Google Drive 공식 API OAuth 흐름, 할당량 초과 시 자동 사본 생성 및 완료 후 임시 사본 삭제를 검증합니다."""
        import app as app_module
        import config as config_module
        from downloader.gdrive_api import (
            clear_token_cache,
            extract_oauth_code,
        )
        from downloader.manager import DownloadJob, DownloadManager
        from downloader.resolvers.gdrive import GoogleDriveResolver

        clear_token_cache()
        self.assertEqual(
            extract_oauth_code(
                "http://127.0.0.1:7971/api/gdrive/oauth/callback?state=xyz&code=4%2F0ATEST_CODE&scope=drive"
            ),
            "4/0ATEST_CODE",
        )
        self.assertEqual(extract_oauth_code("4/0ARAW_CODE"), "4/0ARAW_CODE")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_cfg = Path(tmpdir) / "settings.json"
            tmp_dl = Path(tmpdir) / "downloads"
            with (
                patch.object(config_module, "CONFIG_FILE", tmp_cfg),
                patch.object(app_module.kone_watcher, "restart"),
                patch.object(app_module.download_manager, "configure_workers"),
            ):
                config_module.save_settings(
                    {
                        "auth_enabled": False,
                        "download_dir": str(tmp_dl),
                    }
                )
                client = app_module.app.test_client()

                # 1. OAuth 시작 -> auth_url 생성 및 Client ID/Secret 저장
                start_resp = client.post(
                    "/api/gdrive/oauth/start",
                    json={
                        "client_id": "test-client-id.apps.googleusercontent.com",
                        "client_secret": "GOCSPX-test-secret",
                    },
                )
                self.assertEqual(start_resp.status_code, 200)
                start_data = start_resp.get_json()
                self.assertTrue(start_data["success"])
                self.assertIn("accounts.google.com/o/oauth2/v2/auth", start_data["auth_url"])
                state = start_data["state"]

                # 2. OAuth 콜백 -> 토큰 교환 & 계정 이메일 저장
                fake_token_resp = MagicMock(
                    status_code=200,
                    json=lambda: {
                        "access_token": "ya29.TEST_ACCESS_TOKEN",
                        "refresh_token": "1//TEST_REFRESH_TOKEN",
                        "expires_in": 3600,
                    },
                )
                fake_about_resp = MagicMock(
                    status_code=200,
                    json=lambda: {
                        "user": {"emailAddress": "tester@gmail.com", "displayName": "Tester"},
                        "storageQuota": {
                            "limit": str(15 * 1024 * 1024 * 1024),
                            "usage": str(1 * 1024 * 1024 * 1024),
                        },
                    },
                )
                with (
                    patch("downloader.gdrive_api.requests.post", return_value=fake_token_resp),
                    patch("downloader.gdrive_api.requests.get", return_value=fake_about_resp),
                ):
                    cb_resp = client.get(
                        f"/api/gdrive/oauth/callback?state={state}&code=4/0ATEST"
                    )
                    self.assertEqual(cb_resp.status_code, 200)
                    self.assertIn("tester@gmail.com", cb_resp.get_data(as_text=True))

                # GET /api/settings에 연결 상태 및 이메일 반영 확인 (refresh_token 미노출)
                s_data = client.get("/api/settings").get_json()
                self.assertTrue(s_data["gdrive_oauth_connected"])
                self.assertEqual(s_data["gdrive_account_email"], "tester@gmail.com")
                self.assertNotIn("gdrive_refresh_token", s_data)

                # 3. 할당량 초과 시 GoogleDriveResolver가 자동으로 files.copy -> alt=media URL 반환
                fake_view = MagicMock(status_code=200, text="<html><title>game.nsp - Google Drive</title></html>")
                fake_quota_dl = MagicMock(
                    status_code=200,
                    url="https://drive.usercontent.google.com/download?id=origFile123&export=download",
                    headers={"Content-Type": "text/html; charset=utf-8"},
                    text="<html>Too many users have viewed or downloaded this file recently</html>",
                )
                fake_quota_dl.__enter__.return_value = fake_quota_dl
                fake_quota_dl.__exit__.return_value = None

                fake_meta_resp = MagicMock(
                    status_code=200,
                    json=lambda: {
                        "id": "origFile123",
                        "name": "game.nsp",
                        "size": str(50 * 1024 * 1024),
                        "capabilities": {"canCopy": True, "canDownload": True},
                    },
                )
                fake_copy_resp = MagicMock(
                    status_code=200,
                    json=lambda: {
                        "id": "tempCopy999",
                        "name": "[RmtDL_Temp] game.nsp",
                        "size": str(50 * 1024 * 1024),
                    },
                )
                with (
                    patch("requests.Session.get", side_effect=[fake_view, fake_quota_dl]),
                    patch(
                        "downloader.gdrive_api.requests.get",
                        side_effect=[fake_meta_resp, fake_about_resp],
                    ),
                    patch("downloader.gdrive_api.requests.post", return_value=fake_copy_resp),
                ):
                    resolved = GoogleDriveResolver().resolve(
                        "https://drive.google.com/file/d/origFile123/view"
                    )

                self.assertIn("drive/v3/files/tempCopy999", resolved["url"])
                self.assertIn("alt=media", resolved["url"])
                self.assertEqual(resolved["filename"], "game.nsp")
                self.assertEqual(resolved["gdrive_temp_copy_id"], "tempCopy999")
                self.assertEqual(
                    resolved["headers"]["Authorization"],
                    "Bearer ya29.TEST_ACCESS_TOKEN",
                )

                # 4. DownloadManager 완료 시 임시 사본 자동 삭제 호출 검증
                with patch.object(DownloadManager, "_start_workers"):
                    dm = DownloadManager(
                        settings_getter=config_module.load_settings,
                        jobs_file=Path(tmpdir) / "jobs.json",
                    )
                try:
                    job = DownloadJob(
                        url="https://drive.google.com/file/d/origFile123/view",
                        download_dir=str(tmp_dl),
                        options={"gdrive_temp_copy_id": "tempCopy999"},
                    )
                    job.status = "downloading"
                    dm.jobs[job.id] = job
                    deleted_ids = []
                    with patch.object(
                        dm,
                        "_cleanup_gdrive_temp_copy_async",
                        side_effect=lambda cid: deleted_ids.append(cid) if cid else None,
                    ):
                        # paused 상태에서는 삭제하지 않아야 함
                        dm._finalize_job_result(job.id, job, {"status": "paused"}, None)
                        self.assertEqual(deleted_ids, [])
                        self.assertEqual(job.options.get("gdrive_temp_copy_id"), "tempCopy999")

                        # completed 상태에서는 즉시 삭제 예약 및 옵션 제거
                        job.status = "downloading"
                        dm._finalize_job_result(
                            job.id,
                            job,
                            {"status": "completed", "filename": "game.nsp", "file_path": str(tmp_dl / "game.nsp")},
                            None,
                        )
                        self.assertEqual(deleted_ids, ["tempCopy999"])
                        self.assertNotIn("gdrive_temp_copy_id", job.options)
                finally:
                    dm.stop()

                # 5. 연결 해제 엔드포인트 검증
                disc_resp = client.post("/api/gdrive/oauth/disconnect")
                self.assertEqual(disc_resp.status_code, 200)
                s_after = client.get("/api/settings").get_json()
                self.assertFalse(s_after["gdrive_oauth_connected"])
                self.assertEqual(s_after["gdrive_account_email"], "")

    def test_naver_blog_apostfiles_json_parse_extraction(self):
        """네이버 블로그 aPostFiles[1] = JSON.parse('...'.replace(/\\\\'/g, '')) 첨부파일을 추출해야 합니다."""
        from downloader.resolvers.webpage import WebPageResolver

        sample_html = """
        <html>
        <head><title>파이널 판타지 택틱스 어드밴스 한글화 패치 ver. 0.9 Beta : 네이버 블로그</title></head>
        <body>
        <div id="postViewArea"><p>패치 안내</p></div>
        <script>
        aPostFiles = [];
        aPostFiles[1] = JSON.parse('[{"encodedAttachFileName": "ffta-korean_0.9_beta-dimanche00.zip","encodedAttachFileUrl": "https://download.blog.naver.com/open/abc123/token/ffta-korean_0.9_beta-dimanche00.zip","encodedAttachFileNameByUTF8": "ffta-korean_0.9_beta-dimanche00.zip"}]'.replace(/\\\\'/g, ''));
        </script>
        </body>
        </html>
        """
        title, candidates = WebPageResolver().extract_candidates_from_html(
            sample_html,
            "https://blog.naver.com/PostView.naver?blogId=dimanche00&logNo=30029301048",
        )
        self.assertIn("파이널 판타지 택틱스 어드밴스", title)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(
            candidates[0]["url"],
            "https://download.blog.naver.com/open/abc123/token/ffta-korean_0.9_beta-dimanche00.zip",
        )
        self.assertEqual(
            candidates[0]["name"],
            "ffta-korean_0.9_beta-dimanche00.zip",
        )

    def test_youtube_description_and_redirect_extraction(self):
        """YouTube 영상 설명란 링크 및 youtube.com/redirect?q=... 링크를 추출/언래핑해야 합니다."""
        from downloader.resolvers.webpage import WebPageResolver
        from downloader.url_helper import clean_url, unwrap_youtube_redirect

        redir = (
            "https://www.youtube.com/redirect?event=video_description"
            "&redir_token=QUlxb01IWTlIUEI0Yk1Xc05QczJaMFBP"
            "&q=https%3A%2F%2Fdrive.google.com%2Ffile%2Fd%2F1WhO0zTDwuhlrJx376P4GEA_h1ZNCYVvd%2Fview%3Fusp%3Ddrive_link"
            "&v=Kxn7tK7eSOY"
        )
        expected = "https://drive.google.com/file/d/1WhO0zTDwuhlrJx376P4GEA_h1ZNCYVvd/view?usp=drive_link"
        self.assertEqual(unwrap_youtube_redirect(redir), expected)
        self.assertEqual(clean_url(redir), expected)

        yt_html = """
        <html><head><title>록맨제로3 완전 한글화 패치 배포 - YouTube</title></head><body>
        <script>
        var ytInitialPlayerResponse = {"videoDetails":{"videoId":"Kxn7tK7eSOY","title":"록맨제로3 완전 한글화 패치 배포(2022.06.11 갱신)","shortDescription":"설명입니다\\nhttps://drive.google.com/file/d/1WhO0zTDwuhlrJx376P4GEA_h1ZNCYVvd/view?usp=drive_link\\n감사합니다"}};
        var ytInitialData = {"url":"https://www.youtube.com/redirect?event=video_description\\u0026q=https%3A%2F%2Fdrive.google.com%2Ffile%2Fd%2F1WhO0zTDwuhlrJx376P4GEA_h1ZNCYVvd%2Fview%3Fusp%3Ddrive_link"};
        </script>
        </body></html>
        """
        title, candidates = WebPageResolver().extract_candidates_from_html(
            yt_html,
            "https://www.youtube.com/watch?v=Kxn7tK7eSOY",
        )
        self.assertEqual(title, "록맨제로3 완전 한글화 패치 배포(2022.06.11 갱신)")
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["url"], expected)
        self.assertTrue(WebPageResolver().can_handle("https://www.youtube.com/watch?v=Kxn7tK7eSOY"))
        self.assertTrue(WebPageResolver().can_handle("https://youtu.be/Kxn7tK7eSOY"))

    def test_gigafile_substituted_filename_falls_back_to_content_disposition(self):
        """기가파일 표시 파일명이 치환 안내 문구인 경우 download.php Content-Disposition 헤더에서 원본 파일명을 복원해야 합니다."""
        from downloader.resolvers.gigafile import (
            GigaFileResolver,
            _is_valid_display_filename,
        )

        replaced_notice = "●ファイル名が置換されました※DLしたファイルは、原題まま表示されます。●"
        self.assertEqual(_is_valid_display_filename(replaced_notice), "")

        page_resp = MagicMock(
            status_code=200,
            url="https://23.gigafile.nu/1211-q2a043b706a96d600399f9b5c449c65d7",
            text=(
                '<html><body><script>'
                'var server = "23.gigafile.nu";'
                'var dl_ajax_server = "23x.gigafile.nu";'
                'var file = "1211-q2a043b706a96d600399f9b5c449c65d7";'
                'var size = 104902218;'
                '</script><div id="dl">' + replaced_notice + '</div></body></html>'
            ),
        )
        page_resp.raise_for_status = MagicMock()

        ajax_resp = MagicMock(
            ok=True,
            json=lambda: {"status": 0, "filename": replaced_notice},
        )
        cd_resp = MagicMock(
            ok=True,
            headers={
                "Content-Disposition": (
                    "attachment; filename=\"broken.zip\"; "
                    "filename*=UTF-8''%ED%95%9C%EA%B8%80%20%ED%8C%8C%EC%9D%BC%EB%AA%85.zip"
                )
            },
        )
        cd_resp.__enter__.return_value = cd_resp
        cd_resp.__exit__.return_value = None

        with patch("requests.Session.get", side_effect=[page_resp, ajax_resp, cd_resp]):
            res = GigaFileResolver().resolve(
                "https://23.gigafile.nu/1211-q2a043b706a96d600399f9b5c449c65d7"
            )

        self.assertEqual(res["filename"], "한글 파일명.zip")
        self.assertEqual(
            res["url"],
            "https://23.gigafile.nu/download.php?file=1211-q2a043b706a96d600399f9b5c449c65d7",
        )

    def test_naver_blog_deduplicates_anchor_and_apostfiles_with_rotating_sig(self):
        """네이버 블로그 본문 <a>와 aPostFiles[1]에 같은 파일이 다른 가변 서명으로 공존할 때 중복 제거 및 '+' 공백 복원이 되어야 합니다."""
        from downloader.resolvers.webpage import WebPageResolver
        from downloader.url_helper import canonical_url_key

        u_anchor = (
            "https://download.blog.naver.com/open/"
            "4bde57e7f3adaf735eb0deefd132403995c539d8eb/"
            "EFsQa7ZIxLvO9t5ZLuoSggWaFwbSq_ZjflkKMzpgkwdHGI23VH4v6fi3A4VihEND1Q/"
            "Yakiniku-Bugyou-Korean%20patch-v0.4.xdelta"
        )
        u_script = (
            "https://download.blog.naver.com/open/"
            "4bde57e7f3adaf735eb0deefd132403995c53adff3/"
            "EFsQa7ZIxLvO9t5ZLuoSggWaFwbSq_ZjflkKMzpgkwdHGI23VH4v6fi3A4VihEND1Q/"
            "Yakiniku-Bugyou-Korean%20patch-v0.4.xdelta"
        )
        self.assertEqual(canonical_url_key(u_anchor), canonical_url_key(u_script))

        sample_html = f"""
        <html><head><title>소육봉행 한글패치 : 네이버 블로그</title></head><body>
        <div class="se-main-container">
          <a href="{u_anchor}">Yakiniku-Bugyou-Korean patch-v0.4.xdelta</a>
        </div>
        <script>
        aPostFiles = [];
        aPostFiles[1] = JSON.parse('[{{"encodedAttachFileName": "Yakiniku-Bugyou-Korean+patch-v0.4.xdelta","encodedAttachFileUrl": "{u_script}","encodedAttachFileNameByUTF8": "Yakiniku-Bugyou-Korean+patch-v0.4.xdelta"}}]'.replace(/\\\\'/g, ''));
        </script>
        </body></html>
        """
        _title, candidates = WebPageResolver().extract_candidates_from_html(
            sample_html,
            "https://blog.naver.com/PostView.naver?blogId=reimistv&logNo=224504569215",
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(
            candidates[0]["name"],
            "Yakiniku-Bugyou-Korean patch-v0.4.xdelta",
        )

    def test_stealth_browser_session_retries_on_connect_error_and_uses_headless_capture(self):
        """브라우저 연결 실패(浏览器连接失败) 시 새 포트로 자동 재시도하고, 페이지 캡처는 headless=True로 실행되어야 합니다."""
        import downloader.browser_solver as bs

        created_opts = []
        fake_page = MagicMock()
        attempts = {"count": 0}

        def fake_chromium_page(co):
            created_opts.append(co)
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("浏览器连接失败。\n地址: 127.0.0.1:11802")
            return fake_page

        with (
            patch("DrissionPage.ChromiumPage", side_effect=fake_chromium_page),
            patch("downloader.browser_solver.time.sleep"),
        ):
            with bs.stealth_browser_session(
                prefix="test_retry_", headless=True, max_connect_retries=2
            ) as page:
                self.assertIs(page, fake_page)

        self.assertEqual(attempts["count"], 2)
        self.assertEqual(len(created_opts), 2)
        self.assertIn("--headless=new", created_opts[1].arguments)
        fake_page.quit.assert_called_once()

        # capture_full_page_screenshot가 headless=True로 stealth_browser_session을 호출하는지 확인
        seen_kwargs = {}

        from contextlib import contextmanager

        @contextmanager
        def fake_session(**kwargs):
            seen_kwargs.update(kwargs)
            p = MagicMock()
            p.url = "https://example.com/post"
            p.title = "Example Post"
            p.ele.return_value = None
            p.get.return_value = True

            def _save(path, name, full_page=True):
                full_p = Path(path) / name
                full_p.write_bytes(b"\x89PNG\r\n\x1a\n")
                return str(full_p)

            p.get_screenshot.side_effect = _save
            yield p

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(bs, "stealth_browser_session", side_effect=fake_session),
            patch("downloader.browser_solver.time.sleep"),
        ):
            out = bs.capture_full_page_screenshot(
                "https://example.com/post", tmpdir, title_hint="테스트 글"
            )
            self.assertIsNotNone(out)
            self.assertTrue(seen_kwargs.get("headless"))
            self.assertEqual(seen_kwargs.get("max_connect_retries"), 2)

    def test_force_download_allow_html_engines_policy_and_api(self):
        """HTML 차단 파일에 대해 allow_html=True 강제 다운로드가 엔진·정책·매니저·API 전 구간에서 동작하는지 검증."""
        import app as app_module
        from downloader.aria2_http_engine import Aria2HttpDownloadTask
        from downloader.engine import DownloadTask
        from downloader.manager import DownloadJob, DownloadManager
        from downloader.transfer_policy import HttpTransferPolicy

        html_payload = b"<!DOCTYPE html><html><head><title>Patcher</title></head><body>OK</body></html>"

        def _make_html_resp():
            resp = MagicMock()
            resp.status_code = 200
            resp.url = "https://example.com/files/SFC_Patcher.html"
            resp.headers = {
                "Content-Type": "text/html; charset=utf-8",
                "Content-Length": str(len(html_payload)),
            }
            resp.raise_for_status = Mock()
            resp.iter_content = lambda chunk_size=1024: iter([html_payload])
            return resp

        with tempfile.TemporaryDirectory() as tmp_dir:
            # 1. requests DownloadTask: 기본(allow_html=False)은 차단, allow_html=True는 저장 성공
            task_blocked = DownloadTask(
                url="https://example.com/files/SFC_Patcher.html",
                dest_dir=tmp_dir,
                filename="SFC_Patcher.html",
                allow_html=False,
            )
            with patch(
                "downloader.engine.requests.Session.get",
                return_value=_make_html_resp(),
            ):
                res_blocked = task_blocked.run()
            self.assertFalse(res_blocked["success"])
            self.assertIn("웹페이지(HTML)", res_blocked["error"])

            task_forced = DownloadTask(
                url="https://example.com/files/SFC_Patcher.html",
                dest_dir=tmp_dir,
                filename="SFC_Patcher.html",
                allow_html=True,
            )
            with patch(
                "downloader.engine.requests.Session.get",
                return_value=_make_html_resp(),
            ):
                res_forced = task_forced.run()
            self.assertTrue(res_forced["success"])
            self.assertEqual(res_forced["status"], "completed")
            saved_path = Path(tmp_dir) / "SFC_Patcher.html"
            self.assertTrue(saved_path.exists())
            self.assertEqual(saved_path.read_bytes(), html_payload)

            # 2. Aria2HttpDownloadTask: allow_html=False는 .html 파일 삭제 및 실패, allow_html=True는 보존 성공
            for allow_flag in (False, True):
                sub_dir = Path(tmp_dir) / f"aria2_{allow_flag}"
                sub_dir.mkdir(parents=True, exist_ok=True)
                target_file = sub_dir / "WebPatcher.html"

                atask = Aria2HttpDownloadTask(
                    url="https://example.com/files/WebPatcher.html",
                    dest_dir=str(sub_dir),
                    filename="WebPatcher.html",
                    allow_html=allow_flag,
                )

                def _fake_popen(*args, _task=atask, **kwargs):
                    staged_file = Path(_task._work_dir) / "WebPatcher.html"
                    staged_file.parent.mkdir(parents=True, exist_ok=True)
                    staged_file.write_bytes(html_payload)
                    proc = MagicMock()
                    proc.poll.return_value = 0
                    proc.returncode = 0
                    proc.stdout = iter([])
                    proc.wait.return_value = 0
                    return proc

                with (
                    patch(
                        "downloader.aria2_http_engine.get_aria2_path",
                        return_value="aria2c",
                    ),
                    patch(
                        "downloader.aria2_http_engine.subprocess.Popen",
                        side_effect=_fake_popen,
                    ),
                ):
                    ares = atask.run()

                if not allow_flag:
                    self.assertFalse(ares["success"])
                    self.assertIn("웹페이지(HTML)", ares["error"])
                    self.assertFalse(target_file.exists())
                else:
                    self.assertTrue(ares["success"])
                    self.assertEqual(ares["status"], "completed")
                    self.assertTrue(target_file.exists())
                    self.assertEqual(target_file.read_bytes(), html_payload)

            # 3. DownloadManager.retry_job(force_download=True) + HttpTransferPolicy 전달 검증
            with patch.object(DownloadManager, "_start_workers"):
                dm = DownloadManager(
                    settings_getter=lambda: {
                        "download_dir": tmp_dir,
                        "check_duplicate_url": False,
                    }
                )
            job = DownloadJob(
                url="https://example.com/files/SFC_Patcher.html",
                download_dir=tmp_dir,
            )
            job.filename = "SFC_Patcher.html"
            job.status = "failed"
            job.error_message = "다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다."
            dm.jobs[job.id] = job

            self.assertFalse(job.to_dict()["allow_html"])
            ok = dm.retry_job(job.id, force_download=True)
            self.assertTrue(ok)
            self.assertTrue(job.options.get("allow_html"))
            self.assertTrue(job.to_dict()["allow_html"])

            job.resolved_url = job.original_url
            policy = HttpTransferPolicy.from_job(
                job=job,
                resolved={"url": job.original_url, "filename": job.filename},
                settings={},
            )
            self.assertTrue(policy.request_kwargs.get("allow_html"))

            # 4. Flask /api/jobs/<id>/retry 엔드포인트 force 파라미터 전달 검증
            client = app_module.app.test_client()
            with (
                patch.object(
                    app_module, "load_settings", return_value={"auth_enabled": False}
                ),
                patch.object(
                    app_module.download_manager, "retry_job", return_value=True
                ) as mock_retry,
            ):
                resp = client.post(
                    f"/api/jobs/{job.id}/retry",
                    json={"force": True, "allow_html": True},
                )
                self.assertEqual(resp.status_code, 200)
                mock_retry.assert_called_once_with(job.id, force_download=True)

    def test_nas_utf8_filename_and_folder_byte_limits(self):
        """Linux/NAS ext4(255B) 및 시놀로지 암호화 폴더(eCryptfs)를 위한 UTF-8 바이트 파일명·폴더명 제한 검증."""
        import os

        from downloader.engine import sanitize_filename, sanitize_folder_name

        long_kr_file = ("가" * 100) + ".xdelta"
        # 1. 기본 200바이트 제한
        with patch.dict(os.environ, {"MAX_FILENAME_BYTES": ""}, clear=False):
            out = sanitize_filename(long_kr_file)
            self.assertTrue(out.endswith(".xdelta"))
            self.assertLessEqual(len(out.encode("utf-8")), 200)

        # 2. 시놀로지 암호화 폴더용 120바이트 제한
        with patch.dict(os.environ, {"MAX_FILENAME_BYTES": "120"}, clear=False):
            out_enc = sanitize_filename(long_kr_file)
            self.assertTrue(out_enc.endswith(".xdelta"))
            self.assertLessEqual(len(out_enc.encode("utf-8")), 120)

            folder_enc = sanitize_folder_name("한글패치테스트폴더" * 20)
            self.assertLessEqual(len(folder_enc.encode("utf-8")), 120)
            self.assertGreater(len(folder_enc), 0)

    def test_nas_proxy_public_url_health_storage_and_docker_files(self):
        """NAS/Docker 운용용 PUBLIC_URL, 헬스체크, SSE WSGI 호환, 스토리지 스캔 생략, Docker 설정 파일 검증."""
        import os

        import app as app_module
        import config as config_module

        # 1. PUBLIC_URL 정제 및 _build_connect_urls 우선순위
        with patch.dict(
            os.environ,
            {"PUBLIC_URL": "https://dl.mynas.synology.me/"},
            clear=False,
        ):
            self.assertEqual(
                config_module.get_public_url(), "https://dl.mynas.synology.me"
            )
            urls = app_module._build_connect_urls(
                ["172.17.0.2"], 7971, config_module.get_public_url()
            )
            self.assertEqual(urls[0], "https://dl.mynas.synology.me")

        # 2. /api/health 권한 진단 필드 확인
        client = app_module.app.test_client()
        health_resp = client.get("/api/health")
        self.assertEqual(health_resp.status_code, 200)
        hdata = health_resp.get_json()
        self.assertEqual(hdata["status"], "healthy")
        self.assertIn("is_docker", hdata)
        self.assertIn("config_dir_writable", hdata)
        self.assertIn("download_dir_writable", hdata)

        # 3. /api/events SSE 응답이 Waitress(PEP 3333) 금지 hop-by-hop Connection 헤더를 포함하지 않는지 확인
        with (
            patch.object(
                app_module, "load_settings", return_value={"auth_enabled": False}
            ),
            app_module.app.test_request_context("/api/events"),
        ):
            sse_resp = app_module.events()
            self.assertNotIn("Connection", sse_resp.headers)
            self.assertEqual(sse_resp.headers.get("X-Accel-Buffering"), "no")
            sse_resp.close()

        # 4. SKIP_FOLDER_SCAN=1 시 os.walk 생략 (NAS HDD 절전 보호)
        with tempfile.TemporaryDirectory() as tmp_dir:
            (Path(tmp_dir) / "sample.bin").write_bytes(b"123456")
            app_module._storage_cache["data"] = None
            app_module._storage_cache["expires_at"] = 0.0
            with patch.dict(os.environ, {"SKIP_FOLDER_SCAN": "1"}, clear=False):
                skipped = app_module.get_storage_info(tmp_dir, force_refresh=False)
                self.assertTrue(skipped["folder_scan_skipped"])
                self.assertEqual(skipped["file_count"], 0)
                forced = app_module.get_storage_info(tmp_dir, force_refresh=True)
                self.assertFalse(forced["folder_scan_skipped"])
                self.assertEqual(forced["file_count"], 1)

        # 5. GDRIVE_REDIRECT_URI 환경변수 오버라이드 확인
        with (
            patch.dict(
                os.environ,
                {"GDRIVE_REDIRECT_URI": "https://dl.mynas.synology.me/api/gdrive/oauth/callback"},
                clear=False,
            ),
            app_module.app.test_request_context("/api/gdrive/oauth/start"),
        ):
            self.assertEqual(
                app_module._resolve_gdrive_redirect_uri(),
                "https://dl.mynas.synology.me/api/gdrive/oauth/callback",
            )

        # 6. Docker 배포 파일 핵심 안전 규칙 회귀 검증
        root_dir = Path(__file__).resolve().parent.parent
        dockerfile_text = (root_dir / "Dockerfile").read_text(encoding="utf-8")
        entrypoint_text = (root_dir / "docker-entrypoint.sh").read_text(encoding="utf-8")
        req_docker_text = (root_dir / "requirements-docker.txt").read_text(encoding="utf-8")
        compose_text = (root_dir / "docker-compose.yml").read_text(encoding="utf-8")

        self.assertIn("/usr/bin/tini", dockerfile_text)
        self.assertIn("tzdata", dockerfile_text)
        self.assertIn("requirements-docker.txt", dockerfile_text)
        self.assertNotIn("PyQt6", req_docker_text)
        self.assertIn("waitress", req_docker_text)
        self.assertNotIn('chown -R "$PUID:$PGID" "$CONFIG_DIR" "$DOWNLOAD_DIR"', entrypoint_text)
        self.assertIn("ghcr.io/x220volt/rmtdownloader:latest", compose_text)
        self.assertIn("max-size", compose_text)

    def test_gofile_policy_compliant_rate_limit_backoff_and_single_proxy(self):
        """GoFile 429 Retry-After 백오프, 단일 연결 정책, 사용자 지정 단일 프록시 전 구간 연동 검증."""
        import time
        from email.utils import formatdate

        import requests

        import app as app_module
        from downloader.engine import DownloadTask, parse_retry_after_seconds
        from downloader.manager import DownloadJob, DownloadManager
        from downloader.resolvers.gofile import GofileResolver
        from downloader.transfer_policy import HttpTransferPolicy

        # 1. Retry-After 파싱 (초 단위 / HTTP-date / 상한 클램프)
        self.assertEqual(parse_retry_after_seconds({"Retry-After": "15"}), 15.0)
        self.assertEqual(
            parse_retry_after_seconds({"retry-after": "999"}, max_seconds=300.0), 300.0
        )
        future_date = formatdate(time.time() + 25, usegmt=True)
        parsed_date = parse_retry_after_seconds({"Retry-After": future_date})
        self.assertIsNotNone(parsed_date)
        assert parsed_date is not None
        self.assertGreaterEqual(parsed_date, 15.0)
        self.assertLessEqual(parsed_date, 30.0)

        # 2. DownloadTask: HTTP 429 시 Retry-After 존중 및 사용자 프록시 세션 일관 적용
        with tempfile.TemporaryDirectory() as tmp_dir:
            resp_429 = MagicMock()
            resp_429.status_code = 429
            resp_429.headers = {"Retry-After": "0.1"}
            err_429 = requests.HTTPError("429 Too Many Requests", response=resp_429)
            resp_429.raise_for_status.side_effect = err_429

            resp_ok = MagicMock()
            resp_ok.status_code = 200
            resp_ok.url = "https://file-ap-tyo-1.gofile.io/download/web/abc/test.zip"
            resp_ok.headers = {
                "Content-Type": "application/octet-stream",
                "Content-Length": "4",
            }
            resp_ok.raise_for_status = Mock()
            resp_ok.iter_content = lambda chunk_size=1024: iter([b"DATA"])

            seen_proxies = []
            status_msgs = []
            call_idx = {"n": 0}

            def _fake_get(self_sess, *args, **kwargs):
                seen_proxies.append(dict(self_sess.proxies))
                call_idx["n"] += 1
                return resp_429 if call_idx["n"] == 1 else resp_ok

            task = DownloadTask(
                url="https://file-ap-tyo-1.gofile.io/download/web/abc/test.zip",
                dest_dir=tmp_dir,
                filename="test.zip",
                retry_delay_base=0.0,
                proxy="http://127.0.0.1:8080",
                status_callback=status_msgs.append,
            )
            with patch("downloader.engine.requests.Session.get", new=_fake_get):
                res = task.run()

            self.assertTrue(res["success"])
            self.assertEqual(len(seen_proxies), 2)
            self.assertEqual(
                seen_proxies[0],
                {"http": "http://127.0.0.1:8080", "https": "http://127.0.0.1:8080"},
            )
            self.assertEqual(
                seen_proxies[1],
                {"http": "http://127.0.0.1:8080", "https": "http://127.0.0.1:8080"},
            )
            self.assertTrue(any("429" in m for m in status_msgs))

            # 3. GofileResolver: allow_parallel=False, max_connections=1, proxy 전달 검증
            fake_session = MagicMock()
            fake_session.__enter__.return_value = fake_session
            api_resp = MagicMock()
            api_resp.status_code = 200
            api_resp.json.return_value = {
                "status": "ok",
                "data": {
                    "type": "file",
                    "name": "sample.zip",
                    "size": 100,
                    "link": "https://store1.gofile.io/download/web/id1/sample.zip",
                },
            }
            fake_session.get.return_value = api_resp

            with (
                patch("downloader.resolvers.gofile.requests.Session", return_value=fake_session),
                patch("downloader.resolvers.gofile.get_guest_token", return_value="tok"),
                patch("downloader.resolvers.gofile.get_gofile_secret", return_value="sec"),
            ):
                resolved = GofileResolver().resolve(
                    "https://gofile.io/d/POLICY1",
                    options={"gofile_proxy": "http://127.0.0.1:8080"},
                )

            self.assertFalse(resolved["allow_parallel"])
            self.assertEqual(resolved["max_connections"], 1)
            self.assertEqual(resolved["proxy"], "http://127.0.0.1:8080")

            # 4. HttpTransferPolicy: GoFile 단일 연결(use_aria2=False) 및 프록시 전달 검증
            job = DownloadJob(url="https://gofile.io/d/POLICY1", download_dir=tmp_dir)
            job.service_name = "GoFile"
            job.resolved_url = resolved["url"]
            job.filename = resolved["filename"]
            policy = HttpTransferPolicy.from_job(
                job,
                resolved,
                {"aria2_http_enabled": True, "gofile_proxy": "http://127.0.0.1:8080"},
            )
            self.assertFalse(policy.use_aria2)
            self.assertEqual(policy.split, 1)
            self.assertEqual(policy.request_kwargs.get("proxy"), "http://127.0.0.1:8080")

            # 5. DownloadManager: 429 재시도 가능 인식 및 30초 이상 백오프 검증
            self.assertTrue(DownloadManager._is_retryable_error("429 Client Error: Too Many Requests"))
            self.assertTrue(DownloadManager._is_gofile_job(job, resolved))
            with patch.object(DownloadManager, "_start_workers"):
                dm = DownloadManager(settings_getter=lambda: {"download_dir": tmp_dir})
            dm.jobs[job.id] = job
            with patch("downloader.manager.threading.Timer") as mock_timer:
                dm._schedule_job_retry(job, "429 Client Error: Too Many Requests")
                mock_timer.assert_called_once()
                scheduled_delay = mock_timer.call_args[0][0]
                self.assertGreaterEqual(scheduled_delay, 30.0)
                self.assertIn("429", job.error_message)

            # 6. Flask /api/settings gofile_proxy 스킴 검증
            client = app_module.app.test_client()
            with patch.object(
                app_module, "load_settings", return_value={"auth_enabled": False}
            ):
                bad_resp = client.post(
                    "/api/settings", json={"gofile_proxy": "ftp://invalid:21"}
                )
                self.assertEqual(bad_resp.status_code, 400)

            # 7. GoFile 429 월간 무료 한도 초과 본문 감지 시 불필요한 재시도 없이 사용량 포함 즉시 실패 검증
            quota_resp = MagicMock()
            quota_resp.status_code = 429
            quota_resp.url = "https://file-ap-tyo-3.gofile.io/download/web/abc/twcup98.zip"
            quota_resp.raw.read.return_value = (
                b"Monthly download limit exceeded (1009.96GB/1000GB per 30 days). "
                b"Please upgrade to premium for higher download limits."
            )
            quota_calls = {"n": 0}

            def _fake_quota_get(self_sess, *args, **kwargs):
                quota_calls["n"] += 1
                return quota_resp

            qtask = DownloadTask(
                url="https://file-ap-tyo-3.gofile.io/download/web/abc/twcup98.zip",
                dest_dir=tmp_dir,
                filename="twcup98.zip",
                max_retries=5,
            )
            with patch("downloader.engine.requests.Session.get", new=_fake_quota_get):
                qres = qtask.run()

            self.assertFalse(qres["success"])
            self.assertEqual(quota_calls["n"], 1)  # 재시도 없이 1회 만에 즉시 종료
            self.assertIn("1009.96GB/1000GB per 30 days", qres["error"])
            self.assertIn("월간 무료 다운로드 한도 초과", qres["error"])
            self.assertFalse(DownloadManager._is_retryable_error(qres["error"]))

    def test_outbound_security_proxy_egress_endpoint_and_vpn_compose(self):
        """전역 아웃바운드 보안 프록시, 자격증명 마스킹, /api/network/egress-test 및 gluetun VPN 템플릿 검증."""
        import os

        import app as app_module
        import config as config_module
        from downloader.manager import DownloadJob
        from downloader.transfer_policy import HttpTransferPolicy

        # 1. 자격증명 마스킹 검증
        self.assertEqual(
            config_module.mask_proxy_url("socks5h://myuser:s3cr3t@127.0.0.1:1080"),
            "socks5h://***@127.0.0.1:1080",
        )
        self.assertEqual(
            config_module.mask_proxy_url("http://gluetun:8888"),
            "http://gluetun:8888",
        )

        # 2. HttpTransferPolicy 전역 outbound_proxy 전달 + SOCKS 시 aria2 비활성화 검증
        with tempfile.TemporaryDirectory() as tmp_dir:
            job = DownloadJob(url="https://example.com/archive.zip", download_dir=tmp_dir)
            job.resolved_url = "https://example.com/archive.zip"
            job.filename = "archive.zip"

            policy_http = HttpTransferPolicy.from_job(
                job,
                {"url": job.resolved_url, "filename": job.filename},
                {
                    "aria2_http_enabled": True,
                    "outbound_proxy": "http://gluetun:8888",
                    "outbound_proxy_mode": "always",
                },
            )
            self.assertEqual(policy_http.request_kwargs.get("proxy"), "http://gluetun:8888")
            self.assertTrue(policy_http.use_aria2)

            policy_socks = HttpTransferPolicy.from_job(
                job,
                {"url": job.resolved_url, "filename": job.filename},
                {
                    "aria2_http_enabled": True,
                    "outbound_proxy": "socks5h://127.0.0.1:1080",
                    "outbound_proxy_mode": "always",
                },
            )
            self.assertEqual(
                policy_socks.request_kwargs.get("proxy"), "socks5h://127.0.0.1:1080"
            )
            self.assertFalse(policy_socks.use_aria2)

        # 3. /api/network/egress-test 엔드포인트 스킴 검증 및 마스킹된 성공 응답 검증
        client = app_module.app.test_client()
        mock_ip_resp = MagicMock()
        mock_ip_resp.status_code = 200
        mock_ip_resp.raise_for_status = Mock()
        mock_ip_resp.json.return_value = {"ip": "203.0.113.42"}

        with patch.object(
            app_module, "load_settings", return_value={"auth_enabled": False}
        ):
            bad_scheme = client.post(
                "/api/network/egress-test", json={"proxy": "ftp://bad:21"}
            )
            self.assertEqual(bad_scheme.status_code, 400)

            with patch("requests.get", return_value=mock_ip_resp) as mock_get:
                ok_resp = client.post(
                    "/api/network/egress-test",
                    json={"proxy": "http://user:pw@gluetun:8888"},
                )
                self.assertEqual(ok_resp.status_code, 200)
                body = ok_resp.get_json()
                self.assertTrue(body["success"])
                self.assertEqual(body["egress_ip"], "203.0.113.42")
                self.assertTrue(body["via_proxy"])
                self.assertEqual(body["proxy_display"], "http://***@gluetun:8888")
                self.assertNotIn("pw", body["proxy_display"])
                self.assertEqual(
                    mock_get.call_args.kwargs.get("proxies"),
                    {
                        "http": "http://user:pw@gluetun:8888",
                        "https": "http://user:pw@gluetun:8888",
                    },
                )

        # 4. docker-compose.vpn.yml 필수 보안 설정 검증
        root_dir = Path(__file__).resolve().parent.parent
        vpn_compose = (root_dir / "docker-compose.vpn.yml").read_text(encoding="utf-8")
        self.assertIn("qmcgaw/gluetun", vpn_compose)
        self.assertIn('network_mode: "service:gluetun"', vpn_compose)
        self.assertIn("FIREWALL=on", vpn_compose)
        self.assertIn("DOT=on", vpn_compose)
        self.assertIn("FIREWALL_OUTBOUND_SUBNETS", vpn_compose)
        with patch.dict(os.environ, {"OUTBOUND_PROXY": "http://127.0.0.1:8888"}, clear=False):
            self.assertEqual(config_module.get_outbound_proxy({}), "http://127.0.0.1:8888")

        # 5. outbound_proxy_enabled ON/OFF 토글 스위치 동작 검증 (주소 유지한 채 끄기/켜기)
        self.assertEqual(
            config_module.get_outbound_proxy(
                {"outbound_proxy_enabled": False, "outbound_proxy": "socks5h://127.0.0.1:40000"}
            ),
            "",
        )
        self.assertEqual(
            config_module.get_outbound_proxy(
                {"outbound_proxy_enabled": True, "outbound_proxy": "socks5h://127.0.0.1:40000"}
            ),
            "socks5h://127.0.0.1:40000",
        )
        with patch.object(
            app_module, "load_settings", return_value={"auth_enabled": False}
        ):
            with patch("requests.get", return_value=mock_ip_resp) as mock_get_off:
                off_resp = client.post(
                    "/api/network/egress-test",
                    json={"enabled": False, "proxy": "socks5h://127.0.0.1:40000"},
                )
                self.assertEqual(off_resp.status_code, 200)
                self.assertFalse(off_resp.get_json()["via_proxy"])
                self.assertEqual(mock_get_off.call_args.kwargs.get("proxies"), {})

        # 6. config.configure_outbound_proxy 전역 requests.Session 훅(리졸버 전체 적용 + 로컬/LAN 자동 제외) 검증
        import requests as _req

        try:
            config_module.configure_outbound_proxy("socks5h://127.0.0.1:40000")
            s = _req.Session()
            ext_merged = s.merge_environment_settings(
                "https://example.com/file.zip", None, None, None, None
            )
            self.assertEqual(
                ext_merged["proxies"].get("https"), "socks5h://127.0.0.1:40000"
            )
            # 로컬/사설 LAN 주소(예: FlareSolverr, 로컬 Flask)는 프록시 자동 제외
            local_merged = s.merge_environment_settings(
                "http://127.0.0.1:8191/v1", None, None, None, None
            )
            self.assertNotIn("http", local_merged["proxies"])
            lan_merged = s.merge_environment_settings(
                "http://192.168.10.26:7971/api/health", None, None, None, None
            )
            self.assertNotIn("http", lan_merged["proxies"])
            # 호출자가 proxies={} 명시 시 전역 프록시 미적용
            explicit_direct = s.merge_environment_settings(
                "https://api.ipify.org?format=json", {}, None, None, None
            )
            self.assertEqual(explicit_direct["proxies"], {})
        finally:
            config_module.configure_outbound_proxy("")

    def test_proxy_on_failure_mode_settings_preservation_and_nas_warp_compose(self):
        """'on_failure' 보조 프록시 모드, 기존 settings.json 무손실 보존, NAS WARP Compose 구성 검증."""
        import json as _json
        import os

        import requests as _req

        import config as config_module
        from downloader.manager import DownloadJob, DownloadManager
        from downloader.transfer_policy import HttpTransferPolicy

        # 1. always vs on_failure 분기 및 HttpTransferPolicy 동작
        s_always = {
            "outbound_proxy_enabled": True,
            "outbound_proxy_mode": "always",
            "outbound_proxy": "socks5h://127.0.0.1:40000",
        }
        s_fallback = {
            "outbound_proxy_enabled": True,
            "outbound_proxy_mode": "on_failure",
            "outbound_proxy": "socks5h://warp:1080",
        }
        self.assertEqual(
            config_module.get_active_always_proxy(s_always), "socks5h://127.0.0.1:40000"
        )
        self.assertEqual(config_module.get_fallback_proxy(s_always), "")
        self.assertEqual(config_module.get_active_always_proxy(s_fallback), "")
        self.assertEqual(
            config_module.get_fallback_proxy(s_fallback), "socks5h://warp:1080"
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            job = DownloadJob(url="https://example.com/a.zip", download_dir=tmp_dir)
            job.resolved_url = "https://example.com/a.zip"
            job.filename = "a.zip"

            # on_failure 초기 시도는 직접 연결(proxy=None)
            p_initial = HttpTransferPolicy.from_job(
                job, {"url": job.resolved_url, "filename": job.filename}, s_fallback
            )
            self.assertIsNone(p_initial.request_kwargs.get("proxy"))

            # 장애 재시도 플래그(_use_fallback_proxy=True) 시 보조 프록시 적용
            job.options["_use_fallback_proxy"] = True
            p_retry = HttpTransferPolicy.from_job(
                job, {"url": job.resolved_url, "filename": job.filename}, s_fallback
            )
            self.assertEqual(p_retry.request_kwargs.get("proxy"), "socks5h://warp:1080")

            # 2. temporary_outbound_proxy 스레드 로컬 컨텍스트 검증
            try:
                config_module.configure_outbound_proxy("")
                sess = _req.Session()
                before = sess.merge_environment_settings(
                    "https://example.com/x", None, None, None, None
                )
                self.assertNotIn("https", before["proxies"])
                with config_module.temporary_outbound_proxy("socks5h://warp:1080"):
                    inside = sess.merge_environment_settings(
                        "https://example.com/x", None, None, None, None
                    )
                    self.assertEqual(
                        inside["proxies"].get("https"), "socks5h://warp:1080"
                    )
                after = sess.merge_environment_settings(
                    "https://example.com/x", None, None, None, None
                )
                self.assertNotIn("https", after["proxies"])
            finally:
                config_module.configure_outbound_proxy("")

            # 3. _is_proxy_fallback_eligible_error 판별 (네트워크 장애만 허용, 한도/권한/404/429 차단)
            self.assertTrue(
                DownloadManager._is_proxy_fallback_eligible_error(
                    _req.exceptions.ConnectTimeout("timed out")
                )
            )
            self.assertTrue(
                DownloadManager._is_proxy_fallback_eligible_error(
                    "503 Service Unavailable"
                )
            )
            self.assertFalse(
                DownloadManager._is_proxy_fallback_eligible_error(
                    PermissionError("GoFile 월간 무료 다운로드 한도 초과 (1009.96GB/1000GB)")
                )
            )
            self.assertFalse(
                DownloadManager._is_proxy_fallback_eligible_error(
                    "429 Client Error: Too Many Requests"
                )
            )
            self.assertFalse(
                DownloadManager._is_proxy_fallback_eligible_error("404 Not Found")
            )
            self.assertFalse(
                DownloadManager._is_proxy_fallback_eligible_error(
                    "다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다."
                )
            )

            # 4. Docker 업데이트 시 기존 settings.json 무손실 보존 + 최초 실행 시 env 자동 시드 검증
            fake_cfg = Path(tmp_dir) / "settings.json"
            with (
                patch.object(config_module, "CONFIG_FILE", fake_cfg),
                patch.dict(
                    os.environ,
                    {
                        "OUTBOUND_PROXY": "socks5h://warp:1080",
                        "OUTBOUND_PROXY_MODE": "on_failure",
                    },
                    clear=False,
                ),
            ):
                # 최초 부팅(settings.json 미존재): 환경변수로 초기 시드
                seeded = config_module.load_settings()
                self.assertTrue(seeded["outbound_proxy_enabled"])
                self.assertEqual(seeded["outbound_proxy"], "socks5h://warp:1080")
                self.assertEqual(seeded["outbound_proxy_mode"], "on_failure")

                # 기존 settings.json이 존재하는 상태(업데이트 시나리오): 사용자의 OFF 설정 보존
                fake_cfg.write_text(
                    _json.dumps(
                        {
                            "outbound_proxy_enabled": False,
                            "outbound_proxy": "socks5h://127.0.0.1:40000",
                            "outbound_proxy_mode": "always",
                            "auth_username": "my_nas_admin",
                        }
                    ),
                    encoding="utf-8",
                )
                preserved = config_module.load_settings()
                self.assertFalse(preserved["outbound_proxy_enabled"])
                self.assertEqual(preserved["outbound_proxy"], "socks5h://127.0.0.1:40000")
                self.assertEqual(preserved["auth_username"], "my_nas_admin")
                self.assertEqual(config_module.get_outbound_proxy(preserved), "")

        # 5. Docker Compose(.env 보존) 및 NAS Cloudflare WARP 파일 검증
        root_dir = Path(__file__).resolve().parent.parent
        compose_main = (root_dir / "docker-compose.yml").read_text(encoding="utf-8")
        compose_warp = (root_dir / "docker-compose.warp.yml").read_text(encoding="utf-8")
        env_example = (root_dir / ".env.example").read_text(encoding="utf-8")

        self.assertIn("${CONFIG_PATH:-./config}:/config", compose_main)
        self.assertIn("ghcr.io/kingcc/warproxy:latest", compose_main)
        self.assertIn("ghcr.io/kingcc/warproxy:latest", compose_warp)
        self.assertIn("socks5h://warp:1080", compose_warp)
        self.assertIn("SOCKS5_PORT=1080", compose_warp)
        self.assertNotIn('"1080:1080"', compose_warp)  # 외부 포트 미노출 보안
        self.assertIn("CONFIG_PATH=", env_example)
        self.assertIn("OUTBOUND_PROXY_MODE=", env_example)


class RefactorHardeningRegressionTests(unittest.TestCase):
    """전체 코드 리뷰 및 리팩토링에서 수정된 보안·동시성·유틸리티 회귀 테스트."""

    def _authenticate_client(self, client):
        import app as app_module

        settings = app_module.load_settings()
        with client.session_transaction() as sess:
            sess["authenticated"] = True
            sess["username"] = settings.get("auth_username", "admin")
            sess["credential_signature"] = app_module.credential_signature(settings)

    def test_oauth_callback_escapes_script_breakout_and_scopes_postmessage(self):
        import app as app_module

        client = app_module.app.test_client()
        xss_error = "</script><img src=x onerror=alert(1)>"
        resp = client.get(f"/api/gdrive/oauth/callback?error={xss_error}")
        self.assertEqual(resp.status_code, 400)
        body = resp.get_data(as_text=True)
        self.assertNotIn("</script><img", body)
        self.assertIn("\\u003c/script\\u003e", body)
        self.assertIn("window.location.origin", body)
        self.assertNotIn('postMessage(payload, "*")', body)

    def test_update_extension_rejects_spoofed_x_forwarded_for(self):
        import app as app_module

        client = app_module.app.test_client()
        self._authenticate_client(client)

        resp = client.post(
            "/api/extension/update",
            json={"tag": "v0.2.1"},
            headers={"X-Forwarded-For": "127.0.0.1"},
            environ_base={"REMOTE_ADDR": "203.0.113.42"},
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json() or {}
        self.assertFalse(payload.get("is_local_client"))

    def test_update_tag_validation_rejects_malicious_tag(self):
        import app as app_module

        client = app_module.app.test_client()
        self._authenticate_client(client)

        resp = client.post(
            "/api/extension/update",
            json={"tag": "../../evil?x=1"},
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_is_docker_env_respects_false_values(self):
        import config as config_module

        with (
            patch("os.path.exists", return_value=False),
            patch.dict("os.environ", {"IS_DOCKER": "0"}, clear=False),
        ):
            self.assertFalse(config_module.is_docker_env())
        with (
            patch("os.path.exists", return_value=False),
            patch.dict("os.environ", {"IS_DOCKER": "1"}, clear=False),
        ):
            self.assertTrue(config_module.is_docker_env())

    def test_validate_proxy_url_and_serialize_public_settings(self):
        import config as config_module
        from downloader.storage import validate_proxy_url

        self.assertEqual(validate_proxy_url("  socks5h://warp:1080  "), "socks5h://warp:1080")
        self.assertEqual(validate_proxy_url("http://127.0.0.1:8888"), "http://127.0.0.1:8888")
        self.assertEqual(validate_proxy_url(""), "")
        with self.assertRaises(ValueError):
            validate_proxy_url("ftp://evil.example:21")
        with self.assertRaises(ValueError):
            validate_proxy_url("javascript://alert(1)")

        serialized = config_module.serialize_public_settings(
            {
                "download_dir": "/downloads",
                "port": 7971,
                "outbound_proxy": "socks5h://warp:1080",
                "outbound_proxy_enabled": True,
                "outbound_proxy_mode": "on_failure",
                "auth_password_hash": "SECRET_HASH_MUST_NOT_LEAK",
            },
            gdrive_oauth_connected=True,
            api_token="tok_123",
        )
        self.assertNotIn("auth_password_hash", serialized)
        self.assertTrue(serialized["gdrive_oauth_connected"])
        self.assertEqual(serialized["api_token"], "tok_123")

    def test_cancel_completed_job_returns_false_and_clear_jobs_cleans_temp_copy(self):
        import tempfile
        from downloader.manager import DownloadJob, DownloadManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            dm = DownloadManager(settings_getter=lambda: {"download_dir": tmp_dir})
            try:
                completed_job = DownloadJob("https://example.com/done.zip", tmp_dir)
                completed_job.status = "completed"
                dm.jobs[completed_job.id] = completed_job
                self.assertFalse(dm.cancel_job(completed_job.id))
                self.assertEqual(completed_job.status, "completed")

                active_job = DownloadJob(
                    "https://example.com/temp.zip",
                    tmp_dir,
                    options={"gdrive_temp_copy_id": "copy_abc_123"},
                )
                active_job.status = "downloading"
                mock_task = MagicMock()
                active_job.task = mock_task
                dm.jobs[active_job.id] = active_job

                with patch.object(dm, "_cleanup_gdrive_temp_copy_async") as mock_clean:
                    removed = dm.clear_jobs("all")

                self.assertEqual(removed, 2)
                mock_task.stop.assert_called_once()
                mock_clean.assert_called_once_with("copy_abc_123")
            finally:
                dm.stop()

    def test_check_app_update_reports_is_docker_flag(self):
        import app as app_module

        client = app_module.app.test_client()
        fake_release = {
            "tag_name": "v9.9.9",
            "body": "notes",
            "html_url": "https://github.com/x220volt/RmtDownloader/releases/tag/v9.9.9",
            "published_at": "2026-12-10T00:00:00Z",
            "assets": [],
        }
        with (
            patch.dict(app_module._app_release_cache, {"time": 9999999999.0, "data": fake_release}),
            patch.object(app_module, "is_docker_env", return_value=True),
        ):
            resp = client.get("/api/app/update/check")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json() or {}
        self.assertTrue(payload.get("is_docker"))
        self.assertTrue(payload.get("has_update"))
        self.assertIn("ghcr.io/", payload.get("docker_image", ""))

    def test_proxy_fallback_covers_transfer_failures_and_blocks_policy_errors(self):
        import requests as _req
        from downloader.error_classifier import is_proxy_fallback_eligible_error

        # 연결 장애 및 전송 중단/오리진 5xx 실패 -> 보조 프록시 재시도 허용
        self.assertTrue(is_proxy_fallback_eligible_error(_req.exceptions.ChunkedEncodingError("chunk broken")))
        self.assertTrue(is_proxy_fallback_eligible_error("Incomplete download: expected 100, received 40"))
        self.assertTrue(is_proxy_fallback_eligible_error("500 Internal Server Error"))
        self.assertTrue(is_proxy_fallback_eligible_error("522 Connection Timed Out"))
        self.assertTrue(is_proxy_fallback_eligible_error("다운로드 실패: RemoteDisconnected"))
        self.assertTrue(is_proxy_fallback_eligible_error("aria2c 프로세스가 오류 코드 1로 종료되었습니다."))

        # 정책/할당량/권한/4xx/HTML/디스크 부족 -> 엄격히 차단 유지
        self.assertFalse(is_proxy_fallback_eligible_error("429 Too Many Requests"))
        self.assertFalse(is_proxy_fallback_eligible_error("403 Forbidden"))
        self.assertFalse(is_proxy_fallback_eligible_error("401 Unauthorized"))
        self.assertFalse(is_proxy_fallback_eligible_error("404 Not Found"))
        self.assertFalse(is_proxy_fallback_eligible_error("No space left on device"))
        self.assertFalse(is_proxy_fallback_eligible_error(PermissionError("GoFile 월간 무료 다운로드 한도 초과")))
        resp_403 = MagicMock(status_code=403)
        self.assertFalse(is_proxy_fallback_eligible_error(_req.exceptions.HTTPError("server error", response=resp_403)))

    def test_retry_job_resets_fallback_proxy_tried_flag(self):
        import json as _json
        import tempfile
        from pathlib import Path
        import config as config_module
        from downloader.manager import DownloadJob, DownloadManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            dm = DownloadManager(settings_getter=lambda: {"download_dir": tmp_dir})
            try:
                job = DownloadJob(
                    "https://example.com/retry.zip",
                    tmp_dir,
                    options={
                        "_fallback_proxy_tried": True,
                        "_use_fallback_proxy": True,
                        "_fallback_proxy_applied": True,
                        "proxy": "socks5h://warp:1080",
                    },
                )
                job.status = "failed"
                dm.jobs[job.id] = job
                with patch.object(dm.queue, "put"):
                    self.assertTrue(dm.retry_job(job.id))
                self.assertNotIn("_fallback_proxy_tried", job.options)
                self.assertNotIn("_use_fallback_proxy", job.options)
                self.assertNotIn("_fallback_proxy_applied", job.options)
                self.assertNotIn("proxy", job.options)
            finally:
                dm.stop()

            # outbound_proxy_mode 키가 없는 구버전 settings.json 로드 시 'on_failure' 기본값 유지(상시 프록시 오적용 방지)
            legacy_cfg = Path(tmp_dir) / "legacy_settings.json"
            legacy_cfg.write_text(
                _json.dumps(
                    {
                        "outbound_proxy_enabled": True,
                        "outbound_proxy": "socks5h://127.0.0.1:40000",
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(config_module, "CONFIG_FILE", legacy_cfg):
                loaded = config_module.load_settings()
                self.assertEqual(loaded["outbound_proxy_mode"], "on_failure")
                self.assertEqual(config_module.get_active_always_proxy(loaded), "")
                self.assertEqual(
                    config_module.get_fallback_proxy(loaded),
                    "socks5h://127.0.0.1:40000",
                )

    def test_add_url_and_legacy_jobs_do_not_pin_stale_global_settings(self):
        import tempfile
        from downloader.manager import DownloadJob, DownloadManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            live_settings = {
                "download_dir": tmp_dir,
                "terabox_mode": "save",
                "terabox_cookie": "ndus=old_cookie_value_12345",
                "outbound_proxy_mode": "always",
                "outbound_proxy": "socks5h://127.0.0.1:40000",
                "auth_password": "hashed_secret_password",
                "secret_key": "super_secret_key",
            }
            dm = DownloadManager(settings_getter=lambda: dict(live_settings))
            try:
                with patch.object(dm.queue, "put"):
                    job = dm.add_url("https://1024terabox.com/s/1testpin")
                assert job is not None
                # add_url()은 전역 설정을 job.options에 복사하지 않아야 함
                self.assertNotIn("terabox_cookie", job.options)
                self.assertNotIn("terabox_mode", job.options)
                self.assertNotIn("outbound_proxy_mode", job.options)
                self.assertNotIn("auth_password", job.options)
                self.assertNotIn("secret_key", job.options)

                # 구버전 jobs.json 스냅샷 복원 시에도 박제된 전역 설정 키가 자동 제거되어야 함
                legacy_restored = DownloadJob.from_storage_dict(
                    {
                        "id": "legacy-job-1",
                        "original_url": "https://1024terabox.com/s/1legacy",
                        "download_dir": tmp_dir,
                        "status": "failed",
                        "options": {
                            **live_settings,
                            "subfolder": "my_custom_folder",
                            "password": "dao5",
                            "group_id": "legacy-job-1",
                        },
                    }
                )
                self.assertNotIn("terabox_cookie", legacy_restored.options)
                self.assertNotIn("terabox_mode", legacy_restored.options)
                self.assertNotIn("outbound_proxy_mode", legacy_restored.options)
                self.assertNotIn("auth_password", legacy_restored.options)
                self.assertEqual(legacy_restored.options.get("subfolder"), "my_custom_folder")
                self.assertEqual(legacy_restored.options.get("password"), "dao5")
            finally:
                dm.stop()

    def test_gdrive_quota_probe_surfaces_oauth_error_and_ignores_empty_option_tokens(self):
        """Google Drive 사전 프로브 중 OAuth API 오류(RuntimeError 등)를 삼키지 않고 전달하며, 빈 옵션 토큰이 설정 토큰을 덮어쓰지 않아야 함."""
        from downloader.resolvers.gdrive import GoogleDriveResolver

        resolver = GoogleDriveResolver()
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = None
        fake_session.headers = {}
        fake_session.cookies = MagicMock()
        fake_session.cookies.items.return_value = []

        view_resp = MagicMock(
            status_code=200,
            text="<html><title>game.xdelta - Google Drive</title></html>",
            headers={"Content-Type": "text/html"},
        )
        warn_resp = MagicMock(
            status_code=200,
            url="https://drive.usercontent.google.com/download?id=1pO1qNI7_HlVJUr_6NaX8VjzdoJoz0cNY&export=download",
            headers={"Content-Type": "text/html; charset=utf-8"},
            text=(
                '<form id="download-form" action="https://drive.usercontent.google.com/download">'
                '<input name="id" value="1pO1qNI7_HlVJUr_6NaX8VjzdoJoz0cNY">'
                '<input name="export" value="download">'
                '<input name="confirm" value="t">'
                '<input name="uuid" value="u-1234">'
                "</form>"
            ),
        )
        warn_resp.__enter__.return_value = warn_resp
        warn_resp.__exit__.return_value = None

        quota_resp = MagicMock(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            text="<html><body>Sorry, you can't view or download this file at this time. Too many users have viewed or downloaded this file recently.</body></html>",
        )
        fake_session.get.side_effect = [view_resp, warn_resp, quota_resp]

        with (
            patch("downloader.resolvers.gdrive.requests.Session", return_value=fake_session),
            patch(
                "config.load_settings",
                return_value={
                    "gdrive_client_id": "cid-123",
                    "gdrive_client_secret": "csec-123",
                    "gdrive_refresh_token": "rtok-valid",
                    "gdrive_auto_copy_on_quota": True,
                },
            ),
            patch(
                "downloader.gdrive_api.get_access_token",
                side_effect=RuntimeError("Google Access Token 갱신 실패: invalid_client"),
            ) as mock_token,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                resolver.resolve(
                    "https://drive.google.com/file/d/1pO1qNI7_HlVJUr_6NaX8VjzdoJoz0cNY/view",
                    options={"gdrive_refresh_token": ""},
                )
            self.assertIn("invalid_client", str(ctx.exception))
            mock_token.assert_called_once_with("cid-123", "csec-123", "rtok-valid")

    def test_manager_runtime_gdrive_quota_fallback_copies_and_cleans_up(self):
        """전송 단계에서 Google Drive 할당량 초과 예외가 발생해도 Manager가 OAuth 임시 사본 다운로드로 자동 전환하고 완료 후 사본을 정리해야 함."""
        import os
        import time

        from downloader.manager import DownloadManager

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
            calls: list[str] = []
            cleaned_ids: list[str] = []

            class FakeGDriveTask:
                def __init__(self, url, dest_dir, filename="", headers=None, **kwargs):
                    self.url = url
                    self.dest_dir = dest_dir
                    self.filename = filename or "patch.xdelta"
                    self.headers = headers or {}
                    self._is_stopped = False

                def run(self):
                    calls.append(self.url)
                    if "googleapis.com" not in self.url:
                        raise PermissionError(
                            "Google Drive 일일 다운로드 할당량(24시간)이 초과되어 현재 직접 다운로드할 수 없습니다."
                        )
                    out_path = os.path.join(self.dest_dir, self.filename)
                    with open(out_path, "wb") as fp:
                        fp.write(b"xdelta-ok")
                    return {
                        "status": "completed",
                        "file_path": out_path,
                        "filename": self.filename,
                        "total_bytes": 9,
                        "downloaded_bytes": 9,
                    }

                def pause(self):
                    pass

                def stop(self):
                    self._is_stopped = True

            settings = {
                "download_dir": tmp_dir,
                "max_concurrent_downloads": 1,
                "auto_subfolder": False,
                "check_duplicate_url": False,
                "capture_source_page": False,
                "save_source_url_link": False,
                "gdrive_client_id": "cid-1",
                "gdrive_client_secret": "csec-1",
                "gdrive_refresh_token": "rtok-1",
                "gdrive_auto_copy_on_quota": True,
                "gdrive_delete_temp_copy": True,
            }

            initial_resolved = {
                "url": "https://drive.usercontent.google.com/download?id=1pO1qNI7_HlVJUr_6NaX8VjzdoJoz0cNY&export=download&confirm=t",
                "filename": "patch.xdelta",
                "referer": "https://drive.google.com/file/d/1pO1qNI7_HlVJUr_6NaX8VjzdoJoz0cNY/view",
                "source_service": "Google Drive",
                "source_page_url": "https://cafe.naver.com/py2jin/14617",
            }
            api_copy_resolved = {
                "url": "https://www.googleapis.com/drive/v3/files/TEMP_COPY_999?alt=media&acknowledgeAbuse=true&supportsAllDrives=true",
                "filename": "patch.xdelta",
                "headers": {"Authorization": "Bearer fake-token"},
                "cookies": "",
                "referer": "https://drive.google.com/file/d/1pO1qNI7_HlVJUr_6NaX8VjzdoJoz0cNY/view",
                "source_service": "Google Drive (API 사본)",
                "gdrive_temp_copy_id": "TEMP_COPY_999",
            }

            with (
                patch("downloader.manager.DownloadTask", FakeGDriveTask),
                patch(
                    "downloader.manager.default_dispatcher.resolve",
                    return_value=initial_resolved,
                ),
                patch(
                    "downloader.resolvers.gdrive.GoogleDriveResolver._try_resolve_via_official_api",
                    return_value=api_copy_resolved,
                ) as mock_api_copy,
            ):
                dm = DownloadManager(settings_getter=lambda: dict(settings))
                dm._start_workers()
                try:
                    with patch.object(
                        dm,
                        "_cleanup_gdrive_temp_copy_async",
                        side_effect=lambda copy_id: (
                            cleaned_ids.append(copy_id) if copy_id else None
                        ),
                    ):
                        job = dm.add_url("https://cafe.naver.com/py2jin/14617")
                        assert job is not None
                        deadline = time.time() + 10
                        while time.time() < deadline:
                            if job.status in ("completed", "failed"):
                                break
                            time.sleep(0.05)
                    self.assertEqual(job.status, "completed", job.error_message)
                    self.assertEqual(len(calls), 2)
                    self.assertIn("drive.usercontent.google.com", calls[0])
                    self.assertIn("googleapis.com/drive/v3/files/TEMP_COPY_999", calls[1])
                    self.assertEqual(job.service_name, "Google Drive (API 사본)")
                    mock_api_copy.assert_called_once()
                    self.assertEqual(cleaned_ids, ["TEMP_COPY_999"])
                finally:
                    dm.stop()

    def test_global_allow_html_downloads_setting_propagates_to_transfer_policy(self):
        """전역 설정 allow_html_downloads가 설정 직렬화·검증 및 HttpTransferPolicy에 반영되어야 함."""
        import config as cfg
        from downloader.manager import DownloadJob
        from downloader.transfer_policy import HttpTransferPolicy

        self.assertFalse(cfg.DEFAULT_SETTINGS["allow_html_downloads"])
        pub_off = cfg.serialize_public_settings(dict(cfg.DEFAULT_SETTINGS))
        self.assertFalse(pub_off["allow_html_downloads"])
        pub_on = cfg.serialize_public_settings(
            {**cfg.DEFAULT_SETTINGS, "allow_html_downloads": True}
        )
        self.assertTrue(pub_on["allow_html_downloads"])

        with self.assertRaises(ValueError):
            cfg.validate_settings(
                {**cfg.DEFAULT_SETTINGS, "allow_html_downloads": "yes"}
            )

        job = DownloadJob(
            url="https://example.com/patcher.html",
            download_dir="downloads",
        )
        job.resolved_url = "https://example.com/patcher.html"
        job.filename = "PS1_Patcher.html"

        pol_off = HttpTransferPolicy.from_job(
            job, {}, {**cfg.DEFAULT_SETTINGS, "allow_html_downloads": False}
        )
        self.assertFalse(pol_off.request_kwargs["allow_html"])

        pol_on = HttpTransferPolicy.from_job(
            job, {}, {**cfg.DEFAULT_SETTINGS, "allow_html_downloads": True}
        )
        self.assertTrue(pol_on.request_kwargs["allow_html"])

    def test_url_trailing_prose_trim_and_webpage_reference_filtering(self):
        """네이버 카페 자동링크 %C2%A0·짝 없는 괄호/조사 정제, 비-ASCII Referer 인코딩 및 참고 링크 필터링 검증."""
        from downloader.resolvers.github import GitHubResolver
        from downloader.resolvers.webpage import WebPageResolver
        from downloader.url_helper import clean_url, trim_url_trailing_prose

        # 1. %29%EB%A5%BC%C2%A0... 및 )를 정제 + 균형 괄호 보존
        broken_href = (
            "https://github.com/PCSX2/pcsx2_patches/blob/main/patches/"
            "SLUS-20336_015CB6F4.pnach%29%EB%A5%BC%C2%A0%EC%B0%B8%EA%B3%A0%ED%96%88%EC%8A%B5%EB%8B%88%EB%8B%A4."
        )
        broken_text = (
            "https://github.com/PCSX2/pcsx2_patches/blob/main/patches/"
            "SLUS-20336_015CB6F4.pnach)를"
        )
        expected_clean = (
            "https://github.com/PCSX2/pcsx2_patches/blob/main/patches/"
            "SLUS-20336_015CB6F4.pnach"
        )
        self.assertEqual(trim_url_trailing_prose(broken_href), expected_clean)
        self.assertEqual(trim_url_trailing_prose(broken_text), expected_clean)
        self.assertEqual(clean_url(broken_href), expected_clean)
        self.assertEqual(clean_url(broken_text), expected_clean)

        balanced_url = "https://example.com/files/Game_(Japan)_(Rev_1).zip"
        self.assertEqual(trim_url_trailing_prose(balanced_url), balanced_url)
        self.assertEqual(
            trim_url_trailing_prose(f"{balanced_url})를"),
            balanced_url,
        )

        # 2. GitHubResolver Referer 비-ASCII 문자 latin-1 안전 인코딩
        gh_res = GitHubResolver()._build_direct_result(
            "https://raw.githubusercontent.com/o/r/main/a.pnach",
            "a.pnach",
            repo="r",
            referer="https://github.com/o/r/blob/main/한글파일.pnach",
        )
        gh_res["headers"]["Referer"].encode("latin-1")

        # 3. 주요 클라우드 링크(Google Drive)가 있는 게시글에서는 참고 인용 링크(.pnach / .pdf) 제외
        sample_html = f"""
        <html><body><article>
          <h1>스파이더맨 한글패치</h1>
          <p>(<a href="{broken_href}">{broken_text}</a>)를 참고했습니다. 이 누적판에는 보정을 추가했습니다.</p>
          <p>(<a href="https://manuals.plus/m/abc123.pdf%29.%C2%A0%EC%84%A4%EB%AA%85">https://manuals.plus/m/abc123.pdf</a>). 메뉴 설명을 참고하고 대조했습니다.</p>
          <p><a href="https://drive.google.com/file/d/1h29jqeLV0gylbzsX12POvQWunJbeLVCX/view?usp=sharing">SpiderMan_KO_R20.zip</a></p>
        </article></body></html>
        """
        _, cands = WebPageResolver().extract_candidates_from_html(
            sample_html, "https://cafe.naver.com/py2jin/14436"
        )
        self.assertEqual(len(cands), 1)
        self.assertEqual(
            cands[0]["url"],
            "https://drive.google.com/file/d/1h29jqeLV0gylbzsX12POvQWunJbeLVCX/view?usp=sharing",
        )

        # 4. 다른 주요 클라우드 링크가 없을 때는 정제된 단일 .pnach 링크를 중복 없이 정상 추출
        only_ref_html = f"""
        <html><body><article>
          <h1>와이드스크린 패치</h1>
          <p>(<a href="{broken_href}">{broken_text}</a>)를 참고했습니다.</p>
        </article></body></html>
        """
        _, cands_only = WebPageResolver().extract_candidates_from_html(
            only_ref_html, "https://cafe.naver.com/py2jin/99999"
        )
        self.assertEqual(len(cands_only), 1)
        self.assertEqual(cands_only[0]["url"], expected_clean)

    def test_webpage_resolver_delegates_direct_txt_and_non_html_files(self):
        """github.io 등의 .txt/.pnach 직접 파일은 WebPageResolver가 가로채지 않고 DirectLinkResolver로 넘겨야 하며, 확장자 없는 non-HTML 응답도 직링크로 반환해야 함."""
        from downloader.resolvers.dispatcher import default_dispatcher
        from downloader.resolvers.webpage import WebPageResolver

        wp = WebPageResolver()
        txt_url = "https://nyangpunch123.github.io/super-hero-sakusen-korean-patch/readme-09-dialogue.txt"
        self.assertFalse(wp.can_handle(txt_url))
        self.assertFalse(wp.can_handle("https://example.github.io/patches/SLUS-20336.pnach"))
        self.assertTrue(wp.can_handle("https://nyangpunch123.github.io/super-hero-sakusen-korean-patch/"))

        matched = next(
            (r.name for r in default_dispatcher.resolvers if r.can_handle(txt_url)),
            None,
        )
        self.assertEqual(matched, "Direct Link")

        # 확장자가 없는 URL이 text/plain을 반환해도 WebPageResolver.resolve()가 직링크로 안전하게 반환해야 함
        fake_resp = MagicMock(
            status_code=200,
            ok=True,
            url="https://example.github.io/project/readme",
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Content-Length": "1234",
            },
            text="Korean patch readme text",
        )
        fake_resp.raise_for_status.return_value = None
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = None
        fake_session.headers = {}
        fake_session.get.return_value = fake_resp

        with patch("downloader.resolvers.webpage.requests.Session", return_value=fake_session):
            res = wp.resolve("https://example.github.io/project/readme")
        self.assertEqual(res["url"], "https://example.github.io/project/readme")
        self.assertEqual(res["source_service"], "Direct")
        self.assertEqual(res["size"], 1234)


class WatcherBrowserScanTests(unittest.TestCase):
    def test_browser_board_match_scan_and_process_post_end_to_end(self):
        """브라우저 보조 게시판 매칭(활성/특이도), 목록 스캔, 게시글 처리(no_links/success), 기준점/상태 갱신 통합 검증."""
        from downloader.watcher_plugins import WatcherPluginManager

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            plugins_dir = td_path / "plugins"
            state_dir = td_path / "state"
            templates_dir = td_path / "templates"
            cfg_file = td_path / "plugins_config.json"
            plugins_dir.mkdir()
            state_dir.mkdir()
            templates_dir.mkdir()

            manifest_rec = {
                "id": "dc_rec",
                "name": "DC 개념글",
                "version": "1.0.0",
                "fetch": {"url": "{{board_url}}"},
                "list": {
                    "parser": "html",
                    "item_selector": "tr.ub-content.us-post",
                    "id_attr": "data-no",
                    "link_selector": "td.gall_tit a",
                    "title_selector": "td.gall_tit a",
                    "category_selector": "td.gall_subject",
                    "notice_categories": ["공지"],
                },
                "detail": {
                    "parser": "html",
                    "content_selector": ".writing_view_box",
                    "decode_base64": True,
                    "unshorten_urls": False,
                },
                "settings_schema": [
                    {"key": "board_url", "type": "url", "default": "https://gall.dcinside.com/mgallery/board/lists/?id=retrogame&exception_mode=recommend"},
                    {"key": "base_subfolder", "type": "text", "default": "DC"},
                    {"key": "subfolder", "type": "checkbox", "default": True},
                    {"key": "exclude_keywords", "type": "text", "default": "질문"},
                ],
            }
            manifest_all = dict(manifest_rec, id="dc_all", name="DC 전체글")
            manifest_all["settings_schema"] = [
                {"key": "board_url", "type": "url", "default": "https://gall.dcinside.com/mgallery/board/lists/?id=retrogame"},
            ]
            (plugins_dir / "dc_rec.json").write_text(json.dumps(manifest_rec), encoding="utf-8")
            (plugins_dir / "dc_all.json").write_text(json.dumps(manifest_all), encoding="utf-8")
            cfg_file.write_text(
                json.dumps(
                    {
                        "_migrated_legacy_kone": True,
                        "dc_rec": {
                            "enabled": True,
                            "board_url": "https://gall.dcinside.com/mgallery/board/lists/?id=retrogame&exception_mode=recommend",
                            "base_subfolder": "DC",
                            "subfolder": True,
                            "exclude_keywords": "질문",
                        },
                        "dc_all": {
                            "enabled": False,
                            "board_url": "https://gall.dcinside.com/mgallery/board/lists/?id=retrogame",
                        },
                    }
                ),
                encoding="utf-8",
            )

            mock_dm = MagicMock()
            mock_dm.jobs = {}
            mock_dm.add_urls.return_value = [MagicMock(id="job-1")]

            mgr = WatcherPluginManager(
                download_manager=mock_dm,
                settings_getter=lambda: {},
                plugins_dir=plugins_dir,
                state_dir=state_dir,
                config_file=cfg_file,
                templates_dir=templates_dir,
            )

            # 1. 활성화 여부 필터링: 비활성 dc_all은 전체글 URL에서도 매칭되지 않아야 함
            self.assertEqual(
                mgr.find_matching_board_plugins("https://gall.dcinside.com/mgallery/board/lists/?id=retrogame"),
                [],
            )
            matched_rec = mgr.find_matching_board_plugins(
                "https://gall.dcinside.com/mgallery/board/lists/?id=retrogame&exception_mode=recommend&page=2"
            )
            self.assertEqual([m["id"] for m in matched_rec], ["dc_rec"])

            # 2. 게시판 목록 HTML 스캔: 공지/블랙리스트 제외
            board_html = """
            <table>
              <tr class="ub-content us-post" data-no="999"><td class="gall_subject">공지</td><td class="gall_tit"><a href="/mgallery/board/view/?id=retrogame&no=999">공지글</a></td></tr>
              <tr class="ub-content us-post" data-no="202"><td class="gall_subject">정보</td><td class="gall_tit"><a href="/mgallery/board/view/?id=retrogame&no=202">한글패치 배포</a></td></tr>
              <tr class="ub-content us-post" data-no="201"><td class="gall_subject">질문</td><td class="gall_tit"><a href="/mgallery/board/view/?id=retrogame&no=201">질문 있어요</a></td></tr>
              <tr class="ub-content us-post" data-no="200"><td class="gall_subject">일반</td><td class="gall_tit"><a href="/mgallery/board/view/?id=retrogame&no=200">잡담글</a></td></tr>
            </table>
            """
            scan_res = mgr.scan_board_page_html(
                url="https://gall.dcinside.com/mgallery/board/lists/?id=retrogame&exception_mode=recommend",
                page_html=board_html,
                plugin_id="dc_rec",
            )
            self.assertTrue(scan_res["success"])
            self.assertEqual([p["id"] for p in scan_res["new_posts"]], ["202", "200"])
            self.assertEqual(scan_res["filtered_count"], 1)

            # 3. 일반 게시글(링크 없음) 처리: no_links 기록 + 기준점 갱신 + 다운로드 큐 미추가
            res_200 = mgr.process_board_post_html(
                plugin_id="dc_rec",
                post_url="https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=200",
                page_html='<div class="writing_view_box">그냥 잡담입니다</div>',
                post_title="잡담글",
                post_id="200",
                category="일반",
            )
            self.assertTrue(res_200["success"])
            self.assertEqual(res_200["status"], "no_links")
            self.assertEqual(mock_dm.add_urls.call_count, 0)

            # 4. 다운로드 링크 게시글 처리: is_auto=True 추가 + 기준점이 202로 전진
            res_202 = mgr.process_board_post_html(
                plugin_id="dc_rec",
                post_url="https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=202",
                page_html='<div class="writing_view_box">https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/view</div>',
                post_title="한글패치 배포",
                post_id="202",
                category="정보",
            )
            self.assertTrue(res_202["success"])
            self.assertEqual(res_202["status"], "success")
            self.assertEqual(mock_dm.add_urls.call_count, 1)
            self.assertTrue(mock_dm.add_urls.call_args.kwargs.get("is_auto"))

            inst = mgr.get_instance("dc_rec")
            st = inst.get_status()
            self.assertEqual(st["last_checked_post"]["id"], "202")
            self.assertEqual(st["last_status"]["status"], "ok")
            self.assertEqual(st["summary_counts"]["downloaded"], 1)
            self.assertEqual(st["summary_counts"]["no_links"], 1)

            # 5. 같은 게시판 재스캔 시 새 글 0건
            scan_res2 = mgr.scan_board_page_html(
                url="https://gall.dcinside.com/mgallery/board/lists/?id=retrogame&exception_mode=recommend",
                page_html=board_html,
                plugin_id="dc_rec",
            )
            self.assertEqual(scan_res2["new_posts"], [])
            self.assertEqual(scan_res2["seen_count"], 2)

    def test_ignored_urls_filters_font_repos_and_domains(self):
        """ignored_urls 설정에 등록된 저장소/도메인은 is_ignored_url 및 자동 추출에서 제외되어야 함."""
        from downloader.url_helper import is_ignored_url

        rules = """
        # 폰트 라이선스 저장소 무시
        github.com/orioncactus/pretendard
        https://github.com/notofonts/noto-cjk/
        fonts.google.com
        """
        self.assertTrue(is_ignored_url("https://github.com/orioncactus/pretendard", rules))
        self.assertTrue(is_ignored_url("https://github.com/orioncactus/pretendard/releases/tag/v1.3.9", rules))
        self.assertTrue(is_ignored_url("https://www.github.com/notofonts/noto-cjk/releases", rules))
        self.assertTrue(is_ignored_url("https://fonts.google.com/specimen/Noto+Sans+KR", rules))
        self.assertFalse(is_ignored_url("https://github.com/orioncactus/pretendard-other", rules))
        self.assertFalse(is_ignored_url("https://github.com/someone/game-kr-patch/releases", rules))


if __name__ == "__main__":
    unittest.main()

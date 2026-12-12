"""TeraBox 중첩 폴더 재귀 해석 및 하위 폴더 구조 보존 회귀 테스트."""

import os
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from downloader.manager import DownloadManager
from downloader.resolvers.terabox import TeraBoxResolver


def _make_response(
    *,
    url: str = "https://www.1024tera.com/sharing/init?surl=abc123",
    text: str = "",
    json_data: dict | None = None,
    status_code: int = 200,
    content_type: str = "text/html; charset=utf-8",
) -> MagicMock:
    resp = MagicMock()
    resp.url = url
    resp.status_code = status_code
    resp.ok = 200 <= status_code < 400
    resp.text = text
    resp.headers = {"Content-Type": content_type}
    resp.raise_for_status.return_value = None
    if json_data is not None:
        resp.json.return_value = json_data
    return resp


class TestTeraBoxNestedFolders(unittest.TestCase):
    """TeraBox 다단계 중첩 공유 폴더 재귀 탐색 및 상대 경로 보존 검증."""

    def test_recursive_nested_folders_direct_download(self):
        """2단계 중첩 폴더(루트 -> 하위 폴더 2개 -> 동일 파일명 포함 파일들) 직다운로드 해석 검증."""
        resolver = TeraBoxResolver()
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = None
        fake_session.headers = {}
        fake_session.cookies = MagicMock()
        fake_session.cookies.get_dict.return_value = {"ndus": "0123456789abcdef"}

        init_html = '<html><script>var x = "fn%28%22ABCDEF123456%22%29";</script></html>'

        def fake_get(url, params=None, headers=None, **kwargs):
            if "/share/list" not in url:
                return _make_response(
                    url="https://www.1024tera.com/sharing/init?surl=abc123",
                    text=init_html,
                )
            p = params or {}
            if p.get("root") == "1":
                return _make_response(
                    url=url,
                    content_type="application/json",
                    json_data={
                        "errno": 0,
                        "share_id": 111,
                        "uk": 222,
                        "list": [
                            {
                                "server_filename": "PackRoot",
                                "isdir": "1",
                                "size": "0",
                                "path": "/shared/PackRoot",
                                "fs_id": "1000",
                            }
                        ],
                    },
                )
            dir_path = p.get("dir", "")
            if dir_path == "/shared/PackRoot":
                return _make_response(
                    url=url,
                    content_type="application/json",
                    json_data={
                        "errno": 0,
                        "list": [
                            {
                                "server_filename": "Game A",
                                "isdir": "1",
                                "size": "0",
                                "path": "/shared/PackRoot/Game A",
                                "fs_id": "1001",
                            },
                            {
                                "server_filename": "Game B",
                                "isdir": "1",
                                "size": "0",
                                "path": "/shared/PackRoot/Game B",
                                "fs_id": "1002",
                            },
                        ],
                    },
                )
            if dir_path == "/shared/PackRoot/Game A":
                return _make_response(
                    url=url,
                    content_type="application/json",
                    json_data={
                        "errno": 0,
                        "list": [
                            {
                                "server_filename": "readme.txt",
                                "isdir": "0",
                                "size": "120",
                                "fs_id": "2001",
                                "dlink": "https://d.1024tera.com/file/aaa?fid=2001",
                            },
                            {
                                "server_filename": "game_a.zip",
                                "isdir": "0",
                                "size": "5000",
                                "fs_id": "2002",
                                "dlink": "https://d.1024tera.com/file/aab?fid=2002",
                            },
                        ],
                    },
                )
            if dir_path == "/shared/PackRoot/Game B":
                return _make_response(
                    url=url,
                    content_type="application/json",
                    json_data={
                        "errno": 0,
                        "list": [
                            {
                                "server_filename": "readme.txt",
                                "isdir": "0",
                                "size": "150",
                                "fs_id": "3001",
                                "dlink": "https://d.1024tera.com/file/bbb?fid=3001",
                            },
                            {
                                "server_filename": "game_b.zip",
                                "isdir": "0",
                                "size": "8000",
                                "fs_id": "3002",
                                "dlink": "https://d.1024tera.com/file/bbc?fid=3002",
                            },
                        ],
                    },
                )
            return _make_response(
                url=url, content_type="application/json", json_data={"errno": 0, "list": []}
            )

        fake_session.get.side_effect = fake_get
        fake_session.post.return_value = _make_response(
            url="https://www.1024tera.com/share/verify?surl=abc123",
            content_type="application/json",
            json_data={"errno": 0, "randsk": "MOCK_RANDSK"},
        )

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=fake_session
        ):
            res = resolver.resolve(
                "https://1024terabox.com/s/1abc123?pwd=dao5",
                options={"terabox_mode": "download", "terabox_cookie": "ndus=0123456789abcdef"},
            )

        self.assertEqual(res["subfolder"], "PackRoot")
        self.assertEqual(res["article_title"], "PackRoot")
        self.assertEqual(res["filename"], "readme.txt")
        self.assertEqual(res["rel_dir"], "Game A")
        self.assertEqual(res["url"], "https://d.1024tera.com/file/aaa?fid=2001")
        self.assertEqual(len(res["files"]), 4)
        self.assertEqual(
            [(f["rel_dir"], f["name"]) for f in res["files"]],
            [
                ("Game A", "readme.txt"),
                ("Game A", "game_a.zip"),
                ("Game B", "readme.txt"),
                ("Game B", "game_b.zip"),
            ],
        )

    def test_cloud_save_mode_transfers_root_folder_without_recursion(self):
        """클라우드 저장(save) 모드에서는 하위 폴더 재귀 탐색 없이 루트 폴더 fs_id를 그대로 전송해야 함."""
        resolver = TeraBoxResolver()
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = None
        fake_session.headers = {}
        fake_session.cookies = MagicMock()
        fake_session.cookies.get_dict.return_value = {"ndus": "0123456789abcdef"}

        list_calls: list[dict] = []

        def fake_get(url, params=None, headers=None, **kwargs):
            if "/share/list" not in url:
                return _make_response(
                    url="https://www.1024tera.com/sharing/link?surl=abc123",
                    text='<html>fn%28%22ABCDEF123456%22%29</html>',
                )
            list_calls.append(dict(params or {}))
            return _make_response(
                url=url,
                content_type="application/json",
                json_data={
                    "errno": 0,
                    "share_id": 111,
                    "uk": 222,
                    "list": [
                        {
                            "server_filename": "PackRoot",
                            "isdir": "1",
                            "size": "0",
                            "path": "/shared/PackRoot",
                            "fs_id": "9999",
                        }
                    ],
                },
            )

        fake_session.get.side_effect = fake_get
        fake_session.post.return_value = _make_response(
            url="https://www.1024tera.com/share/transfer",
            content_type="application/json",
            json_data={"errno": 0},
        )

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=fake_session
        ):
            res = resolver.resolve(
                "https://1024terabox.com/s/1abc123",
                options={
                    "terabox_mode": "save",
                    "terabox_cookie": "ndus=0123456789abcdef",
                },
            )

        self.assertTrue(res["is_cloud_transfer"])
        self.assertEqual(len(list_calls), 1)
        self.assertEqual(list_calls[0].get("root"), "1")

    def test_empty_nested_folder_raises_file_not_found(self):
        """하위 폴더에 실제 파일이 전혀 없는 경우 FileNotFoundError를 발생시켜야 함."""
        resolver = TeraBoxResolver()
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = None
        fake_session.headers = {}
        fake_session.cookies = MagicMock()
        fake_session.cookies.get_dict.return_value = {}

        def fake_get(url, params=None, headers=None, **kwargs):
            if "/share/list" not in url:
                return _make_response(
                    url="https://www.1024tera.com/sharing/link?surl=empty1",
                    text='<html>fn%28%22ABCDEF123456%22%29</html>',
                )
            p = params or {}
            if p.get("root") == "1":
                return _make_response(
                    url=url,
                    content_type="application/json",
                    json_data={
                        "errno": 0,
                        "list": [
                            {
                                "server_filename": "EmptyDir",
                                "isdir": "1",
                                "size": "0",
                                "path": "/EmptyDir",
                                "fs_id": "1",
                            }
                        ],
                    },
                )
            return _make_response(
                url=url, content_type="application/json", json_data={"errno": 0, "list": []}
            )

        fake_session.get.side_effect = fake_get

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=fake_session
        ):
            with self.assertRaises(FileNotFoundError):
                resolver.resolve(
                    "https://1024terabox.com/s/1empty1",
                    options={"terabox_mode": "download", "terabox_cookie": ""},
                )

    def test_manager_preserves_rel_dir_and_same_names_in_different_subfolders(self):
        """다른 rel_dir에 있는 동일 파일명(readme.txt)은 중복 제외하지 않고 각 하위 폴더에 저장해야 함."""
        with tempfile.TemporaryDirectory() as tmpdir:
            saved_rel_paths: list[str] = []

            class FakeTask:
                def __init__(self, url, dest_dir, filename="", **kwargs):
                    self.url = url
                    self.dest_dir = dest_dir
                    self.filename = filename

                def run(self):
                    os.makedirs(self.dest_dir, exist_ok=True)
                    path = os.path.join(self.dest_dir, self.filename or "file.bin")
                    with open(path, "wb") as fp:
                        fp.write(b"ok")
                    saved_rel_paths.append(
                        os.path.relpath(path, tmpdir).replace("\\", "/")
                    )
                    return {
                        "status": "completed",
                        "file_path": path,
                        "filename": os.path.basename(path),
                        "total_bytes": 2,
                        "downloaded_bytes": 2,
                    }

                def pause(self):
                    pass

                def stop(self):
                    pass

            resolved_payload = {
                "url": "https://d.1024tera.com/file/aaa?fid=1",
                "filename": "readme.txt",
                "subfolder": "PackRoot",
                "article_title": "PackRoot",
                "rel_dir": "Game A",
                "source_service": "TeraBox",
                "files": [
                    {
                        "url": "https://d.1024tera.com/file/aaa?fid=1",
                        "name": "readme.txt",
                        "size": 100,
                        "rel_dir": "Game A",
                    },
                    {
                        # 동일 폴더(Game A) 내 동일 파일명은 여전히 중복 제거되어야 함
                        "url": "https://d.1024tera.com/file/aaa_dup?fid=9",
                        "name": "readme.txt",
                        "size": 100,
                        "rel_dir": "Game A",
                    },
                    {
                        # 다른 폴더(Game B) 내 동일 파일명은 유지되어야 함
                        "url": "https://d.1024tera.com/file/bbb?fid=2",
                        "name": "readme.txt",
                        "size": 120,
                        "rel_dir": "Game B",
                    },
                    {
                        # 경로 탈출 세그먼트(..)는 안전하게 무시되어야 함
                        "url": "https://d.1024tera.com/file/ccc?fid=3",
                        "name": "safe.bin",
                        "size": 200,
                        "rel_dir": "../../Game C",
                    },
                ],
            }

            settings = {
                "download_dir": tmpdir,
                "max_concurrent_downloads": 2,
                "auto_subfolder": True,
                "subfolder_rule": "package_or_title",
                "check_duplicate_url": True,
                "capture_source_page": False,
                "save_source_url_link": False,
            }

            with patch("downloader.manager.DownloadTask", FakeTask), patch(
                "downloader.manager.default_dispatcher.resolve",
                return_value=resolved_payload,
            ):
                mgr = DownloadManager(lambda: settings)
                mgr._start_workers()
                try:
                    job = mgr.add_url("https://1024terabox.com/s/1abc123")
                    self.assertIsNotNone(job)
                    deadline = time.time() + 10
                    while time.time() < deadline:
                        jobs = list(mgr.jobs.values())
                        if len(jobs) == 3 and all(j.status == "completed" for j in jobs):
                            break
                        time.sleep(0.05)
                    jobs = list(mgr.jobs.values())
                    self.assertEqual(len(jobs), 3)
                    self.assertEqual(
                        len({j.options.get("group_id") for j in jobs}), 1
                    )
                    self.assertEqual(
                        sorted(saved_rel_paths),
                        [
                            "PackRoot/Game A/readme.txt",
                            "PackRoot/Game B/readme.txt",
                            "PackRoot/Game C/safe.bin",
                        ],
                    )
                finally:
                    mgr.stop()

    def test_dragdrop_captcha_460030_reports_clear_permission_error(self):
        """테라박스 errno 460030(dragdrop) 응답 시 '파일 없음'이 아닌 명확한 보안 인증 안내를 반환해야 함."""
        resolver = TeraBoxResolver()
        fake_session = MagicMock()
        fake_session.__enter__.return_value = fake_session
        fake_session.__exit__.return_value = None
        fake_session.headers = {}
        fake_session.cookies = MagicMock()
        fake_session.cookies.get_dict.return_value = {}

        def fake_get(url, params=None, headers=None, **kwargs):
            if "/share/list" not in url:
                return _make_response(
                    url="https://www.1024tera.com/sharing/link?surl=cap123",
                    text='<html>fn%28%22ABCDEF123456%22%29</html>',
                )
            return _make_response(
                url=url,
                content_type="application/json",
                json_data={"errno": 460030, "errmsg": "dragdrop"},
            )

        fake_session.get.side_effect = fake_get

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=fake_session
        ):
            with self.assertRaises(PermissionError) as ctx:
                resolver.resolve(
                    "https://1024terabox.com/s/1cap123",
                    options={
                        "terabox_mode": "download",
                        "terabox_cookie": "ndus=0123456789abcdef",
                    },
                )
            self.assertIn("460030", str(ctx.exception))
            self.assertIn("dragdrop", str(ctx.exception))

    def test_download_mode_uses_configured_ndus_directly_in_single_session(self):
        """PC 직다운로드 모드에서도 등록된 ndus 쿠키가 있으면 v0.2.0과 동일하게 단일 세션에 즉시 적용해야 함."""
        resolver = TeraBoxResolver()
        cookies_set: dict[str, str] = {}

        sess = MagicMock()
        sess.__enter__.return_value = sess
        sess.__exit__.return_value = None
        sess.headers = {}
        sess.cookies = MagicMock()
        sess.cookies.set.side_effect = lambda k, v, **kwargs: cookies_set.__setitem__(
            k, v
        )
        sess.cookies.get_dict.side_effect = lambda: dict(cookies_set)

        def fake_get(url, params=None, headers=None, **kwargs):
            if "/share/list" not in url:
                return _make_response(
                    url="https://www.1024tera.com/sharing/link?surl=auth123",
                    text='<html>fn%28%22ABCDEF123456%22%29</html>',
                )
            # 비로그인 요청은 460030으로 차단하고, ndus가 포함된 요청에만 dlink를 반환하는 서버 시뮬레이션
            if "ndus" not in cookies_set:
                return _make_response(
                    url=url,
                    content_type="application/json",
                    json_data={"errno": 460030, "errmsg": "dragdrop"},
                )
            return _make_response(
                url=url,
                content_type="application/json",
                json_data={
                    "errno": 0,
                    "list": [
                        {
                            "server_filename": "bigfile.zip",
                            "isdir": "0",
                            "size": "1048576",
                            "fs_id": "555",
                            "dlink": "https://d.1024tera.com/file/auth_link?fid=555",
                        }
                    ],
                },
            )

        sess.get.side_effect = fake_get

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=sess
        ) as sess_factory:
            res = resolver.resolve(
                "https://1024terabox.com/s/1auth123",
                options={
                    "terabox_mode": "download",
                    "terabox_cookie": "ndus=0123456789abcdef",
                },
            )

        self.assertEqual(sess_factory.call_count, 1)
        self.assertIn("ndus", cookies_set)
        self.assertEqual(res["url"], "https://d.1024tera.com/file/auth_link?fid=555")
        self.assertEqual(res["filename"], "bigfile.zip")

    def test_download_mode_works_without_cookie_when_not_configured(self):
        """쿠키가 비어 있으면 비로그인 단일 세션으로 공개 dlink를 즉시 해석해야 함."""
        resolver = TeraBoxResolver()
        cookies_set: dict[str, str] = {}

        sess = MagicMock()
        sess.__enter__.return_value = sess
        sess.__exit__.return_value = None
        sess.headers = {}
        sess.cookies = MagicMock()
        sess.cookies.set.side_effect = lambda k, v, **kwargs: cookies_set.__setitem__(
            k, v
        )
        sess.cookies.get_dict.side_effect = lambda: dict(cookies_set)

        def fake_get(url, params=None, headers=None, **kwargs):
            if "/share/list" not in url:
                return _make_response(
                    url="https://www.1024tera.com/sharing/link?surl=pub123",
                    text='<html>fn%28%22ABCDEF123456%22%29</html>',
                )
            return _make_response(
                url=url,
                content_type="application/json",
                json_data={
                    "errno": 0,
                    "list": [
                        {
                            "server_filename": "public.zip",
                            "isdir": "0",
                            "size": "4096",
                            "fs_id": "777",
                            "dlink": "https://d.1024tera.com/file/public_link?fid=777",
                        }
                    ],
                },
            )

        sess.get.side_effect = fake_get

        with patch(
            "downloader.resolvers.terabox.requests.Session", return_value=sess
        ) as sess_factory:
            res = resolver.resolve(
                "https://1024terabox.com/s/1pub123",
                options={
                    "terabox_mode": "download",
                    "terabox_cookie": "",
                },
            )

        self.assertEqual(sess_factory.call_count, 1)
        self.assertNotIn("ndus", cookies_set)
        self.assertEqual(res["url"], "https://d.1024tera.com/file/public_link?fid=777")

    def test_verify_stops_immediately_on_400136_without_spamming_remaining_passwords(self):
        """암호 확인 중 errno 400136(보안 인증/캡차)이 반환되면 남은 후보 암호들을 추가 전송하지 않고 즉시 중단해야 함."""
        resolver = TeraBoxResolver()
        sess = MagicMock()
        sess.__enter__.return_value = sess
        sess.__exit__.return_value = None
        sess.headers = {}
        sess.cookies = MagicMock()
        sess.cookies.get_dict.return_value = {}

        sess.get.return_value = _make_response(
            url="https://www.1024tera.com/sharing/init?surl=cap400",
            text='<html><input name="pwd" /></html>',
        )
        sess.post.return_value = _make_response(
            url="https://www.1024tera.com/share/verify?surl=cap400",
            content_type="application/json",
            json_data={"errno": 400136},
        )

        with patch("downloader.resolvers.terabox.requests.Session", return_value=sess):
            with self.assertRaises(ValueError) as ctx:
                resolver.resolve(
                    "https://1024terabox.com/s/1cap400?pwd=dao5",
                    options={
                        "terabox_mode": "download",
                        "terabox_cookie": "ndus=0123456789abcdef",
                        "auto_passwords": "qwer, doa5",
                    },
                )

        self.assertEqual(sess.post.call_count, 1)
        self.assertIn("'dao5'", str(ctx.exception))
        self.assertNotIn("'qwer'", str(ctx.exception))

    def test_apply_terabox_cookies_accepts_full_cookie_header_with_prefix(self):
        """개발자 도구에서 복사한 전체 Cookie 헤더 문자열(Cookie: 접두어 포함)을 모든 키와 함께 정상 파싱해야 함."""
        from downloader.resolvers.terabox import _apply_terabox_cookies

        sess = MagicMock()
        applied: dict[str, str] = {}
        sess.cookies = MagicMock()
        sess.cookies.set.side_effect = lambda k, v, **kwargs: applied.__setitem__(k, v)

        full_header = (
            "Cookie: browserid=BID_SAMPLE_123456; ndus=SAMPLE_NDUS_VALUE_1234567890; "
            "ndut_fmt=FMT_SAMPLE_999; csrfToken=CSRF_SAMPLE_777; TSID=TSID_SAMPLE"
        )
        parsed = _apply_terabox_cookies(sess, full_header, "www.1024tera.com")

        self.assertEqual(parsed["ndus"], "SAMPLE_NDUS_VALUE_1234567890")
        self.assertEqual(parsed["browserid"], "BID_SAMPLE_123456")
        self.assertEqual(parsed["ndut_fmt"], "FMT_SAMPLE_999")
        self.assertEqual(parsed["csrfToken"], "CSRF_SAMPLE_777")
        self.assertEqual(parsed["TSID"], "TSID_SAMPLE")
        self.assertEqual(applied["ndus"], "SAMPLE_NDUS_VALUE_1234567890")
        self.assertEqual(applied["ndut_fmt"], "FMT_SAMPLE_999")


if __name__ == "__main__":
    unittest.main()

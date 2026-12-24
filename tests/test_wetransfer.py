"""WeTransferResolver 단위 테스트."""

import json
import unittest
from unittest.mock import MagicMock, patch

from downloader.resolvers import default_dispatcher
from downloader.resolvers.wetransfer import WeTransferResolver
from downloader.url_helper import normalize_obfuscated_cloud_urls


class TestWeTransferResolver(unittest.TestCase):
    def test_can_handle_patterns(self):
        r = WeTransferResolver()
        self.assertTrue(r.can_handle("https://we.tl/t-mkWGeXEOK33kZLO0"))
        self.assertTrue(
            r.can_handle(
                "https://wetransfer.com/downloads/aa7cb3840d35185b1fbfa54793e514ee20261223104209/0d4cde?t_s=download_link"
            )
        )
        self.assertTrue(
            r.can_handle(
                "https://wetransfer.com/downloads/aa7cb3840d35185b/recip123/0d4cde"
            )
        )
        self.assertTrue(
            r.can_handle(
                "https://download.wetransfer.com/usgv/abc/def/Game.zip?cf=y&token=xyz"
            )
        )
        self.assertFalse(r.can_handle("https://wetransfer.com/pricing"))
        self.assertFalse(r.can_handle("https://example.com/t-abc123"))

    def test_dispatcher_routes_to_wetransfer(self):
        resolver = default_dispatcher.get_resolver("https://we.tl/t-mkWGeXEOK33kZLO0")
        self.assertIsInstance(resolver, WeTransferResolver)

    def test_resolve_short_link_success(self):
        next_data = {
            "props": {
                "pageProps": {
                    "metadata": {
                        "id": "aa7cb3840d35185b1fbfa54793e514ee20261223104209",
                        "display_name": "MvC_DC_KR_v1.0.zip",
                        "size": 675667,
                        "state": "downloadable",
                    }
                }
            }
        }
        html = f'<html><head><script id="__NEXT_DATA__" type="application/json">{json.dumps(next_data)}</script></head></html>'

        get_resp = MagicMock()
        get_resp.status_code = 200
        get_resp.url = "https://wetransfer.com/downloads/aa7cb3840d35185b1fbfa54793e514ee20261223104209/0d4cde"
        get_resp.text = html
        get_resp.raise_for_status = MagicMock()

        post_resp = MagicMock()
        post_resp.status_code = 200
        post_resp.content = b'{"direct_link":"https://download.wetransfer.com/usgv/id/hash/MvC_DC_KR_v1.0.zip?token=1"}'
        post_resp.text = post_resp.content.decode("utf-8")
        post_resp.json.return_value = {
            "direct_link": "https://download.wetransfer.com/usgv/id/hash/MvC_DC_KR_v1.0.zip?token=1"
        }

        fake_session = MagicMock()
        fake_session.headers = {}
        fake_session.get.return_value = get_resp
        fake_session.post.return_value = post_resp

        with patch("downloader.resolvers.wetransfer.requests.Session", return_value=fake_session):
            res = WeTransferResolver().resolve("https://we.tl/t-mkWGeXEOK33kZLO0")

        self.assertEqual(res["filename"], "MvC_DC_KR_v1.0.zip")
        self.assertEqual(res["file_size"], 675667)
        self.assertEqual(res["source_service"], "WeTransfer")
        self.assertIn("download.wetransfer.com", res["url"])
        post_kwargs = fake_session.post.call_args.kwargs
        self.assertEqual(
            post_kwargs["json"],
            {"intent": "entire_transfer", "security_hash": "0d4cde"},
        )

    def test_resolve_password_protected_retries_auto_passwords(self):
        get_resp = MagicMock()
        get_resp.status_code = 200
        get_resp.url = "https://wetransfer.com/downloads/tid123456789/shash99"
        get_resp.text = "<html></html>"
        get_resp.raise_for_status = MagicMock()

        resp_403 = MagicMock(status_code=403, content=b'{"message":"Password required"}', text='{"message":"Password required"}')
        resp_403.json.return_value = {"message": "Password required"}

        resp_wrong = MagicMock(status_code=403, content=b'{"message":"Invalid password"}', text='{"message":"Invalid password"}')
        resp_wrong.json.return_value = {"message": "Invalid password"}

        resp_ok = MagicMock(status_code=200, content=b'{"direct_link":"https://download.wetransfer.com/u/tid/h/secret.7z"}', text='{"direct_link":"https://download.wetransfer.com/u/tid/h/secret.7z"}')
        resp_ok.json.return_value = {"direct_link": "https://download.wetransfer.com/u/tid/h/secret.7z"}

        fake_session = MagicMock()
        fake_session.headers = {}
        fake_session.get.return_value = get_resp
        fake_session.post.side_effect = [resp_403, resp_wrong, resp_ok]

        with patch("downloader.resolvers.wetransfer.requests.Session", return_value=fake_session):
            res = WeTransferResolver().resolve(
                "https://we.tl/t-secret123",
                options={"auto_passwords": ["wrongpw", "dao5"]},
            )

        self.assertEqual(res["filename"], "secret.7z")
        self.assertEqual(fake_session.post.call_count, 3)
        self.assertEqual(fake_session.post.call_args_list[2].kwargs["json"]["password"], "dao5")

    def test_resolve_expired_raises_file_not_found(self):
        get_resp = MagicMock()
        get_resp.status_code = 410
        get_resp.url = "https://wetransfer.com/downloads/expired/000"
        get_resp.text = ""

        fake_session = MagicMock()
        fake_session.headers = {}
        fake_session.get.return_value = get_resp

        with patch("downloader.resolvers.wetransfer.requests.Session", return_value=fake_session):
            with self.assertRaises(FileNotFoundError):
                WeTransferResolver().resolve("https://we.tl/t-expired123")

    def test_obfuscated_url_normalization(self):
        restored = normalize_obfuscated_cloud_urls("다운로드: we?tl/t-mkWGeXEOK33kZLO0")
        self.assertIn("https://we.tl/t-mkWGeXEOK33kZLO0", restored)


if __name__ == "__main__":
    unittest.main()

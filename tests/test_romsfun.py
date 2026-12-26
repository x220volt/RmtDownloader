"""RomsfunResolver 단위 테스트."""

import unittest
from unittest.mock import MagicMock, patch

from downloader.resolvers.romsfun import RomsfunResolver


class TestRomsfunResolver(unittest.TestCase):
    def test_two_step_ticket_flow_with_too_early_retry(self):
        page_html = """
        <html>
          <head><title>Download Paro Wars ROM &amp; ISO - Romsfun</title></head>
          <body>
            <div id="download-container" data-ajax-url="https://romsfun.com/wp-admin/admin-ajax.php" data-countdown="7">
              <a id="download-link" href="#">Download Now</a>
            </div>
          </body>
        </html>
        """
        get_resp = MagicMock(status_code=200, ok=True, text=page_html)

        step1_resp = MagicMock(ok=True)
        step1_resp.json.return_value = {
            "success": True,
            "data": {"ticket": "tk_abc123"},
        }

        step2_early = MagicMock(ok=True)
        step2_early.json.return_value = {
            "success": False,
            "data": {"code": "too_early", "wait_left": 1},
        }

        step2_ok = MagicMock(ok=True)
        step2_ok.json.return_value = {
            "success": True,
            "data": {
                "html": '<a href="https://sto.romsfast.com/PSX/Paro%20Wars%20(Japan).zip?e=999">Download</a>'
            },
        }

        fake_session = MagicMock()
        fake_session.get.return_value = get_resp
        fake_session.post.side_effect = [step1_resp, step2_early, step2_ok]

        sleeps = []
        with (
            patch("downloader.resolvers.romsfun.requests.Session", return_value=fake_session),
            patch("downloader.resolvers.romsfun.time.sleep", side_effect=sleeps.append),
        ):
            res = RomsfunResolver().resolve("https://romsfun.com/download/paro-wars-133100/1")

        self.assertEqual(res["filename"], "Paro Wars (Japan).zip")
        self.assertIn("sto.romsfast.com/PSX/Paro%20Wars%20(Japan).zip", res["url"])
        self.assertEqual(sleeps, [7, 1])
        self.assertEqual(fake_session.post.call_count, 3)
        self.assertEqual(
            fake_session.post.call_args_list[2].kwargs["data"],
            {"action": "k_get_download", "ticket": "tk_abc123"},
        )

    def test_placeholder_hash_href_is_rejected_when_ajax_fails(self):
        page_html = """
        <html>
          <head><title>Download Paro Wars - Romsfun</title></head>
          <body>
            <div id="download-container" data-ajax-url="https://romsfun.com/wp-admin/admin-ajax.php" data-countdown="0">
              <a id="download-link" href="#">Download Now</a>
            </div>
          </body>
        </html>
        """
        get_resp = MagicMock(status_code=200, ok=True, text=page_html)
        fail_post = MagicMock(ok=False)

        fake_session = MagicMock()
        fake_session.get.return_value = get_resp
        fake_session.post.return_value = fail_post

        with patch("downloader.resolvers.romsfun.requests.Session", return_value=fake_session):
            with self.assertRaises(ValueError):
                RomsfunResolver().resolve("https://romsfun.com/download/paro-wars-133100/1")


if __name__ == "__main__":
    unittest.main()

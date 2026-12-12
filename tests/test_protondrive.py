"""Proton Drive 공개 공유 링크 리졸버 및 스킴 없는 클라우드 URL 추출 단위 테스트."""

import os
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from downloader.addons import addon_registry
from downloader.resolvers.protondrive import (
    ProtonDriveDownloadTask,
    ProtonDriveResolver,
    _extract_title_filename,
    _is_chrome_internal_artifact,
    _parse_proton_progress_lines,
    is_proton_drive_url,
    normalize_proton_drive_url,
)
from downloader.resolvers.webpage import WebPageResolver
from downloader.url_helper import (
    canonical_url_key,
    clean_url,
    extract_urls_and_passwords_from_text,
    normalize_schemeless_cloud_urls,
)


class TestProtonDriveSupport(unittest.TestCase):
    """Proton Drive 링크 인식·정규화·게시글 추출·다운로드 태스크 검증."""

    def test_url_detection_and_normalization(self):
        self.assertTrue(
            is_proton_drive_url("https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi")
        )
        self.assertTrue(
            is_proton_drive_url("drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi")
        )
        self.assertFalse(is_proton_drive_url("https://proton.me/drive"))
        self.assertFalse(is_proton_drive_url("https://evil.example/urls/7QTC6CCX4R"))

        norm, token, frag, qpwd = normalize_proton_drive_url(
            "http://drive.proton.me/urls/7QTC6CCX4R?pwd=mysecret#9Fh86LOCJzbi"
        )
        self.assertEqual(
            norm, "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi"
        )
        self.assertEqual(token, "7QTC6CCX4R")
        self.assertEqual(frag, "9Fh86LOCJzbi")
        self.assertEqual(qpwd, "mysecret")
        self.assertEqual(canonical_url_key(norm), "protondrive:7QTC6CCX4R")

    def test_schemeless_url_extraction_and_dcinside_webpage(self):
        raw = "설치 파일입니다.\ndrive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi\n즐겜하세요."
        self.assertIn(
            "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
            normalize_schemeless_cloud_urls(raw),
        )
        self.assertEqual(
            clean_url("drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi"),
            "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
        )
        extracted = extract_urls_and_passwords_from_text(raw)
        self.assertEqual(
            extracted,
            [("https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi", "")],
        )

        # 이미 스킴이 있는 URL이나 이메일 주소는 오탐하지 않아야 함
        unchanged = "https://drive.proton.me/urls/ABC123#KEY user@drive.proton.me/urls/nope"
        self.assertEqual(normalize_schemeless_cloud_urls(unchanged), unchanged)

        # DCInside 게시글 HTML에서 스킴 없는 Proton Drive 링크 자동 추출
        dc_html = """
        <html>
          <head><title>[PS1] True Love Story 2 한글 패치 - 고전게임 갤러리</title></head>
          <body>
            <span class="title_subject">[PS1] True Love Story 2 한글 패치</span>
            <div class="write_div">
              <p>한글패치 배포합니다.</p>
              <p>drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi</p>
            </div>
          </body>
        </html>
        """
        title, cands = WebPageResolver().extract_candidates_from_html(
            dc_html,
            "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=270158",
        )
        self.assertEqual(title, "[PS1] True Love Story 2 한글 패치")
        self.assertEqual(len(cands), 1)
        self.assertEqual(
            cands[0]["url"],
            "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
        )

    def test_addon_registration_and_restore(self):
        addon = addon_registry.find_for_url(
            "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi"
        )
        self.assertIsNotNone(addon)
        assert addon is not None
        self.assertEqual(addon.addon_id, "protondrive")

        mock_job = MagicMock()
        mock_job.options = {
            "proton_url": "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
            "proton_token": "7QTC6CCX4R",
        }
        mock_job.resolved_url = "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi"
        mock_job.original_url = mock_job.resolved_url
        mock_job.download_dir = "/tmp/downloads"
        mock_job.filename = "TLS2.zip"
        mock_job.id = "job_proton_1"

        self.assertTrue(addon.can_restore_task(mock_job))
        restored = addon.restore_task(mock_job)
        self.assertIsInstance(restored, ProtonDriveDownloadTask)

    def test_progress_title_and_chrome_artifact_helpers(self):
        self.assertEqual(
            _extract_title_filename("TLS2-Korean-Patcher-v0.2.zip - Proton Drive"),
            "TLS2-Korean-Patcher-v0.2.zip",
        )
        self.assertEqual(_extract_title_filename("Proton Drive"), "")

        dl_b, tot_b = _parse_proton_progress_lines(
            ["TLS2.zip", "다운로드 중", "17 MB / 59 MB"]
        )
        self.assertEqual(dl_b, 17_000_000)
        self.assertEqual(tot_b, 59_000_000)

        dl_b2, tot_b2 = _parse_proton_progress_lines(["0 바이트 / 59 MB"])
        self.assertEqual(dl_b2, 0)
        self.assertEqual(tot_b2, 59_000_000)

        with tempfile.TemporaryDirectory() as tmpdir:
            crx_path = os.path.join(tmpdir, "component.bin")
            with open(crx_path, "wb") as fp:
                fp.write(b"Cr24\x03\x00\x00\x00dummy")
            self.assertTrue(_is_chrome_internal_artifact(crx_path, "component.bin"))

            htm_path = os.path.join(tmpdir, "downloads.htm")
            with open(htm_path, "wb") as fp:
                fp.write(b"<html></html>")
            self.assertTrue(_is_chrome_internal_artifact(htm_path, "downloads.htm"))

            zip_path = os.path.join(tmpdir, "patch.zip")
            with open(zip_path, "wb") as fp:
                fp.write(b"PK\x03\x04realzipdata")
            self.assertFalse(_is_chrome_internal_artifact(zip_path, "patch.zip"))

    def test_task_moves_real_file_into_dest_dir_and_ignores_crx_artifact(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            staging_holder: dict[str, str] = {}
            progress_events: list[tuple] = []

            class FakePage:
                def __init__(self):
                    self.poll_count = 0

                def run_cdp(self, cmd, **kwargs):
                    if "downloadPath" in kwargs:
                        staging_holder["dir"] = kwargs["downloadPath"]

                def get(self, url, timeout=35):
                    pass

                def run_js(self, script, *args):
                    if "hasBodyDl" in script:
                        return {
                            "title": "TLS2-Korean-Patcher-v0.2.zip - Proton Drive",
                            "bodyText": "TLS2-Korean-Patcher-v0.2.zip\n다운로드",
                            "hasPwdInput": False,
                            "hasBodyDl": True,
                            "hasDd": True,
                        }
                    if "bodyDl.click()" in script:
                        # Chrome CRX 아티팩트 + 실제 다운로드 파일을 스테이징 폴더에 시뮬레이션
                        sdir = staging_holder["dir"]
                        with open(os.path.join(sdir, "downloads.htm"), "wb") as fp:
                            fp.write(b"Cr24\x03\x00\x00\x00chrome_internal")
                        with open(
                            os.path.join(sdir, "TLS2-Korean-Patcher-v0.2.zip"), "wb"
                        ) as fp:
                            fp.write(b"PK\x03\x04patch_payload_bytes")
                        return {"mode": "body", "text": "다운로드"}
                    self.poll_count += 1
                    return ["TLS2-Korean-Patcher-v0.2.zip", "다운로드 완료"]

            @contextmanager
            def fake_session(**kwargs):
                yield FakePage()

            resolver = ProtonDriveResolver()
            resolved = resolver.resolve(
                "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi"
            )
            self.assertEqual(resolved["source_service"], "Proton Drive")

            fake_job = MagicMock()
            fake_job.filename = ""
            fake_job.id = "job_test"

            task = resolved["task_factory"](
                fake_job,
                tmpdir,
                lambda dl, tot, spd, pct, eta: progress_events.append((dl, tot, pct)),
            )

            with patch(
                "downloader.browser_solver.stealth_browser_session", fake_session
            ):
                result = task.run()

            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["filename"], "TLS2-Korean-Patcher-v0.2.zip")
            expected_path = os.path.join(tmpdir, "TLS2-Korean-Patcher-v0.2.zip")
            self.assertEqual(
                os.path.abspath(result["file_path"]), os.path.abspath(expected_path)
            )
            self.assertTrue(os.path.exists(expected_path))
            self.assertEqual(fake_job.filename, "TLS2-Korean-Patcher-v0.2.zip")
            self.assertTrue(any(pct == 100.0 for _, _, pct in progress_events))


if __name__ == "__main__":
    unittest.main()

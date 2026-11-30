import os
import tempfile
import unittest

from downloader.manager import DownloadJob, DownloadManager


class TestAutoSubfolderFallback(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.settings = {
            "download_dir": self.tmpdir.name,
            "auto_subfolder": True,
            "subfolder_rule": "package_or_title",
            "capture_source_page": False,
            "save_source_url_link": False,
        }
        self.manager = DownloadManager(lambda: self.settings)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_filename_fallback_creates_subfolder_for_hosts_without_subfolder_metadata(self):
        job = DownloadJob("https://pixeldrain.com/u/abcd1234", self.tmpdir.name, {})
        resolved = {
            "url": "https://pixeldrain.com/api/file/abcd1234?download",
            "filename": "Chrono_Trigger_KR_v1.2.zip",
            "source_service": "Pixeldrain",
        }
        self.manager._apply_subfolder_and_capture(job, resolved, self.settings)
        self.assertEqual(os.path.basename(job.download_dir), "Chrono_Trigger_KR_v1.2")
        self.assertTrue(os.path.isdir(job.download_dir))
        self.assertTrue(job.options.get("subfolder_applied"))

    def test_split_archive_parts_share_same_derived_subfolder(self):
        for fname, expected in (
            ("FinalFantasy7.part01.rar", "FinalFantasy7"),
            ("FinalFantasy7.part02.rar", "FinalFantasy7"),
            ("DragonQuest.7z.001", "DragonQuest"),
            ("DragonQuest.7z.002", "DragonQuest"),
            ("RetroPack.tar.gz", "RetroPack"),
        ):
            job = DownloadJob("https://1fichier.com/?xyz", self.tmpdir.name, {})
            resolved = {"url": "https://1fichier.com/dl", "filename": fname, "source_service": "1Fichier"}
            self.manager._apply_subfolder_and_capture(job, resolved, self.settings)
            self.assertEqual(os.path.basename(job.download_dir), expected)

    def test_source_title_takes_precedence_over_filename_when_resolver_has_no_subfolder(self):
        job = DownloadJob(
            "https://mega.nz/file/abc#key",
            self.tmpdir.name,
            {"source_title": "페르소나 5 한글패치 v2.0"},
        )
        resolved = {
            "url": "https://mega.nz/file/abc#key",
            "filename": "p5_patch.zip",
            "source_service": "MEGA",
        }
        self.manager._apply_subfolder_and_capture(job, resolved, self.settings)
        self.assertEqual(os.path.basename(job.download_dir), "페르소나 5 한글패치 v2.0")

    def test_torrent_and_dummy_filenames_do_not_create_unwanted_subfolder(self):
        torrent_job = DownloadJob("magnet:?xt=urn:btih:1234", self.tmpdir.name, {})
        self.manager._apply_subfolder_and_capture(
            torrent_job,
            {"url": "magnet:?xt=urn:btih:1234", "filename": "SomeTorrentPack", "source_service": "Torrent"},
            self.settings,
        )
        self.assertEqual(torrent_job.download_dir, self.tmpdir.name)

        dummy_job = DownloadJob("https://example.com/dl", self.tmpdir.name, {})
        self.manager._apply_subfolder_and_capture(
            dummy_job,
            {"url": "https://example.com/dl", "filename": "download.bin", "source_service": "Direct"},
            self.settings,
        )
        self.assertEqual(dummy_job.download_dir, self.tmpdir.name)

    def test_auto_subfolder_disabled_keeps_root_dir(self):
        disabled = dict(self.settings, auto_subfolder=False)
        job = DownloadJob("https://pixeldrain.com/u/abcd1234", self.tmpdir.name, {})
        self.manager._apply_subfolder_and_capture(
            job,
            {"url": "https://pixeldrain.com/api/file/abcd1234", "filename": "Game.zip", "source_service": "Pixeldrain"},
            disabled,
        )
        self.assertEqual(job.download_dir, self.tmpdir.name)


if __name__ == "__main__":
    unittest.main()

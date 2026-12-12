"""커뮤니티 게시판 필터 우회용 도메인 점('.' -> '?'/'/?' 등) 난독화 URL 복원 단위 테스트."""

import unittest

from downloader.resolvers.webpage import WebPageResolver
from downloader.url_helper import (
    clean_url,
    extract_urls_and_passwords_from_text,
    normalize_obfuscated_cloud_urls,
)


class TestObfuscatedCloudUrls(unittest.TestCase):
    """도메인 점 치환('?', '/?', '[.]', '(dot)', '점') 및 스킴 생략 클라우드 URL 복원 검증."""

    def test_transferit_question_and_slash_question_obfuscation(self):
        cases = [
            (
                "https://transfer?it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "https://transfer/?it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "transfer?it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "transfer/?it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "https://transfer[dot]it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "https://transfer(.)it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "https://transfer점it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
            (
                "ttps://transfer?it/t/pWmAVcYl0ARb",
                "https://transfer.it/t/pWmAVcYl0ARb",
            ),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_obfuscated_cloud_urls(raw), expected)
                self.assertEqual(clean_url(raw), expected)

    def test_other_cloud_hosts_obfuscation(self):
        cases = [
            (
                "https://drive?proton?me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
                "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
            ),
            (
                "https://drive/?proton/?me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
                "https://drive.proton.me/urls/7QTC6CCX4R#9Fh86LOCJzbi",
            ),
            (
                "https://mega?nz/file/ABC123#KEY456",
                "https://mega.nz/file/ABC123#KEY456",
            ),
            (
                "https://mega/?nz/folder/ABC123#KEY456",
                "https://mega.nz/folder/ABC123#KEY456",
            ),
            (
                "https://gofile?io/d/LYuAdKJ8",
                "https://gofile.io/d/LYuAdKJ8",
            ),
            (
                "https://drive?google?com/file/d/1AbCdEf/view?usp=sharing",
                "https://drive.google.com/file/d/1AbCdEf/view?usp=sharing",
            ),
            (
                "https://1024terabox?com/s/16xOQkJhbSmPu5F8Qi7KXjA?pwd=dao5",
                "https://1024terabox.com/s/16xOQkJhbSmPu5F8Qi7KXjA?pwd=dao5",
            ),
            (
                "https://23?gigafile?nu/1211-abc123",
                "https://23.gigafile.nu/1211-abc123",
            ),
            (
                "링크:transfer?it/t/pWmAVcYl0ARb",
                "링크:https://transfer.it/t/pWmAVcYl0ARb",
            ),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_obfuscated_cloud_urls(raw), expected)

    def test_does_not_corrupt_emails_or_nested_paths(self):
        text = "contact@transfer?it/t/nope https://example.com/transfer?it/t/nope"
        self.assertEqual(normalize_obfuscated_cloud_urls(text), text)

    def test_dcinside_webpage_extracts_obfuscated_transferit(self):
        html = """
        <html>
          <head><title>[PC98] 커스텀 메이트 3 v0.8 - 고전게임 갤러리</title></head>
          <body>
            <span class="title_subject">[PC98] 커스텀 메이트 3 v0.8</span>
            <div class="write_div">
              <p>공유합니다.</p>
              <p>https://transfer?it/t/pWmAVcYl0ARb</p>
            </div>
          </body>
        </html>
        """
        title, cands = WebPageResolver().extract_candidates_from_html(
            html,
            "https://gall.dcinside.com/mgallery/board/view/?id=retrogame&no=270283",
        )
        self.assertEqual(title, "[PC98] 커스텀 메이트 3 v0.8")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["url"], "https://transfer.it/t/pWmAVcYl0ARb")

        # 본문 텍스트 추출 및 비밀번호 결합도 정상 동작 확인
        extracted = extract_urls_and_passwords_from_text(
            "https://transfer/?it/t/pWmAVcYl0ARb 비번:1234"
        )
        self.assertEqual(extracted, [("https://transfer.it/t/pWmAVcYl0ARb", "1234")])


if __name__ == "__main__":
    unittest.main()

"""네이버 카페 리졸버 및 첨부파일 추출 단위 테스트."""

import unittest
from unittest.mock import MagicMock, patch
from downloader.resolvers.naver_cafe import NaverCafeResolver, parse_naver_cafe_url


class TestNaverCafeResolver(unittest.TestCase):
    def setUp(self):
        self.resolver = NaverCafeResolver()

    def test_parse_naver_cafe_url_various_formats(self):
        # 1. PC 쿼리스트링 형태
        u1 = "https://cafe.naver.com/ArticleRead.nhn?clubid=29771102&articleid=358137"
        p1 = parse_naver_cafe_url(u1)
        self.assertIsNotNone(p1)
        assert p1 is not None
        self.assertEqual(p1["club_id"], "29771102")
        self.assertEqual(p1["article_id"], "358137")

        # 2. 짧은 경로 형태
        u2 = "https://cafe.naver.com/moopung/358137"
        p2 = parse_naver_cafe_url(u2)
        self.assertIsNotNone(p2)
        assert p2 is not None
        self.assertEqual(p2["cafe_name"], "moopung")
        self.assertEqual(p2["article_id"], "358137")

        # 3. 신규 패스 형태
        u3 = "https://cafe.naver.com/ca-fe/cafes/29771102/articles/358137"
        p3 = parse_naver_cafe_url(u3)
        self.assertIsNotNone(p3)
        assert p3 is not None
        self.assertEqual(p3["club_id"], "29771102")
        self.assertEqual(p3["article_id"], "358137")

        # 4. 모바일 URL
        u4 = "https://m.cafe.naver.com/moopung/358137"
        p4 = parse_naver_cafe_url(u4)
        self.assertIsNotNone(p4)
        assert p4 is not None
        self.assertEqual(p4["cafe_name"], "moopung")
        self.assertEqual(p4["article_id"], "358137")

        # 5. downapi 직링크는 게시글 URL 파싱 대상이 아님
        u5 = "https://downapi.cafe.naver.com/v1.0/cafes/29771102/articles/358137/attachments/123/download"
        self.assertTrue(self.resolver.can_handle(u5))

        # 6. 모바일 웹 공유 링크 (art JWT 파라미터 포함 형태)
        u6 = (
            "https://m.cafe.naver.com/ca-fe/web/cafes/py2jin/articles/14018"
            "?art=aW50ZXJuYWwtY2FmZS1hcnRpY2xlLXJlYWQtc2hhcmUtbGluaw."
            "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9."
            "eyJjYWZlVHlwZSI6IkNBRkVfSUQiLCJhcnRpY2xlSWQiOjE0MDE4LCJpc3N1ZWRBdCI6MTc5NDA1NTIzNjk3NSwiY2FmZUlkIjozMDc3MTkxN30."
            "IMgv9nS0v1Y8TenzKMh1ekYHEd_zSs6nEPUDzg1u934&useCafeId=false"
        )
        self.assertTrue(self.resolver.can_handle(u6))
        p6 = parse_naver_cafe_url(u6)
        self.assertIsNotNone(p6)
        assert p6 is not None
        self.assertEqual(p6["club_id"], "30771917")
        self.assertEqual(p6["article_id"], "14018")
        self.assertEqual(p6["cafe_name"], "py2jin")

        # 7. 모바일/PC /ca-fe/web/cafes/{cafe_name}/articles/{article_id}
        u7 = "https://m.cafe.naver.com/ca-fe/web/cafes/py2jin/articles/14018"
        self.assertTrue(self.resolver.can_handle(u7))
        p7 = parse_naver_cafe_url(u7)
        self.assertIsNotNone(p7)
        assert p7 is not None
        self.assertEqual(p7["article_id"], "14018")
        self.assertEqual(p7["cafe_name"], "py2jin")

        # 8. iframe_url 파라미터가 포함된 PC 프레임 URL
        u8 = "https://cafe.naver.com/py2jin?iframe_url=/ArticleRead.nhn%3Fclubid%3D30771917%26articleid%3D14018"
        self.assertTrue(self.resolver.can_handle(u8))
        p8 = parse_naver_cafe_url(u8)
        self.assertIsNotNone(p8)
        assert p8 is not None
        self.assertEqual(p8["club_id"], "30771917")
        self.assertEqual(p8["article_id"], "14018")
        self.assertEqual(p8["cafe_name"], "py2jin")

        # 9. /cafe_name/articles/{article_id} 형태
        u9 = "https://cafe.naver.com/py2jin/articles/14018"
        self.assertTrue(self.resolver.can_handle(u9))
        p9 = parse_naver_cafe_url(u9)
        self.assertIsNotNone(p9)
        assert p9 is not None
        self.assertEqual(p9["article_id"], "14018")
        self.assertEqual(p9["cafe_name"], "py2jin")

    def test_downapi_direct_resolve(self):
        url = "https://downapi.cafe.naver.com/v1.0/cafes/29771102/articles/358137/attachments/123/download"
        res = self.resolver.resolve(url, options={"cookies": "NID_AUT=test_auth; NID_SES=test_ses"})
        self.assertEqual(res["url"], url)
        self.assertEqual(res["cookies"], "NID_AUT=test_auth; NID_SES=test_ses")
        self.assertEqual(res["headers"]["Cookie"], "NID_AUT=test_auth; NID_SES=test_ses")
        self.assertEqual(res["source_service"], "Naver Cafe")

    @patch("config.load_settings", return_value={})
    def test_unauthorized_member_only_article_raises_permission_error(self, mock_load):
        # 비로그인 상태에서 401을 발생시키는 실제 네이버 카페 멤버 전용 글
        url = "https://cafe.naver.com/moopung/358137"
        with self.assertRaises(PermissionError) as ctx:
            self.resolver.resolve(url)
        self.assertIn("멤버 전용 글", str(ctx.exception))
        self.assertIn("크롬 확장 프로그램", str(ctx.exception))

    @patch("requests.Session")
    def test_resolve_with_mocked_api_response(self, mock_session_cls):
        mock_session = MagicMock()
        mock_session_cls.return_value.__enter__.return_value = mock_session

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "result": {
                "article": {
                    "subject": "테스트 네이버 카페 게시글 제목",
                    "contentHtml": "<p>내용</p>",
                },
                "attaches": [
                    {
                        "type": "F",
                        "fullName": "자료_파트1.zip",
                        "name": "자료_파트1.zip",
                        "url": "https://downapi.cafe.naver.com/v1.0/cafes/12345/articles/67890/attachments/1/download",
                        "size": 10485760,
                    },
                    {
                        "type": "F",
                        "fullName": "자료_파트2.zip",
                        "name": "자료_파트2.zip",
                        "url": "https://downapi.cafe.naver.com/v1.0/cafes/12345/articles/67890/attachments/2/download",
                        "size": 20971520,
                    },
                ],
            }
        }
        mock_session.get.return_value = mock_resp

        res = self.resolver.resolve(
            "https://cafe.naver.com/ca-fe/cafes/12345/articles/67890",
            options={"cookies": "NID_AUT=mock_cookie"},
        )

        self.assertEqual(res["url"], "https://downapi.cafe.naver.com/v1.0/cafes/12345/articles/67890/attachments/1/download")
        self.assertEqual(res["filename"], "자료_파트1.zip")
        self.assertEqual(res["article_title"], "테스트 네이버 카페 게시글 제목")
        self.assertEqual(res["subfolder"], "테스트 네이버 카페 게시글 제목")
        self.assertEqual(res["source_page_url"], "https://cafe.naver.com/ca-fe/cafes/12345/articles/67890")
        self.assertEqual(len(res["files"]), 2)
        self.assertEqual(res["files"][1]["name"], "자료_파트2.zip")
        self.assertEqual(res["cookies"], "NID_AUT=mock_cookie")
        self.assertEqual(res["headers"]["Cookie"], "NID_AUT=mock_cookie")

    @patch("requests.Session")
    def test_resolve_includes_body_external_links_alongside_attachments(self, mock_session_cls):
        """네이버 카페 게시글에 첨부파일과 본문 외부 링크(Google Drive 등)가 공존할 때 둘 다 추출되고 쿠키가 누수되지 않아야 합니다."""
        import tempfile
        from pathlib import Path
        import config
        from downloader.manager import DownloadJob, DownloadManager

        mock_session = MagicMock()
        mock_session_cls.return_value.__enter__.return_value = mock_session

        attach_url = "https://downapi.cafe.naver.com/v1.0/cafes/article/file/c8e7ee29/download"
        gdrive_url = "https://drive.google.com/file/d/1rYRowmDop5LHXunBcDfAe_terc0DyQwn/view?usp=drivesdk"
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "result": {
                "article": {
                    "subject": "[PSP] 엑스맨 레전드 II: 아포칼립스의 부활 V12 세이브 복구",
                    "contentHtml": (
                        f'<p>본문 링크</p>'
                        f'<a href="{gdrive_url}">Google Drive</a>'
                        f'<a href="{attach_url}">첨부파일</a>'
                    ),
                },
                "attaches": [
                    {
                        "type": "F",
                        "fullName": "XMen2_PSP_V12_StateRecovery_R2.zip",
                        "name": "XMen2_PSP_V12_StateRecovery_R2.zip",
                        "url": attach_url,
                        "size": 403196,
                    }
                ],
            }
        }
        mock_session.get.return_value = mock_resp

        res = self.resolver.resolve(
            "https://cafe.naver.com/ca-fe/cafes/12345/articles/14613",
            options={"cookies": "NID_AUT=naver_secret"},
        )
        self.assertEqual(res["url"], attach_url)
        self.assertEqual(res["filename"], "XMen2_PSP_V12_StateRecovery_R2.zip")
        extra_jobs = res.get("extra_jobs") or []
        self.assertEqual(len(extra_jobs), 1)
        self.assertEqual(extra_jobs[0]["url"], gdrive_url)

        # DownloadManager._enqueue_extra_items가 Naver Cafe 쿠키를 Google Drive 후속 작업으로 누수하지 않는지 검증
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
                parent_job = DownloadJob(
                    url="https://cafe.naver.com/ca-fe/cafes/12345/articles/14613",
                    download_dir=tmp_dir,
                    options={
                        "cookies": "NID_AUT=naver_secret",
                        "headers": {"Cookie": "NID_AUT=naver_secret"},
                        "group_id": "grp_cafe_14613",
                    },
                )
                parent_job.status = "downloading"
                parent_job.resolved_url = attach_url
                dm.jobs[parent_job.id] = parent_job
                dm._enqueue_extra_items(parent_job.id, parent_job, res)

                self.assertEqual(len(dm.jobs), 2)
                child = next(j for j in dm.jobs.values() if j.id != parent_job.id)
                self.assertEqual(child.original_url, gdrive_url)
                self.assertEqual(child.options.get("group_id"), "grp_cafe_14613")
                self.assertNotIn("cookies", child.options)
                self.assertNotIn("headers", child.options)
            finally:
                dm.stop()

    @patch("downloader.resolvers.naver_cafe.requests.Session")
    def test_resolve_skips_internal_cafe_article_links_in_body_extra_jobs(
        self, mock_session_cls
    ):
        """본문에 다른 네이버 카페 게시글(리뷰/양식 등) 링크가 있어도 extra_jobs로 오탐하지 않아야 합니다."""
        mock_sess = mock_session_cls.return_value.__enter__.return_value

        attach_url = "https://downapi.cafe.naver.com/v1.0/cafes/article/file/abc/download"
        review_link = "https://cafe.naver.com/hansicgu/39887"
        mock_api_resp = MagicMock()
        mock_api_resp.status_code = 200
        mock_api_resp.json.return_value = {
            "result": {
                "article": {
                    "subject": "[SFC] 로맨싱 사가 2 v0.9.1A",
                    "contentHtml": f'<p>리뷰 참고: <a href="{review_link}">{review_link}</a></p>',
                },
                "attaches": [
                    {
                        "type": "F",
                        "fullName": "Romancing_SaGa2_KO.xdelta",
                        "url": attach_url,
                        "size": 650000,
                    }
                ],
            }
        }
        mock_sess.get.return_value = mock_api_resp

        res = self.resolver.resolve(
            "https://cafe.naver.com/ca-fe/cafes/12345/articles/38365",
            options={"cookies": "NID_AUT=test"},
        )
        self.assertEqual(res["url"], attach_url)
        self.assertEqual(res.get("extra_jobs") or [], [])

    def test_parse_iframe_url_utf8_ca_fe_double_encoded(self):
        from downloader.resolvers.naver_cafe import parse_naver_cafe_url

        url = (
            "https://cafe.naver.com/hansicgu?iframe_url_utf8="
            "%2Fca-fe%2Fcafes%2F16259867%2Farticles%2F39604%253Fmenuid%3D22%2526menuid%3D22"
            "%2526oldPath%3D%252Fca-fe%252Fca-fe%252FArticleRead.nhn%253Fclubid%253D16259867%2526articleid%3D39604"
        )
        parsed = parse_naver_cafe_url(url)
        self.assertEqual(
            parsed,
            {"club_id": "16259867", "article_id": "39604", "cafe_name": "hansicgu"},
        )
        self.assertTrue(self.resolver.can_handle(url))


if __name__ == "__main__":
    unittest.main()

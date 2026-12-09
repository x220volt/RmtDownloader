"""Browser DOM and UI interaction regression tests."""

import json
import os
import re
import subprocess
import tempfile
import unittest

from downloader.browser_solver import find_browser_path


class UIDomTests(unittest.TestCase):
    def setUp(self):
        # A separate profile prevents --dump-dom from being forwarded to an
        # already running personal browser, which produces no test output.
        profile = tempfile.TemporaryDirectory(
            prefix="remote_downloader_ui_", ignore_cleanup_errors=True
        )
        self.addCleanup(profile.cleanup)
        self.browser_profile = profile.name

    def test_app_js_syntax_and_ui_execution(self):
        """Verify static/js/app.js executes without syntax errors and responds to UI clicks."""
        browser = find_browser_path()
        if not browser:
            self.skipTest("No Chrome or Edge browser installed for headless DOM test")

        with open("templates/index.html", "r", encoding="utf-8") as f:
            html = f.read()

        mock_header = """
<script>
window.__js_errors = [];
window.onerror = function(msg, url, lineNo, colNo, error) {
  window.__js_errors.push({msg: msg, line: lineNo, col: colNo});
  return false;
};
window.fetch = function(url) {
  return Promise.resolve({
    ok: true,
    status: 200,
    json: function() {
      if (url.includes('/api/status')) return Promise.resolve({jobs: [], active_count: 0, waiting_count: 0, completed_count: 0, failed_count: 0, upload_stats: {}, port: 7971});
      if (url.includes('/api/server-info') || url.includes('/api/info')) return Promise.resolve({app_name: 'RemoteDownloader', port: 7971, capture_source_page: false});
      if (url.includes('/api/kone/status')) return Promise.resolve({enabled: false, last_check_time: null, seen_posts_count: 0, recent_logs: []});
      if (url.includes('/api/settings')) return Promise.resolve({download_dir: 'C:/downloads', capture_source_page: false});
      return Promise.resolve({success: true});
    }
  });
};
</script>
"""
        html = html.replace("<head>", "<head>" + mock_header)
        html = html.replace(
            'href="/static/css/style.css"', 'href="../static/css/style.css"'
        )
        html = re.sub(
            r'<script\s+src="/static/js/app\.js[^"]*"',
            '<script src="../static/js/app.js"',
            html,
        )
        test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 60));
  var results = { errors: window.__js_errors };
  var settingsBtn = document.getElementById('settingsBtn');
  var modal = document.getElementById('settingsModal');
  if (settingsBtn) settingsBtn.click();
  await new Promise(r => setTimeout(r, 60));
  results.modal_open = modal && modal.classList.contains('show');
  var cancelBtn = document.getElementById('cancelSettingsBtn');
  if (cancelBtn) cancelBtn.click();
  results.modal_closed = modal && !modal.classList.contains('show');
  var div = document.createElement('div');
  div.id = 'regression-ui-result';
  div.textContent = JSON.stringify(results);
  document.body.appendChild(div);
});
</script>
"""
        html = html.replace("</body>", test_script + "</body>")
        test_html = os.path.abspath("templates/_test_dom.html")
        with open(test_html, "w", encoding="utf-8") as f:
            f.write(html)
        try:
            res = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2000",
                    f"file:///{test_html.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(r'<div id="regression-ui-result">(.*?)</div>', res.stdout)
            self.assertIsNotNone(
                match,
                f"DOM test div was not rendered; exit={res.returncode}; stderr={res.stderr[-2000:]}",
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(
                data.get("errors"),
                [],
                f"JavaScript errors encountered: {data.get('errors')}",
            )
            self.assertTrue(
                data.get("modal_open"),
                "Settings modal did not open on settingsBtn click",
            )
            self.assertTrue(
                data.get("modal_closed"),
                "Settings modal did not close on cancelSettingsBtn click",
            )
        finally:
            if os.path.exists(test_html):
                os.remove(test_html)

    def test_extension_popup_layout_and_interaction(self):
        """Verify extension popup layout order, openFolderBtn removal, and settings modal."""
        with open("extension/popup.html", "r", encoding="utf-8") as f:
            html = f.read()

        # 1. '폴더 열기' button is deleted
        self.assertNotIn("openFolderBtn", html, "openFolderBtn should be deleted")
        self.assertNotIn("폴더 열기", html, "Text '폴더 열기' should be deleted")

        # 2. Layout hierarchy check:
        # sendCurrentTabBtn appears before direct-add-section
        # direct-add-section appears before jobs-section
        pos_tab_btn = html.find('id="sendCurrentTabBtn"')
        pos_direct_add = html.find('class="section direct-add-section"')
        pos_jobs = html.find('class="section jobs-section"')

        self.assertNotEqual(pos_tab_btn, -1, "sendCurrentTabBtn not found")
        self.assertNotEqual(pos_direct_add, -1, "direct-add-section not found")
        self.assertNotEqual(pos_jobs, -1, "jobs-section not found")

        self.assertLess(
            pos_tab_btn,
            pos_direct_add,
            "sendCurrentTabBtn must come before direct-add-section",
        )
        self.assertLess(
            pos_direct_add,
            pos_jobs,
            "direct-add-section must come before jobs-section (대기열)",
        )

        # 3. Settings button in header right
        pos_header = html.find('class="popup-header"')
        pos_settings_btn = html.find('id="settingsBtn"')
        self.assertNotEqual(pos_settings_btn, -1, "settingsBtn not found")
        self.assertLess(
            pos_header,
            pos_settings_btn,
            "settingsBtn must be inside or after popup-header",
        )
        self.assertLess(
            pos_settings_btn,
            pos_tab_btn,
            "settingsBtn must be in top header before quick action",
        )

        # 4. Settings modal exists
        self.assertIn('id="settingsModal"', html, "settingsModal must exist")
        self.assertIn('id="closeSettingsModal"', html, "closeSettingsModal must exist")

        # 5. manualTeraboxMode removed from extension popup (uses server default)
        self.assertNotIn(
            "manualTeraboxMode",
            html,
            "manualTeraboxMode should be removed from extension popup",
        )
        self.assertNotIn(
            "테라박스:",
            html,
            "TeraBox mode dropdown should be removed from extension popup",
        )

        # 6. Headless browser check on popup.html
        browser = find_browser_path()
        if not browser:
            return

        mock_header = """
<script>
window.__js_errors = [];
window.onerror = function(msg, url, lineNo, colNo, error) {
  window.__js_errors.push({msg: msg, line: lineNo, col: colNo});
  return false;
};
// Mock chrome APIs
window.chrome = {
  storage: {
    local: {
      get: function(keys, cb) { cb && cb({}); return Promise.resolve({}); },
      set: function(items, cb) { cb && cb(); return Promise.resolve(); }
    }
  },
  tabs: {
    query: function(opts, cb) { cb && cb([{url: 'https://example.com/test', title: 'Test'}]); }
  }
};
window.fetch = function() {
  return Promise.resolve({
    ok: true,
    status: 200,
    json: function() { return Promise.resolve({ jobs: [], download_dir: 'C:/downloads', success: true }); }
  });
};
</script>
"""
        test_html_content = html.replace("<head>", "<head>" + mock_header)
        test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 60));
  var results = { errors: window.__js_errors };
  var settingsBtn = document.getElementById('settingsBtn');
  var modal = document.getElementById('settingsModal');
  if (settingsBtn) settingsBtn.click();
  await new Promise(r => setTimeout(r, 60));
  results.modal_open = modal && modal.classList.contains('show');
  var closeBtn = document.getElementById('closeSettingsModal');
  if (closeBtn) closeBtn.click();
  results.modal_closed = modal && !modal.classList.contains('show');
  var div = document.createElement('div');
  div.id = 'extension-ui-result';
  div.textContent = JSON.stringify(results);
  document.body.appendChild(div);
});
</script>
"""
        test_html_content = test_html_content.replace(
            "</body>", test_script + "</body>"
        )
        test_path = os.path.abspath("extension/_test_popup_dom.html")
        with open(test_path, "w", encoding="utf-8") as f:
            f.write(test_html_content)
        try:
            res = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2000",
                    f"file:///{test_path.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(r'<div id="extension-ui-result">(.*?)</div>', res.stdout)
            self.assertIsNotNone(
                match,
                f"DOM test div was not rendered in popup; exit={res.returncode}; stderr={res.stderr[-2000:]}",
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(
                data.get("errors"),
                [],
                f"JavaScript errors in popup: {data.get('errors')}",
            )
            self.assertTrue(
                data.get("modal_open"),
                "Settings modal did not open on settingsBtn click in popup",
            )
            self.assertTrue(
                data.get("modal_closed"),
                "Settings modal did not close on closeSettingsModal click in popup",
            )
        finally:
            if os.path.exists(test_path):
                os.remove(test_path)

    def test_pagination_dom_and_logic(self):
        """Verify 10-item pagination structure in index.html and popup.html."""
        with open("templates/index.html", "r", encoding="utf-8") as f:
            index_html = f.read()
        self.assertIn('id="jobsPaginationWrapper"', index_html)
        self.assertIn('id="pageSizeSelect"', index_html)
        self.assertIn('id="paginationControls"', index_html)
        self.assertIn('id="paginationInfo"', index_html)
        self.assertIn('value="10"', index_html)

        with open("extension/popup.html", "r", encoding="utf-8") as f:
            popup_html = f.read()
        self.assertIn('id="popupPagination"', popup_html)
        self.assertIn('id="popupPrevBtn"', popup_html)
        self.assertIn('id="popupNextBtn"', popup_html)
        self.assertIn('id="popupPageText"', popup_html)

        browser = find_browser_path()
        if not browser:
            return

        mock_header = """
<script>
window.__js_errors = [];
window.onerror = function(msg, url, lineNo, colNo, error) {
  window.__js_errors.push({msg: msg, line: lineNo, col: colNo});
  return false;
};
window.fetch = function(url) {
  return Promise.resolve({
    ok: true,
    status: 200,
    json: function() {
      if (url.includes('/api/status')) return Promise.resolve({jobs: [], active_count: 0, waiting_count: 0, completed_count: 0, failed_count: 0, upload_stats: {}, port: 7971});
      if (url.includes('/api/server-info') || url.includes('/api/info')) return Promise.resolve({app_name: 'RemoteDownloader', port: 7971, capture_source_page: false});
      if (url.includes('/api/kone/status')) return Promise.resolve({enabled: false, last_check_time: null, seen_posts_count: 0, recent_logs: []});
      if (url.includes('/api/settings')) return Promise.resolve({download_dir: 'C:/downloads', capture_source_page: false});
      return Promise.resolve({success: true});
    }
  });
};
</script>
"""
        html = index_html.replace("<head>", "<head>" + mock_header)
        html = html.replace(
            'href="/static/css/style.css"', 'href="../static/css/style.css"'
        )
        html = re.sub(
            r'<script\s+src="/static/js/app\.js[^"]*"',
            '<script src="../static/js/app.js"',
            html,
        )
        test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 60));
  var testResults = { errors: window.__js_errors };
  try {
    for (var i = 1; i <= 25; i++) {
      jobsMap.set('job-' + i, {
        id: 'job-' + i,
        status: 'completed',
        filename: 'file_' + i + '.zip',
        total_str: '100 MB',
        completed_at: '2026-10-29 12:00:' + (i < 10 ? '0' + i : i),
        progress: 100
      });
    }
    switchTab('completed');
    var renderedCards = document.querySelectorAll('#jobsList .job-item');
    testResults.page1_card_count = renderedCards.length;
    var info = document.getElementById('paginationInfo');
    testResults.info_text = info ? info.textContent : '';
    var nextBtn = document.querySelector('#paginationControls .btn-page-nav:last-child');
    testResults.has_next_btn = !!nextBtn;
    if (nextBtn) nextBtn.click();
    var page2Cards = document.querySelectorAll('#jobsList .job-item');
    testResults.page2_card_count = page2Cards.length;
  } catch (e) {
    testResults.caught = String(e);
  }
  var div = document.createElement('div');
  div.id = 'pagination-test-result';
  div.textContent = JSON.stringify(testResults);
  document.body.appendChild(div);
});
</script>
"""
        html = html.replace("</body>", test_script + "</body>")
        test_html = os.path.abspath("templates/_test_pagination_dom.html")
        with open(test_html, "w", encoding="utf-8") as f:
            f.write(html)
        try:
            res = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2000",
                    f"file:///{test_html.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(
                r'<div id="pagination-test-result">(.*?)</div>', res.stdout
            )
            self.assertIsNotNone(
                match, f"Pagination test div was not rendered; exit={res.returncode}"
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(data.get("errors"), [])
            self.assertIsNone(data.get("caught"))
            self.assertEqual(data.get("page1_card_count"), 10)
            self.assertIn("1 - 10", data.get("info_text", ""))
            self.assertTrue(data.get("has_next_btn"))
            self.assertEqual(data.get("page2_card_count"), 10)
        finally:
            if os.path.exists(test_html):
                os.remove(test_html)


    def test_extension_and_web_action_buttons_consistency(self):
        """Verify that popup.js and app.js both provide pause, cancel, and delete buttons consistently."""
        with open("extension/popup.js", "r", encoding="utf-8") as f:
            popup_js = f.read()
        with open("static/js/app.js", "r", encoding="utf-8") as f:
            app_js = f.read()

        # 1. popup.js must have action-cancel and action-delete with trash icon
        self.assertIn("action-cancel", popup_js, "popup.js must support action-cancel")
        self.assertIn('title="취소"', popup_js, "popup.js cancel button must have title 취소")
        self.assertIn("action-pause", popup_js, "popup.js must support action-pause")
        self.assertIn("action-delete", popup_js, "popup.js must support action-delete")
        self.assertIn('polyline points="3 6 5 6 21 6"', popup_js, "popup.js delete button must use trash can icon")

        # 2. cancel event binding
        self.assertIn('card.querySelector(".action-cancel")', popup_js)
        self.assertIn('handleJobAction(job.id, "cancel")', popup_js)

        # 3. app.js also supports pause, cancel, and delete
        self.assertIn("cancelJob", app_js)
        self.assertIn("pauseJob", app_js)
        self.assertIn("deleteJob", app_js)
        self.assertIn("['downloading', 'queued', 'resolving', 'paused'].includes(job.status)", app_js)

    def test_multi_file_download_grouping_web_and_popup(self):
        """Verify multi-file downloads sharing group_id render as one collapsible card in Web UI and Extension Popup."""
        browser = find_browser_path()
        if not browser:
            self.skipTest("No Chrome or Edge browser installed for headless DOM test")

        mb10 = 10 * 1024 * 1024
        kb397 = int(397.3 * 1024)
        sample_jobs = [
            {
                "id": "13ccc84b",
                "group_id": "13ccc84b",
                "status": "completed",
                "service_name": "Direct",
                "filename": "하야리가미1 한글패치 v1.4.zip",
                "original_url": "https://blog.naver.com/catdog77777/224479656272",
                "source_url": "https://blog.naver.com/catdog77777/224479656272",
                "source_title": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "subfolder": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "downloaded_bytes": kb397,
                "total_bytes": kb397,
                "downloaded_str": "397.3 KB",
                "total_str": "397.3 KB",
                "progress": 100,
                "created_at": "2026-12-05 19:50:00",
                "completed_at": "2026-12-05 19:51:00",
            },
            {
                "id": "child_z01",
                "group_id": "13ccc84b",
                "status": "completed",
                "service_name": "Direct",
                "filename": "하야리가미1 한글패치 v1.4.z01",
                "original_url": "https://download.blog.naver.com/open/file1.z01",
                "source_url": "https://blog.naver.com/catdog77777/224479656272",
                "source_title": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "subfolder": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "downloaded_bytes": mb10,
                "total_bytes": mb10,
                "downloaded_str": "10.0 MB",
                "total_str": "10.0 MB",
                "progress": 100,
                "created_at": "2026-12-05 19:50:01",
                "completed_at": "2026-12-05 19:51:01",
            },
            {
                "id": "child_z02",
                "group_id": "13ccc84b",
                "status": "completed",
                "service_name": "Direct",
                "filename": "하야리가미1 한글패치 v1.4.z02",
                "original_url": "https://download.blog.naver.com/open/file2.z02",
                "source_url": "https://blog.naver.com/catdog77777/224479656272",
                "source_title": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "subfolder": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "downloaded_bytes": mb10,
                "total_bytes": mb10,
                "downloaded_str": "10.0 MB",
                "total_str": "10.0 MB",
                "progress": 100,
                "created_at": "2026-12-05 19:50:02",
                "completed_at": "2026-12-05 19:51:02",
            },
            {
                "id": "child_z03",
                "group_id": "13ccc84b",
                "status": "completed",
                "service_name": "Direct",
                "filename": "하야리가미1 한글패치 v1.4.z03",
                "original_url": "https://download.blog.naver.com/open/file3.z03",
                "source_url": "https://blog.naver.com/catdog77777/224479656272",
                "source_title": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "subfolder": "[PSP] 하야리가미 v1.4 (삼색이냥)",
                "downloaded_bytes": mb10,
                "total_bytes": mb10,
                "downloaded_str": "10.0 MB",
                "total_str": "10.0 MB",
                "progress": 100,
                "created_at": "2026-12-05 19:50:03",
                "completed_at": "2026-12-05 19:51:03",
            },
            {
                "id": "solo9999",
                "group_id": "solo9999",
                "status": "completed",
                "service_name": "GitHub",
                "filename": "dq5-ko-v1.0.zip",
                "original_url": "https://cafe.naver.com/aihangeul/287",
                "source_url": "https://cafe.naver.com/aihangeul/287",
                "source_title": "[PS2] 드래곤 퀘스트 5 v1.0 (killamax)",
                "subfolder": "[PS2] 드래곤 퀘스트 5 v1.0 (killamax)",
                "downloaded_bytes": 222 * 1024 * 1024,
                "total_bytes": 222 * 1024 * 1024,
                "downloaded_str": "222.0 MB",
                "total_str": "222.0 MB",
                "progress": 100,
                "created_at": "2026-12-05 19:40:00",
                "completed_at": "2026-12-05 19:45:00",
            },
            {
                "id": "act1",
                "group_id": "activegrp",
                "status": "downloading",
                "service_name": "Direct",
                "filename": "pack.part1.rar",
                "original_url": "https://example.com/pack.part1.rar",
                "source_title": "Active Pack",
                "subfolder": "Active Pack",
                "downloaded_bytes": 2 * 1024 * 1024,
                "total_bytes": 10 * 1024 * 1024,
                "downloaded_str": "2.0 MB",
                "total_str": "10.0 MB",
                "speed_bps": 1024 * 1024,
                "speed_str": "1.0 MB/s",
                "progress": 20,
                "created_at": "2026-12-05 19:55:00",
            },
            {
                "id": "act2",
                "group_id": "activegrp",
                "status": "queued",
                "service_name": "Direct",
                "filename": "pack.part2.rar",
                "original_url": "https://example.com/pack.part2.rar",
                "source_title": "Active Pack",
                "subfolder": "Active Pack",
                "downloaded_bytes": 0,
                "total_bytes": 10 * 1024 * 1024,
                "downloaded_str": "0 B",
                "total_str": "10.0 MB",
                "speed_bps": 0,
                "progress": 0,
                "created_at": "2026-12-05 19:55:01",
            },
        ]
        jobs_json = json.dumps(sample_jobs, ensure_ascii=False)

        # 1. Web Dashboard check
        with open("templates/index.html", "r", encoding="utf-8") as f:
            web_html = f.read()

        web_mock = f"""
<script>
window.__js_errors = [];
window.onerror = function(msg, url, lineNo, colNo, error) {{
  window.__js_errors.push({{msg: msg, line: lineNo, col: colNo}});
  return false;
}};
window.EventSource = function() {{
  return {{ addEventListener: function(){{}}, close: function(){{}} }};
}};
window.__sample_jobs = {jobs_json};
window.fetch = function(url) {{
  return Promise.resolve({{
    ok: true,
    status: 200,
    json: function() {{
      if (url.includes('/api/jobs')) return Promise.resolve({{jobs: window.__sample_jobs}});
      if (url.includes('/api/status')) return Promise.resolve({{jobs: window.__sample_jobs, active_count: 2, waiting_count: 0, completed_count: 5, failed_count: 0, upload_stats: {{}}, port: 7971}});
      if (url.includes('/api/server-info') || url.includes('/api/info')) return Promise.resolve({{app_name: 'RemoteDownloader', port: 7971, capture_source_page: false}});
      if (url.includes('/api/kone/status')) return Promise.resolve({{enabled: false, last_check_time: null, seen_posts_count: 0, recent_logs: []}});
      if (url.includes('/api/settings')) return Promise.resolve({{download_dir: 'C:/downloads', capture_source_page: false}});
      return Promise.resolve({{success: true}});
    }}
  }});
}};
</script>
"""
        web_html = web_html.replace("<head>", "<head>" + web_mock)
        web_html = web_html.replace(
            'href="/static/css/style.css"', 'href="../static/css/style.css"'
        )
        web_html = re.sub(
            r'<script\s+src="/static/js/app\.js[^"]*"',
            '<script src="../static/js/app.js"',
            web_html,
        )
        web_test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 80));
  var res = { errors: window.__js_errors };
  try {
    jobsMap.clear();
    window.__sample_jobs.forEach(function(j) { jobsMap.set(j.id, Object.assign({}, j)); });
    updateJobCounts();
    switchTab('completed');

    var cards = document.querySelectorAll('#jobsList .job-item');
    var groupCards = document.querySelectorAll('#jobsList .job-group-card');
    res.completed_cards = cards.length;
    res.completed_group_cards = groupCards.length;
    res.completed_badge = (document.getElementById('completedCountBadge') || {}).textContent || '';
    res.active_badge = (document.getElementById('activeCountBadge') || {}).textContent || '';
    var titleEl = document.querySelector('#group-13ccc84b .job-filename');
    res.group_title = titleEl ? titleEl.textContent : '';
    var bytesEl = document.getElementById('group-bytes-13ccc84b');
    res.group_bytes = bytesEl ? bytesEl.textContent : '';

    var childrenBox = document.getElementById('group-children-13ccc84b');
    res.initially_expanded = !!(childrenBox && childrenBox.classList.contains('show'));
    var toggleBtn = document.querySelector('#group-13ccc84b .btn-group-toggle');
    if (toggleBtn) toggleBtn.click();
    childrenBox = document.getElementById('group-children-13ccc84b');
    res.after_expand = !!(childrenBox && childrenBox.classList.contains('show'));
    res.child_rows = document.querySelectorAll('#group-children-13ccc84b .job-group-child').length;
    toggleBtn = document.querySelector('#group-13ccc84b .btn-group-toggle');
    if (toggleBtn) toggleBtn.click();
    childrenBox = document.getElementById('group-children-13ccc84b');
    res.after_collapse = !!(childrenBox && childrenBox.classList.contains('show'));

    // Active tab + in-place progress update check
    switchTab('active');
    res.active_group_cards = document.querySelectorAll('#jobsList .job-group-card').length;
    var act1 = jobsMap.get('act1');
    act1.downloaded_bytes = 6 * 1024 * 1024;
    act1.downloaded_str = '6.0 MB';
    act1.progress = 60;
    act1.speed_bps = 2 * 1024 * 1024;
    act1.speed_str = '2.0 MB/s';
    updateJobProgressOnly(act1);
    var gFill = document.getElementById('group-prog-fill-activegrp');
    var gBytes = document.getElementById('group-bytes-activegrp');
    res.active_group_fill = gFill ? gFill.style.width : '';
    res.active_group_bytes = gBytes ? gBytes.textContent : '';
  } catch (e) {
    res.caught = String(e);
  }
  var div = document.createElement('div');
  div.id = 'group-web-result';
  div.textContent = JSON.stringify(res);
  document.body.appendChild(div);
});
</script>
"""
        web_html = web_html.replace("</body>", web_test_script + "</body>")
        web_test_path = os.path.abspath("templates/_test_group_web_dom.html")
        with open(web_test_path, "w", encoding="utf-8") as f:
            f.write(web_html)
        try:
            proc = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2500",
                    f"file:///{web_test_path.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(
                r'<div id="group-web-result">(.*?)</div>', proc.stdout
            )
            self.assertIsNotNone(
                match, f"Web group test div missing; stderr={proc.stderr[-1500:]}"
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(data.get("errors"), [])
            self.assertIsNone(data.get("caught"))
            self.assertEqual(data.get("completed_cards"), 2)
            self.assertEqual(data.get("completed_group_cards"), 1)
            self.assertEqual(data.get("completed_badge"), "2")
            self.assertEqual(data.get("active_badge"), "1")
            self.assertIn("[PSP] 하야리가미 v1.4 (삼색이냥)", data.get("group_title", ""))
            self.assertIn("30.4 MB", data.get("group_bytes", ""))
            self.assertFalse(data.get("initially_expanded"))
            self.assertTrue(data.get("after_expand"))
            self.assertEqual(data.get("child_rows"), 4)
            self.assertFalse(data.get("after_collapse"))
            self.assertEqual(data.get("active_group_cards"), 1)
            self.assertEqual(data.get("active_group_fill"), "30%")
            self.assertIn("6.0 MB / 20.0 MB", data.get("active_group_bytes", ""))
        finally:
            if os.path.exists(web_test_path):
                os.remove(web_test_path)

        # 2. Extension Popup check
        with open("extension/popup.html", "r", encoding="utf-8") as f:
            popup_html = f.read()

        popup_mock = f"""
<script>
window.__js_errors = [];
window.onerror = function(msg, url, lineNo, colNo, error) {{
  window.__js_errors.push({{msg: msg, line: lineNo, col: colNo}});
  return false;
}};
window.__sample_jobs = {jobs_json};
window.chrome = {{
  storage: {{
    local: {{
      get: function(keys, cb) {{ cb && cb({{}}); return Promise.resolve({{}}); }},
      set: function(items, cb) {{ cb && cb(); return Promise.resolve(); }}
    }}
  }},
  tabs: {{
    query: function(opts, cb) {{ cb && cb([{{url: 'https://example.com/test', title: 'Test'}}]); }}
  }}
}};
window.fetch = function(url) {{
  return Promise.resolve({{
    ok: true,
    status: 200,
    json: function() {{
      if (url.includes('/api/jobs')) return Promise.resolve({{jobs: window.__sample_jobs}});
      return Promise.resolve({{jobs: window.__sample_jobs, download_dir: 'C:/downloads', success: true}});
    }}
  }});
}};
</script>
"""
        popup_html = popup_html.replace("<head>", "<head>" + popup_mock)
        popup_test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 120));
  var res = { errors: window.__js_errors };
  try {
    var compTab = document.querySelector('[data-tab="completed"]');
    if (compTab) compTab.click();
    await new Promise(r => setTimeout(r, 60));

    res.tab_completed = (document.getElementById('tabCountCompleted') || {}).textContent || '';
    res.tab_active = (document.getElementById('tabCountActive') || {}).textContent || '';
    res.cards = document.querySelectorAll('#jobsList .job-card').length;
    res.group_cards = document.querySelectorAll('#jobsList .job-group-card').length;
    var gCard = document.querySelector('#jobsList .job-group-card');
    res.group_bytes = gCard ? ((gCard.querySelector('.job-bytes') || {}).textContent || '') : '';
    var children = gCard ? gCard.querySelector('.popup-group-children') : null;
    res.initially_expanded = !!(children && children.classList.contains('show'));
    var toggleBtn = gCard ? gCard.querySelector('.popup-group-toggle-btn') : null;
    if (toggleBtn) toggleBtn.click();
    await new Promise(r => setTimeout(r, 40));
    gCard = document.querySelector('#jobsList .job-group-card');
    children = gCard ? gCard.querySelector('.popup-group-children') : null;
    res.after_expand = !!(children && children.classList.contains('show'));
    res.child_rows = gCard ? gCard.querySelectorAll('.popup-group-child').length : 0;
  } catch (e) {
    res.caught = String(e);
  }
  var div = document.createElement('div');
  div.id = 'group-popup-result';
  div.textContent = JSON.stringify(res);
  document.body.appendChild(div);
});
</script>
"""
        popup_html = popup_html.replace("</body>", popup_test_script + "</body>")
        popup_test_path = os.path.abspath("extension/_test_group_popup_dom.html")
        with open(popup_test_path, "w", encoding="utf-8") as f:
            f.write(popup_html)
        try:
            proc = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2500",
                    f"file:///{popup_test_path.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(
                r'<div id="group-popup-result">(.*?)</div>', proc.stdout
            )
            self.assertIsNotNone(
                match, f"Popup group test div missing; stderr={proc.stderr[-1500:]}"
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(data.get("errors"), [])
            self.assertIsNone(data.get("caught"))
            self.assertEqual(data.get("tab_completed"), "2")
            self.assertEqual(data.get("tab_active"), "1")
            self.assertEqual(data.get("cards"), 2)
            self.assertEqual(data.get("group_cards"), 1)
            self.assertIn("30.4 MB", data.get("group_bytes", ""))
            self.assertFalse(data.get("initially_expanded"))
            self.assertTrue(data.get("after_expand"))
            self.assertEqual(data.get("child_rows"), 4)
        finally:
            if os.path.exists(popup_test_path):
                os.remove(popup_test_path)

    def test_force_download_button_web_and_popup(self):
        """HTML 차단 실패 작업(단일 및 그룹 하위 파일)에 강제 다운로드 버튼이 표시되고 force=true로 retry 호출되는지 검증."""
        browser = find_browser_path()
        if not browser:
            self.skipTest("Chrome/Edge browser not available")

        sample_jobs = [
            {
                "id": "single_html_fail",
                "original_url": "https://example.com/files/SFC_Patcher.html",
                "filename": "SFC_Patcher.html",
                "status": "failed",
                "progress": 0,
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "downloaded_str": "0 B",
                "total_str": "알 수 없음",
                "error_message": "다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다.",
                "service_name": "Direct",
                "created_at": "2026-12-09 20:10:00",
                "is_auto": False,
            },
            {
                "id": "single_net_fail",
                "original_url": "https://example.com/files/broken.zip",
                "filename": "broken.zip",
                "status": "failed",
                "progress": 0,
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "downloaded_str": "0 B",
                "total_str": "알 수 없음",
                "error_message": "연결 시간이 초과되었습니다.",
                "service_name": "Direct",
                "created_at": "2026-12-09 20:09:00",
                "is_auto": False,
            },
            {
                "id": "grp_ok",
                "group_id": "grp_html_case",
                "group_title": "테스트 패치 묶음",
                "original_url": "https://example.com/files/readme.zip",
                "filename": "readme.zip",
                "status": "completed",
                "progress": 100,
                "downloaded_bytes": 1024,
                "total_bytes": 1024,
                "downloaded_str": "1.0 KB",
                "total_str": "1.0 KB",
                "service_name": "Direct",
                "created_at": "2026-12-09 20:08:00",
                "is_auto": False,
            },
            {
                "id": "grp_html_fail",
                "group_id": "grp_html_case",
                "group_title": "테스트 패치 묶음",
                "original_url": "https://example.com/files/web_patcher.html",
                "filename": "web_patcher.html",
                "status": "failed",
                "progress": 0,
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "downloaded_str": "0 B",
                "total_str": "알 수 없음",
                "error_message": "다운로드 링크가 아닌 웹페이지(HTML)가 수신되었습니다.",
                "service_name": "Direct",
                "created_at": "2026-12-09 20:08:01",
                "is_auto": False,
            },
        ]
        jobs_json = json.dumps(sample_jobs, ensure_ascii=False)

        # 1. Web Dashboard check
        with open("templates/index.html", "r", encoding="utf-8") as f:
            web_html = f.read()

        web_mock = f"""
<script>
window.__js_errors = [];
window.__fetch_calls = [];
window.onerror = function(msg, url, lineNo, colNo, error) {{
  window.__js_errors.push({{msg: msg, line: lineNo, col: colNo}});
  return false;
}};
window.EventSource = function() {{
  return {{ addEventListener: function(){{}}, close: function(){{}} }};
}};
window.__sample_jobs = {jobs_json};
window.fetch = function(url, opts) {{
  window.__fetch_calls.push({{url: String(url), method: (opts && opts.method) || 'GET', body: (opts && opts.body) || null}});
  return Promise.resolve({{
    ok: true,
    status: 200,
    json: function() {{
      if (url.includes('/api/jobs')) return Promise.resolve({{jobs: window.__sample_jobs}});
      if (url.includes('/api/status')) return Promise.resolve({{jobs: window.__sample_jobs, active_count: 0, waiting_count: 0, completed_count: 1, failed_count: 3, upload_stats: {{}}, port: 7971}});
      if (url.includes('/api/server-info') || url.includes('/api/info')) return Promise.resolve({{app_name: 'RemoteDownloader', port: 7971, capture_source_page: false}});
      if (url.includes('/api/kone/status')) return Promise.resolve({{enabled: false, last_check_time: null, seen_posts_count: 0, recent_logs: []}});
      if (url.includes('/api/settings')) return Promise.resolve({{download_dir: 'C:/downloads', capture_source_page: false}});
      return Promise.resolve({{success: true}});
    }}
  }});
}};
</script>
"""
        web_html = web_html.replace("<head>", "<head>" + web_mock)
        web_html = web_html.replace(
            'href="/static/css/style.css"', 'href="../static/css/style.css"'
        )
        web_html = re.sub(
            r'<script\s+src="/static/js/app\.js[^"]*"',
            '<script src="../static/js/app.js"',
            web_html,
        )
        web_test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 80));
  var res = { errors: window.__js_errors };
  try {
    jobsMap.clear();
    window.__sample_jobs.forEach(function(j) { jobsMap.set(j.id, Object.assign({}, j)); });
    updateJobCounts();
    switchTab('failed');

    var singleHtmlCard = document.getElementById('job-single_html_fail');
    var singleNetCard = document.getElementById('job-single_net_fail');
    var groupCard = document.getElementById('group-grp_html_case');

    res.single_html_has_mini_btn = !!(singleHtmlCard && singleHtmlCard.querySelector('.btn-force-dl-mini'));
    res.single_html_has_action_btn = !!(singleHtmlCard && singleHtmlCard.querySelector('.action-btn.force-dl'));
    res.single_net_has_btn = !!(singleNetCard && (singleNetCard.querySelector('.btn-force-dl-mini') || singleNetCard.querySelector('.action-btn.force-dl')));
    res.group_has_action_btn = !!(groupCard && groupCard.querySelector('.action-btn.force-dl'));

    // Expand group and inspect child force-download button
    var toggleBtn = groupCard ? groupCard.querySelector('.btn-group-toggle') : null;
    if (toggleBtn) toggleBtn.click();
    var childRow = document.getElementById('job-grp_html_fail');
    var childForceBtn = childRow ? childRow.querySelector('.btn-force-dl-mini') : null;
    res.group_child_has_btn = !!childForceBtn;

    window.__fetch_calls = [];
    if (childForceBtn) {
      childForceBtn.click();
      await new Promise(r => setTimeout(r, 50));
    }
    res.retry_calls = window.__fetch_calls.filter(function(c) { return c.url.includes('/api/jobs/grp_html_fail/retry'); });
  } catch (e) {
    res.caught = String(e);
  }
  var div = document.createElement('div');
  div.id = 'force-web-result';
  div.textContent = JSON.stringify(res);
  document.body.appendChild(div);
});
</script>
"""
        web_html = web_html.replace("</body>", web_test_script + "</body>")
        web_test_path = os.path.abspath("templates/_test_force_web_dom.html")
        with open(web_test_path, "w", encoding="utf-8") as f:
            f.write(web_html)
        try:
            proc = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2500",
                    f"file:///{web_test_path.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(
                r'<div id="force-web-result">(.*?)</div>', proc.stdout
            )
            self.assertIsNotNone(
                match, f"Web force test div missing; stderr={proc.stderr[-1500:]}"
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(data.get("errors"), [])
            self.assertIsNone(data.get("caught"))
            self.assertTrue(data.get("single_html_has_mini_btn"))
            self.assertTrue(data.get("single_html_has_action_btn"))
            self.assertFalse(data.get("single_net_has_btn"))
            self.assertTrue(data.get("group_has_action_btn"))
            self.assertTrue(data.get("group_child_has_btn"))
            retry_calls = data.get("retry_calls") or []
            self.assertEqual(len(retry_calls), 1)
            self.assertEqual(retry_calls[0]["method"], "POST")
            body = json.loads(retry_calls[0]["body"] or "{}")
            self.assertTrue(body.get("force"))
            self.assertTrue(body.get("allow_html"))
        finally:
            if os.path.exists(web_test_path):
                os.remove(web_test_path)

        # 2. Extension Popup check
        with open("extension/popup.html", "r", encoding="utf-8") as f:
            popup_html = f.read()

        popup_mock = f"""
<script>
window.__js_errors = [];
window.__fetch_calls = [];
window.onerror = function(msg, url, lineNo, colNo, error) {{
  window.__js_errors.push({{msg: msg, line: lineNo, col: colNo}});
  return false;
}};
window.__sample_jobs = {jobs_json};
window.chrome = {{
  storage: {{
    local: {{
      get: function(keys, cb) {{ cb && cb({{}}); return Promise.resolve({{}}); }},
      set: function(items, cb) {{ cb && cb(); return Promise.resolve(); }}
    }}
  }},
  tabs: {{
    query: function(opts, cb) {{ cb && cb([{{url: 'https://example.com/test', title: 'Test'}}]); }}
  }}
}};
window.fetch = function(url, opts) {{
  window.__fetch_calls.push({{url: String(url), method: (opts && opts.method) || 'GET', body: (opts && opts.body) || null}});
  return Promise.resolve({{
    ok: true,
    status: 200,
    json: function() {{
      if (url.includes('/api/jobs') && (!opts || !opts.method || opts.method === 'GET')) return Promise.resolve({{jobs: window.__sample_jobs}});
      return Promise.resolve({{jobs: window.__sample_jobs, download_dir: 'C:/downloads', success: true}});
    }}
  }});
}};
</script>
"""
        popup_html = popup_html.replace("<head>", "<head>" + popup_mock)
        popup_test_script = """
<script>
document.addEventListener('DOMContentLoaded', async function() {
  await new Promise(r => setTimeout(r, 120));
  var res = { errors: window.__js_errors };
  try {
    var failTab = document.querySelector('[data-tab="failed"]');
    if (failTab) failTab.click();
    await new Promise(r => setTimeout(r, 60));

    var singleHtmlCard = document.getElementById('job-single_html_fail');
    var singleNetCard = document.getElementById('job-single_net_fail');
    var gCard = document.getElementById('group-grp_html_case');

    res.single_html_has_btn = !!(singleHtmlCard && singleHtmlCard.querySelector('.popup-force-dl-btn'));
    res.single_net_has_btn = !!(singleNetCard && (singleNetCard.querySelector('.popup-force-dl-btn') || singleNetCard.querySelector('.action-force-dl')));
    res.group_has_btn = !!(gCard && gCard.querySelector('.group-action-force-dl'));

    var toggleBtn = gCard ? gCard.querySelector('.popup-group-toggle-btn') : null;
    if (toggleBtn) toggleBtn.click();
    await new Promise(r => setTimeout(r, 40));

    gCard = document.getElementById('group-grp_html_case');
    var childRow = gCard ? gCard.querySelector('[data-child-id="grp_html_fail"]') : null;
    var childForceBtn = childRow ? childRow.querySelector('.popup-force-dl-btn') : null;
    res.group_child_has_btn = !!childForceBtn;

    window.__fetch_calls = [];
    if (childForceBtn) {
      childForceBtn.click();
      await new Promise(r => setTimeout(r, 50));
    }
    res.retry_calls = window.__fetch_calls.filter(function(c) { return c.url.includes('/api/jobs/grp_html_fail/retry'); });
  } catch (e) {
    res.caught = String(e);
  }
  var div = document.createElement('div');
  div.id = 'force-popup-result';
  div.textContent = JSON.stringify(res);
  document.body.appendChild(div);
});
</script>
"""
        popup_html = popup_html.replace("</body>", popup_test_script + "</body>")
        popup_test_path = os.path.abspath("extension/_test_force_popup_dom.html")
        with open(popup_test_path, "w", encoding="utf-8") as f:
            f.write(popup_html)
        try:
            proc = subprocess.run(
                [
                    browser,
                    "--headless",
                    f"--user-data-dir={self.browser_profile}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--dump-dom",
                    "--virtual-time-budget=2500",
                    f"file:///{popup_test_path.replace(os.sep, '/')}",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            match = re.search(
                r'<div id="force-popup-result">(.*?)</div>', proc.stdout
            )
            self.assertIsNotNone(
                match, f"Popup force test div missing; stderr={proc.stderr[-1500:]}"
            )
            assert match is not None
            data = json.loads(match.group(1))
            self.assertEqual(data.get("errors"), [])
            self.assertIsNone(data.get("caught"))
            self.assertTrue(data.get("single_html_has_btn"))
            self.assertFalse(data.get("single_net_has_btn"))
            self.assertTrue(data.get("group_has_btn"))
            self.assertTrue(data.get("group_child_has_btn"))
            retry_calls = data.get("retry_calls") or []
            self.assertEqual(len(retry_calls), 1)
            self.assertEqual(retry_calls[0]["method"], "POST")
            body = json.loads(retry_calls[0]["body"] or "{}")
            self.assertTrue(body.get("force"))
            self.assertTrue(body.get("allow_html"))
        finally:
            if os.path.exists(popup_test_path):
                os.remove(popup_test_path)


if __name__ == "__main__":
    unittest.main()

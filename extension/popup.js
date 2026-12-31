/**
 * 원격 다운로더 크롬 확장 팝업 스크립트
 */

// UI 요소
const statusBadge = document.getElementById("statusBadge");
const statusText = document.getElementById("statusText");

const totalSpeedText = document.getElementById("totalSpeedText");
const refreshBtn = document.getElementById("refreshBtn");

const settingsBtn = document.getElementById("settingsBtn");
const settingsModal = document.getElementById("settingsModal");
const closeSettingsModal = document.getElementById("closeSettingsModal");

const sendCurrentTabBtn = document.getElementById("sendCurrentTabBtn");
const scanSection = document.getElementById("scanSection");
const scanCountBadge = document.getElementById("scanCountBadge");
const scanSelectAll = document.getElementById("scanSelectAll");
const closeScanBtn = document.getElementById("closeScanBtn");
const scanListContainer = document.getElementById("scanListContainer");
const scanSubfolderInput = document.getElementById("scanSubfolderInput");
const sendScannedBtn = document.getElementById("sendScannedBtn");
const selectedScanCount = document.getElementById("selectedScanCount");

let scannedLinks = [];

const tabBtns = document.querySelectorAll(".tab-btn");
const tabCountActive = document.getElementById("tabCountActive");
const tabCountCompleted = document.getElementById("tabCountCompleted");
const tabCountFailed = document.getElementById("tabCountFailed");
const tabCountAll = document.getElementById("tabCountAll");
const tabActionsBar = document.getElementById("tabActionsBar");
const btnClearCompleted = document.getElementById("btnClearCompleted");
const btnClearFailed = document.getElementById("btnClearFailed");

const jobsList = document.getElementById("jobsList");
const jobsEmpty = document.getElementById("jobsEmpty");
const emptyMsg = document.getElementById("emptyMsg");

const toggleDirectAdd = document.getElementById("toggleDirectAdd");
const directAddContent = document.getElementById("directAddContent");
const manualUrlInput = document.getElementById("manualUrlInput");
const manualSubfolderInput = document.getElementById("manualSubfolderInput");
const manualPasswordInput = document.getElementById("manualPasswordInput");
const pasteManualBtn = document.getElementById("pasteManualBtn");
const sendManualBtn = document.getElementById("sendManualBtn");

const serverUrlInput = document.getElementById("serverUrlInput");
const usernameInput = document.getElementById("usernameInput");
const passwordInput = document.getElementById("passwordInput");
const clipboardAutoFillCheck = document.getElementById("clipboardAutoFillCheck");
const clipboardCopyPromptCheck = document.getElementById("clipboardCopyPromptCheck");
const autoSendOnArrivalCheck = document.getElementById("autoSendOnArrivalCheck");
const autoCloseTabOnSuccessCheck = document.getElementById("autoCloseTabOnSuccessCheck");
const watcherListScanCheck = document.getElementById("watcherListScanCheck");
const watcherBoardScanWrap = document.getElementById("watcherBoardScanWrap");
const watcherBoardScanBtn = document.getElementById("watcherBoardScanBtn");
const watcherBoardScanLabel = document.getElementById("watcherBoardScanLabel");
let matchedWatcherPlugin = null;
const interceptDownloadsCheck = document.getElementById("interceptDownloadsCheck");
const interceptDownloadsMode = document.getElementById("interceptDownloadsMode");
const interceptDownloadsScope = document.getElementById("interceptDownloadsScope");
const interceptScopeGroup = document.getElementById("interceptScopeGroup");
const quickInterceptToggle = document.getElementById("quickInterceptToggle");
const quickInterceptText = document.getElementById("quickInterceptText");

function syncQuickInterceptUI(enabled) {
  if (!quickInterceptToggle) return;
  const on = enabled !== false;
  quickInterceptToggle.classList.toggle("active", on);
  if (quickInterceptText) {
    quickInterceptText.textContent = on ? "🧲 가로채기 ON" : "🧲 가로채기 OFF";
  }
}
const testConnBtn = document.getElementById("testConnBtn");
const saveSettingsBtn = document.getElementById("saveSettingsBtn");
const testResult = document.getElementById("testResult");
const openWebDashboardLink = document.getElementById("openWebDashboardLink");
const popupToast = document.getElementById("popupToast");

// 깃허브 최신 릴리즈 업데이트 요소
const updateBanner = document.getElementById("updateBanner");
const updateVersionText = document.getElementById("updateVersionText");
const updateNotesLink = document.getElementById("updateNotesLink");
const applyUpdateBtn = document.getElementById("applyUpdateBtn");
const remoteUpdateModal = document.getElementById("remoteUpdateModal");
const closeRemoteUpdateModal = document.getElementById("closeRemoteUpdateModal");
const remoteUpdateDesc = document.getElementById("remoteUpdateDesc");
const remoteUpdateStatus = document.getElementById("remoteUpdateStatus");
const selectExtFolderUpdateBtn = document.getElementById("selectExtFolderUpdateBtn");
const reselectExtFolderBtn = document.getElementById("reselectExtFolderBtn");
const downloadExtZipBtn = document.getElementById("downloadExtZipBtn");

const popupPagination = document.getElementById("popupPagination");
const popupPrevBtn = document.getElementById("popupPrevBtn");
const popupNextBtn = document.getElementById("popupNextBtn");
const popupPageText = document.getElementById("popupPageText");

// 상태 관리
let currentTab = "active";
let cachedJobs = [];
const POPUP_PAGE_SIZE = 10;
let popupCurrentPage = 1;
let baseDownloadDir = "";
let pollTimer = null;
let isFetching = false;
let isServerConnected = false;
let toastTimer = null;
let latestReleaseData = null;
let cachedExtDirHandle = null;
let isClientFolderUpdating = false;
let autoFilledClipboardRawText = "";
const UPDATE_CHECK_CACHE_MS = 3 * 60 * 1000; // 3분 캐시

function isLocalServerUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    const host = (parsed.hostname || "").toLowerCase();
    return host === "localhost" || host === "127.0.0.1" || host === "::1" || host === "[::1]";
  } catch (e) {
    return false;
  }
}
const EXT_ALLOWED_EXTENSIONS = new Set([
  ".js",
  ".html",
  ".css",
  ".json",
  ".png",
  ".svg",
  ".jpg",
  ".jpeg",
  ".gif",
  ".ico",
]);

async function fetchWithTimeout(url, options = {}, timeoutMs = 2500) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, Object.assign({}, options, { signal: controller.signal }));
  } finally {
    clearTimeout(timer);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  await loadSettings();
  setupEventListeners();

  const params = new URLSearchParams(window.location.search);
  const isStandaloneUpdate = params.get("standaloneUpdate") === "1";
  const openSettingsParam = params.get("openSettings") === "1";

  if (isStandaloneUpdate) {
    document.body.classList.add("standalone-update-page");
    await openRemoteUpdateModal(true);
    checkForExtensionUpdate(true)
      .then(() => {
        if (!isClientFolderUpdating) {
          updateRemoteModalText();
        }
      })
      .catch(() => {});
    return;
  }

  const needsInitialSetup = !passwordInput || !passwordInput.value.trim();
  let autoOpenedInitialSettings = false;
  if ((openSettingsParam || needsInitialSetup) && settingsModal) {
    autoOpenedInitialSettings = needsInitialSetup && !openSettingsParam;
    if (autoOpenedInitialSettings) {
      settingsModal.addEventListener(
        "input",
        () => {
          autoOpenedInitialSettings = false;
        },
        true
      );
    }
    settingsModal.classList.add("show");
    if (
      serverUrlInput &&
      document.activeElement !== usernameInput &&
      document.activeElement !== passwordInput
    ) {
      try {
        serverUrlInput.focus();
      } catch (e) {}
    }
  }

  await tryAutoFillFromClipboard();
  await tryAutoFillRetroDbSubfolder();

  // 최신 릴리즈 확인 (백그라운드에서 비동기 체크)
  checkForExtensionUpdate();

  const isConnected = await checkConnection();
  if (isConnected) {
    if (autoOpenedInitialSettings && settingsModal) {
      settingsModal.classList.remove("show");
    }
    await fetchJobs();
    startPolling();
    checkMatchedWatcherBoardForActiveTab();
  }
});

window.addEventListener("pagehide", () => {
  stopPolling();
});

function showPopupToast(message, isError = false) {
  if (!popupToast) return;
  if (toastTimer) clearTimeout(toastTimer);
  popupToast.textContent = message;
  popupToast.className = `popup-toast show${isError ? " error" : ""}`;
  toastTimer = setTimeout(() => {
    popupToast.classList.remove("show");
  }, 2600);
}

function setupEventListeners() {
  // 탭 전환
  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      tabBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      currentTab = btn.getAttribute("data-tab") || "active";
      popupCurrentPage = 1;
      renderJobs();
    });
  });

  // 완료 / 실패 목록 비우기 버튼
  if (btnClearCompleted) {
    btnClearCompleted.addEventListener("click", async () => {
      const serverUrl = normalizeServerUrl(serverUrlInput.value);
      if (!serverUrl) return;
      const completedCount = cachedJobs.filter((j) => j.status === "completed").length;
      if (completedCount === 0) return;
      try {
        const res = await fetch(`${serverUrl}/api/jobs/clear`, {
          method: "POST",
          credentials: "omit",
          headers: getAuthHeaders(),
          body: JSON.stringify({ filter: "completed" }),
        });
        if (res.ok) {
          showPopupToast(`완료된 작업 ${completedCount}개를 비웠습니다.`);
          await fetchJobs();
        }
      } catch (err) {
        showPopupToast("완료 목록 비우기 실패", true);
      }
    });
  }

  if (btnClearFailed) {
    btnClearFailed.addEventListener("click", async () => {
      const serverUrl = normalizeServerUrl(serverUrlInput.value);
      if (!serverUrl) return;
      const failedCount = cachedJobs.filter((j) => ["failed", "cancelled"].includes(j.status)).length;
      if (failedCount === 0) return;
      try {
        const res = await fetch(`${serverUrl}/api/jobs/clear`, {
          method: "POST",
          credentials: "omit",
          headers: getAuthHeaders(),
          body: JSON.stringify({ filter: "failed" }),
        });
        if (res.ok) {
          showPopupToast(`실패/취소 작업 ${failedCount}개를 비웠습니다.`);
          await fetchJobs();
        }
      } catch (err) {
        showPopupToast("실패 목록 비우기 실패", true);
      }
    });
  }


  // 새로고침 버튼
  if (refreshBtn) {
    refreshBtn.addEventListener("click", async () => {
      refreshBtn.style.transform = "rotate(360deg)";
      refreshBtn.style.transition = "transform 0.5s ease";
      setTimeout(() => {
        refreshBtn.style.transform = "";
        refreshBtn.style.transition = "";
      }, 500);
      if (!isServerConnected) {
        const ok = await checkConnection();
        if (ok) {
          await fetchJobs();
        }
        return;
      }
      await fetchJobs();
    });
  }

  // 스마트 현재 페이지 다운로드 버튼 (직링크 즉시 전송 / 게시글 자동 스캔 통합)
  if (sendCurrentTabBtn) {
    sendCurrentTabBtn.addEventListener("click", smartDownloadCurrentPage);
  }

  // 스캔 창 닫기 버튼
  if (closeScanBtn) {
    closeScanBtn.addEventListener("click", () => {
      if (scanSection) scanSection.classList.add("hidden");
    });
  }

  // 스캔 전체 선택/해제 토글
  if (scanSelectAll) {
    scanSelectAll.addEventListener("change", (e) => {
      const isChecked = e.target.checked;
      if (scanListContainer) {
        const checkboxes = scanListContainer.querySelectorAll("input[type='checkbox']");
        checkboxes.forEach((cb) => {
          cb.checked = isChecked;
        });
        updateSelectedScanCount();
      }
    });
  }

  // 선택한 스캔 항목 전송 버튼
  if (sendScannedBtn) {
    sendScannedBtn.addEventListener("click", sendSelectedScannedLinks);
  }

  // 직접 추가 영역은 항상 펼침 유지 (폴딩 비활성화)
  if (directAddContent && !directAddContent.classList.contains("show")) {
    directAddContent.classList.add("show");
  }

  // 직접 입력 붙여넣기 / 전송 버튼 및 Ctrl+Enter 단축키
  if (pasteManualBtn) {
    pasteManualBtn.addEventListener("click", pasteClipboardToManualInput);
  }
  if (sendManualBtn) {
    sendManualBtn.addEventListener("click", sendManualUrl);
  }
  if (manualUrlInput) {
    manualUrlInput.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        sendManualUrl();
      }
    });
  }

  // 드래그 앤 드롭 지원
  if (manualUrlInput) {
    manualUrlInput.addEventListener("dragover", (e) => {
      e.preventDefault();
      manualUrlInput.style.borderColor = "var(--border-focus)";
    });
    manualUrlInput.addEventListener("dragleave", (e) => {
      e.preventDefault();
      manualUrlInput.style.borderColor = "";
    });
    manualUrlInput.addEventListener("drop", (e) => {
      e.preventDefault();
      manualUrlInput.style.borderColor = "";

      let targetText = "";
      const html = e.dataTransfer.getData("text/html");
      if (html) {
        try {
          const parser = new DOMParser();
          const doc = parser.parseFromString(html, "text/html");
          const a = doc.querySelector("a[href]");
          if (a) {
            const href = a.getAttribute("href");
            const linkText = a.textContent.trim();
            if (linkText && !linkText.startsWith("http://") && !linkText.startsWith("https://") && linkText.includes(".")) {
              targetText = `${href} | ${linkText}`;
            } else if (href) {
              targetText = href;
            }
          }
        } catch (err) {}
      }

      if (!targetText) {
        targetText = (e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain") || "").trim();
      }

      if (targetText) {
        if (!directAddContent.classList.contains("show")) {
          directAddContent.classList.add("show");
        }
        manualUrlInput.value = (manualUrlInput.value ? manualUrlInput.value + "\n" : "") + targetText;
      }
    });
  }

  // 설정 모달 열기 및 닫기
  if (settingsBtn) {
    settingsBtn.addEventListener("click", () => {
      if (!settingsModal) return;
      if (settingsModal.classList.contains("show")) {
        settingsModal.classList.remove("show");
        return;
      }
      if (remoteUpdateModal) remoteUpdateModal.classList.remove("show");
      settingsModal.classList.add("show");
    });
  }
  if (closeSettingsModal) {
    closeSettingsModal.addEventListener("click", () => {
      if (settingsModal) settingsModal.classList.remove("show");
    });
  }
  if (settingsModal) {
    settingsModal.addEventListener("click", (e) => {
      if (e.target === settingsModal) {
        settingsModal.classList.remove("show");
      }
    });
  }

  // 설정 입력창에서 Enter 키로 즉시 저장
  [serverUrlInput, usernameInput, passwordInput].forEach((input) => {
    if (input) {
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          saveSettings();
        }
      });
    }
  });

  // 연결 테스트 버튼
  if (testConnBtn) {
    testConnBtn.addEventListener("click", runConnectionTest);
  }

  // 설정 저장 버튼
  if (saveSettingsBtn) {
    saveSettingsBtn.addEventListener("click", saveSettings);
  }

  // 클립보드 옵션 체크박스 즉시 저장
  if (clipboardAutoFillCheck) {
    clipboardAutoFillCheck.addEventListener("change", () => {
      setStorageConfig({ clipboardAutoFill: clipboardAutoFillCheck.checked });
    });
  }
  if (clipboardCopyPromptCheck) {
    clipboardCopyPromptCheck.addEventListener("change", () => {
      setStorageConfig({ clipboardCopyPrompt: clipboardCopyPromptCheck.checked });
    });
  }
  if (autoSendOnArrivalCheck) {
    autoSendOnArrivalCheck.addEventListener("change", () => {
      setStorageConfig({ autoSendOnArrival: autoSendOnArrivalCheck.checked });
    });
  }
  if (autoCloseTabOnSuccessCheck) {
    autoCloseTabOnSuccessCheck.addEventListener("change", () => {
      setStorageConfig({ autoCloseTabOnSuccess: autoCloseTabOnSuccessCheck.checked });
    });
  }
  if (watcherListScanCheck) {
    watcherListScanCheck.addEventListener("change", () => {
      setStorageConfig({ watcherListScanEnabled: watcherListScanCheck.checked });
      if (!watcherListScanCheck.checked && watcherBoardScanWrap) {
        watcherBoardScanWrap.classList.add("hidden");
      } else if (watcherListScanCheck.checked) {
        checkMatchedWatcherBoardForActiveTab();
      }
    });
  }
  if (watcherBoardScanBtn) {
    watcherBoardScanBtn.addEventListener("click", scanMatchedWatcherBoard);
  }
  if (interceptDownloadsCheck) {
    interceptDownloadsCheck.addEventListener("change", () => {
      if (interceptScopeGroup) {
        interceptScopeGroup.style.display = interceptDownloadsCheck.checked ? "" : "none";
      }
      syncQuickInterceptUI(interceptDownloadsCheck.checked);
      setStorageConfig({ interceptDownloads: interceptDownloadsCheck.checked });
    });
  }
  if (quickInterceptToggle) {
    quickInterceptToggle.addEventListener("click", () => {
      const nextState = !quickInterceptToggle.classList.contains("active");
      syncQuickInterceptUI(nextState);
      if (interceptDownloadsCheck) {
        interceptDownloadsCheck.checked = nextState;
      }
      if (interceptScopeGroup) {
        interceptScopeGroup.style.display = nextState ? "" : "none";
      }
      setStorageConfig({ interceptDownloads: nextState });
    });
  }
  if (interceptDownloadsMode) {
    interceptDownloadsMode.addEventListener("change", () => {
      setStorageConfig({ interceptDownloadsMode: interceptDownloadsMode.value || "confirm" });
    });
  }
  if (interceptDownloadsScope) {
    interceptDownloadsScope.addEventListener("change", () => {
      setStorageConfig({ interceptDownloadsScope: interceptDownloadsScope.value || "hosting" });
    });
  }

  // 팝업 페이징 버튼
  if (popupPrevBtn) {
    popupPrevBtn.addEventListener("click", () => {
      if (popupCurrentPage > 1) {
        popupCurrentPage--;
        renderJobs();
      }
    });
  }
  if (popupNextBtn) {
    popupNextBtn.addEventListener("click", () => {
      const filtered = getSortedFilteredJobs();
      const totalPages = Math.ceil(filtered.length / POPUP_PAGE_SIZE) || 1;
      if (popupCurrentPage < totalPages) {
        popupCurrentPage++;
        renderJobs();
      }
    });
  }

  // 웹 대시보드 열기
  if (openWebDashboardLink) {
    openWebDashboardLink.addEventListener("click", (e) => {
      e.preventDefault();
      const url = normalizeServerUrl(serverUrlInput.value) || "http://127.0.0.1:7971";
      chrome.tabs.create({ url: url });
    });
  }

  // 깃허브 최신 릴리즈 원클릭 업데이트 버튼
  if (applyUpdateBtn) {
    applyUpdateBtn.addEventListener("click", applyExtensionUpdate);
  }
  if (closeRemoteUpdateModal && remoteUpdateModal) {
    closeRemoteUpdateModal.addEventListener("click", () => {
      if (new URLSearchParams(window.location.search).get("standaloneUpdate") === "1") {
        window.close();
        return;
      }
      remoteUpdateModal.classList.remove("show");
    });
  }
  if (remoteUpdateModal) {
    remoteUpdateModal.addEventListener("click", (e) => {
      if (e.target === remoteUpdateModal) {
        if (new URLSearchParams(window.location.search).get("standaloneUpdate") === "1") {
          return;
        }
        remoteUpdateModal.classList.remove("show");
      }
    });
  }
  if (selectExtFolderUpdateBtn) {
    selectExtFolderUpdateBtn.addEventListener("click", () => handleSelectFolderUpdateClick(false));
  }
  if (reselectExtFolderBtn) {
    reselectExtFolderBtn.addEventListener("click", () => handleSelectFolderUpdateClick(true));
  }
  if (downloadExtZipBtn) {
    downloadExtZipBtn.addEventListener("click", () => {
      const downloadUrl = getLatestExtensionZipUrl();
      chrome.tabs.create({ url: downloadUrl });
    });
  }
}

function startPolling() {
  stopPolling();
  pollTimer = setInterval(async () => {
    await fetchJobs();
  }, 1500);
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function normalizeServerUrl(url) {
  let u = (url || "").trim();
  if (!u) return "";
  if (!/^https?:\/\//i.test(u)) {
    u = "http://" + u;
  }
  return u.replace(/\/+$/, "");
}

async function getStorageConfig() {
  const keys = [
    "serverUrl",
    "username",
    "password",
    "capturePage",
    "clipboardAutoFill",
    "clipboardCopyPrompt",
    "autoSendOnArrival",
    "autoCloseTabOnSuccess",
    "watcherListScanEnabled",
    "interceptDownloads",
    "interceptDownloadsMode",
    "interceptDownloadsScope",
  ];
  return new Promise((resolve) => {
    try {
      if (chrome.storage && chrome.storage.local) {
        chrome.storage.local.get(keys, (localItems) => {
          if (!chrome.runtime.lastError && localItems && (localItems.serverUrl || localItems.password || typeof localItems.capturePage === "boolean")) {
            return resolve(localItems);
          }
          if (chrome.storage.sync) {
            chrome.storage.sync.get(keys, (syncItems) => {
              resolve(Object.assign({}, syncItems || {}, localItems || {}));
            });
          } else {
            resolve(localItems || {});
          }
        });
      } else {
        resolve({});
      }
    } catch (e) {
      resolve({});
    }
  });
}

async function setStorageConfig(data) {
  try {
    if (chrome.storage && chrome.storage.local) {
      chrome.storage.local.set(data);
    }
  } catch (e) {}
  try {
    if (chrome.storage && chrome.storage.sync) {
      const syncData = Object.assign({}, data);
      delete syncData.password;
      chrome.storage.sync.set(syncData);
      chrome.storage.sync.remove("password");
    }
  } catch (e) {}
}

async function loadSettings() {
  const config = await getStorageConfig();

  serverUrlInput.value = config.serverUrl || "http://127.0.0.1:7971";
  usernameInput.value = config.username || "admin";
  passwordInput.value = config.password || "";
  if (clipboardAutoFillCheck) {
    clipboardAutoFillCheck.checked = config.clipboardAutoFill !== false;
  }
  if (clipboardCopyPromptCheck) {
    clipboardCopyPromptCheck.checked = config.clipboardCopyPrompt !== false;
  }
  if (autoSendOnArrivalCheck) {
    autoSendOnArrivalCheck.checked = config.autoSendOnArrival === true;
  }
  if (autoCloseTabOnSuccessCheck) {
    autoCloseTabOnSuccessCheck.checked = config.autoCloseTabOnSuccess === true;
  }
  if (watcherListScanCheck) {
    watcherListScanCheck.checked = config.watcherListScanEnabled !== false;
  }
  if (interceptDownloadsCheck) {
    interceptDownloadsCheck.checked = config.interceptDownloads !== false;
  }
  syncQuickInterceptUI(config.interceptDownloads !== false);
  if (interceptDownloadsMode) {
    interceptDownloadsMode.value = config.interceptDownloadsMode === "auto" ? "auto" : "confirm";
  }
  if (interceptDownloadsScope) {
    interceptDownloadsScope.value = config.interceptDownloadsScope === "all" ? "all" : "hosting";
  }
  if (interceptScopeGroup && interceptDownloadsCheck) {
    interceptScopeGroup.style.display = interceptDownloadsCheck.checked ? "" : "none";
  }
}

async function saveSettings() {
  const serverUrl = normalizeServerUrl(serverUrlInput.value) || "http://127.0.0.1:7971";
  const username = usernameInput.value.trim() || "admin";
  const password = passwordInput.value.trim();

  serverUrlInput.value = serverUrl;
  usernameInput.value = username;

  const origBtnText = saveSettingsBtn ? saveSettingsBtn.textContent : "";
  if (saveSettingsBtn) {
    saveSettingsBtn.disabled = true;
    saveSettingsBtn.textContent = "⏳ 저장 중...";
  }

  try {
    await setStorageConfig({
      serverUrl: serverUrl,
      username: username,
      password: password,
      clipboardAutoFill: clipboardAutoFillCheck ? clipboardAutoFillCheck.checked : true,
      clipboardCopyPrompt: clipboardCopyPromptCheck ? clipboardCopyPromptCheck.checked : true,
      autoSendOnArrival: autoSendOnArrivalCheck ? autoSendOnArrivalCheck.checked : false,
      autoCloseTabOnSuccess: autoCloseTabOnSuccessCheck ? autoCloseTabOnSuccessCheck.checked : false,
      watcherListScanEnabled: watcherListScanCheck ? watcherListScanCheck.checked : true,
      interceptDownloads: interceptDownloadsCheck ? interceptDownloadsCheck.checked : true,
      interceptDownloadsMode: interceptDownloadsMode ? (interceptDownloadsMode.value || "confirm") : "confirm",
      interceptDownloadsScope: interceptDownloadsScope ? (interceptDownloadsScope.value || "hosting") : "hosting",
    });

    showTestResult(true, "설정이 저장되었습니다. 서버 연결을 확인하는 중...");
    const isConnected = await checkConnection();
    if (isConnected) {
      showTestResult(true, "✅ 연결 성공! 설정이 안전하게 저장되었습니다.");
      showPopupToast("설정이 저장되고 서버에 연결되었습니다.");
      setTimeout(() => {
        if (settingsModal) settingsModal.classList.remove("show");
      }, 600);
      await fetchJobs();
      startPolling();
    }
  } finally {
    if (saveSettingsBtn) {
      saveSettingsBtn.disabled = false;
      saveSettingsBtn.textContent = origBtnText || "설정 저장";
    }
  }
}

function getAuthHeaders(includeContentType = true) {
  const headers = {
    "X-Auth-User": usernameInput.value.trim() || "admin",
    "X-Auth-Password": passwordInput.value.trim(),
  };
  if (includeContentType) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

async function checkConnection() {
  let serverUrl = normalizeServerUrl(serverUrlInput.value);
  const username = usernameInput.value.trim() || "admin";
  const password = passwordInput.value.trim();

  statusBadge.className = "status-badge";
  statusText.textContent = "확인 중...";

  if (!serverUrl) {
    serverUrl = "http://127.0.0.1:7971";
    if (serverUrlInput && document.activeElement !== serverUrlInput) {
      serverUrlInput.value = serverUrl;
    }
  }

  const isDefaultLocalUrl =
    serverUrl === "http://127.0.0.1:7971" || serverUrl === "http://localhost:7971";
  const urlsToTry = [serverUrl];
  if (!isDefaultLocalUrl) {
    if (serverUrl.includes("localhost")) {
      urlsToTry.push(serverUrl.replace("localhost", "127.0.0.1"));
    } else if (serverUrl.includes("127.0.0.1")) {
      urlsToTry.push(serverUrl.replace("127.0.0.1", "localhost"));
    }
  }

  let lastStatus = 0;
  for (const testUrl of urlsToTry) {
    try {
      const timeoutMs = (testUrl.includes("127.0.0.1") || testUrl.includes("localhost")) ? 800 : 1500;
      const res = await fetchWithTimeout(
        `${testUrl}/api/auth/test`,
        {
          method: "POST",
          credentials: "omit",
          headers: {
            "Content-Type": "application/json",
            "X-Auth-User": username,
            "X-Auth-Password": password,
          },
          body: JSON.stringify({}),
        },
        timeoutMs
      );

      lastStatus = res.status;

      if (res.ok) {
        if (testUrl !== serverUrl) {
          if (serverUrlInput && document.activeElement !== serverUrlInput) {
            serverUrlInput.value = testUrl;
          }
          setStorageConfig({ serverUrl: testUrl });
        }
        const data = await res.json().catch(() => ({}));
        if (data.download_dir) {
          baseDownloadDir = data.download_dir;
        }

        isServerConnected = true;
        statusBadge.className = "status-badge online";
        statusText.textContent = "연결됨";
        return true;
      } else if (res.status === 401) {
        isServerConnected = false;
        statusBadge.className = "status-badge offline";
        statusText.textContent = "비밀번호 불일치";
        if (settingsModal && !(remoteUpdateModal && remoteUpdateModal.classList.contains("show"))) {
          settingsModal.classList.add("show");
        }
        showTestResult(
          false,
          !password
            ? "❌ 인증 필요: 아이디와 비밀번호를 입력해 주세요 (초기 기본값: password1234)"
            : "❌ 비밀번호 불일치: 비밀번호를 입력해주세요 (초기 기본값: password1234)"
        );
        return false;
      }
    } catch (err) {
      // 다음 URL로 시도
    }
  }

  isServerConnected = false;
  statusBadge.className = "status-badge offline";
  if (lastStatus === 401) {
    statusText.textContent = "비밀번호 불일치";
    if (settingsModal && !(remoteUpdateModal && remoteUpdateModal.classList.contains("show"))) {
      settingsModal.classList.add("show");
    }
    showTestResult(
      false,
      !password
        ? "❌ 인증 필요: 아이디와 비밀번호를 입력해 주세요 (초기 기본값: password1234)"
        : "❌ 비밀번호 불일치: 비밀번호를 확인해주세요 (초기 기본값: password1234)"
    );
  } else {
    statusText.textContent = "연결 안됨";
    if (settingsModal && !(remoteUpdateModal && remoteUpdateModal.classList.contains("show"))) {
      settingsModal.classList.add("show");
    }
    showTestResult(false, `❌ 접속 불가: ${serverUrl} 에 연결할 수 없습니다. PC 서버가 켜져 있는지 확인하세요.`);
  }
  return false;
}

async function runConnectionTest() {
  testResult.style.display = "block";
  testResult.className = "test-result";
  testResult.textContent = "서버에 연결하는 중...";

  let serverUrl = normalizeServerUrl(serverUrlInput.value);
  const username = usernameInput.value.trim() || "admin";
  const password = passwordInput.value.trim();

  if (!serverUrl) {
    serverUrl = "http://127.0.0.1:7971";
    serverUrlInput.value = serverUrl;
  }
  serverUrlInput.value = serverUrl;

  const urlsToTry = [serverUrl];
  if (serverUrl.includes("localhost")) {
    urlsToTry.push(serverUrl.replace("localhost", "127.0.0.1"));
  } else if (serverUrl.includes("127.0.0.1")) {
    urlsToTry.push(serverUrl.replace("127.0.0.1", "localhost"));
  }

  const origTestBtnText = testConnBtn ? testConnBtn.textContent : "";
  if (testConnBtn) {
    testConnBtn.disabled = true;
    testConnBtn.textContent = "⏳ 테스트 중...";
  }

  let errorDetails = "";

  try {
    for (const testUrl of urlsToTry) {
      try {
        const res = await fetchWithTimeout(
          `${testUrl}/api/auth/test`,
          {
            method: "POST",
            credentials: "omit",
            headers: {
              "Content-Type": "application/json",
              "X-Auth-User": username,
              "X-Auth-Password": password,
            },
            body: JSON.stringify({}),
          },
          2500
        );

        const data = await res.json().catch(() => ({}));

        if (res.ok && data.success) {
          if (testUrl !== serverUrl) {
            serverUrlInput.value = testUrl;
          }
          await setStorageConfig({
            serverUrl: testUrl,
            username: username,
            password: password,
            clipboardAutoFill: clipboardAutoFillCheck ? clipboardAutoFillCheck.checked : true,
            clipboardCopyPrompt: clipboardCopyPromptCheck ? clipboardCopyPromptCheck.checked : true,
      autoSendOnArrival: autoSendOnArrivalCheck ? autoSendOnArrivalCheck.checked : false,
      autoCloseTabOnSuccess: autoCloseTabOnSuccessCheck ? autoCloseTabOnSuccessCheck.checked : false,
      watcherListScanEnabled: watcherListScanCheck ? watcherListScanCheck.checked : true,
          });

          isServerConnected = true;
          showTestResult(true, `✅ 연결 및 인증 성공! (${data.username} 계정으로 설정이 저장되었습니다)`);
          showPopupToast("설정이 저장되었습니다.");
          setTimeout(() => { if (settingsModal) settingsModal.classList.remove("show"); }, 600);
          statusBadge.className = "status-badge online";
          statusText.textContent = "연결됨";
          if (data.download_dir) {
            baseDownloadDir = data.download_dir;
          }

          await fetchJobs();
          startPolling();
          return;
        } else if (res.status === 401) {
          isServerConnected = false;
          showTestResult(
            false,
            !password
              ? "❌ 인증 필요(401): 비밀번호를 입력해 주세요. (초기 기본값: password1234)"
              : "❌ 인증 실패(401): 비밀번호가 틀립니다. (초기 기본값: password1234)"
          );
          statusBadge.className = "status-badge offline";
          statusText.textContent = "비밀번호 불일치";
          return;
        } else {
          errorDetails = `응답 코드 ${res.status}`;
        }
      } catch (err) {
        errorDetails = err && err.name === "AbortError" ? "응답 시간 초과" : (err.message || "연결 거부");
      }
    }

    isServerConnected = false;
    showTestResult(false, `❌ 접속 불가(${errorDetails}): 서버(${serverUrl})에 접속할 수 없습니다. RemoteDownloader가 실행 중인지 확인하세요.`);
    statusBadge.className = "status-badge offline";
    statusText.textContent = "연결 안됨";
  } finally {
    if (testConnBtn) {
      testConnBtn.disabled = false;
      testConnBtn.textContent = origTestBtnText || "연결 테스트";
    }
  }
}

function showTestResult(isSuccess, message) {
  testResult.style.display = "block";
  testResult.className = `test-result ${isSuccess ? "success" : "error"}`;
  testResult.textContent = message;
}

// ==========================================
// 다운로드 작업 목록 조회 및 렌더링
// ==========================================

async function fetchJobs() {
  if (isFetching) return;
  const serverUrl = normalizeServerUrl(serverUrlInput.value);
  if (!serverUrl) return;

  isFetching = true;
  try {
    const res = await fetchWithTimeout(
      `${serverUrl}/api/jobs`,
      {
        method: "GET",
        credentials: "omit",
        headers: getAuthHeaders(false),
      },
      2500
    );

    if (res.ok) {
      const data = await res.json();
      cachedJobs = data.jobs || [];
      const stats = data.stats || {};

      if (totalSpeedText) {
        totalSpeedText.textContent = stats.total_speed_str || "0 B/s";
      }

      const groups = buildPopupJobGroups(cachedJobs);
      const activeCount = groups.filter((g) =>
        ["queued", "resolving", "downloading", "paused"].includes(g.status)
      ).length;
      const completedCount = groups.filter((g) => g.status === "completed").length;
      const failedCount = groups.filter((g) => ["failed", "cancelled"].includes(g.status)).length;
      const allCount = groups.length;

      const rawCompletedCount = cachedJobs.filter((j) => j.status === "completed").length;
      const rawFailedCount = cachedJobs.filter((j) => ["failed", "cancelled"].includes(j.status)).length;

      if (tabCountActive) tabCountActive.textContent = activeCount;
      if (tabCountCompleted) tabCountCompleted.textContent = completedCount;
      if (tabCountFailed) tabCountFailed.textContent = failedCount;
      if (tabCountAll) tabCountAll.textContent = allCount;

      if (btnClearCompleted) {
        btnClearCompleted.style.display = rawCompletedCount > 0 ? "inline-block" : "none";
      }
      if (btnClearFailed) {
        btnClearFailed.style.display = rawFailedCount > 0 ? "inline-block" : "none";
      }
      if (tabActionsBar) {
        tabActionsBar.classList.toggle("show", rawCompletedCount > 0 || rawFailedCount > 0);
      }

      renderJobs();
    }
  } catch (err) {
    console.debug("작업 목록 가져오기 오류:", err);
  } finally {
    isFetching = false;
  }
}

const popupExpandedGroups = new Set();

function formatPopupBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const idx = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  const val = bytes / Math.pow(1024, idx);
  return idx === 0 ? `${Math.round(val)} B` : `${val.toFixed(1)} ${units[idx]}`;
}

function formatPopupEta(seconds) {
  if (!seconds || !isFinite(seconds) || seconds <= 0) return "";
  const sec = Math.max(1, Math.round(seconds));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function normalizePopupDirPath(dirPath) {
  if (!dirPath) return "";
  const norm = String(dirPath).replace(/\\/g, "/").replace(/\/+$/, "");
  return norm || (String(dirPath).trim().startsWith("/") ? "/" : "");
}

function extractPopupDirLabelFromBase(dirPath, baseDir) {
  const normDir = normalizePopupDirPath(dirPath);
  const normBase = normalizePopupDirPath(baseDir);
  if (!normDir || !normBase) return "";
  if (normDir === normBase) return "";
  if (normBase === "/") {
    return normDir.replace(/^\/+/, "");
  }
  const prefix = `${normBase}/`;
  if (normDir.startsWith(prefix)) {
    return normDir.slice(prefix.length);
  }
  if (
    /^[a-zA-Z]:/.test(normDir) &&
    normDir.toLowerCase().startsWith(prefix.toLowerCase())
  ) {
    return normDir.slice(prefix.length);
  }
  return "";
}

function computePopupCommonDirPath(items) {
  const dirs = (items || [])
    .map((j) => normalizePopupDirPath(j && j.download_dir))
    .filter(Boolean);
  if (dirs.length === 0) return "";
  if (dirs.length === 1) return dirs[0];
  const isWin = /^[a-zA-Z]:/.test(dirs[0]);
  let commonParts = dirs[0].split("/");
  for (let i = 1; i < dirs.length; i++) {
    const parts = dirs[i].split("/");
    const maxLen = Math.min(commonParts.length, parts.length);
    let k = 0;
    while (k < maxLen) {
      const a = commonParts[k];
      const b = parts[k];
      const eq = isWin ? a.toLowerCase() === b.toLowerCase() : a === b;
      if (!eq) break;
      k++;
    }
    commonParts = commonParts.slice(0, k);
    if (commonParts.length === 0) break;
  }
  if (commonParts.length === 0) return "";
  if (commonParts.length === 1 && commonParts[0] === "") return "/";
  return commonParts.join("/");
}

function extractPopupGroupSubfolderLabel(items, primary, commonDir) {
  const targetDir = commonDir || computePopupCommonDirPath(items);
  if (targetDir && baseDownloadDir) {
    const rel = extractPopupDirLabelFromBase(targetDir, baseDownloadDir);
    if (rel) return rel;
  }
  return extractSubfolderName(primary) || (primary && primary.subfolder) || "";
}

function extractPopupChildRelativePath(child, commonDir) {
  if (!child || !child.download_dir || !commonDir) return "";
  return extractPopupDirLabelFromBase(child.download_dir, commonDir);
}

function computePopupGroupTitle(items, primary, commonDir) {
  const sf = extractPopupGroupSubfolderLabel(items, primary, commonDir);
  if (sf) return sf;
  if (primary && primary.source_title) return primary.source_title;
  const names = items.map((j) => j.filename || "").filter(Boolean);
  if (names.length > 0) {
    const stripped = names.map((n) =>
      n.replace(/(?:\.part\d+)?\.(?:zip|rar|7z|z\d+|r\d+|\d{3}|tar\.gz|tgz)$/i, "")
    );
    if (stripped[0] && stripped.every((s) => s === stripped[0])) {
      return stripped[0];
    }
    return names[0];
  }
  return "다중 파일 다운로드";
}

function buildPopupJobGroups(jobs) {
  const byGroup = new Map();
  (jobs || []).forEach((job) => {
    const gid = job.group_id || job.id;
    if (!byGroup.has(gid)) byGroup.set(gid, []);
    byGroup.get(gid).push(job);
  });

  const groups = [];
  byGroup.forEach((rawItems, gid) => {
    const commonDir = computePopupCommonDirPath(rawItems);
    const items = rawItems.slice().sort((a, b) => {
      const pathA = extractPopupChildRelativePath(a, commonDir);
      const pathB = extractPopupChildRelativePath(b, commonDir);
      const pathCmp = pathA.localeCompare(pathB, undefined, {
        numeric: true,
        sensitivity: "base",
      });
      if (pathCmp !== 0) return pathCmp;
      return (a.filename || "").localeCompare(b.filename || "", undefined, {
        numeric: true,
        sensitivity: "base",
      });
    });
    const primary = items.find((j) => j.id === gid) || items[0];

    let completedCount = 0;
    let failedCount = 0;
    let cancelledCount = 0;
    let downloadingCount = 0;
    let resolvingCount = 0;
    let queuedCount = 0;
    let pausedCount = 0;
    let downloadedBytes = 0;
    let totalBytes = 0;
    let hasUnknownTotal = false;
    let speedBps = 0;
    let progressSum = 0;
    let earliestCreated = "";
    let latestCompleted = "";

    items.forEach((j) => {
      if (j.status === "completed") completedCount++;
      else if (j.status === "failed") failedCount++;
      else if (j.status === "cancelled") cancelledCount++;
      else if (j.status === "downloading") downloadingCount++;
      else if (j.status === "resolving") resolvingCount++;
      else if (j.status === "queued") queuedCount++;
      else if (j.status === "paused") pausedCount++;

      const dlB = Number(j.downloaded_bytes || 0);
      const totB = Number(j.total_bytes || 0);
      if (j.status === "completed") {
        const eff = totB > 0 ? totB : dlB;
        downloadedBytes += eff;
        totalBytes += eff;
        progressSum += 100;
      } else {
        downloadedBytes += dlB;
        if (totB > 0) totalBytes += totB;
        else hasUnknownTotal = true;
        progressSum += Number(j.progress || 0);
      }

      if (j.status === "downloading") speedBps += Number(j.speed_bps || 0);
      const cAt = j.created_at || "";
      if (cAt && (!earliestCreated || cAt < earliestCreated)) earliestCreated = cAt;
      const finAt = j.completed_at || j.created_at || "";
      if (finAt && (!latestCompleted || finAt > latestCompleted)) latestCompleted = finAt;
    });

    let status = "queued";
    if (downloadingCount > 0) status = "downloading";
    else if (resolvingCount > 0) status = "resolving";
    else if (queuedCount > 0) status = "queued";
    else if (pausedCount > 0) status = "paused";
    else if (completedCount === items.length) status = "completed";
    else if (failedCount > 0) status = "failed";
    else if (cancelledCount > 0) status = "cancelled";

    let progress = 0;
    if (status === "completed") progress = 100;
    else if (totalBytes > 0 && !hasUnknownTotal) {
      progress = Math.min(100, Math.round((downloadedBytes / totalBytes) * 1000) / 10);
    } else if (items.length > 0) {
      progress = Math.min(100, Math.round((progressSum / items.length) * 10) / 10);
    }

    const etaStr =
      status === "downloading" && speedBps > 0 && totalBytes > downloadedBytes
        ? formatPopupEta((totalBytes - downloadedBytes) / speedBps)
        : "";

    groups.push({
      id: gid,
      isGroup: items.length > 1,
      items,
      primary,
      status,
      completedCount,
      failedCount,
      cancelledCount,
      activeCount: downloadingCount + resolvingCount + queuedCount + pausedCount,
      totalCount: items.length,
      downloadedBytes,
      totalBytes,
      hasUnknownTotal,
      progress,
      speedBps,
      etaStr,
      created_at: earliestCreated || primary.created_at || "",
      completed_at: latestCompleted || primary.completed_at || "",
      commonDir,
      subfolderLabel: extractPopupGroupSubfolderLabel(items, primary, commonDir),
      displayTitle: items.length > 1 ? computePopupGroupTitle(items, primary, commonDir) : (primary.filename || "파일"),
    });
  });

  return groups;
}

function getSortedFilteredJobs() {
  const groups = buildPopupJobGroups(cachedJobs);
  let filtered = [];
  const statusWeight = { downloading: 1, resolving: 2, queued: 3, paused: 4, completed: 5, failed: 6, cancelled: 7 };

  if (currentTab === "active") {
    filtered = groups.filter((g) =>
      ["queued", "resolving", "downloading", "paused"].includes(g.status)
    );
    filtered.sort((a, b) => {
      const wa = statusWeight[a.status] || 99;
      const wb = statusWeight[b.status] || 99;
      if (wa !== wb) return wa - wb;
      if (a.status === "downloading" && b.status === "downloading") {
        return (b.progress || 0) - (a.progress || 0);
      }
      return (a.created_at || "").localeCompare(b.created_at || "");
    });
  } else if (currentTab === "completed") {
    filtered = groups.filter((g) => g.status === "completed");
    filtered.sort((a, b) => {
      const timeA = a.completed_at || a.created_at || "";
      const timeB = b.completed_at || b.created_at || "";
      return timeB.localeCompare(timeA);
    });
  } else if (currentTab === "failed") {
    filtered = groups.filter((g) => ["failed", "cancelled"].includes(g.status));
    filtered.sort((a, b) => {
      const timeA = a.completed_at || a.created_at || "";
      const timeB = b.completed_at || b.created_at || "";
      return timeB.localeCompare(timeA);
    });
  } else {
    filtered = groups.slice().sort((a, b) => {
      const wa = statusWeight[a.status] || 99;
      const wb = statusWeight[b.status] || 99;
      const isAActive = wa <= 4;
      const isBActive = wb <= 4;
      if (isAActive && isBActive) {
        if (wa !== wb) return wa - wb;
        return (a.created_at || "").localeCompare(b.created_at || "");
      }
      if (isAActive !== isBActive) return isAActive ? -1 : 1;
      const timeA = a.completed_at || a.created_at || "";
      const timeB = b.completed_at || b.created_at || "";
      return timeB.localeCompare(timeA);
    });
  }
  return filtered;
}

function renderJobs() {
  const filtered = getSortedFilteredJobs();
  const totalItems = filtered.length;
  const totalPages = Math.ceil(totalItems / POPUP_PAGE_SIZE) || 1;

  if (popupCurrentPage > totalPages) {
    popupCurrentPage = totalPages;
  }
  if (popupCurrentPage < 1) {
    popupCurrentPage = 1;
  }

  if (totalItems === 0) {
    jobsList.querySelectorAll(".job-card").forEach((c) => c.remove());
    jobsEmpty.style.display = "flex";
    if (popupPagination) popupPagination.style.display = "none";
    if (currentTab === "active") {
      emptyMsg.textContent = "진행 또는 대기 중인 다운로드가 없습니다.";
    } else if (currentTab === "completed") {
      emptyMsg.textContent = "완료된 다운로드가 없습니다.";
    } else if (currentTab === "failed") {
      emptyMsg.textContent = "실패 또는 취소된 다운로드가 없습니다.";
    } else {
      emptyMsg.textContent = "등록된 다운로드 작업이 없습니다.";
    }
    return;
  }

  jobsEmpty.style.display = "none";

  if (popupPagination) {
    if (totalItems <= POPUP_PAGE_SIZE) {
      popupPagination.style.display = "none";
    } else {
      popupPagination.style.display = "flex";
      if (popupPageText) {
        popupPageText.textContent = `${popupCurrentPage} / ${totalPages} (총 ${totalItems}개)`;
      }
      if (popupPrevBtn) popupPrevBtn.disabled = popupCurrentPage <= 1;
      if (popupNextBtn) popupNextBtn.disabled = popupCurrentPage >= totalPages;
    }
  }

  const startIndex = (popupCurrentPage - 1) * POPUP_PAGE_SIZE;
  const endIndex = Math.min(startIndex + POPUP_PAGE_SIZE, totalItems);
  const pageItems = filtered.slice(startIndex, endIndex);

  // 현재 페이지에 없는 기존 카드 제거
  const targetIds = new Set(pageItems.map((g) => (g.isGroup ? `group-${g.id}` : `job-${g.primary.id}`)));
  jobsList.querySelectorAll(".job-card").forEach((c) => {
    if (!targetIds.has(c.id)) {
      c.remove();
    }
  });

  // 기존 카드는 제자리(in-place) 업데이트하여 폴링 중 버튼 클릭 유실 및 깜빡임 방지
  pageItems.forEach((group, idx) => {
    if (group.isGroup) {
      const domId = `group-${group.id}`;
      const existing = document.getElementById(domId);
      const childStatusSig = group.items.map((j) => `${j.id}:${j.status}`).join(",");
      const groupSig = `${group.status}:${group.totalCount}:${group.completedCount}:${group.failedCount}:${group.cancelledCount || 0}:${popupExpandedGroups.has(group.id) ? 1 : 0}:${childStatusSig}`;
      if (existing && existing.dataset.groupSig === groupSig) {
        updateGroupCardInPlace(existing, group);
        const currentAtIdx = jobsList.children[idx + 1];
        if (currentAtIdx !== existing) {
          jobsList.insertBefore(existing, currentAtIdx || null);
        }
      } else {
        const newCard = createGroupCard(group);
        if (existing) {
          jobsList.replaceChild(newCard, existing);
        } else {
          const currentAtIdx = jobsList.children[idx + 1];
          jobsList.insertBefore(newCard, currentAtIdx || null);
        }
      }
    } else {
      const job = group.primary;
      const existing = document.getElementById(`job-${job.id}`);
      if (existing && existing.dataset.status === job.status) {
        updateJobCardInPlace(existing, job);
        const currentAtIdx = jobsList.children[idx + 1];
        if (currentAtIdx !== existing) {
          jobsList.insertBefore(existing, currentAtIdx || null);
        }
      } else {
        const newCard = createJobCard(job);
        if (existing) {
          jobsList.replaceChild(newCard, existing);
        } else {
          const currentAtIdx = jobsList.children[idx + 1];
          jobsList.insertBefore(newCard, currentAtIdx || null);
        }
      }
    }
  });
}

function extractSubfolderName(job) {
  if (job && job.download_dir && baseDownloadDir) {
    return extractPopupDirLabelFromBase(job.download_dir, baseDownloadDir);
  }
  return "";
}

function updateJobCardInPlace(card, job) {
  const isResolving = job.status === "resolving";
  const isCloud = Boolean(job.is_cloud);
  const progressPercent = job.status === "completed" ? 100 : Math.min(100, Math.max(0, job.progress || 0));
  const statusInfo = getStatusInfo(job.status, isCloud);
  const safeFilename = job.filename || "파일";

  const titleEl = card.querySelector(".job-title");
  if (titleEl && titleEl.textContent !== safeFilename) {
    titleEl.textContent = safeFilename;
    titleEl.title = safeFilename;
  }

  const fillEl = card.querySelector(".job-progress-fill");
  if (fillEl) {
    fillEl.className = `job-progress-fill ${isResolving ? "indeterminate" : ""} status-${job.status}`;
    fillEl.style.width = `${progressPercent}%`;
  }

  const statusPill = card.querySelector(".job-status-pill");
  if (statusPill) {
    statusPill.className = `job-status-pill status-${job.status}`;
    statusPill.textContent = statusInfo.text;
  }

  const bytesEl = card.querySelector(".job-bytes");
  if (bytesEl) {
    bytesEl.textContent = isCloud
      ? (job.total_bytes > 0 ? job.total_str : "클라우드 보관")
      : `${job.downloaded_str || "0 B"} / ${job.total_str || "알 수 없음"}`;
  }

  const metaRight = card.querySelector(".job-meta-right");
  if (metaRight) {
    metaRight.innerHTML = renderMetaRightHtml(job);
  }
}

function renderMetaRightHtml(job) {
  if (job.status === "downloading") {
    let html = "";
    if (job.speed_str) html += `<span>${escapeHtml(job.speed_str)}</span>`;
    if (job.eta_str) html += `<span style="color:var(--text-sub);">(${escapeHtml(job.eta_str)})</span>`;
    return html;
  }
  if (job.status === "completed") {
    return `<span style="color:var(--status-green);">100%</span>`;
  }
  return "";
}

function getDomainFromUrl(url) {
  try {
    const u = new URL(url);
    return u.hostname;
  } catch (e) {
    return url || "";
  }
}

function createJobCard(job) {
  const card = document.createElement("div");
  card.className = "job-card";
  card.id = `job-${job.id}`;
  card.dataset.status = job.status;

  const isCloud = Boolean(job.is_cloud);
  const serviceTagClass = getServiceTagClass(job.service_name, isCloud);
  const statusInfo = getStatusInfo(job.status, isCloud);
  const isResolving = job.status === "resolving";
  const progressPercent = job.status === "completed" ? 100 : Math.min(100, Math.max(0, job.progress || 0));
  const subfolderName = extractSubfolderName(job);
  const safeFilename = escapeHtml(job.filename || "파일");
  const bytesText = isCloud
    ? (job.total_bytes > 0 ? escapeHtml(job.total_str) : "클라우드 보관")
    : `${escapeHtml(job.downloaded_str || "0 B")} / ${escapeHtml(job.total_str || "알 수 없음")}`;

  const displaySource = job.source_title || (job.source_url ? getDomainFromUrl(job.source_url) : "");
  const sourceHref = safeLinkUrl(job.source_url || job.referer || "");
  const safeOriginalUrl = safeLinkUrl(job.original_url);

  card.innerHTML = `
    <div class="job-header">
      <div class="job-info-left">
        <span class="job-service-tag ${serviceTagClass}">${escapeHtml(job.service_name || "Direct")}</span>
        ${subfolderName ? `<span class="job-folder-tag" title="저장 폴더: ${escapeHtml(subfolderName)}">📁 ${escapeHtml(subfolderName)}</span>` : ""}
        ${displaySource ? `<span class="job-source-tag" title="출처: ${escapeHtml(displaySource)}">${sourceHref ? `<a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer">📝 ${escapeHtml(displaySource)} ↗</a>` : `📝 ${escapeHtml(displaySource)}`}</span>` : ""}
      </div>
      <div class="job-actions">
        ${renderActionButtons(job)}
      </div>
    </div>

    <div class="job-title-row">
      <span class="job-title" title="${safeFilename}">${safeFilename}</span>
      ${job.original_url ? `
        <div class="job-url-sub">
          ${safeOriginalUrl ? `<a href="${escapeHtml(safeOriginalUrl)}" target="_blank" rel="noopener noreferrer" class="job-url-link" title="다운로드 주소: ${escapeHtml(job.original_url)}">🔗 ${escapeHtml(job.original_url)}</a>` : `<span class="job-url-link" title="다운로드 주소: ${escapeHtml(job.original_url)}">🔗 ${escapeHtml(job.original_url)}</span>`}
          <button type="button" class="btn-copy-url" data-url="${escapeHtml(job.original_url)}" title="링크 복사">📋</button>
        </div>
      ` : ""}
    </div>

    <div class="job-progress-track">
      <div class="job-progress-fill ${isResolving ? "indeterminate" : ""} status-${job.status}" 
           style="width: ${progressPercent}%"></div>
    </div>

    <div class="job-meta">
      <div class="job-meta-left">
        <span class="job-status-pill status-${job.status}">${statusInfo.text}</span>
        <span class="job-bytes">${bytesText}</span>
      </div>
      <div class="job-meta-right">
        ${renderMetaRightHtml(job)}
      </div>
    </div>
    ${(job.error_message && job.status !== "downloading" && (["failed", "cancelled"].includes(job.status) || (job.status === "queued" && job.error_message.includes("재시도")))) ? `
      <div class="job-error-msg">
        <div class="job-error-header">
          <strong>${job.status === "queued" ? "⚠️ 재시도 대기" : (job.error_message && job.error_message.includes("중복") ? "⚠️ 중복 다운로드 제외" : "❌ 다운로드 실패")}</strong>
          ${displaySource ? `
            <span class="job-error-source">
              [출처: ${sourceHref ? `<a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer">${escapeHtml(displaySource)} ↗</a>` : escapeHtml(displaySource)}]
            </span>` : ""}
          ${isPopupForceDownloadEligible(job) ? `
            <button type="button" class="popup-force-dl-btn action-force-dl" title="HTML/응답 차단 검사를 무시하고 강제로 다운로드">⚡ 강제 다운로드</button>
          ` : ""}
        </div>
        ${job.original_url ? `
          <div class="job-error-url-row">
            <span class="job-error-url-label">요청 주소:</span>
            ${safeOriginalUrl ? `<a href="${escapeHtml(safeOriginalUrl)}" target="_blank" rel="noopener noreferrer" class="job-error-url-link" title="${escapeHtml(job.original_url)}">${escapeHtml(job.original_url)} ↗</a>` : `<span class="job-error-url-link" title="${escapeHtml(job.original_url)}">${escapeHtml(job.original_url)}</span>`}
            <button type="button" class="btn-copy-url" data-url="${escapeHtml(job.original_url)}" title="주소 복사">📋</button>
          </div>
        ` : ""}
        ${(sourceHref && sourceHref !== job.original_url) ? `
          <div class="job-error-url-row">
            <span class="job-error-url-label">출처 웹페이지:</span>
            <a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer" class="job-error-url-link" title="${escapeHtml(sourceHref)}">${escapeHtml(job.source_title ? `${job.source_title} (${sourceHref})` : sourceHref)} ↗</a>
          </div>
        ` : ""}
        <div class="job-error-detail">${escapeHtml(job.error_message)}</div>
      </div>
    ` : ""}
  `;

  // 복사 버튼 이벤트 바인딩
  card.querySelectorAll(".btn-copy-url").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const textToCopy = btn.getAttribute("data-url");
      if (!textToCopy) return;
      try {
        await navigator.clipboard.writeText(textToCopy);
        const origText = btn.textContent;
        btn.textContent = "✓";
        setTimeout(() => {
          btn.textContent = origText;
        }, 1200);
        showPopupToast("클립보드에 링크가 복사되었습니다!");
      } catch (err) {
        showPopupToast("복사 실패", true);
      }
    });
  });

  // 액션 버튼 이벤트 바인딩
  const pauseBtn = card.querySelector(".action-pause");
  if (pauseBtn) pauseBtn.addEventListener("click", () => handleJobAction(job.id, "pause"));

  const resumeBtn = card.querySelector(".action-resume");
  if (resumeBtn) resumeBtn.addEventListener("click", () => handleJobAction(job.id, "resume"));

  const retryBtn = card.querySelector(".action-retry");
  if (retryBtn) retryBtn.addEventListener("click", () => handleJobAction(job.id, "retry"));

  card.querySelectorAll(".action-force-dl").forEach((btn) => {
    btn.addEventListener("click", () => handleJobAction(job.id, "force_retry"));
  });

  const cancelBtn = card.querySelector(".action-cancel");
  if (cancelBtn) cancelBtn.addEventListener("click", () => handleJobAction(job.id, "cancel"));

  const deleteBtn = card.querySelector(".action-delete");
  if (deleteBtn) deleteBtn.addEventListener("click", () => handleJobAction(job.id, "delete"));

  return card;
}

function updateGroupCardInPlace(card, group) {
  const fillEl = card.querySelector(".group-progress-fill");
  if (fillEl) {
    fillEl.className = `job-progress-fill group-progress-fill ${group.status === "resolving" ? "indeterminate" : ""} status-${group.status}`;
    fillEl.style.width = `${group.progress}%`;
  }
  const bytesEl = card.querySelector(".group-bytes");
  if (bytesEl) {
    bytesEl.textContent =
      group.totalBytes > 0
        ? `${formatPopupBytes(group.downloadedBytes)} / ${formatPopupBytes(group.totalBytes)}${group.hasUnknownTotal ? "+" : ""}`
        : `${formatPopupBytes(group.downloadedBytes)} / 알 수 없음`;
  }
  const metaRight = card.querySelector(".group-meta-right");
  if (metaRight) {
    if (group.status === "downloading") {
      let html = `<span>${escapeHtml(formatPopupBytes(group.speedBps))}/s</span>`;
      if (group.etaStr) html += `<span style="color:var(--text-sub);">(${escapeHtml(group.etaStr)})</span>`;
      metaRight.innerHTML = html;
    } else if (group.status === "completed") {
      metaRight.innerHTML = `<span style="color:var(--status-green);">100%</span>`;
    } else {
      metaRight.innerHTML = "";
    }
  }
  group.items.forEach((child) => {
    const cRow = card.querySelector(`[data-child-id="${child.id}"]`);
    if (!cRow) return;
    const cFill = cRow.querySelector(".job-progress-fill");
    if (cFill) {
      cFill.style.width = `${child.status === "completed" ? 100 : Math.min(100, Math.max(0, child.progress || 0))}%`;
    }
    const cBytes = cRow.querySelector(".popup-child-bytes");
    if (cBytes) {
      cBytes.textContent = `${child.downloaded_str || "0 B"} / ${child.total_str || "알 수 없음"}`;
    }
  });
}

function createGroupCard(group) {
  const primary = group.primary;
  const isExpanded = popupExpandedGroups.has(group.id);
  const card = document.createElement("div");
  card.className = "job-card job-group-card";
  card.id = `group-${group.id}`;
  card.dataset.status = group.status;
  const childStatusSig = group.items
    .map((j) => `${j.id}:${j.status}:${j.download_dir || ""}`)
    .join(",");
  card.dataset.groupSig = `${group.status}:${group.totalCount}:${group.completedCount}:${group.failedCount}:${group.cancelledCount || 0}:${isExpanded ? 1 : 0}:${childStatusSig}`;

  const isCloud = Boolean(primary.is_cloud);
  const serviceTagClass = getServiceTagClass(primary.service_name, isCloud);
  const statusInfo = getStatusInfo(group.status, isCloud);
  const subfolderName = group.subfolderLabel || extractSubfolderName(primary);
  const displaySource = primary.source_title || (primary.source_url ? getDomainFromUrl(primary.source_url) : "");
  const sourceHref = safeLinkUrl(primary.source_url || primary.referer || "");

  const pillText =
    group.failedCount + group.cancelledCount > 0
      ? `📦 ${group.completedCount}/${group.totalCount} (${group.failedCount + group.cancelledCount} 실패)`
      : group.status === "completed"
        ? `📦 ${group.totalCount}개 파일`
        : `📦 ${group.completedCount}/${group.totalCount}`;

  const bytesText =
    group.totalBytes > 0
      ? `${formatPopupBytes(group.downloadedBytes)} / ${formatPopupBytes(group.totalBytes)}${group.hasUnknownTotal ? "+" : ""}`
      : `${formatPopupBytes(group.downloadedBytes)} / 알 수 없음`;

  const hasDownloading = group.items.some((j) => j.status === "downloading");
  const hasPaused = group.items.some((j) => j.status === "paused");
  const hasFailed = group.items.some((j) => ["failed", "cancelled"].includes(j.status));
  const hasForceEligible = group.items.some((j) => isPopupForceDownloadEligible(j));
  const hasActive = group.items.some((j) => ["downloading", "queued", "resolving", "paused"].includes(j.status));

  let groupActionBtns = "";
  if (hasDownloading) {
    groupActionBtns += `<button type="button" class="job-action-btn group-action-pause" title="그룹 전체 일시정지"><svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg></button>`;
  } else if (hasPaused) {
    groupActionBtns += `<button type="button" class="job-action-btn group-action-resume" title="그룹 전체 재개"><svg viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg></button>`;
  }
  if (hasForceEligible) {
    groupActionBtns += `<button type="button" class="job-action-btn action-force-dl-icon group-action-force-dl" title="차단된 실패 항목 강제 다운로드 (HTML 등 허용)">⚡</button>`;
  }
  if (hasFailed || group.status === "completed") {
    groupActionBtns += `<button type="button" class="job-action-btn group-action-retry" title="${hasFailed ? "실패 항목 다시 시도" : "그룹 전체 다시 다운로드"}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg></button>`;
  }
  if (hasActive) {
    groupActionBtns += `<button type="button" class="job-action-btn group-action-cancel" title="그룹 전체 취소"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg></button>`;
  }
  groupActionBtns += `<button type="button" class="job-action-btn btn-del group-action-delete" title="그룹 전체 목록에서 삭제"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg></button>`;

  const childrenHtml = group.items
    .map((child) => {
      const cStatus = getStatusInfo(child.status, isCloud);
      const cProg = child.status === "completed" ? 100 : Math.min(100, Math.max(0, child.progress || 0));
      const cForceEligible = isPopupForceDownloadEligible(child);
      const cHasErr = child.error_message && ["failed", "cancelled"].includes(child.status);
      const cRelPath = extractPopupChildRelativePath(child, group.commonDir);
      const cFullSub = extractSubfolderName(child);
      const cDisplayTitle = cRelPath
        ? `${cRelPath}/${child.filename}`
        : (cFullSub ? `${cFullSub}/${child.filename}` : child.filename);
      return `
        <div class="popup-group-child" data-child-id="${escapeHtml(child.id)}">
          <div class="popup-group-child-top">
            <div class="popup-group-child-title-wrap">
              ${cRelPath ? `<span class="popup-group-child-path" title="하위 폴더: ${escapeHtml(cRelPath)}">📁 ${escapeHtml(cRelPath)}/</span>` : ""}
              <span class="popup-group-child-name" title="${escapeHtml(cDisplayTitle)}">${escapeHtml(child.filename)}</span>
            </div>
            <div class="popup-group-child-actions">${renderActionButtons(child)}</div>
          </div>
          <div class="job-progress-track compact">
            <div class="job-progress-fill status-${child.status}" style="width: ${cProg}%"></div>
          </div>
          <div class="popup-group-child-meta">
            <span class="job-status-pill status-${child.status}">${cStatus.text}</span>
            <span class="popup-child-bytes">${escapeHtml(child.downloaded_str || "0 B")} / ${escapeHtml(child.total_str || "알 수 없음")}</span>
          </div>
          ${cHasErr ? `
            <div class="popup-group-child-error">
              <span class="popup-group-child-error-msg" title="${escapeHtml(child.error_message)}">${escapeHtml(child.error_message)}</span>
              ${cForceEligible ? `<button type="button" class="popup-force-dl-btn compact action-force-dl" title="HTML/응답 차단 검사를 무시하고 강제로 다운로드">⚡ 강제 다운로드</button>` : ""}
            </div>
          ` : ""}
        </div>
      `;
    })
    .join("");

  const metaRightHtml =
    group.status === "downloading"
      ? `<span>${escapeHtml(formatPopupBytes(group.speedBps))}/s</span>${group.etaStr ? `<span style="color:var(--text-sub);">(${escapeHtml(group.etaStr)})</span>` : ""}`
      : group.status === "completed"
        ? `<span style="color:var(--status-green);">100%</span>`
        : "";

  card.innerHTML = `
    <div class="job-header">
      <div class="job-info-left">
        <span class="job-service-tag ${serviceTagClass}">${escapeHtml(primary.service_name || "Direct")}</span>
        ${subfolderName ? `<span class="job-folder-tag" title="저장 폴더: ${escapeHtml(subfolderName)}">📁 ${escapeHtml(subfolderName)}</span>` : ""}
        <span class="popup-group-badge" title="클릭하여 파일 목록 펼치기/접기">${escapeHtml(pillText)}</span>
        ${displaySource ? `<span class="job-source-tag" title="출처: ${escapeHtml(displaySource)}">${sourceHref ? `<a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer">📝 ${escapeHtml(displaySource)} ↗</a>` : `📝 ${escapeHtml(displaySource)}`}</span>` : ""}
      </div>
      <div class="job-actions">
        ${groupActionBtns}
      </div>
    </div>
    <div class="job-title-row popup-group-title-row">
      <span class="job-title" title="${escapeHtml(group.displayTitle)}">${escapeHtml(group.displayTitle)}</span>
      <button type="button" class="popup-group-toggle-btn">${isExpanded ? "접기 ▲" : `${group.totalCount}개 보기 ▼`}</button>
    </div>
    <div class="job-progress-track">
      <div class="job-progress-fill group-progress-fill ${group.status === "resolving" ? "indeterminate" : ""} status-${group.status}" style="width: ${group.progress}%"></div>
    </div>
    <div class="job-meta">
      <div class="job-meta-left">
        <span class="job-status-pill status-${group.status}">${statusInfo.text} (${group.completedCount}/${group.totalCount})</span>
        <span class="job-bytes group-bytes">${escapeHtml(bytesText)}</span>
      </div>
      <div class="job-meta-right group-meta-right">${metaRightHtml}</div>
    </div>
    <div class="popup-group-children ${isExpanded ? "show" : ""}">
      ${childrenHtml}
    </div>
  `;

  const toggleGroup = () => {
    if (popupExpandedGroups.has(group.id)) {
      popupExpandedGroups.delete(group.id);
    } else {
      popupExpandedGroups.add(group.id);
    }
    renderJobs();
  };

  const toggleBtn = card.querySelector(".popup-group-toggle-btn");
  if (toggleBtn) toggleBtn.addEventListener("click", toggleGroup);
  const badgeEl = card.querySelector(".popup-group-badge");
  if (badgeEl) badgeEl.addEventListener("click", toggleGroup);

  const runGroupAction = async (action) => {
    let targets = group.items;
    if (action === "pause") targets = group.items.filter((j) => ["downloading", "queued"].includes(j.status));
    else if (action === "resume") targets = group.items.filter((j) => j.status === "paused");
    else if (action === "force_retry") {
      const eligible = group.items.filter((j) => isPopupForceDownloadEligible(j));
      targets = eligible.length > 0 ? eligible : group.items.filter((j) => ["failed", "cancelled"].includes(j.status));
    } else if (action === "retry") {
      const failed = group.items.filter((j) => ["failed", "cancelled"].includes(j.status));
      targets = failed.length > 0 ? failed : group.items;
    } else if (action === "cancel") {
      targets = group.items.filter((j) => ["downloading", "queued", "resolving", "paused"].includes(j.status));
    }
    if (action === "delete") popupExpandedGroups.delete(group.id);
    if (targets.length === 0) return;
    await Promise.all(targets.map((t) => handleJobAction(t.id, action, { silent: true, skipRefresh: true })));
    await fetchJobs();
    const actionLabels = {
      pause: "일시정지",
      resume: "재개",
      retry: "재시도",
      force_retry: "강제 다운로드",
      cancel: "취소",
      delete: "삭제",
    };
    showPopupToast(`그룹 ${targets.length}개 항목 ${actionLabels[action] || "처리"} 요청 완료`);
  };

  const gPause = card.querySelector(".group-action-pause");
  if (gPause) gPause.addEventListener("click", () => runGroupAction("pause"));
  const gResume = card.querySelector(".group-action-resume");
  if (gResume) gResume.addEventListener("click", () => runGroupAction("resume"));
  const gForce = card.querySelector(".group-action-force-dl");
  if (gForce) gForce.addEventListener("click", () => runGroupAction("force_retry"));
  const gRetry = card.querySelector(".group-action-retry");
  if (gRetry) gRetry.addEventListener("click", () => runGroupAction("retry"));
  const gCancel = card.querySelector(".group-action-cancel");
  if (gCancel) gCancel.addEventListener("click", () => runGroupAction("cancel"));
  const gDelete = card.querySelector(".group-action-delete");
  if (gDelete) gDelete.addEventListener("click", () => runGroupAction("delete"));

  // 개별 파일 액션 버튼 바인딩
  card.querySelectorAll(".popup-group-child").forEach((row) => {
    const cid = row.getAttribute("data-child-id");
    if (!cid) return;
    const pBtn = row.querySelector(".action-pause");
    if (pBtn) pBtn.addEventListener("click", () => handleJobAction(cid, "pause"));
    const rBtn = row.querySelector(".action-resume");
    if (rBtn) rBtn.addEventListener("click", () => handleJobAction(cid, "resume"));
    const rtBtn = row.querySelector(".action-retry");
    if (rtBtn) rtBtn.addEventListener("click", () => handleJobAction(cid, "retry"));
    row.querySelectorAll(".action-force-dl").forEach((fBtn) => {
      fBtn.addEventListener("click", () => handleJobAction(cid, "force_retry"));
    });
    const cBtn = row.querySelector(".action-cancel");
    if (cBtn) cBtn.addEventListener("click", () => handleJobAction(cid, "cancel"));
    const dBtn = row.querySelector(".action-delete");
    if (dBtn) dBtn.addEventListener("click", () => handleJobAction(cid, "delete"));
  });

  return card;
}

function isPopupForceDownloadEligible(job) {
  if (!job || (job.status !== "failed" && job.status !== "cancelled")) {
    return false;
  }
  const err = String(job.error_message || "");
  if (
    err.includes("웹페이지(HTML)") ||
    err.includes("API 응답(JSON)") ||
    err.toUpperCase().includes("HTML")
  ) {
    return true;
  }
  const fname = String(job.filename || "").trim().toLowerCase();
  if (fname.endsWith(".html") || fname.endsWith(".htm")) {
    return true;
  }
  return false;
}

function renderActionButtons(job) {
  let btns = "";

  const safeCloudUrl = safeLinkUrl(job.cloud_url);
  if (job.is_cloud && job.status === "completed" && safeCloudUrl) {
    btns += `
      <a href="${escapeHtml(safeCloudUrl)}" target="_blank" rel="noopener noreferrer" class="job-cloud-link" title="내 클라우드 드라이브 열기">
        ☁️ 열기 ↗
      </a>
    `;
  }

  if (job.status === "downloading") {
    btns += `
      <button type="button" class="job-action-btn action-pause" title="일시정지">
        <svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>
      </button>
    `;
  } else if (job.status === "paused") {
    btns += `
      <button type="button" class="job-action-btn action-resume" title="다운로드 재개">
        <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
      </button>
    `;
  } else if (job.status === "failed" || job.status === "cancelled") {
    if (isPopupForceDownloadEligible(job)) {
      btns += `
        <button type="button" class="job-action-btn action-force-dl-icon action-force-dl" title="차단 무시 강제 다운로드 (HTML 등 허용)">⚡</button>
      `;
    }
    btns += `
      <button type="button" class="job-action-btn action-retry" title="다시 시도">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg>
      </button>
    `;
  } else if (job.status === "completed") {
    btns += `
      <button type="button" class="job-action-btn action-retry" title="다시 다운로드">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg>
      </button>
    `;
  }

  if (["downloading", "queued", "resolving", "paused"].includes(job.status)) {
    btns += `
      <button type="button" class="job-action-btn action-cancel" title="취소">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
      </button>
    `;
  }

  btns += `
    <button type="button" class="job-action-btn btn-del action-delete" title="목록에서 삭제">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
    </button>
  `;

  return btns;
}

async function handleJobAction(jobId, action, opts = {}) {
  const { silent = false, skipRefresh = false } = opts || {};
  const serverUrl = normalizeServerUrl(serverUrlInput.value);
  if (!serverUrl) return false;

  try {
    let url = `${serverUrl}/api/jobs/${jobId}/${action}`;
    let method = "POST";
    const headers = { ...getAuthHeaders() };
    let body = undefined;

    if (action === "delete") {
      url = `${serverUrl}/api/jobs/${jobId}`;
      method = "DELETE";
    } else if (action === "force_retry") {
      url = `${serverUrl}/api/jobs/${jobId}/retry`;
      method = "POST";
      headers["Content-Type"] = "application/json";
      body = JSON.stringify({ force: true, allow_html: true });
    }

    const fetchOpts = {
      method: method,
      credentials: "omit",
      headers: headers,
    };
    if (body !== undefined) {
      fetchOpts.body = body;
    }

    const res = await fetchWithTimeout(url, fetchOpts, 2500);

    if (res.ok) {
      if (!skipRefresh) {
        await fetchJobs();
      }
      if (!silent) {
        if (action === "cancel") {
          showPopupToast("다운로드가 취소되었습니다.");
        } else if (action === "pause") {
          showPopupToast("다운로드가 일시정지되었습니다.");
        } else if (action === "resume") {
          showPopupToast("다운로드가 재개되었습니다.");
        } else if (action === "force_retry") {
          showPopupToast("차단 검사를 무시하고 강제 다운로드를 시작합니다.");
        }
      }
      return true;
    } else {
      if (!silent) {
        const data = await res.json().catch(() => ({}));
        showPopupToast(data.error || "작업 처리에 실패했습니다.", true);
      }
      return false;
    }
  } catch (err) {
    if (!silent) {
      const errMsg = err && err.name === "AbortError" ? "서버 응답 시간 초과" : err.message;
      showPopupToast(`작업 처리 실패: ${errMsg}`, true);
    }
    return false;
  }
}

function getStatusInfo(status, isCloud = false) {
  switch (status) {
    case "queued":
      return { text: "대기 중" };
    case "resolving":
      return { text: isCloud ? "클라우드 전송 중" : "링크 분석 중" };
    case "downloading":
      return { text: "다운로드 중" };
    case "paused":
      return { text: "일시정지" };
    case "completed":
      return { text: isCloud ? "☁️ 클라우드 보관됨" : "완료됨" };
    case "failed":
      return { text: "실패" };
    case "cancelled":
      return { text: "취소됨" };
    default:
      return { text: status || "알 수 없음" };
  }
}

function getServiceTagClass(serviceName, isCloud = false) {
  const lower = (serviceName || "").toLowerCase();
  if (isCloud || lower.includes("클라우드") || lower.includes("cloud")) return "tag-terabox-cloud";
  if (lower.includes("mega") && !lower.includes("megaup")) return "tag-mega";
  if (lower.includes("mybox")) return "tag-mybox";
  if (lower.includes("naver") || lower.includes("네이버")) return "tag-naver";
  if (lower.includes("tistory") || lower.includes("티스토리")) return "tag-tistory";
  if (lower.includes("gdrive") || lower.includes("google") || lower.includes("구글")) return "tag-gdrive";
  if (lower.includes("terabox") || lower.includes("테라박스")) return "tag-terabox";
  if (lower.includes("gigafile") || lower.includes("기가파일")) return "tag-gigafile";
  if (lower.includes("transfer.it") || lower.includes("transferit")) return "tag-transferit";
  if (lower.includes("wetransfer") || lower.includes("we.tl")) return "tag-wetransfer";
  if (lower.includes("proton")) return "tag-protondrive";
  if (lower.includes("1fichier") || lower.includes("onefichier")) return "tag-onefichier";
  if (lower.includes("kio")) return "tag-kio";
  if (lower.includes("gofile")) return "tag-gofile";
  if (lower.includes("viking")) return "tag-viking";
  if (lower.includes("megaup")) return "tag-megaup";
  if (lower.includes("x-share") || lower.includes("xshare")) return "tag-xshare";
  if (lower.includes("romsfun")) return "tag-romsfun";
  if (lower.includes("romspure")) return "tag-romspure";
  if (lower.includes("wowroms")) return "tag-wowroms";
  if (lower.includes("planetemu")) return "tag-planetemu";
  if (lower.includes("vimm")) return "tag-vimm";
  if (lower.includes("mediafire")) return "tag-mediafire";
  if (lower.includes("filekeeper")) return "tag-filekeeper";
  if (lower.includes("datanodes")) return "tag-datanodes";
  if (lower.includes("buzzheavier") || lower.includes("bzzhr")) return "tag-buzzheavier";
  if (lower.includes("akirabox")) return "tag-akirabox";
  if (lower.includes("pixeldrain")) return "tag-pixeldrain";
  if (lower.includes("rootz")) return "tag-rootz";
  if (lower.includes("github") || lower.includes("깃허브")) return "tag-github";
  if (lower.includes("torrent") || lower.includes("마그넷")) return "tag-torrent";
  return "tag-direct";
}

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function safeLinkUrl(url) {
  if (!url || typeof url !== "string") return "";
  const trimmed = url.trim();
  if (/^(https?:\/\/|magnet:\?)/i.test(trimmed)) {
    return trimmed;
  }
  return "";
}

// ==========================================
// 클립보드 다운로드 링크 감지 및 자동 입력
// ==========================================

const CLIPBOARD_HOSTING_PATTERNS = [
  /mega\.(?:nz|co\.nz|io)\/(?:file\/|folder\/|#?!)/i,
  /(?:1024terabox|terabox|teraboxapp|freeterabox|1024tera|teraboxlink)\.(?:com|app)/i,
  /gofile\.io\/d\//i,
  /1fichier\.com\/\?/i,
  /transfer\.it\/t\//i,
  /(?:we\.tl\/t-[a-zA-Z0-9_-]+|wetransfer\.com\/downloads\/[a-zA-Z0-9]+)/i,
  /(?:gigafile\.nu|xgf\.nu)\//i,
  /kio\.ac\/[cf]\//i,
  /mybox\.naver\.com\/share\//i,
  /(?:downapi\.cafe\.naver\.com|cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|[A-Za-z0-9_-]+\?iframe_url|ArticleRead\.nhn\?|ca-fe\/))/i,
  /(?:\.tistory\.com\/(?:(?:m\/)?\d+|entry\/|attachment)|kakaocdn\.net\/dn|daumcdn\.net)/i,
  /rootz\.so\/d\//i,
  /^https?:\/\/(?:(?:www\.)?github\.com\/(?!(?:settings|notifications|explore|trending|topics|marketplace|sponsors|login|signup|join|orgs|organizations|users|search|features|pricing|enterprise|about|security|customer-stories|readme|collections|events|codespaces|copilot|pulls|issues|site|solutions|resources|account|apps|dashboard)(?:\/|$|\?|#))[^\/\s?#]+\/[^\/\s?#]+(?:\/(?:releases|archive|zipball|tarball|raw|blob|tree)(?:\/|$|\?|#)|\/?(?:$|\?|#))|(?:raw|objects|release-assets|gist)\.githubusercontent\.com\/[^\/\s]+\/|codeload\.github\.com\/[^\/\s]+\/)/i,
  /romsfun\.com\/download\//i,
  /romspure\.cc\/(?:download|roms)\//i,
  /wowroms\.com\//i,
  /planetemu\.net\/(?:[a-z]{2}\/)?(?:roms?\/[^/?#]+\/[^/?#]+|download\/rom)/i,
  /vimm\.net\/vault\//i,
  /x-share\.net\/[sb]\//i,
  /(?:drive|docs|drive\.usercontent)\.google\.com\/(?:file\/(?:u\/\d+\/)?d\/|open\?id=|uc\?(?:[^#\s]*&)?id=|drive\/(?:u\/\d+\/)?folders\/|download\?id=)/i,
  /mediafire\.com\/(?:file|download|view|\?)/i,
  /filekeeper\.net\/[a-zA-Z0-9_-]+/i,
  /datanodes\.to\/[a-zA-Z0-9_-]+/i,
  /(?:buzzheavier\.com|bzzhr\.to)\/[a-zA-Z0-9_-]+/i,
  /akirabox\.(?:to|com|net)\/(?:[a-zA-Z0-9_-]+\/file|[a-zA-Z0-9_-]+)/i,
  /(?:vik[i1]ngf[i1]le\.[a-z]{2,})\/[fd]\//i,
  /megaup\.net\//i,
  /(?:pixeldrain\.(?:com|net)\/(?:u|l|d|api\/file)\/|pixeldra\.in\/)/i,
  /teeteetee-korean\.com\/(?:projects\/[a-zA-Z0-9_\-]+|api\/patch-releases|api\/[a-z0-9_\-]+-xdelta|downloads\/)/i,
  /hangulteo\.com\/[a-zA-Z0-9_\-]+/i,
];

const CLIPBOARD_FILE_EXT_REGEX = /\.(zip|rar|7z|tar|gz|bz2|xz|iso|bin|cue|chd|nsp|xci|nsz|apk|exe|msi|dmg|pkg|xdelta|bps|ips|ups|ppf|patch|mp4|mkv|avi|mov|webm|mp3|flac|wav|torrent)(\?.*)?$/i;

function decodeClipboardBase64Once(token) {
  if (!token || token.length < 16) return "";
  try {
    let normalized = token.replace(/-/g, "+").replace(/_/g, "/");
    while (normalized.length % 4 !== 0) {
      normalized += "=";
    }
    const binary = atob(normalized);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    const decoded = new TextDecoder("utf-8", { fatal: false }).decode(bytes).trim();
    if (!decoded || /[\x00-\x08\x0e-\x1f]/.test(decoded)) {
      return "";
    }
    return decoded;
  } catch (e) {
    return "";
  }
}

function decodeClipboardBase64Chain(token) {
  let current = decodeClipboardBase64Once(token);
  if (!current) return "";
  if (/^[A-Za-z0-9+/_-]{16,}={0,2}$/.test(current)) {
    const second = decodeClipboardBase64Once(current);
    if (second) {
      current = second;
    }
  }
  return current;
}

function isSupportedDownloadUrl(candidate, fromBase64 = false) {
  if (!candidate) return false;
  if (candidate.startsWith("magnet:?")) return true;
  if (CLIPBOARD_HOSTING_PATTERNS.some((re) => re.test(candidate))) return true;
  if (CLIPBOARD_FILE_EXT_REGEX.test(candidate)) return true;
  if (fromBase64) {
    try {
      const parsed = new URL(candidate);
      return (parsed.protocol === "http:" || parsed.protocol === "https:") && parsed.hostname.includes(".");
    } catch (e) {
      return false;
    }
  }
  return false;
}

function parseClipboardDownloadText(rawText) {
  const text = (rawText || "").trim();
  if (!text || text.length > 8000) return null;

  const urlRegex = /(?:https?:\/\/[^\s<>"'`|]+|magnet:\?xt=[^\s<>"'`|]+)/gi;
  const b64Regex = /(?:[A-Za-z0-9+/_-]{16,}={0,2})/g;
  const pwRegex = /(?:비번|암호|비밀번호|추출\s*코드|dlkey|pwd|pw|pass|password|code)\s*[:=]\s*([^\s"'<>\n\r,;]{2,32})|(?:비번|암호|비밀번호|추출\s*코드)\s+([a-zA-Z0-9_!@#$%^&*-]{2,32})/i;

  const urls = [];
  const seen = new Set();

  const tryAdd = (raw, fromBase64) => {
    const cleaned = (raw || "").trim().replace(/[.,;:)\]>\x7d"']+$/, "");
    if (!cleaned || seen.has(cleaned)) return;
    if (!isSupportedDownloadUrl(cleaned, fromBase64)) return;
    seen.add(cleaned);
    urls.push(cleaned);
  };

  let m;
  while ((m = urlRegex.exec(text)) !== null) {
    tryAdd(m[0], false);
  }

  let b64m;
  while ((b64m = b64Regex.exec(text)) !== null) {
    const decoded = decodeClipboardBase64Chain(b64m[0]);
    if (!decoded) continue;
    if (decoded.includes("http://") || decoded.includes("https://") || decoded.includes("magnet:?")) {
      const inner = decoded.match(urlRegex);
      if (inner) {
        for (const u of inner) {
          tryAdd(u, true);
        }
      }
    }
  }

  if (urls.length === 0) return null;

  let password = "";
  const pwMatch = text.match(pwRegex);
  if (pwMatch) {
    password = (pwMatch[1] || pwMatch[2] || "").trim();
  }

  return { urls, password };
}

async function tryAutoFillFromClipboard() {
  try {
    const config = await getStorageConfig();
    if (config.clipboardAutoFill === false) return;
    if (!manualUrlInput || manualUrlInput.value.trim() !== "") return;

    const stored = await new Promise((resolve) => {
      try {
        if (chrome.storage && chrome.storage.local) {
          chrome.storage.local.get(
            ["lastCopiedClipboardText", "lastCopiedClipboardAt", "lastSentClipboardText"],
            (items) => {
              void chrome.runtime.lastError;
              resolve(items || {});
            }
          );
        } else {
          resolve({});
        }
      } catch (e) {
        resolve({});
      }
    });

    const clipText = (stored.lastCopiedClipboardText || "").trim();
    if (!clipText) return;

    const copiedAt = Number(stored.lastCopiedClipboardAt || 0);
    if (!copiedAt || Date.now() - copiedAt > 30 * 60 * 1000) {
      return;
    }

    if (stored.lastSentClipboardText && stored.lastSentClipboardText === clipText) {
      return;
    }

    const parsed = parseClipboardDownloadText(clipText);
    if (!parsed || parsed.urls.length === 0) return;

    if (directAddContent && !directAddContent.classList.contains("show")) {
      directAddContent.classList.add("show");
    }

    manualUrlInput.value = parsed.urls.join("\n");
    if (parsed.password && manualPasswordInput && !manualPasswordInput.value.trim()) {
      manualPasswordInput.value = parsed.password;
    }
    autoFilledClipboardRawText = clipText;
    showPopupToast(`📋 복사한 ${parsed.urls.length}개의 다운로드 링크를 불러왔습니다.`);
  } catch (e) {
    // 저장된 클립보드 캐시 읽기 실패 등은 조용히 무시
  }
}

function clearSubfolderInputsAndContext() {
  if (manualSubfolderInput) manualSubfolderInput.value = "";
  if (scanSubfolderInput) scanSubfolderInput.value = "";
  try {
    if (chrome.storage && chrome.storage.local) {
      chrome.storage.local.remove(["pendingRetroDbContext"], () => {
        void chrome.runtime.lastError;
      });
    }
  } catch (e) {}
  try {
    chrome.runtime.sendMessage({ action: "clearRetroDbContext" }, () => {
      void chrome.runtime.lastError;
    });
  } catch (e) {}
}

async function tryAutoFillRetroDbSubfolder() {
  try {
    if (!chrome.storage || !chrome.storage.local) return;
    const items = await new Promise((resolve) =>
      chrome.storage.local.get(["pendingRetroDbContext"], (data) => {
        void chrome.runtime.lastError;
        resolve(data || {});
      })
    );
    const ctx = items && items.pendingRetroDbContext;
    if (!ctx || typeof ctx !== "object" || !ctx.subfolder) return;
    if (typeof ctx.clickedAt !== "number" || Date.now() - ctx.clickedAt > 5 * 60 * 1000) {
      return;
    }
    if (manualSubfolderInput && !manualSubfolderInput.value.trim()) {
      manualSubfolderInput.value = ctx.subfolder;
    }
    if (scanSubfolderInput && !scanSubfolderInput.value.trim()) {
      scanSubfolderInput.value = ctx.subfolder;
    }
    // 1회성 적용: 팝업 입력창에 자동 지정 후 저장소의 컨텍스트는 즉시 제거하여 후속 다운로드/새 창 영향 방지
    try {
      chrome.storage.local.remove(["pendingRetroDbContext"], () => {
        void chrome.runtime.lastError;
      });
      chrome.runtime.sendMessage({ action: "clearRetroDbContext" }, () => {
        void chrome.runtime.lastError;
      });
    } catch (e) {}
  } catch (e) {}
}

// ==========================================
// URL 전송 관련
// ==========================================

function maybePromptSettingsOnSendError(err) {
  const msg = (err && err.message) || "";
  if (
    msg.includes("연결할 수 없습니다") ||
    msg.includes("인증 실패") ||
    msg.includes("서버 주소")
  ) {
    if (settingsModal) settingsModal.classList.add("show");
    if (typeof showTestResult === "function" && testResult) {
      showTestResult(false, `❌ ${msg}`);
    }
  }
}

async function sendCurrentTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.url) {
    showPopupToast("현재 탭의 URL을 가져올 수 없습니다.", true);
    return;
  }

  if (!/^(https?:\/\/|magnet:\?)/i.test(tab.url)) {
    showPopupToast("현재 탭은 다운로드 가능한 웹페이지가 아닙니다.", true);
    return;
  }

  const subfolder = (manualSubfolderInput ? manualSubfolderInput.value : "").trim();
  sendCurrentTabBtn.disabled = true;
  const originalHtml = sendCurrentTabBtn.innerHTML;
  sendCurrentTabBtn.innerHTML = `<span>전송 중...</span>`;

  try {
    // 네이버 카페 게시글인 경우 브라우저 탭 세션으로 첨부파일 직접 추출 시도
    const isNaverCafe = /(?:cafe\.naver\.com|m\.cafe\.naver\.com)/i.test(tab.url);
    const cafeArticleMatch = tab.url.match(/cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|ArticleRead\.nhn\?|ca-fe\/)/i);
    if (isNaverCafe && cafeArticleMatch && tab.id) {
      try {
        const scanResults = await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: extractPageDownloadLinksInPage,
        });
        if (scanResults && scanResults[0] && Array.isArray(scanResults[0].result)) {
          const directFiles = scanResults[0].result.filter(
            (item) => item.url && (item.url.includes("downapi.cafe.naver.com") || item.filename)
          );
          if (directFiles.length > 0) {
            const items = directFiles.map((f) => ({
              url: f.url,
              filename: f.filename || f.title || "",
              subfolder: subfolder || f.subfolder || "",
              referer: tab.url,
              source_title: tab.title || "",
              source_url: tab.url,
            }));
            const resData = await sendBatchJobs(
              items,
              subfolder,
              tab.url,
              tab.title || "",
              tab.url
            );
            clearSubfolderInputsAndContext();
            sendCurrentTabBtn.innerHTML = `<span>✓ 전송 완료!</span>`;
            const addedCount = resData.added_count || items.length;
            showPopupToast(`✅ 네이버 카페 첨부파일 ${addedCount}개가 서버로 전송되었습니다!`);
            setTimeout(() => {
              sendCurrentTabBtn.disabled = false;
              sendCurrentTabBtn.innerHTML = originalHtml;
            }, 1400);

            switchToActiveTab();
            await fetchJobs();
            return;
          }
        }
      } catch (scanErr) {
        console.warn("네이버 카페 탭 내 첨부파일 사전 추출 실패, URL 직접 전송으로 대체:", scanErr);
      }
    }

    // AkiraBox 페이지인 경우 #download 요소 및 파일명 직접 검사
    const isAkiraBox = /akirabox\.(?:to|com|net)/i.test(tab.url);
    if (isAkiraBox && tab.id) {
      try {
        const akiraRes = await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: () => {
            let fileName = "";
            const h1 = document.querySelector("h1");
            if (h1 && h1.innerText && h1.innerText.trim()) {
              fileName = h1.innerText.trim();
            } else if (document.title) {
              fileName = document.title.replace(/\s*·\s*AkiraBox.*$/i, "").trim();
            }
            const btn = document.querySelector("#download, a.download-button");
            const hasDirect = btn && btn.href && btn.href.startsWith("http") && !btn.href.endsWith("#") && !btn.href.endsWith("/file");
            return {
              direct_url: hasDirect ? btn.href : "",
              filename: fileName,
            };
          },
        });
        if (akiraRes && akiraRes[0] && akiraRes[0].result) {
          const resObj = akiraRes[0].result;
          const targetLink = resObj.direct_url || tab.url;
          const resolvedFilename = resObj.filename || "";
          const resData = await sendUrl(targetLink, subfolder, "", "", tab.url, tab.title || "", tab.url, resolvedFilename);
          clearSubfolderInputsAndContext();
          sendCurrentTabBtn.innerHTML = `<span>✓ 전송 완료!</span>`;
          showPopupToast(`✅ AkiraBox 작업이 서버로 전송되었습니다! (${resolvedFilename || "전송 완료"})`);
          setTimeout(() => {
            sendCurrentTabBtn.disabled = false;
            sendCurrentTabBtn.innerHTML = originalHtml;
          }, 1400);

          switchToActiveTab();
          await fetchJobs();
          return;
        }
      } catch (akiraErr) {
        console.warn("AkiraBox 직링크 사전 추출 건너뜀:", akiraErr);
      }
    }

    let activePageHtml = "";
    if (tab.id && !DIRECT_HOST_TAB_REGEX.test(tab.url) && chrome.scripting && chrome.scripting.executeScript) {
      try {
        const htmlRes = await chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: () => {
            try {
              let targetDoc = document;
              try {
                const mf = document.querySelector("#mainFrame");
                if (mf && mf.contentDocument && mf.contentDocument.body) {
                  targetDoc = mf.contentDocument;
                }
              } catch (e) {}
              const title = targetDoc.title || document.title || "";
              const bodyClone = targetDoc.body ? targetDoc.body.cloneNode(true) : null;
              if (!bodyClone) return "";
              bodyClone.querySelectorAll("style, svg, noscript, iframe").forEach((el) => el.remove());
              let bodyHtml = bodyClone.innerHTML || "";
              if (bodyHtml.length > 450000) {
                bodyClone.querySelectorAll("script").forEach((el) => el.remove());
                bodyHtml = bodyClone.innerHTML || "";
              }
              if (bodyHtml.length > 500000) {
                bodyHtml = bodyHtml.slice(0, 500000);
              }
              return `<!doctype html><html><head><title>${title.replace(/</g, "&lt;")}</title></head><body>${bodyHtml}</body></html>`;
            } catch (e) {
              return "";
            }
          },
        });
        if (htmlRes && htmlRes[0] && typeof htmlRes[0].result === "string") {
          activePageHtml = htmlRes[0].result;
        }
      } catch (htmlErr) {
        console.warn("현재 탭 HTML 수집 건너뜀:", htmlErr);
      }
    }

    const resData = await sendUrl(tab.url, subfolder, "", "", tab.url, tab.title || "", tab.url, "", "", activePageHtml);
    if (tab.id && resData && Array.isArray(resData.jobs) && resData.jobs.length > 0) {
      const jobIds = resData.jobs.map((j) => j && j.id).filter(Boolean);
      if (jobIds.length > 0 && chrome.runtime && chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({
          action: "watchJobsForAutoClose",
          tabId: tab.id,
          jobIds,
          subfolder: subfolder || "",
        }, () => { void chrome.runtime.lastError; });
      }
    }
    clearSubfolderInputsAndContext();
    sendCurrentTabBtn.innerHTML = `<span>✓ 전송 완료!</span>`;
    const addedCount = resData.added_count || 1;
    showPopupToast(`✅ ${addedCount}개의 작업이 서버로 전송되었습니다!`);
    setTimeout(() => {
      sendCurrentTabBtn.disabled = false;
      sendCurrentTabBtn.innerHTML = originalHtml;
    }, 1400);

    switchToActiveTab();
    await fetchJobs();
  } catch (err) {
    showPopupToast("전송 실패: " + err.message, true);
    maybePromptSettingsOnSendError(err);
    sendCurrentTabBtn.disabled = false;
    sendCurrentTabBtn.innerHTML = originalHtml;
  }
}

async function readClipboardTextSafely() {
  if (navigator.clipboard && typeof navigator.clipboard.readText === "function") {
    try {
      return await navigator.clipboard.readText();
    } catch (err) {
      // 일부 환경에서 focus 타이밍 이슈 시 execCommand 폴백 시도
    }
  }
  try {
    const tmp = document.createElement("textarea");
    tmp.style.position = "fixed";
    tmp.style.opacity = "0";
    tmp.style.pointerEvents = "none";
    document.body.appendChild(tmp);
    tmp.focus();
    const ok = document.execCommand("paste");
    const text = ok ? tmp.value : "";
    document.body.removeChild(tmp);
    return text;
  } catch (e) {
    return "";
  }
}

async function pasteClipboardToManualInput() {
  if (!manualUrlInput) return;
  const clipText = (await readClipboardTextSafely()).trim();
  if (!clipText) {
    showPopupToast("클립보드에 붙여넣을 텍스트가 없습니다.", true);
    return;
  }

  if (directAddContent && !directAddContent.classList.contains("show")) {
    directAddContent.classList.add("show");
  }

  const currentVal = manualUrlInput.value.trim();
  if (!currentVal) {
    manualUrlInput.value = clipText;
  } else if (!currentVal.includes(clipText)) {
    manualUrlInput.value = `${currentVal}\n${clipText}`;
  }

  let extractedPw = false;
  try {
    const parsed = parseClipboardDownloadText(clipText);
    if (
      parsed &&
      parsed.password &&
      manualPasswordInput &&
      !manualPasswordInput.value.trim()
    ) {
      manualPasswordInput.value = parsed.password;
      extractedPw = true;
    }
  } catch (e) {}

  manualUrlInput.focus();
  manualUrlInput.selectionStart = manualUrlInput.value.length;
  manualUrlInput.selectionEnd = manualUrlInput.value.length;

  showPopupToast(
    extractedPw
      ? "📋 클립보드 내용과 추출 암호를 붙여넣었습니다."
      : "📋 클립보드 내용을 붙여넣었습니다."
  );
}

async function sendManualUrl() {
  const raw = manualUrlInput.value.trim();
  const subfolder = (manualSubfolderInput ? manualSubfolderInput.value : "").trim();
  const password = (manualPasswordInput ? manualPasswordInput.value : "").trim();
  if (!raw) {
    showPopupToast("전송할 다운로드 링크를 입력해주세요.", true);
    return;
  }

  sendManualBtn.disabled = true;
  sendManualBtn.textContent = "전송 중...";

  try {
    let referer = "";
    let sourceTitle = "";
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab && tab.url && /^https?:\/\//i.test(tab.url)) {
        referer = tab.url;
        sourceTitle = tab.title || "";
      }
    } catch (e) {}

    const resData = await sendUrl(raw, subfolder, password, "", referer, sourceTitle, referer);
    try {
      const sentClipVal = autoFilledClipboardRawText || raw;
      if (sentClipVal && chrome.storage && chrome.storage.local) {
        chrome.storage.local.set({ lastSentClipboardText: sentClipVal });
      }
    } catch (e) {}
    autoFilledClipboardRawText = "";
    manualUrlInput.value = "";
    clearSubfolderInputsAndContext();
    if (manualPasswordInput) manualPasswordInput.value = "";
    sendManualBtn.textContent = "✓ 전송 완료!";
    const addedCount = resData.added_count || 1;
    showPopupToast(`✅ ${addedCount}개의 링크가 서버로 전송되었습니다!`);
    setTimeout(() => {
      sendManualBtn.disabled = false;
      sendManualBtn.textContent = "링크 전송";
    }, 1400);

    switchToActiveTab();
    await fetchJobs();
  } catch (err) {
    showPopupToast("전송 실패: " + err.message, true);
    maybePromptSettingsOnSendError(err);
    sendManualBtn.disabled = false;
    sendManualBtn.textContent = "링크 전송";
  }
}

function switchToActiveTab() {
  tabBtns.forEach((b) => {
    if (b.getAttribute("data-tab") === "active") {
      b.classList.add("active");
    } else {
      b.classList.remove("active");
    }
  });
  currentTab = "active";
  popupCurrentPage = 1;
}

async function sendUrl(targetUrl, subfolder = "", password = "", teraboxMode = "", referer = "", sourceTitle = "", sourceUrl = "", filename = "", cookies = "", pageHtml = "") {
  const serverUrl = normalizeServerUrl(serverUrlInput.value);
  if (!serverUrl) {
    throw new Error("서버 주소를 먼저 설정해 주세요.");
  }

  const payload = { url: targetUrl };
  if (subfolder) {
    payload.subfolder = subfolder;
  }
  if (password) {
    payload.password = password;
    payload.terabox_password = password;
  }
  if (teraboxMode) {
    payload.terabox_mode = teraboxMode;
  }
  if (referer) {
    payload.referer = referer;
  }
  if (sourceTitle) {
    payload.source_title = sourceTitle;
  }
  if (sourceUrl) {
    payload.source_url = sourceUrl;
  }
  if (filename) {
    payload.filename = filename;
  }
  if (cookies) {
    payload.cookies = cookies;
  }
  if (pageHtml && typeof pageHtml === "string") {
    payload.page_html = pageHtml.slice(0, 520000);
  }

  let res;
  try {
    res = await fetchWithTimeout(
      `${serverUrl}/api/jobs`,
      {
        method: "POST",
        credentials: "omit",
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      },
      4000
    );
  } catch (networkErr) {
    throw new Error("서버에 연결할 수 없습니다. 서버 IP 설정을 확인하세요.");
  }

  const data = await res.json().catch(() => ({}));

  if (res.status === 401) {
    throw new Error("비밀번호 인증 실패 (설정을 확인하세요)");
  }

  if (!res.ok || !data.success) {
    throw new Error(data.error || `서버 에러 (${res.status})`);
  }

  return data;
}

async function sendBatchJobs(items, subfolder = "", referer = "", sourceTitle = "", sourceUrl = "") {
  const serverUrl = normalizeServerUrl(serverUrlInput.value);
  if (!serverUrl) {
    throw new Error("서버 주소를 먼저 설정해 주세요.");
  }

  const payload = { items: items };
  if (subfolder) {
    payload.subfolder = subfolder;
  }
  if (referer) {
    payload.referer = referer;
  }
  if (sourceTitle) {
    payload.source_title = sourceTitle;
  }
  if (sourceUrl) {
    payload.source_url = sourceUrl;
  }

  let res;
  try {
    res = await fetchWithTimeout(
      `${serverUrl}/api/jobs`,
      {
        method: "POST",
        credentials: "omit",
        headers: getAuthHeaders(),
        body: JSON.stringify(payload),
      },
      8000
    );
  } catch (networkErr) {
    throw new Error("서버에 연결할 수 없습니다. 서버 IP 설정을 확인하세요.");
  }

  const data = await res.json().catch(() => ({}));

  if (res.status === 401) {
    throw new Error("비밀번호 인증 실패 (설정을 확인하세요)");
  }

  if (!res.ok || !data.success) {
    throw new Error(data.error || `서버 에러 (${res.status})`);
  }

  return data;
}

// ==========================================
// 현재 페이지 다운로드 링크 스캔 기능
// ==========================================

const DIRECT_HOST_TAB_REGEX =
  /(?:mega\.(?:nz|co\.nz|io)\/|gofile\.io\/d\/|(?:1024terabox|terabox|teraboxapp|1024tera|freeterabox)\.(?:com|app)\/|drive\.google\.com\/|1fichier\.com\/\?|transfer\.it\/t\/|we\.tl\/t-|wetransfer\.com\/downloads\/|drive\.proton(?:mail)?\.(?:me|com)\/urls\/|(?:gigafile\.nu|xgf\.nu)\/|kio\.ac\/[cf]\/|mybox\.naver\.com\/share\/|pixeldrain\.(?:com|net)\/|pixeldra\.in\/|mediafire\.com\/|akirabox\.(?:to|com|net)\/|buzzheavier\.com\/|bzzhr\.to\/|datanodes\.to\/|vik[i1]ngf[i1]le\.|megaup\.net\/|filekeeper\.net\/|rootz\.so\/d\/|storage\.to\/|cdn\.filehosting\.io\/|vimm\.net\/vault\/|wowroms\.com\/|github\.com\/[^/]+\/[^/]+\/(?:releases|archive|blob|raw)\/|\.(?:zip|7z|rar|tar|gz|xz|iso|chd|nsp|xci|cia|apk|exe|msi|dmg|torrent)(?:$|\?|#))/i;

async function smartDownloadCurrentPage() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.url || !/^https?:\/\//i.test(tab.url)) {
    showPopupToast("일반 웹페이지에서만 다운로드 전송이 가능합니다.", true);
    return;
  }

  // 1) 이미 클라우드/파일 호스팅 직링크 탭이면 즉시 서버로 전송
  if (DIRECT_HOST_TAB_REGEX.test(tab.url)) {
    await sendCurrentTab();
    return;
  }

  // 2) 게시글/커뮤니티 페이지면 먼저 브라우저 DOM에서 링크·Base64·암호 자동 스캔
  if (!tab.id || !chrome.scripting || !chrome.scripting.executeScript) {
    await sendCurrentTab();
    return;
  }

  sendCurrentTabBtn.disabled = true;
  const originalHtml = sendCurrentTabBtn.innerHTML;
  sendCurrentTabBtn.innerHTML = `<span>페이지 분석 중...</span>`;

  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractPageDownloadLinksInPage,
    });

    sendCurrentTabBtn.disabled = false;
    sendCurrentTabBtn.innerHTML = originalHtml;

    const found =
      results && results[0] && Array.isArray(results[0].result)
        ? results[0].result
        : [];

    if (found.length > 0) {
      scannedLinks = found;
      renderScannedLinks();
      if (scanSection) {
        scanSection.classList.remove("hidden");
        scanSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
      showPopupToast(`🔍 ${scannedLinks.length}개의 다운로드 링크를 발견했습니다!`);
      return;
    }

    // DOM 스캔에서 링크를 못 찾으면 서버(WebPageResolver)로 자동 폴백 전송
    if (scanSection) scanSection.classList.add("hidden");
    await sendCurrentTab();
  } catch (err) {
    sendCurrentTabBtn.disabled = false;
    sendCurrentTabBtn.innerHTML = originalHtml;
    // 스크립트 주입 불가 페이지도 서버 전송으로 안전 폴백
    await sendCurrentTab();
  }
}

// 브라우저 탭 내에서 실행되는 스캐너 함수
async function extractPageDownloadLinksInPage() {
  const links = [];
  const seenUrls = new Set();
  const currentUrl = window.location.href;

  const HOSTING_PATTERNS = [
    { service: "MEGA", regex: /mega\.(?:nz|co\.nz|io)\/(?:file\/|#?!)/i },
    { service: "TeraBox", regex: /(?:1024terabox|terabox|teraboxapp|freeterabox)\.(?:com|app)/i },
    { service: "GoFile", regex: /gofile\.io\/d\//i },
    { service: "1fichier", regex: /1fichier\.com\/\?/i },
    { service: "Transfer.it", regex: /transfer\.it\/t\//i },
    { service: "WeTransfer", regex: /(?:we\.tl\/t-[a-zA-Z0-9_-]+|wetransfer\.com\/downloads\/[a-zA-Z0-9]+)/i },
    { service: "Proton Drive", regex: /drive\.proton(?:mail)?\.(?:me|com)\/urls\//i },
    { service: "GigaFile", regex: /(?:gigafile\.nu|xgf\.nu)/i },
    { service: "kio.ac", regex: /kio\.ac\/[cf]\//i },
    { service: "Naver MYBOX", regex: /mybox\.naver\.com\/share\//i },
    { service: "Naver Cafe", regex: /(?:downapi\.cafe\.naver\.com|cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|[A-Za-z0-9_-]+\?iframe_url|ArticleRead\.nhn\?|ca-fe\/))/i },
    { service: "Tistory", regex: /(?:tistory\.com\/attachment|kakaocdn\.net\/dna?|daumcdn\.net)/i },
    { service: "Rootz", regex: /rootz\.so\/d\//i },
    { service: "GitHub", regex: /^https?:\/\/(?:(?:www\.)?github\.com\/(?!(?:settings|notifications|explore|trending|topics|marketplace|sponsors|login|signup|join|orgs|organizations|users|search|features|pricing|enterprise|about|security|customer-stories|readme|collections|events|codespaces|copilot|pulls|issues|site|solutions|resources|account|apps|dashboard)(?:\/|$|\?|#))[^\/\s?#]+\/[^\/\s?#]+(?:\/(?:releases|archive|zipball|tarball|raw|blob|tree)(?:\/|$|\?|#)|\/?(?:$|\?|#))|(?:raw|objects|release-assets|gist)\.githubusercontent\.com\/[^\/\s]+\/|codeload\.github\.com\/[^\/\s]+\/)/i },
    { service: "Romsfun", regex: /romsfun\.com\/download\//i },
    { service: "Romspure", regex: /romspure\.cc\/(?:download|roms)\//i },
    { service: "WoWroms", regex: /wowroms\.com\//i },
    { service: "PlanetEmu", regex: /planetemu\.net\/(?:[a-z]{2}\/)?(?:roms?\/[^\/?#]+\/[^\/?#]+|download\/rom)/i },
    { service: "Vimm's Lair", regex: /vimm\.net\/vault\//i },
    { service: "X-Share", regex: /x-share\.net\/[sb]\//i },
    { service: "Google Drive", regex: /(?:drive|docs|drive\.usercontent)\.google\.com\/(?:file\/(?:u\/\d+\/)?d\/|open\?id=|uc\?(?:[^#\s]*&)?id=|drive\/(?:u\/\d+\/)?folders\/|download\?id=)/i },
    { service: "MediaFire", regex: /mediafire\.com\/(?:file|download|view|\?)/i },
    { service: "FileKeeper", regex: /filekeeper\.net\/[a-zA-Z0-9_-]+/i },
    { service: "DataNodes", regex: /datanodes\.to\/[a-zA-Z0-9_-]+/i },
    { service: "Buzzheavier", regex: /(?:buzzheavier\.com|bzzhr\.to)\/[a-zA-Z0-9_-]+/i },
    { service: "AkiraBox", regex: /akirabox\.(?:to|com|net)\/(?:[a-zA-Z0-9_-]+\/file|[a-zA-Z0-9_-]+)/i },
    { service: "VikingFile", regex: /(?:vik[i1]ngf[i1]le\.[a-z]{2,})\/[fd]\//i },
    { service: "MegaUp", regex: /megaup\.net\//i },
    { service: "Pixeldrain", regex: /pixeldrain\.com\/u\//i },
    { service: "TeeTeeTee", regex: /teeteetee-korean\.com\/(?:projects\/[a-zA-Z0-9_\-]+|api\/patch-releases|api\/[a-z0-9_\-]+-xdelta|downloads\/)/i },
    { service: "Hangulteo", regex: /hangulteo\.com\/[a-zA-Z0-9_\-]+/i },
  ];

  const FILE_EXT_REGEX = /\.(zip|rar|7z|tar|gz|iso|bin|cue|apk|exe|msi|dmg|pkg|xdelta|bps|ips|ups|ppf|patch|mp4|mkv|mp3|flac|torrent)(\?.*)?$/i;

  function identifyService(url) {
    if (url.startsWith("magnet:?")) return "BitTorrent";
    for (const p of HOSTING_PATTERNS) {
      if (p.regex.test(url)) return p.service;
    }
    if (FILE_EXT_REGEX.test(url)) return "Direct File";
    return "Direct Link";
  }

  function cleanTitle(str) {
    if (!str) return "";
    return str.replace(/\s+/g, " ").replace(/^[\s▼▶▷►\-_]+/, "").trim();
  }

  function extractCleanAnchorTitle(a) {
    const explicit = a.getAttribute("download") || a.getAttribute("data-ke-file-name") || a.getAttribute("data-filename") || "";
    if (explicit.trim()) return cleanTitle(explicit);
    const nameEl = a.querySelector(".filename .name, span.name, .se-file-name, .file_name, .filename");
    if (nameEl && (nameEl.innerText || "").trim()) {
      return cleanTitle(nameEl.innerText);
    }
    try {
      const clone = a.cloneNode(true);
      clone.querySelectorAll(".size, .file-size, .filesize").forEach((el) => el.remove());
      const rawClean = cleanTitle(clone.textContent || a.getAttribute("title") || "");
      if (rawClean) {
        return rawClean.replace(/(\.[a-zA-Z0-9]{1,8}(?:\.\d{3})?)(?:\s*\d+(?:\.\d+)?\s*[KMGTPE]i?B|\s+\d+(?:\.\d+)?\s*B)$/i, "$1").trim();
      }
    } catch (e) {}
    return cleanTitle(a.innerText || a.getAttribute("title") || "");
  }

  const isNaverCafe = /(?:cafe\.naver\.com|m\.cafe\.naver\.com)/i.test(currentUrl);

  // 1. 현재 열린 페이지 자체가 네이버 카페 게시글인 경우:
  const cafeArticleMatch = currentUrl.match(/cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|ArticleRead\.nhn\?|ca-fe\/)/i);
  if (isNaverCafe && cafeArticleMatch) {
    let articleTitle = document.title ? document.title.replace(/\s*:\s*네이버\s*카페\s*$/i, "").trim() : "";
    let clubId = "";
    let articleId = "";
    let cafeName = "";

    try {
      const urlObj = new URL(currentUrl);
      clubId = urlObj.searchParams.get("clubid") || urlObj.searchParams.get("clubId") || "";
      articleId = urlObj.searchParams.get("articleid") || urlObj.searchParams.get("articleId") || "";

      if (!clubId || !articleId) {
        const mCaFe = currentUrl.match(/\/cafes\/(\d+)\/articles\/(\d+)/i);
        if (mCaFe) {
          clubId = mCaFe[1];
          articleId = mCaFe[2];
        }
      }

      if (!articleId) {
        const mPath = currentUrl.match(/cafe\.naver\.com\/([A-Za-z0-9_-]+)\/(\d+)/i);
        if (mPath) {
          cafeName = mPath[1];
          articleId = mPath[2];
        }
      }
    } catch (e) {}

    // iframe#cafe_main 확인
    try {
      const iframe = document.querySelector('iframe#cafe_main, iframe#mainFrame, iframe[name="cafe_main"]');
      if (iframe) {
        if (iframe.src) {
          const mIframeClub = iframe.src.match(/clubid=(\d+)/i);
          if (mIframeClub && !clubId) clubId = mIframeClub[1];
          const mIframeArt = iframe.src.match(/articleid=(\d+)/i);
          if (mIframeArt && !articleId) articleId = mIframeArt[1];
        }
        if (iframe.contentDocument) {
          const subElem = iframe.contentDocument.querySelector(".title_text, h3.title, .article_header .title");
          if (subElem && subElem.innerText && subElem.innerText.trim()) {
            articleTitle = subElem.innerText.trim();
          }
        }
      }
    } catch (e) {}

    // window.g_sClubId 또는 script 태그 내 clubid 검색
    if (!clubId) {
      try {
        if (typeof window.g_sClubId !== "undefined" && window.g_sClubId) {
          clubId = String(window.g_sClubId);
        }
      } catch (e) {}
    }
    if (!clubId) {
      try {
        const scripts = Array.from(document.querySelectorAll("script"));
        for (const s of scripts) {
          const m = (s.textContent || "").match(/(?:clubid|club_id|g_sClubId)\s*[:=]\s*["']?(\d+)/i);
          if (m) {
            clubId = m[1];
            break;
          }
        }
      } catch (e) {}
    }

    // 여전히 clubId가 없고 cafeName이 있다면 카페 홈에서 clubId 파싱 시도
    if (!clubId && cafeName && cafeName.toLowerCase() !== "articleread.nhn") {
      try {
        const homeResp = await fetch("https://cafe.naver.com/" + cafeName, { credentials: "include" });
        if (homeResp.ok) {
          const homeHtml = await homeResp.text();
          const m = homeHtml.match(/(?:clubid|club_id|g_sClubId)\s*[:=]\s*["']?(\d+)/i);
          if (m) clubId = m[1];
        }
      } catch (e) {}
    }

    // 브라우저 탭 세션 쿠키를 이용해 네이버 카페 API 직접 호출하여 첨부파일 목록 일괄 추출
    if (clubId && articleId) {
      try {
        const apiUrl = `https://apis.naver.com/cafe-web/cafe-articleapi/v2.1/cafes/${clubId}/articles/${articleId}`;
        const resp = await fetch(apiUrl, { credentials: "include" });
        if (resp.ok) {
          const data = await resp.json();
          const res = (data && data.result) || {};
          const art = res.article || {};
          if (art.subject && art.subject.trim()) {
            articleTitle = art.subject.trim();
          }
          const attaches = res.attaches || [];
          for (const att of attaches) {
            if (att.type === "F" && att.url) {
              const fileName = att.fullName || att.name || "attachment.dat";
              const fileUrl = att.url;
              if (!seenUrls.has(fileUrl)) {
                seenUrls.add(fileUrl);
                let sizeStr = "";
                if (typeof att.size === "number" && att.size > 0) {
                  const mb = att.size / (1024 * 1024);
                  sizeStr = mb >= 1 ? ` (${mb.toFixed(1)}MB)` : ` (${Math.round(att.size / 1024)}KB)`;
                }
                links.push({
                  url: fileUrl,
                  title: `${fileName}${sizeStr}`,
                  filename: fileName,
                  service: "Naver Cafe",
                  password: "",
                  subfolder: articleTitle,
                  size: att.size || 0,
                });
              }
            }
          }
        }
      } catch (e) {
        console.warn("Naver Cafe API scan error:", e);
      }
    }

    const cleanArticleUrl = currentUrl.split("?")[0].replace(/\/+$/, "") + (currentUrl.includes("?") ? "?" + currentUrl.split("?")[1] : "");
    if (!seenUrls.has(cleanArticleUrl)) {
      seenUrls.add(cleanArticleUrl);
      links.push({
        url: currentUrl,
        title: `[네이버 카페 첨부파일] ${articleTitle || "게시글 첨부파일 일괄"}`,
        service: "Naver Cafe",
        password: "",
        subfolder: articleTitle,
      });
    }
  }

  // 1-1. 현재 열린 페이지가 티스토리 게시글인 경우:
  const isTistory = /(?:\.tistory\.com)/i.test(currentUrl);
  const tistoryArticleMatch = currentUrl.match(/\.tistory\.com\/(?:(?:m\/)?\d+|entry\/[^\s\/?#]+)/i);
  if (isTistory && tistoryArticleMatch) {
    let articleTitle = "";
    try {
      const ogTitleElem = document.querySelector('meta[property="og:title"]');
      if (ogTitleElem && ogTitleElem.content) {
        articleTitle = ogTitleElem.content.trim();
      } else {
        const tElem = document.querySelector(".title_post, h1.title, .entry-title, h2.title, .article_header .title");
        if (tElem && tElem.innerText.trim()) {
          articleTitle = tElem.innerText.trim();
        } else if (document.title) {
          articleTitle = document.title.replace(/\s*::\s*[^:]+$/i, "").replace(/\s*-\s*[^-]+$/i, "").trim();
        }
      }
    } catch (e) {}

    const cleanArticleUrl = currentUrl.split("?")[0].replace(/\/+$/, "") + (currentUrl.includes("?") ? "?" + currentUrl.split("?")[1] : "");
    if (!seenUrls.has(cleanArticleUrl)) {
      seenUrls.add(cleanArticleUrl);
      links.push({
        url: currentUrl,
        title: `[티스토리 첨부/링크] ${articleTitle || "게시글 다운로드"}`,
        service: "Tistory",
        password: "",
      });
    }
  }

  // 1-2. 현재 열린 페이지가 블로그스팟(Blogspot/Blogger) 게시글인 경우:
  const isBlogspot = /(?:blogspot\.(?:com|kr)|blogger\.com)/i.test(currentUrl);
  const blogspotArticleMatch = currentUrl.match(/blogspot\.(?:com|kr)\/\d{4}\/\d{2}\/[^\s\/?#]+\.html/i);
  if (isBlogspot && blogspotArticleMatch) {
    let articleTitle = "";
    try {
      const ogTitleElem = document.querySelector('meta[property="og:title"]');
      if (ogTitleElem && ogTitleElem.content) {
        articleTitle = ogTitleElem.content.trim();
      } else {
        const tElem = document.querySelector(".post-title, h1.post-title, h3.post-title, .entry-title, h1");
        if (tElem && tElem.innerText.trim()) {
          articleTitle = tElem.innerText.trim();
        } else if (document.title) {
          articleTitle = document.title.replace(/\s*[-|–].*$/i, "").trim();
        }
      }
    } catch (e) {}

    const cleanArticleUrl = currentUrl.split("?")[0].replace(/\/+$/, "") + (currentUrl.includes("?") ? "?" + currentUrl.split("?")[1] : "");
    if (!seenUrls.has(cleanArticleUrl)) {
      seenUrls.add(cleanArticleUrl);
      links.push({
        url: currentUrl,
        title: `[블로그스팟 파일 검출] ${articleTitle || "게시글 파일 다운로드"}`,
        service: "WebPage Post",
        password: "",
        subfolder: articleTitle,
      });
    }
  }

  // 1-2. 현재 열린 페이지 자체가 지원되는 호스팅/클라우드/ROM 다운로드 페이지인 경우 최상단 항목으로 자동 추가
  const ghRepoPageMatch = currentUrl.match(/^https?:\/\/(?:www\.)?github\.com\/([^\/\s?#]+\/[^\/\s?#]+)/i);
  const isGitHubPage = Boolean(ghRepoPageMatch);
  const currentGhRepo = ghRepoPageMatch ? ghRepoPageMatch[1].toLowerCase().replace(/\.git$/i, "") : "";

  function shouldSkipGitHubLink(targetUrl, anchorEl) {
    if (!isGitHubPage) return false;
    if (anchorEl && anchorEl.closest("header, nav, footer, .Header, .AppHeader, .footer, .BorderGrid-cell, .Layout-sidebar")) {
      return true;
    }
    const ghLinkMatch = targetUrl.match(/^https?:\/\/(?:www\.)?github\.com\/([^\/\s?#]+\/[^\/\s?#]+)(?:\/([^\/\s?#]+))?/i);
    if (!ghLinkMatch) return false;
    const linkRepo = ghLinkMatch[1].toLowerCase().replace(/\.git$/i, "");
    if (currentGhRepo && linkRepo !== currentGhRepo) {
      return true;
    }
    const linkSub = (ghLinkMatch[2] || "").toLowerCase();
    if (!linkSub || linkSub === "tree" || linkSub === "blob") {
      return true;
    }
    return false;
  }

  const currentHostingService = identifyService(currentUrl);
  if (
    currentHostingService &&
    currentHostingService !== "Direct Link" &&
    currentHostingService !== "Direct File" &&
    !isNaverCafe &&
    !isTistory
  ) {
    let pageTitle = "";
    try {
      // PlanetEmu / Vimm / ROM 전용 폼 버튼 텍스트 추출 시도
      const romBtn = document.querySelector('form.downloadForm input[type="submit"], form.downloadForm button, form#dl-form button, a#downloadButton, a[aria-label="Download file"]');
      if (romBtn) {
        const btnVal = (romBtn.value || romBtn.innerText || "").trim().replace(/^(?:Download|Télécharger|Telecharger)\s+/i, "");
        if (btnVal) pageTitle = btnVal;
      }
      if (!pageTitle && isGitHubPage && currentGhRepo) {
        const ghName = document.querySelector("#repository-container-header strong a, h1.d-inline");
        if (ghName && ghName.innerText && ghName.innerText.trim()) {
          pageTitle = ghName.innerText.trim();
        } else {
          pageTitle = currentGhRepo;
        }
      }
      if (!pageTitle) {
        const h1 = document.querySelector("h1, h2, .title, #title");
        if (h1 && h1.innerText && h1.innerText.trim()) {
          pageTitle = h1.innerText.trim();
        } else if (document.title) {
          pageTitle = document.title.replace(/\s*[-|–].*$/i, "").trim();
        }
      }
    } catch (e) {}

    const cleanCurrentUrl = currentUrl.split("#")[0];
    if (!seenUrls.has(cleanCurrentUrl)) {
      seenUrls.add(cleanCurrentUrl);
      links.push({
        url: cleanCurrentUrl,
        title: `[${currentHostingService}] ${pageTitle || document.title || "게임/파일 다운로드"}`,
        service: currentHostingService,
        password: "",
      });
    }
  }

  // 검색할 도큐먼트 목록 (최상위 document + iframe)
  const docsToScan = [document];
  try {
    const iframes = Array.from(document.querySelectorAll("iframe"));
    for (const iframe of iframes) {
      if (iframe.contentDocument && iframe.contentDocument.body) {
        docsToScan.push(iframe.contentDocument);
      }
    }
  } catch (e) {}

  for (const doc of docsToScan) {
    // 1. 네이버 카페 전용 첨부파일 요소 정밀 스캔
    const cafeAttachLinks = Array.from(
      doc.querySelectorAll(
        'a[href*="downapi.cafe.naver.com"], a[href*="FileDownload"], a[href*="blogattach.naver.net"], a.link_file, a.btn_file, .attach_box a, .list_file a, li.AttachFileListItem a.file_menu[href], .se-module-file a'
      )
    );
    for (const a of cafeAttachLinks) {
      const href = (a.href || "").trim();
      if (!href || href.startsWith("javascript:") || href.startsWith("#")) continue;
      if (seenUrls.has(href)) continue;
      seenUrls.add(href);

      let title = "";
      const liItem = a.closest("li.AttachFileListItem, .AttachFileListItem");
      if (liItem) {
        const nameEl = liItem.querySelector(".file_name .text, .file_name, .name");
        if (nameEl && nameEl.innerText && nameEl.innerText.trim()) {
          title = nameEl.innerText.trim();
        }
      }
      if (!title) {
        title = extractCleanAnchorTitle(a) || href.split("/").pop().split("?")[0] || href;
      }

      links.push({
        url: href,
        title: title,
        filename: title,
        service: "Naver Cafe",
        password: "",
      });
    }

    // 2. 일반 <a> 태그 스캔
    const anchors = Array.from(doc.querySelectorAll("a[href]"));
    for (const a of anchors) {
      let href = (a.href || "").trim();
      if (!href || href.startsWith("javascript:") || href.startsWith("#")) continue;

      // YouTube 설명/댓글 리다이렉트 링크(youtube.com/redirect?...&q=...) 자동 전개
      if (/^https?:\/\/(?:www\.|m\.)?youtube\.com\/redirect\?/i.test(href)) {
        try {
          const qTarget = new URL(href).searchParams.get("q");
          if (qTarget && /^(?:https?:\/\/|magnet:\?)/i.test(qTarget.trim())) {
            href = qTarget.trim();
          }
        } catch (e) {}
      }

      if (isNaverCafe && /cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|ArticleRead\.nhn\?)/i.test(href)) {
        continue;
      }
      if (shouldSkipGitHubLink(href, a)) {
        continue;
      }

      const isMagnet = href.startsWith("magnet:?");
      const isHosting = HOSTING_PATTERNS.some((p) => p.regex.test(href));
      const isFile = FILE_EXT_REGEX.test(href);

      if (isMagnet || isHosting || isFile) {
        if (!seenUrls.has(href)) {
          seenUrls.add(href);
          let leafName = href.split("/").pop().split("?")[0] || href;
          try {
            leafName = decodeURIComponent(leafName);
          } catch (e) {}
          const title = extractCleanAnchorTitle(a) || leafName || href;

          let password = "";
          const parentText = a.parentElement ? a.parentElement.innerText : "";
          const pwMatch = parentText.match(
            /(?:비번|암호|비밀번호|추출\s*코드|pwd|pw|pass|code)\s*[:=]?\s*([a-zA-Z0-9_!@#$%^&*-]{2,32})/i
          );
          if (pwMatch) {
            password = pwMatch[1].trim();
          }

          links.push({
            url: href,
            title: title,
            service: identifyService(href),
            password: password,
          });
        }
      }
    }

    // 3. 본문 텍스트 내 평문 링크 및 Base64 스캔
    const bodyText = doc.body ? doc.body.innerText : "";

    // 3-1. 평문 링크
    const urlRegex = /(?:https?:\/\/[^\s<>"'`]+|magnet:\?xt=[^\s<>"'`]+)/g;
    let match;
    while ((match = urlRegex.exec(bodyText)) !== null) {
      let rawUrl = match[0].replace(/[.,;:)]+$/, "");
      if (seenUrls.has(rawUrl)) continue;

      if (isNaverCafe && /cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|ArticleRead\.nhn\?)/i.test(rawUrl)) {
        continue;
      }
      if (shouldSkipGitHubLink(rawUrl, null)) {
        continue;
      }

      const isMagnet = rawUrl.startsWith("magnet:?");
      const isHosting = HOSTING_PATTERNS.some((p) => p.regex.test(rawUrl));
      const isFile = FILE_EXT_REGEX.test(rawUrl);

      if (isMagnet || isHosting || isFile) {
        seenUrls.add(rawUrl);

        let password = "";
        const startIdx = Math.max(0, match.index - 50);
        const endIdx = Math.min(bodyText.length, match.index + rawUrl.length + 100);
        const ctxText = bodyText.substring(startIdx, endIdx);
        const pwMatch = ctxText.match(
          /(?:비번|암호|비밀번호|추출\s*코드|pwd|pw|pass|code)\s*[:=]?\s*([a-zA-Z0-9_!@#$%^&*-]{2,32})/i
        );
        if (pwMatch) {
          password = pwMatch[1].trim();
        }

        links.push({
          url: rawUrl,
          title: cleanTitle(rawUrl.split("/").pop().split("?")[0]) || rawUrl,
          service: identifyService(rawUrl),
          password: password,
        });
      }
    }

    // 3-2. 본문 Base64 인코딩 링크 탐지 (단일 문자열 or "URL | 파일명" or "aHR0c...")
    const b64Regex = /(?:[A-Za-z0-9+/_-]{16,}={0,2})/g;
    let b64Match;
    while ((b64Match = b64Regex.exec(bodyText)) !== null) {
      const candidate = b64Match[0];
      try {
        let normalized = candidate.replace(/-/g, "+").replace(/_/g, "/");
        while (normalized.length % 4 !== 0) {
          normalized += "=";
        }
        const decoded = atob(normalized);
        if (
          decoded &&
          (decoded.includes("http://") ||
            decoded.includes("https://") ||
            decoded.includes("magnet:?"))
        ) {
          const innerUrls = decoded.match(/(?:https?:\/\/[^\s<>"'`|]+|magnet:\?xt=[^\s<>"'`|]+)/g);
          if (innerUrls) {
            for (const decUrl of innerUrls) {
              if (seenUrls.has(decUrl)) continue;
              seenUrls.add(decUrl);

              let password = "";
              const startIdx = Math.max(0, b64Match.index - 50);
              const endIdx = Math.min(bodyText.length, b64Match.index + candidate.length + 100);
              const ctxText = bodyText.substring(startIdx, endIdx);
              const pwMatch = ctxText.match(
                /(?:비번|암호|비밀번호|추출\s*코드|pwd|pw|pass|code)\s*[:=]?\s*([a-zA-Z0-9_!@#$%^&*-]{2,32})/i
              );
              if (pwMatch) {
                password = pwMatch[1].trim();
              }

              links.push({
                url: decUrl,
                title: `[Base64] ${cleanTitle(decUrl.split("/").pop().split("?")[0]) || decUrl}`,
                service: identifyService(decUrl),
                password: password,
              });
            }
          }
        }
      } catch (e) {}
    }
  }

  return links;
}

function renderScannedLinks() {
  if (!scanListContainer) return;
  scanListContainer.innerHTML = "";

  if (scanCountBadge) {
    scanCountBadge.textContent = `${scannedLinks.length}개 발견`;
  }
  if (scanSelectAll) {
    scanSelectAll.checked = true;
  }

  scannedLinks.forEach((item, idx) => {
    const row = document.createElement("div");
    row.className = "scan-item";

    const tagClass = getServiceTagClass(item.service);

    row.innerHTML = `
      <input type="checkbox" id="scanItem_${idx}" data-idx="${idx}" checked>
      <div class="scan-item-content">
        <div class="scan-item-header">
          <span class="scan-item-service ${tagClass}">${escapeHtml(item.service)}</span>
          <span class="scan-item-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span>
        </div>
        <div class="scan-item-url" title="${escapeHtml(item.url)}">${escapeHtml(item.url)}</div>
        <div class="scan-item-pwd-box">
          <span class="scan-item-pwd-tag">암호:</span>
          <input type="text" class="scan-item-pwd-input" id="scanPwd_${idx}" value="${escapeHtml(item.password || "")}" placeholder="없음">
        </div>
      </div>
    `;

    const checkbox = row.querySelector("input[type='checkbox']");
    if (checkbox) {
      checkbox.addEventListener("change", updateSelectedScanCount);
    }

    scanListContainer.appendChild(row);
  });

  updateSelectedScanCount();
}

function updateSelectedScanCount() {
  if (!scanListContainer || !selectedScanCount) return;
  const checkboxes = scanListContainer.querySelectorAll("input[type='checkbox']:checked");
  const count = checkboxes.length;
  selectedScanCount.textContent = count;
  if (sendScannedBtn) {
    sendScannedBtn.disabled = count === 0;
  }
}

async function sendSelectedScannedLinks() {
  if (!scanListContainer) return;
  const checkedBoxes = Array.from(scanListContainer.querySelectorAll("input[type='checkbox']:checked"));
  if (checkedBoxes.length === 0) {
    showPopupToast("선택된 다운로드 링크가 없습니다.", true);
    return;
  }

  const subfolder = (scanSubfolderInput ? scanSubfolderInput.value : "").trim();
  sendScannedBtn.disabled = true;
  const originalHtml = sendScannedBtn.innerHTML;
  sendScannedBtn.innerHTML = `<span>전송 중 (${checkedBoxes.length}개)...</span>`;

  let successCount = 0;
  let failCount = 0;
  let lastError = null;

  let referer = "";
  let sourceTitle = "";
  let activeTabId = null;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab && tab.url && /^https?:\/\//i.test(tab.url)) {
      referer = tab.url;
      sourceTitle = tab.title || "";
      activeTabId = tab.id || null;
    }
  } catch (e) {}

  let sentWatcherIdx = 0;
  for (const cb of checkedBoxes) {
    const idx = parseInt(cb.getAttribute("data-idx"), 10);
    const item = scannedLinks[idx];
    if (!item) continue;

    const pwdInput = document.getElementById(`scanPwd_${idx}`);
    const password = pwdInput ? pwdInput.value.trim() : (item.password || "");

    try {
      let itemPageHtml = "";
      if (item._fromWatcherBoard && activeTabId && chrome.scripting && chrome.scripting.executeScript) {
        if (sentWatcherIdx > 0) {
          await new Promise((r) => setTimeout(r, 500));
        }
        sentWatcherIdx++;
        try {
          const fetchRes = await chrome.scripting.executeScript({
            target: { tabId: activeTabId },
            args: [item.url],
            func: async (targetPostUrl) => {
              try {
                const r = await fetch(targetPostUrl, { credentials: "include" });
                if (!r.ok) return "";
                const raw = await r.text();
                return raw.slice(0, 500000);
              } catch (e) {
                return "";
              }
            },
          });
          if (fetchRes && fetchRes[0] && typeof fetchRes[0].result === "string") {
            itemPageHtml = fetchRes[0].result;
          }
        } catch (e) {}
      }

      const itemSubfolder = subfolder || item.subfolder || "";
      if (item._fromWatcherBoard && item._watcherPluginId && itemPageHtml) {
        const procResp = await fetchWithTimeout(
          `${serverUrl}/api/watcher-plugins/process-post`,
          {
            method: "POST",
            headers: getAuthHeaders({ "Content-Type": "application/json" }),
            body: JSON.stringify({
              plugin_id: item._watcherPluginId,
              url: item.url,
              id: item._watcherPostId || "",
              title: item.title || item.url,
              category: item._watcherCategory || "",
              post_time: item._watcherPostTime || "",
              page_html: itemPageHtml,
            }),
          },
          15000
        );
        const procData = await procResp.json().catch(() => ({}));
        if (!procResp.ok || !procData.success) {
          throw new Error(procData.error || `HTTP ${procResp.status}`);
        }
        successCount++;
      } else {
        await sendUrl(
          item.url,
          itemSubfolder,
          password,
          "",
          referer,
          item._fromWatcherBoard ? (item.title || sourceTitle) : (sourceTitle || item.title),
          item._fromWatcherBoard ? item.url : referer,
          item.filename || "",
          "",
          itemPageHtml
        );
        successCount++;
      }
    } catch (e) {
      failCount++;
      lastError = e;
      console.warn("스캔 항목 전송 실패:", item.url, e);
    }
  }

  sendScannedBtn.disabled = false;
  sendScannedBtn.innerHTML = originalHtml;

  if (successCount > 0) {
    clearSubfolderInputsAndContext();
    showPopupToast(`✅ ${successCount}개 항목이 서버로 전송되었습니다!${failCount > 0 ? ` (${failCount}개 실패)` : ""}`);
    if (scanSection) scanSection.classList.add("hidden");
    switchToActiveTab();
    await fetchJobs();
  } else {
    showPopupToast(
      `전송 실패: ${(lastError && lastError.message) || "서버 연결 상태를 확인해 주세요."}`,
      true
    );
    maybePromptSettingsOnSendError(lastError);
  }
}

/**
 * 버전 문자열 비교 (SemVer 지원, v접두어 무시)
 * @param {string} currentVer 예: "0.1.34"
 * @param {string} latestVer 예: "v0.1.35" 또는 "0.1.35"
 * @returns {boolean} 최신 버전이 현재 버전보다 높으면 true
 */
function isNewerVersion(currentVer, latestVer) {
  if (!latestVer) return false;
  const cleanCurrent = (currentVer || "").replace(/^v/i, "").trim();
  const cleanLatest = (latestVer || "").replace(/^v/i, "").trim();
  if (!cleanLatest) return false;
  if (cleanCurrent === cleanLatest) return false;

  const currentParts = cleanCurrent.split(".").map((p) => parseInt(p, 10) || 0);
  const latestParts = cleanLatest.split(".").map((p) => parseInt(p, 10) || 0);
  const maxLen = Math.max(currentParts.length, latestParts.length);

  for (let i = 0; i < maxLen; i++) {
    const c = currentParts[i] || 0;
    const l = latestParts[i] || 0;
    if (l > c) return true;
    if (l < c) return false;
  }
  return false;
}

/**
 * GitHub 릴리즈 최신 버전 확인 및 배너 표시
 */
async function checkForExtensionUpdate(force = false) {
  try {
    const manifest = chrome.runtime.getManifest();
    const currentVersion = manifest.version || "0.0.0";

    const storage = await chrome.storage.local.get(["lastUpdateCheckTime", "cachedReleaseInfo"]);
    const now = Date.now();

    let release = null;
    if (!force && storage.lastUpdateCheckTime && (now - storage.lastUpdateCheckTime < UPDATE_CHECK_CACHE_MS) && storage.cachedReleaseInfo) {
      release = storage.cachedReleaseInfo;
    } else {
      const resp = await fetch("https://api.github.com/repos/x220volt/RmtDownloader/releases/latest", {
        headers: { "Accept": "application/vnd.github.v3+json" }
      });
      if (resp.ok) {
        release = await resp.json();
        await chrome.storage.local.set({
          lastUpdateCheckTime: now,
          cachedReleaseInfo: release
        });
      }
    }

    if (release && release.tag_name) {
      if (isNewerVersion(currentVersion, release.tag_name)) {
        latestReleaseData = release;
        const verStr = release.tag_name.replace(/^v/i, "");
        if (updateVersionText) {
          updateVersionText.textContent = `v${verStr} 출시 (현재: v${currentVersion})`;
        }
        if (updateNotesLink) {
          updateNotesLink.href = release.html_url || "https://github.com/x220volt/RmtDownloader/releases";
        }
        if (updateBanner) {
          updateBanner.classList.remove("hidden");
        }
        return;
      }
    }

    // 최신 버전이 아니거나 확인 불가 시 배너 숨김
    if (updateBanner) {
      updateBanner.classList.add("hidden");
    }
  } catch (err) {
    console.debug("확장 업데이트 확인 중 경미한 오류 (무시 가능):", err);
  }
}

function getLatestExtensionZipUrl() {
  if (latestReleaseData && Array.isArray(latestReleaseData.assets)) {
    const zipAsset = latestReleaseData.assets.find(
      (a) => a && a.name === "RemoteDownloader-Extension.zip" && a.browser_download_url
    );
    if (zipAsset) {
      return zipAsset.browser_download_url;
    }
  }
  return "https://github.com/x220volt/RmtDownloader/releases/latest/download/RemoteDownloader-Extension.zip";
}

function withTimeout(promise, ms, fallbackValue = null, rejectOnTimeout = false) {
  let timer = null;
  const timeoutPromise = new Promise((resolve, reject) => {
    timer = setTimeout(() => {
      if (rejectOnTimeout) {
        reject(new Error(`작업 시간 초과 (${Math.round(ms / 1000)}초)`));
      } else {
        resolve(fallbackValue);
      }
    }, ms);
  });
  return Promise.race([promise, timeoutPromise]).finally(() => {
    if (timer) clearTimeout(timer);
  });
}

function openUpdaterDb() {
  return withTimeout(
    new Promise((resolve, reject) => {
      try {
        const req = indexedDB.open("rd_ext_updater_db", 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains("handles")) {
            db.createObjectStore("handles");
          }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error || new Error("IndexedDB 열기 실패"));
        req.onblocked = () => reject(new Error("IndexedDB 잠금 상태"));
      } catch (e) {
        reject(e);
      }
    }),
    2000,
    null,
    true
  );
}

async function getSavedExtDirHandle() {
  try {
    const db = await openUpdaterDb();
    return await withTimeout(
      new Promise((resolve) => {
        let settled = false;
        const done = (val) => {
          if (settled) return;
          settled = true;
          try {
            db.close();
          } catch (e) {}
          resolve(val);
        };
        try {
          const tx = db.transaction("handles", "readonly");
          const req = tx.objectStore("handles").get("extDirHandle");
          req.onsuccess = () => done(req.result || null);
          req.onerror = () => done(null);
          tx.onabort = () => done(null);
          tx.onerror = () => done(null);
        } catch (e) {
          done(null);
        }
      }),
      2000,
      null
    );
  } catch (e) {
    return null;
  }
}

async function saveExtDirHandle(handle) {
  try {
    const db = await openUpdaterDb();
    await withTimeout(
      new Promise((resolve, reject) => {
        let settled = false;
        const finish = (err) => {
          if (settled) return;
          settled = true;
          try {
            db.close();
          } catch (e) {}
          if (err) reject(err);
          else resolve();
        };
        try {
          const tx = db.transaction("handles", "readwrite");
          tx.objectStore("handles").put(handle, "extDirHandle");
          tx.oncomplete = () => finish(null);
          tx.onerror = () => finish(tx.error || new Error("핸들 저장 실패"));
          tx.onabort = () => finish(tx.error || new Error("핸들 저장 중단"));
        } catch (e) {
          finish(e);
        }
      }),
      2500,
      null
    );
  } catch (e) {
    console.warn("확장 폴더 핸들 저장 실패:", e);
  }
}

async function clearSavedExtDirHandle() {
  try {
    const db = await openUpdaterDb();
    await withTimeout(
      new Promise((resolve) => {
        let settled = false;
        const done = () => {
          if (settled) return;
          settled = true;
          try {
            db.close();
          } catch (e) {}
          resolve();
        };
        try {
          const tx = db.transaction("handles", "readwrite");
          tx.objectStore("handles").delete("extDirHandle");
          tx.oncomplete = done;
          tx.onerror = done;
          tx.onabort = done;
        } catch (e) {
          done();
        }
      }),
      2000,
      null
    );
  } catch (e) {}
}

function validateExtRelPath(rawPath) {
  const normalized = String(rawPath || "").replace(/\\/g, "/");
  if (!normalized || normalized.startsWith("/") || normalized.includes(":")) {
    throw new Error(`허용되지 않는 압축 경로입니다: ${rawPath}`);
  }
  const parts = normalized.split("/").filter(Boolean);
  if (parts.length === 0 || parts.some((p) => p === "." || p === "..")) {
    throw new Error(`잘못된 압축 경로입니다: ${rawPath}`);
  }
  const filename = parts[parts.length - 1];
  const dotIdx = filename.lastIndexOf(".");
  const ext = dotIdx >= 0 ? filename.slice(dotIdx).toLowerCase() : "";
  if (!EXT_ALLOWED_EXTENSIONS.has(ext)) {
    throw new Error(`허용되지 않는 확장자입니다: ${filename}`);
  }
  return parts.join("/");
}

async function extractZipArrayBuffer(arrayBuffer) {
  const bytes = new Uint8Array(arrayBuffer);
  const view = new DataView(arrayBuffer);
  const minPos = Math.max(0, bytes.length - 65557);

  let eocdOffset = -1;
  for (let i = bytes.length - 22; i >= minPos; i--) {
    if (view.getUint32(i, true) === 0x06054b50) {
      const commentLen = view.getUint16(i + 20, true);
      if (i + 22 + commentLen === bytes.length) {
        eocdOffset = i;
        break;
      }
    }
  }
  if (eocdOffset < 0) {
    throw new Error("유효한 ZIP 아카이브(EOCD)를 찾을 수 없습니다.");
  }

  const totalEntries = view.getUint16(eocdOffset + 10, true);
  let ptr = view.getUint32(eocdOffset + 16, true);
  const decoder = new TextDecoder("utf-8");
  const filesMap = {};

  for (let idx = 0; idx < totalEntries; idx++) {
    if (ptr + 46 > bytes.length || view.getUint32(ptr, true) !== 0x02014b50) {
      throw new Error("ZIP 중앙 디렉터리 헤더가 손상되었습니다.");
    }
    const compressionMethod = view.getUint16(ptr + 10, true);
    const compressedSize = view.getUint32(ptr + 20, true);
    const fileNameLen = view.getUint16(ptr + 28, true);
    const extraLen = view.getUint16(ptr + 30, true);
    const commentLen = view.getUint16(ptr + 32, true);
    const localHeaderOffset = view.getUint32(ptr + 42, true);

    const rawName = decoder.decode(bytes.subarray(ptr + 46, ptr + 46 + fileNameLen));
    ptr += 46 + fileNameLen + extraLen + commentLen;

    const cleanRaw = rawName.replace(/\\/g, "/");
    if (cleanRaw.endsWith("/")) {
      continue;
    }

    const safeRelPath = validateExtRelPath(cleanRaw);
    if (
      localHeaderOffset + 30 > bytes.length ||
      view.getUint32(localHeaderOffset, true) !== 0x04034b50
    ) {
      throw new Error("ZIP 로컬 파일 헤더가 손상되었습니다.");
    }
    const lfNameLen = view.getUint16(localHeaderOffset + 26, true);
    const lfExtraLen = view.getUint16(localHeaderOffset + 28, true);
    const dataStart = localHeaderOffset + 30 + lfNameLen + lfExtraLen;
    if (dataStart + compressedSize > bytes.length) {
      throw new Error(`ZIP 엔트리 크기가 올바르지 않습니다: ${safeRelPath}`);
    }
    const compData = bytes.subarray(dataStart, dataStart + compressedSize);

    if (compressionMethod === 0) {
      filesMap[safeRelPath] = new Uint8Array(compData);
    } else if (compressionMethod === 8) {
      const ds = new DecompressionStream("deflate-raw");
      const decompressedStream = new Blob([compData]).stream().pipeThrough(ds);
      const decompressedBuf = await new Response(decompressedStream).arrayBuffer();
      filesMap[safeRelPath] = new Uint8Array(decompressedBuf);
    } else {
      throw new Error(`지원하지 않는 ZIP 압축 방식(${compressionMethod})입니다.`);
    }
  }

  if (Object.keys(filesMap).length === 0) {
    throw new Error("확장 프로그램 ZIP 패키지가 비어 있습니다.");
  }
  return filesMap;
}

function setRemoteUpdateStatus(message, type = "info") {
  if (!remoteUpdateStatus) return;
  if (!message) {
    remoteUpdateStatus.textContent = "";
    remoteUpdateStatus.className = "remote-update-status hidden";
    return;
  }
  remoteUpdateStatus.textContent = message;
  remoteUpdateStatus.className = `remote-update-status${
    type === "error" ? " is-error" : type === "success" ? " is-success" : ""
  }`;
}

async function fetchArrayBufferWithTimeout(url, options = {}, timeoutMs = 20000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, Object.assign({}, options, { signal: controller.signal }));
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    return await res.arrayBuffer();
  } catch (err) {
    if (err && err.name === "AbortError") {
      throw new Error(`다운로드 시간 초과 (${Math.round(timeoutMs / 1000)}초)`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function fetchLatestExtensionFilesMapFromGitHub(onStatus = null) {
  const candidates = [];
  const primaryUrl = getLatestExtensionZipUrl();
  if (primaryUrl) {
    candidates.push({ url: primaryUrl, label: "GitHub 릴리즈", options: { cache: "no-store", credentials: "omit", redirect: "follow" } });
  }
  const fallbackLatestUrl =
    "https://github.com/x220volt/RmtDownloader/releases/latest/download/RemoteDownloader-Extension.zip";
  if (!candidates.some((c) => c.url === fallbackLatestUrl)) {
    candidates.push({ url: fallbackLatestUrl, label: "GitHub 최신 링크", options: { cache: "no-store", credentials: "omit", redirect: "follow" } });
  }

  const serverUrl = normalizeServerUrl(serverUrlInput && serverUrlInput.value);
  if (serverUrl) {
    candidates.push({
      url: `${serverUrl}/api/extension/download`,
      label: "원격 서버 폴백",
      options: { cache: "no-store", credentials: "omit", headers: getAuthHeaders(false) },
    });
  }

  let lastErr = null;
  for (let i = 0; i < candidates.length; i++) {
    const cand = candidates[i];
    try {
      if (typeof onStatus === "function") {
        onStatus(
          i === 0
            ? "1/4 GitHub에서 최신 확장 프로그램 ZIP을 다운로드하는 중..."
            : `1/4 ${cand.label}에서 최신 ZIP 다운로드를 재시도하는 중...`
        );
      }
      const arrayBuffer = await fetchArrayBufferWithTimeout(cand.url, cand.options, 20000);
      if (typeof onStatus === "function") {
        onStatus("2/4 다운로드한 ZIP 압축을 해제하는 중...");
      }
      const filesMap = await extractZipArrayBuffer(arrayBuffer);
      if (!filesMap["manifest.json"]) {
        lastErr = new Error("다운로드된 ZIP에 manifest.json이 없습니다.");
        continue;
      }
      let zipVersion = "";
      try {
        const parsed = JSON.parse(new TextDecoder("utf-8").decode(filesMap["manifest.json"]));
        zipVersion = String(parsed.version || "").trim();
      } catch (e) {}
      return { filesMap, zipVersion };
    } catch (e) {
      lastErr = e;
      console.warn(`확장 ZIP 다운로드 시도 실패 (${cand.label}):`, cand.url, e);
    }
  }

  throw new Error(
    `최신 확장 프로그램 ZIP을 다운로드하지 못했습니다: ${
      lastErr && lastErr.message ? lastErr.message : "네트워크 오류"
    }`
  );
}

async function isRemoteDownloaderDirHandle(dirHandle) {
  try {
    const manifestHandle = await dirHandle.getFileHandle("manifest.json");
    const file = await manifestHandle.getFile();
    const text = await file.text();
    const data = JSON.parse(text);
    const name = String(data.name || "").toLowerCase();
    return name.includes("원격 다운로더") || name.includes("remote downloader");
  } catch (e) {
    return false;
  }
}

async function resolveExtensionTargetHandle(rootDirHandle) {
  if (await isRemoteDownloaderDirHandle(rootDirHandle)) {
    return rootDirHandle;
  }

  for (const subName of ["RemoteDownloader-Extension", "extension"]) {
    try {
      const subHandle = await rootDirHandle.getDirectoryHandle(subName);
      if (await isRemoteDownloaderDirHandle(subHandle)) {
        return subHandle;
      }
    } catch (e) {}
  }

  throw new Error(
    "선택한 폴더에서 '원격 다운로더' manifest.json을 찾을 수 없습니다. 크롬에 로드된 RemoteDownloader-Extension 폴더를 선택해 주세요."
  );
}

async function readManifestVersionFromHandle(dirHandle) {
  try {
    const manifestHandle = await dirHandle.getFileHandle("manifest.json");
    const file = await manifestHandle.getFile();
    const data = JSON.parse(await file.text());
    return String(data.version || "").trim();
  } catch (e) {
    return "";
  }
}

async function writeFilesToDirectoryHandle(rootDirHandle, filesMap, onProgress = null) {
  const targetHandle = await resolveExtensionTargetHandle(rootDirHandle);
  const entries = Object.entries(filesMap);

  for (let idx = 0; idx < entries.length; idx++) {
    const [relPath, contentBytes] = entries[idx];
    if (typeof onProgress === "function") {
      onProgress(idx + 1, entries.length, relPath);
    }
    try {
      const parts = relPath.split("/").filter(Boolean);
      let dir = targetHandle;
      for (let i = 0; i < parts.length - 1; i++) {
        dir = await dir.getDirectoryHandle(parts[i], { create: true });
      }
      const fileName = parts[parts.length - 1];
      let fileHandle = null;
      try {
        // 기존 파일은 create: false로 먼저 열어 일부 브라우저의 신규 생성 확장자 제한을 회피
        fileHandle = await dir.getFileHandle(fileName, { create: false });
      } catch (openErr) {
        if (openErr && openErr.name === "NotFoundError") {
          fileHandle = await dir.getFileHandle(fileName, { create: true });
        } else {
          throw openErr;
        }
      }
      const writable = await withTimeout(fileHandle.createWritable(), 15000, null, true);
      await withTimeout(writable.write(contentBytes), 15000, null, true);
      await withTimeout(writable.close(), 15000, null, true);
    } catch (fileErr) {
      const errName = fileErr && fileErr.name ? fileErr.name : "Error";
      const errMsg = fileErr && fileErr.message ? fileErr.message : String(fileErr);
      throw new Error(`파일 쓰기 실패 (${relPath} - ${errName}): ${errMsg}`);
    }
  }

  return targetHandle;
}

function finalizeExtensionReload(versionLabel) {
  const msg = `✅ 최신 버전(${versionLabel || "최신"}) 파일 덮어쓰기 완료! 확장 프로그램을 재로드합니다...`;
  setRemoteUpdateStatus(msg, "success");
  showPopupToast(msg);
  try {
    chrome.storage.local.remove(["lastUpdateCheckTime", "cachedReleaseInfo"]).catch(() => {});
  } catch (e) {}
  setTimeout(() => {
    try {
      chrome.runtime.reload();
    } catch (e) {
      window.location.reload();
    }
  }, 1100);
}

function updateRemoteModalText() {
  if (!remoteUpdateDesc) return;
  const currentVersion = (chrome.runtime.getManifest().version || "0.0.0").trim();
  const targetTag =
    (latestReleaseData && latestReleaseData.tag_name) || "최신 버전";
  remoteUpdateDesc.textContent = cachedExtDirHandle
    ? `GitHub에서 ${targetTag} (현재 v${currentVersion})을 직접 내려받아 '${cachedExtDirHandle.name}' 폴더에 덮어씁니다.`
    : `GitHub에서 ${targetTag} (현재 v${currentVersion})을 직접 내려받습니다. 현재 PC에 크롬으로 로드된 RemoteDownloader-Extension 폴더를 선택해 주세요.`;
}

function refreshRemoteModalButtons() {
  if (selectExtFolderUpdateBtn) {
    selectExtFolderUpdateBtn.disabled = false;
    selectExtFolderUpdateBtn.textContent = cachedExtDirHandle
      ? `⚡ 저장된 폴더(${cachedExtDirHandle.name})로 GitHub 업데이트`
      : "📁 확장 폴더 선택 후 GitHub 업데이트";
  }
  if (reselectExtFolderBtn) {
    reselectExtFolderBtn.disabled = false;
    reselectExtFolderBtn.classList.toggle("hidden", !cachedExtDirHandle);
  }
  updateRemoteModalText();
}

async function openRemoteUpdateModal(autoRunIfGranted = false) {
  if (!remoteUpdateModal) return;
  cachedExtDirHandle = await getSavedExtDirHandle();
  refreshRemoteModalButtons();
  setRemoteUpdateStatus("");
  remoteUpdateModal.classList.add("show");

  // 전용 탭 진입 시 저장된 폴더의 쓰기 권한이 이미 유지되어 있으면 화면에 진행 상태를 표시하며 자동 실행
  if (autoRunIfGranted && cachedExtDirHandle && !isClientFolderUpdating) {
    try {
      const perm = await withTimeout(
        cachedExtDirHandle.queryPermission({ mode: "readwrite" }),
        1500,
        "prompt"
      );
      if (perm === "granted") {
        isClientFolderUpdating = true;
        if (selectExtFolderUpdateBtn) {
          selectExtFolderUpdateBtn.disabled = true;
          selectExtFolderUpdateBtn.textContent = "⏳ GitHub에서 다운로드 및 덮어쓰기 중...";
        }
        if (reselectExtFolderBtn) {
          reselectExtFolderBtn.disabled = true;
        }
        try {
          await performClientFolderUpdate(cachedExtDirHandle, true);
          return;
        } catch (autoErr) {
          isClientFolderUpdating = false;
          const errMsg = autoErr && autoErr.message ? autoErr.message : "자동 업데이트 실패";
          setRemoteUpdateStatus(`❌ ${errMsg}`, "error");
          refreshRemoteModalButtons();
        }
      }
    } catch (e) {
      console.warn("저장된 폴더 권한 자동 확인 실패:", e);
    }
  }
}

async function performClientFolderUpdate(dirHandle, isInteractive = true) {
  const { filesMap, zipVersion } = await fetchLatestExtensionFilesMapFromGitHub((msg) => {
    setRemoteUpdateStatus(msg, "info");
  });

  const resolvedHandle = await writeFilesToDirectoryHandle(
    dirHandle,
    filesMap,
    (done, total, relPath) => {
      setRemoteUpdateStatus(
        `3/4 선택한 폴더에 파일 덮어쓰는 중 (${done}/${total}): ${relPath}`,
        "info"
      );
    }
  );
  cachedExtDirHandle = resolvedHandle;
  await saveExtDirHandle(resolvedHandle);

  setRemoteUpdateStatus("4/4 기록된 manifest.json 버전을 검증하는 중...", "info");
  // 크롬 메모리 캐시(chrome.runtime.getURL)가 아닌 실제 디스크 핸들에서 기록된 manifest.json을 직접 검증
  const writtenVer = await readManifestVersionFromHandle(resolvedHandle);
  if (!writtenVer || (zipVersion && writtenVer !== zipVersion)) {
    if (isInteractive) {
      throw new Error(
        `파일 쓰기 검증에 실패했습니다 (기대: v${zipVersion}, 실제: v${writtenVer || "없음"}).`
      );
    }
    return false;
  }

  const label = `v${writtenVer}`;
  finalizeExtensionReload(label);
  return true;
}

async function handleSelectFolderUpdateClick(forcePicker = false) {
  if (!window.showDirectoryPicker) {
    const msg =
      "현재 브라우저에서 폴더 직접 쓰기를 지원하지 않습니다. 아래 'GitHub 최신 ZIP 수동 다운로드'를 이용해 주세요.";
    setRemoteUpdateStatus(msg, "error");
    showPopupToast(msg, true);
    return;
  }

  // 중요: Chrome User Activation(클릭 제스처)을 유지하기 위해 첫 번째 await 이전에 권한/폴더 피커를 즉시 호출
  let dirHandle = null;
  let pickerPromise = null;
  const useSaved = !forcePicker && Boolean(cachedExtDirHandle);

  try {
    if (useSaved) {
      pickerPromise = cachedExtDirHandle.requestPermission({ mode: "readwrite" });
    } else {
      try {
        pickerPromise = window.showDirectoryPicker({
          id: "rd_ext_dir",
          mode: "readwrite",
        });
      } catch (optErr) {
        pickerPromise = window.showDirectoryPicker({ mode: "readwrite" });
      }
    }
  } catch (syncErr) {
    const msg = `폴더 선택 창을 열지 못했습니다 (${syncErr && syncErr.name ? syncErr.name : "Error"}): ${
      syncErr && syncErr.message ? syncErr.message : syncErr
    }`;
    setRemoteUpdateStatus(msg, "error");
    showPopupToast(msg, true);
    return;
  }

  isClientFolderUpdating = true;
  if (selectExtFolderUpdateBtn) {
    selectExtFolderUpdateBtn.disabled = true;
    selectExtFolderUpdateBtn.textContent = "⏳ 폴더 권한 확인 중...";
  }
  if (reselectExtFolderBtn) {
    reselectExtFolderBtn.disabled = true;
  }

  // 1단계: 폴더 선택 / 쓰기 권한 획득 (취소 AbortError는 이 단계에서만 취소로 처리)
  try {
    if (useSaved) {
      const perm = await pickerPromise;
      if (perm !== "granted") {
        throw new Error(
          "폴더 쓰기 권한이 허용되지 않았습니다. 권한을 허용하거나 '🔄 다른 확장 폴더 다시 선택'을 눌러 주세요."
        );
      }
      dirHandle = cachedExtDirHandle;
    } else {
      dirHandle = await pickerPromise;
    }
  } catch (pickerErr) {
    isClientFolderUpdating = false;
    if (pickerErr && pickerErr.name === "AbortError") {
      setRemoteUpdateStatus("폴더 선택이 취소되었습니다.", "info");
      showPopupToast("폴더 선택이 취소되었습니다.");
    } else {
      console.error("폴더 선택/권한 오류:", pickerErr);
      const errName = pickerErr && pickerErr.name ? pickerErr.name : "Error";
      const errMsg = pickerErr && pickerErr.message ? pickerErr.message : "폴더 권한 획득 실패";
      if (useSaved && ["NotFoundError", "InvalidStateError", "TypeError"].includes(errName)) {
        cachedExtDirHandle = null;
        await clearSavedExtDirHandle();
      }
      setRemoteUpdateStatus(`❌ 폴더 접근 실패 (${errName}): ${errMsg}`, "error");
      showPopupToast(errMsg, true);
    }
    refreshRemoteModalButtons();
    return;
  }

  // 2단계: GitHub ZIP 다운로드, 압축 해제, 파일 덮어쓰기 및 검증
  if (selectExtFolderUpdateBtn) {
    selectExtFolderUpdateBtn.textContent = "⏳ GitHub에서 다운로드 및 덮어쓰기 중...";
  }

  try {
    await performClientFolderUpdate(dirHandle, true);
  } catch (err) {
    isClientFolderUpdating = false;
    console.error("GitHub 직접 폴더 업데이트 오류:", err);
    const errMsg = err && err.message ? err.message : "폴더 업데이트 실패";
    if (errMsg.includes("manifest.json")) {
      cachedExtDirHandle = null;
      await clearSavedExtDirHandle();
    }
    setRemoteUpdateStatus(`❌ ${errMsg}`, "error");
    showPopupToast(errMsg, true);
    refreshRemoteModalButtons();
  }
}

function openStandaloneUpdateTab() {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (opened) => {
      if (settled) return;
      settled = true;
      resolve(opened);
    };
    const timer = setTimeout(() => finish(false), 1500);
    try {
      const targetUrl = chrome.runtime.getURL("popup.html?standaloneUpdate=1");
      chrome.tabs.create({ url: targetUrl, active: true }, (tab) => {
        clearTimeout(timer);
        if (chrome.runtime.lastError || !tab) {
          finish(false);
          return;
        }
        finish(true);
      });
    } catch (e) {
      clearTimeout(timer);
      finish(false);
    }
  });
}

/**
 * 확장 프로그램 원클릭 업데이트
 * - 로컬 서버(localhost/127.0.0.1) 연결 시: 서버 API(/api/extension/update)로 즉시 무인 갱신 시도
 * - 원격 PC 또는 서버 미연결 시: 팝업 블로킹 없이 즉시 전용 업데이트 탭을 열어 GitHub 직접 셀프 업데이트 진행
 */
async function applyExtensionUpdate() {
  if (!applyUpdateBtn) return;

  const params = new URLSearchParams(window.location.search);
  const isStandaloneUpdate = params.get("standaloneUpdate") === "1";

  // 이미 전용 업데이트 탭이라면 모달만 즉시 표시
  if (isStandaloneUpdate) {
    await openRemoteUpdateModal(true);
    return;
  }

  const serverUrl = normalizeServerUrl(serverUrlInput && serverUrlInput.value);
  const originalHtml = applyUpdateBtn.innerHTML;

  // 1. 원격 PC(비-localhost)는 팝업 내에서 IndexedDB/네트워크 대기로 멈추지 않도록 즉시 전용 업데이트 탭으로 전환
  if (!isLocalServerUrl(serverUrl)) {
    applyUpdateBtn.disabled = true;
    applyUpdateBtn.innerHTML = "<span>⏳ 업데이트 창 여는 중...</span>";
    try {
      const opened = await openStandaloneUpdateTab();
      if (opened) {
        window.close();
        return;
      }
      await openRemoteUpdateModal(true);
    } finally {
      applyUpdateBtn.disabled = false;
      applyUpdateBtn.innerHTML = originalHtml;
    }
    return;
  }

  // 2. 로컬 PC(localhost/127.0.0.1)는 서버 API로 폴더 선택 없이 즉시 갱신 시도 후 실패 시 전용 업데이트 탭으로 폴백
  applyUpdateBtn.disabled = true;
  applyUpdateBtn.innerHTML = "<span>⏳ 업데이트 중...</span>";

  try {
    try {
      const res = await fetchWithTimeout(
        `${serverUrl}/api/extension/update`,
        {
          method: "POST",
          credentials: "omit",
          headers: getAuthHeaders(true),
          body: JSON.stringify({
            tag: latestReleaseData && latestReleaseData.tag_name ? latestReleaseData.tag_name : "",
            extension_id: chrome.runtime.id || "",
          }),
        },
        15000
      );
      if (res.ok) {
        const data = await res.json().catch(() => null);
        if (data && data.status === "ok" && data.is_local_client) {
          finalizeExtensionReload(data.version || (latestReleaseData && latestReleaseData.tag_name) || "최신");
          return;
        }
      }
    } catch (localErr) {
      console.warn("로컬 서버 확장 업데이트 실패, GitHub 직접 업데이트 탭으로 전환:", localErr);
    }

    const opened = await openStandaloneUpdateTab();
    if (opened) {
      window.close();
      return;
    }
    await openRemoteUpdateModal(true);
  } catch (err) {
    console.error("확장 업데이트 처리 오류:", err);
    showPopupToast(`업데이트 오류: ${err && err.message ? err.message : "알 수 없는 오류"}`, true);
  } finally {
    applyUpdateBtn.disabled = false;
    applyUpdateBtn.innerHTML = originalHtml;
  }
}

// ==========================================
// 자동화 감시 등록 게시판 자동 감지 & 열린 탭 목록 스캔
// ==========================================

async function checkMatchedWatcherBoardForActiveTab() {
  if (!watcherBoardScanWrap) return;
  if (watcherListScanCheck && !watcherListScanCheck.checked) {
    watcherBoardScanWrap.classList.add("hidden");
    matchedWatcherPlugin = null;
    return;
  }
  const serverUrl = normalizeServerUrl(serverUrlInput ? serverUrlInput.value : "");
  if (!serverUrl) return;
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !tab.url || !/^https?:\/\//i.test(tab.url)) {
      watcherBoardScanWrap.classList.add("hidden");
      matchedWatcherPlugin = null;
      return;
    }
    const res = await fetchWithTimeout(
      `${serverUrl}/api/watcher-plugins/match?url=${encodeURIComponent(tab.url)}`,
      { headers: getAuthHeaders() },
      4000
    );
    if (!res.ok) {
      watcherBoardScanWrap.classList.add("hidden");
      matchedWatcherPlugin = null;
      return;
    }
    const data = await res.json().catch(() => null);
    const enabledPlugins = (data && data.matched && Array.isArray(data.plugins))
      ? data.plugins.filter((p) => p && p.enabled)
      : [];
    if (enabledPlugins.length > 0) {
      const chosen = enabledPlugins[0];
      matchedWatcherPlugin = chosen;
      if (watcherBoardScanLabel) {
        watcherBoardScanLabel.textContent = `[${chosen.name}] 새 글 스캔`;
      }
      watcherBoardScanWrap.classList.remove("hidden");
    } else {
      matchedWatcherPlugin = null;
      watcherBoardScanWrap.classList.add("hidden");
    }
  } catch (e) {
    matchedWatcherPlugin = null;
    watcherBoardScanWrap.classList.add("hidden");
  }
}

async function scanMatchedWatcherBoard() {
  if (!matchedWatcherPlugin || !watcherBoardScanBtn) return;
  const serverUrl = normalizeServerUrl(serverUrlInput ? serverUrlInput.value : "");
  if (!serverUrl) {
    showPopupToast("서버 주소를 먼저 설정해 주세요.", true);
    return;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id || !tab.url) {
    showPopupToast("현재 탭 정보를 가져올 수 없습니다.", true);
    return;
  }

  watcherBoardScanBtn.disabled = true;
  const origHtml = watcherBoardScanBtn.innerHTML;
  watcherBoardScanBtn.innerHTML = `<span>⏳ 게시판 목록 분석 중...</span>`;

  try {
    const htmlRes = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        try {
          const clone = document.body ? document.body.cloneNode(true) : null;
          if (!clone) return document.documentElement.outerHTML.slice(0, 800000);
          clone.querySelectorAll("style, svg, script, noscript, iframe").forEach((el) => el.remove());
          return `<!doctype html><html><head><title>${(document.title || "").replace(/</g, "&lt;")}</title></head><body>${clone.innerHTML.slice(0, 800000)}</body></html>`;
        } catch (e) {
          return "";
        }
      },
    });
    const pageHtml = htmlRes && htmlRes[0] && typeof htmlRes[0].result === "string" ? htmlRes[0].result : "";
    if (!pageHtml) {
      showPopupToast("현재 탭의 HTML을 읽어오지 못했습니다.", true);
      return;
    }

    const res = await fetchWithTimeout(
      `${serverUrl}/api/watcher-plugins/scan-page`,
      {
        method: "POST",
        headers: getAuthHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          url: tab.url,
          page_html: pageHtml,
          plugin_id: matchedWatcherPlugin.id,
        }),
      },
      10000
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      showPopupToast(data.error || "감시 목록 스캔에 실패했습니다.", true);
      return;
    }

    const posts = Array.isArray(data.new_posts) ? data.new_posts : [];
    if (posts.length === 0) {
      showPopupToast(`✅ 새 글 없음 (기존 ${data.seen_count || 0}건 · 필터 제외 ${data.filtered_count || 0}건)`);
      return;
    }

    const baseSub = (data.base_subfolder || "").trim();
    const usePostSub = data.subfolder !== false;
    scannedLinks = posts.map((p) => {
      const safeTitle = String(p.title || "").replace(/[\\/:*?"<>|]/g, "_").trim();
      const subParts = [];
      if (baseSub) subParts.push(baseSub);
      if (usePostSub && safeTitle) subParts.push(safeTitle);
      return {
        url: p.url,
        service: p.category ? `[${p.category}]` : "감시새글",
        title: p.title || p.url,
        password: "",
        subfolder: subParts.join("/"),
        _fromWatcherBoard: true,
        _watcherPluginId: matchedWatcherPlugin ? matchedWatcherPlugin.id : "",
        _watcherPostId: p.id || "",
        _watcherCategory: p.category || "",
        _watcherPostTime: p.post_time || "",
      };
    });
    renderScannedLinks();
    if (scanSection) {
      scanSection.classList.remove("hidden");
      scanSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    showPopupToast(`📋 새 글 ${posts.length}건 발견! (기존 ${data.seen_count || 0}건 · 제외 ${data.filtered_count || 0}건)`);
  } catch (err) {
    showPopupToast(`목록 스캔 오류: ${err && err.message ? err.message : "알 수 없는 오류"}`, true);
  } finally {
    watcherBoardScanBtn.disabled = false;
    watcherBoardScanBtn.innerHTML = origHtml;
  }
}

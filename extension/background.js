/**
 * 원격 다운로더 (Remote Downloader) Chrome Extension Background Service Worker
 * 우클릭 컨텍스트 메뉴, 오프스크린 클립보드 감시 및 백그라운드 전송 처리
 */

const OFFSCREEN_DOCUMENT_PATH = "offscreen.html";
const MAX_COPY_TEXT_LENGTH = 8000;
const RETRODB_CONTEXT_TTL_MS = 5 * 60 * 1000;

const CLIPBOARD_HOSTING_PATTERNS = [
  { service: "MEGA", regex: /mega\.(?:nz|co\.nz|io)\/(?:file\/|folder\/|#?!)/i },
  { service: "TeraBox", regex: /(?:1024terabox|terabox|teraboxapp|freeterabox|1024tera|teraboxlink)\.(?:com|app)/i },
  { service: "GoFile", regex: /gofile\.io\/d\//i },
  { service: "1fichier", regex: /1fichier\.com\/\?/i },
  { service: "Transfer.it", regex: /transfer\.it\/t\//i },
  { service: "WeTransfer", regex: /(?:we\.tl\/t-[a-zA-Z0-9_-]+|wetransfer\.com\/downloads\/[a-zA-Z0-9]+)/i },
  { service: "Proton Drive", regex: /drive\.proton(?:mail)?\.(?:me|com)\/urls\//i },
  { service: "GigaFile", regex: /(?:gigafile\.nu|xgf\.nu)\//i },
  { service: "kio.ac", regex: /kio\.ac\/[cf]\//i },
  { service: "Naver MYBOX", regex: /mybox\.naver\.com\/share\//i },
  { service: "Naver Cafe", regex: /(?:downapi\.cafe\.naver\.com|cafe\.naver\.com\/(?:[A-Za-z0-9_-]+\/\d+|[A-Za-z0-9_-]+\?iframe_url|ArticleRead\.nhn\?|ca-fe\/))/i },
  { service: "Tistory", regex: /(?:\.tistory\.com\/(?:(?:m\/)?\d+|entry\/|attachment)|kakaocdn\.net\/dn|daumcdn\.net)/i },
  { service: "Rootz", regex: /rootz\.so\/d\//i },
  { service: "GitHub", regex: /^https?:\/\/(?:(?:www\.)?github\.com\/(?!(?:settings|notifications|explore|trending|topics|marketplace|sponsors|login|signup|join|orgs|organizations|users|search|features|pricing|enterprise|about|security|customer-stories|readme|collections|events|codespaces|copilot|pulls|issues|site|solutions|resources|account|apps|dashboard)(?:\/|$|\?|#))[^\/\s?#]+\/[^\/\s?#]+(?:\/(?:releases|archive|zipball|tarball|raw|blob|tree)(?:\/|$|\?|#)|\/?(?:$|\?|#))|(?:raw|objects|release-assets|gist)\.githubusercontent\.com\/[^\/\s]+\/|codeload\.github\.com\/[^\/\s]+\/)/i },
  { service: "Romsfun", regex: /romsfun\.com\/download\//i },
  { service: "Romspure", regex: /romspure\.cc\/(?:download|roms)\//i },
  { service: "WoWroms", regex: /wowroms\.com\//i },
  { service: "PlanetEmu", regex: /planetemu\.net\/(?:[a-z]{2}\/)?(?:roms?\/[^/?#]+\/[^/?#]+|download\/rom)/i },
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
  { service: "Pixeldrain", regex: /(?:pixeldrain\.(?:com|net)\/(?:u|l|d|api\/file)\/|pixeldra\.in\/)/i },
  { service: "Storage.to", regex: /(?:storage\.to\/|cdn\.filehosting\.io\/)/i },
  { service: "TeeTeeTee", regex: /teeteetee-korean\.com\/(?:projects\/[a-zA-Z0-9_\-]+|api\/patch-releases|api\/[a-z0-9_\-]+-xdelta|downloads\/)/i },
  { service: "Hangulteo", regex: /hangulteo\.com\/[a-zA-Z0-9_\-]+/i },
];

const CLIPBOARD_FILE_EXT_REGEX = /\.(zip|rar|7z|tar|gz|bz2|xz|iso|bin|cue|chd|nsp|xci|nsz|apk|exe|msi|dmg|pkg|xdelta|bps|ips|ups|ppf|patch|mp4|mkv|avi|mov|webm|mp3|flac|wav|torrent)(\?.*)?$/i;
const URL_TOKEN_REGEX = /(?:https?:\/\/[^\s<>"'`|]+|magnet:\?xt=[^\s<>"'`|]+)/gi;
const B64_TOKEN_REGEX = /(?:[A-Za-z0-9+/_-]{16,}={0,2})/g;
const PASSWORD_REGEX = /(?:비번|암호|비밀번호|추출\s*코드|dlkey|pwd|pw|pass|password|code)\s*[:=]\s*([^\s"'<>\n\r,;]{2,32})|(?:비번|암호|비밀번호|추출\s*코드)\s+([a-zA-Z0-9_!@#$%^&*-]{2,32})/i;

let creatingOffscreenPromise = null;
let tabInjectionPromise = null;
let clipboardProcessChain = Promise.resolve();
let lastHandledClipboardText = "";
const pendingClipboardPrompts = new Map();

function identifyClipboardService(url) {
  if (!url) return "";
  if (url.startsWith("magnet:?")) return "BitTorrent";
  for (const entry of CLIPBOARD_HOSTING_PATTERNS) {
    if (entry.regex.test(url)) return entry.service;
  }
  if (CLIPBOARD_FILE_EXT_REGEX.test(url)) return "Direct File";
  return "";
}

function decodeBase64Once(token) {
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

function decodeBase64Chain(token) {
  let current = decodeBase64Once(token);
  if (!current) return "";
  if (/^[A-Za-z0-9+/_-]{16,}={0,2}$/.test(current)) {
    const second = decodeBase64Once(current);
    if (second) {
      current = second;
    }
  }
  return current;
}

function cleanExtractedUrl(rawUrl) {
  return (rawUrl || "").trim().replace(/[.,;:)\]>\x7d"']+$/, "");
}

function isValidDecodedUrl(candidate) {
  if (!candidate) return false;
  if (candidate.startsWith("magnet:?")) return true;
  try {
    const parsed = new URL(candidate);
    return (parsed.protocol === "http:" || parsed.protocol === "https:") && parsed.hostname.includes(".");
  } catch (e) {
    return false;
  }
}

function parseDownloadableClipboardText(rawText) {
  const text = (rawText || "").trim();
  if (!text || text.length > MAX_COPY_TEXT_LENGTH) {
    return null;
  }

  const urls = [];
  const seen = new Set();
  let hasBase64 = false;
  let primaryService = "";

  const addCandidate = (url, fromBase64) => {
    const cleaned = cleanExtractedUrl(url);
    if (!cleaned || seen.has(cleaned)) return;
    const service = identifyClipboardService(cleaned);
    if (!service && !(fromBase64 && isValidDecodedUrl(cleaned))) {
      return;
    }
    seen.add(cleaned);
    urls.push(cleaned);
    if (fromBase64) hasBase64 = true;
    if (!primaryService) {
      primaryService = service || (fromBase64 ? "Base64 링크" : "Direct Link");
    }
  };

  let m;
  URL_TOKEN_REGEX.lastIndex = 0;
  while ((m = URL_TOKEN_REGEX.exec(text)) !== null) {
    addCandidate(m[0], false);
  }

  B64_TOKEN_REGEX.lastIndex = 0;
  while ((m = B64_TOKEN_REGEX.exec(text)) !== null) {
    const decoded = decodeBase64Chain(m[0]);
    if (!decoded) continue;
    if (decoded.includes("http://") || decoded.includes("https://") || decoded.includes("magnet:?")) {
      const innerMatches = decoded.match(URL_TOKEN_REGEX);
      if (innerMatches) {
        for (const innerUrl of innerMatches) {
          addCandidate(innerUrl, true);
        }
      }
    }
  }

  if (urls.length === 0) {
    return null;
  }

  let password = "";
  const pwMatch = text.match(PASSWORD_REGEX);
  if (pwMatch) {
    password = (pwMatch[1] || pwMatch[2] || "").trim();
  }

  return {
    urls: urls,
    password: password,
    service: hasBase64 && primaryService === "Base64 링크" ? "Base64" : (primaryService || "링크"),
    hasBase64: hasBase64,
  };
}

async function getSessionValue(key) {
  try {
    if (chrome.storage && chrome.storage.session) {
      const items = await chrome.storage.session.get([key]);
      return items ? items[key] : undefined;
    }
  } catch (e) {}
  return undefined;
}

async function setSessionValue(obj) {
  try {
    if (chrome.storage && chrome.storage.session) {
      await chrome.storage.session.set(obj);
    }
  } catch (e) {}
}

async function getClipboardPreferences() {
  let prefs = {};
  try {
    if (chrome.storage && chrome.storage.local) {
      prefs = await new Promise((res) =>
        chrome.storage.local.get(["clipboardCopyPrompt", "lastSentClipboardText"], (items) => {
          void chrome.runtime.lastError;
          res(items || {});
        })
      );
    }
    if (typeof prefs.clipboardCopyPrompt !== "boolean" && chrome.storage && chrome.storage.sync) {
      const syncItems = await new Promise((res) =>
        chrome.storage.sync.get(["clipboardCopyPrompt"], (items) => {
          void chrome.runtime.lastError;
          res(items || {});
        })
      );
      prefs = Object.assign({}, syncItems || {}, prefs || {});
    }
  } catch (e) {}
  return prefs;
}

async function hasOffscreenDocument() {
  try {
    const offscreenUrl = chrome.runtime.getURL(OFFSCREEN_DOCUMENT_PATH);
    if (typeof chrome.runtime.getContexts === "function") {
      const existing = await chrome.runtime.getContexts({
        contextTypes: ["OFFSCREEN_DOCUMENT"],
        documentUrls: [offscreenUrl],
      });
      if (existing && existing.length > 0) {
        return true;
      }
    }
    if (typeof clients !== "undefined" && typeof clients.matchAll === "function") {
      const matched = await clients.matchAll();
      for (const client of matched) {
        if (client.url === offscreenUrl) {
          return true;
        }
      }
    }
  } catch (e) {}
  return false;
}

async function closeOffscreenDocumentIfOpen() {
  try {
    if (chrome.offscreen && typeof chrome.offscreen.closeDocument === "function") {
      await chrome.offscreen.closeDocument();
    }
  } catch (e) {}
}

async function ensureOffscreenDocument() {
  if (!chrome.offscreen || typeof chrome.offscreen.createDocument !== "function") {
    return { open: false, created: false };
  }
  if (await hasOffscreenDocument()) {
    return { open: true, created: false };
  }
  if (creatingOffscreenPromise) {
    await creatingOffscreenPromise;
    return { open: await hasOffscreenDocument(), created: false };
  }
  creatingOffscreenPromise = (async () => {
    try {
      await chrome.offscreen.createDocument({
        url: OFFSCREEN_DOCUMENT_PATH,
        reasons: ["CLIPBOARD"],
        justification: "우클릭 링크 복사, 웹페이지 복사 버튼 등 클립보드 다운로드 링크를 자동 감지하기 위해 사용합니다.",
      });
    } catch (e) {
      // 이미 존재하거나 생성 경합 발생 시 무시
    } finally {
      creatingOffscreenPromise = null;
    }
  })();
  await creatingOffscreenPromise;
  return { open: await hasOffscreenDocument(), created: true };
}

async function injectContentScriptToExistingTabs(force = false) {
  if (!chrome.scripting || typeof chrome.scripting.executeScript !== "function") return;
  if (tabInjectionPromise) {
    return tabInjectionPromise;
  }
  tabInjectionPromise = (async () => {
    try {
      if (!force) {
        const alreadyInjected = await getSessionValue("rdTabsInjected");
        if (alreadyInjected) return;
      }
      await setSessionValue({ rdTabsInjected: true });
      const tabs = await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] });
      for (const tab of tabs) {
        if (!tab || typeof tab.id !== "number") continue;
        try {
          await chrome.scripting.executeScript({
            target: { tabId: tab.id },
            files: ["content.js"],
          });
        } catch (err) {
          // 권한이 제한된 특수 페이지(크롬 웹스토어 등)는 무시
        }
      }
    } catch (e) {} finally {
      tabInjectionPromise = null;
    }
  })();
  return tabInjectionPromise;
}

async function showClipboardPromptNotification(rawText, parsed, activeTab) {
  const notifyId = `rd-clip-prompt-${Date.now()}`;
  const activeUrl = activeTab && /^https?:\/\//i.test(activeTab.url || "") ? activeTab.url : "";
  const promptData = {
    url: parsed.urls.join("\n"),
    password: parsed.password || "",
    referer: activeUrl,
    sourceTitle: (activeTab && activeTab.title) || "",
    sourceUrl: activeUrl,
    rawClipboardText: rawText,
    createdAt: Date.now(),
  };

  pendingClipboardPrompts.set(notifyId, promptData);
  try {
    const stored = (await getSessionValue("rdPendingClipPrompts")) || {};
    stored[notifyId] = promptData;
    await setSessionValue({ rdPendingClipPrompts: stored });
  } catch (e) {}

  const serviceLabel = parsed.hasBase64 && parsed.service !== "Base64" ? `${parsed.service} (Base64)` : parsed.service;
  const previewUrl = parsed.urls.length > 1 ? `${parsed.urls[0]} (+${parsed.urls.length - 1}개)` : parsed.urls[0];
  const pwHint = parsed.password ? ` [🔑 암호: ${parsed.password}]` : "";

  try {
    chrome.notifications.create(
      notifyId,
      {
        type: "basic",
        iconUrl: "icons/icon128.png",
        title: `[원격 다운로더] ${serviceLabel} 링크 감지됨`,
        message: `복사한 주소를 원격 다운로더로 보낼까요?\n${previewUrl}${pwHint}`,
        buttons: [
          { title: "📥 원격 다운로드" },
          { title: "닫기" },
        ],
        priority: 2,
        requireInteraction: true,
      },
      () => {
        void chrome.runtime.lastError;
      }
    );
  } catch (e) {}
}

async function consumePendingClipboardPrompt(notificationId) {
  let data = pendingClipboardPrompts.get(notificationId);
  pendingClipboardPrompts.delete(notificationId);
  try {
    const stored = (await getSessionValue("rdPendingClipPrompts")) || {};
    if (!data && stored[notificationId]) {
      data = stored[notificationId];
    }
    if (stored[notificationId]) {
      delete stored[notificationId];
      await setSessionValue({ rdPendingClipPrompts: stored });
    }
  } catch (e) {}
  return data || null;
}

async function tryShowToastInTab(tabId, rawText) {
  try {
    return await new Promise((resolve) => {
      chrome.tabs.sendMessage(
        tabId,
        { action: "showClipboardToast", rawText: rawText },
        (resp) => {
          if (chrome.runtime.lastError) {
            resolve({ error: chrome.runtime.lastError.message || "sendMessage failed" });
            return;
          }
          resolve(resp || { ok: false });
        }
      );
    });
  } catch (e) {
    return { error: e ? e.message : "sendMessage exception" };
  }
}

async function handleDetectedClipboardText(rawText) {
  const text = (rawText || "").trim();
  if (!text || text.length > MAX_COPY_TEXT_LENGTH) return;

  const prevSessionHandled = await getSessionValue("rdLastHandledClipboardText");
  if (text === lastHandledClipboardText || text === prevSessionHandled) {
    return;
  }

  lastHandledClipboardText = text;
  await setSessionValue({ rdLastHandledClipboardText: text });

  const prefs = await getClipboardPreferences();
  if (prefs.clipboardCopyPrompt === false) {
    return;
  }
  if (prefs.lastSentClipboardText && prefs.lastSentClipboardText === text) {
    return;
  }

  const parsed = parseDownloadableClipboardText(text);
  if (!parsed) {
    return;
  }

  let activeTab = null;
  try {
    const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (tabs && tabs.length > 0) {
      activeTab = tabs[0];
    }
  } catch (e) {}

  let toastResult = null;
  if (activeTab && typeof activeTab.id === "number" && /^https?:\/\//i.test(activeTab.url || "")) {
    toastResult = await tryShowToastInTab(activeTab.id, text);

    if (toastResult && toastResult.error && chrome.scripting && typeof chrome.scripting.executeScript === "function") {
      try {
        await chrome.scripting.executeScript({
          target: { tabId: activeTab.id },
          files: ["content.js"],
        });
        toastResult = await tryShowToastInTab(activeTab.id, text);
      } catch (e) {}
    }

    if (toastResult && (toastResult.ok || toastResult.reason === "dashboard" || toastResult.reason === "disabled")) {
      return;
    }
  }

  await showClipboardPromptNotification(text, parsed, activeTab);
}

function queueClipboardDetection(rawText) {
  clipboardProcessChain = clipboardProcessChain
    .then(() => handleDetectedClipboardText(rawText))
    .catch(() => {});
  return clipboardProcessChain;
}

// 1. 설치/업데이트/시작 시 우클릭 컨텍스트 메뉴 및 클립보드 감시 초기화
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    void chrome.runtime.lastError;

    // 1) 링크 위에서 우클릭
    chrome.contextMenus.create({
      id: "send-link",
      title: "🔗 원격 다운로더로 이 링크 보내기",
      contexts: ["link"],
    });

    // 2) 일반 페이지 빈 곳에서 우클릭
    chrome.contextMenus.create({
      id: "send-page",
      title: "📥 현재 페이지를 원격 다운로더로 보내기",
      contexts: ["page"],
    });

    // 3) 텍스트 드래그 선택 후 우클릭 (URL / Base64 / 암호 포함 텍스트 지원)
    chrome.contextMenus.create({
      id: "send-selection",
      title: "📋 선택한 주소/Base64를 원격 다운로더로 보내기",
      contexts: ["selection"],
    });
  });

  closeOffscreenDocumentIfOpen();
  injectContentScriptToExistingTabs(true).catch(() => {});
});

if (chrome.runtime.onStartup) {
  chrome.runtime.onStartup.addListener(() => {
    closeOffscreenDocumentIfOpen();
    injectContentScriptToExistingTabs(true).catch(() => {});
  });
}

// Service Worker 기동 시 기존 오프스크린 문서 정리 및 기존 탭 주입 보장
closeOffscreenDocumentIfOpen();
injectContentScriptToExistingTabs(false).catch(() => {});

// 2. 우클릭 메뉴 클릭 이벤트 핸들러
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  let targetUrl = "";
  const pageUrl = info.pageUrl || (tab && tab.url ? tab.url : "");

  if (info.menuItemId === "send-link") {
    targetUrl = info.linkUrl || "";
  } else if (info.menuItemId === "send-page") {
    targetUrl = pageUrl;
  } else if (info.menuItemId === "send-selection") {
    targetUrl = info.selectionText || "";
  }

  targetUrl = targetUrl.trim();
  if (!targetUrl) return;

  if (/^(chrome|edge|about|chrome-extension):/i.test(targetUrl)) {
    showNotification("전송 불가", "브라우저 내부 시스템 페이지는 다운로드할 수 없습니다.");
    flashActionBadge("!", "#ef4444");
    return;
  }

  const referer = /^https?:\/\//i.test(pageUrl) ? pageUrl : "";
  const extraOpts = {};
  if (info.menuItemId === "send-page" && tab && tab.id) {
    extraOpts.sourceTabId = tab.id;
  }
  if (info.menuItemId === "send-page" && tab && tab.id && chrome.scripting && chrome.scripting.executeScript) {
    extraOpts.sourceTitle = tab.title || "";
    extraOpts.sourceUrl = pageUrl;
    try {
      const htmlRes = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: () => {
          try {
            let targetDoc = document;
            try {
              const mf = document.getElementById("mainFrame");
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
      if (htmlRes && htmlRes[0] && typeof htmlRes[0].result === "string" && htmlRes[0].result) {
        extraOpts.pageHtml = htmlRes[0].result;
      }
    } catch (e) {
      // ignore script injection errors on restricted pages
    }
  }
  await sendToServer(targetUrl, referer, extraOpts);
});

// 2-1. 클립보드 감지 시스템 알림 버튼 클릭 핸들러
if (chrome.notifications && chrome.notifications.onButtonClicked) {
  chrome.notifications.onButtonClicked.addListener(async (notificationId, buttonIndex) => {
    if (!notificationId || !notificationId.startsWith("rd-clip-prompt-")) return;
    try {
      chrome.notifications.clear(notificationId, () => {
        void chrome.runtime.lastError;
      });
    } catch (e) {}

    const promptData = await consumePendingClipboardPrompt(notificationId);
    if (buttonIndex === 0 && promptData && promptData.url) {
      await sendToServer(promptData.url, promptData.referer || "", {
        password: promptData.password || "",
        sourceTitle: promptData.sourceTitle || "",
        sourceUrl: promptData.sourceUrl || "",
        rawClipboardText: promptData.rawClipboardText || "",
      });
    }
  });
}

if (chrome.notifications && chrome.notifications.onClosed) {
  chrome.notifications.onClosed.addListener((notificationId) => {
    if (notificationId && notificationId.startsWith("rd-clip-prompt-")) {
      consumePendingClipboardPrompt(notificationId).catch(() => {});
    }
  });
}

const RETRODB_QUEUE_SESSION_KEY = "rdRetroDbQueue";
const RETRODB_TABMAP_SESSION_KEY = "rdRetroDbTabMap";
let _retroDbQueueMem = [];
let _retroDbTabMapMem = {};

async function _loadRetroDbStore() {
  try {
    const q = await getSessionValue(RETRODB_QUEUE_SESSION_KEY);
    const m = await getSessionValue(RETRODB_TABMAP_SESSION_KEY);
    if (Array.isArray(q)) _retroDbQueueMem = q;
    if (m && typeof m === "object") _retroDbTabMapMem = m;
  } catch (e) {}
  const now = Date.now();
  _retroDbQueueMem = _retroDbQueueMem.filter(
    (x) => x && typeof x.clickedAt === "number" && now - x.clickedAt <= RETRODB_CONTEXT_TTL_MS
  ).slice(-30);
  const cleanedMap = {};
  for (const [k, v] of Object.entries(_retroDbTabMapMem)) {
    if (v && typeof v.clickedAt === "number" && now - v.clickedAt <= RETRODB_CONTEXT_TTL_MS) {
      cleanedMap[k] = v;
    }
  }
  _retroDbTabMapMem = cleanedMap;
  return { queue: _retroDbQueueMem, tabMap: _retroDbTabMapMem };
}

async function _saveRetroDbStore() {
  try {
    await setSessionValue({
      [RETRODB_QUEUE_SESSION_KEY]: _retroDbQueueMem,
      [RETRODB_TABMAP_SESSION_KEY]: _retroDbTabMapMem,
    });
  } catch (e) {}
}

async function getValidRetroDbContext(tabId = null) {
  try {
    const { tabMap } = await _loadRetroDbStore();
    if (typeof tabId === "number" && tabMap[String(tabId)]) {
      return tabMap[String(tabId)];
    }
    if (!chrome.storage || !chrome.storage.local) return null;
    const items = await new Promise((res) =>
      chrome.storage.local.get(["pendingRetroDbContext"], (data) => {
        void chrome.runtime.lastError;
        res(data || {});
      })
    );
    const ctx = items && items.pendingRetroDbContext;
    if (!ctx || typeof ctx !== "object" || !ctx.subfolder) return null;
    if (typeof ctx.clickedAt !== "number" || Date.now() - ctx.clickedAt > RETRODB_CONTEXT_TTL_MS) {
      return null;
    }
    return ctx;
  } catch (e) {
    return null;
  }
}

async function saveRetroDbContext(ctx) {
  try {
    if (!ctx || typeof ctx !== "object" || !ctx.subfolder) return false;
    const normalized = Object.assign({ clickedAt: Date.now() }, ctx);
    await _loadRetroDbStore();
    if (!normalized.manualOnly) {
      _retroDbQueueMem.push(normalized);
      if (_retroDbQueueMem.length > 30) {
        _retroDbQueueMem = _retroDbQueueMem.slice(-30);
      }
      await _saveRetroDbStore();
    }
    if (chrome.storage && chrome.storage.local) {
      await new Promise((res) =>
        chrome.storage.local.set({ pendingRetroDbContext: normalized }, () => {
          void chrome.runtime.lastError;
          res(true);
        })
      );
    }
    return true;
  } catch (e) {
    return false;
  }
}

async function bindRetroDbContextForNewTab(newTabId, openerTabId) {
  if (typeof newTabId !== "number" || typeof openerTabId !== "number") return;
  try {
    await _loadRetroDbStore();
    const idx = _retroDbQueueMem.findIndex(
      (item) => item && !item.manualOnly && item.sourceTabId === openerTabId
    );
    if (idx < 0) return;
    const [matched] = _retroDbQueueMem.splice(idx, 1);
    _retroDbTabMapMem[String(newTabId)] = matched;
    await _saveRetroDbStore();
  } catch (e) {}
}

async function consumeRetroDbContextForTab(tabId, openerTabId, referrer) {
  await _loadRetroDbStore();
  const key = typeof tabId === "number" ? String(tabId) : "";

  // 1. 이미 해당 tabId에 1:1 바인딩된 컨텍스트가 있으면 즉시 반환 (백그라운드 탭 지연 시에도 5분 TTL 보장)
  if (key && _retroDbTabMapMem[key]) {
    const bound = _retroDbTabMapMem[key];
    return { valid: true, ctx: bound, allowAutoSend: !bound.manualOnly };
  }

  // 2. 아직 바인딩 전이면 큐에서 출처 탭(openerTabId / 동일 탭 / retrodb referrer)과 일치하는 가장 오래된 항목을 꺼내 바인딩
  const ref = String(referrer || "").toLowerCase();
  const isRetroRef = ref.includes("retrodb.info");
  const now = Date.now();
  const idx = _retroDbQueueMem.findIndex((item) => {
    if (!item || !item.subfolder) return false;
    const ageMs = now - (item.clickedAt || 0);
    if (ageMs < 0 || ageMs > 90 * 1000) return false;
    const hasSource = typeof item.sourceTabId === "number";
    const fromSource = hasSource && (tabId === item.sourceTabId || openerTabId === item.sourceTabId);
    return isRetroRef || fromSource;
  });
  if (idx >= 0) {
    const [matched] = _retroDbQueueMem.splice(idx, 1);
    if (key) {
      _retroDbTabMapMem[key] = matched;
    }
    await _saveRetroDbStore();
    return { valid: true, ctx: matched, allowAutoSend: !matched.manualOnly };
  }

  return { valid: false, ctx: null, allowAutoSend: false };
}

async function clearRetroDbContext(tabId = null) {
  try {
    await _loadRetroDbStore();
    if (typeof tabId === "number") {
      delete _retroDbTabMapMem[String(tabId)];
      await _saveRetroDbStore();
      // 다른 탭의 대기 큐/바인딩이 남아있으면 전역 키는 유지해 경쟁 조건 방지
      if (_retroDbQueueMem.length > 0 || Object.keys(_retroDbTabMapMem).length > 0) {
        return true;
      }
    } else {
      _retroDbQueueMem = [];
      _retroDbTabMapMem = {};
      await _saveRetroDbStore();
    }
    if (!chrome.storage || !chrome.storage.local) return false;
    await new Promise((res) =>
      chrome.storage.local.remove(["pendingRetroDbContext"], () => {
        void chrome.runtime.lastError;
        res(true);
      })
    );
    return true;
  } catch (e) {
    return false;
  }
}

try {
  if (chrome.tabs && chrome.tabs.onCreated) {
    chrome.tabs.onCreated.addListener((tab) => {
      if (tab && typeof tab.id === "number" && typeof tab.openerTabId === "number") {
        bindRetroDbContextForNewTab(tab.id, tab.openerTabId).catch(() => {});
      }
    });
  }
  if (chrome.tabs && chrome.tabs.onRemoved) {
    chrome.tabs.onRemoved.addListener((tabId) => {
      if (typeof tabId === "number") {
        clearRetroDbContext(tabId).catch(() => {});
      }
    });
  }
} catch (e) {}

async function openSettingsPopupWindow() {
  try {
    if (chrome.action && typeof chrome.action.openPopup === "function") {
      await chrome.action.openPopup();
      return;
    }
  } catch (e) {}
  try {
    if (chrome.windows && chrome.windows.create) {
      await chrome.windows.create({
        url: chrome.runtime.getURL("popup.html?openSettings=1"),
        type: "popup",
        width: 410,
        height: 580,
      });
    }
  } catch (e) {}
}

// 3. 서버로 URL 전송하는 공통 함수
async function sendToServer(url, referer = "", extraOptions = {}) {
  let config = {};
  try {
    if (chrome.storage && chrome.storage.local) {
      config = await new Promise((res) =>
        chrome.storage.local.get(["serverUrl", "username", "password", "capturePage", "autoCloseTabOnSuccess"], (items) => {
          void chrome.runtime.lastError;
          res(items || {});
        })
      );
    }
    if ((!config || !config.serverUrl) && chrome.storage && chrome.storage.sync) {
      const syncItems = await new Promise((res) =>
        chrome.storage.sync.get(["serverUrl", "username", "capturePage"], (items) => {
          void chrome.runtime.lastError;
          res(items || {});
        })
      );
      config = Object.assign({}, syncItems || {}, config || {});
    }
  } catch (e) {}

  let serverUrl = (config && config.serverUrl ? config.serverUrl : "").trim();
  if (!serverUrl) {
    serverUrl = "http://127.0.0.1:7971";
  }
  if (!/^https?:\/\//i.test(serverUrl)) {
    serverUrl = "http://" + serverUrl;
  }
  serverUrl = serverUrl.replace(/\/+$/, "");

  const urlsToTry = [serverUrl];
  if (serverUrl.includes("localhost")) {
    urlsToTry.push(serverUrl.replace("localhost", "127.0.0.1"));
  } else if (serverUrl.includes("127.0.0.1")) {
    urlsToTry.push(serverUrl.replace("127.0.0.1", "localhost"));
  }

  const payload = { url: url };
  if (referer) {
    payload.referer = referer;
  }
  if (extraOptions.password) {
    payload.password = extraOptions.password;
    payload.terabox_password = extraOptions.password;
  }
  let targetSubfolder = (extraOptions.subfolder || "").trim();
  if (!targetSubfolder && !/^https?:\/\/(?:[^\/]+\.)?(?:retrodb\.info|redb\.me)\//i.test(url)) {
    const retroCtx = await getValidRetroDbContext();
    if (retroCtx && retroCtx.subfolder) {
      targetSubfolder = retroCtx.subfolder;
    }
  }
  // 1회성 적용: 자동 지정 폴더 컨텍스트는 즉시 소비(제거)하여 후속 다운로드에 절대 영향 주지 않도록 함
  clearRetroDbContext().catch(() => {});

  if (targetSubfolder) {
    payload.subfolder = targetSubfolder;
  }
  if (extraOptions.filename) {
    payload.filename = extraOptions.filename;
  }
  if (extraOptions.sourceTitle) {
    payload.source_title = extraOptions.sourceTitle;
  }
  if (extraOptions.sourceUrl) {
    payload.source_url = extraOptions.sourceUrl;
  }
  if (extraOptions.pageHtml && typeof extraOptions.pageHtml === "string") {
    payload.page_html = extraOptions.pageHtml.slice(0, 520000);
  }
  if (config && typeof config.capturePage === "boolean" && config.capturePage) {
    payload.capture_page = true;
  }

  const reqTimeoutMs = payload.page_html ? 6000 : 2500;
  for (const targetUrl of urlsToTry) {
    try {
      const res = await fetch(`${targetUrl}/api/jobs`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Auth-User": config.username || "admin",
          "X-Auth-Password": config.password || "",
        },
        body: JSON.stringify(payload),
        signal: (typeof AbortSignal !== "undefined" && AbortSignal.timeout) ? AbortSignal.timeout(reqTimeoutMs) : undefined,
      });

      const data = await res.json().catch(() => ({}));

      if (res.status === 401) {
        flashActionBadge("!", "#ef4444");
        showNotification(
          "인증 실패 (401)",
          "아이디/비밀번호가 올바르지 않습니다. 설정 창에서 입력해 주세요."
        );
        await openSettingsPopupWindow();
        return { ok: false, error: "인증 실패 (401)" };
      }

      if (res.ok && data.success) {
        clearRetroDbContext(typeof extraOptions.sourceTabId === "number" ? extraOptions.sourceTabId : null).catch(() => {});
        const count = data.added_count || 1;
        if (extraOptions.rawClipboardText) {
          const sentText = String(extraOptions.rawClipboardText).trim();
          lastHandledClipboardText = sentText;
          setSessionValue({ rdLastHandledClipboardText: sentText }).catch(() => {});
          if (chrome.storage && chrome.storage.local) {
            try {
              chrome.storage.local.set({ lastSentClipboardText: sentText }, () => {
                void chrome.runtime.lastError;
              });
            } catch (e) {}
          }
          try {
            chrome.runtime.sendMessage({ action: "syncClipboardBaseline", text: sentText }, () => {
              void chrome.runtime.lastError;
            });
          } catch (e) {}
        }
        flashActionBadge("✓", "#10b981");
        showNotification("다운로드 추가 완료", `${count}개의 다운로드 작업이 원격 PC로 전송되었습니다!`, 2000);
        const createdJobIds = Array.isArray(data.jobs)
          ? data.jobs.map((j) => j && j.id).filter(Boolean)
          : [];
        if (extraOptions.sourceTabId) {
          if (createdJobIds.length > 0) {
            watchJobsAndAutoCloseTab(
              extraOptions.sourceTabId,
              createdJobIds,
              targetUrl,
              config,
              targetSubfolder || ""
            );
          } else if (config && config.autoCloseTabOnSuccess === true) {
            // 이미 다운로드된 중복 링크 등으로 jobIds가 비어 있어도 성공 응답이면 탭 정리
            const tabToClose = extraOptions.sourceTabId;
            setTimeout(() => {
              try {
                if (chrome.tabs && chrome.tabs.remove) {
                  chrome.tabs.remove(tabToClose, () => { void chrome.runtime.lastError; });
                }
              } catch (e) {}
            }, 800);
          }
        }
        return { ok: true, count: count, jobIds: createdJobIds };
      } else {
        const errMsg = data.error || "서버에서 오류를 반환했습니다.";
        flashActionBadge("!", "#ef4444");
        showNotification("전송 실패", errMsg);
        if (typeof extraOptions.sourceTabId === "number") {
          try {
            chrome.tabs.sendMessage(
              extraOptions.sourceTabId,
              { action: "rdAutoSendFailed", error: errMsg },
              () => { void chrome.runtime.lastError; }
            );
          } catch (e) {}
        }
        return { ok: false, error: errMsg };
      }
    } catch (err) {
      // 일시적 네트워크 오류 시 1초 후 1회 자동 재시도 후 다음 URL 시도
      if (!extraOptions._retriedNetwork) {
        await new Promise((r) => setTimeout(r, 1000));
        return sendUrlToServer(url, Object.assign({}, extraOptions, { _retriedNetwork: true }));
      }
    }
  }

  flashActionBadge("!", "#ef4444");
  showNotification(
    "서버 연결 실패",
    `서버(${serverUrl})에 접속할 수 없습니다. PC 서버 주소와 연결 상태를 확인하세요.`
  );
  if (typeof extraOptions.sourceTabId === "number") {
    try {
      chrome.tabs.sendMessage(
        extraOptions.sourceTabId,
        { action: "rdAutoSendFailed", error: `서버(${serverUrl}) 연결 실패` },
        () => { void chrome.runtime.lastError; }
      );
    } catch (e) {}
  }
  await openSettingsPopupWindow();
  return { ok: false, error: "서버 연결 실패" };
}

// 3-1. 다운로드 시작/완료 확인 후 전송 탭 자동 닫기 (실패 시 탭 유지 + 경고 알림)
async function watchJobsAndAutoCloseTab(tabId, jobIds, serverUrl, configOverride = null, fallbackSubfolder = "") {
  if (!tabId || !Array.isArray(jobIds) || jobIds.length === 0) return;
  let cfg = configOverride;
  if (!cfg || typeof cfg.autoCloseTabOnSuccess !== "boolean") {
    try {
      cfg = await new Promise((resolve) => {
        if (chrome.storage && chrome.storage.local) {
          chrome.storage.local.get(
            ["serverUrl", "username", "password", "autoCloseTabOnSuccess"],
            (items) => resolve(items || {})
          );
        } else {
          resolve({});
        }
      });
    } catch (e) {
      cfg = {};
    }
  }
  if (!cfg || cfg.autoCloseTabOnSuccess !== true) return;

  let baseUrl = (serverUrl || cfg.serverUrl || "http://127.0.0.1:7971").trim();
  if (!/^https?:\/\//i.test(baseUrl)) baseUrl = "http://" + baseUrl;
  baseUrl = baseUrl.replace(/\/+$/, "");

  const idSet = new Set(jobIds.map(String));
  const maxAttempts = 300; // 최대 10분간 확인 (대용량·다중 파일 전체 완료까지 대기)
  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    await new Promise((r) => setTimeout(r, 2000));
    try {
      const res = await fetch(`${baseUrl}/api/jobs`, {
        method: "GET",
        headers: {
          "X-Auth-User": cfg.username || "admin",
          "X-Auth-Password": cfg.password || "",
        },
        signal: (typeof AbortSignal !== "undefined" && AbortSignal.timeout) ? AbortSignal.timeout(4000) : undefined,
      });
      if (!res.ok) continue;
      const data = await res.json().catch(() => null);
      const jobs = data && Array.isArray(data.jobs) ? data.jobs : [];
      // 부모 작업(id)뿐 아니라 같은 게시글에서 파생된 다중 첨부파일/extra_jobs(group_id)까지 모두 추적
      const matched = jobs.filter(
        (j) => j && (idSet.has(String(j.id)) || (j.group_id && idSet.has(String(j.group_id))))
      );
      if (matched.length === 0) continue;

      // 아직 대기/분석/다운로드 중인 파일이 하나라도 있으면 계속 대기
      const hasInProgress = matched.some(
        (j) =>
          j.status === "queued" ||
          j.status === "resolving" ||
          j.status === "downloading" ||
          j.status === "paused"
      );
      if (hasInProgress) {
        continue;
      }

      // 모든 파일이 완료되었을 때만 탭 닫기
      const allCompleted = matched.every((j) => j.status === "completed");
      if (allCompleted) {
        try {
          if (chrome.tabs && chrome.tabs.remove) {
            chrome.tabs.remove(tabId, () => { void chrome.runtime.lastError; });
          }
        } catch (e) {}
        return;
      }

      // 일부 또는 전체가 실패/취소된 경우 탭 유지 + 경고 알림
      const failedJobs = matched.filter((j) => j.status === "failed");
      const completedCount = matched.filter((j) => j.status === "completed").length;
      const errMsg =
        failedJobs.length > 0
          ? (completedCount > 0
              ? `일부 파일 실패 (${completedCount}/${matched.length} 완료): ${failedJobs[0].error_message || "다운로드 실패"}`
              : (failedJobs[0].error_message || "다운로드 링크를 찾지 못했습니다."))
          : "다운로드가 취소되었습니다.";
      if (fallbackSubfolder) {
        saveRetroDbContext({
          subfolder: fallbackSubfolder,
          clickedAt: Date.now(),
          sourceTabId: tabId,
          manualOnly: true,
        }).catch(() => {});
      }
      try {
        if (chrome.tabs && chrome.tabs.sendMessage) {
          chrome.tabs.sendMessage(
            tabId,
            { action: "rdAutoSendFailed", error: errMsg },
            () => { void chrome.runtime.lastError; }
          );
        }
      } catch (e) {}
      return;
    } catch (e) {
      // 일시적 통신 오류는 다음 폴링에서 재시도
    }
  }
}

// 4. 확장 아이콘 배지 피드백
async function getServerConnectionConfig() {
  let config = {};
  try {
    if (chrome.storage && chrome.storage.local) {
      config = await new Promise((res) =>
        chrome.storage.local.get(
          ["serverUrl", "username", "password", "watcherListScanEnabled"],
          (items) => {
            void chrome.runtime.lastError;
            res(items || {});
          }
        )
      );
    }
    if ((!config || !config.serverUrl) && chrome.storage && chrome.storage.sync) {
      const syncItems = await new Promise((res) =>
        chrome.storage.sync.get(["serverUrl", "username"], (items) => {
          void chrome.runtime.lastError;
          res(items || {});
        })
      );
      config = Object.assign({}, syncItems, config);
    }
  } catch (e) {}
  let serverUrl = (config && config.serverUrl ? config.serverUrl : "").trim();
  if (!serverUrl) serverUrl = "http://127.0.0.1:7971";
  if (!/^https?:\/\//i.test(serverUrl)) serverUrl = "http://" + serverUrl;
  serverUrl = serverUrl.replace(/\/+$/, "");
  return {
    serverUrl,
    username: config.username || "admin",
    password: config.password || "",
    watcherListScanEnabled: config.watcherListScanEnabled !== false,
  };
}

async function handleMatchWatcherBoard(url) {
  if (!url || !/^https?:\/\//i.test(url)) return { ok: false, matched: false };
  const cfg = await getServerConnectionConfig();
  if (!cfg.watcherListScanEnabled) return { ok: true, matched: false, disabled: true };
  try {
    const res = await fetch(`${cfg.serverUrl}/api/watcher-plugins/match?url=${encodeURIComponent(url)}`, {
      method: "GET",
      headers: {
        "X-Auth-User": cfg.username,
        "X-Auth-Password": cfg.password,
      },
      signal: (typeof AbortSignal !== "undefined" && AbortSignal.timeout) ? AbortSignal.timeout(3000) : undefined,
    });
    if (!res.ok) return { ok: false, matched: false };
    const data = await res.json().catch(() => null);
    if (data && data.matched && Array.isArray(data.plugins) && data.plugins.length > 0) {
      const enabledPlugins = data.plugins.filter((p) => p && p.enabled);
      if (enabledPlugins.length > 0) {
        return { ok: true, matched: true, plugin: enabledPlugins[0] };
      }
    }
    return { ok: true, matched: false };
  } catch (e) {
    return { ok: false, matched: false };
  }
}

async function handleScanWatcherBoardPage(url, pageHtml, pluginId) {
  if (!url || !pageHtml) return { ok: false, error: "missing url or html" };
  const cfg = await getServerConnectionConfig();
  if (!cfg.watcherListScanEnabled) return { ok: false, error: "disabled" };
  try {
    const res = await fetch(`${cfg.serverUrl}/api/watcher-plugins/scan-page`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Auth-User": cfg.username,
        "X-Auth-Password": cfg.password,
      },
      body: JSON.stringify({
        url,
        page_html: String(pageHtml).slice(0, 800000),
        plugin_id: pluginId || "",
      }),
      signal: (typeof AbortSignal !== "undefined" && AbortSignal.timeout) ? AbortSignal.timeout(8000) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      return { ok: false, error: data.error || `HTTP ${res.status}` };
    }
    return Object.assign({ ok: true }, data);
  } catch (e) {
    return { ok: false, error: e ? e.message : "network error" };
  }
}

async function handleProcessWatcherPost(payload) {
  const pluginId = String((payload && payload.pluginId) || "").trim();
  const url = String((payload && payload.url) || "").trim();
  const pageHtml = String((payload && payload.pageHtml) || "");
  if (!pluginId || !url || !pageHtml) {
    return { ok: false, error: "missing pluginId, url, or html" };
  }
  const cfg = await getServerConnectionConfig();
  try {
    const res = await fetch(`${cfg.serverUrl}/api/watcher-plugins/process-post`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Auth-User": cfg.username,
        "X-Auth-Password": cfg.password,
      },
      body: JSON.stringify({
        plugin_id: pluginId,
        url,
        id: String((payload && payload.id) || ""),
        title: String((payload && payload.title) || ""),
        category: String((payload && payload.category) || ""),
        post_time: String((payload && payload.post_time) || ""),
        page_html: pageHtml.slice(0, 800000),
      }),
      signal: (typeof AbortSignal !== "undefined" && AbortSignal.timeout) ? AbortSignal.timeout(15000) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      return { ok: false, error: data.error || `HTTP ${res.status}` };
    }
    return Object.assign({ ok: true }, data);
  } catch (e) {
    return { ok: false, error: e ? e.message : "network error" };
  }
}

function flashActionBadge(text, color) {
  try {
    if (!chrome.action) return;
    chrome.action.setBadgeBackgroundColor({ color: color });
    chrome.action.setBadgeText({ text: text });
    setTimeout(() => {
      chrome.action.setBadgeText({ text: "" });
    }, 2500);
  } catch (e) {}
}

// 5. 알림 헬퍼 함수 (연속 알림 쌓임 방지 + 지정 시간 후 자동 닫기)
let _notifyClearTimer = null;
function showNotification(title, message, autoClearMs = 4000) {
  try {
    const notifId = "rd-notify-latest";
    if (_notifyClearTimer) {
      clearTimeout(_notifyClearTimer);
      _notifyClearTimer = null;
    }
    chrome.notifications.clear(notifId, () => {
      void chrome.runtime.lastError;
      try {
        chrome.notifications.create(
          notifId,
          {
            type: "basic",
            iconUrl: "icons/icon128.png",
            title: `[원격 다운로더] ${title}`,
            message: message,
          },
          () => {
            void chrome.runtime.lastError;
            if (autoClearMs > 0) {
              _notifyClearTimer = setTimeout(() => {
                _notifyClearTimer = null;
                try {
                  chrome.notifications.clear(notifId, () => {
                    void chrome.runtime.lastError;
                  });
                } catch (e) {}
              }, autoClearMs);
            }
          }
        );
      } catch (e) {}
    });
  } catch (e) {}
}

// 6. 팝업 및 콘텐츠/오프스크린 스크립트 메시지 수신 리스너
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (!request) return false;

  if (request.action === "sendUrl") {
    const senderTabId = sender && sender.tab && sender.tab.id ? sender.tab.id : null;
    sendToServer(request.url, request.referer || "", {
      password: request.password || "",
      subfolder: request.subfolder || "",
      sourceTitle: request.sourceTitle || "",
      sourceUrl: request.sourceUrl || "",
      rawClipboardText: request.rawClipboardText || "",
      pageHtml: request.pageHtml || "",
      sourceTabId: senderTabId,
    })
      .then((result) => sendResponse(Object.assign({ status: "done" }, result || {})))
      .catch((err) => sendResponse({ ok: false, error: err ? err.message : "unknown" }));
    return true;
  }

  if (request.action === "watchJobsForAutoClose") {
    if (request.tabId && Array.isArray(request.jobIds) && request.jobIds.length > 0) {
      watchJobsAndAutoCloseTab(request.tabId, request.jobIds, "", null, request.subfolder || "");
    }
    sendResponse({ ok: true });
    return false;
  }

  if (request.action === "matchWatcherBoard") {
    handleMatchWatcherBoard(request.url || "")
      .then((res) => sendResponse(res))
      .catch(() => sendResponse({ ok: false, matched: false }));
    return true;
  }

  if (request.action === "scanWatcherBoardPage") {
    handleScanWatcherBoardPage(request.url || "", request.pageHtml || "", request.pluginId || "")
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: err ? err.message : "unknown" }));
    return true;
  }

  if (request.action === "processWatcherPost") {
    handleProcessWatcherPost(request)
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: err ? err.message : "unknown" }));
    return true;
  }

  if (request.action === "checkClipboardNow") {
    sendResponse({ ok: true, found: false });
    return false;
  }

  if (request.action === "clipboardChanged") {
    queueClipboardDetection(request.text || "")
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (request.action === "saveRetroDbContext") {
    const ctxToSave = Object.assign({}, request.context || {});
    if (sender && sender.tab && typeof sender.tab.id === "number") {
      ctxToSave.sourceTabId = sender.tab.id;
    }
    saveRetroDbContext(ctxToSave)
      .then((ok) => sendResponse({ ok: ok }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (request.action === "checkRetroDbArrivalTab") {
    const tabId = sender && sender.tab ? sender.tab.id : null;
    const openerTabId = sender && sender.tab ? sender.tab.openerTabId : null;
    consumeRetroDbContextForTab(tabId, openerTabId, request.referrer || "")
      .then((res) => {
        sendResponse(Object.assign({ ok: true }, res));
      })
      .catch(() => sendResponse({ ok: false, valid: false }));
    return true;
  }

  if (request.action === "clearRetroDbContext") {
    const tabId = sender && sender.tab && typeof sender.tab.id === "number" ? sender.tab.id : null;
    clearRetroDbContext(tabId)
      .then((ok) => sendResponse({ ok: ok }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  return false;
});

// 7. 브라우저 다운로드 자동 가로채기 (storage.to 등 Turnstile/브라우저 확인 후 발급된 직링크를 원격 서버로 즉시 전송)
const INTERCEPT_HOST_REGEX =
  /(?:cdn\.filehosting\.io|storage\.to|(?:1024terabox|terabox|teraboxapp|1024tera|freeterabox)\.(?:com|app)|gofile\.io|mega\.(?:nz|co\.nz)|mediafire\.com|pixeldrain\.(?:com|net)|pixeldra\.in|1fichier\.com|akirabox\.(?:to|com|net)|gigafile\.nu|xgf\.nu|transfer\.it|we\.tl|wetransfer\.com|drive\.proton(?:mail)?\.(?:me|com)|drive\.usercontent\.google\.com|googleusercontent\.com|kio\.ac|buzzheavier\.com|bzzhr\.to|datanodes\.to|vikingfile\.|megaup\.net|filekeeper\.net|rootz\.so|x-share\.net|objects\.githubusercontent\.com|release-assets\.githubusercontent\.com|codeload\.github\.com|downapi\.cafe\.naver\.com)/i;
const INTERCEPT_MIN_BYTES_FALLBACK = 50 * 1024 * 1024; // 50 MB 이상 일반 파일도 자동 가로채기 대상
const interceptedDownloadIds = new Set();
const pendingInterceptPrompts = new Map();
const INTERCEPT_PROMPT_PREFIX = "rd-dl-intercept-";

function formatInterceptBytes(bytes) {
  if (!bytes || bytes <= 0) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val.toFixed(idx >= 2 ? 1 : 0)} ${units[idx]}`;
}

async function savePendingInterceptPrompt(notificationId, data) {
  pendingInterceptPrompts.set(notificationId, data);
  try {
    if (chrome.storage && chrome.storage.session) {
      await new Promise((res) => {
        chrome.storage.session.set({ [notificationId]: data }, () => {
          void chrome.runtime.lastError;
          res();
        });
      });
    }
  } catch (e) {}
}

async function consumePendingInterceptPrompt(notificationId) {
  let data = pendingInterceptPrompts.get(notificationId) || null;
  pendingInterceptPrompts.delete(notificationId);
  try {
    if (chrome.storage && chrome.storage.session) {
      if (!data) {
        data = await new Promise((res) => {
          chrome.storage.session.get([notificationId], (items) => {
            void chrome.runtime.lastError;
            res(items && items[notificationId] ? items[notificationId] : null);
          });
        });
      }
      chrome.storage.session.remove([notificationId], () => {
        void chrome.runtime.lastError;
      });
    }
  } catch (e) {}
  return data;
}

async function forwardInterceptedDownloadToServer(itemData) {
  const { downloadId, targetUrl, referrer, filename, sourceTitle } = itemData;
  try {
    const result = await sendToServer(targetUrl, referrer, {
      filename: filename,
      sourceUrl: referrer || targetUrl,
      sourceTitle: sourceTitle,
    });
    if (result && result.ok) {
      chrome.downloads.cancel(downloadId, () => {
        void chrome.runtime.lastError;
        chrome.downloads.erase({ id: downloadId }, () => {
          void chrome.runtime.lastError;
        });
      });
    } else {
      chrome.downloads.resume(downloadId, () => {
        void chrome.runtime.lastError;
      });
    }
  } catch (e) {
    try {
      chrome.downloads.resume(downloadId, () => {
        void chrome.runtime.lastError;
      });
    } catch (_) {}
  }
}

function resumeLocalDownload(downloadId) {
  try {
    chrome.downloads.resume(downloadId, () => {
      void chrome.runtime.lastError;
    });
  } catch (e) {}
}

function isUrlOnOwnServer(targetUrl, serverUrl) {
  try {
    const t = new URL(targetUrl);
    if (
      t.hostname === "localhost" ||
      t.hostname === "127.0.0.1" ||
      t.hostname === "::1"
    ) {
      return true;
    }
    if (serverUrl) {
      const s = new URL(/^https?:\/\//i.test(serverUrl) ? serverUrl : `http://${serverUrl}`);
      if (t.origin.toLowerCase() === s.origin.toLowerCase()) {
        return true;
      }
    }
  } catch (e) {}
  return false;
}

function extractFilenameFromDownloadItem(item, targetUrl) {
  if (item && item.filename) {
    const base = String(item.filename).replace(/\\/g, "/").split("/").pop();
    if (base) return base;
  }
  try {
    const parsed = new URL(targetUrl);
    const qFn = parsed.searchParams.get("filename") || parsed.searchParams.get("file") || "";
    if (qFn) return decodeURIComponent(qFn).trim();
    const leaf = parsed.pathname.split("/").pop() || "";
    if (leaf && leaf.includes(".")) return decodeURIComponent(leaf).trim();
  } catch (e) {}
  return "";
}

async function getInterceptConfig() {
  return new Promise((resolve) => {
    const keys = [
      "serverUrl",
      "username",
      "password",
      "interceptDownloads",
      "interceptDownloadsMode",
      "interceptDownloadsScope",
    ];
    try {
      if (chrome.storage && chrome.storage.local) {
        chrome.storage.local.get(keys, (localItems) => {
          void chrome.runtime.lastError;
          const merged = Object.assign({}, localItems || {});
          if (typeof merged.interceptDownloads !== "boolean" && chrome.storage && chrome.storage.sync) {
            chrome.storage.sync.get(
              ["interceptDownloads", "interceptDownloadsMode", "interceptDownloadsScope"],
              (syncItems) => {
                void chrome.runtime.lastError;
                resolve(Object.assign({}, syncItems || {}, merged));
              }
            );
          } else {
            resolve(merged);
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

if (chrome.notifications && chrome.notifications.onButtonClicked) {
  chrome.notifications.onButtonClicked.addListener(async (notificationId, buttonIndex) => {
    if (!notificationId || !notificationId.startsWith(INTERCEPT_PROMPT_PREFIX)) return;
    try {
      chrome.notifications.clear(notificationId, () => {
        void chrome.runtime.lastError;
      });
    } catch (e) {}

    const itemData = await consumePendingInterceptPrompt(notificationId);
    if (!itemData) return;
    if (buttonIndex === 0) {
      await forwardInterceptedDownloadToServer(itemData);
    } else {
      resumeLocalDownload(itemData.downloadId);
    }
  });
}

if (chrome.notifications && chrome.notifications.onClosed) {
  chrome.notifications.onClosed.addListener(async (notificationId) => {
    if (!notificationId || !notificationId.startsWith(INTERCEPT_PROMPT_PREFIX)) return;
    const itemData = await consumePendingInterceptPrompt(notificationId);
    if (itemData) {
      // 사용자가 알림창을 그냥 닫은 경우 로컬 다운로드를 안전하게 재개
      resumeLocalDownload(itemData.downloadId);
    }
  });
}

if (chrome.downloads && chrome.downloads.onCreated) {
  chrome.downloads.onCreated.addListener(async (downloadItem) => {
    try {
      if (!downloadItem || typeof downloadItem.id !== "number") return;
      if (interceptedDownloadIds.has(downloadItem.id)) return;
      if (downloadItem.byExtensionId === chrome.runtime.id) return;
      if (downloadItem.state && downloadItem.state !== "in_progress") return;

      const targetUrl = String(downloadItem.finalUrl || downloadItem.url || "").trim();
      if (!/^https?:\/\//i.test(targetUrl)) return;

      const cfg = await getInterceptConfig();
      if (cfg.interceptDownloads === false) return;
      if (!cfg.serverUrl) return;
      if (isUrlOnOwnServer(targetUrl, cfg.serverUrl)) return;

      // 자체 확장/앱 업데이트 zip 등은 가로채지 않음
      if (/RemoteDownloader(?:-Extension)?\.(?:zip|exe)/i.test(targetUrl)) return;

      const referrer = String(downloadItem.referrer || "").trim();
      const scope = cfg.interceptDownloadsScope === "all" ? "all" : "hosting";
      const knownSize = Math.max(
        typeof downloadItem.fileSize === "number" ? downloadItem.fileSize : -1,
        typeof downloadItem.totalBytes === "number" ? downloadItem.totalBytes : -1
      );
      if (scope !== "all") {
        const hostMatched =
          INTERCEPT_HOST_REGEX.test(targetUrl) ||
          (referrer && INTERCEPT_HOST_REGEX.test(referrer));
        const isLargeFile = knownSize >= INTERCEPT_MIN_BYTES_FALLBACK;
        if (!hostMatched && !isLargeFile) {
          return;
        }
      }

      interceptedDownloadIds.add(downloadItem.id);
      if (interceptedDownloadIds.size > 200) {
        const first = interceptedDownloadIds.values().next().value;
        interceptedDownloadIds.delete(first);
      }

      // 로컬 다운로드를 먼저 일시정지
      await new Promise((res) => {
        chrome.downloads.pause(downloadItem.id, () => {
          void chrome.runtime.lastError;
          res();
        });
      });

      const filename = extractFilenameFromDownloadItem(downloadItem, targetUrl);
      let sourceTitle = "";
      try {
        const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
        if (tabs && tabs[0] && tabs[0].title) {
          sourceTitle = tabs[0].title;
        }
      } catch (e) {}

      const itemData = {
        downloadId: downloadItem.id,
        targetUrl,
        referrer,
        filename,
        sourceTitle,
      };

      const mode = cfg.interceptDownloadsMode === "auto" ? "auto" : "confirm";
      if (mode === "auto") {
        await forwardInterceptedDownloadToServer(itemData);
        return;
      }

      // 확인 후 전송 모드: 시스템 알림창으로 사용자에게 선택 요청
      const notificationId = `${INTERCEPT_PROMPT_PREFIX}${downloadItem.id}-${Date.now()}`;
      await savePendingInterceptPrompt(notificationId, itemData);

      let displayHost = "";
      try {
        displayHost = new URL(targetUrl).hostname;
      } catch (e) {}
      const sizeLabel = formatInterceptBytes(knownSize);
      const displayName = filename || displayHost || "파일";
      const msgLine = sizeLabel ? `${displayName} (${sizeLabel})` : displayName;

      chrome.notifications.create(
        notificationId,
        {
          type: "basic",
          iconUrl: chrome.runtime.getURL("icons/icon128.png"),
          title: "🧲 원격 서버로 다운로드할까요?",
          message: `${msgLine}\n원격 서버로 보낼지, 브라우저에서 계속 받을지 선택하세요.`,
          priority: 2,
          requireInteraction: true,
          buttons: [
            { title: "🚀 원격 서버로 전송" },
            { title: "💻 브라우저로 계속 받기" },
          ],
        },
        () => {
          if (chrome.runtime.lastError) {
            // 알림 표시 불가 시 로컬 다운로드 안전 재개
            consumePendingInterceptPrompt(notificationId).catch(() => {});
            resumeLocalDownload(downloadItem.id);
          }
        }
      );
    } catch (err) {
      try {
        if (downloadItem && typeof downloadItem.id === "number") {
          resumeLocalDownload(downloadItem.id);
        }
      } catch (e) {}
    }
  });
}

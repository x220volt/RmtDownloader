/**
 * 원격 다운로더 (Remote Downloader) Chrome Extension Content Script
 * 웹페이지에서 다운로드 가능한 주소를 복사(Ctrl+C, 우클릭 링크 복사, 복사 버튼 등)할 때
 * 화면 우측 하단에 원격 다운로드 알림 토스트를 표시합니다.
 */
(() => {
  "use strict";

  if (typeof window.__rdClipboardMonitorCleanup === "function") {
    try {
      window.__rdClipboardMonitorCleanup();
    } catch (e) {}
  }

  const HOST_ELEMENT_ID = "rd-clipboard-toast-host";
  const RETRODB_CONTEXT_TTL_MS = 5 * 60 * 1000;
  const MAX_COPY_TEXT_LENGTH = 8000;
  const TOAST_AUTO_HIDE_MS = 7500;
  const RETRODB_TOAST_AUTO_HIDE_MS = 12000;
  const DUPLICATE_TOAST_COOLDOWN_MS = 3500;

  const HOSTING_PATTERNS = [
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
    { service: "TeeTeeTee", regex: /teeteetee-korean\.com\/(?:projects\/[a-zA-Z0-9_\-]+|api\/patch-releases|api\/[a-z0-9_\-]+-xdelta|downloads\/)/i },
    { service: "Hangulteo", regex: /hangulteo\.com\/[a-zA-Z0-9_\-]+/i },
  ];

  const FILE_EXT_REGEX = /\.(zip|rar|7z|tar|gz|bz2|xz|iso|bin|cue|chd|nsp|xci|nsz|apk|exe|msi|dmg|pkg|xdelta|bps|ips|ups|ppf|patch|mp4|mkv|avi|mov|webm|mp3|flac|wav|torrent)(\?.*)?$/i;
  const URL_TOKEN_REGEX = /(?:https?:\/\/[^\s<>"'`|]+|magnet:\?xt=[^\s<>"'`|]+)/gi;
  const B64_TOKEN_REGEX = /(?:[A-Za-z0-9+/_-]{16,}={0,2})/g;
  const PASSWORD_REGEX = /(?:비번|암호|비밀번호|추출\s*코드|dlkey|pwd|pw|pass|password|code)\s*[:=]\s*([^\s"'<>\n\r,;]{2,32})|(?:비번|암호|비밀번호|추출\s*코드)\s+([a-zA-Z0-9_!@#$%^&*-]{2,32})/i;

  let clipboardPromptEnabled = true;
  let hideTimer = null;
  let copyTimer = null;
  let lastPromptRawText = "";
  let lastPromptAt = 0;
  let lastShownRetroDbToastKey = "";

  function isRetroDbSite() {
    const host = (location.hostname || "").toLowerCase();
    return (
      host === "retrodb.info" ||
      host.endsWith(".retrodb.info") ||
      host === "redb.me" ||
      host.endsWith(".redb.me")
    );
  }

  function sanitizeFolderPart(str) {
    return String(str || "")
      .replace(/\s+/g, " ")
      .replace(/[\\/:*?"<>|]/g, "_")
      .trim();
  }

  function formatRetroDbSubfolder(platform, title, version, author) {
    const p = sanitizeFolderPart(platform);
    const t = sanitizeFolderPart(title);
    const vRaw = sanitizeFolderPart(version);
    const a = sanitizeFolderPart(author);
    const leafParts = [];
    if (t) {
      leafParts.push(t);
    }
    if (vRaw && vRaw !== "-") {
      const vNorm = /^v/i.test(vRaw) ? vRaw : `v${vRaw}`;
      leafParts.push(vNorm);
    }
    if (a && a !== "-") {
      leafParts.push(`(${a})`);
    }
    const leaf = leafParts.join(" ").trim();
    if (p && leaf) {
      return `${p}/${leaf}`;
    }
    return p || leaf;
  }

  function readElementText(root, selector) {
    if (!root || typeof root.querySelector !== "function") return "";
    const el = root.querySelector(selector);
    return el && el.textContent ? el.textContent.replace(/\s+/g, " ").trim() : "";
  }

  function extractRetroDbContextFromTrigger(targetNode) {
    if (!isRetroDbSite() || !targetNode || typeof targetNode.closest !== "function") {
      return null;
    }
    const goAnchor = targetNode.closest('a[data-kpgo], a[href*="/krpatch/go"]');
    if (!goAnchor) return null;

    let patchId = (goAnchor.getAttribute("data-kpgo") || "").trim();
    if (!patchId) {
      try {
        const parsedGo = new URL(goAnchor.getAttribute("href") || "", location.origin);
        patchId = (parsedGo.searchParams.get("id") || "").trim();
      } catch (e) {}
    }

    let platform = "";
    let title = "";
    let version = "";
    let author = "";

    const kpItem = goAnchor.closest(".kpItem");
    if (kpItem) {
      if (!patchId) {
        patchId = (kpItem.getAttribute("data-id") || "").trim();
      }
      platform = readElementText(kpItem, ".kpBadge");
      title = readElementText(kpItem, ".kpTitleT");
      version = readElementText(kpItem, ".kpVer");
      author = readElementText(kpItem, ".kpAuthor");
    } else {
      const kpdOther = goAnchor.closest(".kpdOther");
      const heroWatch = document.querySelector(".kpdWatch[data-id]");
      const watchId = heroWatch ? (heroWatch.getAttribute("data-id") || "").trim() : "";
      const watchPlatform = heroWatch ? (heroWatch.getAttribute("data-c") || "").trim() : "";
      const watchTitle = heroWatch ? (heroWatch.getAttribute("data-ti") || "").trim() : "";
      const watchAuthor = heroWatch ? (heroWatch.getAttribute("data-a") || "").trim() : "";

      if (kpdOther) {
        if (!patchId) {
          patchId = (kpdOther.getAttribute("data-kpd-row") || "").trim();
        }
        platform = readElementText(kpdOther, ".kpBadge") || watchPlatform || readElementText(document, ".kpdHeroCode");
        title = readElementText(kpdOther, ".kpdOtherNameT") || watchTitle;
        version = readElementText(kpdOther, ".kpdOtherVer");
        author = readElementText(kpdOther, ".kpAuthor, .kpdOtherAuthor");
        if (!author && (!watchId || !patchId || patchId === watchId || kpdOther.querySelector(".kpOldTag"))) {
          author = watchAuthor || readElementText(document, ".kpdHeroAuthor");
        }
      } else {
        if (!patchId) {
          patchId = watchId;
        }
        platform = watchPlatform || readElementText(document, ".kpdHeroCode");
        title = watchTitle || readElementText(document, ".kpdTitle").replace(/\s*한글패치\s*$/, "").trim();
        version = readElementText(document, ".kpdHeroKV b");
        author = watchAuthor || readElementText(document, ".kpdHeroAuthor");
      }
    }

    const subfolder = formatRetroDbSubfolder(platform, title, version, author);
    if (!subfolder) return null;

    return {
      subfolder: subfolder,
      platform: platform,
      title: title,
      version: version,
      author: author,
      patchId: patchId,
      retrodbUrl: location.href,
      clickedAt: Date.now(),
    };
  }

  async function getValidRetroDbContext() {
    try {
      if (!chrome.storage || !chrome.storage.local) return null;
      const items = await new Promise((resolve) =>
        chrome.storage.local.get(["pendingRetroDbContext"], (data) => {
          void chrome.runtime.lastError;
          resolve(data || {});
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

  function clearRetroDbContext() {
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

  function isRemoteDownloaderDashboard() {
    return Boolean(
      (document.getElementById("jobsList") || document.getElementById("jobsContainer")) &&
        document.getElementById("urlInput")
    );
  }

  function loadPromptSetting() {
    try {
      if (chrome.storage && chrome.storage.local) {
        chrome.storage.local.get(["clipboardCopyPrompt"], (items) => {
          void chrome.runtime.lastError;
          if (items && typeof items.clipboardCopyPrompt === "boolean") {
            clipboardPromptEnabled = items.clipboardCopyPrompt;
          } else {
            clipboardPromptEnabled = true;
          }
        });
      }
    } catch (e) {}
  }

  loadPromptSetting();

  function onStorageChanged(changes, areaName) {
    if (areaName === "local" && changes.clipboardCopyPrompt) {
      clipboardPromptEnabled = changes.clipboardCopyPrompt.newValue !== false;
    }
  }

  try {
    if (chrome.storage && chrome.storage.onChanged) {
      chrome.storage.onChanged.addListener(onStorageChanged);
    }
  } catch (e) {}

  function identifyService(url) {
    if (!url) return "";
    if (url.startsWith("magnet:?")) return "BitTorrent";
    for (const entry of HOSTING_PATTERNS) {
      if (entry.regex.test(url)) return entry.service;
    }
    if (FILE_EXT_REGEX.test(url)) return "Direct File";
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
      const service = identifyService(cleaned);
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

  function resolveAnchorHref(anchorEl) {
    if (!anchorEl) return "";
    try {
      const rawHref = anchorEl.getAttribute("href") || "";
      if (!rawHref || rawHref.startsWith("#") || /^javascript:/i.test(rawHref)) {
        return "";
      }
      const absUrl = new URL(rawHref, document.baseURI).href;
      if (/^(?:https?:\/\/|magnet:\?)/i.test(absUrl)) {
        return absUrl;
      }
    } catch (e) {}
    return "";
  }

  function findClosestAnchorHref(node) {
    let cur = node;
    while (cur && cur !== document) {
      if (cur.nodeType === 1 && cur.tagName === "A" && cur.hasAttribute("href")) {
        return resolveAnchorHref(cur);
      }
      cur = cur.parentNode;
    }
    return "";
  }

  function getSelectedCopyText(event) {
    const active = document.activeElement;
    if (active && (active.tagName === "TEXTAREA" || active.tagName === "INPUT")) {
      const start = typeof active.selectionStart === "number" ? active.selectionStart : 0;
      const end = typeof active.selectionEnd === "number" ? active.selectionEnd : 0;
      if (end > start && typeof active.value === "string") {
        const slice = active.value.slice(start, end).trim();
        if (slice) return slice;
      }
    }

    try {
      const sel = window.getSelection ? window.getSelection() : null;
      const selText = sel ? String(sel).trim() : "";

      if (selText && parseDownloadableClipboardText(selText)) {
        return selText;
      }

      if (sel && sel.rangeCount > 0) {
        const anchorHrefs = [];
        const addHref = (href) => {
          if (href && !anchorHrefs.includes(href)) {
            anchorHrefs.push(href);
          }
        };

        const range = sel.getRangeAt(0);
        const ancestorHref = findClosestAnchorHref(range.commonAncestorContainer);
        if (ancestorHref) {
          addHref(ancestorHref);
        }
        const fragment = range.cloneContents();
        if (fragment && typeof fragment.querySelectorAll === "function") {
          const anchors = fragment.querySelectorAll("a[href]");
          for (const a of anchors) {
            addHref(resolveAnchorHref(a));
          }
        }
        if (anchorHrefs.length > 0) {
          return selText ? `${anchorHrefs.join("\n")}\n${selText}` : anchorHrefs.join("\n");
        }
      }

      if (selText) return selText;
    } catch (e) {}

    try {
      if (event && event.clipboardData) {
        const clipText = (event.clipboardData.getData("text/plain") || "").trim();
        if (clipText) return clipText;
      }
    } catch (e) {}

    return "";
  }

  function removeToast() {
    if (hideTimer) {
      clearTimeout(hideTimer);
      hideTimer = null;
    }
    const existing = document.getElementById(HOST_ELEMENT_ID);
    if (existing) {
      existing.remove();
    }
  }

  function scheduleToastAutoHide(durationMs = TOAST_AUTO_HIDE_MS) {
    if (hideTimer) clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      removeToast();
    }, durationMs);
  }

  function showClipboardDownloadToast(parsed, rawText, retroCtx = null) {
    const container = document.body || document.documentElement;
    if (!container) return false;
    removeToast();

    const host = document.createElement("div");
    host.id = HOST_ELEMENT_ID;
    host.style.cssText =
      "all: initial; position: fixed; right: 20px; bottom: 20px; z-index: 2147483647; display: block !important; visibility: visible !important; opacity: 1 !important; pointer-events: auto !important;";

    const shadow = host.attachShadow({ mode: "open" });

    const styleEl = document.createElement("style");
    styleEl.textContent = `
      .rd-toast {
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Malgun Gothic", sans-serif;
        width: 332px;
        max-width: calc(100vw - 32px);
        background: rgba(15, 23, 42, 0.96);
        color: #f8fafc;
        border: 1px solid rgba(99, 102, 241, 0.45);
        border-radius: 12px;
        box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
        padding: 12px 13px;
        box-sizing: border-box;
        backdrop-filter: blur(8px);
        animation: rdSlideUp 0.2s ease-out;
      }
      @keyframes rdSlideUp {
        from { opacity: 0; transform: translateY(10px); }
        to { opacity: 1; transform: translateY(0); }
      }
      .rd-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 6px;
      }
      .rd-badges {
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
        flex-wrap: wrap;
      }
      .rd-service {
        background: rgba(99, 102, 241, 0.22);
        color: #c7d2fe;
        border: 1px solid rgba(99, 102, 241, 0.45);
        font-size: 11px;
        font-weight: 700;
        padding: 2px 7px;
        border-radius: 999px;
      }
      .rd-subbadge {
        font-size: 11px;
        color: #94a3b8;
        font-weight: 600;
      }
      .rd-pwbadge {
        background: rgba(16, 185, 129, 0.16);
        color: #6ee7b7;
        border: 1px solid rgba(16, 185, 129, 0.35);
        font-size: 10.5px;
        font-weight: 600;
        padding: 1px 6px;
        border-radius: 999px;
      }
      .rd-folderbadge {
        background: rgba(245, 158, 11, 0.16);
        color: #fcd34d;
        border: 1px solid rgba(245, 158, 11, 0.35);
        font-size: 10.5px;
        font-weight: 600;
        padding: 1px 6px;
        border-radius: 999px;
        max-width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .rd-close {
        background: transparent;
        border: none;
        color: #94a3b8;
        font-size: 16px;
        line-height: 1;
        cursor: pointer;
        padding: 2px 4px;
        border-radius: 4px;
      }
      .rd-close:hover {
        color: #f8fafc;
        background: rgba(255, 255, 255, 0.08);
      }
      .rd-title {
        font-size: 12.5px;
        font-weight: 600;
        color: #e2e8f0;
        margin-bottom: 4px;
      }
      .rd-url {
        font-size: 11px;
        color: #94a3b8;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        margin-bottom: 10px;
        background: rgba(2, 6, 23, 0.55);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 6px;
        padding: 5px 7px;
      }
      .rd-actions {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .rd-btn-dl {
        flex: 1;
        background: linear-gradient(135deg, #6366f1 0%, #4f46e5 100%);
        color: #ffffff;
        border: none;
        border-radius: 7px;
        padding: 7px 10px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        transition: filter 0.15s ease;
      }
      .rd-btn-dl:hover:not(:disabled) {
        filter: brightness(1.1);
      }
      .rd-btn-dl:disabled {
        opacity: 0.72;
        cursor: default;
      }
      .rd-btn-dl.ok {
        background: linear-gradient(135deg, #10b981 0%, #059669 100%);
      }
      .rd-btn-dl.err {
        background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);
      }
      .rd-btn-dismiss {
        background: rgba(255, 255, 255, 0.07);
        color: #cbd5e1;
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 7px;
        padding: 7px 10px;
        font-size: 12px;
        font-weight: 500;
        cursor: pointer;
      }
      .rd-btn-dismiss:hover {
        background: rgba(255, 255, 255, 0.14);
        color: #ffffff;
      }
    `;

    const card = document.createElement("div");
    card.className = "rd-toast";

    const head = document.createElement("div");
    head.className = "rd-head";

    const badges = document.createElement("div");
    badges.className = "rd-badges";

    const svcBadge = document.createElement("span");
    svcBadge.className = "rd-service";
    svcBadge.textContent = parsed.hasBase64 && parsed.service !== "Base64" ? `${parsed.service} (Base64)` : parsed.service;
    badges.appendChild(svcBadge);

    if (parsed.urls.length > 1) {
      const cntBadge = document.createElement("span");
      cntBadge.className = "rd-subbadge";
      cntBadge.textContent = `총 ${parsed.urls.length}개 링크`;
      badges.appendChild(cntBadge);
    }

    if (parsed.password) {
      const pwBadge = document.createElement("span");
      pwBadge.className = "rd-pwbadge";
      pwBadge.textContent = "🔑 암호 포함";
      badges.appendChild(pwBadge);
    }

    if (retroCtx && retroCtx.subfolder) {
      const folderBadge = document.createElement("span");
      folderBadge.className = "rd-folderbadge";
      folderBadge.textContent = `📁 ${retroCtx.subfolder}`;
      folderBadge.title = `저장 폴더: ${retroCtx.subfolder}`;
      badges.appendChild(folderBadge);
    }

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "rd-close";
    closeBtn.title = "닫기";
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", removeToast);

    head.appendChild(badges);
    head.appendChild(closeBtn);

    const titleEl = document.createElement("div");
    titleEl.className = "rd-title";
    titleEl.textContent = "복사한 주소를 원격 다운로더로 보낼까요?";

    const urlEl = document.createElement("div");
    urlEl.className = "rd-url";
    urlEl.textContent = parsed.urls.length > 1 ? `${parsed.urls[0]} (+${parsed.urls.length - 1}개)` : parsed.urls[0];
    urlEl.title = parsed.urls.join("\n");

    const actions = document.createElement("div");
    actions.className = "rd-actions";

    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "rd-btn-dl";
    dlBtn.textContent = "📥 원격 다운로드";

    const dismissBtn = document.createElement("button");
    dismissBtn.type = "button";
    dismissBtn.className = "rd-btn-dismiss";
    dismissBtn.textContent = "닫기";
    dismissBtn.addEventListener("click", removeToast);

    dlBtn.addEventListener("click", () => {
      if (hideTimer) {
        clearTimeout(hideTimer);
        hideTimer = null;
      }
      dlBtn.disabled = true;
      dismissBtn.disabled = true;
      dlBtn.textContent = "⏳ 서버로 전송 중...";

      try {
        chrome.runtime.sendMessage(
          {
            action: "sendUrl",
            url: parsed.urls.join("\n"),
            subfolder: retroCtx && retroCtx.subfolder ? retroCtx.subfolder : "",
            password: parsed.password || "",
            referer: location.href,
            sourceTitle: (retroCtx && retroCtx.subfolder) || document.title || "",
            sourceUrl: location.href,
            rawClipboardText: rawText,
          },
          (response) => {
            if (chrome.runtime.lastError || !response || !response.ok) {
              dlBtn.className = "rd-btn-dl err";
              dlBtn.textContent = "❌ 전송 실패 (팝업 설정 확인)";
              dlBtn.disabled = false;
              dismissBtn.disabled = false;
              scheduleToastAutoHide();
              return;
            }
            const count = response.count || parsed.urls.length || 1;
            if (retroCtx) {
              clearRetroDbContext();
            }
            dlBtn.className = "rd-btn-dl ok";
            dlBtn.textContent = `✓ ${count}개 작업 전송 완료!`;
            setTimeout(() => {
              removeToast();
            }, 500);
          }
        );
      } catch (err) {
        dlBtn.className = "rd-btn-dl err";
        dlBtn.textContent = "❌ 확장 프로그램 연결 오류";
        dlBtn.disabled = false;
        dismissBtn.disabled = false;
        scheduleToastAutoHide();
      }
    });

    actions.appendChild(dlBtn);
    actions.appendChild(dismissBtn);

    card.appendChild(head);
    card.appendChild(titleEl);
    card.appendChild(urlEl);
    card.appendChild(actions);

    card.addEventListener("mouseenter", () => {
      if (hideTimer) {
        clearTimeout(hideTimer);
        hideTimer = null;
      }
    });
    card.addEventListener("mouseleave", () => {
      if (!dlBtn.disabled) {
        scheduleToastAutoHide();
      }
    });

    shadow.appendChild(styleEl);
    shadow.appendChild(card);
    container.appendChild(host);
    scheduleToastAutoHide();
    return true;
  }

  function showRetroDbArrivalToast(ctx, allowAutoSend = true) {
    if (!ctx || !ctx.subfolder) return false;
    const container = document.body || document.documentElement;
    if (!container) return false;
    removeToast();

    function scheduleRetroDbAutoHide(durationMs = RETRODB_TOAST_AUTO_HIDE_MS) {
      if (hideTimer) clearTimeout(hideTimer);
      hideTimer = setTimeout(() => {
        clearRetroDbContext();
        removeToast();
      }, durationMs);
    }

    const host = document.createElement("div");
    host.id = HOST_ELEMENT_ID;
    host.style.cssText =
      "all: initial; position: fixed; right: 20px; bottom: 20px; z-index: 2147483647; display: block !important; visibility: visible !important; opacity: 1 !important; pointer-events: auto !important;";

    const shadow = host.attachShadow({ mode: "open" });

    const styleEl = document.createElement("style");
    styleEl.textContent = `
      .rd-toast {
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Malgun Gothic", sans-serif;
        width: 348px;
        max-width: calc(100vw - 32px);
        background: rgba(15, 23, 42, 0.96);
        color: #f8fafc;
        border: 1px solid rgba(245, 158, 11, 0.5);
        border-radius: 12px;
        box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
        padding: 12px 13px;
        box-sizing: border-box;
        backdrop-filter: blur(8px);
        animation: rdSlideUp 0.2s ease-out;
      }
      @keyframes rdSlideUp {
        from { opacity: 0; transform: translateY(10px); }
        to { opacity: 1; transform: translateY(0); }
      }
      .rd-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 6px;
      }
      .rd-service {
        background: rgba(245, 158, 11, 0.2);
        color: #fcd34d;
        border: 1px solid rgba(245, 158, 11, 0.45);
        font-size: 11px;
        font-weight: 700;
        padding: 2px 8px;
        border-radius: 999px;
      }
      .rd-close {
        background: transparent;
        border: none;
        color: #94a3b8;
        font-size: 16px;
        line-height: 1;
        cursor: pointer;
        padding: 2px 4px;
        border-radius: 4px;
      }
      .rd-close:hover {
        color: #f8fafc;
        background: rgba(255, 255, 255, 0.08);
      }
      .rd-folder {
        font-size: 12.5px;
        font-weight: 700;
        color: #fef3c7;
        margin-bottom: 4px;
        word-break: break-all;
      }
      .rd-url {
        font-size: 11px;
        color: #94a3b8;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        margin-bottom: 10px;
        background: rgba(2, 6, 23, 0.55);
        border: 1px solid rgba(148, 163, 184, 0.18);
        border-radius: 6px;
        padding: 5px 7px;
      }
      .rd-actions {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .rd-btn-dl {
        flex: 1;
        background: linear-gradient(135deg, #6366f1 0%, #4f46e5 100%);
        color: #ffffff;
        border: none;
        border-radius: 7px;
        padding: 7px 10px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        transition: filter 0.15s ease;
      }
      .rd-btn-dl:hover:not(:disabled) {
        filter: brightness(1.1);
      }
      .rd-btn-dl:disabled {
        opacity: 0.72;
        cursor: default;
      }
      .rd-btn-dl.ok {
        background: linear-gradient(135deg, #10b981 0%, #059669 100%);
      }
      .rd-btn-dl.err {
        background: linear-gradient(135deg, #ef4444 0%, #dc2626 100%);
      }
      .rd-btn-dismiss {
        background: rgba(255, 255, 255, 0.07);
        color: #cbd5e1;
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 7px;
        padding: 7px 10px;
        font-size: 12px;
        font-weight: 500;
        cursor: pointer;
      }
      .rd-btn-dismiss:hover {
        background: rgba(255, 255, 255, 0.14);
        color: #ffffff;
      }
    `;

    const card = document.createElement("div");
    card.className = "rd-toast";

    const head = document.createElement("div");
    head.className = "rd-head";

    const badge = document.createElement("span");
    badge.className = "rd-service";
    badge.textContent = "RetroDB 한글패치";

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "rd-close";
    closeBtn.title = "닫기";
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", () => {
      clearRetroDbContext();
      removeToast();
    });

    head.appendChild(badge);
    head.appendChild(closeBtn);

    const folderEl = document.createElement("div");
    folderEl.className = "rd-folder";
    folderEl.textContent = `📁 ${ctx.subfolder}`;

    const urlEl = document.createElement("div");
    urlEl.className = "rd-url";
    urlEl.textContent = location.href;
    urlEl.title = location.href;

    const actions = document.createElement("div");
    actions.className = "rd-actions";

    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "rd-btn-dl";
    dlBtn.textContent = "📥 이 폴더로 현재 페이지 다운로드";

    const dismissBtn = document.createElement("button");
    dismissBtn.type = "button";
    dismissBtn.className = "rd-btn-dismiss";
    dismissBtn.textContent = "닫기";
    dismissBtn.addEventListener("click", () => {
      clearRetroDbContext();
      removeToast();
    });

    dlBtn.addEventListener("click", () => {
      clearRetroDbContext();
      if (hideTimer) {
        clearTimeout(hideTimer);
        hideTimer = null;
      }
      dlBtn.disabled = true;
      dismissBtn.disabled = true;
      dlBtn.textContent = "⏳ 서버로 전송 중...";

      try {
        let activePageHtml = "";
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
          if (bodyClone) {
            bodyClone.querySelectorAll("style, svg, noscript, iframe, #rd-toast-container").forEach((el) => el.remove());
            let bodyHtml = bodyClone.innerHTML || "";
            if (bodyHtml.length > 450000) {
              bodyClone.querySelectorAll("script").forEach((el) => el.remove());
              bodyHtml = bodyClone.innerHTML || "";
            }
            if (bodyHtml.length > 500000) {
              bodyHtml = bodyHtml.slice(0, 500000);
            }
            activePageHtml = `<!doctype html><html><head><title>${title.replace(/</g, "&lt;")}</title></head><body>${bodyHtml}</body></html>`;
          }
        } catch (e) {}

        chrome.runtime.sendMessage(
          {
            action: "sendUrl",
            url: location.href,
            subfolder: ctx.subfolder,
            referer: location.href,
            sourceTitle: ctx.subfolder,
            sourceUrl: location.href,
            pageHtml: activePageHtml,
          },
          (response) => {
            clearRetroDbContext();
            if (chrome.runtime.lastError || !response || !response.ok) {
              dlBtn.className = "rd-btn-dl err";
              dlBtn.textContent = "❌ 전송 실패 (팝업 설정 확인)";
              dlBtn.disabled = false;
              dismissBtn.disabled = false;
              scheduleRetroDbAutoHide(RETRODB_TOAST_AUTO_HIDE_MS);
              return;
            }
            const count = response.count || 1;
            dlBtn.className = "rd-btn-dl ok";
            dlBtn.textContent = `✓ ${count}개 작업 전송 완료!`;
            setTimeout(() => {
              removeToast();
            }, 500);
          }
        );
      } catch (err) {
        clearRetroDbContext();
        dlBtn.className = "rd-btn-dl err";
        dlBtn.textContent = "❌ 확장 프로그램 연결 오류";
        dlBtn.disabled = false;
        dismissBtn.disabled = false;
        scheduleRetroDbAutoHide(RETRODB_TOAST_AUTO_HIDE_MS);
      }
    });

    actions.appendChild(dlBtn);
    actions.appendChild(dismissBtn);

    card.appendChild(head);
    card.appendChild(folderEl);
    card.appendChild(urlEl);
    card.appendChild(actions);

    card.addEventListener("mouseenter", () => {
      if (hideTimer) {
        clearTimeout(hideTimer);
        hideTimer = null;
      }
    });
    card.addEventListener("mouseleave", () => {
      if (!dlBtn.disabled) {
        scheduleRetroDbAutoHide(RETRODB_TOAST_AUTO_HIDE_MS);
      }
    });

    shadow.appendChild(styleEl);
    shadow.appendChild(card);
    container.appendChild(host);
    scheduleRetroDbAutoHide(RETRODB_TOAST_AUTO_HIDE_MS);

    // 설정에서 "배포처 페이지 도착 시 자동 전송"이 켜져 있고, 실제 배포처 이동 탭인 경우에만 0.6초 후 자동 전송
    if (allowAutoSend) {
      try {
        if (chrome.storage && chrome.storage.local) {
          chrome.storage.local.get(["autoSendOnArrival"], (items) => {
            if (!chrome.runtime.lastError && items && items.autoSendOnArrival === true) {
              if (!dlBtn.disabled && host.isConnected) {
                dlBtn.textContent = "⚡ 자동 전송 준비 중...";
                setTimeout(() => {
                  if (!dlBtn.disabled && host.isConnected) {
                    dlBtn.click();
                  }
                }, 600);
              }
            }
          });
        }
      } catch (e) {}
    }

    return true;
  }

  async function checkPendingRetroDbArrival() {
    if (isRetroDbSite() || isRemoteDownloaderDashboard()) {
      return;
    }
    if (!/^https?:\/\//i.test(location.href || "")) {
      return;
    }
    if (!chrome.runtime || !chrome.runtime.sendMessage) {
      return;
    }
    const checkRes = await new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(
          { action: "checkRetroDbArrivalTab", referrer: document.referrer || "" },
          (res) => {
            void chrome.runtime.lastError;
            resolve(res || null);
          }
        );
      } catch (e) {
        resolve(null);
      }
    });
    if (!checkRes || !checkRes.valid || !checkRes.ctx || !checkRes.ctx.subfolder) {
      return;
    }
    const ctx = checkRes.ctx;
    const dedupKey = `${ctx.clickedAt}|${location.href}`;
    if (dedupKey === lastShownRetroDbToastKey) {
      return;
    }
    lastShownRetroDbToastKey = dedupKey;
    showRetroDbArrivalToast(ctx, checkRes.allowAutoSend === true);
  }

  async function triggerToastForClipboardText(rawText) {
    if (!clipboardPromptEnabled) {
      return { ok: false, reason: "disabled" };
    }
    if (isRemoteDownloaderDashboard()) {
      return { ok: false, reason: "dashboard" };
    }

    const text = (rawText || "").trim();
    if (!text || text.length > MAX_COPY_TEXT_LENGTH) {
      return { ok: false, reason: "empty" };
    }

    const now = Date.now();
    if (text === lastPromptRawText && now - lastPromptAt < DUPLICATE_TOAST_COOLDOWN_MS) {
      return { ok: true, reason: "deduped" };
    }

    const parsed = parseDownloadableClipboardText(text);
    if (!parsed) {
      return { ok: false, reason: "unsupported" };
    }

    lastPromptRawText = text;
    lastPromptAt = now;
    const retroCtx = isRetroDbSite() ? null : await getValidRetroDbContext();
    const shown = showClipboardDownloadToast(parsed, text, retroCtx);
    return { ok: shown, reason: shown ? "shown" : "no_container" };
  }

  function onCopyEvent(event) {
    if (isRemoteDownloaderDashboard()) return;

    const rawText = getSelectedCopyText(event);
    if (!rawText) return;

    const parsed = parseDownloadableClipboardText(rawText);
    if (!parsed) return;

    try {
      if (chrome.storage && chrome.storage.local) {
        chrome.storage.local.set(
          {
            lastCopiedClipboardText: rawText,
            lastCopiedClipboardAt: Date.now(),
          },
          () => {
            void chrome.runtime.lastError;
          }
        );
      }
    } catch (e) {}

    if (!clipboardPromptEnabled) return;

    if (copyTimer) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      copyTimer = null;
      triggerToastForClipboardText(rawText);
    }, 60);
  }

  function captureRetroDbContextFromEvent(event) {
    if (!isRetroDbSite()) return;
    if (event && event.type === "auxclick" && event.button !== 1) return;
    const ctx = extractRetroDbContextFromTrigger(event ? event.target : null);
    if (!ctx || !ctx.subfolder) return;
    try {
      if (chrome.storage && chrome.storage.local) {
        chrome.storage.local.set({ pendingRetroDbContext: ctx }, () => {
          void chrome.runtime.lastError;
        });
      }
    } catch (e) {}
    try {
      chrome.runtime.sendMessage({ action: "saveRetroDbContext", context: ctx }, () => {
        void chrome.runtime.lastError;
      });
    } catch (e) {}
  }

  function onClickEvent(event) {
    captureRetroDbContextFromEvent(event);
  }

  function onAuxClickEvent(event) {
    captureRetroDbContextFromEvent(event);
  }

  function onRuntimeMessage(request, _sender, sendResponse) {
    if (!request || request.action !== "showClipboardToast") {
      return false;
    }
    triggerToastForClipboardText(request.rawText || "")
      .then((result) => sendResponse(result))
      .catch(() => sendResponse({ ok: false, reason: "error" }));
    return true;
  }

  document.addEventListener("copy", onCopyEvent, true);
  document.addEventListener("click", onClickEvent, true);
  document.addEventListener("auxclick", onAuxClickEvent, true);

  checkPendingRetroDbArrival();

  function getToastContainer() {
    let container = document.getElementById("rd-toast-container");
    if (!container) {
      const root = document.body || document.documentElement;
      if (!root) return null;
      container = document.createElement("div");
      container.id = "rd-toast-container";
      container.style.cssText =
        "all: initial; position: fixed; right: 20px; bottom: 20px; z-index: 2147483647; display: flex; flex-direction: column; gap: 10px; align-items: flex-end; pointer-events: none;";
      root.appendChild(container);
    }
    return container;
  }

  // 자동화 감시에 등록된 게시판 방문 시 자동으로 새 글 스캔 플로팅 팝업 표시
  async function checkAndShowWatcherBoardPopup() {
    if (isRemoteDownloaderDashboard() || !/^https?:\/\//i.test(location.href || "")) {
      return;
    }
    if (!chrome.runtime || !chrome.runtime.sendMessage) return;

    const matchRes = await new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(
          { action: "matchWatcherBoard", url: location.href },
          (res) => {
            void chrome.runtime.lastError;
            resolve(res || null);
          }
        );
      } catch (e) {
        resolve(null);
      }
    });

    if (!matchRes || !matchRes.matched || !matchRes.plugin) return;
    const plugin = matchRes.plugin;

    let boardHtml = "";
    try {
      const clone = document.body ? document.body.cloneNode(true) : null;
      if (clone) {
        clone.querySelectorAll("style, svg, script, noscript, iframe, #rd-toast-container").forEach((el) => el.remove());
        boardHtml = `<!doctype html><html><head><title>${(document.title || "").replace(/</g, "&lt;")}</title></head><body>${clone.innerHTML.slice(0, 780000)}</body></html>`;
      }
    } catch (e) {}
    if (!boardHtml) return;

    const scanRes = await new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(
          {
            action: "scanWatcherBoardPage",
            url: location.href,
            pageHtml: boardHtml,
            pluginId: plugin.id,
          },
          (res) => {
            void chrome.runtime.lastError;
            resolve(res || null);
          }
        );
      } catch (e) {
        resolve(null);
      }
    });

    if (!scanRes || !scanRes.ok) return;
    const posts = Array.isArray(scanRes.new_posts) ? scanRes.new_posts : [];
    const container = getToastContainer();
    if (!container) return;

    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });

    if (posts.length === 0) {
      const mini = document.createElement("div");
      mini.style.cssText =
        "pointer-events:auto;background:#0f172a;color:#94a3b8;border:1px solid #334155;border-radius:10px;padding:10px 14px;font-family:sans-serif;font-size:12px;box-shadow:0 8px 24px rgba(0,0,0,0.4);max-width:340px;";
      mini.textContent = `✅ [${plugin.name}] 새 글 없음 (기존 ${scanRes.seen_count || 0} · 제외 ${scanRes.filtered_count || 0})`;
      shadow.appendChild(mini);
      container.appendChild(host);
      setTimeout(() => { if (host.isConnected) host.remove(); }, 2500);
      return;
    }

    const card = document.createElement("div");
    card.style.cssText =
      "pointer-events:auto;background:#0f172a;color:#f1f5f9;border:1px solid #38bdf8;border-radius:12px;padding:13px 14px;font-family:sans-serif;font-size:12.5px;box-shadow:0 12px 32px rgba(0,0,0,0.55);width:360px;max-width:92vw;";

    const head = document.createElement("div");
    head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;";
    const titleSpan = document.createElement("div");
    titleSpan.style.cssText = "font-weight:700;color:#7dd3fc;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
    titleSpan.textContent = `📋 ${plugin.name}`;
    const countBadge = document.createElement("span");
    countBadge.style.cssText = "background:rgba(56,189,248,0.18);color:#7dd3fc;border:1px solid rgba(56,189,248,0.4);border-radius:999px;padding:1px 8px;font-size:11px;font-weight:700;flex-shrink:0;";
    countBadge.textContent = `새 글 ${posts.length}건`;
    head.appendChild(titleSpan);
    head.appendChild(countBadge);

    const sub = document.createElement("div");
    sub.style.cssText = "font-size:11px;color:#94a3b8;margin-bottom:8px;";
    sub.textContent = `기존 ${scanRes.seen_count || 0}건 · 필터 제외 ${scanRes.filtered_count || 0}건`;

    const listBox = document.createElement("div");
    listBox.style.cssText =
      "max-height:210px;overflow-y:auto;display:flex;flex-direction:column;gap:5px;margin-bottom:10px;padding-right:2px;";

    const checkboxes = [];
    posts.forEach((p, idx) => {
      const row = document.createElement("label");
      row.style.cssText =
        "display:flex;align-items:flex-start;gap:7px;padding:6px 8px;background:rgba(30,41,59,0.75);border:1px solid rgba(51,65,85,0.8);border-radius:7px;cursor:pointer;line-height:1.35;";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = true;
      cb.dataset.idx = String(idx);
      cb.style.cssText = "margin-top:2px;accent-color:#38bdf8;flex-shrink:0;";
      const txt = document.createElement("span");
      txt.style.cssText = "font-size:12px;color:#e2e8f0;word-break:break-word;";
      const catPrefix = p.category ? `[${p.category}] ` : "";
      txt.textContent = `${catPrefix}${p.title || p.url}`;
      row.appendChild(cb);
      row.appendChild(txt);
      listBox.appendChild(row);
      checkboxes.push(cb);
    });

    const actions = document.createElement("div");
    actions.style.cssText = "display:flex;gap:8px;";

    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.style.cssText =
      "flex:1;background:#0284c7;color:#fff;border:none;border-radius:8px;padding:8px 10px;font-size:12.5px;font-weight:700;cursor:pointer;";

    const updateBtnLabel = () => {
      const cnt = checkboxes.filter((c) => c.checked).length;
      dlBtn.textContent = `📥 선택한 ${cnt}건 감시 스캔`;
      dlBtn.disabled = cnt === 0;
      dlBtn.style.opacity = cnt === 0 ? "0.5" : "1";
    };
    checkboxes.forEach((cb) => cb.addEventListener("change", updateBtnLabel));
    updateBtnLabel();

    let isRunning = false;
    let cancelRequested = false;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.textContent = "닫기";
    closeBtn.style.cssText =
      "background:#334155;color:#e2e8f0;border:none;border-radius:8px;padding:8px 12px;font-size:12px;cursor:pointer;";
    closeBtn.addEventListener("click", () => {
      if (isRunning) {
        cancelRequested = true;
        closeBtn.textContent = "중지 중...";
        closeBtn.disabled = true;
      } else {
        host.remove();
      }
    });

    dlBtn.addEventListener("click", async () => {
      const selected = checkboxes
        .filter((c) => c.checked)
        .map((c) => posts[parseInt(c.dataset.idx, 10)])
        .filter(Boolean)
        .reverse();
      if (selected.length === 0) return;

      isRunning = true;
      cancelRequested = false;
      dlBtn.disabled = true;
      closeBtn.textContent = "중지";
      let processedCount = 0;
      let addedDownloads = 0;
      let noLinkCount = 0;
      let dupCount = 0;
      let errCount = 0;

      for (let i = 0; i < selected.length; i++) {
        if (cancelRequested) break;
        const p = selected[i];
        dlBtn.textContent = `⏳ 스캔 중 (${i + 1}/${selected.length}) · 추가 ${addedDownloads}`;
        if (i > 0) {
          await new Promise((r) => setTimeout(r, 450));
          if (cancelRequested) break;
        }
        let postHtml = "";
        try {
          const resp = await fetch(p.url, { credentials: "include" });
          if (resp.ok) {
            postHtml = (await resp.text()).slice(0, 600000);
          }
        } catch (e) {}

        if (!postHtml) {
          errCount++;
          continue;
        }

        const procRes = await new Promise((resolve) => {
          try {
            chrome.runtime.sendMessage(
              {
                action: "processWatcherPost",
                pluginId: plugin.id,
                url: p.url,
                id: p.id || "",
                title: p.title || p.url,
                category: p.category || "",
                post_time: p.post_time || "",
                pageHtml: postHtml,
              },
              (r) => {
                void chrome.runtime.lastError;
                resolve(r || null);
              }
            );
          } catch (e) {
            resolve(null);
          }
        });
        if (procRes && procRes.ok) {
          processedCount++;
          if (procRes.status === "no_links" || procRes.status === "no_link") {
            noLinkCount++;
          } else if (procRes.status === "duplicate") {
            dupCount++;
          } else {
            addedDownloads += Number(procRes.downloads_added || 0);
          }
        } else {
          errCount++;
        }
      }

      isRunning = false;
      closeBtn.disabled = false;
      closeBtn.textContent = "닫기";
      dlBtn.style.background = cancelRequested ? "#b45309" : "#059669";
      const summaryParts = [`추가 ${addedDownloads}건`, `일반 ${noLinkCount}건`];
      if (dupCount > 0) summaryParts.push(`중복 ${dupCount}건`);
      if (errCount > 0) summaryParts.push(`오류 ${errCount}건`);
      dlBtn.textContent = `${cancelRequested ? "⏹ 중지됨" : "✓ 완료"} (${processedCount}/${selected.length}) · ${summaryParts.join(" · ")}`;
      if (!cancelRequested) {
        setTimeout(() => {
          if (host.isConnected) host.remove();
        }, 1500);
      }
    });

    actions.appendChild(dlBtn);
    actions.appendChild(closeBtn);
    card.appendChild(head);
    card.appendChild(sub);
    card.appendChild(listBox);
    card.appendChild(actions);
    shadow.appendChild(card);
    container.appendChild(host);
  }

  setTimeout(() => {
    checkAndShowWatcherBoardPopup().catch(() => {});
  }, 700);

  // 백그라운드에서 자동 전송된 작업이 실패해 탭이 유지된 경우 경고 토스트 표시
  try {
    if (chrome.runtime && chrome.runtime.onMessage) {
      chrome.runtime.onMessage.addListener((msg) => {
        if (!msg || msg.action !== "rdAutoSendFailed") return;
        const container = getToastContainer();
        if (!container) return;
        const warnHost = document.createElement("div");
        const shadow = warnHost.attachShadow({ mode: "open" });
        const box = document.createElement("div");
        box.style.cssText =
          "pointer-events:auto;background:#1e1b18;color:#fde68a;border:1px solid #f59e0b;border-radius:10px;padding:12px 14px;font-family:sans-serif;font-size:12.5px;box-shadow:0 8px 24px rgba(0,0,0,0.45);max-width:340px;line-height:1.45;";
        const titleEl = document.createElement("div");
        titleEl.style.cssText = "font-weight:700;margin-bottom:4px;color:#fbbf24;";
        titleEl.textContent = "⚠️ 자동 다운로드 실패 (탭 유지됨)";
        const msgEl = document.createElement("div");
        msgEl.style.cssText = "color:#e5e7eb;font-size:12px;margin-bottom:8px;word-break:break-word;";
        msgEl.textContent = (msg.error || "페이지에서 직접 다운로드 링크를 확인해 주세요.").slice(0, 140);
        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.textContent = "확인";
        closeBtn.style.cssText =
          "background:#374151;color:#fff;border:none;border-radius:6px;padding:4px 10px;font-size:11.5px;cursor:pointer;";
        closeBtn.addEventListener("click", () => warnHost.remove());
        box.appendChild(titleEl);
        box.appendChild(msgEl);
        box.appendChild(closeBtn);
        shadow.appendChild(box);
        container.appendChild(warnHost);
        setTimeout(() => { if (warnHost.isConnected) warnHost.remove(); }, 15000);
      });
    }
  } catch (e) {}

  try {
    if (chrome.runtime && chrome.runtime.onMessage) {
      chrome.runtime.onMessage.addListener(onRuntimeMessage);
    }
  } catch (e) {}

  window.__rdClipboardMonitorCleanup = () => {
    document.removeEventListener("copy", onCopyEvent, true);
    document.removeEventListener("click", onClickEvent, true);
    document.removeEventListener("auxclick", onAuxClickEvent, true);
    try {
      if (chrome.storage && chrome.storage.onChanged) {
        chrome.storage.onChanged.removeListener(onStorageChanged);
      }
    } catch (e) {}
    try {
      if (chrome.runtime && chrome.runtime.onMessage) {
        chrome.runtime.onMessage.removeListener(onRuntimeMessage);
      }
    } catch (e) {}
    if (copyTimer) {
      clearTimeout(copyTimer);
      copyTimer = null;
    }
    removeToast();
  };
})();

/**
 * 원격 다운로더 (Remote Downloader) 프론트엔드 스크립트
 * SSE 실시간 스트리밍 & 반응형 작업 관리
 */

// 전역 상태
let jobsMap = new Map();
let currentTab = 'active'; // 'active', 'completed', 'all'
let currentSourceFilter = 'all'; // 'all', 'auto', 'manual'
let currentJobSearch = '';
let currentPage = 1;
let pageSize = 10;
let sseSource = null;
let serverInfo = null;

// DOM 요소 참조
const urlInput = document.getElementById('urlInput');
const pasteBtn = document.getElementById('pasteBtn');
const torrentFileBtn = document.getElementById('torrentFileBtn');
const torrentFileInput = document.getElementById('torrentFileInput');
const downloadForm = document.getElementById('downloadForm');
const submitBtn = document.getElementById('submitBtn');
const jobsList = document.getElementById('jobsList');
const emptyState = document.getElementById('emptyState');
const downloadDirText = document.getElementById('downloadDirText');
const jobsPaginationWrapper = document.getElementById('jobsPaginationWrapper');
const paginationInfo = document.getElementById('paginationInfo');
const paginationControls = document.getElementById('paginationControls');
const pageSizeSelect = document.getElementById('pageSizeSelect');

// 통계 요소
const statSpeed = document.getElementById('statSpeed');
const statActive = document.getElementById('statActive');
const statCompleted = document.getElementById('statCompleted');
const activeCountBadge = document.getElementById('activeCountBadge');
const completedCountBadge = document.getElementById('completedCountBadge');
const failedCountBadge = document.getElementById('failedCountBadge');
const allCountBadge = document.getElementById('allCountBadge');
const clearCompletedBtn = document.getElementById('clearCompletedBtn');
const clearFailedBtn = document.getElementById('clearFailedBtn');

// 모달 요소

const settingsModal = document.getElementById('settingsModal');
const settingsBtn = document.getElementById('settingsBtn');
const closeSettingsModal = document.getElementById('closeSettingsModal');
const cancelSettingsBtn = document.getElementById('cancelSettingsBtn');
const settingsForm = document.getElementById('settingsForm');
const settingDownloadDir = document.getElementById('settingDownloadDir');
const settingPort = document.getElementById('settingPort');
const settingMaxWorkers = document.getElementById('settingMaxWorkers');
const settingGofileToken = document.getElementById('settingGofileToken');
const settingTeraboxCookie = document.getElementById('settingTeraboxCookie');
const settingNaverCafeCookie = document.getElementById('settingNaverCafeCookie');
const toastContainer = document.getElementById('toastContainer');

// ==========================================
// 1. 초기화 및 서버 정보 불러오기
// ==========================================
let registeredAddons = [];

document.addEventListener('DOMContentLoaded', () => {
  initServerInfo();
  initAddons();
  initSSE();
  initTabs();
  initEvents();
  initGdriveOauthEvents();
  checkAppUpdate();
});

window.addEventListener('pagehide', () => {
  if (sseSource) {
    try {
      sseSource.close();
    } catch (e) {}
    sseSource = null;
  }
});

async function initAddons() {
  try {
    const res = await fetch('/api/addons');
    if (res.ok) {
      const data = await res.json();
      if (data && Array.isArray(data.addons)) {
        registeredAddons = data.addons;
      }
    }
  } catch (err) {
    console.debug('애드온 매니페스트 로드 생략:', err);
  }
}

function updateStorageUI(storage) {
  if (!storage) return;
  const storageFreeText = document.getElementById('storageFreeText');
  const storageTotalText = document.getElementById('storageTotalText');
  const storageFolderText = document.getElementById('storageFolderText');
  const storageFileCountText = document.getElementById('storageFileCountText');
  const storageMeterFill = document.getElementById('storageMeterFill');
  const storagePercentText = document.getElementById('storagePercentText');

  if (storageFreeText) {
    storageFreeText.textContent = formatBytes(storage.disk_free);
  }
  if (storageTotalText) {
    storageTotalText.textContent = `/ 전체 ${formatBytes(storage.disk_total)}`;
  }
  if (storageFolderText) {
    storageFolderText.textContent = formatBytes(storage.folder_size);
  }
  if (storageFileCountText) {
    storageFileCountText.textContent = `(${storage.file_count || 0}개)`;
  }
  if (storageMeterFill) {
    const pct = Math.min(100, Math.max(0, storage.disk_percent || 0));
    storageMeterFill.style.width = pct + '%';
    storageMeterFill.classList.remove('warning', 'danger');
    if (pct >= 90) {
      storageMeterFill.classList.add('danger');
    } else if (pct >= 75) {
      storageMeterFill.classList.add('warning');
    }
  }
  if (storagePercentText) {
    storagePercentText.textContent = `${storage.disk_percent || 0}%`;
  }
}

async function refreshStorageInfo(force = false) {
  try {
    const res = await fetch(`/api/server/storage${force ? '?refresh=1' : ''}`);
    if (res.ok) {
      const data = await res.json();
      updateStorageUI(data);
    }
  } catch (err) {
    console.warn('저장소 정보 갱신 실패:', err);
  }
}

async function initServerInfo() {
  try {
    const res = await fetch('/api/info');
    if (res.ok) {
      serverInfo = await res.json();
      if (downloadDirText) {
        downloadDirText.textContent = serverInfo.download_dir || '다운로드 폴더';
      }
      if (serverInfo.storage) {
        updateStorageUI(serverInfo.storage);
      }
      const teraboxPwdInput = document.getElementById('teraboxPwdInput');
      if (teraboxPwdInput) {
        teraboxPwdInput.placeholder = '공유 암호 (비워두면 등록 암호 자동 시도)';
      }
      if (serverInfo.username) {
        const currentUsernameText = document.getElementById('currentUsernameText');
        if (currentUsernameText) currentUsernameText.textContent = serverInfo.username;
      }

    }
  } catch (err) {
    console.warn('서버 정보 로드 실패:', err);
  }
}

// ==========================================
// 2. Server-Sent Events (SSE) 실시간 연동
// ==========================================
function initSSE() {
  if (sseSource) {
    sseSource.close();
  }

  sseSource = new EventSource('/api/events');

  sseSource.onmessage = (event) => {
    try {
      const payload = JSON.parse(event.data);
      handleServerEvent(payload);
    } catch (err) {
      console.error('SSE 메시지 파싱 오류:', err);
    }
  };

  sseSource.onerror = () => {
    const statusPill = document.getElementById('serverStatusBadge');
    if (statusPill) {
      statusPill.innerHTML = '<span class="status-dot" style="background:#ef4444"></span><span class="status-text">재연결 중...</span>';
    }
  };

  sseSource.onopen = () => {
    const statusPill = document.getElementById('serverStatusBadge');
    if (statusPill) {
      statusPill.innerHTML = '<span class="status-dot pulse"></span><span class="status-text">서버 연결됨</span>';
    }
  };
}

window.addEventListener('pagehide', () => {
  if (sseSource) {
    try { sseSource.close(); } catch (e) {}
    sseSource = null;
  }
});

function handleServerEvent(event) {
  const type = event.type;

  if (type === 'initial_state') {
    jobsMap.clear();
    (event.jobs || []).forEach((job) => jobsMap.set(job.id, job));
    updateStats(event.stats);
    renderJobs();
  } else if (type === 'job_added') {
    jobsMap.set(event.data.id, event.data);
    renderJobs();
    updateJobCounts();
    showToast(`새 작업이 추가되었습니다: ${event.data.filename}`);
  } else if (type === 'job_updated') {
    const prev = jobsMap.get(event.data.id);
    const wasCompleted = prev && prev.status === 'completed';
    jobsMap.set(event.data.id, event.data);
    updateJobCard(event.data);
    updateJobCounts();
    if (!wasCompleted && event.data.status === 'completed') {
      refreshStorageInfo(true);
    }
  } else if (type === 'job_progress') {
    const job = jobsMap.get(event.data.id);
    if (job) {
      if (event.data.error_message !== undefined) {
        job.error_message = event.data.error_message;
      }
      Object.assign(job, event.data);
      updateJobProgressOnly(event.data);
      recalcSpeedAndActive();
    }
  } else if (type === 'stats_updated') {
    updateStats(event.data);
  } else if (type === 'job_removed') {
    jobsMap.delete(event.data.id);
    renderJobs();
    refreshStorageInfo(true);
  }
}

// ==========================================
// 3. 작업 카드 렌더링 & 고속 DOM 업데이트
// ==========================================

function formatJobTime(dateStr) {
  if (!dateStr) return '';
  try {
    const parts = dateStr.split(' ');
    if (parts.length === 2) {
      const dp = parts[0].split('-');
      const tp = parts[1].split(':');
      if (dp.length === 3 && tp.length >= 2) {
        return `${dp[1]}-${dp[2]} ${tp[0]}:${tp[1]}`;
      }
    }
  } catch (e) { }
  return dateStr;
}

function getRelativeTime(dateStr) {
  if (!dateStr) return '시간 미기록';
  try {
    const target = new Date(dateStr.replace(/-/g, '/')).getTime();
    if (isNaN(target)) return formatJobTime(dateStr);
    const now = Date.now();
    const diffSec = Math.floor((now - target) / 1000);
    if (diffSec < 10) return '방금 전';
    if (diffSec < 60) return `${diffSec}초 전`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}분 전`;
    const diffHour = Math.floor(diffMin / 60);
    if (diffHour < 24) return `${diffHour}시간 전`;
    const diffDay = Math.floor(diffHour / 24);
    if (diffDay < 7) return `${diffDay}일 전`;
    return formatJobTime(dateStr);
  } catch (e) {
    return formatJobTime(dateStr);
  }
}

const expandedGroups = new Set();

function formatEtaFromSeconds(seconds) {
  if (!seconds || !isFinite(seconds) || seconds <= 0) return '';
  const sec = Math.max(1, Math.round(seconds));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function normalizeDirPath(dirPath) {
  if (!dirPath) return '';
  const norm = String(dirPath).replace(/\\/g, '/').replace(/\/+$/, '');
  return norm || (String(dirPath).trim().startsWith('/') ? '/' : '');
}

function extractDirLabelFromBase(dirPath, baseDir) {
  const normDir = normalizeDirPath(dirPath);
  const normBase = normalizeDirPath(baseDir);
  if (!normDir || !normBase) return '';
  if (normDir === normBase) return '';
  if (normBase === '/') {
    return normDir.replace(/^\/+/, '');
  }
  const prefix = `${normBase}/`;
  if (normDir.startsWith(prefix)) {
    return normDir.slice(prefix.length);
  }
  // Windows 드라이브 대소문자 차이 호환
  if (
    /^[a-zA-Z]:/.test(normDir) &&
    normDir.toLowerCase().startsWith(prefix.toLowerCase())
  ) {
    return normDir.slice(prefix.length);
  }
  return '';
}

function computeCommonDirPath(items) {
  const dirs = (items || [])
    .map((j) => normalizeDirPath(j && j.download_dir))
    .filter(Boolean);
  if (dirs.length === 0) return '';
  if (dirs.length === 1) return dirs[0];
  const isWin = /^[a-zA-Z]:/.test(dirs[0]);
  let commonParts = dirs[0].split('/');
  for (let i = 1; i < dirs.length; i++) {
    const parts = dirs[i].split('/');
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
  if (commonParts.length === 0) return '';
  if (commonParts.length === 1 && commonParts[0] === '') return '/';
  return commonParts.join('/');
}

function extractSubfolderLabel(job) {
  if (!job) return '';
  if (job.download_dir && serverInfo && serverInfo.download_dir) {
    const rel = extractDirLabelFromBase(job.download_dir, serverInfo.download_dir);
    if (rel) return rel;
  }
  return job.subfolder || '';
}

function extractGroupSubfolderLabel(items, primary, commonDir) {
  const targetDir = commonDir || computeCommonDirPath(items);
  if (targetDir && serverInfo && serverInfo.download_dir) {
    const rel = extractDirLabelFromBase(targetDir, serverInfo.download_dir);
    if (rel) return rel;
  }
  return extractSubfolderLabel(primary);
}

function extractChildRelativePath(child, commonDir) {
  if (!child || !child.download_dir || !commonDir) return '';
  return extractDirLabelFromBase(child.download_dir, commonDir);
}

function computeGroupTitle(items, primary, commonDir) {
  const sf = extractGroupSubfolderLabel(items, primary, commonDir);
  if (sf) return sf;
  if (primary && primary.source_title) return primary.source_title;
  const names = items.map((j) => j.filename || '').filter(Boolean);
  if (names.length > 0) {
    const stripped = names.map((n) =>
      n.replace(/(?:\.part\d+)?\.(?:zip|rar|7z|z\d+|r\d+|\d{3}|tar\.gz|tgz)$/i, '')
    );
    const first = stripped[0];
    if (first && stripped.every((s) => s === first)) {
      return first;
    }
    return names[0];
  }
  return '다중 파일 다운로드';
}

function buildJobGroups(jobs) {
  const byGroup = new Map();
  jobs.forEach((job) => {
    const gid = job.group_id || job.id;
    if (!byGroup.has(gid)) {
      byGroup.set(gid, []);
    }
    byGroup.get(gid).push(job);
  });

  const groups = [];
  byGroup.forEach((rawItems, gid) => {
    const commonDir = computeCommonDirPath(rawItems);
    const items = rawItems.slice().sort((a, b) => {
      const pathA = extractChildRelativePath(a, commonDir);
      const pathB = extractChildRelativePath(b, commonDir);
      const pathCmp = pathA.localeCompare(pathB, undefined, {
        numeric: true,
        sensitivity: 'base',
      });
      if (pathCmp !== 0) return pathCmp;
      return (a.filename || '').localeCompare(b.filename || '', undefined, {
        numeric: true,
        sensitivity: 'base',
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
    let earliestCreated = '';
    let latestCompleted = '';

    items.forEach((j) => {
      if (j.status === 'completed') completedCount++;
      else if (j.status === 'failed') failedCount++;
      else if (j.status === 'cancelled') cancelledCount++;
      else if (j.status === 'downloading') downloadingCount++;
      else if (j.status === 'resolving') resolvingCount++;
      else if (j.status === 'queued') queuedCount++;
      else if (j.status === 'paused') pausedCount++;

      const dlB = Number(j.downloaded_bytes || 0);
      const totB = Number(j.total_bytes || 0);
      if (j.status === 'completed') {
        const eff = totB > 0 ? totB : dlB;
        downloadedBytes += eff;
        totalBytes += eff;
        progressSum += 100;
      } else {
        downloadedBytes += dlB;
        if (totB > 0) {
          totalBytes += totB;
        } else {
          hasUnknownTotal = true;
        }
        progressSum += Number(j.progress || 0);
      }

      if (j.status === 'downloading') {
        speedBps += Number(j.speed_bps || 0);
      }

      const cAt = j.created_at || '';
      if (cAt && (!earliestCreated || cAt < earliestCreated)) {
        earliestCreated = cAt;
      }
      const finAt = j.completed_at || j.created_at || '';
      if (finAt && (!latestCompleted || finAt > latestCompleted)) {
        latestCompleted = finAt;
      }
    });

    let status = 'queued';
    if (downloadingCount > 0) status = 'downloading';
    else if (resolvingCount > 0) status = 'resolving';
    else if (queuedCount > 0) status = 'queued';
    else if (pausedCount > 0) status = 'paused';
    else if (completedCount === items.length) status = 'completed';
    else if (failedCount > 0) status = 'failed';
    else if (cancelledCount > 0) status = 'cancelled';

    let progress = 0;
    if (status === 'completed') {
      progress = 100;
    } else if (totalBytes > 0 && !hasUnknownTotal) {
      progress = Math.min(100, Math.round((downloadedBytes / totalBytes) * 1000) / 10);
    } else if (items.length > 0) {
      progress = Math.min(100, Math.round((progressSum / items.length) * 10) / 10);
    }

    const etaStr =
      status === 'downloading' && speedBps > 0 && totalBytes > downloadedBytes
        ? formatEtaFromSeconds((totalBytes - downloadedBytes) / speedBps)
        : '';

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
      created_at: earliestCreated || primary.created_at || '',
      completed_at: latestCompleted || primary.completed_at || '',
      commonDir,
      subfolderLabel: extractGroupSubfolderLabel(items, primary, commonDir),
      displayTitle: items.length > 1 ? computeGroupTitle(items, primary, commonDir) : (primary.filename || '파일'),
    });
  });

  return groups;
}

function renderJobs() {
  jobsList.innerHTML = '';
  let filtered = getFilteredJobs();
  if (currentSourceFilter !== 'all') {
    filtered = filtered.filter((group) => {
      const members = group.isGroup ? (group.jobs || []) : [group.primary];
      const isAutoGroup = members.some((j) => Boolean(j && (j.is_auto || j.download_type === 'auto')));
      return currentSourceFilter === 'auto' ? isAutoGroup : !isAutoGroup;
    });
  }
  const q = currentJobSearch.trim().toLowerCase();
  if (q) {
    filtered = filtered.filter((group) => {
      const members = group.isGroup ? (group.jobs || []) : [group.primary];
      const hay = members
        .map((j) =>
          [
            j && j.filename,
            j && j.source_title,
            j && j.subfolder,
            j && j.download_dir,
            j && j.original_url,
            j && j.service_name,
          ]
            .filter(Boolean)
            .join(' ')
        )
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }
  const totalItems = filtered.length;
  const totalPages = Math.ceil(totalItems / pageSize) || 1;

  if (currentPage > totalPages) {
    currentPage = totalPages;
  }
  if (currentPage < 1) {
    currentPage = 1;
  }

  if (totalItems === 0) {
    jobsList.appendChild(emptyState);
    emptyState.style.display = 'flex';
    updateEmptyStateText();
  } else {
    emptyState.style.display = 'none';
    const startIndex = (currentPage - 1) * pageSize;
    const endIndex = Math.min(startIndex + pageSize, totalItems);
    const pageItems = filtered.slice(startIndex, endIndex);

    pageItems.forEach((group) => {
      if (group.isGroup) {
        jobsList.appendChild(createGroupJobCard(group));
      } else {
        jobsList.appendChild(createJobCard(group.primary));
      }
    });
  }

  renderPagination(totalItems, totalPages);
  updateJobCounts();
}

function updateEmptyStateText() {
  const emptyTitle = emptyState.querySelector('.empty-title');
  const emptyDesc = emptyState.querySelector('.empty-desc');
  if (!emptyTitle) return;

  if (currentTab === 'active') {
    emptyTitle.textContent = '진행 또는 대기 중인 작업이 없습니다';
    if (emptyDesc) emptyDesc.textContent = '상단에 다운로드 링크를 입력하여 서버 PC에 원격 다운로드를 지시해보세요.';
  } else if (currentTab === 'completed') {
    emptyTitle.textContent = '완료된 다운로드 작업이 없습니다';
    if (emptyDesc) emptyDesc.textContent = '다운로드가 완료되면 여기에 파일 목록이 보관됩니다.';
  } else if (currentTab === 'failed') {
    emptyTitle.textContent = '실패 또는 취소된 작업이 없습니다';
    if (emptyDesc) emptyDesc.textContent = '다운로드 실패나 오류가 발생하면 여기에 기록됩니다.';
  } else {
    emptyTitle.textContent = '등록된 다운로드 작업이 없습니다';
    if (emptyDesc) emptyDesc.textContent = '상단에 다운로드 링크를 입력하여 새로운 작업을 시작해보세요.';
  }
}

function renderPagination(totalItems, totalPages) {
  if (!jobsPaginationWrapper) return;

  if (totalItems <= pageSize && totalPages <= 1) {
    jobsPaginationWrapper.style.display = 'none';
    return;
  }

  jobsPaginationWrapper.style.display = 'flex';

  const startIndex = (currentPage - 1) * pageSize + 1;
  const endIndex = Math.min(currentPage * pageSize, totalItems);

  if (paginationInfo) {
    paginationInfo.textContent = `전체 ${totalItems.toLocaleString()}개 중 ${startIndex} - ${endIndex}개 표시 (${currentPage} / ${totalPages} 페이지)`;
  }

  if (paginationControls) {
    paginationControls.innerHTML = '';

    // 이전 페이지 버튼
    const prevBtn = document.createElement('button');
    prevBtn.type = 'button';
    prevBtn.className = 'btn-page-nav';
    prevBtn.innerHTML = '&#171; 이전';
    prevBtn.title = '이전 페이지';
    prevBtn.disabled = currentPage <= 1;
    prevBtn.addEventListener('click', () => {
      if (currentPage > 1) {
        setPage(currentPage - 1);
      }
    });
    paginationControls.appendChild(prevBtn);

    // 페이지 번호 버튼들
    const pageNumbers = getPageNumbers(currentPage, totalPages);
    pageNumbers.forEach((p) => {
      if (p === '...') {
        const ellipsis = document.createElement('span');
        ellipsis.className = 'pagination-ellipsis';
        ellipsis.textContent = '...';
        paginationControls.appendChild(ellipsis);
      } else {
        const numBtn = document.createElement('button');
        numBtn.type = 'button';
        numBtn.className = `btn-page-num${p === currentPage ? ' active' : ''}`;
        numBtn.textContent = String(p);
        numBtn.title = `${p} 페이지로 이동`;
        if (p === currentPage) {
          numBtn.setAttribute('aria-current', 'page');
        } else {
          numBtn.addEventListener('click', () => setPage(p));
        }
        paginationControls.appendChild(numBtn);
      }
    });

    // 다음 페이지 버튼
    const nextBtn = document.createElement('button');
    nextBtn.type = 'button';
    nextBtn.className = 'btn-page-nav';
    nextBtn.innerHTML = '다음 &#187;';
    nextBtn.title = '다음 페이지';
    nextBtn.disabled = currentPage >= totalPages;
    nextBtn.addEventListener('click', () => {
      if (currentPage < totalPages) {
        setPage(currentPage + 1);
      }
    });
    paginationControls.appendChild(nextBtn);
  }
}

function getPageNumbers(current, total) {
  if (total <= 7) {
    const pages = [];
    for (let i = 1; i <= total; i++) pages.push(i);
    return pages;
  }
  const pages = [1];
  let left = Math.max(2, current - 1);
  let right = Math.min(total - 1, current + 1);

  if (current <= 3) {
    right = 4;
  }
  if (current >= total - 2) {
    left = total - 3;
  }

  if (left > 2) {
    pages.push('...');
  }
  for (let i = left; i <= right; i++) {
    pages.push(i);
  }
  if (right < total - 1) {
    pages.push('...');
  }
  pages.push(total);
  return pages;
}

function setPage(page) {
  currentPage = page;
  renderJobs();
  const card = document.querySelector('.jobs-card');
  if (card) {
    const rect = card.getBoundingClientRect();
    if (rect.top < 0) {
      card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }
}

function getFilteredJobs() {
  const groups = buildJobGroups(Array.from(jobsMap.values()));
  let filtered = [];

  if (currentTab === 'active') {
    filtered = groups.filter((g) => ['queued', 'resolving', 'downloading', 'paused'].includes(g.status));
    const statusWeight = { downloading: 1, resolving: 2, queued: 3, paused: 4 };
    filtered.sort((a, b) => {
      const wa = statusWeight[a.status] || 99;
      const wb = statusWeight[b.status] || 99;
      if (wa !== wb) return wa - wb;
      if (a.status === 'downloading' && b.status === 'downloading') {
        return (b.progress || 0) - (a.progress || 0);
      }
      return (a.created_at || '').localeCompare(b.created_at || '');
    });
  } else if (currentTab === 'completed') {
    filtered = groups.filter((g) => g.status === 'completed');
    // 완료 목록: 가장 최근에 완료된 작업이 최상단에 오도록 완료 시각 역순 정렬
    filtered.sort((a, b) => {
      const timeA = a.completed_at || a.created_at || '';
      const timeB = b.completed_at || b.created_at || '';
      return timeB.localeCompare(timeA);
    });
  } else if (currentTab === 'failed') {
    filtered = groups.filter((g) => ['failed', 'cancelled'].includes(g.status));
    // 실패/취소 목록: 가장 최근 발생한 작업이 최상단에 오도록 역순 정렬
    filtered.sort((a, b) => {
      const timeA = a.completed_at || a.created_at || '';
      const timeB = b.completed_at || b.created_at || '';
      return timeB.localeCompare(timeA);
    });
  } else {
    // 'all' 전체 탭: 진행 중인 작업을 상단에 두고, 완료/실패 작업은 최신순으로 정렬
    const statusWeight = { downloading: 1, resolving: 2, queued: 3, paused: 4, completed: 5, failed: 6, cancelled: 7 };
    filtered = groups.slice().sort((a, b) => {
      const wa = statusWeight[a.status] || 99;
      const wb = statusWeight[b.status] || 99;
      const isAActive = wa <= 4;
      const isBActive = wb <= 4;
      if (isAActive && isBActive) {
        if (wa !== wb) return wa - wb;
        return (a.created_at || '').localeCompare(b.created_at || '');
      }
      if (isAActive !== isBActive) {
        return isAActive ? -1 : 1;
      }
      const timeA = a.completed_at || a.created_at || '';
      const timeB = b.completed_at || b.created_at || '';
      return timeB.localeCompare(timeA);
    });
  }
  return filtered;
}

function getDomainFromUrl(url) {
  try {
    const u = new URL(url);
    return u.hostname;
  } catch (e) {
    return url || '';
  }
}

function safeLinkUrl(url) {
  if (!url || typeof url !== 'string') return '';
  const trimmed = url.trim();
  if (/^(https?:\/\/|magnet:\?)/i.test(trimmed)) {
    return trimmed;
  }
  return '';
}

function escapeJsString(str) {
  return String(str || '')
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '&quot;')
    .replace(/`/g, '\\`')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/&/g, '&amp;')
    .replace(/\n/g, '\\n')
    .replace(/\r/g, '');
}

window.copyTextToClipboard = async function (text, btn, customToast = '') {
  if (!text) return;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const copied = document.execCommand('copy');
      document.body.removeChild(ta);
      if (!copied) throw new Error('execCommand copy failed');
    }
    if (btn) {
      const origText = btn.innerHTML;
      btn.innerHTML = '✓ 복사됨';
      setTimeout(() => {
        btn.innerHTML = origText;
      }, 1500);
    }
    showToast(customToast || '클립보드에 복사되었습니다.');
  } catch (err) {
    console.error('클립보드 복사 실패:', err);
    showToast('복사에 실패했습니다.', true);
  }
};

document.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-copy-url], [data-copy-text]');
  if (btn) {
    const text = btn.getAttribute('data-copy-url') || btn.getAttribute('data-copy-text');
    const customToast = btn.getAttribute('data-copy-toast') || '';
    if (text) {
      window.copyTextToClipboard(text, btn, customToast);
    }
  }
});

function createJobCard(job) {
  const card = document.createElement('div');
  card.className = `job-item status-${job.status}`;
  card.id = `job-${job.id}`;

  const isCloud = (job.service_name || '').includes('클라우드') || (job.file_path || '').startsWith('내 테라박스');
  const serviceTagClass = getServiceTagClass(job.service_name);
  const statusBadge = getStatusBadge(job.status, isCloud);
  const isResolving = job.status === 'resolving';
  const progressPercent = job.progress || 0;

  // 출처 정보 및 링크
  const displaySource = job.source_title || (job.source_url ? getDomainFromUrl(job.source_url) : '');
  const sourceHref = safeLinkUrl(job.source_url || job.referer || '');
  const safeOriginalUrl = safeLinkUrl(job.original_url);

  // 서브폴더명 추출
  const subfolderName = extractSubfolderLabel(job);
  const jobIdJs = escapeJsString(job.id);
  const jobIdAttr = escapeHtml(job.id);
  const bytesDisplay = isCloud && job.status === 'completed'
    ? escapeHtml(job.total_str || formatBytes(job.total_bytes))
    : `${escapeHtml(job.downloaded_str || '0 B')} / ${escapeHtml(job.total_str || '알 수 없음')}`;
  const resumeSizeText = escapeHtml(job.downloaded_str || formatBytes(job.downloaded_bytes));

  // 타임스탬프 라벨 및 툴팁
  let timeLabel = '';
  let fullTimeTooltip = '';
  if (job.status === 'completed') {
    const t = job.completed_at || job.created_at;
    timeLabel = `완료: ${getRelativeTime(t)}`;
    fullTimeTooltip = `완료 시각: ${t || '알 수 없음'}`;
  } else if (['failed', 'cancelled'].includes(job.status)) {
    const t = job.completed_at || job.created_at;
    timeLabel = `${job.status === 'cancelled' ? '취소' : '실패'}: ${getRelativeTime(t)}`;
    fullTimeTooltip = `종료 시각: ${t || '알 수 없음'}`;
  } else {
    const t = job.created_at;
    timeLabel = `등록: ${getRelativeTime(t)}`;
    fullTimeTooltip = `등록 시각: ${t || '알 수 없음'}`;
  }

  card.innerHTML = `
    <div class="job-header-row">
      <div class="job-badges-group">
        <span class="job-service-tag ${serviceTagClass}">${escapeHtml(job.service_name || 'Direct')}</span>
        ${job.is_auto ? `<span class="job-mode-tag auto" title="자동 수집(감시) 다운로드">🤖 자동</span>` : `<span class="job-mode-tag manual" title="사용자 수동 추가 다운로드">👤 수동</span>`}
        ${isCloud && job.file_path ? `<span class="job-folder-tag cloud" title="저장 위치: ${escapeHtml(job.file_path)}">☁️ ${escapeHtml(job.file_path)}</span>` : ''}
        ${!isCloud && subfolderName ? `<span class="job-folder-tag" title="저장 폴더: ${escapeHtml(subfolderName)}">📁 ${escapeHtml(subfolderName)}</span>` : ''}
      </div>
      <div class="job-actions">
        ${isCloud && job.status === 'completed' ? `<a href="https://www.terabox.com/main" target="_blank" rel="noopener noreferrer" class="cloud-open-btn" title="테라박스 웹 드라이브 열기">☁️ 테라박스 ↗</a>` : ''}
        ${renderActionButtons(job)}
      </div>
    </div>
    ${displaySource ? `
      <div class="job-source-row">
        <span class="job-source-tag" title="출처: ${escapeHtml(displaySource)}">
          ${sourceHref ? `<a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer">📝 ${escapeHtml(displaySource)} ↗</a>` : `📝 ${escapeHtml(displaySource)}`}
        </span>
      </div>
    ` : ''}

    <div class="job-title-row">
      <span class="job-filename" title="${escapeHtml(job.filename)}">${escapeHtml(job.filename)}</span>
      ${job.original_url ? `
        <div class="job-url-sub">
          ${safeOriginalUrl ? `<a href="${escapeHtml(safeOriginalUrl)}" target="_blank" rel="noopener noreferrer" class="job-url-link" title="다운로드 주소: ${escapeHtml(job.original_url)}">🔗 ${escapeHtml(job.original_url)}</a>` : `<span class="job-url-link" title="다운로드 주소: ${escapeHtml(job.original_url)}">🔗 ${escapeHtml(job.original_url)}</span>`}
          <button type="button" class="btn-copy-url" data-copy-url="${escapeHtml(job.original_url)}" title="다운로드 링크 복사">📋</button>
        </div>
      ` : ''}
    </div>

    <div class="progress-bar-container ${job.status === 'completed' ? 'completed' : ''}">
      <div class="progress-bar-fill ${isResolving ? 'indeterminate' : ''} ${job.status}" 
           id="prog-fill-${jobIdAttr}" 
           style="width: ${progressPercent}%"></div>
    </div>
    <div class="transfer-split-wrap" id="transfer-split-${jobIdAttr}">${renderTransferSplitHtml(job.status, job.transfer_info)}</div>

    <div class="job-meta">
      <div class="job-meta-left">
        <span class="job-status-badge ${statusBadge.className}" id="status-badge-${jobIdAttr}">${statusBadge.text}</span>
        ${renderCaptureBadgeHtml(job.capture_status, job.capture_error)}
        <span class="job-bytes" id="bytes-${jobIdAttr}">${bytesDisplay}</span>
      </div>
      <div class="job-meta-right">
        ${job.status === 'downloading' ? `<span class="job-speed" id="speed-${jobIdAttr}">${escapeHtml(job.speed_str || '')}</span>` : ''}
        ${job.status === 'downloading' && job.eta_str ? `<span class="job-eta" id="eta-${jobIdAttr}">남음: ${escapeHtml(job.eta_str)}</span>` : ''}
        <span class="job-time" id="time-${jobIdAttr}" title="${escapeHtml(fullTimeTooltip)}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="time-icon">
            <circle cx="12" cy="12" r="10"></circle>
            <polyline points="12 6 12 12 16 14"></polyline>
          </svg>
          ${escapeHtml(timeLabel)}
        </span>
      </div>
    </div>
    ${(job.error_message && job.status !== 'downloading' && (['failed', 'cancelled'].includes(job.status) || (job.status === 'queued' && job.error_message.includes('재시도')))) ? `
      <div class="job-error-text">
        <div class="job-error-header">
          <span>${job.status === 'queued' ? '⚠️ 다운로드 일시 중단 (재시도 대기)' : (job.error_message && job.error_message.includes('중복') ? '⚠️ 중복 다운로드 제외' : '❌ 다운로드 실패')}</span>
          ${(job.downloaded_bytes && job.downloaded_bytes > 0) ? `<span class="job-resume-tag" title="이전에 다운로드된 데이터(${resumeSizeText})가 보관되어 이어받기가 가능합니다">📦 이어받기 가능 (${resumeSizeText})</span>` : ''}
          ${displaySource ? `
            <span class="job-error-source">
              [출처: ${sourceHref ? `<a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer" class="job-error-link">${escapeHtml(displaySource)} ↗</a>` : escapeHtml(displaySource)}]
            </span>` : ''}
          <button type="button" class="btn-retry-mini" onclick="retryJob('${jobIdJs}')" title="이 작업을 다시 다운로드합니다">${(job.downloaded_bytes && job.downloaded_bytes > 0) ? '🔄 이어받기 (재시도)' : '🔄 다시 다운로드'}</button>
          ${isForceDownloadEligible(job) ? `<button type="button" class="btn-force-dl-mini" onclick="forceDownloadJob('${jobIdJs}')" title="HTML/콘텐츠 차단을 무시하고 파일을 강제 다운로드합니다">⚡ 강제 다운로드</button>` : ''}
        </div>
        ${job.original_url ? `
          <div class="job-error-link-row">
            <span class="error-link-label">요청 링크:</span>
            ${safeOriginalUrl ? `<a href="${escapeHtml(safeOriginalUrl)}" target="_blank" rel="noopener noreferrer" class="error-url-link" title="${escapeHtml(job.original_url)}">${escapeHtml(job.original_url)} ↗</a>` : `<span class="error-url-link" title="${escapeHtml(job.original_url)}">${escapeHtml(job.original_url)}</span>`}
            <button type="button" class="btn-copy-mini" data-copy-url="${escapeHtml(job.original_url)}" title="요청 링크 복사">📋 복사</button>
          </div>
        ` : ''}
        ${(sourceHref && sourceHref !== job.original_url) ? `
          <div class="job-error-source-row">
            <span class="error-link-label">요청 웹페이지:</span>
            <a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer" class="error-url-link" title="${escapeHtml(sourceHref)}">${escapeHtml(job.source_title ? `${job.source_title} (${sourceHref})` : sourceHref)} ↗</a>
          </div>
        ` : ''}
        <div class="job-error-detail">${escapeHtml(job.error_message)}</div>
      </div>` : ''}
  `;

  return card;
}

function isForceDownloadEligible(job) {
  if (!job || !['failed', 'cancelled'].includes(job.status)) return false;
  const msg = String(job.error_message || '');
  const fn = String(job.filename || '').toLowerCase();
  return (
    msg.includes('웹페이지(HTML)') ||
    msg.includes('API 응답(JSON)') ||
    msg.includes('HTML') ||
    fn.endsWith('.html') ||
    fn.endsWith('.htm')
  );
}

function renderGroupActionButtons(group) {
  const gid = escapeJsString(group.id);
  let btns = '';
  const hasDownloading = group.items.some((j) => j.status === 'downloading');
  const hasPaused = group.items.some((j) => j.status === 'paused');
  const hasFailed = group.items.some((j) => ['failed', 'cancelled'].includes(j.status));
  const hasForceEligible = group.items.some((j) => isForceDownloadEligible(j));
  const hasActive = group.items.some((j) => ['downloading', 'queued', 'resolving', 'paused'].includes(j.status));

  if (hasDownloading) {
    btns += `<button class="action-btn" onclick="pauseGroup('${gid}')" title="그룹 전체 일시정지">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>
    </button>`;
  } else if (hasPaused) {
    btns += `<button class="action-btn" onclick="resumeGroup('${gid}')" title="그룹 전체 재개">
      <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
    </button>`;
  }

  if (hasForceEligible) {
    btns += `<button class="action-btn force-dl" onclick="forceDownloadGroup('${gid}')" title="차단된 HTML/콘텐츠 항목 강제 다운로드">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>
    </button>`;
  }

  if (hasFailed) {
    btns += `<button class="action-btn" onclick="retryGroup('${gid}')" title="실패 항목 다시 시도">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg>
    </button>`;
  } else if (group.status === 'completed') {
    btns += `<button class="action-btn" onclick="retryGroup('${gid}')" title="그룹 전체 다시 다운로드">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg>
    </button>`;
  }

  if (hasActive) {
    btns += `<button class="action-btn" onclick="cancelGroup('${gid}')" title="그룹 전체 취소">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
    </button>`;
  }

  btns += `<button class="action-btn delete" onclick="deleteGroup('${gid}')" title="그룹 전체 목록에서 삭제">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
  </button>`;

  return btns;
}

function createGroupJobCard(group) {
  const primary = group.primary;
  const card = document.createElement('div');
  card.className = `job-item job-group-card status-${group.status}`;
  card.id = `group-${group.id}`;
  card.dataset.groupId = group.id;

  const isExpanded = expandedGroups.has(group.id);
  const isCloud = (primary.service_name || '').includes('클라우드') || (primary.file_path || '').startsWith('내 테라박스');
  const serviceTagClass = getServiceTagClass(primary.service_name);
  const statusBadge = getStatusBadge(group.status, isCloud);
  const isResolving = group.status === 'resolving';
  const subfolderName = group.subfolderLabel || extractSubfolderLabel(primary);
  const displaySource = primary.source_title || (primary.source_url ? getDomainFromUrl(primary.source_url) : '');
  const sourceHref = safeLinkUrl(primary.source_url || primary.referer || '');

  const groupPillText =
    group.failedCount + group.cancelledCount > 0
      ? `📦 ${group.completedCount}/${group.totalCount} 완료 · ${group.failedCount + group.cancelledCount} 실패`
      : group.status === 'completed'
        ? `📦 ${group.totalCount}개 파일`
        : `📦 ${group.completedCount}/${group.totalCount} 완료`;

  const statusText =
    group.status === 'completed'
      ? `${statusBadge.text} (${group.totalCount}개 파일)`
      : group.failedCount > 0 && group.completedCount > 0 && group.activeCount === 0
        ? `일부 실패 (${group.completedCount}/${group.totalCount})`
        : `${statusBadge.text} (${group.completedCount}/${group.totalCount})`;

  const bytesText =
    group.totalBytes > 0
      ? `${formatBytes(group.downloadedBytes)} / ${formatBytes(group.totalBytes)}${group.hasUnknownTotal ? '+' : ''}`
      : `${formatBytes(group.downloadedBytes)} / 알 수 없음`;

  let timeLabel = '';
  let fullTimeTooltip = '';
  if (group.status === 'completed') {
    const t = group.completed_at || group.created_at;
    timeLabel = `완료: ${getRelativeTime(t)}`;
    fullTimeTooltip = `완료 시각: ${t || '알 수 없음'}`;
  } else if (['failed', 'cancelled'].includes(group.status)) {
    const t = group.completed_at || group.created_at;
    timeLabel = `${group.status === 'cancelled' ? '취소' : '실패'}: ${getRelativeTime(t)}`;
    fullTimeTooltip = `종료 시각: ${t || '알 수 없음'}`;
  } else {
    const t = group.created_at;
    timeLabel = `등록: ${getRelativeTime(t)}`;
    fullTimeTooltip = `등록 시각: ${t || '알 수 없음'}`;
  }

  const gidEsc = escapeJsString(group.id);
  const childrenHtml = group.items
    .map((child) => {
      const cBadge = getStatusBadge(child.status, isCloud);
      const cProg = child.status === 'completed' ? 100 : (child.progress || 0);
      const cSafeUrl = safeLinkUrl(child.original_url);
      const cBytes = `${child.downloaded_str || '0 B'} / ${child.total_str || '알 수 없음'}`;
      const cRelPath = extractChildRelativePath(child, group.commonDir);
      const cFullSub = extractSubfolderLabel(child);
      const cDisplayTitle = cRelPath
        ? `${cRelPath}/${child.filename}`
        : (cFullSub ? `${cFullSub}/${child.filename}` : child.filename);
      const showChildErr =
        child.error_message &&
        child.status !== 'downloading' &&
        (['failed', 'cancelled'].includes(child.status) ||
          (child.status === 'queued' && child.error_message.includes('재시도')));
      return `
        <div class="job-group-child status-${child.status}" id="job-${child.id}">
          <div class="job-group-child-top">
            <div class="job-group-child-title-wrap">
              ${cRelPath ? `<span class="job-group-child-path" title="하위 폴더: ${escapeHtml(cRelPath)}">📁 ${escapeHtml(cRelPath)}/</span>` : ''}
              <span class="job-group-child-name" title="${escapeHtml(cDisplayTitle)}">${escapeHtml(child.filename)}</span>
              ${child.original_url ? `
                <button type="button" class="btn-copy-url" data-copy-url="${escapeHtml(child.original_url)}" title="개별 링크 복사">📋</button>
                ${cSafeUrl ? `<a href="${escapeHtml(cSafeUrl)}" target="_blank" rel="noopener noreferrer" class="job-group-child-extlink" title="${escapeHtml(child.original_url)}">↗</a>` : ''}
              ` : ''}
            </div>
            <div class="job-group-child-actions">
              ${renderActionButtons(child)}
            </div>
          </div>
          <div class="progress-bar-container compact ${child.status === 'completed' ? 'completed' : ''}">
            <div class="progress-bar-fill ${child.status === 'resolving' ? 'indeterminate' : ''} ${child.status}"
                 id="prog-fill-${child.id}" style="width: ${cProg}%"></div>
          </div>
          <div class="transfer-split-wrap compact" id="transfer-split-${child.id}">${renderTransferSplitHtml(child.status, child.transfer_info)}</div>
          <div class="job-group-child-meta">
            <div class="job-group-child-meta-left">
              <span class="job-status-badge compact ${cBadge.className}" id="status-badge-${child.id}">${cBadge.text}</span>
              ${renderCaptureBadgeHtml(child.capture_status, child.capture_error, true)}
              <span class="job-bytes compact" id="bytes-${child.id}">${escapeHtml(cBytes)}</span>
            </div>
            <div class="job-group-child-meta-right">
              ${child.status === 'downloading' ? `<span class="job-speed" id="speed-${child.id}">${escapeHtml(child.speed_str || '')}</span>` : ''}
              ${child.status === 'downloading' && child.eta_str ? `<span class="job-eta" id="eta-${child.id}">남음: ${escapeHtml(child.eta_str)}</span>` : ''}
            </div>
          </div>
          ${showChildErr ? `
            <div class="job-group-child-error">
              <span class="job-group-child-error-msg">${escapeHtml(child.error_message)}</span>
              ${isForceDownloadEligible(child) ? `<button type="button" class="btn-force-dl-mini compact" onclick="forceDownloadJob('${escapeJsString(child.id)}')" title="HTML/콘텐츠 차단을 무시하고 강제 다운로드">⚡ 강제 다운로드</button>` : ''}
            </div>` : ''}
        </div>
      `;
    })
    .join('');

  card.innerHTML = `
    <div class="job-header-row">
      <div class="job-badges-group">
        <span class="job-service-tag ${serviceTagClass}">${escapeHtml(primary.service_name || 'Direct')}</span>
        ${primary.is_auto ? `<span class="job-mode-tag auto" title="자동 수집(감시) 다운로드">🤖 자동</span>` : `<span class="job-mode-tag manual" title="사용자 수동 추가 다운로드">👤 수동</span>`}
        ${!isCloud && subfolderName ? `<span class="job-folder-tag" title="저장 폴더: ${escapeHtml(subfolderName)}">📁 ${escapeHtml(subfolderName)}</span>` : ''}
        <span class="job-group-count-badge" id="group-badge-${group.id}" onclick="toggleJobGroup('${gidEsc}')" title="클릭하여 포함된 파일 목록 펼치기/접기">${escapeHtml(groupPillText)}</span>
      </div>
      <div class="job-actions">
        ${renderGroupActionButtons(group)}
      </div>
    </div>
    ${displaySource ? `
      <div class="job-source-row">
        <span class="job-source-tag" title="출처: ${escapeHtml(displaySource)}">
          ${sourceHref ? `<a href="${escapeHtml(sourceHref)}" target="_blank" rel="noopener noreferrer">📝 ${escapeHtml(displaySource)} ↗</a>` : `📝 ${escapeHtml(displaySource)}`}
        </span>
      </div>
    ` : ''}

    <div class="job-title-row job-group-title-row">
      <span class="job-filename" title="${escapeHtml(group.displayTitle)}">${escapeHtml(group.displayTitle)}</span>
      <button type="button" class="btn-group-toggle ${isExpanded ? 'expanded' : ''}" onclick="toggleJobGroup('${gidEsc}')">
        <span>${isExpanded ? `📂 파일 ${group.totalCount}개 접기 ▲` : `📂 파일 ${group.totalCount}개 보기 ▼`}</span>
      </button>
    </div>

    <div class="progress-bar-container ${group.status === 'completed' ? 'completed' : ''}">
      <div class="progress-bar-fill ${isResolving ? 'indeterminate' : ''} ${group.status}"
           id="group-prog-fill-${group.id}"
           style="width: ${group.progress}%"></div>
    </div>

    <div class="job-meta">
      <div class="job-meta-left">
        <span class="job-status-badge ${statusBadge.className}" id="group-status-badge-${group.id}">${escapeHtml(statusText)}</span>
        ${renderGroupCaptureBadgeHtml(group.jobs)}
        <span class="job-bytes" id="group-bytes-${group.id}">${escapeHtml(bytesText)}</span>
      </div>
      <div class="job-meta-right">
        ${group.status === 'downloading' ? `<span class="job-speed" id="group-speed-${group.id}">${formatBytes(group.speedBps)}/s</span>` : ''}
        ${group.status === 'downloading' && group.etaStr ? `<span class="job-eta" id="group-eta-${group.id}">남음: ${escapeHtml(group.etaStr)}</span>` : ''}
        <span class="job-time" title="${escapeHtml(fullTimeTooltip)}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="time-icon">
            <circle cx="12" cy="12" r="10"></circle>
            <polyline points="12 6 12 12 16 14"></polyline>
          </svg>
          ${escapeHtml(timeLabel)}
        </span>
      </div>
    </div>

    <div class="job-group-children ${isExpanded ? 'show' : ''}" id="group-children-${group.id}">
      ${childrenHtml}
    </div>
  `;

  return card;
}

function renderCaptureBadgeHtml(captureStatus, captureError, compact = false) {
  const st = String(captureStatus || '').trim().toLowerCase();
  if (!st) return '';
  const cls = compact ? 'capture-status-badge compact' : 'capture-status-badge';
  if (st === 'capturing') {
    return `<span class="${cls} capturing" title="원본 웹페이지 전체 캡처를 백그라운드에서 진행 중입니다">📸 캡처 중...</span>`;
  }
  if (st === 'done') {
    return `<span class="${cls} done" title="원본 웹페이지 전체 캡처가 저장되었습니다">📸 캡처 완료</span>`;
  }
  if (st === 'failed') {
    const errTip = captureError ? `원본 웹페이지 캡처 실패: ${captureError}` : '원본 웹페이지 캡처 실패';
    return `<span class="${cls} failed" title="${escapeHtml(errTip)}">📸 캡처 실패</span>`;
  }
  return '';
}

function renderGroupCaptureBadgeHtml(jobs) {
  if (!Array.isArray(jobs) || jobs.length === 0) return '';
  let status = '';
  let err = '';
  for (const j of jobs) {
    const st = String((j && j.capture_status) || '').trim().toLowerCase();
    if (st === 'capturing') {
      return renderCaptureBadgeHtml('capturing', '');
    }
    if (st === 'done' && !status) {
      status = 'done';
    } else if (st === 'failed' && !status) {
      status = 'failed';
      err = (j && j.capture_error) || '';
    }
  }
  return status ? renderCaptureBadgeHtml(status, err) : '';
}

function renderTransferSplitHtml(status, transferInfo) {
  if (status !== 'downloading' || !transferInfo || typeof transferInfo !== 'object') {
    return '';
  }
  const engine = String(transferInfo.engine || '').toLowerCase();
  const split = Number(transferInfo.split || 1);
  const conns = Number(transferInfo.connections || 0);
  const pieceMap = Array.isArray(transferInfo.piece_map) ? transferInfo.piece_map : null;

  let badge = '';
  if (engine === 'aria2') {
    const connTxt = conns > 0 ? ` · 활성 ${conns}연결` : '';
    badge = `<span class="transfer-split-badge aria2" title="aria2c 고속 분할 다운로드">⚡ aria2 ${split}분할${connTxt}</span>`;
  } else if (engine === 'http') {
    badge = `<span class="transfer-split-badge http" title="표준 HTTP 단일 스트림 다운로드">🌐 HTTP 단일</span>`;
  }

  let mapHtml = '';
  if (pieceMap && pieceMap.length > 0) {
    const cells = pieceMap
      .map((v) => `<span class="pm-cell pm-${v === 2 ? 2 : v === 1 ? 1 : 0}"></span>`)
      .join('');
    mapHtml = `<div class="piece-map-bar" title="분할 조각 진행 맵 (초록: 완료 · 하늘: 수신 중 · 어두움: 대기)">${cells}</div>`;
  }
  if (!badge && !mapHtml) return '';
  return `<div class="transfer-split-row">${badge}${mapHtml}</div>`;
}

function updateJobCard(job) {
  renderJobs();
}

function updateJobProgressOnly(data) {
  const fill = document.getElementById(`prog-fill-${data.id}`);
  const bytes = document.getElementById(`bytes-${data.id}`);
  const speed = document.getElementById(`speed-${data.id}`);
  const eta = document.getElementById(`eta-${data.id}`);

  // 다운로드가 재개/진행되면 기존 실패/에러 메시지 상자를 DOM에서 즉시 제거
  if (!data.error_message || data.error_message === '') {
    const card = document.getElementById(`job-${data.id}`);
    if (card) {
      const errBox = card.querySelector('.job-error-text');
      if (errBox) errBox.remove();
    }
  }

  if (fill) {
    fill.classList.remove('indeterminate');
    fill.style.width = `${data.progress}%`;
  }
  if (bytes) {
    bytes.textContent = `${data.downloaded_str} / ${data.total_str}`;
  }
  if (speed) {
    speed.textContent = data.speed_str;
  }
  if (eta) {
    eta.textContent = data.eta_str ? `남음: ${data.eta_str}` : '';
  }
  const splitWrap = document.getElementById(`transfer-split-${data.id}`);
  if (splitWrap && data.transfer_info !== undefined) {
    splitWrap.innerHTML = renderTransferSplitHtml('downloading', data.transfer_info);
  }
  const existingJob = jobsMap.get(data.id);
  if (existingJob && data.transfer_info !== undefined) {
    existingJob.transfer_info = data.transfer_info;
  }

  // 소속 다중 파일 그룹 카드의 합산 진행률/용량/속도도 제자리(in-place) 갱신
  const currentJob = jobsMap.get(data.id);
  const gid = (currentJob && currentJob.group_id) || data.group_id || data.id;
  const groupCard = document.getElementById(`group-${gid}`);
  if (groupCard) {
    const siblings = Array.from(jobsMap.values()).filter((j) => (j.group_id || j.id) === gid);
    if (siblings.length > 1) {
      const group = buildJobGroups(siblings)[0];
      if (group) {
        const gFill = document.getElementById(`group-prog-fill-${gid}`);
        const gBytes = document.getElementById(`group-bytes-${gid}`);
        const gSpeed = document.getElementById(`group-speed-${gid}`);
        const gEta = document.getElementById(`group-eta-${gid}`);
        if (gFill) {
          gFill.classList.remove('indeterminate');
          gFill.style.width = `${group.progress}%`;
        }
        if (gBytes) {
          gBytes.textContent =
            group.totalBytes > 0
              ? `${formatBytes(group.downloadedBytes)} / ${formatBytes(group.totalBytes)}${group.hasUnknownTotal ? '+' : ''}`
              : `${formatBytes(group.downloadedBytes)} / 알 수 없음`;
        }
        if (gSpeed) {
          gSpeed.textContent = `${formatBytes(group.speedBps)}/s`;
        }
        if (gEta) {
          gEta.textContent = group.etaStr ? `남음: ${group.etaStr}` : '';
        }
      }
    }
  }
}

function renderActionButtons(job) {
  const jid = escapeJsString(job.id);
  let btns = '';

  if (job.status === 'downloading') {
    btns += `<button class="action-btn" onclick="pauseJob('${jid}')" title="일시정지">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>
    </button>`;
  } else if (job.status === 'paused') {
    btns += `<button class="action-btn" onclick="resumeJob('${jid}')" title="재개">
      <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
    </button>`;
  } else if (job.status === 'failed' || job.status === 'cancelled') {
    const isResume = (job.downloaded_bytes && job.downloaded_bytes > 0);
    if (isForceDownloadEligible(job)) {
      btns += `<button class="action-btn force-dl" onclick="forceDownloadJob('${jid}')" title="HTML/콘텐츠 차단을 무시하고 강제 다운로드">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"></polygon></svg>
      </button>`;
    }
    btns += `<button class="action-btn" onclick="retryJob('${jid}')" title="${isResume ? '이어받기 (다시 시도)' : '다시 시도'}">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg>
    </button>`;
  } else if (job.status === 'completed') {
    btns += `<button class="action-btn" onclick="retryJob('${jid}')" title="다시 다운로드">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="1 4 1 10 7 10"></polyline><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"></path></svg>
    </button>`;
  }

  if (['downloading', 'queued', 'resolving', 'paused'].includes(job.status)) {
    btns += `<button class="action-btn" onclick="cancelJob('${jid}')" title="취소">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>
    </button>`;
  }

  btns += `<button class="action-btn delete" onclick="deleteJob('${jid}')" title="목록에서 삭제">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
  </button>`;

  return btns;
}

function getServiceTagClass(service) {
  const lower = (service || '').toLowerCase().trim();
  if (lower.includes('클라우드') || lower.includes('cloud')) return 'badge-terabox-cloud';

  // 동적 애드온 매니페스트 검색 우선
  if (Array.isArray(registeredAddons) && registeredAddons.length > 0) {
    const match = registeredAddons.find(a => {
      const aid = (a.id || '').toLowerCase();
      const aname = (a.name || '').toLowerCase();
      return aid === lower || aname === lower || (aid && lower.includes(aid)) || (aname && lower.includes(aname));
    });
    if (match && match.badge_class) {
      return match.badge_class;
    }
  }

  if (lower.includes('torrent') || lower.includes('마그넷')) return 'badge-torrent';
  if (lower.includes('gofile')) return 'badge-gofile';
  if (lower.includes('viking')) return 'badge-viking';
  if (lower.includes('megaup')) return 'badge-megaup';
  if (lower === 'mega' || lower.includes('mega.nz') || (lower.includes('mega') && !lower.includes('megaup'))) return 'badge-mega';
  if (lower.includes('mybox')) return 'badge-mybox';
  if (lower.includes('naver')) return 'badge-naver';
  if (lower.includes('tistory')) return 'badge-tistory';
  if (lower.includes('terabox')) return 'badge-terabox';
  if (lower.includes('gigafile')) return 'badge-gigafile';
  if (lower.includes('transfer.it') || lower.includes('transferit')) return 'badge-transferit';
  if (lower.includes('wetransfer') || lower.includes('we.tl')) return 'badge-wetransfer';
  if (lower.includes('proton')) return 'badge-protondrive';
  if (lower.includes('1fichier') || lower.includes('onefichier')) return 'badge-onefichier';
  if (lower.includes('kio')) return 'badge-kio';
  if (lower.includes('x-share') || lower.includes('xshare')) return 'badge-xshare';
  if (lower.includes('romsfun')) return 'badge-romsfun';
  if (lower.includes('romspure')) return 'badge-romspure';
  if (lower.includes('wowroms')) return 'badge-wowroms';
  if (lower.includes('planetemu')) return 'badge-planetemu';
  if (lower.includes('vimm')) return 'badge-vimm';
  if (lower.includes('mediafire')) return 'badge-mediafire';
  if (lower.includes('filekeeper')) return 'badge-filekeeper';
  if (lower.includes('datanodes')) return 'badge-datanodes';
  if (lower.includes('buzzheavier') || lower.includes('bzzhr')) return 'badge-buzzheavier';
  if (lower.includes('akirabox')) return 'badge-akirabox';
  if (lower.includes('pixeldrain')) return 'badge-pixeldrain';
  if (lower.includes('rootz')) return 'badge-rootz';
  if (lower.includes('github')) return 'badge-github';
  if (lower.includes('selica')) return 'badge-selica';
  if (lower.includes('gdrive') || lower.includes('google drive') || lower.includes('google')) return 'badge-gdrive';
  return 'badge-direct';
}

function getStatusBadge(status, isCloud = false) {
  switch (status) {
    case 'queued':
      return { className: 'status-queued', text: '대기 중' };
    case 'resolving':
      return { className: 'status-resolving', text: isCloud ? '클라우드 전송 중...' : '링크 분석 중...' };
    case 'downloading':
      return { className: 'status-downloading', text: '다운로드 중' };
    case 'paused':
      return { className: 'status-paused', text: '일시정지됨' };
    case 'completed':
      return { className: 'status-completed', text: isCloud ? '☁️ 클라우드 저장 완료' : '다운로드 완료' };
    case 'failed':
      return { className: 'status-failed', text: '실패' };
    case 'cancelled':
      return { className: 'status-cancelled', text: '취소됨' };
    default:
      return { className: 'status-queued', text: status };
  }
}

function updateJobCounts() {
  const groups = buildJobGroups(Array.from(jobsMap.values()));
  const activeCount = groups.filter((g) => ['queued', 'resolving', 'downloading', 'paused'].includes(g.status)).length;
  const completedCount = groups.filter((g) => g.status === 'completed').length;
  const failedCount = groups.filter((g) => ['failed', 'cancelled'].includes(g.status)).length;
  const allCount = groups.length;

  const jobs = Array.from(jobsMap.values());
  const rawCompletedCount = jobs.filter((j) => j.status === 'completed').length;
  const rawFailedCount = jobs.filter((j) => ['failed', 'cancelled'].includes(j.status)).length;

  if (activeCountBadge) activeCountBadge.textContent = activeCount;
  if (completedCountBadge) completedCountBadge.textContent = completedCount;
  if (failedCountBadge) failedCountBadge.textContent = failedCount;
  if (allCountBadge) allCountBadge.textContent = allCount;

  if (clearCompletedBtn) clearCompletedBtn.disabled = (rawCompletedCount === 0);
  if (clearFailedBtn) clearFailedBtn.disabled = (rawFailedCount === 0);
  const retryAllFailedBtn = document.getElementById('retryAllFailedBtn');
  if (retryAllFailedBtn) {
    const failedOnlyCount = Object.values(jobsMap).filter((j) => j && j.status === 'failed').length;
    retryAllFailedBtn.disabled = (failedOnlyCount === 0);
  }

  recalcSpeedAndActive();
  if (statCompleted) statCompleted.textContent = `${completedCount}개`;
}

function updateStats(stats) {
  if (!stats) return;
  if (statSpeed) statSpeed.textContent = stats.total_speed_str || '0 KB/s';
  if (statActive) statActive.textContent = `${stats.downloading_count || 0}개 진행`;
  if (statCompleted) statCompleted.textContent = `${stats.completed_count || 0}개`;
}

function recalcSpeedAndActive() {
  let totalSpeed = 0;
  let activeDownloading = 0;
  jobsMap.forEach((j) => {
    if (j.status === 'downloading') {
      totalSpeed += j.speed_bps || 0;
      activeDownloading++;
    }
  });
  if (statSpeed) {
    statSpeed.textContent = formatBytes(totalSpeed) + '/s';
  }
  if (statActive) statActive.textContent = `${activeDownloading}개 진행`;
}

// ==========================================
// 4. 이벤트 바인딩 및 API 통신
// ==========================================
function initEvents() {
  const appUpdateBtn = document.getElementById('appUpdateBtn');
  if (appUpdateBtn) {
    appUpdateBtn.addEventListener('click', applyAppUpdate);
  }
  const modalCheckAppUpdateBtn = document.getElementById('modalCheckAppUpdateBtn');
  if (modalCheckAppUpdateBtn) {
    modalCheckAppUpdateBtn.addEventListener('click', () => checkAppUpdate(true));
  }
  const modalApplyAppUpdateBtn = document.getElementById('modalApplyAppUpdateBtn');
  if (modalApplyAppUpdateBtn) {
    modalApplyAppUpdateBtn.addEventListener('click', applyAppUpdate);
  }

  // 페이지당 표시 개수 선택기
  if (pageSizeSelect) {
    pageSizeSelect.addEventListener('change', (e) => {
      pageSize = parseInt(e.target.value, 10) || 10;
      currentPage = 1;
      renderJobs();
    });
  }
  // 클립보드 붙여넣기
  if (pasteBtn && urlInput) {
    pasteBtn.addEventListener('click', async () => {
      try {
        const text = await navigator.clipboard.readText();
        if (text) {
          if (urlInput.value && !urlInput.value.endsWith('\n')) {
            urlInput.value += '\n' + text.trim();
          } else {
            urlInput.value += text.trim();
          }
          urlInput.focus();
          urlInput.dispatchEvent(new Event('input'));
          showToast('클립보드에서 주소를 붙여넣었습니다.');
        }
      } catch (err) {
        showToast('클립보드 접근 권한이 필요합니다.');
      }
    });
  }

  // .torrent 파일 선택 버튼
  if (torrentFileBtn && torrentFileInput) {
    torrentFileBtn.addEventListener('click', () => {
      torrentFileInput.click();
    });

    torrentFileInput.addEventListener('change', () => {
      if (torrentFileInput.files && torrentFileInput.files.length > 0) {
        handleTorrentUpload(torrentFileInput.files[0]);
      }
    });
  }

  // 입력 길이에 따른 높이 자동 조절
  if (urlInput) {
    const adjustHeight = () => {
      urlInput.style.height = 'auto';
      const newHeight = Math.max(112, Math.min(380, urlInput.scrollHeight));
      urlInput.style.height = newHeight + 'px';
    };
    urlInput.addEventListener('input', adjustHeight);
    adjustHeight();
  }

  // 드래그 앤 드롭 지원 (웹페이지의 링크/텍스트 또는 .torrent 파일을 마우스로 끌어다 놓기)
  if (urlInput) {
    urlInput.addEventListener('dragover', (e) => {
      e.preventDefault();
      urlInput.style.borderColor = 'var(--accent-primary)';
      urlInput.style.boxShadow = '0 0 15px rgba(99, 102, 241, 0.4)';
    });

    urlInput.addEventListener('dragleave', (e) => {
      e.preventDefault();
      urlInput.style.borderColor = '';
      urlInput.style.boxShadow = '';
    });

    urlInput.addEventListener('drop', (e) => {
      e.preventDefault();
      urlInput.style.borderColor = '';
      urlInput.style.boxShadow = '';

      // .torrent 파일 직접 드롭 확인
      if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        let torrentFound = false;
        for (const file of e.dataTransfer.files) {
          if (file.name.toLowerCase().endsWith('.torrent')) {
            torrentFound = true;
            handleTorrentUpload(file);
          }
        }
        if (torrentFound) return;
      }

      let targetText = '';
      const html = e.dataTransfer.getData('text/html');
      if (html) {
        try {
          const parser = new DOMParser();
          const doc = parser.parseFromString(html, 'text/html');
          const a = doc.querySelector('a[href]');
          if (a) {
            const href = a.getAttribute('href');
            const linkText = a.textContent.trim();
            if (linkText && !linkText.startsWith('http://') && !linkText.startsWith('https://') && linkText.includes('.')) {
              targetText = `${href} | ${linkText}`;
            } else if (href) {
              targetText = href;
            }
          }
        } catch (err) {
          console.warn('HTML 드래그 파싱 오류:', err);
        }
      }

      if (!targetText) {
        targetText = (e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text/plain') || '').trim();
      }

      if (targetText) {
        if (urlInput.value && !urlInput.value.endsWith('\n')) {
          urlInput.value += '\n' + targetText;
        } else {
          urlInput.value += targetText;
        }
        urlInput.focus();
        showToast('드래그한 링크를 추가했습니다.');
      }
    });
  }

  async function handleTorrentUpload(file) {
    if (!file || !file.name.toLowerCase().endsWith('.torrent')) {
      showToast('.torrent 확장자 파일만 업로드할 수 있습니다.', true);
      return;
    }

    const subfolderInput = document.getElementById('subfolderInput');
    const subfolderVal = subfolderInput ? subfolderInput.value.trim() : '';

    const formData = new FormData();
    formData.append('file', file);
    if (subfolderVal) {
      formData.append('subfolder', subfolderVal);
    }

    showToast(`토렌트 파일 등록 중: ${file.name}...`);
    try {
      const res = await fetch('/api/upload-torrent', {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (res.ok && data.success) {
        showToast(data.message || '토렌트 다운로드가 추가되었습니다!');
        if (torrentFileInput) torrentFileInput.value = '';
        switchTab('active');
      } else {
        showToast(data.error || '토렌트 파일 추가 실패', true);
      }
    } catch (err) {
      showToast('토렌트 업로드 실패: ' + err.message, true);
    }
  }

  // 다운로드 폼 제출
  if (downloadForm) {
    downloadForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const rawText = urlInput.value.trim();
      if (!rawText) return;

      const subfolderInput = document.getElementById('subfolderInput');
      const subfolderVal = subfolderInput ? subfolderInput.value.trim() : '';

      const teraboxPwdInput = document.getElementById('teraboxPwdInput');
      const teraboxPwdVal = teraboxPwdInput ? teraboxPwdInput.value.trim() : '';

      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="status-dot pulse"></span> 다운로드 추가 중...';

      try {
        const res = await fetch('/api/jobs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            url: rawText,
            subfolder: subfolderVal,
            password: teraboxPwdVal,
            terabox_password: teraboxPwdVal,

          }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          urlInput.value = '';
          if (subfolderInput) subfolderInput.value = '';
          if (teraboxPwdInput) teraboxPwdInput.value = '';
          if (data.dup_failed_count > 0 && data.added_count === 0) {
            showToast(`⚠️ 중복 링크로 확인되어 실패 목록에 등록되었습니다. 재시도 버튼으로 다시 받을 수 있습니다.`);
            switchTab('failed');
          } else if (data.dup_failed_count > 0 && data.added_count > 0) {
            showToast(`다운로드 작업 ${data.added_count}개 추가됨 (중복 ${data.dup_failed_count}개 실패 목록에 등록)`);
            switchTab('active');
          } else if (data.added_count === 0 && data.skipped_count > 0) {
            showToast(`⚠️ 이미 다운로드 완료되었거나 진행 중인 링크입니다. (${data.skipped_count}개 중복 제외)`);
          } else if (data.added_count > 0 && data.skipped_count > 0) {
            showToast(`다운로드 작업 ${data.added_count}개 추가됨 (${data.skipped_count}개 중복 제외)`);
            switchTab('active');
          } else {
            showToast(`다운로드 작업 ${data.added_count}개가 추가되었습니다!`);
            switchTab('active');
          }
        } else {
          showToast(data.error || '추가 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 실패: ' + err.message, true);
      } finally {
        submitBtn.disabled = false;
        submitBtn.innerHTML = `
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <line x1="12" y1="5" x2="12" y2="19"></line>
            <line x1="5" y1="12" x2="19" y2="12"></line>
          </svg>
          다운로드 시작
        `;
      }
    });
  }

  // 완료 / 실패 목록 한번에 비우기 버튼
  if (clearCompletedBtn) {
    clearCompletedBtn.addEventListener('click', async () => {
      const completedJobs = Array.from(jobsMap.values()).filter((j) => j.status === 'completed');
      if (completedJobs.length === 0) {
        showToast('완료된 다운로드 작업이 없습니다.');
        return;
      }
      try {
        const res = await fetch('/api/jobs/clear', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ filter: 'completed' }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          completedJobs.forEach((j) => jobsMap.delete(j.id));
          renderJobs();
          showToast(`완료 목록 ${data.removed_count}개를 지웠습니다.`);
        } else {
          showToast('목록 지우기 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 실패: ' + err.message, true);
      }
    });
  }

  if (clearFailedBtn) {
    clearFailedBtn.addEventListener('click', async () => {
      const failedJobs = Array.from(jobsMap.values()).filter((j) => ['failed', 'cancelled'].includes(j.status));
      if (failedJobs.length === 0) {
        showToast('실패 또는 취소된 작업이 없습니다.');
        return;
      }
      try {
        const res = await fetch('/api/jobs/clear', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ filter: 'failed' }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          failedJobs.forEach((j) => jobsMap.delete(j.id));
          renderJobs();
          showToast(`실패/취소 목록 ${data.removed_count}개를 지웠습니다.`);
        } else {
          showToast('목록 지우기 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 실패: ' + err.message, true);
      }
    });
  }

  // 설정 모달 열기
  if (settingsBtn) {
    settingsBtn.addEventListener('click', openSettings);
  }
  if (closeSettingsModal) {
    closeSettingsModal.addEventListener('click', () => settingsModal.classList.remove('show'));
  }
  if (cancelSettingsBtn) {
    cancelSettingsBtn.addEventListener('click', () => settingsModal.classList.remove('show'));
  }
  if (settingsForm) {
    settingsForm.addEventListener('submit', saveSettings);

  }

  // 비밀번호 변경 확인 일치 여부 실시간 검증
  const settingAuthPassword = document.getElementById('settingAuthPassword');
  const settingAuthPasswordConfirm = document.getElementById('settingAuthPasswordConfirm');
  if (settingAuthPassword && settingAuthPasswordConfirm) {
    settingAuthPassword.addEventListener('input', validateAuthPasswordMatch);
    settingAuthPasswordConfirm.addEventListener('input', validateAuthPasswordMatch);
  }

  // 설정 모달 탭 전환 이벤트
  const settingsTabs = document.querySelectorAll('[data-settings-tab]');
  settingsTabs.forEach((btn) => {
    btn.addEventListener('click', () => {
      settingsTabs.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');

      const targetTab = btn.dataset.settingsTab;
      document.querySelectorAll('.settings-tab-pane').forEach((pane) => {
        pane.classList.remove('active');
      });

      const paneMap = {
        general: 'settingsTabGeneral',
        cloud: 'settingsTabCloud',
        automation: 'settingsTabAutomation',
        security: 'settingsTabSecurity',
        extension: 'settingsTabExtension',
        mobile: 'settingsTabMobile',
        platforms: 'settingsTabPlatforms',
      };
      const targetPane = document.getElementById(paneMap[targetTab]);
      if (targetPane) targetPane.classList.add('active');
      if (targetTab === 'mobile' && typeof window.updateIphoneFields === 'function') {
        window.updateIphoneFields();
      }
    });
  });

  // API 전송 전용 토큰 복사 및 재발급 이벤트
  document.querySelectorAll('[data-goto-settings-tab]').forEach((badge) => {
    badge.addEventListener('click', () => {
      const target = badge.dataset.gotoSettingsTab;
      const tabBtn = document.querySelector(`[data-settings-tab="${target}"]`);
      if (tabBtn) tabBtn.click();
    });
  });
  const copyApiTokenBtn = document.getElementById('copyApiTokenBtn');
  if (copyApiTokenBtn) {
    copyApiTokenBtn.addEventListener('click', async () => {
      const tokenInput = document.getElementById('settingApiToken');
      if (tokenInput && tokenInput.value) {
        try {
          await navigator.clipboard.writeText(tokenInput.value);
          showToast('API 전송 토큰이 복사되었습니다!');
        } catch {
          showToast('복사 권한이 필요합니다.');
        }
      }
    });
  }

  // 테라박스 쿠키(ndus) 안내 접기/펼치기
  const toggleTeraboxCookieHelp = document.getElementById('toggleTeraboxCookieHelp');
  const teraboxCookieHelpBox = document.getElementById('teraboxCookieHelpBox');
  const teraboxCookieHelpArrow = document.getElementById('teraboxCookieHelpArrow');
  if (toggleTeraboxCookieHelp && teraboxCookieHelpBox) {
    toggleTeraboxCookieHelp.addEventListener('click', () => {
      const isVisible = teraboxCookieHelpBox.style.display !== 'none';
      teraboxCookieHelpBox.style.display = isVisible ? 'none' : 'block';
      if (teraboxCookieHelpArrow) {
        teraboxCookieHelpArrow.textContent = isVisible ? '▼' : '▲';
      }
    });
  }

  const regenApiTokenBtn = document.getElementById('regenApiTokenBtn');
  if (regenApiTokenBtn) {
    regenApiTokenBtn.addEventListener('click', async () => {
      if (!confirm('API 전송 토큰을 새로 재발급하시겠습니까?\n기존에 등록된 스마트폰 단축어 및 북마클릿의 이전 토큰은 즉시 무효화됩니다.')) {
        return;
      }
      try {
        const res = await fetch('/api/token/regenerate', { method: 'POST' });
        const data = await res.json();
        if (res.ok && data.success) {
          const tokenInput = document.getElementById('settingApiToken');
          if (tokenInput) tokenInput.value = data.api_token;
          if (serverInfo) {
            serverInfo.api_token = data.api_token;
            serverInfo.auth_token = data.api_token;
          }
          if (typeof window.updateIphoneFields === 'function') {
            window.updateIphoneFields();
          }
          showToast('새로운 API 전송 토큰이 발급되었습니다!');
        } else {
          showToast(data.error || '토큰 재발급 실패', true);
        }
      } catch (err) {
        showToast('토큰 재발급 중 오류: ' + err.message, true);
      }
    });
  }

  // 아웃바운드 프록시 / VPN 출구 IP 연결 확인 및 ON/OFF 토글 UI
  function updateOutboundProxyUI() {
    const chk = document.getElementById('settingOutboundProxyEnabled');
    const wrapper = document.getElementById('outboundProxyFieldsWrapper');
    if (!chk || !wrapper) return;
    wrapper.style.opacity = chk.checked ? '1' : '0.55';
  }
  window.updateOutboundProxyUI = updateOutboundProxyUI;

  const chkOutboundProxy = document.getElementById('settingOutboundProxyEnabled');
  if (chkOutboundProxy) {
    chkOutboundProxy.addEventListener('change', updateOutboundProxyUI);
  }

  document.querySelectorAll('.btn-proxy-preset').forEach((presetBtn) => {
    presetBtn.addEventListener('click', () => {
      const val = presetBtn.getAttribute('data-proxy-preset') || '';
      const proxyInput = document.getElementById('settingOutboundProxy');
      const enabledChk = document.getElementById('settingOutboundProxyEnabled');
      if (proxyInput && val) {
        proxyInput.value = val;
        if (enabledChk && !enabledChk.checked) {
          enabledChk.checked = true;
          updateOutboundProxyUI();
        }
        showToast(`프록시 주소 프리셋 입력됨: ${val}`);
      }
    });
  });

  const testOutboundProxyBtn = document.getElementById('testOutboundProxyBtn');
  if (testOutboundProxyBtn) {
    testOutboundProxyBtn.addEventListener('click', async () => {
      const enabledChk = document.getElementById('settingOutboundProxyEnabled');
      const proxyInput = document.getElementById('settingOutboundProxy');
      const resultEl = document.getElementById('outboundProxyTestResult');
      const isEnabled = enabledChk ? enabledChk.checked : true;
      const proxyVal = proxyInput ? proxyInput.value.trim() : '';
      if (isEnabled && !proxyVal) {
        if (resultEl) {
          resultEl.style.color = '#f87171';
          resultEl.textContent = '❌ 프록시 스위치가 켜져 있습니다. 프록시 주소를 입력해 주세요.';
        }
        if (proxyInput) proxyInput.focus();
        return;
      }
      testOutboundProxyBtn.disabled = true;
      if (resultEl) {
        resultEl.style.color = 'var(--text-muted)';
        resultEl.textContent = '출구 IP 확인 중...';
      }
      try {
        const res = await fetch('/api/network/egress-test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: isEnabled, proxy: isEnabled ? proxyVal : '' }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          const viaLabel = data.via_proxy
            ? `프록시 경유 (${data.proxy_display})`
            : '직접/기본 회선 (프록시 OFF)';
          if (resultEl) {
            resultEl.style.color = '#34d399';
            resultEl.textContent = `✅ 출구 IP: ${data.egress_ip} · ${viaLabel} (${data.latency_ms}ms)`;
          }
          showToast(`출구 IP 확인 완료: ${data.egress_ip}`);
        } else {
          if (resultEl) {
            resultEl.style.color = '#f87171';
            resultEl.textContent = `❌ ${data.error || '연결 확인 실패'}`;
          }
          showToast(data.error || '출구 IP 확인 실패', true);
        }
      } catch (err) {
        if (resultEl) {
          resultEl.style.color = '#f87171';
          resultEl.textContent = `❌ 연결 확인 오류: ${err.message}`;
        }
        showToast('출구 IP 확인 오류: ' + err.message, true);
      } finally {
        testOutboundProxyBtn.disabled = false;
      }
    });
  }

  // Kone.gg 감시자 UI 이벤트 바인딩
  const settingKoneAutoCheck = document.getElementById('settingKoneAutoCheck');
  const koneOptionsContainer = document.getElementById('koneOptionsContainer');
  if (settingKoneAutoCheck && koneOptionsContainer) {
    settingKoneAutoCheck.addEventListener('change', () => {
      koneOptionsContainer.style.opacity = settingKoneAutoCheck.checked ? '1' : '0.5';
      koneOptionsContainer.style.pointerEvents = settingKoneAutoCheck.checked ? 'auto' : 'none';
    });
  }

  const koneCheckNowBtn = document.getElementById('koneCheckNowBtn');
  if (koneCheckNowBtn) {
    koneCheckNowBtn.addEventListener('click', async () => {
      koneCheckNowBtn.disabled = true;
      koneCheckNowBtn.innerHTML = '<span class="status-dot pulse"></span> 확인 중...';
      try {
        const res = await fetch('/api/kone/check-now', { method: 'POST' });
        const data = await res.json();
        if (res.ok && data.success) {
          if (data.initialized) {
            showToast(`Kone 감시자가 초기화되었습니다 (기존 글 ${data.seeded_count}개 기록됨).`);
          } else if (data.new_posts_count > 0) {
            showToast(`새 글 ${data.new_posts_count}개 발견! ${data.downloads_added}개 다운로드 추가됨`);
          } else {
            showToast('새로 등록된 게시글이 없습니다.');
          }
          await updateKoneStatusUI();
        } else {
          showToast(data.message || data.error || '확인 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 실패: ' + err.message, true);
      } finally {
        koneCheckNowBtn.disabled = false;
        koneCheckNowBtn.innerHTML = '⚡ 지금 즉시 새 글 확인';
      }
    });
  }

  const koneRescanLatestBtn = document.getElementById('koneRescanLatestBtn');
  if (koneRescanLatestBtn) {
    koneRescanLatestBtn.addEventListener('click', async () => {
      koneRescanLatestBtn.disabled = true;
      koneRescanLatestBtn.textContent = '스캔 중...';
      try {
        const res = await fetch('/api/kone/reset', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ recheck_latest_count: 1 }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          showToast(`최신 게시글 1개를 다시 스캔했습니다. (${data.downloads_added || 0}개 다운로드 추가됨)`);
          await updateKoneStatusUI();
        } else {
          showToast(data.message || data.error || '재스캔 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 실패: ' + err.message, true);
      } finally {
        koneRescanLatestBtn.disabled = false;
        koneRescanLatestBtn.textContent = '🔁 최신 글 다시 스캔';
      }
    });
  }

  const koneResetWatermarkBtn = document.getElementById('koneResetWatermarkBtn');
  if (koneResetWatermarkBtn) {
    koneResetWatermarkBtn.addEventListener('click', async () => {
      if (!confirm('현재 게시판의 최신 글을 새로운 감시 기준점으로 재설정하시겠습니까?\n(현재 올라와 있는 기존 글들은 건너뛰고, 이후 새로 올라오는 글부터 다운로드합니다.)')) {
        return;
      }
      koneResetWatermarkBtn.disabled = true;
      koneResetWatermarkBtn.textContent = '재설정 중...';
      try {
        const res = await fetch('/api/kone/reset', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ recheck_latest_count: 0 }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          const cpTitle = data.last_checked_post && data.last_checked_post.title ? data.last_checked_post.title : '';
          showToast(cpTitle ? `기준점 재설정 완료: [${cpTitle}]` : '감시 기준점이 현재 게시판 최신 글로 재설정되었습니다.');
          await updateKoneStatusUI();
        } else {
          showToast(data.message || data.error || '기준점 재설정 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 실패: ' + err.message, true);
      } finally {
        koneResetWatermarkBtn.disabled = false;
        koneResetWatermarkBtn.textContent = '📌 기준점 재설정';
      }
    });
  }

  // 스마트폰 연동 안내 필드 초기화
  initIphoneModal();

  // 모달 배경 클릭 시 닫기
  if (settingsModal) {
    settingsModal.addEventListener('click', (e) => {
      if (e.target === settingsModal) settingsModal.classList.remove('show');
    });
  }
}

function initIphoneModal() {
  const shortcutPreview = document.getElementById('shortcutUrlPreview');
  const bookmarkletPreview = document.getElementById('bookmarkletCodePreview');
  const androidBookmarkletPreview = document.getElementById('androidBookmarkletPreview');
  const androidShortcutUrlPreview = document.getElementById('androidShortcutUrlPreview');
  const pwaServerUrl = document.getElementById('pwaServerUrl');
  const copyShortcutBtn = document.getElementById('copyShortcutUrlBtn');
  const copyBookmarkletBtn = document.getElementById('copyBookmarkletBtn');
  const copyAndroidBookmarkletBtn = document.getElementById('copyAndroidBookmarkletBtn');
  const copyAndroidShortcutBtn = document.getElementById('copyAndroidShortcutBtn');

  function updateIphoneFields() {
    let base = window.location.origin;
    if (serverInfo && serverInfo.public_url) {
      base = serverInfo.public_url;
    } else if (base.includes('localhost') || base.includes('127.0.0.1')) {
      if (serverInfo && serverInfo.connect_urls && serverInfo.connect_urls.length > 0) {
        base = serverInfo.connect_urls[0];
      }
    }
    const token = (serverInfo && (serverInfo.api_token || serverInfo.auth_token)) ? (serverInfo.api_token || serverInfo.auth_token) : '';

    if (shortcutPreview) {
      shortcutPreview.value = `${base}/add?token=${token}&url=[단축어 입력]`;
    }
    const bookmarkletCode = `javascript:(()=>{const s=window.getSelection?String(window.getSelection()).trim():'';location.href='${base}/add?token=${token}&back=1&referer='+encodeURIComponent(location.href)+'&url='+encodeURIComponent(s||location.href);})();`;
    if (bookmarkletPreview) {
      bookmarkletPreview.value = bookmarkletCode;
    }
    if (androidBookmarkletPreview) {
      androidBookmarkletPreview.value = bookmarkletCode;
    }
    if (androidShortcutUrlPreview) {
      androidShortcutUrlPreview.value = `${base}/add?token=${token}&url={text}`;
    }
    if (pwaServerUrl) {
      pwaServerUrl.textContent = base;
    }
  }

  window.updateIphoneFields = updateIphoneFields;

  // 탭 전환
  const iphoneTabs = document.querySelectorAll('[data-iphone-tab]');
  iphoneTabs.forEach((btn) => {
    btn.addEventListener('click', () => {
      iphoneTabs.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');

      const targetTab = btn.dataset.iphoneTab;
      document.querySelectorAll('.iphone-tab-pane').forEach((pane) => {
        pane.style.display = 'none';
      });

      if (targetTab === 'shortcut') {
        const el = document.getElementById('iphoneTabShortcut');
        if (el) el.style.display = 'block';
      } else if (targetTab === 'android') {
        const el = document.getElementById('iphoneTabAndroid');
        if (el) el.style.display = 'block';
      } else if (targetTab === 'bookmarklet') {
        const el = document.getElementById('iphoneTabBookmarklet');
        if (el) el.style.display = 'block';
      } else if (targetTab === 'pwa') {
        const el = document.getElementById('iphoneTabPwa');
        if (el) el.style.display = 'block';
      } else if (targetTab === 'external') {
        const el = document.getElementById('iphoneTabExternal');
        if (el) el.style.display = 'block';
      }
    });
  });

  // 복사 버튼
  const setupCopyBtn = (btn, input, msg) => {
    if (btn && input) {
      btn.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(input.value);
          showToast(msg);
        } catch (err) {
          showToast('복사 권한이 필요합니다.');
        }
      });
    }
  };

  setupCopyBtn(copyShortcutBtn, shortcutPreview, '아이폰 단축어 주소가 복사되었습니다!');
  setupCopyBtn(copyBookmarkletBtn, bookmarkletPreview, '북마클릿 코드가 복사되었습니다!');
  setupCopyBtn(copyAndroidBookmarkletBtn, androidBookmarkletPreview, '안드로이드 북마클릿 코드가 복사되었습니다!');
  setupCopyBtn(copyAndroidShortcutBtn, androidShortcutUrlPreview, '안드로이드 HTTP Shortcuts 주소가 복사되었습니다!');
}

function initTabs() {
  const tabs = document.querySelectorAll('.jobs-header .tab-btn');
  tabs.forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab;
      switchTab(target);
    });
  });
}

function switchTab(tab) {
  currentTab = tab;
  currentPage = 1;
  document.querySelectorAll('.tab-btn').forEach((b) => {
    b.classList.toggle('active', b.dataset.tab === tab);
  });
  renderJobs();
}

// 작업 제어 API 호출 함수들
async function runJobApiAction(url, method = 'POST', body = null, errorLabel = '작업 처리에 실패했습니다.') {
  try {
    const opts = { method };
    if (body !== null) {
      opts.headers = { 'Content-Type': 'application/json' };
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      showToast(data.error || errorLabel, true);
      return false;
    }
    return true;
  } catch (err) {
    showToast(`${errorLabel} (${err.message})`, true);
    return false;
  }
}

window.pauseJob = async function (id) {
  await runJobApiAction(`/api/jobs/${id}/pause`, 'POST', null, '일시정지 요청 실패');
};

window.resumeJob = async function (id) {
  await runJobApiAction(`/api/jobs/${id}/resume`, 'POST', null, '재개 요청 실패');
};

window.cancelJob = async function (id) {
  await runJobApiAction(`/api/jobs/${id}/cancel`, 'POST', null, '취소 요청 실패');
};

window.retryJob = async function (id) {
  await runJobApiAction(`/api/jobs/${id}/retry`, 'POST', null, '재시도 요청 실패');
};

window.forceDownloadJob = async function (id) {
  const ok = await runJobApiAction(
    `/api/jobs/${id}/retry`,
    'POST',
    { force: true, allow_html: true },
    '강제 다운로드 요청에 실패했습니다.'
  );
  if (ok) {
    showToast('HTML/콘텐츠 차단을 무시하고 강제 다운로드를 시작합니다.');
  }
};

window.deleteJob = async function (id) {
  await runJobApiAction(`/api/jobs/${id}`, 'DELETE', null, '작업 삭제 실패');
};

function getGroupJobs(groupId) {
  return Array.from(jobsMap.values()).filter((j) => (j.group_id || j.id) === groupId);
}

window.toggleJobGroup = function (groupId) {
  if (expandedGroups.has(groupId)) {
    expandedGroups.delete(groupId);
  } else {
    expandedGroups.add(groupId);
  }
  const container = document.getElementById(`group-children-${groupId}`);
  const card = document.getElementById(`group-${groupId}`);
  if (container && card) {
    const isExp = expandedGroups.has(groupId);
    container.classList.toggle('show', isExp);
    const btn = card.querySelector('.btn-group-toggle');
    if (btn) {
      btn.classList.toggle('expanded', isExp);
      const count = getGroupJobs(groupId).length;
      btn.innerHTML = `<span>${isExp ? `📂 파일 ${count}개 접기 ▲` : `📂 파일 ${count}개 보기 ▼`}</span>`;
    }
  } else {
    renderJobs();
  }
};

window.pauseGroup = async function (groupId) {
  const targets = getGroupJobs(groupId).filter((j) => ['downloading', 'queued'].includes(j.status));
  await Promise.all(targets.map((j) => runJobApiAction(`/api/jobs/${j.id}/pause`, 'POST', null, '일시정지 요청 실패')));
};

window.resumeGroup = async function (groupId) {
  const targets = getGroupJobs(groupId).filter((j) => j.status === 'paused');
  await Promise.all(targets.map((j) => runJobApiAction(`/api/jobs/${j.id}/resume`, 'POST', null, '재개 요청 실패')));
};

window.retryGroup = async function (groupId) {
  const all = getGroupJobs(groupId);
  const failed = all.filter((j) => ['failed', 'cancelled'].includes(j.status));
  const targets = failed.length > 0 ? failed : all;
  await Promise.all(targets.map((j) => runJobApiAction(`/api/jobs/${j.id}/retry`, 'POST', null, '재시도 요청 실패')));
};

window.forceDownloadGroup = async function (groupId) {
  const targets = getGroupJobs(groupId).filter((j) => isForceDownloadEligible(j));
  if (targets.length === 0) return;
  const results = await Promise.all(
    targets.map((j) =>
      runJobApiAction(
        `/api/jobs/${j.id}/retry`,
        'POST',
        { force: true, allow_html: true },
        '강제 다운로드 요청 실패'
      )
    )
  );
  const okCount = results.filter(Boolean).length;
  if (okCount > 0) {
    showToast(`차단된 ${okCount}개 항목을 강제 다운로드합니다.`);
  }
};

window.cancelGroup = async function (groupId) {
  const targets = getGroupJobs(groupId).filter((j) =>
    ['downloading', 'queued', 'resolving', 'paused'].includes(j.status)
  );
  await Promise.all(targets.map((j) => runJobApiAction(`/api/jobs/${j.id}/cancel`, 'POST', null, '취소 요청 실패')));
};

window.deleteGroup = async function (groupId) {
  const targets = getGroupJobs(groupId);
  if (targets.length === 0) return;
  expandedGroups.delete(groupId);
  await Promise.all(targets.map((j) => runJobApiAction(`/api/jobs/${j.id}`, 'DELETE', null, '그룹 삭제 실패')));
};

// ==========================================
// 5. 설정 모달
// ==========================================

async function openSettings() {
  try {
    const res = await fetch('/api/settings');
    if (res.status === 401) {
      window.location.href = '/login';
      return;
    }
    if (res.ok) {
      const data = await res.json();
      settingDownloadDir.value = data.download_dir || '';
      if (settingPort) settingPort.value = data.port || 7971;
      settingMaxWorkers.value = data.max_concurrent_downloads || 3;
      settingGofileToken.value = data.gofile_token || '';
      const settingGofileProxy = document.getElementById('settingGofileProxy');
      if (settingGofileProxy) settingGofileProxy.value = data.gofile_proxy || '';
      const settingOutboundProxyEnabled = document.getElementById('settingOutboundProxyEnabled');
      if (settingOutboundProxyEnabled) settingOutboundProxyEnabled.checked = Boolean(data.outbound_proxy_enabled);
      const settingOutboundProxyMode = document.getElementById('settingOutboundProxyMode');
      if (settingOutboundProxyMode) settingOutboundProxyMode.value = data.outbound_proxy_mode || 'on_failure';
      const settingOutboundProxy = document.getElementById('settingOutboundProxy');
      if (settingOutboundProxy) settingOutboundProxy.value = data.outbound_proxy || '';
      const outboundProxyTestResult = document.getElementById('outboundProxyTestResult');
      if (outboundProxyTestResult) outboundProxyTestResult.textContent = '';
      if (typeof window.updateOutboundProxyUI === 'function') window.updateOutboundProxyUI();
      if (settingTeraboxCookie) settingTeraboxCookie.value = data.terabox_cookie || '';
      if (settingNaverCafeCookie) settingNaverCafeCookie.value = data.naver_cafe_cookie || '';
      const settingGdriveClientId = document.getElementById('settingGdriveClientId');
      const settingGdriveClientSecret = document.getElementById('settingGdriveClientSecret');
      const settingGdriveAutoCopyOnQuota = document.getElementById('settingGdriveAutoCopyOnQuota');
      const settingGdriveDeleteTempCopy = document.getElementById('settingGdriveDeleteTempCopy');
      if (settingGdriveClientId) settingGdriveClientId.value = data.gdrive_client_id || '';
      if (settingGdriveClientSecret) settingGdriveClientSecret.value = data.gdrive_client_secret || '';
      if (settingGdriveAutoCopyOnQuota) settingGdriveAutoCopyOnQuota.checked = data.gdrive_auto_copy_on_quota !== false;
      if (settingGdriveDeleteTempCopy) settingGdriveDeleteTempCopy.checked = data.gdrive_delete_temp_copy !== false;
      updateGdriveOauthBadgeUI(Boolean(data.gdrive_oauth_connected), data.gdrive_account_email || '');
      const gdriveStatusMsg = document.getElementById('gdriveOauthStatusMsg');
      if (gdriveStatusMsg) {
        gdriveStatusMsg.style.display = 'none';
        gdriveStatusMsg.textContent = '';
      }
      const gdriveManualBox = document.getElementById('gdriveManualCodeBox');
      if (gdriveManualBox) gdriveManualBox.style.display = 'none';
      const autoPwdVal = data.auto_passwords || data.terabox_password || '';
      const settingAutoPasswords = document.getElementById('settingAutoPasswords');
      if (settingAutoPasswords) settingAutoPasswords.value = autoPwdVal;
      const settingIgnoredUrls = document.getElementById('settingIgnoredUrls');
      if (settingIgnoredUrls) settingIgnoredUrls.value = data.ignored_urls || '';
      const settingTeraboxPassword = document.getElementById('settingTeraboxPassword');
      if (settingTeraboxPassword) settingTeraboxPassword.value = data.terabox_password || autoPwdVal;

      const settingTeraboxMode = document.getElementById('settingTeraboxMode');
      const settingTeraboxSavePath = document.getElementById('settingTeraboxSavePath');
      if (settingTeraboxMode && data.terabox_mode) settingTeraboxMode.value = data.terabox_mode;
      if (settingTeraboxSavePath) settingTeraboxSavePath.value = data.terabox_save_path || '/';

      const settingAutoSubfolder = document.getElementById('settingAutoSubfolder');
      const settingSubfolderRule = document.getElementById('settingSubfolderRule');
      const settingCheckDuplicateUrl = document.getElementById('settingCheckDuplicateUrl');
      if (settingAutoSubfolder) settingAutoSubfolder.checked = data.auto_subfolder !== false;
      if (settingSubfolderRule && data.subfolder_rule) settingSubfolderRule.value = data.subfolder_rule;
      if (settingCheckDuplicateUrl) settingCheckDuplicateUrl.checked = data.check_duplicate_url !== false;
      const settingCaptureSourcePage = document.getElementById('settingCaptureSourcePage');
      if (settingCaptureSourcePage) settingCaptureSourcePage.checked = Boolean(data.capture_source_page);
      const settingSaveSourceUrlLink = document.getElementById('settingSaveSourceUrlLink');
      if (settingSaveSourceUrlLink) settingSaveSourceUrlLink.checked = Boolean(data.save_source_url_link);
      const settingIgnoreSslCerts = document.getElementById('settingIgnoreSslCerts');
      if (settingIgnoreSslCerts) settingIgnoreSslCerts.checked = Boolean(data.ignore_ssl_certs);
      const settingAllowHtmlDownloads = document.getElementById('settingAllowHtmlDownloads');
      if (settingAllowHtmlDownloads) settingAllowHtmlDownloads.checked = Boolean(data.allow_html_downloads);
      const settingAutoDownloadMaxGb = document.getElementById('settingAutoDownloadMaxGb');
      if (settingAutoDownloadMaxGb) settingAutoDownloadMaxGb.value = Number(data.auto_download_max_gb || 0);
      const settingAria2HttpEnabled = document.getElementById('settingAria2HttpEnabled');
      if (settingAria2HttpEnabled) settingAria2HttpEnabled.checked = Boolean(data.aria2_http_enabled);
      const settingAria2HttpSplit = document.getElementById('settingAria2HttpSplit');
      if (settingAria2HttpSplit) settingAria2HttpSplit.value = data.aria2_http_split || 8;

      const settingAuthUsername = document.getElementById('settingAuthUsername');
      const settingAuthPassword = document.getElementById('settingAuthPassword');
      const settingAuthPasswordConfirm = document.getElementById('settingAuthPasswordConfirm');
      if (settingAuthUsername) settingAuthUsername.value = data.auth_username || 'admin';
      if (settingAuthPassword) settingAuthPassword.value = '';
      if (settingAuthPasswordConfirm) settingAuthPasswordConfirm.value = '';
      validateAuthPasswordMatch();

      const settingSessionLifetime = document.getElementById('settingSessionLifetime');
      if (settingSessionLifetime && data.session_lifetime_days) {
        settingSessionLifetime.value = String(data.session_lifetime_days);
      }

      const settingApiToken = document.getElementById('settingApiToken');
      if (settingApiToken) settingApiToken.value = data.api_token || '';

      // Kone.gg 설정 채우기
      const settingKoneAutoCheck = document.getElementById('settingKoneAutoCheck');
      const settingKoneBoardUrl = document.getElementById('settingKoneBoardUrl');
      const settingKoneInterval = document.getElementById('settingKoneInterval');
      const settingKoneSubfolder = document.getElementById('settingKoneSubfolder');
      const koneOptionsContainer = document.getElementById('koneOptionsContainer');

      if (settingKoneAutoCheck) {
        settingKoneAutoCheck.checked = Boolean(data.kone_auto_check);
        if (koneOptionsContainer) {
          koneOptionsContainer.style.opacity = data.kone_auto_check ? '1' : '0.5';
          koneOptionsContainer.style.pointerEvents = data.kone_auto_check ? 'auto' : 'none';
        }
      }
      if (settingKoneBoardUrl) settingKoneBoardUrl.value = data.kone_board_url || 'https://kone.gg/s/retrogame';
      if (settingKoneInterval) settingKoneInterval.value = data.kone_check_interval_sec || 180;
      if (settingKoneSubfolder) settingKoneSubfolder.checked = data.kone_subfolder !== false;

      updateKoneStatusUI();
      if (typeof loadWatcherPluginsUI === 'function') {
        loadWatcherPluginsUI();
      }
      if (data && data.api_token && serverInfo) {
        serverInfo.api_token = data.api_token;
        serverInfo.auth_token = data.api_token;
      }
      if (typeof window.updateIphoneFields === 'function') {
        window.updateIphoneFields();
      }

      settingsModal.classList.add('show');
    }
  } catch (err) {
    showToast('설정 조회 실패', true);
  }
}

async function saveSettings(e) {
  e.preventDefault();
  const settingAutoSubfolder = document.getElementById('settingAutoSubfolder');
  const settingSubfolderRule = document.getElementById('settingSubfolderRule');
  const settingTeraboxMode = document.getElementById('settingTeraboxMode');
  const settingTeraboxSavePath = document.getElementById('settingTeraboxSavePath');

  let newPort = null;
  if (settingPort) {
    const parsedPort = parseInt(settingPort.value, 10);
    if (isNaN(parsedPort) || parsedPort < 1 || parsedPort > 65535) {
      showToast('포트 번호는 1 ~ 65535 사이의 숫자여야 합니다.', true);
      settingPort.focus();
      return;
    }
    newPort = parsedPort;
  }

  const payload = {
    download_dir: settingDownloadDir.value.trim(),
    max_concurrent_downloads: parseInt(settingMaxWorkers.value, 10) || 3,
    gofile_token: settingGofileToken.value.trim(),
    gofile_proxy: document.getElementById('settingGofileProxy') ? document.getElementById('settingGofileProxy').value.trim() : '',
    outbound_proxy_enabled: document.getElementById('settingOutboundProxyEnabled') ? document.getElementById('settingOutboundProxyEnabled').checked : false,
    outbound_proxy_mode: document.getElementById('settingOutboundProxyMode') ? document.getElementById('settingOutboundProxyMode').value : 'on_failure',
    outbound_proxy: document.getElementById('settingOutboundProxy') ? document.getElementById('settingOutboundProxy').value.trim() : '',
    terabox_cookie: settingTeraboxCookie ? settingTeraboxCookie.value.trim() : '',
    naver_cafe_cookie: settingNaverCafeCookie ? settingNaverCafeCookie.value.trim() : '',
    auto_passwords: document.getElementById('settingAutoPasswords') ? document.getElementById('settingAutoPasswords').value.trim() : (document.getElementById('settingTeraboxPassword') ? document.getElementById('settingTeraboxPassword').value.trim() : ''),
    terabox_password: document.getElementById('settingAutoPasswords') ? document.getElementById('settingAutoPasswords').value.trim() : (document.getElementById('settingTeraboxPassword') ? document.getElementById('settingTeraboxPassword').value.trim() : ''),
    ignored_urls: document.getElementById('settingIgnoredUrls') ? document.getElementById('settingIgnoredUrls').value.trim() : '',
    terabox_mode: settingTeraboxMode ? settingTeraboxMode.value : 'download',
    terabox_save_path: settingTeraboxSavePath ? (settingTeraboxSavePath.value.trim() || '/') : '/',
    auto_subfolder: settingAutoSubfolder ? settingAutoSubfolder.checked : true,
    subfolder_rule: settingSubfolderRule ? settingSubfolderRule.value : 'package_or_title',
  };

  if (newPort !== null) {
    payload.port = newPort;
  }

  const settingAuthUsername = document.getElementById('settingAuthUsername');
  const settingAuthPassword = document.getElementById('settingAuthPassword');
  const settingAuthPasswordConfirm = document.getElementById('settingAuthPasswordConfirm');
  if (settingAuthUsername && settingAuthUsername.value.trim()) {
    payload.auth_username = settingAuthUsername.value.trim();
  }

  const rawNewPw = settingAuthPassword ? settingAuthPassword.value.trim() : '';
  const rawConfirmPw = settingAuthPasswordConfirm ? settingAuthPasswordConfirm.value.trim() : '';

  if (rawNewPw) {
    if (!rawConfirmPw) {
      showToast('새 비밀번호 확인을 한 번 더 입력해주세요.', true);
      if (settingAuthPasswordConfirm) settingAuthPasswordConfirm.focus();
      return;
    }
    if (rawNewPw !== rawConfirmPw) {
      showToast('새 비밀번호와 비밀번호 확인이 일치하지 않습니다.', true);
      if (settingAuthPasswordConfirm) settingAuthPasswordConfirm.focus();
      return;
    }
    payload.auth_password = rawNewPw;
    payload.auth_password_confirm = rawConfirmPw;
  }

  const settingSessionLifetime = document.getElementById('settingSessionLifetime');
  if (settingSessionLifetime) {
    payload.session_lifetime_days = parseInt(settingSessionLifetime.value, 10) || 30;
  }

  // Kone.gg 설정 저장 페이로드
  const settingKoneAutoCheck = document.getElementById('settingKoneAutoCheck');
  const settingKoneBoardUrl = document.getElementById('settingKoneBoardUrl');
  const settingKoneInterval = document.getElementById('settingKoneInterval');
  const settingKoneSubfolder = document.getElementById('settingKoneSubfolder');

  if (settingKoneAutoCheck) payload.kone_auto_check = settingKoneAutoCheck.checked;
  if (settingKoneBoardUrl) payload.kone_board_url = settingKoneBoardUrl.value.trim() || 'https://kone.gg/s/retrogame';
  if (settingKoneInterval) payload.kone_check_interval_sec = parseInt(settingKoneInterval.value, 10) || 180;
  if (settingKoneSubfolder) payload.kone_subfolder = settingKoneSubfolder.checked;

  const settingCheckDuplicateUrl = document.getElementById('settingCheckDuplicateUrl');
  if (settingCheckDuplicateUrl) payload.check_duplicate_url = settingCheckDuplicateUrl.checked;
  const settingCaptureSourcePage = document.getElementById('settingCaptureSourcePage');
  if (settingCaptureSourcePage) payload.capture_source_page = settingCaptureSourcePage.checked;
  const settingSaveSourceUrlLink = document.getElementById('settingSaveSourceUrlLink');
  if (settingSaveSourceUrlLink) payload.save_source_url_link = settingSaveSourceUrlLink.checked;
  const settingIgnoreSslCerts = document.getElementById('settingIgnoreSslCerts');
  if (settingIgnoreSslCerts) payload.ignore_ssl_certs = settingIgnoreSslCerts.checked;
  const settingAllowHtmlDownloads = document.getElementById('settingAllowHtmlDownloads');
  if (settingAllowHtmlDownloads) payload.allow_html_downloads = settingAllowHtmlDownloads.checked;
  const settingAutoDownloadMaxGb = document.getElementById('settingAutoDownloadMaxGb');
  if (settingAutoDownloadMaxGb) {
    payload.auto_download_max_gb = Math.max(0, Math.min(10000, parseInt(settingAutoDownloadMaxGb.value, 10) || 0));
  }
  if (payload.outbound_proxy_enabled && !payload.outbound_proxy) {
    showToast('전역 아웃바운드 프록시를 켜려면 프록시 주소를 입력해 주세요.', true);
    const outInput = document.getElementById('settingOutboundProxy');
    if (outInput) outInput.focus();
    return;
  }
  const settingAria2HttpEnabled = document.getElementById('settingAria2HttpEnabled');
  if (settingAria2HttpEnabled) payload.aria2_http_enabled = settingAria2HttpEnabled.checked;
  const settingAria2HttpSplit = document.getElementById('settingAria2HttpSplit');
  if (settingAria2HttpSplit) payload.aria2_http_split = parseInt(settingAria2HttpSplit.value, 10) || 8;

  const settingGdriveClientId = document.getElementById('settingGdriveClientId');
  const settingGdriveClientSecret = document.getElementById('settingGdriveClientSecret');
  const settingGdriveAutoCopyOnQuota = document.getElementById('settingGdriveAutoCopyOnQuota');
  const settingGdriveDeleteTempCopy = document.getElementById('settingGdriveDeleteTempCopy');
  if (settingGdriveClientId) payload.gdrive_client_id = settingGdriveClientId.value.trim();
  if (settingGdriveClientSecret) payload.gdrive_client_secret = settingGdriveClientSecret.value.trim();
  if (settingGdriveAutoCopyOnQuota) payload.gdrive_auto_copy_on_quota = settingGdriveAutoCopyOnQuota.checked;
  if (settingGdriveDeleteTempCopy) payload.gdrive_delete_temp_copy = settingGdriveDeleteTempCopy.checked;

  try {
    const res = await fetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (res.status === 401) {
      window.location.href = '/login';
      return;
    }
    const resData = await res.json().catch(() => ({}));
    if (res.ok && resData.success !== false) {
      const isPortChanged = serverInfo && newPort && serverInfo.port && newPort !== serverInfo.port;
      if (isPortChanged) {
        showToast(`설정이 저장되었습니다. 변경된 포트(${newPort})는 서버 재시작 후 적용됩니다.`);
        serverInfo.port = newPort;
      } else {
        showToast('설정이 성공적으로 저장되었습니다.');
      }
      settingsModal.classList.remove('show');
      if (downloadDirText) {
        downloadDirText.textContent = payload.download_dir;
      }
      refreshStorageInfo(true);
      if (serverInfo) {
        serverInfo.terabox_mode = payload.terabox_mode;
        serverInfo.terabox_password = payload.terabox_password || '';
        serverInfo.auto_passwords = payload.auto_passwords || payload.terabox_password || '';
        serverInfo.capture_source_page = Boolean(payload.capture_source_page);
        serverInfo.save_source_url_link = Boolean(payload.save_source_url_link);
      }

      const teraboxPwdInput = document.getElementById('teraboxPwdInput');
      if (teraboxPwdInput) {
        teraboxPwdInput.placeholder = '공유 암호 (비워두면 등록 암호 자동 시도)';
      }
      if (payload.auth_username) {
        const currentUsernameText = document.getElementById('currentUsernameText');
        if (currentUsernameText) currentUsernameText.textContent = payload.auth_username;
        if (serverInfo) serverInfo.username = payload.auth_username;
      }
      updateKoneStatusUI();
      if (typeof loadWatcherPluginsUI === 'function') {
        loadWatcherPluginsUI();
      }
      if (resData && resData.api_token && serverInfo) {
        serverInfo.api_token = resData.api_token;
        serverInfo.auth_token = resData.api_token;
      }
      if (typeof window.updateIphoneFields === 'function') {
        window.updateIphoneFields();
      }
    } else {
      showToast(resData.error || '설정 저장 실패', true);
    }
  } catch (err) {
    showToast('설정 저장 실패', true);
  }
}

function validateAuthPasswordMatch() {
  const settingAuthPassword = document.getElementById('settingAuthPassword');
  const settingAuthPasswordConfirm = document.getElementById('settingAuthPasswordConfirm');
  const helpEl = document.getElementById('settingAuthPasswordConfirmHelp');
  if (!settingAuthPassword || !settingAuthPasswordConfirm || !helpEl) return;

  const pw = settingAuthPassword.value.trim();
  const confirm = settingAuthPasswordConfirm.value.trim();

  if (!pw && !confirm) {
    helpEl.textContent = '비밀번호 변경 시 오입력을 방지하기 위해 동일하게 한 번 더 입력해주세요.';
    helpEl.style.color = '';
    settingAuthPasswordConfirm.style.borderColor = '';
    return;
  }

  if (pw && !confirm) {
    helpEl.textContent = '새 비밀번호 확인을 한 번 더 입력해주세요.';
    helpEl.style.color = '#f59e0b';
    settingAuthPasswordConfirm.style.borderColor = '#f59e0b';
    return;
  }

  if (pw === confirm) {
    helpEl.innerHTML = '<span style="color: #34d399; font-weight: 600;">✓ 새 비밀번호가 일치합니다.</span>';
    settingAuthPasswordConfirm.style.borderColor = '#10b981';
  } else {
    helpEl.innerHTML = '<span style="color: #f87171; font-weight: 600;">✕ 새 비밀번호가 일치하지 않습니다. 다시 확인해주세요.</span>';
    settingAuthPasswordConfirm.style.borderColor = '#ef4444';
  }
}

async function updateKoneStatusUI() {
  const badge = document.getElementById('koneStatusBadge');
  const text = document.getElementById('koneStatusText');
  if (!text) return;
  try {
    const res = await fetch('/api/kone/status');
    if (!res.ok) return;
    const data = await res.json();
    if (!data.enabled) {
      if (badge) badge.style.background = '#64748b';
      text.textContent = '비활성화됨 (체크 시 활성화)';
    } else {
      if (badge) badge.style.background = '#22c55e';
      const lastTimeStr = data.last_check_time
        ? new Date(data.last_check_time * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
        : '기록 없음';
      const msg = data.last_status && data.last_status.message ? ` (${data.last_status.message})` : '';
      text.textContent = `감시 작동 중 • 최근 확인: ${lastTimeStr} • 누적 ${data.seen_posts_count || 0}개 확인됨${msg}`;
    }

    // 현재 감시 기준점(마지막 확인 게시글) 렌더링
    const watermarkContent = document.getElementById('koneWatermarkContent');
    if (watermarkContent) {
      const cp = data.last_checked_post;
      if (cp && cp.title) {
        const catBadge = cp.category
          ? `<span style="display:inline-block; padding:1px 6px; border-radius:4px; background:rgba(99,102,241,0.2); color:#a5b4fc; font-size:0.72rem; font-weight:600; margin-right:6px;">${escapeHtml(cp.category)}</span>`
          : '';
        const safeCpUrl = safeLinkUrl(cp.url);
        const titleHtml = safeCpUrl
          ? `<a href="${escapeHtml(safeCpUrl)}" target="_blank" rel="noopener noreferrer" style="color:#fff; font-weight:700; text-decoration:underline;">${escapeHtml(cp.title)} ↗</a>`
          : `<strong style="color:#fff;">${escapeHtml(cp.title)}</strong>`;
        const metaParts = [];
        if (cp.id) metaParts.push(`ID: ${escapeHtml(cp.id)}`);
        if (cp.post_time) metaParts.push(`작성: ${escapeHtml(cp.post_time)}`);
        if (cp.checked_at) metaParts.push(`확인 시각: ${escapeHtml(cp.checked_at)}`);
        if (cp.message) metaParts.push(`상태: ${escapeHtml(cp.message)}`);
        watermarkContent.innerHTML = `
          <div style="display:flex; align-items:center; flex-wrap:wrap; gap:4px; margin-bottom:2px;">
            ${catBadge}${titleHtml}
          </div>
          <div style="font-size:0.75rem; color:#cbd5e1;">
            ${metaParts.join(' • ')}
          </div>
        `;
      } else if ((data.seen_posts_count || 0) > 0) {
        watermarkContent.innerHTML = `기존 게시글 <strong>${data.seen_posts_count}개</strong>가 확인 완료로 등록되어 있습니다. <strong>⚡ 지금 즉시 새 글 확인</strong>을 누르면 최신 기준점 글 제목이 표시됩니다.`;
      } else {
        watermarkContent.innerHTML = `아직 확인된 게시글 기준점이 없습니다. <strong>⚡ 지금 즉시 새 글 확인</strong> 또는 <strong>📌 기준점 재설정</strong>을 눌러주세요.`;
      }
    }

    // 최근 감시 게시글 처리 내역 렌더링
    const logsContainer = document.getElementById('koneRecentLogsContainer');
    const logsList = document.getElementById('koneRecentLogs');
    if (logsContainer && logsList) {
      if (data.recent_logs && data.recent_logs.length > 0) {
        logsContainer.style.display = 'block';
        logsList.innerHTML = data.recent_logs.slice().reverse().map((log) => {
          let icon = '📝';
          let color = '#94a3b8';
          if (log.status === 'success') { icon = '✅'; color = '#4ade80'; }
          else if (log.status === 'failed') { icon = '❌'; color = '#f87171'; }
          else if (log.status === 'duplicate') { icon = '⚠️'; color = '#cbd5e1'; }
          else if (log.status === 'no_links') { icon = 'ℹ️'; color = '#94a3b8'; }
          else if (log.status === 'seeded') { icon = '📌'; color = '#34d399'; }
          else if (log.status === 'unprocessed_links') { icon = '📦'; color = '#fbbf24'; }
          const canManualDownload = (log.status === 'unprocessed_links' || log.status === 'failed') && log.url;
          const dlBtnHtml = canManualDownload
            ? `<button type="button" class="btn btn-secondary" style="font-size:0.68rem; padding:1px 6px; margin-left:4px; flex-shrink:0;" data-kone-url="${escapeHtml(log.url || '')}" data-kone-title="${escapeHtml(log.title || '')}" data-kone-id="${escapeHtml(log.id || '')}" onclick="window.downloadKonePostFromBtn(this)">⬇️ 받기</button>`
            : '';

          const safeLogUrl = safeLinkUrl(log.url);
          return `<div style="display:flex; justify-content:space-between; align-items:center; padding:3px 0; border-bottom:1px solid rgba(255,255,255,0.04); gap:6px;">
            <span style="color:${color}; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:80%;">
              ${icon} ${safeLogUrl ? `<a href="${escapeHtml(safeLogUrl)}" target="_blank" rel="noopener noreferrer" style="color:inherit; font-weight:600; text-decoration:none;">${escapeHtml(log.title || '게시글')} ↗</a>` : `<strong>${escapeHtml(log.title || '게시글')}</strong>`}: ${escapeHtml(log.message || '')}
            </span>
            <span style="color:var(--text-muted); font-size:0.7rem; flex-shrink:0; display:flex; align-items:center; gap:4px;">${dlBtnHtml}${escapeHtml(log.time || '')}</span>
          </div>`;
        }).join('');
      } else {
        logsContainer.style.display = 'none';
      }
      if (data.recent_logs && data.recent_logs.some((lg) => lg.status === 'seeded') && !window._koneUpgradingSeeded) {
        window._koneUpgradingSeeded = true;
        fetch('/api/kone/check-now', { method: 'POST' })
          .then((r) => r.ok ? updateKoneStatusUI() : null)
          .catch(() => { })
          .finally(() => { window._koneUpgradingSeeded = false; });
      }
    }
  } catch (err) {
    // 무시
  }
}

window.downloadKonePostFromBtn = async function (btn) {
  if (!btn) return;
  const url = btn.dataset.koneUrl || '';
  const title = btn.dataset.koneTitle || '';
  const id = btn.dataset.koneId || '';
  btn.disabled = true;
  btn.textContent = '추출 중...';
  try {
    await window.downloadKonePost(url, title, id);
  } finally {
    btn.disabled = false;
    btn.textContent = '⬇️ 받기';
  }
};

window.downloadKonePost = async function (url, title, id) {
  try {
    showToast(`[${title || '게시글'}] 다운로드 링크 추출 중...`);
    const res = await fetch('/api/kone/download-post', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, title, id }),
    });
    const data = await res.json();
    if (res.ok && data.success) {
      showToast(`[${title}]에서 ${data.downloads_added}개 다운로드를 추가했습니다!`);
      await updateKoneStatusUI();
    } else {
      showToast(data.error || '다운로드 추가 실패', true);
    }
  } catch (err) {
    showToast('서버 통신 실패: ' + err.message, true);
  }
};


// ==========================================
// 5-B. JSON 자동 다운로드 감시 플러그인 UI
// ==========================================
let _watcherTemplatesCache = [];
let _watcherPluginsBound = false;
let _watcherInstalledCache = [];
let _selectedWatcherPluginId = '';
let _selectedWatcherSubTab = 'posts'; // 'posts' | 'settings'

function _escapeAttr(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function initWatcherPluginsUI() {
  if (_watcherPluginsBound) return;
  const uploadBtn = document.getElementById('btnUploadWatcherPlugin');
  const fileInput = document.getElementById('watcherPluginFileInput');
  const toggleEditorBtn = document.getElementById('btnToggleWatcherEditor');
  const closeEditorBtn = document.getElementById('btnCloseWatcherEditor');
  const editorBox = document.getElementById('watcherPluginEditorBox');
  const templateSelect = document.getElementById('watcherTemplateSelect');
  const jsonInput = document.getElementById('watcherPluginJsonInput');
  const testUrlInput = document.getElementById('watcherTestBoardUrl');
  const testBtn = document.getElementById('btnTestWatcherPlugin');
  const installBtn = document.getElementById('btnInstallWatcherPlugin');
  const testResultBox = document.getElementById('watcherTestResultBox');

  if (!uploadBtn && !toggleEditorBtn) return;
  _watcherPluginsBound = true;

  if (uploadBtn && fileInput) {
    uploadBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', async () => {
      const file = fileInput.files && fileInput.files[0];
      fileInput.value = '';
      if (!file) return;
      try {
        const text = await file.text();
        const manifest = JSON.parse(text);
        const res = await fetch('/api/watcher-plugins/install', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ manifest }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          showToast(data.message || '플러그인이 설치되었습니다.');
          await loadWatcherPluginsUI();
        } else {
          showToast(data.error || '플러그인 설치 실패', true);
        }
      } catch (err) {
        showToast('JSON 파일 파싱 오류: ' + err.message, true);
      }
    });
  }

  if (toggleEditorBtn && editorBox) {
    toggleEditorBtn.addEventListener('click', () => {
      const isOpen = editorBox.style.display !== 'none';
      editorBox.style.display = isOpen ? 'none' : 'block';
    });
  }
  if (closeEditorBtn && editorBox) {
    closeEditorBtn.addEventListener('click', () => {
      editorBox.style.display = 'none';
    });
  }

  if (templateSelect && jsonInput) {
    templateSelect.addEventListener('change', () => {
      const tid = templateSelect.value;
      if (!tid) return;
      const found = _watcherTemplatesCache.find((t) => t.id === tid);
      if (found && found.manifest) {
        jsonInput.value = JSON.stringify(found.manifest, null, 2);
      }
    });
  }

  if (testBtn && jsonInput && testResultBox) {
    testBtn.addEventListener('click', async () => {
      let manifest;
      try {
        manifest = JSON.parse(jsonInput.value.trim());
      } catch (err) {
        testResultBox.style.display = 'block';
        testResultBox.innerHTML = `<div style="color:#f87171;">❌ JSON 문법 오류: ${_escapeAttr(err.message)}</div>`;
        return;
      }
      testBtn.disabled = true;
      testBtn.textContent = '테스트 중...';
      testResultBox.style.display = 'block';
      testResultBox.innerHTML = '<div style="color:#94a3b8;">게시글 목록을 조회하는 중...</div>';
      try {
        const payload = { manifest, inspect_first_post: false };
        const overrideUrl = testUrlInput ? testUrlInput.value.trim() : '';
        if (overrideUrl) payload.config = { board_url: overrideUrl };
        const res = await fetch('/api/watcher-plugins/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          const rows = (data.posts || [])
            .map(
              (p) =>
                `<div style="padding:3px 0; border-bottom:1px solid rgba(255,255,255,0.05);">` +
                `<span style="color:#38bdf8;">[${_escapeAttr(p.id)}]</span> ` +
                `<a href="${_escapeAttr(p.url)}" target="_blank" rel="noopener noreferrer" style="color:#e2e8f0; text-decoration:none;">${_escapeAttr(p.title)}</a>` +
                (p.is_notice ? ' <span style="color:#f59e0b;">(공지)</span>' : '') +
                `</div>`
            )
            .join('');
          testResultBox.innerHTML =
            `<div style="color:#34d399; font-weight:700; margin-bottom:6px;">✅ 파싱 성공 (총 ${data.total_posts}건 감지, 상위 ${(data.posts || []).length}건 미리보기)</div>` +
            (rows || '<div style="color:#94a3b8;">감지된 게시글이 없습니다.</div>');
        } else {
          testResultBox.innerHTML = `<div style="color:#f87171;">❌ ${_escapeAttr(data.error || '테스트 실패')}</div>`;
        }
      } catch (err) {
        testResultBox.innerHTML = `<div style="color:#f87171;">❌ 통신 오류: ${_escapeAttr(err.message)}</div>`;
      } finally {
        testBtn.disabled = false;
        testBtn.textContent = '🧪 테스트 실행';
      }
    });
  }

  if (installBtn && jsonInput) {
    installBtn.addEventListener('click', async () => {
      let manifest;
      try {
        manifest = JSON.parse(jsonInput.value.trim());
      } catch (err) {
        showToast('JSON 문법 오류: ' + err.message, true);
        return;
      }
      installBtn.disabled = true;
      try {
        const payload = { manifest };
        const overrideUrl = testUrlInput ? testUrlInput.value.trim() : '';
        if (overrideUrl) payload.config = { board_url: overrideUrl };
        const res = await fetch('/api/watcher-plugins/install', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          showToast(data.message || '플러그인이 설치되었습니다.');
          if (editorBox) editorBox.style.display = 'none';
          await loadWatcherPluginsUI();
        } else {
          showToast(data.error || '플러그인 설치 실패', true);
        }
      } catch (err) {
        showToast('서버 통신 오류: ' + err.message, true);
      } finally {
        installBtn.disabled = false;
      }
    });
  }
}

let _watcherLiveTickerId = null;
let _watcherPollCounter = 0;

function _formatWatcherCountdown(targetEpochSec) {
  if (!targetEpochSec || targetEpochSec <= 0) return '';
  const rem = Math.max(0, Math.round(targetEpochSec - Date.now() / 1000));
  if (rem <= 0) return '곧 실행';
  const hrs = Math.floor(rem / 3600);
  const mins = Math.floor((rem % 3600) / 60);
  const secs = rem % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
}

function _ensureWatcherLiveTicker() {
  if (_watcherLiveTickerId) return;
  _watcherLiveTickerId = setInterval(async () => {
    const modal = document.getElementById('settingsModal');
    const listEl = document.getElementById('watcherPluginsList');
    if (!modal || !modal.classList.contains('show') || !listEl || listEl.offsetParent === null) {
      return;
    }
    // 1초마다 카운트다운 텍스트만 가볍게 갱신
    listEl.querySelectorAll('[data-wp-countdown]').forEach((el) => {
      const ts = Number(el.getAttribute('data-next-ts') || 0);
      if (ts > 0) {
        el.textContent = `⏱ ${_formatWatcherCountdown(ts)}`;
        el.style.display = 'inline';
      } else {
        el.style.display = 'none';
      }
    });
    // 3초마다 실시간 스캔 상태/메시지만 비침투적으로 동기화 (입력 중인 폼은 절대 덮어쓰지 않음)
    _watcherPollCounter += 1;
    if (_watcherPollCounter % 3 !== 0) return;
    try {
      const res = await fetch('/api/watcher-plugins');
      if (!res.ok) return;
      const data = await res.json();
      const installed = Array.isArray(data.installed) ? data.installed : [];
      for (const p of installed) {
        const pid = p.id;
        const st = p.status || {};
        const lastSt = st.last_status || {};
        const health = st.health || (st.is_checking ? 'checking' : st.enabled ? 'active' : 'paused');
        const msgEl = listEl.querySelector(`[data-wp-live-msg="${CSS.escape(pid)}"]`);
        if (msgEl) {
          const progMsg = st.progress && st.progress.message ? st.progress.message : '';
          msgEl.textContent =
            health === 'checking'
              ? `🔄 ${progMsg || '게시판 확인 중...'}`
              : lastSt.message || (st.enabled ? '감시 활성화됨' : '감시 꺼짐');
        }
        const cdEl = listEl.querySelector(`[data-wp-countdown="${CSS.escape(pid)}"]`);
        if (cdEl) {
          const nextTs = health === 'active' && st.next_check_time ? Number(st.next_check_time) : 0;
          cdEl.setAttribute('data-next-ts', String(nextTs));
          if (nextTs > 0) {
            cdEl.textContent = `⏱ ${_formatWatcherCountdown(nextTs)}`;
            cdEl.style.display = 'inline';
          } else {
            cdEl.style.display = 'none';
          }
        }
      }
    } catch (e) {}
  }, 1000);
}

async function loadWatcherPluginsUI() {
  initWatcherPluginsUI();
  _ensureWatcherLiveTicker();
  const listEl = document.getElementById('watcherPluginsList');
  const tplListEl = document.getElementById('watcherTemplatesList');
  const tplSelect = document.getElementById('watcherTemplateSelect');
  if (!listEl) return;

  try {
    const res = await fetch('/api/watcher-plugins');
    if (!res.ok) return;
    const data = await res.json();
    const installed = Array.isArray(data.installed) ? data.installed : [];
    const templates = Array.isArray(data.templates) ? data.templates : [];
    _watcherTemplatesCache = templates;

    if (tplSelect) {
      const curVal = tplSelect.value;
      tplSelect.innerHTML =
        '<option value="">-- 레퍼런스 템플릿 불러오기 --</option>' +
        templates
          .map((t) => `<option value="${_escapeAttr(t.id)}">${_escapeAttr(t.name)} (${_escapeAttr(t.id)})</option>`)
          .join('');
      if (curVal) tplSelect.value = curVal;
    }

    if (tplListEl) {
      if (templates.length === 0) {
        tplListEl.innerHTML = '<span style="font-size:0.78rem; color:var(--text-muted);">등록된 레퍼런스 템플릿이 없습니다.</span>';
      } else {
        tplListEl.innerHTML = templates
          .map(
            (t) =>
              `<button type="button" class="btn btn-secondary" data-load-template="${_escapeAttr(t.id)}" style="font-size:0.75rem; padding:5px 10px;" title="${_escapeAttr(t.description || '')}">` +
              `📄 ${_escapeAttr(t.name)}` +
              `</button>`
          )
          .join('');
        tplListEl.querySelectorAll('[data-load-template]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const tid = btn.getAttribute('data-load-template');
            const found = _watcherTemplatesCache.find((x) => x.id === tid);
            const editorBox = document.getElementById('watcherPluginEditorBox');
            const jsonInput = document.getElementById('watcherPluginJsonInput');
            if (found && found.manifest && editorBox && jsonInput) {
              jsonInput.value = JSON.stringify(found.manifest, null, 2);
              editorBox.style.display = 'block';
              jsonInput.focus();
            }
          });
        });
      }
    }

    _watcherInstalledCache = installed;
    if (installed.length === 0) {
      _selectedWatcherPluginId = '';
      listEl.innerHTML = `
        <div style="text-align: center; padding: 24px 14px; color: var(--text-muted); font-size: 0.84rem; background: rgba(0,0,0,0.2); border: 1px dashed var(--border-color); border-radius: var(--radius-sm); line-height: 1.6;">
          설치된 자동 감시 플러그인이 없습니다.<br>
          상단의 <strong>📂 JSON 업로드</strong> 또는 <strong>✏️ JSON 작성</strong>으로 원하는 사이트 감시 플러그인을 추가하세요.
        </div>`;
      return;
    }

    if (!_selectedWatcherPluginId || !installed.some((x) => x.id === _selectedWatcherPluginId)) {
      const firstEnabled = installed.find((x) => x.config && x.config.enabled);
      _selectedWatcherPluginId = (firstEnabled || installed[0]).id;
    }

    _renderWatcherWorkspace(listEl, installed);
  } catch (err) {
    listEl.innerHTML = `<div style="color:#f87171; font-size:0.82rem;">플러그인 목록 로드 실패: ${_escapeAttr(err.message)}</div>`;
  }
}

function _renderWatcherWorkspace(listEl, installed) {
  const selectedItem = installed.find((x) => x.id === _selectedWatcherPluginId) || installed[0];
  if (!selectedItem) return;
  _selectedWatcherPluginId = selectedItem.id;

  const stripHtml = installed
    .map((item) => {
      const pid = item.id;
      const m = item.manifest || {};
      const cfg = item.config || {};
      const st = item.status || {};
      const enabled = Boolean(cfg.enabled);
      const health = st.health || (st.is_checking ? 'checking' : enabled ? 'active' : 'paused');
      const dotColor =
        health === 'checking'
          ? '#38bdf8'
          : health === 'error'
            ? '#ef4444'
            : health === 'active'
              ? '#10b981'
              : '#64748b';
      const isSelected = pid === _selectedWatcherPluginId;
      return `
        <div class="wp-selector-pill ${isSelected ? 'selected' : ''}" data-wp-select="${_escapeAttr(pid)}" title="${_escapeAttr(m.description || m.name || pid)}">
          <span class="wp-dot" style="background:${dotColor};"></span>
          <span class="wp-pill-name">${_escapeAttr(m.name || pid)}</span>
          <label class="wp-switch" title="${enabled ? '감시 켜짐 (클릭하여 끄기)' : '감시 꺼짐 (클릭하여 켜기)'}">
            <input type="checkbox" data-wp-pill-toggle="${_escapeAttr(pid)}" ${enabled ? 'checked' : ''}>
            <span class="wp-switch-slider"></span>
          </label>
        </div>`;
    })
    .join('');

  listEl.innerHTML = `
    <div class="wp-selector-strip">${stripHtml}</div>
    ${_renderWatcherPluginDetail(selectedItem)}
  `;
  _bindWatcherWorkspaceEvents(listEl, installed);
}

function _renderWatcherPluginDetail(item) {
  const pid = item.id;
  const m = item.manifest || {};
  const cfg = item.config || {};
  const st = item.status || {};
  const lastSt = st.last_status || {};
  const enabled = Boolean(cfg.enabled);
  const baseSchema = Array.isArray(m.settings_schema) && m.settings_schema.length > 0
    ? [...m.settings_schema]
    : [
        { key: 'board_url', label: '감시할 URL', type: 'url', default: '' },
        { key: 'interval_sec', label: '확인 주기 (초)', type: 'number', min: 30, max: 86400, default: 180 },
        { key: 'subfolder', label: '글 제목으로 하위폴더 분리', type: 'checkbox', default: true },
        { key: 'include_keywords', label: '글 제목/말머리 포함 키워드 (화이트리스트)', type: 'text', default: '' },
        { key: 'exclude_keywords', label: '글 제목/말머리 제외 키워드 (블랙리스트)', type: 'text', default: '' },
      ];
  const existingKeys = new Set(baseSchema.map((f) => f && f.key));
  if (!existingKeys.has('max_posts_per_check')) {
    const intIdx = baseSchema.findIndex((f) => f && f.key === 'interval_sec');
    const maxPostsField = {
      key: 'max_posts_per_check',
      label: '1회 최대 처리 글 수 (0=무제한)',
      type: 'number',
      min: 0,
      max: 100,
      default: 0,
    };
    if (intIdx >= 0) baseSchema.splice(intIdx + 1, 0, maxPostsField);
    else baseSchema.push(maxPostsField);
    existingKeys.add('max_posts_per_check');
  }
  if (!existingKeys.has('base_subfolder')) {
    const insertIdx = baseSchema.findIndex((f) => f && f.key === 'subfolder');
    const baseSubField = {
      key: 'base_subfolder',
      label: '플러그인 전용 저장 폴더 (비우면 루트)',
      type: 'text',
      placeholder: '예: Kone, DC_레트로게임기',
      default: m.name || pid,
    };
    if (insertIdx >= 0) baseSchema.splice(insertIdx, 0, baseSubField);
    else baseSchema.push(baseSubField);
  }
  if (!existingKeys.has('file_include_keywords')) {
    baseSchema.push({
      key: 'file_include_keywords',
      label: '파일명 포함 키워드 (쉼표 구분)',
      type: 'text',
      placeholder: '예: zip, 7z (비우면 전체)',
      default: '',
    });
  }
  if (!existingKeys.has('file_exclude_keywords')) {
    baseSchema.push({
      key: 'file_exclude_keywords',
      label: '파일명 제외 키워드 (쉼표 구분)',
      type: 'text',
      placeholder: '예: apk, exe',
      default: '',
    });
  }

  const filterKeys = new Set(['include_keywords', 'exclude_keywords', 'file_include_keywords', 'file_exclude_keywords']);
  const basicFields = baseSchema.filter((f) => !filterKeys.has(f.key));
  const filterFields = baseSchema.filter((f) => filterKeys.has(f.key));

  const renderFields = (fields) =>
    fields
      .map((f) => {
        const val = cfg[f.key] !== undefined ? cfg[f.key] : (f.default !== undefined ? f.default : '');
        const ftype = f.type || 'text';
        const isFullWidth = f.key === 'board_url' || f.key === 'cookie' || ftype === 'url' || ftype === 'password';
        const spanStyle = isFullWidth ? 'grid-column: 1 / -1;' : '';
        if (ftype === 'checkbox') {
          return `
            <label class="form-label" style="${spanStyle} display:flex; align-items:center; gap:7px; cursor:pointer; margin:2px 0; align-self:end; padding:6px 0;">
              <input type="checkbox" data-wp-field="${_escapeAttr(f.key)}" ${val ? 'checked' : ''} style="accent-color: var(--accent-primary); width: 15px; height: 15px;">
              <span style="color:#e2e8f0; font-size:0.8rem;">${_escapeAttr(f.label || f.key)}</span>
            </label>`;
        }
        return `
          <div class="form-group" style="${spanStyle} margin-bottom:0;">
            <label class="form-label" style="font-size:0.74rem; margin-bottom:3px; color:#cbd5e1;">${_escapeAttr(f.label || f.key)}</label>
            <input type="${_escapeAttr(ftype)}" class="form-input" data-wp-field="${_escapeAttr(f.key)}"
              style="font-size:0.8rem; padding:6px 9px;"
              value="${_escapeAttr(val)}"
              placeholder="${_escapeAttr(f.placeholder || '')}"
              ${f.min !== undefined ? `min="${_escapeAttr(f.min)}"` : ''}
              ${f.max !== undefined ? `max="${_escapeAttr(f.max)}"` : ''}>
          </div>`;
      })
      .join('');

  const health = st.health || (st.is_checking ? 'checking' : enabled ? 'active' : 'paused');
  const badgeColor =
    health === 'checking'
      ? '#38bdf8'
      : health === 'error'
        ? '#ef4444'
        : health === 'active'
          ? '#10b981'
          : '#64748b';
  const progMsg = st.progress && st.progress.message ? st.progress.message : '';
  const statusMsg =
    health === 'checking'
      ? `🔄 ${progMsg || '게시판 확인 중...'}`
      : lastSt.message || (enabled ? '감시 활성화됨' : '감시 꺼짐');
  const nextTs = st.next_check_time ? Number(st.next_check_time) : 0;
  const cdInitial = health === 'active' && nextTs > 0 ? _formatWatcherCountdown(nextTs) : '';
  const sc = st.summary_counts || {};
  const boardUrl = String(cfg.board_url || '').trim();
  const wm = st.last_checked_post;
  const logs = Array.isArray(st.recent_logs) ? st.recent_logs : [];
  const isPostsTab = _selectedWatcherSubTab !== 'settings';

  const wmHtml = wm
    ? `<a href="${_escapeAttr(wm.url)}" target="_blank" rel="noopener noreferrer" style="color:#f1f5f9; font-weight:600; text-decoration:none;">${_escapeAttr(wm.title)}</a>` +
      `<span style="color:#94a3b8; font-size:0.74rem; margin-left:6px;">(${_escapeAttr(wm.checked_at || '-')})</span>`
    : '<span style="color:#94a3b8;">기준점 미설정 · <strong>⚡ 확인</strong> 또는 <strong>📌 기준점 재설정</strong>을 눌러주세요.</span>';

  const logsBodyHtml = logs.length
    ? logs
        .map((lg) => {
          const isDone = lg.status === 'success' || lg.status === 'duplicate';
          const badge =
            lg.status === 'success'
              ? '<span style="color:#34d399; font-weight:600;">✅ 받음</span>'
              : lg.status === 'duplicate'
                ? '<span style="color:#38bdf8; font-weight:600;">🔁 중복</span>'
                : lg.status === 'dry_run'
                  ? '<span style="color:#fcd34d; font-weight:600;">🧪 미리보기</span>'
                  : lg.status === 'failed'
                    ? '<span style="color:#f87171; font-weight:600;">❌ 실패</span>'
                    : lg.status === 'filtered'
                      ? '<span style="color:#f59e0b; font-weight:600;">🚫 필터</span>'
                      : '<span style="color:#94a3b8;">📄 미받음</span>';
          const catTag = lg.category
            ? `<span style="font-size:0.68rem; padding:1px 5px; border-radius:4px; background:rgba(148,163,184,0.16); color:#cbd5e1; margin-right:5px;">${_escapeAttr(lg.category)}</span>`
            : '';
          return `
            <div class="wp-log-row" data-log-downloaded="${isDone ? '1' : '0'}" data-log-status="${_escapeAttr(lg.status || '')}">
              <div style="min-width:0; flex:1;">
                <div style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:0.8rem;">
                  ${badge} ${catTag}<a href="${_escapeAttr(lg.url)}" target="_blank" rel="noopener noreferrer" style="color:#f1f5f9; text-decoration:none;">${_escapeAttr(lg.title)}</a>
                </div>
                <div style="font-size:0.71rem; color:#94a3b8; margin-top:2px;">${_escapeAttr(lg.message || '')} · ${_escapeAttr(lg.post_time || lg.time || '')}</div>
              </div>
              <button type="button" class="btn btn-secondary" data-wp-dl-post="${_escapeAttr(pid)}" data-post-url="${_escapeAttr(lg.url)}" data-post-title="${_escapeAttr(lg.title)}" data-post-id="${_escapeAttr(lg.id || '')}" style="font-size:0.71rem; padding:3px 9px; white-space:nowrap; flex-shrink:0;" title="이 게시글에서 다운로드 링크 추출 후 즉시 받기">⬇️ 받기</button>
            </div>`;
        })
        .join('')
    : '<div style="text-align:center; padding:26px 12px; color:#94a3b8; font-size:0.8rem;">아직 감시된 게시글이 없습니다. 상단의 <strong>⚡ 확인</strong>을 누르거나 해당 게시판을 브라우저에서 열어 스캔해 보세요.</div>';

  return `
    <div class="wp-detail-panel watcher-plugin-card" data-plugin-id="${_escapeAttr(pid)}">
      <div class="wp-detail-header">
        <div style="min-width:0; flex:1;">
          <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
            <strong style="color:#fff; font-size:0.94rem;">${_escapeAttr(m.name || pid)}</strong>
            <span style="font-size:0.68rem; padding:1px 6px; border-radius:999px; background:rgba(56,189,248,0.15); color:#38bdf8;">v${_escapeAttr(m.version || '1.0.0')}</span>
            <span style="font-size:0.74rem; color:#94a3b8;">📁 ${_escapeAttr(cfg.base_subfolder || '루트')}</span>
          </div>
          <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-top:4px; font-size:0.74rem; color:${health === 'checking' ? '#7dd3fc' : health === 'error' ? '#fca5a5' : '#94a3b8'};">
            <span style="display:inline-block; width:7px; height:7px; border-radius:50%; background:${badgeColor};"></span>
            <span data-wp-live-msg="${_escapeAttr(pid)}">${_escapeAttr(statusMsg)}</span>
            ${cdInitial ? `<span data-wp-countdown="${_escapeAttr(pid)}" data-next-ts="${nextTs}" style="color:#34d399; font-weight:600;">⏱ ${cdInitial}</span>` : `<span data-wp-countdown="${_escapeAttr(pid)}" data-next-ts="0" style="display:none; color:#34d399; font-weight:600;"></span>`}
          </div>
        </div>

        <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
          ${boardUrl ? `<a href="${_escapeAttr(boardUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary" style="font-size:0.74rem; padding:4px 9px; text-decoration:none;" title="감시 대상 게시판 열기">🌐 게시판</a>` : ''}
          <label style="display:inline-flex; align-items:center; gap:3px; font-size:0.72rem; color:#fcd34d; cursor:pointer; margin:0; padding:3px 7px; border-radius:6px; background:rgba(252,211,77,0.08); border:1px solid rgba(252,211,77,0.22);" title="체크하면 실제 다운로드 없이 미리보기만 실행합니다">
            <input type="checkbox" data-wp-dryrun="${_escapeAttr(pid)}" ${enabled ? '' : 'checked'} style="accent-color:#f59e0b; width:13px; height:13px; margin:0;">
            <span>🧪</span>
          </label>
          <button type="button" class="btn btn-secondary" data-wp-check="${_escapeAttr(pid)}" style="font-size:0.74rem; padding:4px 9px;" title="지금 즉시 새 글 확인">⚡ 확인</button>
          <div class="wp-subtabs">
            <button type="button" class="wp-subtab-btn ${isPostsTab ? 'active' : ''}" data-wp-subtab="posts">📋 감시 목록 (${logs.length})</button>
            <button type="button" class="wp-subtab-btn ${!isPostsTab ? 'active' : ''}" data-wp-subtab="settings">⚙️ 설정</button>
          </div>
        </div>
      </div>

      <div class="wp-detail-body">
        <!-- 서브탭 1: 감시 목록 & 기준점 (기본 표시) -->
        <div data-wp-pane="posts" style="display:${isPostsTab ? 'block' : 'none'};">
          <div class="wp-watermark-bar">
            <div style="min-width:0; flex:1; font-size:0.78rem; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
              <span style="color:#34d399; font-weight:700; margin-right:6px;">📌 기준점</span>${wmHtml}
            </div>
            <div style="display:flex; gap:5px; flex-shrink:0;">
              <button type="button" class="btn btn-secondary" data-wp-rescan="${_escapeAttr(pid)}" style="font-size:0.71rem; padding:3px 8px;">🔁 재스캔</button>
              <button type="button" class="btn btn-secondary" data-wp-reset="${_escapeAttr(pid)}" style="font-size:0.71rem; padding:3px 8px;">📌 기준점 재설정</button>
            </div>
          </div>

          <div class="wp-logs-toolbar">
            <div style="display:inline-flex; gap:5px; flex-wrap:wrap;" data-wp-log-filter="${_escapeAttr(pid)}">
              <button type="button" class="btn btn-secondary active" data-log-mode="all" style="font-size:0.72rem; padding:3px 9px;">전체 (${logs.length})</button>
              <button type="button" class="btn btn-secondary" data-log-mode="downloaded" style="font-size:0.72rem; padding:3px 9px;">✅ 받음 (${sc.downloaded || 0})</button>
              <button type="button" class="btn btn-secondary" data-log-mode="filtered" style="font-size:0.72rem; padding:3px 9px;">🚫 필터 (${sc.filtered || 0})</button>
              <button type="button" class="btn btn-secondary" data-log-mode="not_downloaded" style="font-size:0.72rem; padding:3px 9px;">📄 미받음 (${(sc.no_links || 0) + (sc.failed || 0)})</button>
            </div>
          </div>

          <div class="wp-logs-list">
            ${logsBodyHtml}
          </div>
        </div>

        <!-- 서브탭 2: 감시 설정 -->
        <div data-wp-pane="settings" style="display:${!isPostsTab ? 'block' : 'none'};">
          ${m.description ? `<div style="font-size:0.76rem; color:var(--text-muted); margin-bottom:10px; line-height:1.45;">${_escapeAttr(m.description)}</div>` : ''}

          <div class="wp-settings-section">
            <div class="wp-settings-section-title">📌 기본 감시 &amp; 저장 설정</div>
            <div class="wp-fields-grid">${renderFields(basicFields)}</div>
          </div>

          ${filterFields.length ? `
          <div class="wp-settings-section">
            <div class="wp-settings-section-title">🔍 키워드 · 파일명 필터</div>
            <div class="wp-fields-grid">${renderFields(filterFields)}</div>
          </div>` : ''}

          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-top:12px;">
            <div style="display:flex; gap:6px;">
              <a href="/api/watcher-plugins/${encodeURIComponent(pid)}/export" class="btn btn-secondary" style="font-size:0.74rem; padding:5px 10px; text-decoration:none;">⬇ JSON 내보내기</a>
              <button type="button" class="btn btn-secondary" data-wp-delete="${_escapeAttr(pid)}" style="font-size:0.74rem; padding:5px 10px; color:#fca5a5;">🗑 플러그인 삭제</button>
            </div>
            <button type="button" class="btn btn-primary" data-wp-save="${_escapeAttr(pid)}" style="font-size:0.8rem; padding:6px 16px;">💾 설정 저장</button>
          </div>
        </div>
      </div>
    </div>`;
}

function _collectCardConfig(cardEl, existingEnabled = false) {
  const payload = { enabled: existingEnabled };
  cardEl.querySelectorAll('[data-wp-field]').forEach((el) => {
    const key = el.getAttribute('data-wp-field');
    if (!key) return;
    if (el.type === 'checkbox') {
      payload[key] = el.checked;
    } else if (el.type === 'number') {
      payload[key] = Number(el.value || 0);
    } else {
      payload[key] = el.value.trim();
    }
  });
  return payload;
}

function _bindWatcherWorkspaceEvents(listEl, installed) {
  // 1. 상단 플러그인 선택 필 클릭
  listEl.querySelectorAll('[data-wp-select]').forEach((pillEl) => {
    pillEl.addEventListener('click', (e) => {
      if (e.target && e.target.closest('.wp-switch')) return;
      const targetId = pillEl.getAttribute('data-wp-select');
      if (!targetId || targetId === _selectedWatcherPluginId) return;
      _selectedWatcherPluginId = targetId;
      _renderWatcherWorkspace(listEl, installed);
    });
  });

  // 2. 상단 플러그인 ON/OFF 스위치 토글
  listEl.querySelectorAll('[data-wp-pill-toggle]').forEach((toggleEl) => {
    toggleEl.addEventListener('change', async (e) => {
      e.stopPropagation();
      const pid = toggleEl.getAttribute('data-wp-pill-toggle');
      const target = installed.find((x) => x.id === pid);
      if (!pid || !target) return;
      const payload = Object.assign({}, target.config || {}, { enabled: toggleEl.checked });
      const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        showToast(toggleEl.checked ? `[${(target.manifest && target.manifest.name) || pid}] 자동 감시 켜짐` : `[${(target.manifest && target.manifest.name) || pid}] 자동 감시 꺼짐`);
        await loadWatcherPluginsUI();
      } else {
        toggleEl.checked = !toggleEl.checked;
        showToast(data.error || '감시 상태 변경 실패', true);
      }
    });
  });

  // 3. 선택된 플러그인 상세 패널 이벤트
  const cardEl = listEl.querySelector('.watcher-plugin-card');
  if (!cardEl) return;
  const pid = cardEl.getAttribute('data-plugin-id');
  const currentItem = installed.find((x) => x.id === pid);
  if (!pid || !currentItem) return;

  // 서브탭 전환 (감시 목록 <-> 설정)
  cardEl.querySelectorAll('[data-wp-subtab]').forEach((tabBtn) => {
    tabBtn.addEventListener('click', () => {
      const mode = tabBtn.getAttribute('data-wp-subtab') || 'posts';
      _selectedWatcherSubTab = mode;
      cardEl.querySelectorAll('[data-wp-subtab]').forEach((b) => b.classList.toggle('active', b === tabBtn));
      cardEl.querySelectorAll('[data-wp-pane]').forEach((p) => {
        p.style.display = p.getAttribute('data-wp-pane') === mode ? 'block' : 'none';
      });
    });
  });

  const saveBtn = cardEl.querySelector('[data-wp-save]');
  if (saveBtn) {
    saveBtn.addEventListener('click', async () => {
      const payload = _collectCardConfig(cardEl, Boolean(currentItem.config && currentItem.config.enabled));
      const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        showToast(`[${(currentItem.manifest && currentItem.manifest.name) || pid}] 설정이 저장되었습니다.`);
        await loadWatcherPluginsUI();
      } else {
        showToast(data.error || '플러그인 설정 저장 실패', true);
      }
    });
  }

  const checkBtn = cardEl.querySelector('[data-wp-check]');
  if (checkBtn) {
    checkBtn.addEventListener('click', async () => {
      const dryRunEl = cardEl.querySelector('[data-wp-dryrun]');
      const dryRun = Boolean(dryRunEl && dryRunEl.checked);
      checkBtn.disabled = true;
      checkBtn.textContent = dryRun ? '드라이런...' : '확인 중...';
      try {
        const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}/check-now`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dry_run: dryRun }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          showToast(data.message || '확인이 완료되었습니다.');
        } else {
          showToast(data.error || data.message || '확인 실패', true);
        }
        await loadWatcherPluginsUI();
      } catch (err) {
        showToast('통신 오류: ' + err.message, true);
      } finally {
        checkBtn.disabled = false;
        checkBtn.textContent = '⚡ 확인';
      }
    });
  }

  const rescanBtn = cardEl.querySelector('[data-wp-rescan]');
  if (rescanBtn) {
    rescanBtn.addEventListener('click', async () => {
      rescanBtn.disabled = true;
      try {
        const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}/reset`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ rescan_latest: true }),
        });
        const data = await res.json();
        showToast(data.message || data.error || '최신 글 스캔 완료', !data.success);
        await loadWatcherPluginsUI();
      } finally {
        rescanBtn.disabled = false;
      }
    });
  }

  const resetBtn = cardEl.querySelector('[data-wp-reset]');
  if (resetBtn) {
    resetBtn.addEventListener('click', async () => {
      resetBtn.disabled = true;
      try {
        const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}/reset`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ rescan_latest: false }),
        });
        const data = await res.json();
        showToast(data.message || data.error || '기준점 재설정 완료', !data.success);
        await loadWatcherPluginsUI();
      } finally {
        resetBtn.disabled = false;
      }
    });
  }

  const deleteBtn = cardEl.querySelector('[data-wp-delete]');
  if (deleteBtn) {
    deleteBtn.addEventListener('click', async () => {
      if (!confirm(`'${(currentItem.manifest && currentItem.manifest.name) || pid}' 자동 감시 플러그인을 삭제하시겠습니까?`)) return;
      const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}`, { method: 'DELETE' });
      const data = await res.json();
      if (res.ok && data.success) {
        if (_selectedWatcherPluginId === pid) _selectedWatcherPluginId = '';
        showToast(data.message || '플러그인이 삭제되었습니다.');
        await loadWatcherPluginsUI();
      } else {
        showToast(data.error || '플러그인 삭제 실패', true);
      }
    });
  }

  const logFilterGroup = cardEl.querySelector('[data-wp-log-filter]');
  if (logFilterGroup) {
    logFilterGroup.querySelectorAll('[data-log-mode]').forEach((fBtn) => {
      fBtn.addEventListener('click', () => {
        const mode = fBtn.getAttribute('data-log-mode') || 'all';
        logFilterGroup.querySelectorAll('[data-log-mode]').forEach((b) => {
          b.classList.toggle('active', b === fBtn);
        });
        cardEl.querySelectorAll('.wp-log-row').forEach((row) => {
          const isDone = row.getAttribute('data-log-downloaded') === '1';
          const stCode = row.getAttribute('data-log-status') || '';
          const show =
            mode === 'all' ||
            (mode === 'downloaded'
              ? isDone
              : mode === 'filtered'
                ? stCode === 'filtered'
                : !isDone);
          row.style.display = show ? 'flex' : 'none';
        });
      });
    });
  }

  cardEl.querySelectorAll('[data-wp-dl-post]').forEach((dlBtn) => {
    dlBtn.addEventListener('click', async () => {
      const postUrl = dlBtn.getAttribute('data-post-url') || '';
      const postTitle = dlBtn.getAttribute('data-post-title') || '';
      const postId = dlBtn.getAttribute('data-post-id') || '';
      dlBtn.disabled = true;
      dlBtn.textContent = '추출 중...';
      try {
        const res = await fetch(`/api/watcher-plugins/${encodeURIComponent(pid)}/download-post`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: postUrl, title: postTitle, id: postId }),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          showToast(data.message || '다운로드가 추가되었습니다.');
          await loadWatcherPluginsUI();
        } else {
          showToast(data.error || '다운로드 링크를 찾지 못했습니다.', true);
        }
      } catch (err) {
        showToast('통신 오류: ' + err.message, true);
      } finally {
        dlBtn.disabled = false;
        dlBtn.textContent = '⬇️ 받기';
      }
    });
  });
}




// ==========================================
// 6. 유틸리티 함수
// ==========================================
function showToast(message, levelOrError = false) {
  if (!toastContainer) return;
  const level =
    typeof levelOrError === 'string'
      ? levelOrError.toLowerCase()
      : levelOrError
        ? 'error'
        : 'default';
  const toast = document.createElement('div');
  toast.className = 'toast';
  if (level === 'error') {
    toast.style.borderColor = 'rgba(239, 68, 68, 0.4)';
    toast.style.background = '#2a1215';
  } else if (level === 'success') {
    toast.style.borderColor = 'rgba(16, 185, 129, 0.45)';
    toast.style.background = '#0f2922';
  } else if (level === 'info') {
    toast.style.borderColor = 'rgba(59, 130, 246, 0.45)';
    toast.style.background = '#10203a';
  }
  toast.textContent = message;
  toastContainer.appendChild(toast);

  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateY(10px)';
    setTimeout(() => toast.remove(), 300);
  }, 3200);
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let val = bytes;
  for (let i = 0; i < units.length; i++) {
    if (val < 1024.0 || i === units.length - 1) {
      return (i !== 0 ? val.toFixed(1) : Math.round(val)) + ' ' + units[i];
    }
    val /= 1024.0;
  }
  return val.toFixed(1) + ' PB';
}

function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}


// ==========================================
// 본 프로그램(Remote Downloader) GitHub 릴리즈 업데이트 관리
// ==========================================
let latestAppUpdateInfo = null;

async function checkAppUpdate(force = false) {
  const appUpdateBanner = document.getElementById('appUpdateBanner');
  const appUpdateTitle = document.getElementById('appUpdateTitle');
  const appUpdateSub = document.getElementById('appUpdateSub');
  const appUpdateNotesLink = document.getElementById('appUpdateNotesLink');
  const appUpdateBtn = document.getElementById('appUpdateBtn');
  const modalCurrentAppVer = document.getElementById('modalCurrentAppVer');
  const modalLatestAppVer = document.getElementById('modalLatestAppVer');
  const modalApplyAppUpdateBtn = document.getElementById('modalApplyAppUpdateBtn');
  const appVersionStatusBadge = document.getElementById('appVersionStatusBadge');
  const modalCheckAppUpdateBtn = document.getElementById('modalCheckAppUpdateBtn');

  // 기본적으로 배너는 항상 숨김 보장
  if (appUpdateBanner) {
    appUpdateBanner.style.display = 'none';
    appUpdateBanner.classList.add('hidden');
  }

  if (force && modalCheckAppUpdateBtn) {
    modalCheckAppUpdateBtn.disabled = true;
    modalCheckAppUpdateBtn.textContent = '🔄 확인 중...';
  }

  try {
    const res = await fetch(`/api/app/update/check?force=${force ? 'true' : 'false'}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.status !== 'ok') throw new Error(data.error || '버전 확인 실패');

    latestAppUpdateInfo = data;

    if (modalCurrentAppVer) modalCurrentAppVer.textContent = data.current_version;
    if (modalLatestAppVer) modalLatestAppVer.textContent = data.latest_version || '-';

    if (data.has_update) {
      const isDocker = Boolean(data.is_docker);
      // 신규 버전이 실제로 존재할 때만 배너 표시
      if (appUpdateBanner) {
        if (appUpdateTitle) {
          appUpdateTitle.textContent = `Remote Downloader 새 버전(${data.latest_version})이 출시되었습니다!`;
        }
        if (appUpdateSub) {
          appUpdateSub.textContent = isDocker
            ? `현재 버전: ${data.current_version} · Docker/NAS에서는 Container Manager(이미지 업데이트/프로젝트 빌드) 또는 docker compose pull로 업데이트하세요.`
            : `현재 버전: ${data.current_version} · 최신 실행 파일로 즉시 업데이트할 수 있습니다.`;
        }
        if (appUpdateBtn) {
          appUpdateBtn.textContent = isDocker ? '📋 업데이트 명령 복사' : '⚡ 원클릭 업데이트';
        }
        if (appUpdateNotesLink && data.release_url) {
          const safeReleaseUrl = safeLinkUrl(data.release_url);
          if (safeReleaseUrl) appUpdateNotesLink.href = safeReleaseUrl;
        }
        appUpdateBanner.style.display = 'flex';
        appUpdateBanner.classList.remove('hidden');
      }

      if (appVersionStatusBadge) {
        appVersionStatusBadge.textContent = isDocker
          ? `🐳 새 Docker 이미지(${data.latest_version}) 출시`
          : '⚡ 새 버전 업데이트 가능';
        appVersionStatusBadge.style.background = 'rgba(16, 185, 129, 0.2)';
        appVersionStatusBadge.style.color = '#34d399';
      }
      if (modalApplyAppUpdateBtn) {
        modalApplyAppUpdateBtn.textContent = isDocker ? '📋 업데이트 명령 복사' : '⚡ 지금 업데이트';
        modalApplyAppUpdateBtn.style.display = 'inline-flex';
        modalApplyAppUpdateBtn.classList.remove('hidden');
      }

      if (force) {
        showToast(
          isDocker
            ? `새로운 ${data.latest_version} Docker 이미지가 출시되었습니다. Container Manager 또는 docker compose pull로 업데이트하세요.`
            : `새로운 ${data.latest_version} 버전이 있습니다. 원클릭 업데이트를 진행할 수 있습니다.`,
          'info'
        );
      }
    } else {
      // 최신 버전 사용 중 -> 배너 숨김 확실히 유지
      if (appUpdateBanner) {
        appUpdateBanner.style.display = 'none';
        appUpdateBanner.classList.add('hidden');
      }
      if (appVersionStatusBadge) {
        appVersionStatusBadge.textContent = '✅ 최신 버전 사용 중';
        appVersionStatusBadge.style.background = 'rgba(59, 130, 246, 0.15)';
        appVersionStatusBadge.style.color = '#60a5fa';
      }
      if (modalApplyAppUpdateBtn) {
        modalApplyAppUpdateBtn.style.display = 'none';
        modalApplyAppUpdateBtn.classList.add('hidden');
      }

      if (force) {
        showToast('이미 최신 버전의 Remote Downloader를 사용하고 있습니다.', 'success');
      }
    }
  } catch (err) {
    console.debug('프로그램 업데이트 확인 건너뜀/오류:', err);
    // 오류 발생 시에도 배너는 노출되지 않도록 강제 숨김
    if (appUpdateBanner) {
      appUpdateBanner.style.display = 'none';
      appUpdateBanner.classList.add('hidden');
    }
    if (force) {
      showToast('GitHub 최신 버전 확인에 실패했습니다. 네트워크 상태를 확인하세요.', 'error');
    }
  } finally {
    if (modalCheckAppUpdateBtn) {
      modalCheckAppUpdateBtn.disabled = false;
      modalCheckAppUpdateBtn.textContent = '🔄 업데이트 확인';
    }
  }
}

async function applyAppUpdate() {
  const targetTag = latestAppUpdateInfo?.latest_version || '새 버전';
  const isDocker = Boolean(latestAppUpdateInfo?.is_docker);
  const isFrozen = latestAppUpdateInfo?.is_frozen ?? true;

  if (isDocker) {
    const dockerCmd = 'docker compose pull && docker compose up -d';
    if (typeof window.copyTextToClipboard === 'function') {
      await window.copyTextToClipboard(
        dockerCmd,
        null,
        'Docker 업데이트 명령이 복사되었습니다. (시놀로지 Container Manager: 이미지 업데이트 또는 프로젝트 재빌드)'
      );
    } else {
      showToast(`Docker 업데이트: ${dockerCmd}`, 'info');
    }
    return;
  }

  const msg = isFrozen
    ? `Remote Downloader를 ${targetTag} 버전으로 업데이트하시겠습니까?

- 최신 실행 파일(RemoteDownloader.exe)을 다운로드한 후
- 기존 프로그램을 안전하게 교체하고 자동 재시작합니다.`
    : `Remote Downloader를 ${targetTag} 버전으로 업데이트하시겠습니까?

- Git pull을 통해 최신 소스코드를 즉시 동기화합니다.`;

  if (!confirm(msg)) {
    return;
  }

  const appUpdateBtn = document.getElementById('appUpdateBtn');
  const modalApplyAppUpdateBtn = document.getElementById('modalApplyAppUpdateBtn');

  [appUpdateBtn, modalApplyAppUpdateBtn].forEach((btn) => {
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span>⏳ 다운로드 및 업데이트 중...</span>';
    }
  });

  showToast('최신 실행 파일을 안전하게 다운로드 중입니다. 잠시만 기다려 주세요...', 'info');

  try {
    const res = await fetch('/api/app/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tag: targetTag }),
    });

    const data = await res.json().catch(() => ({}));
    if (res.ok && data.status === 'ok') {
      showToast(data.message || '업데이트 성공! 프로그램을 재시작합니다.', 'success');

      // 재시작 카운트다운 안내 모달 오버레이 노출
      showRestartOverlay(targetTag);
    } else if (res.ok && data.status === 'info') {
      showToast(data.message || 'Docker/NAS 환경에서는 docker compose pull && docker compose up -d로 업데이트해 주세요.', 'info');
      [appUpdateBtn, modalApplyAppUpdateBtn].forEach((btn) => {
        if (btn) {
          btn.disabled = false;
          btn.textContent = data.mode === 'docker' ? '📋 업데이트 명령 복사' : '⚡ 지금 업데이트';
        }
      });
    } else {
      const errMsg = data.error || (res.status === 401 ? '로그인이 필요한 작업입니다.' : '업데이트 실패');
      showToast(`업데이트 실패: ${errMsg}`, 'error');
      [appUpdateBtn, modalApplyAppUpdateBtn].forEach((btn) => {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = '⚡ 지금 업데이트';
        }
      });
    }
  } catch (err) {
    console.error('업데이트 요청 오류:', err);
    showToast(`업데이트 요청 중 오류가 발생했습니다: ${err.message}`, 'error');
    [appUpdateBtn, modalApplyAppUpdateBtn].forEach((btn) => {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = '⚡ 지금 업데이트';
      }
    });
  }
}

function showRestartOverlay(targetTag) {
  let overlay = document.getElementById('appRestartOverlay');
  if (!overlay) {
    overlay = document.createElement('div');
    overlay.id = 'appRestartOverlay';
    overlay.style.cssText = `
      position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
      background: rgba(10, 14, 23, 0.92); backdrop-filter: blur(8px);
      display: flex; flex-direction: column; align-items: center; justify-content: center;
      z-index: 999999; color: #fff; text-align: center; padding: 20px;
    `;
    document.body.appendChild(overlay);
  }

  let count = 5;
  const updateOverlayText = () => {
    overlay.innerHTML = `
      <div style="background: rgba(30, 41, 59, 0.9); border: 1px solid rgba(59, 130, 246, 0.4); border-radius: 16px; padding: 36px 42px; max-width: 480px; box-shadow: 0 20px 40px rgba(0,0,0,0.5);">
        <div style="font-size: 2.8rem; margin-bottom: 14px;">🚀</div>
        <h3 style="font-size: 1.35rem; font-weight: 700; margin-bottom: 8px; color: #f8fafc;">Remote Downloader 업데이트 완료</h3>
        <p style="font-size: 0.92rem; color: #94a3b8; margin-bottom: 20px; line-height: 1.6;">
          <strong>${escapeHtml(targetTag)}</strong> 버전으로 파일 교체 및 재시작이 진행 중입니다.<br>
          <span style="color: #60a5fa; font-weight: 600;">${count}초</span> 후 자동으로 페이지를 새로고침합니다.
        </p>
        <div style="display: flex; justify-content: center;">
          <div class="status-dot pulse" style="width: 12px; height: 12px; background: #34d399;"></div>
        </div>
      </div>
    `;
  };

  updateOverlayText();
  const timer = setInterval(() => {
    count--;
    if (count <= 0) {
      clearInterval(timer);
      window.location.reload();
    } else {
      updateOverlayText();
    }
  }, 1000);
}

let lastGdriveRedirectUri = '';

function updateGdriveOauthBadgeUI(connected, email) {
  const badge = document.getElementById('gdriveOauthBadge');
  const btnConnect = document.getElementById('btnGdriveOauthConnect');
  const btnVerify = document.getElementById('btnGdriveOauthVerify');
  const btnDisconnect = document.getElementById('btnGdriveOauthDisconnect');

  if (badge) {
    if (connected) {
      badge.textContent = email ? `✅ 연결됨: ${email}` : '✅ 연결됨';
      badge.style.background = 'rgba(16, 185, 129, 0.16)';
      badge.style.color = '#34d399';
      badge.style.border = '1px solid rgba(16, 185, 129, 0.35)';
    } else {
      badge.textContent = '⚪ 미연결';
      badge.style.background = 'rgba(148, 163, 184, 0.15)';
      badge.style.color = '#94a3b8';
      badge.style.border = '1px solid rgba(148, 163, 184, 0.25)';
    }
  }
  if (btnConnect) {
    btnConnect.textContent = connected ? '🔄 Google 계정 다시 연결' : '🔗 Google 계정 연결';
  }
  if (btnVerify) btnVerify.style.display = connected ? 'inline-flex' : 'none';
  if (btnDisconnect) btnDisconnect.style.display = connected ? 'inline-flex' : 'none';
}

function showGdriveOauthStatusMsg(text, type = 'info') {
  const el = document.getElementById('gdriveOauthStatusMsg');
  if (!el) return;
  el.style.display = 'block';
  el.textContent = text;
  if (type === 'success') {
    el.style.background = 'rgba(16, 185, 129, 0.14)';
    el.style.color = '#6ee7b7';
    el.style.border = '1px solid rgba(16, 185, 129, 0.35)';
  } else if (type === 'error') {
    el.style.background = 'rgba(239, 68, 68, 0.14)';
    el.style.color = '#fca5a5';
    el.style.border = '1px solid rgba(239, 68, 68, 0.35)';
  } else {
    el.style.background = 'rgba(59, 130, 246, 0.14)';
    el.style.color = '#bfdbfe';
    el.style.border = '1px solid rgba(59, 130, 246, 0.35)';
  }
}

async function startGdriveOauthConnect() {
  const cidInput = document.getElementById('settingGdriveClientId');
  const csecInput = document.getElementById('settingGdriveClientSecret');
  const clientId = cidInput ? cidInput.value.trim() : '';
  const clientSecret = csecInput ? csecInput.value.trim() : '';
  if (!clientId || !clientSecret) {
    showGdriveOauthStatusMsg('먼저 OAuth Client ID와 Client Secret을 입력(또는 credentials.json 불러오기)해 주세요.', 'error');
    return;
  }
  showGdriveOauthStatusMsg('Google 인증 URL을 준비 중입니다...', 'info');
  try {
    const res = await fetch('/api/gdrive/oauth/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: clientId, client_secret: clientSecret }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success || !data.auth_url) {
      showGdriveOauthStatusMsg(`❌ ${data.error || 'OAuth 시작 실패'}`, 'error');
      return;
    }
    lastGdriveRedirectUri = data.redirect_uri || '';
    const manualBox = document.getElementById('gdriveManualCodeBox');
    if (manualBox) manualBox.style.display = 'block';
    const popup = window.open(data.auth_url, 'gdrive_oauth_popup', 'width=540,height=680');
    if (!popup) {
      showGdriveOauthStatusMsg('팝업이 차단되었습니다. 브라우저 팝업을 허용한 뒤 다시 시도해 주세요.', 'error');
      return;
    }
    showGdriveOauthStatusMsg('열린 Google 창에서 계정을 선택하고 권한을 허용해 주세요. (로컬 접속 시 자동 완료, 원격 접속 시 이동된 주소창 URL을 아래 칸에 붙여넣기)', 'info');
  } catch (err) {
    showGdriveOauthStatusMsg(`❌ 요청 오류: ${err && err.message ? err.message : '알 수 없는 오류'}`, 'error');
  }
}

async function exchangeGdriveManualCode() {
  const codeInput = document.getElementById('gdriveOauthManualCode');
  const cidInput = document.getElementById('settingGdriveClientId');
  const csecInput = document.getElementById('settingGdriveClientSecret');
  const rawCode = codeInput ? codeInput.value.trim() : '';
  if (!rawCode) {
    showGdriveOauthStatusMsg('리다이렉트된 주소 또는 인증 코드(code)를 붙여넣어 주세요.', 'error');
    return;
  }
  showGdriveOauthStatusMsg('Google 인증 코드를 교환 중입니다...', 'info');
  try {
    const res = await fetch('/api/gdrive/oauth/exchange', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code: rawCode,
        client_id: cidInput ? cidInput.value.trim() : '',
        client_secret: csecInput ? csecInput.value.trim() : '',
        redirect_uri: lastGdriveRedirectUri,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success) {
      showGdriveOauthStatusMsg(`❌ ${data.error || '인증 코드 교환 실패'}`, 'error');
      return;
    }
    updateGdriveOauthBadgeUI(true, data.email || '');
    const freeStr = typeof data.free_bytes === 'number' ? ` (남은 용량: ${formatBytes(data.free_bytes)})` : '';
    showGdriveOauthStatusMsg(`✅ Google Drive 연결 완료: ${data.email || '연결됨'}${freeStr}`, 'success');
    if (codeInput) codeInput.value = '';
    const manualBox = document.getElementById('gdriveManualCodeBox');
    if (manualBox) manualBox.style.display = 'none';
    showToast('Google Drive 공식 API가 연결되었습니다.');
  } catch (err) {
    showGdriveOauthStatusMsg(`❌ 요청 오류: ${err && err.message ? err.message : '알 수 없는 오류'}`, 'error');
  }
}

async function verifyGdriveOauthStatus() {
  showGdriveOauthStatusMsg('Google Drive API 연결 및 여유 용량을 확인하는 중...', 'info');
  try {
    const res = await fetch('/api/gdrive/oauth/status?verify=1');
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.success || !data.connected) {
      updateGdriveOauthBadgeUI(false, '');
      showGdriveOauthStatusMsg(`❌ ${data.error || '연결이 만료되었거나 유효하지 않습니다. 다시 연결해 주세요.'}`, 'error');
      return;
    }
    updateGdriveOauthBadgeUI(true, data.email || '');
    const quotaText =
      typeof data.free_bytes === 'number' && typeof data.limit_bytes === 'number' && data.limit_bytes > 0
        ? ` · 남은 용량 ${formatBytes(data.free_bytes)} / ${formatBytes(data.limit_bytes)}`
        : '';
    showGdriveOauthStatusMsg(`✅ 정상 연결됨 (${data.email || 'Google 계정'}${quotaText})`, 'success');
  } catch (err) {
    showGdriveOauthStatusMsg(`❌ 확인 실패: ${err && err.message ? err.message : '알 수 없는 오류'}`, 'error');
  }
}

async function disconnectGdriveOauth() {
  try {
    const res = await fetch('/api/gdrive/oauth/disconnect', { method: 'POST' });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.success) {
      updateGdriveOauthBadgeUI(false, '');
      showGdriveOauthStatusMsg('Google Drive 연결이 해제되었습니다.', 'info');
      showToast('Google Drive 연결이 해제되었습니다.');
    }
  } catch (err) {
    showGdriveOauthStatusMsg('연결 해제 요청 중 오류가 발생했습니다.', 'error');
  }
}

function initGdriveOauthEvents() {
  const btnLoadJson = document.getElementById('btnLoadGdriveJson');
  const fileJson = document.getElementById('gdriveCredentialsFile');
  if (btnLoadJson && fileJson) {
    btnLoadJson.addEventListener('click', () => fileJson.click());
    fileJson.addEventListener('change', () => {
      const f = fileJson.files && fileJson.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        try {
          const parsed = JSON.parse(String(reader.result || '{}'));
          const cfg = parsed.installed || parsed.web || parsed;
          const cid = (cfg && cfg.client_id) || '';
          const csec = (cfg && cfg.client_secret) || '';
          if (!cid || !csec) {
            showGdriveOauthStatusMsg('❌ 올바른 Google OAuth credentials.json 형식이 아닙니다 (client_id/client_secret 누락).', 'error');
            return;
          }
          const cidEl = document.getElementById('settingGdriveClientId');
          const csecEl = document.getElementById('settingGdriveClientSecret');
          if (cidEl) cidEl.value = cid;
          if (csecEl) csecEl.value = csec;
          showGdriveOauthStatusMsg('✅ credentials.json에서 Client ID / Secret을 불러왔습니다. 이제 "Google 계정 연결" 버튼을 눌러 주세요.', 'success');
        } catch (e) {
          showGdriveOauthStatusMsg('❌ JSON 파일을 읽는 중 오류가 발생했습니다.', 'error');
        } finally {
          fileJson.value = '';
        }
      };
      reader.readAsText(f, 'utf-8');
    });
  }

  const btnConnect = document.getElementById('btnGdriveOauthConnect');
  if (btnConnect) btnConnect.addEventListener('click', startGdriveOauthConnect);
  const btnVerify = document.getElementById('btnGdriveOauthVerify');
  if (btnVerify) btnVerify.addEventListener('click', verifyGdriveOauthStatus);
  const btnDisconnect = document.getElementById('btnGdriveOauthDisconnect');
  if (btnDisconnect) btnDisconnect.addEventListener('click', disconnectGdriveOauth);
  const btnExchange = document.getElementById('btnExchangeGdriveCode');
  if (btnExchange) btnExchange.addEventListener('click', exchangeGdriveManualCode);

  window.addEventListener('message', (event) => {
    if (event.origin !== window.location.origin) return;
    const msg = event && event.data;
    if (!msg || msg.type !== 'gdrive-oauth-done') return;
    if (msg.success) {
      updateGdriveOauthBadgeUI(true, msg.email || '');
      showGdriveOauthStatusMsg(`✅ ${msg.message || 'Google Drive 연결 완료'}`, 'success');
      const manualBox = document.getElementById('gdriveManualCodeBox');
      if (manualBox) manualBox.style.display = 'none';
      showToast('Google Drive 공식 API가 연결되었습니다.');
    } else {
      showGdriveOauthStatusMsg(`❌ ${msg.message || 'Google Drive 연결 실패'}`, 'error');
    }
  });
}

// ==========================================
// 12. 백그라운드 주기적 저장소 용량 동기화 (30초) & 메인 툴바 바인딩
// ==========================================
(function initMainToolbarEnhancements() {
  const clearUrlBtn = document.getElementById('clearUrlBtn');
  if (clearUrlBtn) {
    clearUrlBtn.addEventListener('click', () => {
      if (urlInput) {
        urlInput.value = '';
        urlInput.focus();
      }
      if (subfolderInput) subfolderInput.value = '';
      if (teraboxPwdInput) teraboxPwdInput.value = '';
    });
  }

  if (urlInput && downloadForm) {
    urlInput.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
        e.preventDefault();
        if (typeof downloadForm.requestSubmit === 'function') {
          downloadForm.requestSubmit();
        } else {
          downloadForm.dispatchEvent(new Event('submit', { cancelable: true }));
        }
      }
    });
  }

  const jobSearchInput = document.getElementById('jobSearchInput');
  if (jobSearchInput) {
    jobSearchInput.addEventListener('input', () => {
      currentJobSearch = jobSearchInput.value || '';
      currentPage = 1;
      renderJobs();
    });
  }

  const jobSourceFilter = document.getElementById('jobSourceFilter');
  if (jobSourceFilter) {
    jobSourceFilter.querySelectorAll('[data-source-filter]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const mode = btn.getAttribute('data-source-filter') || 'all';
        currentSourceFilter = mode;
        jobSourceFilter.querySelectorAll('[data-source-filter]').forEach((b) => {
          b.classList.toggle('active', b === btn);
        });
        currentPage = 1;
        renderJobs();
      });
    });
  }

  const retryAllFailedBtn = document.getElementById('retryAllFailedBtn');
  if (retryAllFailedBtn) {
    retryAllFailedBtn.addEventListener('click', async () => {
      const failedJobs = Object.values(jobsMap).filter((j) => j && j.status === 'failed');
      if (failedJobs.length === 0) return;
      retryAllFailedBtn.disabled = true;
      let okCount = 0;
      for (const j of failedJobs) {
        try {
          const r = await fetch(`/api/jobs/${encodeURIComponent(j.id)}/retry`, { method: 'POST' });
          if (r.ok) okCount++;
        } catch (_) {}
      }
      showToast(`실패 작업 ${okCount}건을 다시 시도합니다.`);
      await fetchJobs();
    });
  }
})();

setInterval(() => {
  if (!document.hidden) {
    refreshStorageInfo();
  }
}, 30000);

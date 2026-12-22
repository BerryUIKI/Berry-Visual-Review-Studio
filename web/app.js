'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const STATE_LABEL = {
  unreviewed: '待审',
  commented: '已评论',
  changes: '需修改',
  approved: '已通过',
};
const EVENT_LABEL = {
  COMMENT: '评论',
  APPROVE: '通过',
  REQUEST_CHANGES: '请求修改',
};
const SUBMITTER_KIND_LABEL = { ai: 'AI', human: '真人' };
const ALLOWED_IMAGE_EXT = /\.(png|jpe?g|webp|gif)$/i;

const state = {
  library: null,
  reviews: { version: 2, viewerId: null, sets: {} },
  session: { authenticated: false, user: null, hasAccounts: false },
  currentSetId: null,
  filter: 'all',
  visibleIds: [],
  chatTheme: 'light',
  detail: null,
  lastExport: null,
  pendingAuthAction: null,
  authMode: 'login',
  submissionFiles: [],
  reviewModal: null,
};

class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

/* ------------------------------------------------------------- utilities */

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function pad2(n) { return String(n).padStart(2, '0'); }

function prettyTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function initial(name, fallback = '?') {
  const text = String(name || '').trim();
  return text ? Array.from(text)[0] : fallback;
}

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function mediaUrl(input) {
  if (!input) return '';
  if (typeof input === 'string') {
    if (input.startsWith('/')) return input;
    return '/files/' + input.split('/').map(encodeURIComponent).join('/');
  }
  if (input.url) return input.url;
  if (input.path) return mediaUrl(input.path);
  return '';
}

async function api(path, options = {}) {
  const init = { credentials: 'same-origin', ...options };
  if (init.body !== undefined && !init.headers) {
    init.headers = { 'Content-Type': 'application/json' };
  }
  const res = await fetch(path, init);
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (data?.error) message = data.error;
    } catch (_) { /* ignore */ }
    throw new ApiError(message, res.status);
  }
  return res.json();
}

let toastTimer = null;
function toast(message, isError = false) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.toggle('error', isError);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 2800);
}

/* --------------------------------------------------------------- auth */

function isLoggedIn() { return Boolean(state.session.authenticated && state.session.user); }

function renderAuthArea() {
  const area = $('#auth-area');
  if (isLoggedIn()) {
    const user = state.session.user;
    area.innerHTML = `
      <div class="user-chip" title="当前审阅账号">
        <span class="avatar">${esc(initial(user.displayName || user.username))}</span>
        <span class="user-chip-text"><b>${esc(user.displayName || user.username)}</b><small>@${esc(user.username)}</small></span>
        <button class="link-btn" id="btn-logout">退出</button>
      </div>`;
  } else {
    area.innerHTML = `<button class="btn ghost" id="btn-login">登录审阅账号</button>`;
  }
}

function setAuthMode(mode) {
  state.authMode = mode;
  $$('#auth-overlay [data-auth-tab]').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.authTab === mode);
  });
  const register = mode === 'register';
  $('#auth-display-row').hidden = !register;
  $('#auth-title').textContent = register ? '创建本地审阅账号' : '登录审阅账号';
  $('#auth-submit').textContent = register ? '创建账号并登录' : '登录';
  $('#auth-password').autocomplete = register ? 'new-password' : 'current-password';
  $('#auth-hint').textContent = register
    ? '账号只保存在本机 .local/accounts.json，密码以 PBKDF2 哈希保存。'
    : '审阅操作必须登录；提交的 Review 会记录账号、显示名称和时间。';
  $('#auth-error').hidden = true;
}

function openAuth(mode = null, after = undefined) {
  if (after !== undefined) state.pendingAuthAction = after;
  let selected = mode;
  if (!selected) selected = state.session.hasAccounts ? 'login' : 'register';
  if (!state.session.hasAccounts && selected === 'login') selected = 'register';
  $('#auth-form').reset();
  setAuthMode(selected);
  $('#auth-overlay').hidden = false;
  setTimeout(() => $('#auth-username').focus(), 30);
}

function closeAuth() {
  $('#auth-overlay').hidden = true;
  state.pendingAuthAction = null;
}

function requireAuth(action) {
  if (isLoggedIn()) return action();
  openAuth('login', action);
  return undefined;
}

async function runAfterAuth() {
  const action = state.pendingAuthAction;
  state.pendingAuthAction = null;
  if (typeof action === 'function') {
    try { await action(); } catch (err) { toast(err.message, true); }
  }
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  const register = state.authMode === 'register';
  const errorEl = $('#auth-error');
  errorEl.hidden = true;
  const username = $('#auth-username').value.trim();
  const password = $('#auth-password').value;
  const displayName = $('#auth-display').value.trim();
  const submit = $('#auth-submit');
  submit.disabled = true;
  try {
    const payload = register
      ? { username, displayName, password }
      : { username, password };
    const session = await api(register ? '/api/auth/register' : '/api/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    state.session = {
      authenticated: Boolean(session.authenticated),
      user: session.user,
      hasAccounts: Boolean(session.hasAccounts),
    };
    await refreshState();
    $('#auth-overlay').hidden = true;
    renderAuthArea();
    renderTopStats();
    renderSidebar();
    if (state.detail) renderDetail(); else renderContent();
    toast(register ? '审阅账号已创建并登录' : '已登录审阅账号');
    await runAfterAuth();
  } catch (err) {
    errorEl.textContent = err.message;
    errorEl.hidden = false;
  } finally {
    submit.disabled = false;
  }
}

async function handleLogout() {
  try {
    await flushCurrentNote();
    if (state.detail) closeDetail();
    const session = await api('/api/auth/logout', { method: 'POST', body: '{}' });
    state.session = {
      authenticated: Boolean(session.authenticated),
      user: session.user,
      hasAccounts: Boolean(session.hasAccounts),
    };
    await refreshState();
    renderAuthArea();
    renderTopStats();
    renderSidebar();
    renderContent();
    toast('已退出审阅账号');
  } catch (err) {
    toast('退出失败：' + err.message, true);
  }
}

function showAuthError(err, retry) {
  if (err?.status === 401) {
    openAuth('login', retry);
    return true;
  }
  return false;
}

/* ---------------------------------------------------------- review data */

function getSetInfo(setId) {
  return state.reviews?.sets?.[setId] || {
    setId,
    reviewState: 'unreviewed',
    latestReview: null,
    reviews: [],
    pendingReview: null,
  };
}

function applySetState(setId, setState) {
  if (!setState) return;
  if (!state.reviews.sets) state.reviews.sets = {};
  state.reviews.sets[setId] = setState;
}

function submittedComments(setId) {
  const result = [];
  for (const review of getSetInfo(setId).reviews || []) {
    for (const comment of review.comments || []) {
      result.push({
        ...comment,
        reviewId: review.id,
        reviewer: review.reviewer,
        event: review.event,
        submittedAt: review.submittedAt,
        isDraft: false,
      });
    }
  }
  return result;
}

function visibleCommentsForItem(setId, itemId) {
  const info = getSetInfo(setId);
  const result = submittedComments(setId).filter((c) => c.itemId === itemId);
  const pending = info.pendingReview;
  if (pending) {
    for (const comment of pending.comments || []) {
      if (comment.itemId !== itemId) continue;
      result.push({
        ...comment,
        reviewId: pending.id,
        reviewer: pending.reviewer || state.session.user,
        event: null,
        submittedAt: null,
        isDraft: true,
      });
    }
  }
  return result;
}

function pendingNoteFor(setId, itemId) {
  const pending = getSetInfo(setId).pendingReview;
  if (!pending) return null;
  return (pending.comments || []).find((c) => c.itemId === itemId && c.kind === 'note') || null;
}

function setCommentCounts(setId) {
  const submitted = submittedComments(setId);
  const pending = getSetInfo(setId).pendingReview?.comments || [];
  return {
    submitted: submitted.length,
    draft: pending.length,
    total: submitted.length + pending.length,
    annotations: submitted.concat(pending).filter((c) => c.annotation).length,
  };
}

function computeStats() {
  const stats = {
    sets: 0, items: 0, approved: 0, changes: 0, commented: 0,
    unreviewed: 0, reviews: 0, comments: 0, annotations: 0,
    pendingSubmissions: 0, reviewedSets: 0,
  };
  if (!state.library) return stats;
  stats.sets = state.library.sets.length;
  for (const set of state.library.sets) {
    const info = getSetInfo(set.id);
    stats.items += set.items.length;
    stats[info.reviewState] += 1;
    stats.reviews += (info.reviews || []).length;
    const counts = setCommentCounts(set.id);
    stats.comments += counts.total;
    stats.annotations += counts.annotations;
    if (info.reviewState !== 'unreviewed') stats.reviewedSets += 1;
    if (set.submission && info.reviewState === 'unreviewed') stats.pendingSubmissions += 1;
  }
  return stats;
}

function getSet(setId) { return state.library?.sets.find((s) => s.id === setId) || null; }
function currentSet() { return state.currentSetId ? getSet(state.currentSetId) : null; }

async function refreshState() {
  state.reviews = await api('/api/state');
}

async function loadInitialData() {
  const [session, library, reviews] = await Promise.all([
    api('/api/auth/session'),
    api('/api/library'),
    api('/api/state'),
  ]);
  state.session = {
    authenticated: Boolean(session.authenticated),
    user: session.user,
    hasAccounts: Boolean(session.hasAccounts),
  };
  state.library = library;
  state.reviews = reviews;
}

/* ------------------------------------------------------------- top/side */

function renderTopStats() {
  const t = computeStats();
  $('#top-stats').innerHTML = `
    <span class="pill"><b>${t.sets}</b> 套 · <b>${t.items}</b> 张</span>
    <span class="pill"><i class="dot green"></i>通过 <b>${t.approved}</b></span>
    <span class="pill"><i class="dot amber"></i>需改 <b>${t.changes}</b></span>
    <span class="pill"><i class="dot blue"></i>评论 <b>${t.commented}</b></span>
    <span class="pill"><i class="dot gray"></i>待审 <b>${t.unreviewed}</b></span>`;
}

function renderSidebar() {
  const groups = new Map();
  for (const set of state.library?.sets || []) {
    if (!groups.has(set.ipLabel)) groups.set(set.ipLabel, []);
    groups.get(set.ipLabel).push(set);
  }
  let html = '';
  for (const [label, sets] of groups) {
    html += `<div class="ip-group"><div class="ip-head"><span class="ip-name">${esc(label)}</span><span class="ip-count">${sets.length} 套</span></div>`;
    for (const set of sets) {
      const info = getSetInfo(set.id);
      const commentCounts = setCommentCounts(set.id);
      const stateKey = info.reviewState;
      const pct = (stateKey === 'approved' || stateKey === 'changes') ? 100
        : stateKey === 'commented' ? 65
          : info.pendingReview ? 30 : 0;
      const kind = set.submission?.submitter?.kind;
      html += `
        <button class="set-item ${state.currentSetId === set.id ? 'active' : ''}" data-set-id="${esc(set.id)}" title="${esc(set.name)}">
          <div class="set-item-top">
            <span class="set-item-name">${esc(set.name)}</span>
            <span class="set-item-pct st-${stateKey}">${STATE_LABEL[stateKey]}</span>
          </div>
          <div class="set-item-bar"><i class="bar-${stateKey}" style="width:${pct}%"></i></div>
          <div class="set-item-meta">
            <span>${set.items.length} 张</span>
            ${commentCounts.total ? `<span>意见 ${commentCounts.total}</span>` : ''}
            ${info.pendingReview ? '<span class="draft">草稿</span>' : ''}
            ${set.submission ? `<span>${kindLabel(kind)} 提交</span>` : ''}
          </div>
        </button>`;
    }
    html += '</div>';
  }
  $('#set-list').innerHTML = html || '<div class="ann-empty" style="padding:16px">还没有识别到素材套。</div>';
  if (state.library?.exportsAvailable === false) {
    $('#side-foot').innerHTML = `等待素材目录：<code>${esc(state.library.exportsRoot)}</code><br>工作台保持运行，仍可接收待审提交；目录出现后点 ↻ 重新扫描。`;
  } else {
    $('#side-foot').innerHTML = '来源：<code>exports</code> 只读 + 本机待审提交<br>Review 由审阅账号签名，保存在 <code>.local/</code>，不进入 Git。';
  }
}

function kindLabel(kind) { return SUBMITTER_KIND_LABEL[kind] || '待审'; }

/* --------------------------------------------------------------- content */

function renderContent() {
  const set = currentSet();
  if (!set) { renderHome(); return; }
  renderSetView(set);
}

function renderHome() {
  const sets = state.library?.sets || [];
  const t = computeStats();
  const cards = sets.map((set) => {
    const info = getSetInfo(set.id);
    const stateKey = info.reviewState;
    const cover = mediaUrl(set.previewUrl || set.preview || set.items[0]?.url);
    const latest = info.latestReview;
    const latestText = latest
      ? `${esc(latest.reviewer?.displayName || latest.reviewer?.username || '审阅人')} · ${prettyTime(latest.submittedAt)}`
      : '尚无已提交审阅';
    const kind = set.submission?.submitter?.kind;
    return `
      <button class="home-card" data-set-id="${esc(set.id)}">
        <div class="home-card-cover">
          ${cover ? `<img loading="lazy" src="${cover}" alt="">` : ''}
          <span class="state-badge ${stateKey} home-badge">${STATE_LABEL[stateKey]}</span>
          ${set.submission ? `<span class="kind-badge home-kind">${kindLabel(kind)} 提交</span>` : ''}
        </div>
        <div class="home-card-body">
          <div class="home-card-ip">${esc(set.ipLabel)}${set.submission ? ` · 目标 ${esc(set.submission.targetIpLabel || set.submission.targetIp)}` : ''}</div>
          <div class="home-card-name">${esc(set.name)}</div>
          <div class="home-card-meta"><span>${set.items.length} 张</span><span>${latestText}</span></div>
          <div class="home-card-bar"><i class="bar-${stateKey}" style="width:${stateKey === 'unreviewed' ? (info.pendingReview ? 30 : 0) : 100}%"></i></div>
        </div>
      </button>`;
  }).join('');

  const waitingNotice = state.library?.exportsAvailable === false
    ? `<div class="review-notice gate wait-mode">
        <div><b>等待素材目录</b><span><code>${esc(state.library.exportsRoot)}</code> 暂不存在。工作台会继续运行，也可以先提交待审内容；目录出现后点击左侧 ↻ 重新扫描。</span></div>
      </div>`
    : '';
  $('#content').innerHTML = `
    <div class="hero">
      <div>
        <h2>GitHub 风格审阅，一次提交一套结论</h2>
        <p>登录审阅账号后，在单张图片上留下意见和局部批注，再统一提交 <b>评论 / 通过 / 请求修改</b>。AI 或真人产出的新素材可通过「提交待审」自动入库。</p>
      </div>
      <div class="hero-stats">
        <div class="hero-stat"><strong>${t.sets}</strong><span>素材套</span></div>
        <div class="hero-stat"><strong>${t.items}</strong><span>图片</span></div>
        <div class="hero-stat"><strong>${t.pendingSubmissions}</strong><span>待审入库</span></div>
        <div class="hero-stat"><strong>${t.reviewedSets}</strong><span>已有 Review</span></div>
      </div>
    </div>
    ${waitingNotice}
    <div class="home-grid">${cards || '<div class="empty-state">素材库为空。可先点击右上角「＋ 提交待审」，或等待素材目录出现后点击 ↻ 重新扫描。</div>'}</div>
    <div class="shortcut-card">
      <span><b>审阅流程</b></span>
      <span>1. 登录审阅账号</span>
      <span>2. 打开图片写意见或 <kbd>C</kbd> 圈选批注</span>
      <span>3. 点击「提交审阅」选择 评论 / 通过 / 请求修改</span>
      <span><kbd>N</kbd> 聚焦图片意见</span><span><kbd>←</kbd><kbd>→</kbd> 切换</span><span><kbd>Esc</kbd> 关闭</span>
    </div>`;
}

function filterItems(set, filter) {
  if (filter === 'all') return set.items;
  if (filter === 'clean') {
    return set.items.filter((item) => visibleCommentsForItem(set.id, item.id).length === 0);
  }
  const comments = (item) => visibleCommentsForItem(set.id, item.id);
  if (filter === 'commented') return set.items.filter((item) => comments(item).length > 0);
  if (filter === 'annotated') return set.items.filter((item) => comments(item).some((c) => c.annotation));
  return set.items;
}

function cardHtml(set, item) {
  const comments = visibleCommentsForItem(set.id, item.id);
  const annCount = comments.filter((c) => c.annotation).length;
  const hasDraft = comments.some((c) => c.isDraft);
  const num = item.number !== null ? pad2(item.number) : '';
  return `
    <button class="card" data-set-id="${esc(set.id)}" data-item-id="${esc(item.id)}">
      <div class="card-thumb">
        <img loading="lazy" src="${mediaUrl(item)}" alt="${esc(item.title)}">
        ${num ? `<span class="card-num">${num}</span>` : ''}
        ${comments.length ? `<span class="card-comment-badge ${hasDraft ? 'draft' : ''}">${hasDraft ? '草稿 ' : '意见 '}${comments.length}</span>` : ''}
        ${annCount ? `<span class="card-ann-badge">${annCount} 条圈选</span>` : ''}
      </div>
      <div class="card-body">
        <div class="card-title">${esc(item.title)}</div>
        <div class="card-meta"><span>${comments.length ? '已留意见' : '点击审阅'}</span><span>${item.bytes ? formatBytes(item.bytes) : ''}</span></div>
      </div>
    </button>`;
}

function renderReviewBanner(set, info) {
  const latest = info.latestReview;
  const parts = [];
  if (!isLoggedIn()) {
    parts.push(`
      <div class="review-notice gate">
        <div><b>审阅前请先登录审阅账号</b><span>Review 会记录审阅人账号与提交时间，草稿仅自己可见。</span></div>
        <button class="btn small primary" data-action="login">登录 / 创建账号</button>
      </div>`);
  } else if (info.pendingReview) {
    const count = (info.pendingReview.comments || []).length;
    parts.push(`
      <div class="review-notice pending">
        <div><b>${esc(state.session.user.displayName)} 的审阅草稿</b><span>${count ? `${count} 条待提交意见` : '尚未添加逐图意见'} · 提交后公开并不可修改</span></div>
        <div class="notice-actions">
          <button class="btn small primary" data-action="submit-review">提交审阅</button>
          <button class="btn small ghost" data-action="discard-review">放弃草稿</button>
        </div>
      </div>`);
  } else if (isLoggedIn()) {
    parts.push(`
      <div class="review-notice hint">
        <div><b>${latest ? '继续审阅' : '开始审阅'}</b><span>打开任意图片写意见或圈选批注，系统会自动为你建立待提交的 Review 草稿。</span></div>
        <button class="btn small ghost" data-action="submit-review">直接提交审阅</button>
      </div>`);
  }
  if (latest) {
    const reviewer = latest.reviewer || {};
    const name = reviewer.displayName || reviewer.username || '审阅人';
    parts.push(`
      <div class="latest-review-card">
        <span class="avatar">${esc(initial(name))}</span>
        <div class="latest-review-main">
          <div class="latest-review-top">
            <b>${esc(name)}</b>
            <span class="handle">@${esc(reviewer.username || '')}</span>
            <span class="event-badge ${esc(latest.event)}">${EVENT_LABEL[latest.event] || latest.event}</span>
            <span class="review-count">${latest.commentCount || 0} 条逐图意见</span>
            <time>${prettyTime(latest.submittedAt)}</time>
          </div>
          ${latest.summary ? `<p class="latest-review-summary">${esc(latest.summary)}</p>` : '<p class="latest-review-summary muted">（无审阅总结）</p>'}
        </div>
      </div>`);
  }
  return parts.join('');
}

function submissionCardHtml(set) {
  const sub = set.submission;
  if (!sub) return '';
  const person = sub.submitter || {};
  const kind = SUBMITTER_KIND_LABEL[person.kind] || person.kind || '未知';
  return `
    <div class="submission-card">
      <div class="submission-top">
        <span class="kind-badge">${esc(kind)} 提交</span>
        <b>${esc(person.name || '未知提交人')}</b>
        ${person.tool ? `<span class="handle">${esc(person.tool)}</span>` : ''}
        <span class="submission-dot">·</span>
        <span>目标 IP：${esc(sub.targetIpLabel || sub.targetIp || '其他')}</span>
        <span class="submission-dot">·</span>
        <time>${prettyTime(sub.submittedAt)}</time>
      </div>
      ${sub.description ? `<p>${esc(sub.description)}</p>` : ''}
    </div>`;
}

function commentLinesForTimeline(set, review) {
  const itemLookup = new Map(set.items.map((item) => [item.id, item]));
  return (review.comments || []).map((comment) => {
    const item = itemLookup.get(comment.itemId);
    const title = item
      ? `${item.number !== null ? pad2(item.number) + ' · ' : ''}${item.title}`
      : comment.itemId;
    const region = comment.annotation
      ? `区域 x=${Math.round(comment.annotation.x * 100)}% y=${Math.round(comment.annotation.y * 100)}% · ${Math.round(comment.annotation.w * 100)}×${Math.round(comment.annotation.h * 100)}%`
      : '图片意见';
    return `
      <button class="timeline-comment" data-open-item="${esc(comment.itemId)}" data-comment-id="${esc(comment.id)}">
        <span class="timeline-comment-title">${esc(title)}</span>
        <span class="timeline-comment-body">${esc(comment.body)}</span>
        <span class="timeline-comment-meta">${esc(region)}</span>
      </button>`;
  }).join('');
}

function renderTimeline(set, info) {
  const reviews = [...(info.reviews || [])].reverse();
  if (!reviews.length) return '';
  const items = reviews.map((review) => {
    const reviewer = review.reviewer || {};
    const name = reviewer.displayName || reviewer.username || '审阅人';
    return `
      <article class="timeline-review">
        <div class="timeline-head">
          <span class="avatar small">${esc(initial(name))}</span>
          <div class="timeline-author">
            <b>${esc(name)}</b><span class="handle">@${esc(reviewer.username || '')}</span>
            <span class="event-badge ${esc(review.event)}">${EVENT_LABEL[review.event] || review.event}</span>
          </div>
          <time>${prettyTime(review.submittedAt)}</time>
        </div>
        ${review.summary ? `<p class="timeline-summary">${esc(review.summary)}</p>` : ''}
        ${(review.comments || []).length ? `<div class="timeline-comments">${commentLinesForTimeline(set, review)}</div>` : ''}
      </article>`;
  }).join('');
  return `<section class="review-timeline"><h3>审阅时间线</h3>${items}</section>`;
}

function renderSetView(set) {
  const info = getSetInfo(set.id);
  const stateKey = info.reviewState;
  const visible = filterItems(set, state.filter);
  state.visibleIds = visible.map((i) => i.id);
  const itemsWithComments = set.items.filter((item) => visibleCommentsForItem(set.id, item.id).length > 0).length;
  const itemsWithAnnotations = set.items.filter((item) => visibleCommentsForItem(set.id, item.id).some((c) => c.annotation)).length;
  const filters = [
    ['all', '全部', set.items.length],
    ['commented', '有意见', itemsWithComments],
    ['annotated', '有圈选', itemsWithAnnotations],
    ['clean', '无意见', set.items.length - itemsWithComments],
  ];
  const sub = set.submission;
  const kicker = sub
    ? `待审提交 · 目标 ${sub.targetIpLabel || sub.targetIp || '其他'}`
    : `${set.ipLabel} · ${set.revisionBase !== set.id ? '修订版' : '素材套'}`;
  const counts = setCommentCounts(set.id);
  $('#content').innerHTML = `
    <div class="set-head">
      <div>
        <div class="set-kicker">${esc(kicker)}</div>
        <div class="set-title-row">
          <h2>${esc(set.name)}</h2>
          <span class="state-badge ${stateKey}">${STATE_LABEL[stateKey]}</span>
        </div>
        <div class="set-sub">
          <span>${set.items.length} 张图片</span>
          <span>${info.reviews.length} 次审阅</span>
          ${counts.total ? `<span>${counts.total} 条意见 / 批注</span>` : ''}
          ${info.pendingReview ? '<span class="draft">有未提交草稿</span>' : ''}
        </div>
      </div>
      <div class="set-head-actions">
        ${set.previewUrl ? `<a class="btn ghost" target="_blank" rel="noopener" href="${mediaUrl(set.previewUrl)}">整图预览</a>` : ''}
        ${sub ? '' : '<button class="btn ghost" data-action="compare-set">⇄ 对比版本</button>'}
        <button class="btn primary" data-action="submit-review">提交审阅</button>
      </div>
    </div>
    ${submissionCardHtml(set)}
    ${renderReviewBanner(set, info)}
    <div class="filters">
      ${filters.map(([key, label, n]) => `<button class="filter-chip ${state.filter === key ? 'active' : ''}" data-filter="${key}">${label} <span class="n">${n}</span></button>`).join('')}
    </div>
    ${visible.length ? `<div class="grid">${visible.map((item) => cardHtml(set, item)).join('')}</div>` : '<div class="empty-state">这个筛选下没有图片。</div>'}
    ${renderTimeline(set, info)}
    ${(!sub && set.caption) ? `<details class="caption-box"><summary>专辑文案</summary><pre>${esc(set.caption)}</pre></details>` : ''}`;
}

function selectSet(setId) {
  if (!getSet(setId)) return;
  state.currentSetId = setId;
  state.filter = 'all';
  if (state.detail) { flushCurrentNote(); state.detail = null; $('#detail-overlay').hidden = true; }
  renderSidebar();
  renderContent();
  $('#content').scrollTop = 0;
}

/* ---------------------------------------------------------------- detail */

let noteTimer = null;

function detailListFor(setId) {
  const set = getSet(setId);
  if (!set) return [];
  if (state.currentSetId === set.id && state.visibleIds.length) {
    return state.visibleIds.map((id) => ({ setId: set.id, itemId: id }));
  }
  return set.items.map((item) => ({ setId: set.id, itemId: item.id }));
}

function openDetail(setId, itemId, list = null, activeCommentId = null) {
  const set = getSet(setId);
  const item = set?.items.find((i) => i.id === itemId);
  if (!set || !item) return;
  flushCurrentNote();
  const pendingNote = pendingNoteFor(setId, itemId);
  state.detail = {
    key: `${setId}::${itemId}`,
    setId,
    itemId,
    list: list || detailListFor(setId),
    zoom: false,
    drawMode: false,
    pendingRect: null,
    composer: false,
    activeCommentId,
    noteDraft: pendingNote?.body || '',
    noteDirty: false,
  };
  $('#detail-overlay').hidden = false;
  renderDetail(true);
  layoutDetailImage();
  if ($('#detail-img').complete) layoutDetailImage();
}

function closeDetail() {
  if (!state.detail) return;
  flushCurrentNote();
  state.detail = null;
  $('#detail-overlay').hidden = true;
  renderSidebar();
  renderTopStats();
  renderContent();
}

function currentDetailIndex() {
  const d = state.detail;
  if (!d) return -1;
  return d.list.findIndex((x) => x.setId === d.setId && x.itemId === d.itemId);
}

function detailNav(delta) {
  const d = state.detail;
  if (!d || d.list.length < 2) return;
  if (d.composer || d.pendingRect) return;
  const idx = currentDetailIndex();
  const next = d.list[(idx + delta + d.list.length) % d.list.length];
  const list = d.list;
  flushCurrentNote();
  openDetail(next.setId, next.itemId, list);
}

function detailReviewStripHtml(set, info) {
  const stateKey = info.reviewState;
  const latest = info.latestReview;
  const pendingCount = info.pendingReview ? (info.pendingReview.comments || []).length : 0;
  return `
    <div>
      <span class="state-badge ${stateKey}">${STATE_LABEL[stateKey]}</span>
      ${info.pendingReview ? `<span class="draft-chip">草稿 ${pendingCount} 条</span>` : ''}
    </div>
    <span class="detail-review-latest">${latest
      ? `${esc(latest.reviewer?.displayName || latest.reviewer?.username || '审阅人')} · ${EVENT_LABEL[latest.event] || latest.event} · ${prettyTime(latest.submittedAt)}`
      : '本套尚无已提交审阅'}</span>`;
}

function commentItemHtml(comment) {
  const reviewer = comment.reviewer || {};
  const name = comment.isDraft ? '你的草稿' : `${reviewer.displayName || reviewer.username || '审阅人'} · ${EVENT_LABEL[comment.event] || '评论'}`;
  const region = comment.annotation
    ? `区域 x=${Math.round(comment.annotation.x * 100)}% y=${Math.round(comment.annotation.y * 100)}% · ${Math.round(comment.annotation.w * 100)}×${Math.round(comment.annotation.h * 100)}%`
    : '图片意见';
  const time = comment.isDraft ? '提交 Review 后生效' : `${prettyTime(comment.submittedAt)}`;
  return `
    <li class="comment-item ${comment.isDraft ? 'draft' : ''} ${state.detail?.activeCommentId === comment.id ? 'active' : ''}" data-comment-id="${esc(comment.id)}">
      <span class="comment-ico">${comment.annotation ? '▭' : '💬'}</span>
      <div class="comment-main">
        <div class="comment-head"><b>${esc(name)}</b><span class="kind">${esc(region)}</span></div>
        <div class="comment-body">${esc(comment.body)}</div>
        <div class="comment-time">${esc(time)}</div>
      </div>
      ${comment.isDraft ? `<button class="del" data-delete-comment="${esc(comment.id)}" title="删除草稿批注">✕</button>` : ''}
    </li>`;
}

function renderDetail(initial = false) {
  const d = state.detail;
  if (!d) return;
  const set = getSet(d.setId);
  const item = set?.items.find((i) => i.id === d.itemId);
  if (!set || !item) return;
  const info = getSetInfo(d.setId);
  const listIdx = currentDetailIndex();
  const comments = visibleCommentsForItem(d.setId, d.itemId);

  $('#insp-kicker').textContent = `${set.ipLabel} · ${set.name}${listIdx >= 0 ? ` · ${listIdx + 1}/${d.list.length}` : ''}`;
  $('#insp-title').textContent = `${item.number !== null ? pad2(item.number) + ' · ' : ''}${item.title}`;
  $('#insp-file').textContent = item.path;

  const img = $('#detail-img');
  const url = mediaUrl(item);
  if (img.dataset.src !== url) {
    img.dataset.src = url;
    img.src = url;
    img.onload = () => layoutDetailImage();
  }
  $('#stage-caption').textContent = `${item.name} · ${STATE_LABEL[info.reviewState]} · ${comments.length} 条意见`;
  $('#detail-review-state').innerHTML = detailReviewStripHtml(set, info);

  const noteEl = $('#detail-note');
  const pendingNote = pendingNoteFor(d.setId, d.itemId);
  if (!d.noteDirty && document.activeElement !== noteEl) {
    d.noteDraft = pendingNote?.body || '';
  }
  noteEl.readOnly = !isLoggedIn();
  noteEl.placeholder = isLoggedIn()
    ? '写下这张图希望怎么改。意见先保存为你的 Review 草稿，提交后才公开生效。'
    : '请先登录审阅账号，再填写图片意见。';
  noteEl.value = d.noteDraft;
  renderNoteStatus();

  const visibleComments = comments
    .filter((c) => !(c.isDraft && c.kind === 'note'))
    .sort((a, b) => String(a.createdAt || '').localeCompare(String(b.createdAt || '')));
  $('#comment-list').innerHTML = visibleComments.length
    ? visibleComments.map(commentItemHtml).join('')
    : `<li class="comment-empty">${isLoggedIn() ? '还没有已提交意见或局部批注。' : '登录后可查看并添加审阅意见。'}</li>`;

  const composer = $('#ann-composer');
  composer.hidden = !d.composer;
  if (!d.composer) $('#ann-comment-input').value = '';
  $('#draw-hint').hidden = !d.drawMode;
  $('#img-wrap').classList.toggle('drawing', Boolean(d.drawMode));
  $('#btn-annotate').classList.toggle('active', Boolean(d.drawMode || d.composer));

  $('#chat-name').textContent = set.ipLabel;
  $('#chat-avatar').textContent = set.ipLabel[0] || '花';
  $('#chat-sticker').src = url;
  $('#chat-sim').dataset.theme = state.chatTheme;
  $$('#chat-sim .chat-toggle button').forEach((b) => b.classList.toggle('active', b.dataset.chatTheme === state.chatTheme));

  const related = [];
  if (set.previewUrl) related.push({ label: '套图预览', url: set.previewUrl });
  for (const rel of set.related || []) related.push({ label: rel.label, url: mediaUrl(rel) });
  const seen = new Set();
  const unique = related.filter((r) => { if (!r.url || seen.has(r.url)) return false; seen.add(r.url); return true; });
  $('#related-links').innerHTML = unique.length
    ? unique.map((r) => `<a href="${r.url}" target="_blank" rel="noopener">${esc(r.label)}<span>${esc(r.url.split('/').slice(-2).join('/'))}</span></a>`).join('')
    : '<div class="related-empty">该套没有额外关联图片。</div>';

  renderAnnLayer();
  $('#btn-zoom').textContent = d.zoom ? '适应窗口' : '1:1 原始尺寸';
}

function renderNoteStatus() {
  const d = state.detail;
  if (!d) return;
  const el = $('#note-status');
  if (!isLoggedIn()) {
    el.textContent = '登录审阅账号后可填写';
    return;
  }
  const existing = pendingNoteFor(d.setId, d.itemId)?.body || '';
  if (d.noteDirty || d.noteDraft !== existing) {
    el.textContent = '输入中…';
  } else if (d.noteDraft.trim()) {
    el.textContent = '草稿已保存 · 提交 Review 后生效';
  } else {
    el.textContent = '';
  }
}

async function flushCurrentNote() {
  const d = state.detail;
  if (!d) return;
  clearTimeout(noteTimer);
  noteTimer = null;
  if (!isLoggedIn()) { d.noteDirty = false; return; }
  const existing = pendingNoteFor(d.setId, d.itemId)?.body || '';
  const body = d.noteDraft;
  if (body === existing) {
    d.noteDirty = false;
    renderNoteStatus();
    return;
  }
  const setId = d.setId;
  const itemId = d.itemId;
  d.noteDirty = true;
  renderNoteStatus();
  try {
    const res = await api('/api/review/note', {
      method: 'POST',
      body: JSON.stringify({ setId, itemId, body }),
    });
    applySetState(setId, res.set);
    if (state.detail && state.detail.setId === setId && state.detail.itemId === itemId) {
      if (state.detail.noteDraft === body) state.detail.noteDirty = false;
      renderDetail();
      renderSidebar();
      renderTopStats();
    } else {
      renderSidebar();
      renderTopStats();
      if (!state.detail) renderContent();
    }
  } catch (err) {
    if (showAuthError(err, () => {
      if (state.detail) {
        state.detail.noteDraft = pendingNoteFor(state.detail.setId, state.detail.itemId)?.body || state.detail.noteDraft;
        renderDetail();
      }
    })) return;
    if (state.detail) $('#note-status').textContent = '保存失败';
    toast('意见草稿保存失败：' + err.message, true);
  }
}

function onNoteInput() {
  const d = state.detail;
  if (!d) return;
  if (!isLoggedIn()) {
    renderDetail();
    return;
  }
  d.noteDraft = $('#detail-note').value;
  const existing = pendingNoteFor(d.setId, d.itemId)?.body || '';
  d.noteDirty = d.noteDraft !== existing;
  renderNoteStatus();
  clearTimeout(noteTimer);
  noteTimer = setTimeout(flushCurrentNote, 650);
}

function onNoteClick() {
  if (!state.detail || isLoggedIn()) return;
  requireAuth(() => {
    if (!state.detail) return;
    state.detail.noteDraft = pendingNoteFor(state.detail.setId, state.detail.itemId)?.body || '';
    state.detail.noteDirty = false;
    renderDetail();
    $('#detail-note').focus();
  });
}

function focusDetailNote() {
  requireAuth(() => {
    if (!state.detail) return;
    const el = $('#detail-note');
    el.focus();
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  });
}

function beginDraw() {
  const d = state.detail;
  if (!d) return;
  requireAuth(() => {
    if (!state.detail) return;
    state.detail.composer = false;
    state.detail.pendingRect = null;
    state.detail.drawMode = true;
    renderDetail();
  });
}

function cancelComposer() {
  const d = state.detail;
  if (!d) return;
  d.pendingRect = null;
  d.composer = false;
  $('#ann-comment-input').value = '';
  renderDetail();
}

async function saveAnnotation() {
  const d = state.detail;
  if (!d || !d.pendingRect || !d.composer) return;
  if (!isLoggedIn()) {
    requireAuth(saveAnnotation);
    return;
  }
  const comment = $('#ann-comment-input').value.trim();
  if (!comment) { $('#ann-comment-input').focus(); return; }
  const r = d.pendingRect;
  const setId = d.setId;
  const itemId = d.itemId;
  try {
    const res = await api('/api/review/annotation', {
      method: 'POST',
      body: JSON.stringify({
        setId,
        itemId,
        body: comment,
        annotation: { shape: 'rect', x: r.x, y: r.y, w: r.w, h: r.h },
      }),
    });
    applySetState(setId, res.set);
    if (state.detail && state.detail.setId === setId && state.detail.itemId === itemId) {
      state.detail.pendingRect = null;
      state.detail.composer = false;
      state.detail.drawMode = false;
      state.detail.activeCommentId = res.comment.id;
      renderDetail();
    }
    renderSidebar();
    renderTopStats();
    toast('批注已加入 Review 草稿');
  } catch (err) {
    if (showAuthError(err, saveAnnotation)) return;
    toast('批注保存失败：' + err.message, true);
  }
}

async function deleteComment(commentId) {
  if (!isLoggedIn()) {
    requireAuth(() => deleteComment(commentId));
    return;
  }
  try {
    const res = await api('/api/review/comment/delete', {
      method: 'POST',
      body: JSON.stringify({ commentId }),
    });
    const setId = state.detail?.setId;
    if (setId) applySetState(setId, res.set);
    if (state.detail?.activeCommentId === commentId) state.detail.activeCommentId = null;
    if (state.detail) renderDetail();
    renderSidebar();
    renderTopStats();
    toast('草稿批注已删除');
  } catch (err) {
    if (showAuthError(err, () => deleteComment(commentId))) return;
    toast('删除失败：' + err.message, true);
  }
}

function renderAnnLayer() {
  const d = state.detail;
  if (!d) return;
  const annotations = visibleCommentsForItem(d.setId, d.itemId).filter((c) => c.annotation);
  let html = annotations.map((c, i) => {
    const a = c.annotation;
    return `
      <div class="ann-rect ${c.isDraft ? 'draft' : 'submitted'} ${d.activeCommentId === c.id ? 'active' : ''}" data-comment-id="${esc(c.id)}"
           style="left:${a.x * 100}%;top:${a.y * 100}%;width:${a.w * 100}%;height:${a.h * 100}%">
        <span class="tag">${i + 1}</span>
      </div>`;
  }).join('');
  if (d.pendingRect) {
    const r = d.pendingRect;
    html += `<div class="ann-rect pending" style="left:${r.x * 100}%;top:${r.y * 100}%;width:${r.w * 100}%;height:${r.h * 100}%"></div>`;
  }
  $('#ann-layer').innerHTML = html;
}

function layoutDetailImage() {
  const d = state.detail;
  if (!d) return;
  const img = $('#detail-img');
  const wrap = $('#img-wrap');
  const scroller = $('#stage-scroll');
  const w = img.naturalWidth;
  const h = img.naturalHeight;
  if (!w || !h) return;
  const availW = Math.max(200, scroller.clientWidth - 150);
  const availH = Math.max(200, scroller.clientHeight - 110);
  let scale = d.zoom ? 1 : Math.min(availW / w, availH / h, 3);
  scale = Math.max(scale, 0.1);
  const dw = Math.round(w * scale);
  const dh = Math.round(h * scale);
  wrap.style.width = `${dw}px`;
  wrap.style.height = `${dh}px`;
  img.style.width = `${dw}px`;
  img.style.height = `${dh}px`;
}

function clamp01(v) { return Math.max(0, Math.min(1, v)); }

function bindDetailEvents() {
  $('#detail-close').addEventListener('click', closeDetail);
  $('#detail-overlay').addEventListener('click', (e) => { if (e.target.id === 'detail-overlay') closeDetail(); });
  $('#detail-prev').addEventListener('click', () => detailNav(-1));
  $('#detail-next').addEventListener('click', () => detailNav(1));
  $('#btn-annotate').addEventListener('click', beginDraw);
  $('#btn-review-from-detail').addEventListener('click', () => {
    if (state.detail) openReviewModal(state.detail.setId);
  });
  $('#btn-zoom').addEventListener('click', () => {
    if (!state.detail) return;
    state.detail.zoom = !state.detail.zoom;
    layoutDetailImage();
    renderDetail();
  });

  const noteEl = $('#detail-note');
  noteEl.addEventListener('input', onNoteInput);
  noteEl.addEventListener('blur', flushCurrentNote);
  noteEl.addEventListener('click', onNoteClick);

  $('#ann-save-btn').addEventListener('click', saveAnnotation);
  $('#ann-cancel-btn').addEventListener('click', cancelComposer);
  $('#ann-comment-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); saveAnnotation(); }
  });

  $('#comment-list').addEventListener('click', (e) => {
    const d = state.detail;
    if (!d) return;
    const del = e.target.closest('[data-delete-comment]');
    if (del) { e.stopPropagation(); deleteComment(del.dataset.deleteComment); return; }
    const item = e.target.closest('.comment-item');
    if (item) {
      const id = item.dataset.commentId;
      d.activeCommentId = d.activeCommentId === id ? null : id;
      renderDetail();
    }
  });

  $('#ann-layer').addEventListener('click', (e) => {
    const d = state.detail;
    if (!d) return;
    const rect = e.target.closest('.ann-rect[data-comment-id]');
    if (!rect) return;
    d.activeCommentId = d.activeCommentId === rect.dataset.commentId ? null : rect.dataset.commentId;
    renderDetail();
  });

  $('#chat-sim').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-chat-theme]');
    if (!btn) return;
    state.chatTheme = btn.dataset.chatTheme;
    if (state.detail) renderDetail();
  });

  const imgWrap = $('#img-wrap');
  let dragStart = null;
  const pointOf = (e) => {
    const rect = imgWrap.getBoundingClientRect();
    return {
      x: clamp01((e.clientX - rect.left) / rect.width),
      y: clamp01((e.clientY - rect.top) / rect.height),
    };
  };

  imgWrap.addEventListener('pointerdown', (e) => {
    const d = state.detail;
    if (!d || !d.drawMode || d.composer || e.button !== 0) return;
    e.preventDefault();
    const p = pointOf(e);
    dragStart = p;
    d.pendingRect = { x: p.x, y: p.y, w: 0, h: 0 };
    try { imgWrap.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    renderAnnLayer();
  });

  imgWrap.addEventListener('pointermove', (e) => {
    const d = state.detail;
    if (!d || !dragStart) return;
    const p = pointOf(e);
    d.pendingRect = {
      x: Math.min(dragStart.x, p.x),
      y: Math.min(dragStart.y, p.y),
      w: Math.abs(p.x - dragStart.x),
      h: Math.abs(p.y - dragStart.y),
    };
    renderAnnLayer();
  });

  const finishDrag = () => {
    const d = state.detail;
    if (!d || !dragStart) return;
    dragStart = null;
    const r = d.pendingRect;
    if (!r || r.w < 0.012 || r.h < 0.012) {
      d.pendingRect = null;
      renderAnnLayer();
      return;
    }
    d.drawMode = false;
    d.composer = true;
    renderDetail();
    const input = $('#ann-comment-input');
    input.value = '';
    input.focus();
  };
  imgWrap.addEventListener('pointerup', finishDrag);
  imgWrap.addEventListener('pointercancel', () => {
    dragStart = null;
    if (state.detail) { state.detail.pendingRect = null; renderAnnLayer(); }
  });

  window.addEventListener('resize', () => { if (state.detail) layoutDetailImage(); });
}

/* ---------------------------------------------------------- review modal */

function renderReviewModal() {
  const m = state.reviewModal;
  if (!m) return;
  const set = getSet(m.setId);
  const info = getSetInfo(m.setId);
  if (!set) { closeReviewModal(); return; }
  const pendingCount = (info.pendingReview?.comments || []).length;
  const latest = info.latestReview;
  $('#review-context').innerHTML = `
    <div class="review-context-set"><b>${esc(set.name)}</b><span>${esc(set.ipLabel)} · ${set.items.length} 张</span></div>
    <div class="review-context-meta">
      <span>待提交意见 <b>${pendingCount}</b> 条</span>
      ${latest ? `<span>上次结论：<b>${EVENT_LABEL[latest.event] || latest.event}</b> · ${esc(latest.reviewer?.displayName || latest.reviewer?.username || '')}</span>` : '<span>尚无已提交审阅</span>'}
      <span>本次署名：<b>${esc(state.session.user?.displayName || '')}</b> <code>@${esc(state.session.user?.username || '')}</code></span>
    </div>`;
  $$('#review-events .review-event').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.event === m.event);
  });
}

function openReviewModal(setId) {
  if (!getSet(setId)) return;
  if (!isLoggedIn()) {
    openAuth('login', () => openReviewModal(setId));
    return;
  }
  const launch = () => {
    const info = getSetInfo(setId);
    state.reviewModal = {
      setId,
      event: info.pendingReview?.event || 'COMMENT',
      summary: info.pendingReview?.summary || '',
    };
    $('#review-summary').value = state.reviewModal.summary;
    $('#review-error').hidden = true;
    $('#review-overlay').hidden = false;
    renderReviewModal();
    setTimeout(() => $('#review-summary').focus(), 30);
  };
  if (state.detail) flushCurrentNote().then(launch);
  else launch();
}

function closeReviewModal() {
  $('#review-overlay').hidden = true;
  state.reviewModal = null;
}

async function submitReviewModal() {
  const m = state.reviewModal;
  if (!m) return;
  const errorEl = $('#review-error');
  errorEl.hidden = true;
  const summary = $('#review-summary').value.trim();
  const btn = $('#review-submit');
  btn.disabled = true;
  const setId = m.setId;
  try {
    const res = await api('/api/review/submit', {
      method: 'POST',
      body: JSON.stringify({ setId, event: m.event, summary }),
    });
    applySetState(setId, res.set);
    const eventLabel = EVENT_LABEL[res.review.event] || res.review.event;
    closeReviewModal();
    if (state.detail && state.detail.setId === setId) {
      const pending = pendingNoteFor(setId, state.detail.itemId)?.body || '';
      if (!pending) { state.detail.noteDraft = ''; state.detail.noteDirty = false; }
      renderDetail();
    }
    renderSidebar();
    renderTopStats();
    if (!state.detail) renderContent();
    toast(`审阅已提交并署名：${eventLabel}`);
  } catch (err) {
    if (err.status === 401) {
      closeReviewModal();
      openAuth('login', () => openReviewModal(setId));
      return;
    }
    errorEl.textContent = err.message;
    errorEl.hidden = false;
  } finally {
    btn.disabled = false;
  }
}

async function discardDraft(setId) {
  if (!setId) return;
  if (!isLoggedIn()) {
    requireAuth(() => discardDraft(setId));
    return;
  }
  if (!window.confirm('确定放弃当前未提交的审阅草稿？草稿中的意见和批注都会被删除。')) return;
  try {
    const res = await api('/api/review/discard', {
      method: 'POST',
      body: JSON.stringify({ setId }),
    });
    applySetState(setId, res.set);
    if (state.detail?.setId === setId) {
      state.detail.noteDraft = '';
      state.detail.noteDirty = false;
      renderDetail();
    }
    renderSidebar();
    renderTopStats();
    if (!state.detail) renderContent();
    toast('审阅草稿已放弃');
  } catch (err) {
    if (showAuthError(err, () => discardDraft(setId))) return;
    toast('放弃草稿失败：' + err.message, true);
  }
}

/* ----------------------------------------------------------- submissions */

function openSubmitModal() {
  $('#submit-form').reset();
  $('#submit-ip').value = 'huayuqi';
  $('#submit-kind').value = 'human';
  $('#submit-name').value = state.session.user?.displayName || '';
  $('#submit-error').hidden = true;
  state.submissionFiles = [];
  renderSubmissionFiles();
  $('#submit-overlay').hidden = false;
}

function closeSubmitModal() {
  $('#submit-overlay').hidden = true;
  state.submissionFiles = [];
}

function isImageFile(file) {
  if (file.type && file.type.startsWith('image/')) return true;
  return ALLOWED_IMAGE_EXT.test(file.name || '');
}

function addSubmissionFiles(fileList) {
  const incoming = Array.from(fileList || []);
  let skipped = 0;
  for (const file of incoming) {
    if (!isImageFile(file)) { skipped += 1; continue; }
    if (state.submissionFiles.length >= 80) { skipped += 1; continue; }
    state.submissionFiles.push(file);
  }
  renderSubmissionFiles();
  if (skipped) toast(`已跳过 ${skipped} 个不支持的文件`, true);
}

function renderSubmissionFiles() {
  const list = $('#submit-file-list');
  if (!state.submissionFiles.length) {
    list.innerHTML = '<div class="file-empty">尚未选择图片</div>';
    return;
  }
  const total = state.submissionFiles.reduce((sum, f) => sum + f.size, 0);
  list.innerHTML = `
    <div class="file-list-head"><b>${state.submissionFiles.length} 张图片</b><span>合计 ${formatBytes(total)}</span></div>
    ${state.submissionFiles.map((file, index) => `
      <div class="file-row">
        <span class="file-index">${pad2(index + 1)}</span>
        <span class="file-name">${esc(file.name)}</span>
        <span class="file-size">${formatBytes(file.size)}</span>
        <button type="button" class="file-remove" data-remove-submit-file="${index}" title="移除">✕</button>
      </div>`).join('')}`;
}

function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error(`读取图片失败：${file.name}`));
    reader.readAsDataURL(file);
  });
}

async function submitSubmissionForm(e) {
  e.preventDefault();
  const errorEl = $('#submit-error');
  errorEl.hidden = true;
  const title = $('#submit-title').value.trim();
  const name = $('#submit-name').value.trim();
  if (!title) { errorEl.textContent = '请填写作品标题'; errorEl.hidden = false; return; }
  if (!name) { errorEl.textContent = '请填写提交人或 Agent 名称'; errorEl.hidden = false; return; }
  if (!state.submissionFiles.length) { errorEl.textContent = '请至少选择一张图片'; errorEl.hidden = false; return; }
  const btn = $('#submit-create');
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '正在上传入库…';
  try {
    const files = await Promise.all(state.submissionFiles.map(async (file) => ({
      name: file.name,
      data: await readFileAsDataURL(file),
    })));
    const payload = {
      title,
      ip: $('#submit-ip').value,
      description: $('#submit-desc').value.trim(),
      submitter: {
        name,
        kind: $('#submit-kind').value,
        tool: $('#submit-tool').value.trim(),
      },
      files,
    };
    const res = await api('/api/submissions', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    closeSubmitModal();
    const [library, reviews] = await Promise.all([api('/api/library'), api('/api/state')]);
    state.library = library;
    state.reviews = reviews;
    const newSet = library.sets.find((s) => s.id === res.set?.id || s.submission?.id === res.submission.id);
    state.currentSetId = newSet?.id || null;
    state.filter = 'all';
    renderAuthArea();
    renderTopStats();
    renderSidebar();
    renderContent();
    toast('内容已自动入库待审');
  } catch (err) {
    errorEl.textContent = err.message;
    errorEl.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
}

/* --------------------------------------------------------------- compare */

function suggestedPair() {
  const sets = state.library?.sets || [];
  const byId = new Map(sets.map((s) => [s.id, s]));
  for (const s of sets) {
    if (/-R\d+$/.test(s.id) && byId.has(s.revisionBase)) return { left: s.revisionBase, right: s.id };
  }
  if (sets.length >= 2) return { left: sets[0].id, right: sets[1].id };
  return null;
}

function openCompare(presetLeft, presetRight) {
  const sets = state.library?.sets || [];
  if (!sets.length) { toast('素材库为空', true); return; }
  const options = sets.map((s) => `<option value="${esc(s.id)}">${esc(s.ipLabel)} · ${esc(s.name)}</option>`).join('');
  const leftSel = $('#compare-left');
  const rightSel = $('#compare-right');
  leftSel.innerHTML = options;
  rightSel.innerHTML = options;
  const pair = suggestedPair();
  leftSel.value = presetLeft || pair?.left || sets[0].id;
  rightSel.value = presetRight || pair?.right || (sets[1] || sets[0]).id;
  $('#compare-overlay').hidden = false;
  renderCompare();
}

function compareCell(set, item, other) {
  if (!set || !item) return '<div class="compare-cell empty">这一版没有对应图片</div>';
  const info = getSetInfo(set.id);
  let badge = '<span class="badge">独立素材</span>';
  if (other) {
    const same = item.sha256 === other.sha256;
    badge = same ? '<span class="badge same">与另一版相同</span>' : '<span class="badge changed">已修改</span>';
  }
  const num = item.number !== null ? pad2(item.number) : '';
  return `
    <button class="compare-cell" data-set-id="${esc(set.id)}" data-item-id="${esc(item.id)}">
      <div class="thumb"><img loading="lazy" src="${mediaUrl(item)}" alt=""></div>
      <div class="meta">
        <div class="t">${num ? num + ' · ' : ''}${esc(item.title)}</div>
        <div class="f">${STATE_LABEL[info.reviewState]} · ${esc(item.name)}</div>
        ${badge}
      </div>
    </button>`;
}

function renderCompare() {
  const left = getSet($('#compare-left').value);
  const right = getSet($('#compare-right').value);
  if (!left || !right) return;
  const ids = [];
  for (const item of left.items) ids.push(item.id);
  for (const item of right.items) if (!ids.includes(item.id)) ids.push(item.id);
  const rows = ids.map((id) => {
    const l = left.items.find((i) => i.id === id);
    const r = right.items.find((i) => i.id === id);
    return `<div class="compare-row">${compareCell(left, l, r)}${compareCell(right, r, l)}</div>`;
  }).join('');
  $('#compare-body').innerHTML = `
    <div class="compare-legend"><span>左：${esc(left.ipLabel)} · ${esc(left.name)}（${left.items.length} 张）</span><span>右：${esc(right.ipLabel)} · ${esc(right.name)}（${right.items.length} 张）</span></div>
    ${rows || '<div class="empty-state">两套都没有图片。</div>'}`;
}

function closeCompare() { $('#compare-overlay').hidden = true; }

/* --------------------------------------------------------------- export */

async function openExport() {
  $('#export-overlay').hidden = false;
  $('#export-body').innerHTML = '<p class="export-hint">正在生成审图报告…</p>';
  try {
    const res = await api('/api/export', { method: 'POST', body: '{}' });
    state.lastExport = res;
    renderExport(res);
  } catch (err) {
    $('#export-body').innerHTML = `<p class="export-hint">导出失败：${esc(err.message)}</p>`;
  }
}

function pendingSection(markdown) {
  const start = markdown.indexOf('## 待修改清单');
  if (start === -1) return markdown;
  const rest = markdown.slice(start);
  const next = rest.indexOf('\n## ', 4);
  return next === -1 ? rest : rest.slice(0, next).trim();
}

function renderExport(res) {
  const s = res.summary;
  const files = (res.files || []).map((f) => `<a href="${esc(f.url)}">${esc(f.name)}</a>`).join(' · ');
  $('#export-body').innerHTML = `
    <div class="export-summary">
      <div class="export-stat"><b>${s.sets}</b>套</div>
      <div class="export-stat"><b>${s.items}</b>张</div>
      <div class="export-stat"><b style="color:var(--green)">${s.approvedSets}</b>通过套数</div>
      <div class="export-stat"><b style="color:var(--amber)">${s.changesSets}</b>请求修改</div>
      <div class="export-stat"><b style="color:var(--blue)">${s.commentedSets}</b>仅评论</div>
      <div class="export-stat"><b>${s.unreviewedSets}</b>未审套数</div>
      <div class="export-stat"><b>${s.reviews}</b>次审阅</div>
      <div class="export-stat"><b>${s.comments}</b>条意见</div>
      <div class="export-stat"><b>${s.annotations}</b>条圈选</div>
    </div>
    <div class="export-actions">
      <a class="btn primary" href="/api/report?format=md&download=1">下载 Markdown</a>
      <a class="btn" href="/api/report?format=json&download=1">下载 JSON</a>
      <button class="btn ghost" id="copy-pending">复制待修改清单</button>
    </div>
    <p class="export-hint">已保存到本地 <code>.local/reports/</code>（不进入 Git）：${files}</p>
    <p class="export-hint">JSON schema 2 包含每套的审阅状态、审阅人签名、Review 时间线，以及每张图片的意见与 0–1 归一化批注坐标。</p>
    <pre class="export-preview">${esc(res.markdown)}</pre>`;
  const copyBtn = $('#copy-pending');
  if (copyBtn) copyBtn.addEventListener('click', async () => {
    const text = pendingSection(res.markdown);
    try {
      await navigator.clipboard.writeText(text);
      toast('待修改清单已复制');
    } catch (_) {
      toast('复制失败，请手动选择文本', true);
    }
  });
}

function closeExport() { $('#export-overlay').hidden = true; }

/* ------------------------------------------------------------------ init */

function openTimelineComment(setId, itemId, commentId) {
  openDetail(setId, itemId, null, commentId);
}

function bindStaticEvents() {
  $('#set-list').addEventListener('click', (e) => {
    const btn = e.target.closest('.set-item');
    if (btn) selectSet(btn.dataset.setId);
  });

  $('#content').addEventListener('click', (e) => {
    const chip = e.target.closest('.filter-chip');
    if (chip) { state.filter = chip.dataset.filter; renderContent(); return; }
    const card = e.target.closest('.card');
    if (card) { openDetail(card.dataset.setId, card.dataset.itemId); return; }
    const homeCard = e.target.closest('.home-card');
    if (homeCard) { selectSet(homeCard.dataset.setId); return; }
    const timelineComment = e.target.closest('.timeline-comment');
    if (timelineComment && state.currentSetId) {
      openTimelineComment(state.currentSetId, timelineComment.dataset.openItem, timelineComment.dataset.commentId);
      return;
    }
    const action = e.target.closest('[data-action]');
    if (!action) return;
    const type = action.dataset.action;
    if (type === 'compare-set' && state.currentSetId) {
      const set = getSet(state.currentSetId);
      const isRevision = set?.revisionBase && set.revisionBase !== set.id;
      openCompare(isRevision ? set.revisionBase : undefined, isRevision ? set.id : undefined);
    } else if (type === 'submit-review' && state.currentSetId) {
      openReviewModal(state.currentSetId);
    } else if (type === 'discard-review' && state.currentSetId) {
      discardDraft(state.currentSetId);
    } else if (type === 'login') {
      openAuth('login', null);
    }
  });

  $('#btn-rescan').addEventListener('click', async () => {
    try {
      const [library, reviews] = await Promise.all([api('/api/library'), api('/api/state')]);
      state.library = library;
      state.reviews = reviews;
      if (state.currentSetId && !getSet(state.currentSetId)) state.currentSetId = null;
      renderTopStats();
      renderSidebar();
      renderContent();
      toast(state.library?.exportsAvailable === false ? '素材目录尚未出现，保持等待模式' : '素材库已重新扫描');
    } catch (err) {
      toast('扫描失败：' + err.message, true);
    }
  });

  $('#btn-submit').addEventListener('click', openSubmitModal);
  $('#btn-compare').addEventListener('click', () => openCompare());
  $('#btn-export').addEventListener('click', openExport);

  $('#auth-area').addEventListener('click', (e) => {
    if (e.target.closest('#btn-login')) openAuth(null, null);
    else if (e.target.closest('#btn-logout')) handleLogout();
  });

  $('#auth-close').addEventListener('click', closeAuth);
  $('#auth-cancel').addEventListener('click', closeAuth);
  $('#auth-overlay').addEventListener('click', (e) => { if (e.target.id === 'auth-overlay') closeAuth(); });
  $$('#auth-overlay [data-auth-tab]').forEach((btn) => {
    btn.addEventListener('click', () => setAuthMode(btn.dataset.authTab));
  });
  $('#auth-form').addEventListener('submit', handleAuthSubmit);

  $('#submit-close').addEventListener('click', closeSubmitModal);
  $('#submit-cancel').addEventListener('click', closeSubmitModal);
  $('#submit-overlay').addEventListener('click', (e) => { if (e.target.id === 'submit-overlay') closeSubmitModal(); });
  $('#submit-pick').addEventListener('click', () => $('#submit-files').click());
  $('#submit-files').addEventListener('change', (e) => {
    addSubmissionFiles(e.target.files);
    e.target.value = '';
  });
  const dropzone = $('#submit-dropzone');
  dropzone.addEventListener('dragover', (e) => { e.preventDefault(); dropzone.classList.add('dragover'); });
  dropzone.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
  dropzone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.classList.remove('dragover');
    addSubmissionFiles(e.dataTransfer.files);
  });
  $('#submit-file-list').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-remove-submit-file]');
    if (!btn) return;
    state.submissionFiles.splice(Number(btn.dataset.removeSubmitFile), 1);
    renderSubmissionFiles();
  });
  $('#submit-form').addEventListener('submit', submitSubmissionForm);

  $('#review-close').addEventListener('click', closeReviewModal);
  $('#review-cancel').addEventListener('click', closeReviewModal);
  $('#review-overlay').addEventListener('click', (e) => { if (e.target.id === 'review-overlay') closeReviewModal(); });
  $('#review-events').addEventListener('click', (e) => {
    const btn = e.target.closest('.review-event');
    if (!btn || !state.reviewModal) return;
    state.reviewModal.event = btn.dataset.event;
    renderReviewModal();
  });
  $('#review-submit').addEventListener('click', submitReviewModal);

  $('#compare-close').addEventListener('click', closeCompare);
  $('#compare-overlay').addEventListener('click', (e) => { if (e.target.id === 'compare-overlay') closeCompare(); });
  $('#compare-left').addEventListener('change', renderCompare);
  $('#compare-right').addEventListener('change', renderCompare);
  $('#compare-body').addEventListener('click', (e) => {
    const cell = e.target.closest('.compare-cell[data-set-id]');
    if (!cell) return;
    const setId = cell.dataset.setId;
    const itemId = cell.dataset.itemId;
    closeCompare();
    openDetail(setId, itemId);
  });
  $('#export-close').addEventListener('click', closeExport);
  $('#export-overlay').addEventListener('click', (e) => { if (e.target.id === 'export-overlay') closeExport(); });
}

function bindKeyboardEvents() {
  document.addEventListener('keydown', (e) => {
    const authOpen = !$('#auth-overlay').hidden;
    const submitOpen = !$('#submit-overlay').hidden;
    const reviewOpen = !$('#review-overlay').hidden;
    const exportOpen = !$('#export-overlay').hidden;
    const compareOpen = !$('#compare-overlay').hidden;
    const detailOpen = !$('#detail-overlay').hidden;
    const tag = (e.target.tagName || '').toLowerCase();
    const typing = tag === 'textarea' || tag === 'input' || tag === 'select';

    if (e.key === 'Escape') {
      if (authOpen) { closeAuth(); return; }
      if (submitOpen) { closeSubmitModal(); return; }
      if (reviewOpen) { closeReviewModal(); return; }
      if (exportOpen) { closeExport(); return; }
      if (compareOpen) { closeCompare(); return; }
      if (detailOpen && state.detail?.composer) { cancelComposer(); return; }
      if (detailOpen && state.detail?.drawMode) {
        state.detail.drawMode = false;
        state.detail.pendingRect = null;
        renderDetail();
        return;
      }
      if (detailOpen) { closeDetail(); return; }
      return;
    }
    if (!detailOpen || !state.detail || typing) return;
    if (authOpen || submitOpen || reviewOpen || compareOpen || exportOpen) return;
    const key = e.key.toLowerCase();
    if (key === 'arrowleft') { e.preventDefault(); detailNav(-1); }
    else if (key === 'arrowright') { e.preventDefault(); detailNav(1); }
    else if (key === 'c') { e.preventDefault(); beginDraw(); }
    else if (key === 'n') { e.preventDefault(); focusDetailNote(); }
  });
}

async function boot() {
  bindDetailEvents();
  bindStaticEvents();
  bindKeyboardEvents();
  try {
    await loadInitialData();
  } catch (err) {
    $('#content').innerHTML = `<div class="empty-state">加载素材库失败：${esc(err.message)}</div>`;
    return;
  }
  renderAuthArea();
  renderTopStats();
  renderSidebar();
  renderHome();
  if (!state.session.authenticated) openAuth(null, null);
}

document.addEventListener('DOMContentLoaded', boot);

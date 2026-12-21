'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const STATUS_LABEL = { unreviewed: '未审', approved: '通过', changes: '需改', rejected: '淘汰' };
const STATUS_ICON = { unreviewed: '○', approved: '✓', changes: '✎', rejected: '✕' };

const state = {
  library: null,
  review: { items: {} },
  currentSetId: null,
  filter: 'all',
  visibleIds: [],
  chatTheme: 'light',
  detail: null,
  lastExport: null,
};

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function keyOf(setId, itemId) { return `${setId}::${itemId}`; }

function itemState(key) {
  const found = state.review.items[key];
  if (found) return found;
  return { status: 'unreviewed', note: '', annotations: [], history: [], updatedAt: null };
}

function mergeServerItem(key, serverItem, fields) {
  if (!serverItem) return;
  const next = { ...itemState(key) };
  for (const field of fields) {
    if (serverItem[field] !== undefined) next[field] = serverItem[field];
  }
  next.updatedAt = serverItem.updatedAt || next.updatedAt;
  state.review.items[key] = next;
}

function getSet(setId) { return state.library?.sets.find((s) => s.id === setId) || null; }
function currentSet() { return state.currentSetId ? getSet(state.currentSetId) : null; }

function fileUrl(relativePath) {
  return '/files/' + relativePath.split('/').map(encodeURIComponent).join('/');
}

function pad2(n) { return String(n).padStart(2, '0'); }

function prettyTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try { const data = await res.json(); if (data?.error) message = data.error; } catch (_) { /* ignore */ }
    throw new Error(message);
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
  toastTimer = setTimeout(() => { el.hidden = true; }, 2400);
}

/* ---------------------------------------------------------------- stats */

function statusCounts(set) {
  const counts = { unreviewed: 0, approved: 0, changes: 0, rejected: 0, annotations: 0 };
  for (const item of set.items) {
    const st = itemState(keyOf(set.id, item.id));
    counts[st.status] = (counts[st.status] || 0) + 1;
    counts.annotations += (st.annotations || []).length;
  }
  return counts;
}

function totalsOfLibrary() {
  const totals = { sets: 0, items: 0, approved: 0, changes: 0, rejected: 0, unreviewed: 0, annotations: 0, reviewed: 0 };
  if (!state.library) return totals;
  totals.sets = state.library.sets.length;
  for (const set of state.library.sets) {
    const counts = statusCounts(set);
    totals.items += set.items.length;
    totals.approved += counts.approved;
    totals.changes += counts.changes;
    totals.rejected += counts.rejected;
    totals.unreviewed += counts.unreviewed;
    totals.annotations += counts.annotations;
  }
  totals.reviewed = totals.approved + totals.changes + totals.rejected;
  return totals;
}

/* ------------------------------------------------------------- top/side */

function renderTopStats() {
  const t = totalsOfLibrary();
  $('#top-stats').innerHTML = `
    <span class="pill"><b>${t.sets}</b> 套 · <b>${t.items}</b> 张</span>
    <span class="pill"><i class="dot green"></i>通过 <b>${t.approved}</b></span>
    <span class="pill"><i class="dot amber"></i>需改 <b>${t.changes}</b></span>
    <span class="pill"><i class="dot red"></i>淘汰 <b>${t.rejected}</b></span>
    <span class="pill"><i class="dot gray"></i>未审 <b>${t.unreviewed}</b></span>`;
}

function renderSidebar() {
  const groups = new Map();
  for (const set of state.library.sets) {
    if (!groups.has(set.ipLabel)) groups.set(set.ipLabel, []);
    groups.get(set.ipLabel).push(set);
  }
  let html = '';
  for (const [label, sets] of groups) {
    html += `<div class="ip-group"><div class="ip-head"><span class="ip-name">${esc(label)}</span><span class="ip-count">${sets.length} 套</span></div>`;
    for (const set of sets) {
      const counts = statusCounts(set);
      const done = counts.approved + counts.changes + counts.rejected;
      const pct = set.items.length ? Math.round((done / set.items.length) * 100) : 0;
      html += `
        <button class="set-item ${state.currentSetId === set.id ? 'active' : ''}" data-set-id="${esc(set.id)}" title="${esc(set.name)}">
          <div class="set-item-top">
            <span class="set-item-name">${esc(set.name)}</span>
            <span class="set-item-pct">${done}/${set.items.length}</span>
          </div>
          <div class="set-item-bar"><i style="width:${pct}%"></i></div>
          <div class="set-item-meta">
            <span>${set.items.length} 张</span>
            ${counts.changes ? `<span class="amber">需改 ${counts.changes}</span>` : ''}
            ${counts.approved ? `<span class="green">通过 ${counts.approved}</span>` : ''}
            ${counts.annotations ? `<span>批注 ${counts.annotations}</span>` : ''}
          </div>
        </button>`;
    }
    html += '</div>';
  }
  $('#set-list').innerHTML = html || '<div class="ann-empty" style="padding:16px">还没有识别到素材套。</div>';
  $('#side-foot').innerHTML = '素材来源：<code>berry-ai-visual-studio/03-assets/exports</code><br>审核状态保存在本地 <code>.local/</code>，不进入 Git。';
}

/* --------------------------------------------------------------- content */

function renderContent() {
  const set = currentSet();
  if (!set) { renderHome(); return; }
  renderSetView(set);
}

function renderHome() {
  const sets = state.library.sets;
  const t = totalsOfLibrary();
  const cards = sets.map((set) => {
    const counts = statusCounts(set);
    const done = counts.approved + counts.changes + counts.rejected;
    const pct = set.items.length ? Math.round((done / set.items.length) * 100) : 0;
    const cover = set.preview || set.items[0]?.path;
    return `
      <button class="home-card" data-set-id="${esc(set.id)}">
        <div class="home-card-cover">${cover ? `<img loading="lazy" src="${fileUrl(cover)}" alt="">` : ''}</div>
        <div class="home-card-body">
          <div class="home-card-ip">${esc(set.ipLabel)}</div>
          <div class="home-card-name">${esc(set.name)}</div>
          <div class="home-card-meta"><span>${set.items.length} 张表情</span><span>已审 ${done}/${set.items.length}</span></div>
          <div class="home-card-bar"><i style="width:${pct}%"></i></div>
        </div>
      </button>`;
  }).join('');

  $('#content').innerHTML = `
    <div class="hero">
      <div>
        <h2>今天审哪一套？</h2>
        <p>本地读取 berry-ai-visual-studio 导出的花雨琦 / 花有财素材。逐张标记「通过 / 需修改 / 淘汰」，圈选局部写批注，一键导出 Codex 可执行的审图记录。</p>
      </div>
      <div class="hero-stats">
        <div class="hero-stat"><strong>${t.sets}</strong><span>素材套</span></div>
        <div class="hero-stat"><strong>${t.items}</strong><span>图片</span></div>
        <div class="hero-stat"><strong>${t.reviewed}</strong><span>已审</span></div>
        <div class="hero-stat"><strong style="color:var(--amber)">${t.changes}</strong><span>需修改</span></div>
      </div>
    </div>
    <div class="home-grid">${cards}</div>
    <div class="shortcut-card">
      <span><b>打开图片后的快捷键</b></span>
      <span><kbd>A</kbd> 通过</span><span><kbd>R</kbd> 需修改</span><span><kbd>X</kbd> 淘汰</span><span><kbd>U</kbd> 未审</span>
      <span><kbd>C</kbd> 圈选批注</span><span><kbd>N</kbd> 修改意见</span><span><kbd>←</kbd><kbd>→</kbd> 切换</span><span><kbd>Esc</kbd> 关闭</span>
    </div>`;
}

function filterItems(set, filter) {
  if (filter === 'all') return set.items;
  if (filter === 'annotated') return set.items.filter((item) => (itemState(keyOf(set.id, item.id)).annotations || []).length > 0);
  return set.items.filter((item) => itemState(keyOf(set.id, item.id)).status === filter);
}

function cardHtml(set, item) {
  const st = itemState(keyOf(set.id, item.id));
  const num = item.number !== null ? pad2(item.number) : '';
  return `
    <button class="card" data-set-id="${esc(set.id)}" data-item-id="${esc(item.id)}" data-status="${st.status}">
      <div class="card-thumb">
        <img loading="lazy" src="${fileUrl(item.path)}" alt="${esc(item.title)}">
        ${num ? `<span class="card-num">${num}</span>` : ''}
        <span class="card-status-dot">${STATUS_ICON[st.status]}</span>
        ${(st.annotations || []).length ? `<span class="card-ann-badge">${st.annotations.length} 条批注</span>` : ''}
      </div>
      <div class="card-body">
        <div class="card-title">${esc(item.title)}</div>
        <div class="card-meta"><span class="st-${st.status}">${STATUS_LABEL[st.status]}</span><span>${item.bytes ? Math.round(item.bytes / 1024) + ' KB' : ''}</span></div>
      </div>
    </button>`;
}

function renderSetView(set) {
  const counts = statusCounts(set);
  const done = counts.approved + counts.changes + counts.rejected;
  const annotated = set.items.filter((item) => (itemState(keyOf(set.id, item.id)).annotations || []).length > 0).length;
  const items = filterItems(set, state.filter);
  state.visibleIds = items.map((i) => i.id);

  const filters = [
    ['all', '全部', set.items.length],
    ['unreviewed', '未审', counts.unreviewed],
    ['changes', '需改', counts.changes],
    ['approved', '通过', counts.approved],
    ['rejected', '淘汰', counts.rejected],
    ['annotated', '有批注', annotated],
  ];

  $('#content').innerHTML = `
    <div class="set-head">
      <div>
        <div class="set-kicker">${esc(set.ipLabel)} · ${set.revisionBase !== set.id ? '修订版' : '素材套'}</div>
        <h2>${esc(set.name)}</h2>
        <div class="set-sub">
          <span>${set.items.length} 张表情</span>
          <span>已审 ${done}/${set.items.length}</span>
          ${counts.changes ? `<span style="color:var(--amber)">需改 ${counts.changes}</span>` : ''}
          ${counts.approved ? `<span style="color:var(--green)">通过 ${counts.approved}</span>` : ''}
        </div>
      </div>
      <div class="set-head-actions">
        ${set.preview ? `<a class="btn ghost" target="_blank" rel="noopener" href="${fileUrl(set.preview)}">整图预览</a>` : ''}
        <button class="btn ghost" data-action="compare-set">⇄ 对比版本</button>
      </div>
    </div>
    <div class="filters">
      ${filters.map(([key, label, n]) => `<button class="filter-chip ${state.filter === key ? 'active' : ''}" data-filter="${key}">${label} <span class="n">${n}</span></button>`).join('')}
    </div>
    ${items.length ? `<div class="grid">${items.map((item) => cardHtml(set, item)).join('')}</div>` : `<div class="empty-state">这个筛选下没有图片。</div>`}
    ${set.caption ? `<details class="caption-box"><summary>专辑文案</summary><pre>${esc(set.caption)}</pre></details>` : ''}`;
}

function selectSet(setId) {
  if (!getSet(setId)) return;
  state.currentSetId = setId;
  state.filter = 'all';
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

function openDetail(setId, itemId, list) {
  const set = getSet(setId);
  if (!set) return;
  const item = set.items.find((i) => i.id === itemId);
  if (!item) return;
  flushCurrentNote();

  state.detail = {
    key: keyOf(setId, itemId),
    setId,
    itemId,
    list: list || detailListFor(setId),
    zoom: false,
    drawMode: false,
    pendingRect: null,
    composer: false,
    activeAnnId: null,
    noteDraft: itemState(keyOf(setId, itemId)).note || '',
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

function savedLabel(key) {
  const st = itemState(key);
  return st.updatedAt ? `已保存 · ${prettyTime(st.updatedAt)}` : '';
}

function renderDetail(initial = false) {
  const d = state.detail;
  if (!d) return;
  const set = getSet(d.setId);
  const item = set?.items.find((i) => i.id === d.itemId);
  if (!item) return;
  const st = itemState(d.key);
  const listIdx = currentDetailIndex();

  $('#insp-kicker').textContent = `${set.ipLabel} · ${set.name}${listIdx >= 0 ? ` · ${listIdx + 1}/${d.list.length}` : ''}`;
  $('#insp-title').textContent = `${item.number !== null ? pad2(item.number) + ' · ' : ''}${item.title}`;
  $('#insp-file').textContent = item.path;

  const img = $('#detail-img');
  const url = fileUrl(item.path);
  if (img.dataset.src !== url) {
    img.dataset.src = url;
    img.src = url;
    img.onload = () => layoutDetailImage();
  }
  $('#stage-caption').textContent = `${item.name} · ${STATUS_LABEL[st.status] || ''}`;

  $$('#status-group .status-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.status === st.status);
  });

  const noteEl = $('#detail-note');
  if (initial || document.activeElement !== noteEl) noteEl.value = d.noteDraft;
  $('#note-status').textContent = d.noteDraft !== (st.note || '') ? '输入中…' : savedLabel(d.key);

  const anns = st.annotations || [];
  $('#ann-list').innerHTML = anns.length
    ? anns.map((a, i) => `
        <li class="ann-item ${d.activeAnnId === a.id ? 'active' : ''}" data-ann-id="${a.id}">
          <span class="idx">${i + 1}</span>
          <div class="txt">${esc(a.comment)}<span class="region">区域 x=${Math.round(a.x * 100)}% y=${Math.round(a.y * 100)}% · ${Math.round(a.w * 100)}×${Math.round(a.h * 100)}%</span></div>
          <button class="del" data-del-ann="${a.id}" title="删除批注">✕</button>
        </li>`).join('')
    : '<li class="ann-empty">还没有批注。点击「圈选批注」或按 C，在图上拖出要修改的区域。</li>';

  const composer = $('#ann-composer');
  composer.hidden = !d.composer;
  if (!d.composer) $('#ann-comment-input').value = '';
  $('#draw-hint').hidden = !d.drawMode;
  $('#img-wrap').classList.toggle('drawing', !!d.drawMode);
  $('#btn-annotate').classList.toggle('active', !!(d.drawMode || d.composer));

  $('#chat-name').textContent = set.ipLabel;
  $('#chat-avatar').textContent = set.ipLabel[0] || '花';
  $('#chat-sticker').src = url;
  $('#chat-sim').dataset.theme = state.chatTheme;
  $$('#chat-sim .chat-toggle button').forEach((b) => b.classList.toggle('active', b.dataset.chatTheme === state.chatTheme));

  const related = [];
  if (set.preview) related.push({ label: '套图预览', path: set.preview });
  for (const rel of set.related || []) related.push(rel);
  const seen = new Set();
  const unique = related.filter((r) => { if (seen.has(r.path)) return false; seen.add(r.path); return true; });
  $('#related-links').innerHTML = unique.length
    ? unique.map((r) => `<a href="${fileUrl(r.path)}" target="_blank" rel="noopener">${esc(r.label)}<span>${esc(r.path.split('/').slice(-2).join('/'))}</span></a>`).join('')
    : '<div class="related-empty">该套没有额外关联图片。</div>';

  renderAnnLayer();
  $('#btn-zoom').textContent = d.zoom ? '适应窗口' : '1:1 原始尺寸';
}

function renderAnnLayer() {
  const d = state.detail;
  if (!d) return;
  const st = itemState(d.key);
  let html = (st.annotations || []).map((a, i) => `
    <div class="ann-rect ${d.activeAnnId === a.id ? 'active' : ''}" data-ann-id="${a.id}"
         style="left:${a.x * 100}%;top:${a.y * 100}%;width:${a.w * 100}%;height:${a.h * 100}%">
      <span class="tag">${i + 1}</span>
    </div>`).join('');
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

function flushCurrentNote() {
  const d = state.detail;
  if (!d) return;
  clearTimeout(noteTimer);
  noteTimer = null;
  const key = d.key;
  const note = d.noteDraft;
  if (itemState(key).note === note) {
    if (state.detail?.key === key) {
      const label = $('#note-status');
      if (label) label.textContent = savedLabel(key);
    }
    return;
  }
  const previous = itemState(key);
  state.review.items[key] = { ...previous, note };
  api('/api/item', { method: 'POST', body: JSON.stringify({ key, note }) })
    .then((res) => {
      mergeServerItem(key, res.item, ['note']);
      if (state.detail?.key === key && state.detail.noteDraft === (res.item.note || '')) {
        const label = $('#note-status');
        if (label) label.textContent = savedLabel(key);
      }
      renderSidebar();
      renderTopStats();
    })
    .catch((err) => {
      if (state.detail?.key === key) {
        const label = $('#note-status');
        if (label) label.textContent = '保存失败';
      }
      toast('意见保存失败：' + err.message, true);
    });
}

function onNoteInput() {
  const d = state.detail;
  if (!d) return;
  d.noteDraft = $('#detail-note').value;
  $('#note-status').textContent = '输入中…';
  clearTimeout(noteTimer);
  noteTimer = setTimeout(flushCurrentNote, 450);
}

async function setStatus(status) {
  const d = state.detail;
  if (!d) return;
  const key = d.key;
  const previous = itemState(key);
  if (previous.status === status) return;
  state.review.items[key] = { ...previous, status };
  renderDetail();
  renderSidebar();
  renderTopStats();
  try {
    const res = await api('/api/item', { method: 'POST', body: JSON.stringify({ key, status }) });
    mergeServerItem(key, res.item, ['status', 'history']);
    renderDetail();
    renderSidebar();
    renderTopStats();
  } catch (err) {
    state.review.items[key] = previous;
    renderDetail();
    renderSidebar();
    renderTopStats();
    toast('标记保存失败：' + err.message, true);
  }
}

function beginDraw() {
  const d = state.detail;
  if (!d) return;
  d.composer = false;
  d.pendingRect = null;
  d.drawMode = true;
  renderDetail();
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
  const comment = $('#ann-comment-input').value.trim();
  if (!comment) { $('#ann-comment-input').focus(); return; }
  const r = d.pendingRect;
  try {
    const res = await api('/api/item/annotation', {
      method: 'POST',
      body: JSON.stringify({ key: d.key, annotation: { x: r.x, y: r.y, w: r.w, h: r.h, comment, shape: 'rect' } }),
    });
    mergeServerItem(d.key, res.item, ['annotations']);
    d.pendingRect = null;
    d.composer = false;
    d.drawMode = false;
    renderDetail();
    renderSidebar();
    renderTopStats();
    toast('批注已保存');
  } catch (err) {
    toast('批注保存失败：' + err.message, true);
  }
}

async function deleteAnnotation(annotationId) {
  const d = state.detail;
  if (!d) return;
  try {
    const res = await api('/api/item/annotation/delete', {
      method: 'POST',
      body: JSON.stringify({ key: d.key, annotationId }),
    });
    mergeServerItem(d.key, res.item, ['annotations']);
    if (d.activeAnnId === annotationId) d.activeAnnId = null;
    renderDetail();
    renderSidebar();
    renderTopStats();
    toast('批注已删除');
  } catch (err) {
    toast('批注删除失败：' + err.message, true);
  }
}

function clamp01(v) { return Math.max(0, Math.min(1, v)); }

function bindDetailEvents() {
  $('#detail-close').addEventListener('click', closeDetail);
  $('#detail-overlay').addEventListener('click', (e) => { if (e.target.id === 'detail-overlay') closeDetail(); });
  $('#detail-prev').addEventListener('click', () => detailNav(-1));
  $('#detail-next').addEventListener('click', () => detailNav(1));
  $('#btn-annotate').addEventListener('click', beginDraw);
  $('#btn-zoom').addEventListener('click', () => {
    if (!state.detail) return;
    state.detail.zoom = !state.detail.zoom;
    layoutDetailImage();
    renderDetail();
  });

  $$('#status-group .status-btn').forEach((btn) => {
    btn.addEventListener('click', () => setStatus(btn.dataset.status));
  });

  $('#detail-note').addEventListener('input', onNoteInput);
  $('#detail-note').addEventListener('blur', flushCurrentNote);

  $('#ann-save-btn').addEventListener('click', saveAnnotation);
  $('#ann-cancel-btn').addEventListener('click', cancelComposer);
  $('#ann-comment-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); saveAnnotation(); }
  });

  $('#ann-list').addEventListener('click', (e) => {
    const d = state.detail;
    if (!d) return;
    const del = e.target.closest('[data-del-ann]');
    if (del) { e.stopPropagation(); deleteAnnotation(del.dataset.delAnn); return; }
    const li = e.target.closest('.ann-item');
    if (li) {
      d.activeAnnId = d.activeAnnId === li.dataset.annId ? null : li.dataset.annId;
      renderDetail();
    }
  });

  $('#ann-layer').addEventListener('click', (e) => {
    const d = state.detail;
    if (!d) return;
    const rect = e.target.closest('.ann-rect[data-ann-id]');
    if (!rect) return;
    d.activeAnnId = d.activeAnnId === rect.dataset.annId ? null : rect.dataset.annId;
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
  imgWrap.addEventListener('pointercancel', () => { dragStart = null; if (state.detail) { state.detail.pendingRect = null; renderAnnLayer(); } });

  window.addEventListener('resize', () => { if (state.detail) layoutDetailImage(); });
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
  const sets = state.library.sets;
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
  const st = itemState(keyOf(set.id, item.id));
  let badge = '<span class="badge">独立素材</span>';
  if (other) {
    const same = item.sha256 === other.sha256;
    badge = same ? '<span class="badge same">与另一版相同</span>' : '<span class="badge changed">已修改</span>';
  }
  const num = item.number !== null ? pad2(item.number) : '';
  return `
    <button class="compare-cell" data-set-id="${esc(set.id)}" data-item-id="${esc(item.id)}">
      <div class="thumb"><img loading="lazy" src="${fileUrl(item.path)}" alt=""></div>
      <div class="meta">
        <div class="t">${num ? num + ' · ' : ''}${esc(item.title)}</div>
        <div class="f">${esc(STATUS_LABEL[st.status])} · ${esc(item.name)}</div>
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

function closeCompare() {
  $('#compare-overlay').hidden = true;
}

/* ---------------------------------------------------------------- export */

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
      <div class="export-stat"><b style="color:var(--green)">${s.approved}</b>通过</div>
      <div class="export-stat"><b style="color:var(--amber)">${s.changes}</b>需修改</div>
      <div class="export-stat"><b style="color:var(--red)">${s.rejected}</b>淘汰</div>
      <div class="export-stat"><b>${s.unreviewed}</b>未审</div>
      <div class="export-stat"><b>${s.annotations}</b>条批注</div>
    </div>
    <div class="export-actions">
      <a class="btn primary" href="/api/report?format=md&download=1">下载 Markdown</a>
      <a class="btn" href="/api/report?format=json&download=1">下载 JSON</a>
      <button class="btn ghost" id="copy-pending">复制待修改清单</button>
    </div>
    <p class="export-hint">已保存到本地 <code>.local/reports/</code>（不进入 Git）：${files}</p>
    <p class="export-hint">把 Markdown 或 JSON 直接发给 Codex，即可按批注坐标与修改意见批量改图。批注坐标为相对图片宽高的 0–1 归一化区域。</p>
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
    const action = e.target.closest('[data-action]');
    if (action?.dataset.action === 'compare-set' && state.currentSetId) {
      const set = getSet(state.currentSetId);
      const isRevision = set?.revisionBase && set.revisionBase !== set.id;
      openCompare(isRevision ? set.revisionBase : undefined, isRevision ? set.id : undefined);
    }
  });

  $('#btn-rescan').addEventListener('click', async () => {
    try {
      const lib = await api('/api/library');
      state.library = lib;
      if (state.currentSetId && !getSet(state.currentSetId)) state.currentSetId = null;
      renderTopStats();
      renderSidebar();
      renderContent();
      toast('素材库已重新扫描');
    } catch (err) {
      toast('扫描失败：' + err.message, true);
    }
  });

  $('#btn-compare').addEventListener('click', () => openCompare());
  $('#btn-export').addEventListener('click', openExport);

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

  document.addEventListener('keydown', (e) => {
    const detailOpen = !$('#detail-overlay').hidden;
    const compareOpen = !$('#compare-overlay').hidden;
    const exportOpen = !$('#export-overlay').hidden;
    const tag = (e.target.tagName || '').toLowerCase();
    const typing = tag === 'textarea' || tag === 'input' || tag === 'select';

    if (e.key === 'Escape') {
      if (state.detail?.composer) { cancelComposer(); return; }
      if (state.detail?.drawMode) { state.detail.drawMode = false; state.detail.pendingRect = null; renderDetail(); return; }
      if (exportOpen) { closeExport(); return; }
      if (compareOpen) { closeCompare(); return; }
      if (detailOpen) { closeDetail(); return; }
      return;
    }
    if (!detailOpen || !state.detail || typing) return;
    if (compareOpen || exportOpen) return;

    const key = e.key.toLowerCase();
    if (key === 'arrowleft') { e.preventDefault(); detailNav(-1); }
    else if (key === 'arrowright') { e.preventDefault(); detailNav(1); }
    else if (key === 'a') setStatus('approved');
    else if (key === 'r') setStatus('changes');
    else if (key === 'x') setStatus('rejected');
    else if (key === 'u') setStatus('unreviewed');
    else if (key === 'c') { e.preventDefault(); beginDraw(); }
    else if (key === 'n') { e.preventDefault(); $('#detail-note').focus(); }
  });
}

async function boot() {
  bindDetailEvents();
  bindStaticEvents();
  try {
    const [library, review] = await Promise.all([api('/api/library'), api('/api/state')]);
    state.library = library;
    state.review = review;
  } catch (err) {
    $('#content').innerHTML = `<div class="empty-state">加载素材库失败：${esc(err.message)}</div>`;
    return;
  }
  renderTopStats();
  renderSidebar();
  renderHome();
}

document.addEventListener('DOMContentLoaded', boot);

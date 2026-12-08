/* 展板翻面钻孔 · 垫条摆放工作台 —— 原生 JS，无构建步骤 */
'use strict';

const DEMO_PAYLOAD = {
  name: '演示展板 · 双面垫条摆放（板宽1000 / 垫条60）',
  width_mm: 1000, height_mm: 600, batten_width_mm: 60,
  hardware: [
    { face: 'front', lo_mm: 120, hi_mm: 200 },
    { face: 'front', lo_mm: 820, hi_mm: 900 },
    { face: 'back', lo_mm: 60, hi_mm: 140 },
    { face: 'back', lo_mm: 700, hi_mm: 1000 },
  ],
  holes: [
    { face: 'front', seq: 1, x_mm: 100, y_mm: 150, diameter_mm: 10 },
    { face: 'front', seq: 2, x_mm: 300, y_mm: 150, diameter_mm: 10 },
    { face: 'front', seq: 3, x_mm: 500, y_mm: 150, diameter_mm: 10 },
    { face: 'front', seq: 4, x_mm: 635, y_mm: 150, diameter_mm: 10 },
    { face: 'back', seq: 1, x_mm: 150, y_mm: 350, diameter_mm: 10 },
    { face: 'back', seq: 2, x_mm: 350, y_mm: 350, diameter_mm: 10 },
    { face: 'back', seq: 3, x_mm: 600, y_mm: 350, diameter_mm: 10 },
    { face: 'back', seq: 4, x_mm: 895, y_mm: 350, diameter_mm: 10 },
  ],
};

const FACE_CN = { front: '正面', back: '背面' };
const STATUS_CN = { active: '当前生效', retired: '已停用', infeasible: '无可行摆法' };
const SOURCE_CN = {
  create: '首次计算', demo: '演示案例', drilled: '实钻后刷新',
  generate: '重新计算', manual_regenerate: '手动重算',
  update: '参数变更', hardware_change: '五金变更', hole_change: '孔位变更',
};
const RETIRE_REASON_CN = {
  'replan:drilled': '实钻登记后旧表自动停用',
  'replan:manual_regenerate': '手动重新计算',
  'replan:update': '工作台参数已修改',
  'replan:hardware_change': '五金范围已变更',
  'replan:hole_change': '孔位已变更',
  'replan:create': '首次生成',
  'replan:demo': '演示案例',
};

const state = { detail: null, plan: null };
const $ = (id) => document.getElementById(id);

function esc(v) {
  return String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}
function fmt(n, digits = 1) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  return String(Number(Number(n).toFixed(digits)));
}
function faceCn(f) { return FACE_CN[f] || f; }
function holesText(nos) { return nos && nos.length ? nos.map((n) => `#${n}`).join('、') : '（无）'; }

async function api(path, options = {}) {
  const opts = { method: options.method || 'GET', headers: {} };
  if (options.body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(options.body);
  }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* 非 JSON */ }
  if (!res.ok) {
    const err = new Error((data && data.error) || `请求失败（HTTP ${res.status}）`);
    err.status = res.status; err.data = data;
    throw err;
  }
  return data;
}

let toastTimer = null;
function toast(msg, kind = '') {
  const el = $('toast');
  el.textContent = msg;
  el.className = 'toast' + (kind ? ` toast-${kind}` : '');
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3800);
}

/* ================================================================ 录入表单 */
let rowUid = 0;

function faceSeg(face, cls) {
  return `
    <div class="seg" role="group" aria-label="面别">
      <button type="button" data-face="front" class="${face === 'front' ? 'active-front' : ''}">正面</button>
      <button type="button" data-face="back" class="${face === 'back' ? 'active-back' : ''}">背面</button>
    </div>`;
}

function hwRowHtml(hw) {
  hw = hw || {};
  const face = hw.face || 'front';
  return `
  <div class="range-card ${face}" data-uid="hw${++rowUid}" data-face="${face}">
    ${faceSeg(face)}
    <label class="field"><span>左缘 lo (mm)</span>
      <input type="number" class="hw-lo" min="0" step="1" value="${hw.lo_mm !== undefined ? esc(hw.lo_mm) : ''}" placeholder="如 120"></label>
    <label class="field"><span>右缘 hi (mm)</span>
      <input type="number" class="hw-hi" min="0" step="1" value="${hw.hi_mm !== undefined ? esc(hw.hi_mm) : ''}" placeholder="如 200"></label>
    <button type="button" class="btn btn-danger-ghost btn-mini btn-remove">删除</button>
  </div>`;
}

function holeRowHtml(h) {
  h = h || {};
  const face = h.face || 'front';
  return `
  <div class="range-card hole-card ${face}" data-uid="hl${++rowUid}" data-face="${face}">
    ${faceSeg(face)}
    <label class="field"><span>孔心 X (mm)</span>
      <input type="number" class="h-x" min="0" step="1" value="${h.x_mm !== undefined ? esc(h.x_mm) : ''}" placeholder="如 300"></label>
    <label class="field"><span>孔心 Y (mm)</span>
      <input type="number" class="h-y" min="0" step="1" value="${h.y_mm !== undefined ? esc(h.y_mm) : ''}" placeholder="如 150"></label>
    <label class="field"><span>孔径 Ø (mm)</span>
      <input type="number" class="h-d" min="0.1" step="0.5" value="${h.diameter_mm !== undefined ? esc(h.diameter_mm) : ''}" placeholder="如 10"></label>
    <button type="button" class="btn btn-danger-ghost btn-mini btn-remove">删除</button>
  </div>`;
}

function recount() {
  $('hwCount').textContent = `${$('hwEditor').querySelectorAll('.range-card').length} 段`;
  $('holeCount').textContent = `${$('holeEditor').querySelectorAll('.range-card').length} 个`;
}
function addHwRow(hw) { $('hwEditor').insertAdjacentHTML('beforeend', hwRowHtml(hw)); recount(); }
function addHoleRow(h) { $('holeEditor').insertAdjacentHTML('beforeend', holeRowHtml(h)); recount(); }

function fillForm(p) {
  $('fName').value = p.name || '未命名工作台';
  $('fWidth').value = p.width_mm;
  $('fHeight').value = p.height_mm;
  $('fBatten').value = p.batten_width_mm;
  $('hwEditor').innerHTML = '';
  $('holeEditor').innerHTML = '';
  (p.hardware || []).forEach(addHwRow);
  (p.holes || []).forEach(addHoleRow);
  if (!(p.hardware || []).length) { addHwRow(); addHwRow(); }
  if (!(p.holes || []).length) { addHoleRow(); addHoleRow(); }
  recount();
  $('formErrors').hidden = true;
}

function resetForm() {
  fillForm({
    name: '未命名工作台', width_mm: 1000, height_mm: 600, batten_width_mm: 60,
    hardware: [{ face: 'front' }, { face: 'back' }],
    holes: [{ face: 'front' }, { face: 'back' }],
  });
}

function setFormErrors(errors) {
  const box = $('formErrors');
  if (!errors || errors.length === 0) { box.hidden = true; box.innerHTML = ''; return; }
  box.hidden = false;
  box.innerHTML = `<b>请修正以下问题后再提交：</b><ul>${errors.map((e) => `<li>${esc(e)}</li>`).join('')}</ul>`;
}

function collectForm() {
  const errors = [];
  const num = (el, label, { nonNeg = false } = {}) => {
    const raw = el.value.trim();
    const v = Number(raw);
    if (raw === '' || !Number.isFinite(v)) { errors.push(`${label}必须填写数字`); el.classList.add('invalid'); return null; }
    if (nonNeg ? v < 0 : v <= 0) { errors.push(`${label}${nonNeg ? '不能为负' : '必须大于 0'}`); el.classList.add('invalid'); return null; }
    return v;
  };
  const name = $('fName').value.trim() || '未命名工作台';
  const width = num($('fWidth'), '板宽');
  const height = num($('fHeight'), '板高');
  const batten = num($('fBatten'), '垫条宽度');

  const hardware = [];
  $('hwEditor').querySelectorAll('.range-card').forEach((card) => {
    const lo = num(card.querySelector('.hw-lo'), '五金左缘', { nonNeg: true });
    const hi = num(card.querySelector('.hw-hi'), '五金右缘', { nonNeg: true });
    hardware.push({ face: card.dataset.face, lo_mm: lo, hi_mm: hi });
  });
  const holes = [];
  $('holeEditor').querySelectorAll('.range-card').forEach((card) => {
    const x = num(card.querySelector('.h-x'), '孔心 X', { nonNeg: true });
    const y = num(card.querySelector('.h-y'), '孔心 Y', { nonNeg: true });
    const d = num(card.querySelector('.h-d'), '孔径');
    holes.push({ face: card.dataset.face, x_mm: x, y_mm: y, diameter_mm: d });
  });
  if (errors.length) { setFormErrors(errors); return null; }
  setFormErrors([]);
  return { name, width_mm: width, height_mm: height, batten_width_mm: batten, hardware, holes };
}

/* ================================================================ 列表 */
async function loadWorkbenches(selectId) {
  const listEl = $('wbList');
  try {
    const data = await api('/api/workbenches');
    const items = data.workbenches || [];
    if (!items.length) {
      listEl.innerHTML = '<p class="muted">还没有保存的工作台。录入后点「保存并计算两套摆法」，或使用右上角演示按钮。</p>';
      return;
    }
    listEl.innerHTML = items.map((b) => {
      let badge = '';
      if (b.latest_plan_status === 'active') {
        badge = `<span class="badge badge-active">方案一 ${b.latest_max_total ?? '—'} 孔 · 不挪 ${b.latest_fixed_total ?? '—'} 孔</span>`;
      } else if (b.latest_plan_status === 'infeasible') {
        badge = '<span class="badge badge-infeasible">摆不成</span>';
      }
      return `
      <button type="button" class="board-item ${state.detail && state.detail.id === b.id ? 'active' : ''}" data-wb="${b.id}">
        <span>
          <span class="b-name">${esc(b.name)}</span><br>
          <span class="b-meta">板宽 ${fmt(b.width_mm, 0)} × 垫条 ${fmt(b.batten_width_mm, 0)} mm ·
            ${b.hardware_count} 段五金 · ${b.hole_count} 孔（已钻 ${b.drilled_count || 0}）</span>
        </span>
        <span class="b-badges">${badge}</span>
      </button>`;
    }).join('');
    if (selectId) await openWorkbench(selectId);
  } catch (err) {
    listEl.innerHTML = `<p class="muted">工作台列表加载失败：${esc(err.message)}</p>`;
  }
}

/* ================================================================ 工作台渲染 */
async function openWorkbench(id) {
  try {
    const data = await api(`/api/workbenches/${id}`);
    renderDetail(data.workbench);
    document.querySelectorAll('.board-item').forEach((el) =>
      el.classList.toggle('active', Number(el.dataset.wb) === id));
  } catch (err) { toast(err.message, 'error'); }
}

function renderDetail(b) {
  state.detail = b;
  state.plan = b.plan || null;
  $('emptyState').hidden = true;
  $('workspace').hidden = false;
  $('wsTitle').textContent = b.name;
  $('wsMeta').textContent =
    `板宽 ${fmt(b.width_mm, 0)} × 板高 ${fmt(b.height_mm, 0)} mm · 单根垫条宽 ${fmt(b.batten_width_mm, 0)} mm · ` +
    `${b.hardware.length} 段五金 · ${b.holes.length} 个孔（已钻 ${b.holes.filter((h) => h.drilled).length}）· 更新于 ${b.updated_at || b.created_at}`;
  renderAlert();
  renderDiagram(b);
  renderSchemes(b);
  renderHoleTable(b);
  renderHistory(b.plans || []);
  renderAudits(b.drill_audits || []);
}

function renderAlert() {
  const box = $('planAlert');
  const p = state.plan;
  box.hidden = true; box.className = 'alert';
  if (!p) { box.classList.add('alert-warn'); box.textContent = '该工作台还没有方案，请点「重新计算」。'; box.hidden = false; return; }
  if (p.status === 'infeasible') {
    box.classList.add('alert-error');
    box.innerHTML = `<b>⚠ 两套摆法都摆不成（或当前无任何可行摆放），但数据已保存。</b><div>${esc(p.message)}</div>`;
    box.hidden = false;
  } else {
    box.classList.add('alert-ok');
    box.innerHTML = `✅ ${esc(p.message)}`;
    box.hidden = false;
  }
}

/* ------------------------------------------------------------ SVG 布置图 */
function renderDiagram(b) {
  const W = b.width_mm;
  const VW = 820, PAD = 28, bandH = 34, gap = 18;
  const scale = (VW - 2 * PAD) / W;
  const X = (x) => PAD + x * scale;
  const p = state.plan && state.plan.result ? state.plan.result : null;
  const sm = p ? p.scheme_max_each : null;
  const sf = p ? p.scheme_fixed : null;

  const bands = [
    { key: 'front', label: '正面（所见左缘）', y: 30 },
    { key: 'back', label: '背面（所见左缘）', y: 30 + bandH + gap },
  ];
  let svg = `<svg viewBox="0 0 ${VW} ${30 + (bandH + gap) * 2 + 150}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="两面五金与孔口横向布置图">`;
  const midPx = X(W / 2);

  bands.forEach((band) => {
    const y = band.y;
    svg += `<text x="${PAD}" y="${y - 8}" font-size="12" font-weight="700" fill="#334155">${esc(band.label)}</text>`;
    svg += `<rect x="${PAD}" y="${y}" width="${W * scale}" height="${bandH}" rx="4" fill="#f8fafc" stroke="#cbd5e1"/>`;
    // 中线
    svg += `<line x1="${midPx}" y1="${y}" x2="${midPx}" y2="${y + bandH}" stroke="#94a3b8" stroke-dasharray="4 3"/>`;
    // 五金块
    b.hardware.filter((hw) => hw.face === band.key).forEach((hw) => {
      const cls = band.key === 'front' ? 'hw-front' : 'hw-back';
      svg += `<rect class="${cls}" x="${X(hw.lo_mm)}" y="${y + 3}" width="${(hw.hi_mm - hw.lo_mm) * scale}" height="${bandH - 6}" rx="3"/>`;
    });
    // 孔口横向跨度（线段 + 中心圆点）
    b.holes.filter((h) => h.face === band.key).forEach((h) => {
      const r = h.diameter_mm / 2;
      const lo = h.x_mm - r, hi = h.x_mm + r;
      const cy = y + bandH / 2;
      const color = band.key === 'front' ? '#1d4ed8' : '#c2410c';
      svg += `<line x1="${X(lo)}" y1="${cy}" x2="${X(hi)}" y2="${cy}" stroke="${color}" stroke-width="2" opacity="0.85"/>`;
      svg += `<circle cx="${X(h.x_mm)}" cy="${cy}" r="4.5" fill="${h.drilled ? '#fff' : color}" stroke="${color}" stroke-width="2"/>`;
      svg += `<text x="${X(h.x_mm)}" y="${cy - 8}" font-size="9.5" font-weight="700" fill="${color}" text-anchor="middle">#${h.seq}</text>`;
    });
  });

  // 垫条带：方案一两趟 + 方案二固定
  const battenY = 30 + (bandH + gap) * 2 + 6;
  const drawBatten = (label, l, r, bw, rowY, color) => {
    svg += `<text x="${PAD}" y="${rowY + 13}" font-size="11" fill="#475569">${esc(label)}</text>`;
    const tx = PAD + 96;
    svg += `<rect x="${tx + l * scale}" y="${rowY}" width="${bw * scale}" height="16" rx="3" fill="${color}" opacity="0.85"/>`;
    svg += `<rect x="${tx + r * scale}" y="${rowY}" width="${bw * scale}" height="16" rx="3" fill="${color}" opacity="0.85"/>`;
    svg += `<text x="${tx + l * scale + 2}" y="${rowY + 12}" font-size="9.5" fill="#fff">L ${fmt(l, 0)}</text>`;
    svg += `<text x="${tx + r * scale + 2}" y="${rowY + 12}" font-size="9.5" fill="#fff">R ${fmt(r, 0)}</text>`;
  };
  let ry = battenY;
  if (sm && sm.feasible) {
    const bw = b.batten_width_mm;
    drawBatten('方案一·正面朝上', sm.rounds.front.left_edge_mm, sm.rounds.front.right_edge_mm, bw, ry, '#475569'); ry += 24;
    drawBatten('方案一·背面朝上', sm.rounds.back.left_edge_mm, sm.rounds.back.right_edge_mm, bw, ry, '#475569'); ry += 24;
  }
  if (sf && sf.feasible) {
    const bw = b.batten_width_mm;
    drawBatten('方案二·两面固定', sf.left_edge_mm, sf.right_edge_mm, bw, ry, '#0f766e'); ry += 24;
  }
  svg += `</svg>`;
  $('diagram').innerHTML = svg;
}

/* ------------------------------------------------------------ 两套方案 */
function roundBlock(round, title) {
  if (!round.feasible) {
    const diag = (round.diagnostics || []).map((d) => `<li>${esc(d)}</li>`).join('');
    return `<div class="round infeasible"><h4>${esc(title)} <span class="badge badge-infeasible">摆不成</span></h4>
      <ul class="diag">${diag}</ul></div>`;
  }
  return `
  <div class="round">
    <h4>${esc(title)}</h4>
    <div class="pos-grid">
      <div><span>左垫条左缘</span><b>${fmt(round.left_edge_mm, 2)} mm</b></div>
      <div><span>右垫条左缘</span><b>${fmt(round.right_edge_mm, 2)} mm</b></div>
      <div><span>内沿开口</span><b>${fmt(round.inner_left_mm, 2)} ~ ${fmt(round.inner_right_mm, 2)} mm</b></div>
      <div><span>本趟可钻</span><b class="big">${round.drillable_count} 孔</b></div>
    </div>
    <p class="holes-line">孔号：<b>${holesText(round.drillable_holes)}</b></p>
  </div>`;
}

function renderSchemes(b) {
  const p = state.plan && state.plan.result ? state.plan.result : null;
  const maxEl = $('schemeMax'), fixEl = $('schemeFixed');
  if (!p) { maxEl.innerHTML = '<p class="muted">暂无方案。</p>'; fixEl.innerHTML = ''; return; }
  const sm = p.scheme_max_each, sf = p.scheme_fixed;

  $('maxMeta').textContent = sm.feasible
    ? `翻面需挪 ${sm.moves} 根（${sm.moved_battens.length ? sm.moved_battens.join('、') : '无需挪动'}）· 两面合计 ${sm.total_drillable} 孔`
    : '该方案摆不成';
  if (sm.feasible) {
    maxEl.innerHTML = `
      <div class="rounds-two">
        ${roundBlock(sm.rounds.front, '正面朝上（背面五金朝下）')}
        ${roundBlock(sm.rounds.back, '背面朝上（正面五金朝下）')}
      </div>
      <div class="summary-line">翻面挪动：<b>${sm.moves} 根</b> ${sm.moved_battens.length ? `（${sm.moved_battens.join('、')}）` : '— 两根都不用挪'} ｜ 合计可钻 <b>${sm.total_drillable}</b> 孔（余孔口径）</div>`;
  } else {
    maxEl.innerHTML = `<div class="alert alert-error"><b>方案一摆不成</b><ul class="diag">${sm.diagnostics.map((d) => `<li>${esc(d)}</li>`).join('')}</ul></div>`;
  }

  $('fixedMeta').textContent = sf.feasible
    ? `两根垫条翻面不挪 · 两面合计 ${sf.total_drillable} 孔`
    : '该方案摆不成';
  if (sf.feasible) {
    fixEl.innerHTML = `
      <div class="pos-grid fixed-pos">
        <div><span>左垫条左缘（两面相同）</span><b>${fmt(sf.left_edge_mm, 2)} mm</b></div>
        <div><span>右垫条左缘（两面相同）</span><b>${fmt(sf.right_edge_mm, 2)} mm</b></div>
        <div><span>内沿开口</span><b>${fmt(sf.inner_left_mm, 2)} ~ ${fmt(sf.inner_right_mm, 2)} mm</b></div>
        <div><span>翻面挪动</span><b class="big">0 根</b></div>
      </div>
      <div class="rounds-two">
        <div class="round"><h4>正面朝上可钻 ${sf.faces.front.drillable_count} 孔</h4>
          <p class="holes-line">孔号：<b>${holesText(sf.faces.front.drillable_holes)}</b></p></div>
        <div class="round"><h4>背面朝上可钻 ${sf.faces.back.drillable_count} 孔</h4>
          <p class="holes-line">孔号：<b>${holesText(sf.faces.back.drillable_holes)}</b></p></div>
      </div>
      <div class="summary-line">翻面两根都不挪 ｜ 两面合计可钻 <b>${sf.total_drillable}</b> 孔</div>`;
  } else {
    fixEl.innerHTML = `<div class="alert alert-error"><b>方案二摆不成</b><ul class="diag">${sf.diagnostics.map((d) => `<li>${esc(d)}</li>`).join('')}</ul></div>`;
  }
}

/* ------------------------------------------------------------ 孔表 + 实钻 */
function renderHoleTable(b) {
  const tbody = $('holeTableBody');
  tbody.innerHTML = b.holes.map((h) => {
    const r = h.diameter_mm / 2;
    return `
    <tr data-hole-row="${h.id}" class="${h.drilled ? 'drilled-row' : ''}">
      <td><span class="face-tag ${h.face}">${faceCn(h.face)}</span></td>
      <td><b>#${h.seq}</b></td>
      <td>${fmt(h.x_mm, 1)}</td>
      <td>${fmt(h.y_mm, 1)}</td>
      <td>Ø${fmt(h.diameter_mm, 1)}</td>
      <td>${fmt(h.x_mm - r, 1)} ~ ${fmt(h.x_mm + r, 1)}</td>
      <td>${h.drilled
        ? `<span class="badge badge-retired">已实钻${h.drilled_at ? ' · ' + esc(h.drilled_at) : ''}</span>`
        : '<span class="badge badge-active">待钻</span>'}</td>
      <td>${h.drilled
        ? '<span class="muted">已计入余孔剔除</span>'
        : `<button type="button" class="btn btn-primary btn-mini btn-drill" data-hole="${h.id}">登记实钻</button>
           <div class="row-msg" data-row-msg="${h.id}"></div>`}</td>
    </tr>`;
  }).join('');
}

async function markDrilled(holeId, btn) {
  const msgEl = document.querySelector(`[data-row-msg="${holeId}"]`);
  if (msgEl) msgEl.textContent = '';
  if (btn) btn.disabled = true;
  try {
    const data = await api(`/api/holes/${holeId}/drilled`, { method: 'POST', body: {} });
    toast(data.already_drilled ? '该孔此前已登记实钻' : '实钻已登记，两套摆法已按余孔刷新', 'ok');
    await openWorkbench(state.detail.id);
    await loadWorkbenches();
  } catch (err) {
    if (msgEl) msgEl.textContent = err.message;
    toast(err.message, 'error');
    if (btn) btn.disabled = false;
  }
}

/* ------------------------------------------------------------ 版本历史 */
function renderHistory(plans) {
  const el = $('planHistory');
  if (!plans.length) { el.innerHTML = '<p class="muted">暂无方案版本。</p>'; return; }
  el.innerHTML = plans.map((p) => `
    <div class="history-item clickable" data-plan-id="${p.id}">
      <div class="history-main">
        <span class="badge badge-${p.status}">v${p.version} · ${STATUS_CN[p.status] || p.status}</span>
        <b>${esc(SOURCE_CN[p.source] || p.source)}</b>
        <span class="hint">${esc(p.created_at)}</span>
        ${p.max_total !== null && p.max_total !== undefined
          ? `<span>方案一合计 <b>${p.max_total}</b> 孔（挪 ${p.max_moves ?? '—'}）</span>` : ''}
        ${p.fixed_total !== null && p.fixed_total !== undefined
          ? `<span>不挪合计 <b>${p.fixed_total}</b> 孔</span>` : ''}
        ${p.retired_reason ? `<span class="hint">｜${esc(RETIRE_REASON_CN[p.retired_reason] || p.retired_reason)}</span>` : ''}
        <div class="history-msg">${esc(p.message || '')}</div>
      </div>
      <button type="button" class="btn btn-outline btn-mini">查看该版</button>
    </div>`).join('');
}

function renderAudits(audits) {
  const el = $('auditList');
  if (!audits.length) { el.innerHTML = '<p class="muted">还没有实钻登记。</p>'; return; }
  el.innerHTML = audits.map((a) => `
    <div class="audit-item">
      <span class="audit-depth">${faceCn(a.face)}孔 #${a.hole_seq}</span> 登记实钻
      <span class="hint">｜${esc(a.created_at)}</span>
    </div>`).join('');
}

async function viewPlan(planId) {
  try {
    const data = await api(`/api/plans/${planId}`);
    const p = data.plan;
    const r = p.result || {};
    $('modalTitle').textContent = `方案 v${p.version} · ${STATUS_CN[p.status] || p.status}（${SOURCE_CN[p.source] || p.source}）`;
    let html = `<div class="alert alert-${p.status === 'infeasible' ? 'error' : 'ok'}">${esc(p.message || '')}</div>`;
    const sm = r.scheme_max_each, sf = r.scheme_fixed;
    if (sm) {
      html += `<h4>方案一 · 两面各钻最多</h4>`;
      if (sm.feasible) {
        html += `<table class="mini-table"><thead><tr><th>朝上的面</th><th>左垫条左缘</th><th>右垫条左缘</th><th>可钻孔号</th><th>孔数</th></tr></thead><tbody>`;
        ['front', 'back'].forEach((f) => {
          const rd = sm.rounds[f];
          html += `<tr><td>${faceCn(f)}</td><td>${fmt(rd.left_edge_mm, 2)}</td><td>${fmt(rd.right_edge_mm, 2)}</td>
            <td>${holesText(rd.drillable_holes)}</td><td>${rd.drillable_count}</td></tr>`;
        });
        html += `</tbody></table><p class="hint">翻面挪 ${sm.moves} 根（${(sm.moved_battens || []).join('、') || '无'}），合计 ${sm.total_drillable} 孔</p>`;
      } else html += `<ul class="diag">${sm.diagnostics.map((d) => `<li>${esc(d)}</li>`).join('')}</ul>`;
    }
    if (sf) {
      html += `<h4>方案二 · 翻面不挪</h4>`;
      if (sf.feasible) {
        html += `<table class="mini-table"><thead><tr><th>左垫条左缘</th><th>右垫条左缘</th><th>正面孔号</th><th>背面孔号</th><th>合计</th></tr></thead><tbody>
          <tr><td>${fmt(sf.left_edge_mm, 2)}</td><td>${fmt(sf.right_edge_mm, 2)}</td>
          <td>${holesText(sf.faces.front.drillable_holes)}</td><td>${holesText(sf.faces.back.drillable_holes)}</td>
          <td>${sf.total_drillable}</td></tr></tbody></table>`;
      } else html += `<ul class="diag">${sf.diagnostics.map((d) => `<li>${esc(d)}</li>`).join('')}</ul>`;
    }
    $('modalBody').innerHTML = html;
    $('planModal').hidden = false;
  } catch (err) { toast(err.message, 'error'); }
}

/* ================================================================ 事件 */
function wireEvents() {
  $('btnAddHw').addEventListener('click', () => addHwRow());
  $('btnAddHole').addEventListener('click', () => addHoleRow());
  $('btnResetForm').addEventListener('click', resetForm);
  $('btnFillDemo').addEventListener('click', () => { fillForm(DEMO_PAYLOAD); toast('已填入示例数据，可修改后保存'); });

  function segHandler(root) {
    root.addEventListener('click', (e) => {
      const segBtn = e.target.closest('.seg button');
      if (!segBtn) return;
      const card = e.target.closest('.range-card');
      card.dataset.face = segBtn.dataset.face;
      card.classList.remove('front', 'back');
      card.classList.add(segBtn.dataset.face);
      card.querySelectorAll('.seg button').forEach((bb) => {
        bb.classList.toggle('active-front', bb.dataset.face === 'front' && bb === segBtn);
        bb.classList.toggle('active-back', bb.dataset.face === 'back' && bb === segBtn);
      });
    });
    root.addEventListener('click', (e) => {
      if (e.target.closest('.btn-remove')) { e.target.closest('.range-card').remove(); recount(); }
    });
  }
  segHandler($('hwEditor'));
  segHandler($('holeEditor'));

  $('wbForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const payload = collectForm();
    if (!payload) return;
    const btn = e.target.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const data = await api('/api/workbenches', { method: 'POST', body: payload });
      toast('工作台已保存，两套摆法已计算', 'ok');
      await loadWorkbenches(data.workbench.id);
    } catch (err) {
      setFormErrors(err.data && err.data.errors ? err.data.errors : [err.message]);
    } finally { btn.disabled = false; }
  });

  $('wbList').addEventListener('click', (e) => {
    const item = e.target.closest('.board-item');
    if (item) openWorkbench(Number(item.dataset.wb));
  });
  $('btnRefreshWb').addEventListener('click', () => loadWorkbenches());

  $('btnDemo').addEventListener('click', async () => {
    const btn = $('btnDemo'); btn.disabled = true;
    try {
      const data = await api('/api/demo/workbenches', { method: 'POST' });
      toast('演示工作台已创建：方案一 8 孔 / 挪 1 根，方案二不挪 7 孔', 'ok');
      await loadWorkbenches(data.workbench.id);
    } catch (err) { toast(err.message, 'error'); }
    finally { btn.disabled = false; }
  });

  $('btnRegen').addEventListener('click', async () => {
    if (!state.detail) return;
    const btn = $('btnRegen'); btn.disabled = true;
    try {
      const data = await api(`/api/workbenches/${state.detail.id}/plans`, { method: 'POST' });
      renderDetail(data.workbench);
      await loadWorkbenches();
      toast('已按当前余孔重新计算两套摆法', 'ok');
    } catch (err) { toast(err.message, 'error'); }
    finally { btn.disabled = false; }
  });

  $('btnDeleteWb').addEventListener('click', async () => {
    if (!state.detail) return;
    if (!window.confirm(`确定删除「${state.detail.name}」及其全部五金、孔位与方案版本？此操作不可恢复。`)) return;
    try {
      await api(`/api/workbenches/${state.detail.id}`, { method: 'DELETE' });
      state.detail = null; state.plan = null;
      $('workspace').hidden = true;
      $('emptyState').hidden = false;
      await loadWorkbenches();
      toast('工作台已删除');
    } catch (err) { toast(err.message, 'error'); }
  });

  $('holeTableBody').addEventListener('click', (e) => {
    const btn = e.target.closest('.btn-drill');
    if (btn) markDrilled(Number(btn.dataset.hole), btn);
  });

  $('planHistory').addEventListener('click', (e) => {
    const item = e.target.closest('.history-item');
    if (item) viewPlan(Number(item.dataset.planId));
  });

  const closeModal = () => { $('planModal').hidden = true; };
  $('btnCloseModal').addEventListener('click', closeModal);
  $('planModal').addEventListener('click', (e) => { if (e.target === $('planModal')) closeModal(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeModal(); });
}

async function checkHealth() {
  const badge = $('healthBadge');
  try {
    const data = await api('/api/health');
    badge.textContent = `● 服务正常 · v${data.version}`;
    badge.className = 'badge badge-ok';
  } catch (_) {
    badge.textContent = '● 服务不可达';
    badge.className = 'badge badge-err';
  }
}

async function init() {
  wireEvents();
  resetForm();
  checkHealth();
  await loadWorkbenches();
  const bid = new URLSearchParams(location.search).get('wb');
  if (bid) await openWorkbench(Number(bid));
}
init();

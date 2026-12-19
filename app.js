
function chartKey(r) {
  return `${r.symbol || ''}_${r.id || ''}_${r.date || ''}`.replaceAll('/', '-');
}
function chartThumb(r, key) {
  const suffix = key === 'chart_daily' ? '_d.png' : '_h.png';
  const src = `charts/${chartKey(r)}${suffix}`;
  const label = key === 'chart_daily' ? '日線圖' : '1小時圖';
  return `<button type="button" class="chart-thumb" data-src="${esc(src)}" data-title="${esc(r.symbol || '')} · ${esc(r.id || '')} · ${label}" title="撳一下放大"><img src="${esc(src)}" alt="${esc(r.symbol || '')} ${label}" loading="lazy" onerror="this.closest('button').replaceWith(document.createTextNode('—'))"></button>`;
}
function openChart(src, title) {
  const box = document.getElementById('chartLightbox');
  if (!box) return;
  box.querySelector('img').src = src;
  box.querySelector('.chart-cap').textContent = title;
  box.classList.remove('hidden');
}
document.addEventListener('click', (ev) => {
  const btn = ev.target.closest('.chart-thumb');
  if (btn) {
    openChart(btn.getAttribute('data-src'), btn.getAttribute('data-title'));
    return;
  }
  const box = document.getElementById('chartLightbox');
  if (box && (ev.target === box || ev.target.closest('.chart-close'))) box.classList.add('hidden');
});
document.addEventListener('keydown', (ev) => {
  if (ev.key !== 'Escape') return;
  const box = document.getElementById('chartLightbox');
  if (box) box.classList.add('hidden');
});

const COLS_HIST = ['symbol','id','date','weekday_hk','weekday_ny','source','side','level_top','level_bot','touch_price','wo','fwd_1_high','fwd_1_low','fwd_3_high','fwd_3_low','fwd_5_high','fwd_5_low','bounce_atr','bounce_ok','extreme_price','extreme_date','impulse_ok','structure_ok','follow_up_ok','follow_pending','sw1_time','sw2_time','double_structure','sw3_time','sw4_time','follow_error'];
const COLS_LEVELS = ['symbol','id','asof_date','source','side','level_top','level_bot','spot_close','confirm_date','dist_to_spot','wo','wo_id'];

let view = 'hist';
let histRows = [];
let levelRows = [];
let watchlist = { week_id: '', symbols: [], updated_at: '' };
let metaInfo = {};

const $ = (id) => document.getElementById(id);
const tbody = $('tbody');
const thead = $('thead');
const empty = $('empty');

function parseCsv(text) {
  const lines = text.replace(/^\uFEFF/, '').trim().split(/\r?\n/).filter(Boolean);
  if (!lines.length) return [];
  const headers = splitCsvLine(lines[0]).map(h => h.trim().toLowerCase());
  return lines.slice(1).map(line => {
    const cells = splitCsvLine(line);
    const obj = {};
    headers.forEach((h, i) => { obj[h] = (cells[i] ?? '').trim(); });
    return obj;
  });
}

function splitCsvLine(line) {
  const out = [];
  let cur = '', q = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') {
      if (q && line[i+1] === '"') { cur += '"'; i++; }
      else q = !q;
    } else if (c === ',' && !q) { out.push(cur); cur = ''; }
    else cur += c;
  }
  out.push(cur);
  return out;
}

function isBounce(v) {
  const s = String(v ?? '').trim().toLowerCase();
  return s === '1' || s === 'true' || s === 'yes' || s === 'y' || s === 'ok';
}

function isPending(v) {
  const s = String(v ?? '').trim().toLowerCase();
  return s === '1' || s === 'true' || s === 'yes' || s === 'y';
}

function flagLabel(v, pending) {
  if (isBounce(v)) return '有';
  if (pending) return '未完';
  if (v === '' || v == null) return '—';
  return '無';
}

function doubleLabel(r) {
  const v = String(r.double_structure ?? '').trim();
  if (!v) return '—';
  if (v === '無') return '冇';
  return v;
}

function shortTs(s) {
  if (!s) return '—';
  return String(s).replace('T', ' ').replace(/:00Z$/, 'Z').replace(/:00$/, '');
}

function sideLabel(side) {
  const s = String(side || '').toLowerCase();
  if (s === 'sell') return '賣方低效率';
  if (s === 'buy') return '買方低效率';
  if (s === 'sh') return 'Swing High';
  if (s === 'sl') return 'Swing Low';
  return side || '—';
}

function sourceLabel(src) {
  const s = String(src || '').toLowerCase();
  if (s === 'fvg') return '低效率';
  if (s === 'swing') return 'Swing';
  return src || '—';
}

function directionClass(side) {
  const s = String(side || '').toLowerCase();
  return (s === 'sell' || s === 'sh') ? 'down' : 'up';
}

function weekdaysFor(dateStr) {
  if (!dateStr) return { hk: '—', ny: '—' };
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr);
  if (!m) return { hk: '—', ny: '—' };
  const y = +m[1], mo = +m[2], d = +m[3];
  const dow = new Date(Date.UTC(y, mo - 1, d)).getUTCDay();
  const hkNames = ['星期日','星期一','星期二','星期三','星期四','星期五','星期六'];
  const nyNames = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
  return { hk: hkNames[dow], ny: nyNames[dow] };
}

function dualDates(list) {
  const map = {};
  for (const r of list) {
    if (!isBounce(r.bounce_ok)) continue;
    const key = `${String(r.symbol || '').toUpperCase()}|${r.date}`;
    const src = String(r.source || '').toLowerCase();
    if (!map[key]) map[key] = new Set();
    map[key].add(src);
  }
  return new Set(Object.keys(map).filter(k => map[k].has('fvg') && map[k].has('swing')));
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

function csvEscape(v) {
  const s = String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function normalizeHist(parsed) {
  return parsed.map(r => ({
    symbol: r.symbol || 'XAUUSD',
    id: r.id || '',
    date: r.date || '',
    source: r.source || '',
    side: r.side || '',
    level_top: r.level_top || '',
    level_bot: r.level_bot || '',
    touch_price: r.touch_price || '',
    wo: r.wo || '',
    wo_id: r.wo_id || '',
    bounce_atr: r.bounce_atr || '',
    bounce_ok: r.bounce_ok || '',
    fwd_1_high: r.fwd_1_high || '',
    fwd_1_low: r.fwd_1_low || '',
    fwd_3_high: r.fwd_3_high || '',
    fwd_3_low: r.fwd_3_low || '',
    fwd_5_high: r.fwd_5_high || '',
    fwd_5_low: r.fwd_5_low || '',
    extreme_price: r.extreme_price || '',
    extreme_date: r.extreme_date || '',
    impulse_ok: r.impulse_ok || '',
    structure_ok: r.structure_ok || '',
    follow_up_ok: r.follow_up_ok || '',
    follow_pending: r.follow_pending || '',
    sw1_time: r.sw1_time || '',
    sw2_time: r.sw2_time || '',
    double_structure: r.double_structure || '',
    sw3_time: r.sw3_time || '',
    sw4_time: r.sw4_time || '',
    follow_error: r.follow_error || ''
  }));
}

function normalizeLevels(parsed) {
  return parsed.map(r => {
    const lvl = r.level || '';
    return {
      symbol: r.symbol || '',
      id: r.id || '',
      asof_date: r.asof_date || r.asof || r.spot_date || '',
      source: r.source || '',
      side: r.side || '',
      level_top: r.level_top || lvl,
      level_bot: r.level_bot || lvl,
      spot_close: r.spot_close || r.spot || '',
      wo: r.wo || '',
      wo_id: r.wo_id || '',
      confirm_date: r.confirm_date || '',
      dist_to_spot: r.dist_to_spot || ''
    };
  });
}

function fmtTaipei(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return new Intl.DateTimeFormat('zh-HK', {
      timeZone: 'Asia/Taipei',
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hour12: false
    }).format(d) + '（台北）';
  } catch {
    return iso;
  }
}

const SYMBOL_ORDER = [
  'XAUUSD','JPN225','BTCUSD','HK50',
  'AUDUSD','EURUSD','GBPUSD','USDCAD','USDCHF','USDJPY',
  'AUDNZD','EURNZD','GBPNZD','NZDCAD','NZDCHF','NZDJPY','NZDUSD'
];

function refreshSymbolFilter() {
  const sel = $('filterSymbol');
  if (!sel) return;
  const current = sel.value;
  const found = new Set();
  for (const r of histRows.concat(levelRows)) {
    const s = String(r.symbol || '').toUpperCase();
    if (s) found.add(s);
  }
  const ordered = SYMBOL_ORDER.filter(s => found.has(s));
  for (const s of [...found].sort()) {
    if (!ordered.includes(s)) ordered.push(s);
  }
  sel.innerHTML = '<option value="">全部</option>' +
    ordered.map(s => `<option value="${s}">${s}</option>`).join('');
  if (current && [...sel.options].some(o => o.value === current)) sel.value = current;
}


const COPY_SVG = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true"><rect x="5.5" y="1.5" width="8" height="10" rx="1.4" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="2.5" y="4.5" width="8" height="10" rx="1.4" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';

function symbolWithCopy(symbol) {
  const s = String(symbol || '').trim();
  if (!s || s === '—') return esc(s || '—');
  const safe = esc(s);
  return `<span class="sym"><button type="button" class="copy-sym" data-symbol="${safe}" title="複製 ${safe}" aria-label="複製 ${safe}">${COPY_SVG}</button><span>${safe}</span></span>`;
}

async function copySymbol(symbol, btn) {
  const text = String(symbol || '').trim();
  if (!text) return;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    btn.classList.add('copied');
    btn.title = '已複製';
    setTimeout(() => {
      btn.classList.remove('copied');
      btn.title = `複製 ${text}`;
    }, 1200);
  } catch (e) {
    btn.title = '複製失敗';
  }
}

document.addEventListener('click', (ev) => {
  const btn = ev.target.closest('.copy-sym');
  if (!btn) return;
  copySymbol(btn.getAttribute('data-symbol'), btn);
});

function renderWatch() {
  const chips = $('watchChips');
  const emptyEl = $('watchEmpty');
  const syms = Array.isArray(watchlist.symbols) ? watchlist.symbols : [];
  chips.innerHTML = syms.map(s => `<span class="chip">${symbolWithCopy(s)}</span>`).join('');
  emptyEl.classList.toggle('hidden', syms.length > 0);
  $('weekLabel').textContent = watchlist.week_id ? `本周 WO：${watchlist.week_id}` : 'week —';
  const upd = metaInfo.updated_at || watchlist.updated_at;
  $('updatedLabel').textContent = upd ? `更新：${fmtTaipei(upd)}` : '更新 —';
}

function activeRows() {
  return view === 'hist' ? histRows : levelRows;
}

function filtered() {
  const sym = $('filterSymbol').value;
  const src = $('filterSource').value;
  const side = $('filterSide').value;
  const from = $('from').value;
  const to = $('to').value;
  const list = activeRows();
  return list.filter(r => {
    if (view === 'hist' && !isBounce(r.bounce_ok)) return false;
    if (sym && String(r.symbol || '').toUpperCase() !== sym.toUpperCase()) return false;
    if (src && String(r.source || '').toLowerCase() !== src) return false;
    if (side && String(r.side || '').toLowerCase() !== side) return false;
    if (view === 'hist') {
      const fu = $('filterFollow') ? $('filterFollow').value : '';
      if (fu === 'structure' && !isBounce(r.follow_up_ok)) return false;
      if (fu === 'impulse' && !isBounce(r.impulse_ok)) return false;
      if (fu === 'pending' && !isPending(r.follow_pending)) return false;
      if (from && r.date < from) return false;
      if (to && r.date > to) return false;
    }
    const filters = colFilters[view];
    for (const c of colsForView()) {
      if (c.price) continue;
      const want = String(filters[c.key] || '').trim();
      if (!want) continue;
      const got = String(cellValue(r, c.key) || '');
      if (c.filter === 'text') {
        if (!got.toLowerCase().includes(want.toLowerCase())) return false;
      } else if (got !== want) return false;
    }
    return true;
  }).sort((a, b) => {
    if (view === 'hist') return a.date < b.date ? 1 : a.date > b.date ? -1 : 0;
    const sa = String(a.symbol||''), sb = String(b.symbol||'');
    if (sa !== sb) return sa < sb ? -1 : 1;
    return String(a.id||'') < String(b.id||'') ? -1 : 1;
  });
}


const HIST_COLS = [
  { key: 'symbol', label: '品種', filter: 'select' },
  { key: 'id', label: 'ID', filter: 'text' },
  { key: 'date', label: '日期', filter: 'select' },
  { key: 'weekday_hk', label: '星期（香港）', filter: 'select' },
  { key: 'weekday_ny', label: '星期（紐約）', filter: 'select' },
  { key: 'source', label: '來源', filter: 'select' },
  { key: 'side', label: '方向', filter: 'select' },
  { key: 'touch_price', label: '觸及價', price: true },
  { key: 'bounce_atr', label: '反彈(ATR)', price: true },
  { key: 'level', label: '關卡', price: true },
  { key: 'wo', label: 'WO（參考）', filter: 'select' },
  { key: 'extreme_price', label: '反彈極點', price: true },
  { key: 'extreme_date', label: '極點日', filter: 'select' },
  { key: 'impulse', label: '明顯跟進', filter: 'select' },
  { key: 'structure', label: '結構跟進', filter: 'select' },
  { key: 'double', label: '雙重結構跟進', filter: 'select' },
  { key: 'sw1', label: 'HL／LH', filter: 'text' },
  { key: 'sw2', label: 'HH／LL', filter: 'text' },
  { key: 'chart_daily', label: '日線圖', chart: true },
  { key: 'chart_1h', label: '1小時圖', chart: true },
];
const LEVEL_COLS = [
  { key: 'symbol', label: '品種', filter: 'select' },
  { key: 'id', label: 'ID', filter: 'text' },
  { key: 'asof', label: 'asof', filter: 'select' },
  { key: 'source', label: '來源', filter: 'select' },
  { key: 'side', label: '方向', filter: 'select' },
  { key: 'level_top', label: 'level_top', price: true },
  { key: 'level_bot', label: 'level_bot', price: true },
  { key: 'spot', label: '現價(收)', price: true },
  { key: 'confirm', label: '確認日', filter: 'select' },
  { key: 'dist', label: '距現價', price: true },
  { key: 'wo', label: 'WO（參考）', filter: 'select' },
];
const colFilters = { hist: {}, levels: {} };
const hiddenCols = { hist: new Set(), levels: new Set() };

function colsForView() { return view === 'hist' ? HIST_COLS : LEVEL_COLS; }

function cellValue(r, key) {
  if (key === 'symbol') return String(r.symbol || '');
  if (key === 'id') return String(r.id || '');
  if (key === 'date') return String(r.date || '');
  if (key === 'weekday_hk') return weekdaysFor(r.date).hk;
  if (key === 'weekday_ny') return weekdaysFor(r.date).ny;
  if (key === 'source') return sourceLabel(r.source);
  if (key === 'side') return sideLabel(r.side);
  if (key === 'touch_price') return r.touch_price || '—';
  if (key === 'bounce_atr') return r.bounce_atr || '—';
  if (key === 'level') return r.level_top || r.level_bot || '—';
  if (key === 'wo') return r.wo_id || r.wo || '—';
  if (key === 'extreme_price') return r.extreme_price || '—';
  if (key === 'extreme_date') return r.extreme_date || '—';
  if (key === 'impulse') return flagLabel(r.impulse_ok, isPending(r.follow_pending));
  if (key === 'structure') return flagLabel(r.follow_up_ok || r.structure_ok, isPending(r.follow_pending));
  if (key === 'double') return doubleLabel(r);
  if (key === 'sw1') return shortTs(r.sw1_time);
  if (key === 'sw2') return shortTs(r.sw2_time);
  if (key === 'asof') return r.asof_date || '—';
  if (key === 'level_top') return r.level_top || '—';
  if (key === 'level_bot') return r.level_bot || '—';
  if (key === 'spot') return r.spot_close || '—';
  if (key === 'confirm') return r.confirm_date || '—';
  if (key === 'dist') return r.dist_to_spot || '—';
  return '';
}

function cellHtml(r, key, dual) {
  if (key === 'chart_daily' || key === 'chart_1h') return chartThumb(r, key);
  if (key === 'symbol') return symbolWithCopy(r.symbol);
  if (key === 'id') return `<code>${esc(r.id || '—')}</code>`;
  if (key === 'date') {
    const tag = dual && dual.has(`${String(r.symbol || '').toUpperCase()}|${r.date}`) ? ' <span class="tag dual">雙觸發</span>' : '';
    return `${esc(r.date)}${tag}`;
  }
  if (key === 'source') return `<span class="tag ${esc(String(r.source||'').toLowerCase())}">${esc(sourceLabel(r.source))}</span>`;
  if (key === 'side') return `<span class="tag ${directionClass(r.side)}">${esc(sideLabel(r.side))}</span>`;
  return esc(cellValue(r, key));
}

function baseRowsForOptions() {
  const list = activeRows();
  if (view !== 'hist') return list;
  return list.filter(r => isBounce(r.bounce_ok));
}

function optionValues(key) {
  const vals = new Set();
  for (const r of baseRowsForOptions()) {
    const v = String(cellValue(r, key) || '').trim();
    if (v) vals.add(v);
  }
  return [...vals].sort((a, b) => a < b ? -1 : a > b ? 1 : 0);
}

function renderColMenu() {
  const menu = $('colMenu');
  if (!menu) return;
  const cols = colsForView();
  const hidden = hiddenCols[view];
  menu.innerHTML = cols.map(c => {
    const checked = hidden.has(c.key) ? '' : 'checked';
    return `<label><input type="checkbox" data-col="${esc(c.key)}" ${checked}> ${esc(c.label)}</label>`;
  }).join('');
}

function buildHeader() {
  const cols = colsForView();
  const hidden = hiddenCols[view];
  const filters = colFilters[view];
  thead.innerHTML = '<tr>' + cols.map(c => {
    const hide = hidden.has(c.key) ? 'col-hidden' : '';
    let control = '';
    if (!c.price && c.filter === 'select') {
      const cur = filters[c.key] || '';
      const opts = optionValues(c.key).map(v => `<option value="${esc(v)}"${v === cur ? ' selected' : ''}>${esc(v)}</option>`).join('');
      control = `<select class="col-filter" data-col="${esc(c.key)}"><option value="">全部</option>${opts}</select>`;
    } else if (!c.price && c.filter === 'text') {
      const cur = filters[c.key] || '';
      control = `<input class="col-filter" data-col="${esc(c.key)}" type="search" placeholder="篩選" value="${esc(cur)}">`;
    }
    return `<th class="${hide}" data-col="${esc(c.key)}"><div>${esc(c.label)}</div>${control}</th>`;
  }).join('') + '</tr>';
  renderColMenu();
}

function setThead() {
  buildHeader();
}
function render() {
  setThead();
  renderWatch();
  const list = filtered();
  const dual = view === 'hist' ? dualDates(histRows) : new Set();
  tbody.innerHTML = '';
  $('count').textContent = view === 'hist' ? `${list.length} 日有反彈` : `${list.length} 個有效水位`;
  $('export').disabled = list.length === 0;
  $('legendHist').classList.toggle('hidden', view !== 'hist');
  $('legendLevels').classList.toggle('hidden', view !== 'levels');
  $('fromWrap').classList.toggle('hidden', view !== 'hist');
  $('toWrap').classList.toggle('hidden', view !== 'hist');
  const fu = $('followWrap');
  if (fu) fu.classList.toggle('hidden', view !== 'hist');

  const rows = activeRows();
  empty.classList.toggle('hidden', list.length > 0 || rows.length > 0);
  if (rows.length && list.length === 0) {
    empty.textContent = view === 'hist'
      ? '有資料，但篩選後冇符合「有反彈」嘅日子。'
      : '有資料，但篩選後冇符合嘅水位。';
    empty.classList.remove('hidden');
  } else if (!rows.length) {
    empty.textContent = '等緊 live 資料…';
  }

  for (const r of list) {
    const tr = document.createElement('tr');
    const hidden = hiddenCols[view];
    tr.innerHTML = colsForView().map(c => {
      const hide = hidden.has(c.key) ? ' class="col-hidden"' : '';
      return `<td${hide}>${cellHtml(r, c.key, dual)}</td>`;
    }).join('');
    tbody.appendChild(tr);
  }

  const asof = metaInfo.asof ? ` · asof ${metaInfo.asof}` : '';
  $('meta').textContent = view === 'hist'
    ? (histRows.length ? `A 已載入 ${histRows.length} 行 · bounce_ok 顯示 · 取消 WO${asof}` : 'A 未載入')
    : (levelRows.length ? `B 已載入 ${levelRows.length} 行 · 相對最新收仍有效${asof}` : 'B 未載入');
}

function setView(next) {
  view = next;
  document.querySelectorAll('.tab').forEach(btn => {
    const on = btn.dataset.view === view;
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  render();
}

document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => setView(btn.dataset.view));
});

['filterSymbol','filterSource','filterSide','filterFollow','from','to'].forEach(id => { const el = $(id); if (el) el.addEventListener('input', render); });

$('export').addEventListener('click', () => {
  const list = filtered().map(r => {
    if (view === 'hist') {
      const w = weekdaysFor(r.date);
      return { ...r, weekday_hk: w.hk, weekday_ny: w.ny };
    }
    return r;
  });
  const cols = view === 'hist' ? COLS_HIST : COLS_LEVELS;
  const header = cols.join(',');
  const body = list.map(r => cols.map(c => csvEscape(r[c] ?? '')).join(',')).join('\n');
  const blob = new Blob([header + '\n' + body], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = view === 'hist' ? 'bounce_hist_live.csv' : 'levels_vs_spot_live.csv';
  a.click();
  URL.revokeObjectURL(a.href);
});

function civilIsoHK(d = new Date()) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit'
  }).formatToParts(d);
  const get = t => parts.find(p => p.type === t).value;
  return `${get('year')}-${get('month')}-${get('day')}`;
}

/** 今日（香港曆）對上一個星期日；若今日已係日就用今日 */
function lastSundayIso(d = new Date()) {
  const hk = civilIsoHK(d);
  const [y, mo, da] = hk.split('-').map(Number);
  const utc = new Date(Date.UTC(y, mo - 1, da, 12));
  utc.setUTCDate(utc.getUTCDate() - utc.getUTCDay());
  return utc.toISOString().slice(0, 10);
}

(() => {
  $('from').value = lastSundayIso();
  $('to').value = civilIsoHK();
})();

Promise.all([
  fetch('data_hist.csv').then(r => r.ok ? r.text() : '').catch(() => ''),
  fetch('data_levels.csv').then(r => r.ok ? r.text() : '').catch(() => ''),
  fetch('watchlist.json').then(r => r.ok ? r.json() : null).catch(() => null),
  fetch('meta.json').then(r => r.ok ? r.json() : null).catch(() => null)
]).then(([histText, levelsText, watch, meta]) => {
  if (histText && histText.trim()) histRows = normalizeHist(parseCsv(histText));
  if (levelsText && levelsText.trim()) levelRows = normalizeLevels(parseCsv(levelsText));
  if (watch) watchlist = watch;
  if (meta) metaInfo = meta;
  refreshSymbolFilter();
  render();
});

document.addEventListener('input', (ev) => {
  const el = ev.target;
  if (!el.classList || !el.classList.contains('col-filter')) return;
  colFilters[view][el.dataset.col] = el.value;
  const keep = { col: el.dataset.col, start: el.selectionStart, end: el.selectionEnd, tag: el.tagName };
  render();
  const again = thead.querySelector(`.col-filter[data-col="${keep.col}"]`);
  if (again) {
    again.focus();
    if (keep.tag === 'INPUT' && keep.start != null) {
      try { again.setSelectionRange(keep.start, keep.end); } catch (e) {}
    }
  }
});
document.addEventListener('change', (ev) => {
  const el = ev.target;
  if (el.matches && el.matches('#colMenu input[type="checkbox"]')) {
    const key = el.dataset.col;
    if (el.checked) hiddenCols[view].delete(key);
    else hiddenCols[view].add(key);
    render();
  }
});
const pickerBtn = $('colPickerBtn');
if (pickerBtn) {
  pickerBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    $('colMenu').classList.toggle('hidden');
    renderColMenu();
  });
  document.addEventListener('click', (ev) => {
    const menu = $('colMenu');
    if (!menu || menu.classList.contains('hidden')) return;
    if (ev.target.closest('#colPickerWrap')) return;
    menu.classList.add('hidden');
  });
}

/* Demo: one date-range picker replacing 由 / 至 */
(() => {
  const trigger = $('rangeTrigger');
  const panel = $('drp');
  const backdrop = $('drpBackdrop');
  if (!trigger || !panel) return;

  const WEEK = ['一', '二', '三', '四', '五', '六', '日'];
  let viewMonth = null; // Date at day 1 of left month
  let draftFrom = '';
  let draftTo = '';
  let pickingEnd = false;
  let activePreset = '';
  let riseIso = '';

  function parseIso(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || '');
    if (!m) return null;
    return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], 12));
  }
  function isoOf(dt) {
    return dt.toISOString().slice(0, 10);
  }
  function addDays(iso, n) {
    const dt = parseIso(iso);
    dt.setUTCDate(dt.getUTCDate() + n);
    return isoOf(dt);
  }
  function mondayOf(iso) {
    const dt = parseIso(iso);
    const dow = dt.getUTCDay(); // 0 Sun
    const back = dow === 0 ? 6 : dow - 1;
    dt.setUTCDate(dt.getUTCDate() - back);
    return isoOf(dt);
  }
  function monthStart(y, m) {
    return new Date(Date.UTC(y, m, 1, 12));
  }
  function fmtLabel(iso) {
    if (!iso) return '—';
    const [y, m, d] = iso.split('-');
    return `${y}-${m}-${d}`;
  }
  function syncTrigger() {
    const a = $('from').value;
    const b = $('to').value;
    if (!a && !b) $('rangeTriggerText').textContent = '全部日期';
    else $('rangeTriggerText').textContent = `${a || '…'}  –  ${b || '…'}`;
  }
  function emitFilter() {
    $('from').dispatchEvent(new Event('input', { bubbles: true }));
  }

  function presetRange(name) {
    const today = civilIsoHK();
    if (name === 'today') return [today, today];
    if (name === 'yesterday') {
      const y = addDays(today, -1);
      return [y, y];
    }
    if (name === 'thisWeek') return [mondayOf(today), today];
    if (name === 'lastWeek') {
      const mon = mondayOf(today);
      return [addDays(mon, -7), addDays(mon, -1)];
    }
    if (name === 'thisMonth') return [today.slice(0, 8) + '01', today];
    if (name === 'lastMonth') {
      const dt = parseIso(today.slice(0, 8) + '01');
      dt.setUTCMonth(dt.getUTCMonth() - 1);
      const start = isoOf(dt);
      const endDt = parseIso(today.slice(0, 8) + '01');
      endDt.setUTCDate(0);
      return [start, isoOf(endDt)];
    }
    if (name === 'thisYear') return [today.slice(0, 4) + '-01-01', today];
    if (name === 'lastYear') {
      const y = +today.slice(0, 4) - 1;
      return [`${y}-01-01`, `${y}-12-31`];
    }
    if (name === 'all') return ['', ''];
    return [draftFrom, draftTo];
  }

  function renderMonth(host, year, month, showPrev, showNext) {
    const first = monthStart(year, month);
    const title = `${year}年${month + 1}月`;
    const startDow = (first.getUTCDay() + 6) % 7; // Monday=0
    const daysInMonth = new Date(Date.UTC(year, month + 1, 0, 12)).getUTCDate();
    const prevDays = new Date(Date.UTC(year, month, 0, 12)).getUTCDate();
    const cells = [];
    for (let i = 0; i < 42; i++) {
      let y = year, m = month, d, out = false;
      if (i < startDow) {
        d = prevDays - startDow + 1 + i;
        m = month - 1;
        if (m < 0) { m = 11; y -= 1; }
        out = true;
      } else if (i >= startDow + daysInMonth) {
        d = i - startDow - daysInMonth + 1;
        m = month + 1;
        if (m > 11) { m = 0; y += 1; }
        out = true;
      } else {
        d = i - startDow + 1;
      }
      const iso = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
      cells.push({ iso, d, out });
    }
    const a = draftFrom;
    const b = draftTo || draftFrom;
    const lo = a && b ? (a < b ? a : b) : a;
    const hi = a && b ? (a < b ? b : a) : a;
    host.innerHTML = `
      <div class="drp-cal-head">
        <button type="button" class="drp-nav" data-nav="-1" ${showPrev ? '' : 'hidden'} aria-label="上一個月">‹</button>
        <span>${title}</span>
        <button type="button" class="drp-nav" data-nav="1" ${showNext ? '' : 'hidden'} aria-label="下一個月">›</button>
      </div>
      <div class="drp-week">${WEEK.map(w => `<span>${w}</span>`).join('')}</div>
      <div class="drp-grid">
        ${cells.map(c => {
          const isStart = lo && c.iso === lo;
          const isEnd = hi && c.iso === hi;
          const inRange = lo && hi && c.iso > lo && c.iso < hi;
          const cls = [
            'drp-day',
            c.out ? 'out' : '',
            isStart ? 'start' : '',
            isEnd ? 'end' : '',
            inRange ? 'in-range' : '',
            isStart && lo !== hi ? 'range-start' : '',
            isEnd && lo !== hi ? 'range-end' : '',
            riseIso && c.iso === riseIso ? 'rising' : ''
          ].filter(Boolean).join(' ');
          return `<button type="button" class="${cls}" data-iso="${c.iso}"><span class="ring"></span><span class="num">${c.d}</span>${riseIso === c.iso ? '<span class="shadow"></span>' : ''}</button>`;
        }).join('')}
      </div>`;
  }

  function renderPicker() {
    if (!viewMonth) {
      const base = parseIso(draftFrom || civilIsoHK());
      viewMonth = monthStart(base.getUTCFullYear(), base.getUTCMonth());
    }
    const y = viewMonth.getUTCFullYear();
    const m = viewMonth.getUTCMonth();
    const next = monthStart(y, m + 1);
    renderMonth($('drpCalLeft'), y, m, true, false);
    renderMonth($('drpCalRight'), next.getUTCFullYear(), next.getUTCMonth(), false, true);
    $('drpStartLabel').textContent = fmtLabel(draftFrom);
    $('drpEndLabel').textContent = fmtLabel(draftTo || (pickingEnd ? '' : draftFrom));
    panel.querySelectorAll('[data-preset]').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.preset === activePreset);
    });
  }

  function placePanel() {
    const r = trigger.getBoundingClientRect();
    const width = Math.min(760, window.innerWidth - 24);
    let left = r.left;
    if (left + width > window.innerWidth - 12) left = window.innerWidth - width - 12;
    if (left < 12) left = 12;
    let top = r.bottom + 8;
    panel.style.left = left + 'px';
    panel.style.top = top + 'px';
    const h = panel.offsetHeight;
    if (top + h > window.innerHeight - 12) {
      top = Math.max(12, r.top - h - 8);
      panel.style.top = top + 'px';
    }
  }

  function openPicker() {
    draftFrom = $('from').value;
    draftTo = $('to').value;
    pickingEnd = false;
    activePreset = '';
    riseIso = '';
    const base = parseIso(draftFrom || civilIsoHK());
    viewMonth = monthStart(base.getUTCFullYear(), base.getUTCMonth());
    panel.classList.remove('hidden');
    backdrop.classList.remove('hidden');
    trigger.setAttribute('aria-expanded', 'true');
    renderPicker();
    placePanel();
  }
  function closePicker() {
    panel.classList.add('hidden');
    backdrop.classList.add('hidden');
    trigger.setAttribute('aria-expanded', 'false');
  }

  trigger.addEventListener('click', () => {
    if (panel.classList.contains('hidden')) openPicker();
    else closePicker();
  });
  backdrop.addEventListener('click', closePicker);
  $('drpCancel').addEventListener('click', closePicker);
  $('drpApply').addEventListener('click', () => {
    let a = draftFrom;
    let b = draftTo;
    if (a && !b) b = a;
    if (a && b && a > b) { const t = a; a = b; b = t; }
    $('from').value = a;
    $('to').value = b;
    syncTrigger();
    emitFilter();
    closePicker();
  });

  panel.addEventListener('click', (e) => {
    const nav = e.target.closest('[data-nav]');
    if (nav) {
      const dir = Number(nav.dataset.nav);
      viewMonth = monthStart(viewMonth.getUTCFullYear(), viewMonth.getUTCMonth() + dir);
      riseIso = '';
      renderPicker();
      return;
    }
    const preset = e.target.closest('[data-preset]');
    if (preset) {
      activePreset = preset.dataset.preset;
      const [a, b] = presetRange(activePreset);
      draftFrom = a;
      draftTo = b;
      pickingEnd = false;
      riseIso = a;
      if (a) {
        const dt = parseIso(a);
        viewMonth = monthStart(dt.getUTCFullYear(), dt.getUTCMonth());
      }
      renderPicker();
      return;
    }
    const day = e.target.closest('[data-iso]');
    if (!day) return;
    const iso = day.dataset.iso;
    activePreset = '';
    riseIso = iso;
    if (!pickingEnd || !draftFrom) {
      draftFrom = iso;
      draftTo = '';
      pickingEnd = true;
    } else {
      draftTo = iso;
      if (draftTo < draftFrom) {
        const t = draftFrom;
        draftFrom = draftTo;
        draftTo = t;
      }
      pickingEnd = false;
    }
    renderPicker();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !panel.classList.contains('hidden')) closePicker();
  });
  window.addEventListener('resize', () => {
    if (!panel.classList.contains('hidden')) placePanel();
  });

  syncTrigger();
})();

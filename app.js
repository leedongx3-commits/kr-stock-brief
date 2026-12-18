/* ============================================================
   한국 주식 시황·수급 리포트 — app.js
   data/latest.json · data/history/*.json 을 읽어 화면을 그린다.
   서드파티 라이브러리 없음 (바닐라 JS)
   ============================================================ */
(function () {
  'use strict';

  var state = { data: null, capMarket: 'KOSPI', tab: 'close', morning: null, closeMeta: null, morningMeta: null };

  // ---------- helpers ----------
  function $(sel, root) { return (root || document).querySelector(sel); }
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }

  function fmtNum(v, digits) {
    if (!isNum(v)) return '-';
    return v.toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }
  function fmtInt(v) {
    if (!isNum(v)) return '-';
    return Math.round(v).toLocaleString('ko-KR');
  }
  function fmtRate(v) {
    if (!isNum(v)) return '-';
    var s = v > 0 ? '+' : (v < 0 ? '-' : '');
    return s + Math.abs(v).toFixed(2) + '%';
  }
  function dirClass(v) { return !isNum(v) || v === 0 ? 'flat' : (v > 0 ? 'up' : 'down'); }
  function arrow(v) { return !isNum(v) || v === 0 ? '' : (v > 0 ? '▲' : '▼'); }

  /* 원 단위 → 조/억 (부호 포함) */
  function fmtKrw(v, withSign) {
    if (!isNum(v)) return '-';
    var sign = withSign ? (v > 0 ? '+' : (v < 0 ? '-' : '')) : (v < 0 ? '-' : '');
    var a = Math.abs(v);
    if (a >= 1e12) return sign + (a / 1e12).toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + '조';
    if (a >= 1e8) return sign + Math.round(a / 1e8).toLocaleString('ko-KR') + '억';
    if (a >= 1e4) return sign + Math.round(a / 1e4).toLocaleString('ko-KR') + '만';
    return sign + Math.round(a).toLocaleString('ko-KR') + '원';
  }
  /* 수급처럼 항상 억원 단위로 보여 줄 때 */
  function fmtEok(v) {
    if (!isNum(v)) return '-';
    var sign = v > 0 ? '+' : (v < 0 ? '-' : '');
    return sign + Math.round(Math.abs(v) / 1e8).toLocaleString('ko-KR') + '억';
  }
  function fmtPrice(v) { return isNum(v) ? fmtInt(v) + '원' : '-'; }
  function fmtCap(v) { return isNum(v) ? fmtKrw(v, false) : '-'; }
  function fmtPer(v) { return isNum(v) ? v.toFixed(1) : '-'; }
  function fmtPbr(v) { return isNum(v) ? v.toFixed(2) : '-'; }
  function fmtTimeShort(iso) {
    if (!iso) return '-';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    var parts = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).formatToParts(d);
    var m = {};
    parts.forEach(function (p) { m[p.type] = p.value; });
    return (m.month ? m.month + '.' : '') + (m.day ? m.day + ' ' : '') + (m.hour || '') + ':' + (m.minute || '');
  }
  function weekdayKR(dateStr) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr || '')) return '';
    var d = new Date(dateStr + 'T12:00:00+09:00');
    if (isNaN(d.getTime())) return '';
    return ['일', '월', '화', '수', '목', '금', '토'][d.getDay()] + '요일';
  }
  function statusKR(s) {
    return ({ CLOSE: '장 마감', OPEN: '장중', PRE_OPEN: '장 전', UNKNOWN: '—' })[s] || (s || '—');
  }

  // ---------- theme ----------
  var THEME_KEY = 'kr-stock-brief-theme';
  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    var icon = $('#theme-icon');
    if (icon) icon.textContent = theme === 'dark' ? '☀️' : '🌙';
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#0b0e14' : '#f2f5fa');
  }
  function initTheme() {
    var saved = null;
    try { saved = localStorage.getItem(THEME_KEY); } catch (e) {}
    if (saved === 'light' || saved === 'dark') {
      applyTheme(saved);
    } else {
      var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
      applyTheme(prefersDark ? 'dark' : 'light');
    }
    var btn = $('#theme-toggle');
    if (btn) {
      btn.addEventListener('click', function () {
        var cur = document.documentElement.getAttribute('data-theme');
        var next = cur === 'dark' ? 'light' : 'dark';
        applyTheme(next);
        try { localStorage.setItem(THEME_KEY, next); } catch (e) {}
      });
    }
  }

  // ---------- render: meta ----------
  function renderMeta(data) {
    var dateEl = $('#market-date');
    var wd = weekdayKR(data.marketDate);
    dateEl.textContent = '기준일 ' + (data.marketDate || '-') + (wd ? ' (' + wd + ')' : '');
    $('#updated-at').textContent = '갱신 ' + (data.generatedAtText || '-') + ' KST';

    var statusEl = $('#market-status');
    var idx = data.indices || {};
    var parts = [];
    ['KOSPI', 'KOSDAQ'].forEach(function (k) {
      if (idx[k]) parts.push(idx[k].name + ' ' + statusKR(idx[k].marketStatus));
    });
    statusEl.textContent = parts.length ? parts.join(' · ') : '—';

    if (data.warnings && data.warnings.length) {
      var wb = $('#warning-banner');
      wb.hidden = false;
      wb.textContent = '일부 데이터 수집 경고: ' + data.warnings.join(' | ');
    }
    if (data.disclaimer) $('#disclaimer').textContent = data.disclaimer;
    if (data.sources && data.sources.length) {
      $('#sources').textContent = '데이터 출처: ' + data.sources.join(' · ');
    }
  }

  // ---------- render: summary cards ----------
  function indexCard(idx) {
    if (!idx) {
      return '<article class="card"><div class="card-head"><span class="card-name">지수</span></div><div class="empty">데이터 없음</div></article>';
    }
    var cls = dirClass(idx.change);
    var foot = [];
    if (isNum(idx.open)) foot.push('<span>시가 <b>' + fmtNum(idx.open, 2) + '</b></span>');
    if (isNum(idx.high)) foot.push('<span>고가 <b>' + fmtNum(idx.high, 2) + '</b></span>');
    if (isNum(idx.low)) foot.push('<span>저가 <b>' + fmtNum(idx.low, 2) + '</b></span>');
    if (isNum(idx.tradingValue)) foot.push('<span>거래대금 <b>' + fmtKrw(idx.tradingValue) + '</b></span>');
    return '' +
      '<article class="card is-' + cls + '">' +
        '<div class="card-head"><span class="card-name">' + esc(idx.name || idx.code) + '</span><span class="card-sub">' + esc(idx.code) + '</span></div>' +
        '<div class="card-value">' + fmtNum(idx.close, 2) + '</div>' +
        '<div class="card-change ' + cls + '"><span class="chev">' + arrow(idx.change) + '</span>' + fmtNum(Math.abs(idx.change || 0), 2) + ' (' + fmtRate(idx.changeRate) + ')</div>' +
        (foot.length ? '<div class="card-foot">' + foot.join('') + '</div>' : '') +
      '</article>';
  }

  function fxCard(fx) {
    var usd = fx && fx.USDKRW;
    if (!usd) {
      return '<article class="card"><div class="card-head"><span class="card-name">원/달러</span></div><div class="empty">데이터 없음</div></article>';
    }
    var cls = dirClass(usd.change);
    var secondary = [];
    ['JPYKRW', 'EURKRW', 'CNYKRW', 'DXY'].forEach(function (k) {
      var x = fx[k];
      if (!x || !isNum(x.value)) return;
      var label = { JPYKRW: '엔/원', EURKRW: '유로/원', CNYKRW: '위안/원', DXY: '달러인덱스' }[k];
      secondary.push(label + ' ' + fmtNum(x.value, 2) + ' (' + fmtRate(x.changeRate) + ')');
    });
    var time = usd.tradedAt ? fmtTimeShort(usd.tradedAt) + ' 기준' : '';
    return '' +
      '<article class="card is-' + cls + '">' +
        '<div class="card-head"><span class="card-name">원/달러 환율</span><span class="card-sub">USD/KRW</span></div>' +
        '<div class="card-value">' + fmtNum(usd.value, 2) + '</div>' +
        '<div class="card-change ' + cls + '"><span class="chev">' + arrow(usd.change) + '</span>' + fmtNum(Math.abs(usd.change || 0), 2) + ' (' + fmtRate(usd.changeRate) + ')</div>' +
        '<div class="card-foot">' + (time ? '<span>' + esc(time) + '</span>' : '') + '<span>단위: 원</span></div>' +
        (secondary.length ? '<div class="card-fx-secondary">' + esc(secondary.join(' · ')) + '</div>' : '') +
      '</article>';
  }

  function renderSummary(data) {
    var idx = data.indices || {};
    var html = indexCard(idx.KOSPI) + indexCard(idx.KOSDAQ) + fxCard(data.fx || {});
    var el = $('#summary-cards');
    el.innerHTML = html;
    el.setAttribute('aria-busy', 'false');
  }

  // ---------- render: flows ----------
  var FLOW_GROUPS = [
    { key: 'foreign', label: '외국인' },
    { key: 'institution', label: '기관계' },
    { key: 'individual', label: '개인' }
  ];
  var BREAKDOWN = [
    { key: 'financial', label: '금융투자' },
    { key: 'insurance', label: '보험' },
    { key: 'private', label: '투신(사모)' },
    { key: 'bank', label: '은행' },
    { key: 'otherFinancial', label: '기타금융기관' },
    { key: 'pensionFund', label: '연기금등' },
    { key: 'otherCorporation', label: '기타법인' }
  ];

  function flowPanel(title, flow) {
    if (!flow) {
      return '<article class="panel flow-panel"><div class="panel-head"><h3>' + esc(title) + '</h3></div><div class="empty">수급 데이터 없음</div></article>';
    }
    var vals = FLOW_GROUPS.map(function (g) { return flow[g.key] || 0; });
    var maxAbs = Math.max.apply(null, vals.map(function (v) { return Math.abs(v); }).concat([1]));

    var bars = FLOW_GROUPS.map(function (g) {
      var v = flow[g.key] || 0;
      var pct = Math.min(50, Math.abs(v) / maxAbs * 50);
      var cls = v >= 0 ? 'pos' : 'neg';
      var d = dirClass(v);
      return '' +
        '<div class="flow-row">' +
          '<span class="flow-label">' + g.label + '</span>' +
          '<div class="flow-track" role="img" aria-label="' + g.label + ' 순매수 ' + fmtEok(v) + '">' +
            '<span class="flow-bar ' + cls + '" style="width:' + pct.toFixed(2) + '%"></span>' +
          '</div>' +
          '<span class="flow-val ' + d + '">' + fmtEok(v) + '</span>' +
        '</div>';
    }).join('');

    var bd = flow.breakdown || {};
    var bdHtml = BREAKDOWN.map(function (b) {
      var v = bd[b.key];
      return '<div class="breakdown-item"><span>' + b.label + '</span><span class="' + dirClass(v) + '">' + fmtEok(v) + '</span></div>';
    }).join('');

    return '' +
      '<article class="panel flow-panel">' +
        '<div class="panel-head"><h3>' + esc(title) + '</h3><span class="flow-date">' + esc(flow.date || '') + ' 기준</span></div>' +
        '<div class="flow-bars">' + bars + '</div>' +
        '<details class="flow-breakdown"><summary>기관계 세부 내역 보기</summary><div class="breakdown-list">' + bdHtml + '</div></details>' +
      '</article>';
  }

  function renderFlows(data) {
    var f = data.flows || {};
    $('#flows-grid').innerHTML = flowPanel('코스피 투자자별 순매수', f.KOSPI) + flowPanel('코스닥 투자자별 순매수', f.KOSDAQ);
    $('#flows-grid').setAttribute('aria-busy', 'false');
  }

  // ---------- render: stock tables ----------
  function nameCell(x, idx) {
    var rank = typeof idx === 'number' ? '<span class="rank-no">' + (idx + 1) + '</span>' : '';
    return '<td class="name">' + rank + esc(x.name || '-') + '<span class="code">' + esc(x.code || '') + (x.market ? ' · ' + esc(x.market) : '') + '</span></td>';
  }
  function rateCell(v) {
    return '<td class="' + dirClass(v) + '">' + fmtRate(v) + '</td>';
  }
  function table(headers, rowsHtml, emptyText) {
    if (!rowsHtml) return '<div class="empty">' + esc(emptyText || '데이터 없음') + '</div>';
    return '<table class="data"><thead><tr>' + headers.map(function (h) { return '<th>' + h + '</th>'; }).join('') + '</tr></thead><tbody>' + rowsHtml + '</tbody></table>';
  }

  function renderCapTable() {
    var st = state.data && state.data.stocks ? state.data.stocks : {};
    var list = (st.marketCapTop || {})[state.capMarket] || [];
    var rows = list.map(function (x, i) {
      return '<tr>' + nameCell(x, i) + '<td class="num-strong">' + fmtPrice(x.price) + '</td>' + rateCell(x.changeRate) +
        '<td>' + fmtCap(x.marketCap) + '</td><td>' + fmtPer(x.per) + '</td></tr>';
    }).join('');
    $('#cap-table').innerHTML = table(['종목', '현재가', '등락률', '시가총액', 'PER'], rows);
  }

  function renderStocks(data) {
    var st = data.stocks || {};

    renderCapTable();
    document.querySelectorAll('.seg-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.capMarket = btn.getAttribute('data-market') || 'KOSPI';
        document.querySelectorAll('.seg-btn').forEach(function (b) {
          var active = b === btn;
          b.classList.toggle('is-active', active);
          b.setAttribute('aria-selected', active ? 'true' : 'false');
        });
        renderCapTable();
      });
    });

    var tv = (st.tradingValueTop || []).map(function (x, i) {
      return '<tr>' + nameCell(x, i) + '<td class="num-strong">' + fmtPrice(x.price) + '</td>' + rateCell(x.changeRate) +
        '<td class="num-strong">' + fmtKrw(x.tradingValue) + '</td></tr>';
    }).join('');
    $('#tv-table').innerHTML = table(['종목', '현재가', '등락률', '거래대금'], tv);

    var div = (st.dividendTop || []).map(function (x, i) {
      return '<tr>' + nameCell(x, i) + '<td class="num-strong">' + (isNum(x.dividendRate) ? x.dividendRate.toFixed(2) + '%' : '-') + '</td>' +
        '<td>' + fmtPrice(x.price) + '</td>' + rateCell(x.changeRate) + '<td>' + fmtPer(x.per) + '</td></tr>';
    }).join('');
    $('#div-table').innerHTML = table(['종목', '배당수익률', '현재가', '등락률', 'PER'], div);

    var val = (st.valueTop || []).map(function (x, i) {
      return '<tr>' + nameCell(x, i) + '<td class="num-strong">' + fmtPbr(x.pbr) + '</td><td>' + fmtPer(x.per) + '</td>' +
        '<td>' + fmtPrice(x.price) + '</td>' + rateCell(x.changeRate) + '</tr>';
    }).join('');
    $('#value-table').innerHTML = table(['종목', 'PBR', 'PER', '현재가', '등락률'], val);

    var semi = (st.semiconductorTop || []).map(function (x, i) {
      return '<tr>' + nameCell(x, i) + '<td class="num-strong">' + fmtPrice(x.price) + '</td>' + rateCell(x.changeRate) +
        '<td>' + fmtCap(x.marketCap) + '</td><td>' + fmtPer(x.per) + '</td><td>' + fmtPbr(x.pbr) + '</td></tr>';
    }).join('');
    $('#semi-table').innerHTML = table(['종목', '현재가', '등락률', '시가총액', 'PER', 'PBR'], semi);
  }

  // ---------- render: history ----------
  function fetchJson(url) {
    return fetch(url, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }

  function renderHistory() {
    var section = $('#history-section');
    fetchJson('data/history/index.json').then(function (idx) {
      var dates = (idx && idx.dates || []).slice(0, 5);
      if (!dates.length) throw new Error('empty');
      return Promise.all(dates.map(function (d) {
        return fetchJson('data/history/' + d + '.json').catch(function () { return null; });
      }));
    }).then(function (items) {
      items = items.filter(Boolean);
      if (!items.length) throw new Error('empty');
      var rows = items.map(function (it) {
        var k = (it.flows || {}).KOSPI || {};
        var q = (it.flows || {}).KOSDAQ || {};
        function cell(v) { return '<td class="' + dirClass(v) + '">' + fmtEok(v) + '</td>'; }
        return '<tr><td class="name">' + esc(it.marketDate) + '</td>' +
          cell(k.foreign) + cell(k.institution) + cell(k.individual) +
          cell(q.foreign) + cell(q.institution) + cell(q.individual) + '</tr>';
      }).join('');
      var head = '<thead><tr><th rowspan="2">날짜</th><th colspan="3">코스피</th><th colspan="3">코스닥</th></tr>' +
        '<tr><th>외국인</th><th>기관계</th><th>개인</th><th>외국인</th><th>기관계</th><th>개인</th></tr></thead>';
      $('#history-table').innerHTML = '<table class="data history">' + head + '<tbody>' + rows + '</tbody></table>';
      section.hidden = false;
    }).catch(function () {
      section.hidden = true;
    });
  }

  // ---------- tabs ----------
  function applyFooterForTab() {
    var meta = state.tab === 'morning' ? state.morningMeta : state.closeMeta;
    if (!meta) return;
    if (meta.disclaimer) $('#disclaimer').textContent = meta.disclaimer;
    $('#sources').textContent = meta.sources && meta.sources.length ? '데이터 출처: ' + meta.sources.join(' · ') : '';
  }

  function activateTab(tab, updateHash) {
    state.tab = tab === 'morning' ? 'morning' : 'close';
    document.querySelectorAll('.tab-btn').forEach(function (b) {
      var on = b.getAttribute('data-tab') === state.tab;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    var pc = $('#panel-close'), pm = $('#panel-morning');
    if (pc) pc.hidden = state.tab !== 'close';
    if (pm) pm.hidden = state.tab !== 'morning';
    applyFooterForTab();
    if (updateHash) {
      try { history.replaceState(null, '', state.tab === 'morning' ? '#morning' : '#close'); } catch (e) {}
    }
  }

  function initTabs() {
    document.querySelectorAll('.tab-btn').forEach(function (b) {
      b.addEventListener('click', function () {
        activateTab(b.getAttribute('data-tab'), true);
        window.scrollTo({ top: 0, behavior: 'auto' });
      });
    });
    var initial = 'close';
    var hash = (location.hash || '').replace('#', '');
    if (hash === 'morning' || hash === 'close') {
      initial = hash;
    } else {
      // 개장 전(00:00~08:59 KST)에는 아침 브리프를 먼저 보여 준다.
      try {
        var hk = Number(new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Seoul', hour: '2-digit', hour12: false }).format(new Date())) % 24;
        if (hk < 9) initial = 'morning';
      } catch (e) {}
    }
    activateTab(initial, false);
  }

  // ---------- morning brief (data/morning.json) ----------
  function fmtSigned(v, digits) {
    if (!isNum(v)) return '-';
    var s = v > 0 ? '+' : (v < 0 ? '-' : '');
    return s + Math.abs(v).toLocaleString('ko-KR', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  }

  function amCardBase(name, sub, cls, valueText, changeHtml, footHtml) {
    return '' +
      '<article class="card is-' + cls + '">' +
        '<div class="card-head"><span class="card-name">' + esc(name) + '</span><span class="card-sub">' + esc(sub || '') + '</span></div>' +
        '<div class="card-value">' + valueText + '</div>' +
        '<div class="card-change ' + cls + '">' + changeHtml + '</div>' +
        (footHtml ? '<div class="card-foot">' + footHtml + '</div>' : '') +
      '</article>';
  }

  function amUsCard(x) {
    if (!x || !isNum(x.close)) {
      return '<article class="card"><div class="card-head"><span class="card-name">' + esc((x && x.name) || '지표') + '</span></div><div class="empty">데이터 없음</div></article>';
    }
    var cls = dirClass(x.changeRate);
    var chg = '<span class="chev">' + arrow(x.change) + '</span>' + fmtNum(Math.abs(x.change || 0), 2) + ' (' + fmtRate(x.changeRate) + ')';
    var foot = '<span>종가 <b>' + fmtNum(x.close, 2) + '</b></span>' +
      '<span>' + (x.sessionDate ? fmtTimeShortDate(x.sessionDate) + ' 마감' : esc(x.code || '')) + '</span>';
    return amCardBase(x.name, x.code, cls, fmtNum(x.close, 2), chg, foot);
  }

  function amFxCard(x) {
    if (!x || !isNum(x.close)) {
      return '<article class="card"><div class="card-head"><span class="card-name">원/달러 환율</span></div><div class="empty">데이터 없음</div></article>';
    }
    var cls = dirClass(x.changeRate);
    var chg = '<span class="chev">' + arrow(x.change) + '</span>' + fmtNum(Math.abs(x.change || 0), 2) + '원 (' + fmtRate(x.changeRate) + ')';
    var foot = (x.tradedAt ? '<span>' + fmtTimeShort(x.tradedAt) + ' 기준</span>' : '') + '<span>USD/KRW</span>';
    return amCardBase(x.name || '원/달러 환율', 'USD/KRW', cls, fmtNum(x.close, 2) + '원', chg, foot);
  }

  function amWtiCard(x) {
    if (!x || !isNum(x.close)) {
      return '<article class="card"><div class="card-head"><span class="card-name">WTI 유가</span></div><div class="empty">데이터 없음</div></article>';
    }
    var cls = dirClass(x.changeRate);
    var chg = '<span class="chev">' + arrow(x.change) + '</span>' + fmtNum(Math.abs(x.change || 0), 2) + ' (' + fmtRate(x.changeRate) + ')';
    var foot = '<span>배럴당 달러</span>' + (x.sessionDate ? '<span>' + fmtTimeShortDate(x.sessionDate) + ' 기준</span>' : '');
    return amCardBase(x.name || 'WTI 유가', x.symbol || 'CL=F', cls, '$' + fmtNum(x.close, 2), chg, foot);
  }

  function amRateCard(x) {
    if (!x || !isNum(x.close)) {
      return '<article class="card"><div class="card-head"><span class="card-name">미 국채 10년물</span></div><div class="empty">데이터 없음</div></article>';
    }
    var cls = dirClass(x.change);
    var bp = isNum(x.changeBp) ? x.changeBp : (x.change * 100);
    var chg = '<span class="chev">' + arrow(x.change) + '</span>' + fmtNum(Math.abs(bp || 0), 1) + 'bp (' + fmtRate(x.changeRate) + ')';
    var foot = '<span>만기수익률</span>' + (x.sessionDate ? '<span>' + fmtTimeShortDate(x.sessionDate) + ' 기준</span>' : '');
    return amCardBase(x.name || '미 국채 10년물', 'US 10Y', cls, fmtNum(x.close, 2) + '%', chg, foot);
  }

  function fmtTimeShortDate(dateStr) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr || '')) return String(dateStr || '-');
    return dateStr.slice(5).replace('-', '/');
  }

  function renderMorningSummary(m) {
    var sum = (m.summary || {});
    var lines = Array.isArray(sum.lines) ? sum.lines.slice() : [];
    var headline = sum.headline || lines.shift() || '';
    if (headline && lines[0] === headline) lines.shift();
    var dir = sum.usDirection || 'unknown';
    var toneCls = dir === 'up' ? 'up' : (dir === 'down' ? 'down' : 'flat');
    var toneText = sum.usDirectionText ? '미 증시 ' + sum.usDirectionText : '요약';
    var html = '<div class="summary-head">' +
      '<span class="tone-pill ' + toneCls + '">' + esc(toneText) + '</span>' +
      '<p class="summary-headline">' + esc(headline) + '</p>' +
      '</div>';
    if (lines.length) {
      html += '<ul class="summary-lines">' + lines.map(function (l) {
        return '<li>' + esc(l) + '</li>';
      }).join('') + '</ul>';
    }
    var el = $('#am-summary');
    el.innerHTML = html;
    el.setAttribute('aria-busy', 'false');
  }

  function renderMorningMacro(macro) {
    macro = macro || {};
    var html = amFxCard(macro.usdkrw) + amWtiCard(macro.wti) + amRateCard(macro.us10y);
    var el = $('#am-macro-cards');
    el.innerHTML = html;
    el.setAttribute('aria-busy', 'false');
  }

  function renderMorningUs(us) {
    us = us || {};
    var list = (us.indices || []).concat(us.stocks || []);
    var el = $('#am-us-cards');
    el.innerHTML = list.length ? list.map(amUsCard).join('') : '<article class="card"><div class="empty">미국 증시 데이터 없음</div></article>';
    el.setAttribute('aria-busy', 'false');
  }

  function renderMorningKr(list) {
    var el = $('#am-kr-table');
    var rows = (list || []).map(function (x) {
      return '<tr>' +
        '<td class="name">' + esc(x.name || '-') + '<span class="code">' + esc(x.code || '') + (x.market ? ' · ' + esc(x.market) : '') + '</span></td>' +
        '<td class="num-strong">' + fmtPrice(x.close) + '</td>' +
        '<td class="' + dirClass(x.change) + '">' + fmtSigned(x.change, 0) + '원</td>' +
        '<td class="' + dirClass(x.changeRate) + '">' + (isNum(x.changeRate) ? arrow(x.changeRate) + ' ' + Math.abs(x.changeRate).toFixed(2) + '%' : '-') + '</td>' +
        '</tr>';
    }).join('');
    el.innerHTML = table(['종목', '전일 종가', '전일 대비', '등락률'], rows, '국내 대장주 데이터 없음');
    el.setAttribute('aria-busy', 'false');
  }

  function renderMorning(m) {
    state.morning = m;
    state.morningMeta = { disclaimer: m.disclaimer, sources: m.sources || [] };
    $('#am-error').hidden = true;

    var parts = [];
    if (m.usSessionDate) parts.push('미국 ' + m.usSessionDate + ' (' + weekdayKR(m.usSessionDate) + ') 마감');
    $('#am-session').textContent = parts.length ? parts.join(' · ') : '기준일 -';
    $('#am-updated').textContent = '생성 ' + (m.generatedAtText || '-') + ' KST';
    if (m.krDate) $('#am-kr-note').textContent = '국내 ' + m.krDate + ' (' + weekdayKR(m.krDate) + ') 정규장 마감 기준';

    if (m.warnings && m.warnings.length) {
      var wb = $('#am-warning');
      wb.hidden = false;
      wb.textContent = '일부 데이터 수집 경고: ' + m.warnings.join(' | ');
    } else {
      $('#am-warning').hidden = true;
    }

    renderMorningSummary(m);
    renderMorningUs(m.us || {});
    renderMorningMacro(m.macro || {});
    renderMorningKr(m.krStocks || []);
    applyFooterForTab();
  }

  function loadMorning() {
    fetchJson('data/morning.json?t=' + Date.now()).then(function (m) {
      renderMorning(m);
    }).catch(function (err) {
      var banner = $('#am-error');
      banner.hidden = false;
      $('#am-updated').textContent = '불러오기 실패: ' + (err && err.message ? err.message : err);
      $('#am-summary').innerHTML = '<div class="empty">아침 브리프 데이터를 불러오지 못했습니다.</div>';
      $('#am-summary').setAttribute('aria-busy', 'false');
      ['#am-us-cards', '#am-macro-cards', '#am-kr-table'].forEach(function (sel) {
        var el = $(sel);
        if (el) { el.innerHTML = '<div class="empty">데이터를 불러오지 못했습니다.</div>'; el.setAttribute('aria-busy', 'false'); }
      });
    });
  }

  // ---------- load ----------
  function renderAll(data) {
    state.data = data;
    state.closeMeta = { disclaimer: data.disclaimer, sources: data.sources || [] };
    $('#error-banner').hidden = true;
    renderMeta(data);
    renderSummary(data);
    renderFlows(data);
    renderStocks(data);
    renderHistory();
    applyFooterForTab();
  }

  function load() {
    fetchJson('data/latest.json?t=' + Date.now()).then(function (data) {
      renderAll(data);
    }).catch(function (err) {
      var banner = $('#error-banner');
      banner.hidden = false;
      $('#updated-at').textContent = '불러오기 실패: ' + (err && err.message ? err.message : err);
      ['#summary-cards', '#flows-grid'].forEach(function (sel) {
        var el = $(sel);
        if (el) { el.innerHTML = '<div class="panel"><div class="empty">데이터를 불러오지 못했습니다.</div></div>'; el.setAttribute('aria-busy', 'false'); }
      });
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initTheme();
    initTabs();
    var retry = $('#retry-btn');
    if (retry) retry.addEventListener('click', load);
    var amRetry = $('#am-retry-btn');
    if (amRetry) amRetry.addEventListener('click', loadMorning);
    load();
    loadMorning();
  });
})();

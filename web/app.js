let allNewsCache = [];
let watchlistSymbols = [];
let currentNewsFilter = 'ALL';
let currentRegionFilter = 'ALL';

function switchMobileTab(secId, btnEl) {
  document.querySelectorAll('.panel-sec').forEach(s => s.classList.remove('mobile-active'));
  document.querySelectorAll('.m-tab').forEach(b => b.classList.remove('active'));
  const target = document.getElementById(secId);
  if (target) target.classList.add('mobile-active');
  if (btnEl) btnEl.classList.add('active');
}

function formatMarkdown(text) {
  if (!text) return '';
  let safe = text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  return safe
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/^\s*[\*\-]\s+/gm, '• ')
    .replace(/\n/g, '<br>');
}

function buildSparklineSVG(points, isUp) {
  if (!points || points.length < 2) return '';
  const w = 52, h = 18;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = (max - min) || 1;
  const coords = points.map((val, idx) => {
    const x = (idx / (points.length - 1)) * w;
    const y = h - 2 - ((val - min) / span) * (h - 4);
    return x.toFixed(1) + ',' + y.toFixed(1);
  }).join(' ');
  const stroke = isUp ? '#10b981' : '#ef4444';
  return '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '" style="overflow:visible;">' +
    '<polyline fill="none" stroke="' + stroke + '" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" points="' + coords + '" />' +
  '</svg>';
}

function getCountdownText(isOpen, dayName, minsNow, openMins, closeMins) {
  if (dayName === 'Sat' || dayName === 'Sun') return '(Weekend)';
  if (isOpen) {
    const diff = closeMins - minsNow;
    return '(Tutup ' + Math.floor(diff / 60) + 'j ' + (diff % 60) + 'm)';
  }
  if (minsNow < openMins) {
    const diff = openMins - minsNow;
    return '(Buka ' + Math.floor(diff / 60) + 'j ' + (diff % 60) + 'm)';
  }
  return '(Besok)';
}

function updateWorldClocks() {
  const now = new Date();

  document.getElementById('clock-wib').innerText = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  }).format(now);

  const jktParts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Jakarta', weekday: 'short', hour: 'numeric', minute: 'numeric', hour12: false
  }).formatToParts(now);
  const jktDay = jktParts.find(p => p.type === 'weekday').value;
  const jktMins = parseInt(jktParts.find(p => p.type === 'hour').value) * 60 + parseInt(jktParts.find(p => p.type === 'minute').value);
  const isIdxOpen = (jktDay !== 'Sat' && jktDay !== 'Sun') && jktMins >= 540 && jktMins <= 960;

  document.getElementById('dot-idx').className = 'mkt-dot ' + (isIdxOpen ? 'dot-open' : 'dot-closed');
  const idxSt = document.getElementById('status-idx');
  idxSt.innerText = isIdxOpen ? 'OPEN' : 'CLOSED';
  idxSt.style.color = isIdxOpen ? '#10b981' : '#ef4444';
  document.getElementById('cd-idx').innerText = getCountdownText(isIdxOpen, jktDay, jktMins, 540, 960);

  document.getElementById('clock-nyc').innerText = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  }).format(now);

  const nycParts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', weekday: 'short', hour: 'numeric', minute: 'numeric', hour12: false
  }).formatToParts(now);
  const nycDay = nycParts.find(p => p.type === 'weekday').value;
  const nycMins = parseInt(nycParts.find(p => p.type === 'hour').value) * 60 + parseInt(nycParts.find(p => p.type === 'minute').value);
  const isUsOpen = (nycDay !== 'Sat' && nycDay !== 'Sun') && nycMins >= 570 && nycMins <= 960;

  document.getElementById('dot-us').className = 'mkt-dot ' + (isUsOpen ? 'dot-open' : 'dot-closed');
  const usSt = document.getElementById('status-us');
  usSt.innerText = isUsOpen ? 'OPEN' : 'CLOSED';
  usSt.style.color = isUsOpen ? '#10b981' : '#ef4444';
  document.getElementById('cd-us').innerText = getCountdownText(isUsOpen, nycDay, nycMins, 570, 960);
}

setInterval(updateWorldClocks, 1000);
updateWorldClocks();

function parseWibMinutes(wibStr) {
  const m = (wibStr || '').match(/(\d{1,2}):(\d{2})/);
  if (!m) return 0;
  return parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
}

function getRelativeTimeLabel(wibStr) {
  const artMins = parseWibMinutes(wibStr);
  if (!artMins) return '';
  const nowParts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'Asia/Jakarta', hour: 'numeric', minute: 'numeric', hour12: false
  }).formatToParts(new Date());
  const nowMins = parseInt(nowParts.find(p => p.type === 'hour').value) * 60 + parseInt(nowParts.find(p => p.type === 'minute').value);
  let diff = nowMins - artMins;
  if (diff < 0) diff += 1440;
  if (diff < 1) return 'Baru saja';
  if (diff < 60) return diff + ' mnt lalu';
  return Math.floor(diff / 60) + 'j ' + (diff % 60) + 'm lalu';
}
function updateSentimentSummaryAndSectors() {
  let bull = 0, bear = 0, neut = 0;
  const sectors = new Set();

  allNewsCache.forEach(n => {
    const s = (n.sentiment || '').toUpperCase();
    if (s === 'BULLISH') bull++;
    else if (s === 'BEARISH') bear++;
    else neut++;
    if (n.sector) sectors.add(n.sector);
  });

  const sumEl = document.getElementById('sentiment-summary');
  if (sumEl) {
    sumEl.innerHTML =
      '<span>SENTIMEN:</span> ' +
      '<strong class="up-txt">' + bull + ' BULLISH</strong> • ' +
      '<strong class="down-txt">' + bear + ' BEARISH</strong> • ' +
      '<strong style="color:#94a3b8;">' + neut + ' NETRAL</strong>';
  }

  const sel = document.getElementById('sector-filter');
  if (sel) {
    const prevVal = sel.value;
    sel.innerHTML = '<option value="ALL">Semua Sektor</option>' +
      Array.from(sectors).map(sec => '<option value="' + sec + '">' + sec + '</option>').join('');
    if (Array.from(sectors).includes(prevVal)) sel.value = prevVal;
  }
}

function setRegionFilter(regionType, btnEl) {
  currentRegionFilter = regionType;
  document.querySelectorAll('.r-btn').forEach(b => b.classList.remove('active'));
  if (btnEl) btnEl.classList.add('active');
  renderNewsList();
}

function setNewsFilter(filterType, btnEl) {
  currentNewsFilter = filterType;
  document.querySelectorAll('.s-btn').forEach(b => b.classList.remove('active'));
  if (btnEl) btnEl.classList.add('active');
  renderNewsList();
}

function getSortedFilteredNews() {
  const query = (document.getElementById('news-search')?.value || '').toLowerCase().trim();
  const sectorVal = document.getElementById('sector-filter')?.value || 'ALL';

  let filtered = allNewsCache.filter(n => {
    const reg = (n.region || 'ID').toUpperCase();
    const matchReg = currentRegionFilter === 'ALL' || reg === currentRegionFilter;
    const matchSent = currentNewsFilter === 'ALL' || n.sentiment.toUpperCase() === currentNewsFilter;
    const matchSec = sectorVal === 'ALL' || n.sector === sectorVal;
    const matchQuery = !query || n.title.toLowerCase().includes(query) || n.summary_points.toLowerCase().includes(query);
    return matchReg && matchSent && matchSec && matchQuery;
  });

  filtered.sort((a, b) => (b.id || 0) - (a.id || 0));
  return filtered;
}

function renderNewsList() {
  const newsEl = document.getElementById('news-container');
  const filtered = getSortedFilteredNews();

  if (!filtered || filtered.length === 0) {
    newsEl.innerHTML = '<div style="padding:20px; text-align:center; color:#777; font-size:12px;" class="mono">Tidak ada berita untuk filter ' + currentRegionFilter + ' / ' + currentNewsFilter + '.</div>';
    return;
  }

  newsEl.innerHTML = filtered.map((n, idx) => {
    const points = n.summary_points.split(' | ').map(p => '<li>' + formatMarkdown(p) + '</li>').join('');
    const sentUp = n.sentiment.toUpperCase();
    const sentCls = sentUp === 'BULLISH' ? 'sent-bull' : sentUp === 'BEARISH' ? 'sent-bear' : 'sent-neut';
    const relTime = getRelativeTimeLabel(n.published_wib);
    const reg = (n.region || 'ID').toUpperCase();
    const regBadge = reg === 'GLOBAL'
      ? '<span style="background:rgba(255,77,148,0.18); color:#ff4d94; padding:1px 5px; border-radius:3px; margin-right:5px;">GLOBAL</span>'
      : '<span style="background:rgba(255,255,255,0.12); color:#ffffff; padding:1px 5px; border-radius:3px; margin-right:5px;">ID</span>';

    const fullText = (n.title + ' ' + n.summary_points).toUpperCase();
    const matchedTickers = watchlistSymbols.filter(sym => new RegExp('\\b' + sym + '\\b').test(fullText));
    const tickerBadges = matchedTickers.map(sym => '<span class="ticker-tag">★ ' + sym + '</span>').join('');
    const cardCls = matchedTickers.length > 0 ? 'news-card wl-hit' : 'news-card';

    return '<article class="' + cardCls + '">' +
      '<div class="news-meta mono">' +
        '<span>' + regBadge + '<strong style="color:#ff4d94;">' + n.source + '</strong> • ' + n.published_wib +
        ' <span style="color:#848496; margin-left:4px;">(' + relTime + ')</span></span>' +
        '<span class="sent-badge ' + sentCls + '">' + sentUp + '</span>' +
      '</div>' +
      '<a href="' + n.link + '" target="_blank" class="news-title">' + n.title + '</a>' +
      '<ul class="news-pts">' + points + '</ul>' +
      '<div class="news-foot mono">' +
        '<div style="display:flex; gap:5px; flex-wrap:wrap; align-items:center;">' +
          '<span class="sector-pill">' + n.sector + '</span>' + tickerBadges +
        '</div>' +
        '<button class="btn-analyze mono" onclick="analyzeNewsByIndex(' + idx + ')">⚡ ANALISA</button>' +
      '</div>' +
    '</article>';
  }).join('');
}

function analyzeNewsByIndex(idx) {
  const filtered = getSortedFilteredNews();
  const item = filtered[idx];
  if (item) {
    if (window.innerWidth <= 960) {
      const chatTab = document.querySelectorAll('.m-tab')[2];
      switchMobileTab('sec-chat', chatTab);
    }
    askQuick('Bedah dampak berita ini terhadap pasar saham & ekonomi Indonesia: "' + item.title + '"');
  }
}

async function loadDashboard() {
  try {
    const res = await fetch('/api/dashboard');
    const data = await res.json();

    if (data.market && data.market.sp500) {
      const sp = data.market.sp500;
      const cls = sp.pct >= 0 ? 'up-txt' : 'down-txt';
      const sign = sp.pct > 0 ? '+' : '';
      document.getElementById('sp500-val').innerHTML =
        sp.price.toLocaleString() + ' <span class="' + cls + '">(' + sign + sp.pct + '%)</span>';
    }
    if (data.market && data.market.ihsg) {
      const m = data.market.ihsg;
      const cls = m.pct >= 0 ? 'up-txt' : 'down-txt';
      const sign = m.pct > 0 ? '+' : '';
      document.getElementById('ihsg-val').innerHTML =
        m.price.toLocaleString() + ' <span class="' + cls + '">(' + sign + m.pct + '%)</span>';
    }
    if (data.market && data.market.usdidr) {
      document.getElementById('usd-val').innerText =
        'Rp ' + Math.round(data.market.usdidr.price).toLocaleString();
    }
    if (data.market && data.market.gold) {
      document.getElementById('gold-val').innerText =
        '$' + data.market.gold.price.toLocaleString();
    }
    if (data.market && data.market.updated_at) {
      document.getElementById('last-sync').innerText = 'SYNC ' + data.market.updated_at;
    }

    const wlEl = document.getElementById('watchlist-container');
    if (data.watchlist && data.watchlist.length > 0) {
      watchlistSymbols = data.watchlist.map(q => q.symbol.replace('.US', '').toUpperCase());
      wlEl.innerHTML = data.watchlist.map(q => {
        const isUp = q.pct >= 0;
        const tagCls = isUp ? 'tag-up' : 'tag-down';
        const sign = q.pct > 0 ? '+' : '';
        const spark = buildSparklineSVG(q.sparkline, isUp);
        const priceTxt = q.currency === 'USD'
          ? '$' + q.price.toLocaleString(undefined, {minimumFractionDigits: 2, maximumFractionDigits: 2})
          : 'Rp ' + q.price.toLocaleString();
        return '<div class="wl-item" onclick="inspectStock(\'' + q.symbol + '\')" title="Klik untuk bedah saham ' + q.symbol + '">' +
          '<div>' +
            '<div style="font-weight:bold; color:#fff;">' + q.symbol + ' <span style="font-size:10px; color:#ff4d94;">▸</span></div>' +
            '<div style="font-size:11px; color:#848496; margin-top:2px;">' + priceTxt + '</div>' +
          '</div>' +
          '<div style="display:flex; align-items:center; gap:8px;">' +
            spark +
            '<span class="' + tagCls + '">' + sign + q.pct + '%</span>' +
            '<button onclick="event.stopPropagation(); removeWatch(\'' + q.symbol + '\')" class="btn-del">×</button>' +
          '</div>' +
        '</div>';
      }).join('');
    }

    if (data.news) {
      allNewsCache = data.news;
      updateSentimentSummaryAndSectors();
      renderNewsList();
    }
  } catch (err) {
    console.error("Dashboard sync error:", err);
  }
}

function askQuick(questionText) {
  const input = document.getElementById('chat-input');
  input.value = questionText;
  sendChat();
}

async function inspectStock(symbol) {
  if (window.innerWidth <= 960) {
    const chatTab = document.querySelectorAll('.m-tab')[2];
    switchMobileTab('sec-chat', chatTab);
  }
  const box = document.getElementById('chat-box');

  const userDiv = document.createElement('div');
  userDiv.className = 'chat-msg msg-user';
  userDiv.innerHTML = '<div class="mono" style="font-size:10px; color:#848496; margin-bottom:4px;">BEDAH EMITEN</div>' +
                      '<div class="chat-body">Analisa saham <strong>' + symbol + '</strong></div>';
  box.appendChild(userDiv);

  const remiDiv = document.createElement('div');
  remiDiv.className = 'chat-msg msg-remi';
  remiDiv.innerHTML = '<div class="mono pink" style="font-size:10px; margin-bottom:4px;">REMI ANALYST</div>' +
                      '<div class="mono" style="font-size:11px; color:#848496;">Menarik data 5D & berita ' + symbol + '...</div>';
  box.appendChild(remiDiv);
  box.scrollTop = box.scrollHeight;

  const res = await fetch('/api/stock/' + symbol);
  const data = await res.json();
  document.getElementById('active-model-badge').innerText = data.model.toUpperCase();

  remiDiv.innerHTML = '<div class="mono pink" style="font-size:10px; margin-bottom:6px;">REMI BRIEFING // ' + symbol + ' (' + data.model + ')</div>' +
                      '<div class="chat-body">' + formatMarkdown(data.briefing) + '</div>';
  box.scrollTop = box.scrollHeight;
}

async function addWatch() {
  const input = document.getElementById('watch-input');
  if (!input.value.trim()) return;
  await fetch('/api/watchlist/add', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ symbol: input.value })
  });
  input.value = '';
  loadDashboard();
}

async function removeWatch(symbol) {
  await fetch('/api/watchlist/remove', {
    method: 'POST',
headers: { 'Content-Type': 'application/json' },
body: JSON.stringify({ symbol })
});
loadDashboard();
}
async function sendChat() {
const input = document.getElementById('chat-input');
const msg = input.value.trim();
if (!msg) return;
const box = document.getElementById('chat-box');
const userDiv = document.createElement('div');
userDiv.className = 'chat-msg msg-user';
userDiv.innerHTML = 'KAMU' +
'' + formatMarkdown(msg) + '';
box.appendChild(userDiv);
const remiDiv = document.createElement('div');
remiDiv.className = 'chat-msg msg-remi';
remiDiv.innerHTML = 'REMI' +
'Berpikir...';
box.appendChild(remiDiv);
input.value = '';
box.scrollTop = box.scrollHeight;
const res = await fetch('/api/chat', {
method: 'POST',
headers: { 'Content-Type': 'application/json' },
body: JSON.stringify({ message: msg })
});
const data = await res.json();
document.getElementById('active-model-badge').innerText = data.model.toUpperCase();
remiDiv.innerHTML = 'REMI // ' + data.model + '' +
'' + formatMarkdown(data.reply) + '';
box.scrollTop = box.scrollHeight;
}
loadDashboard();
setInterval(loadDashboard, 15000);
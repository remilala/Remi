const $ = (id) => document.getElementById(id);
const REFRESH_MS = 15000;

let allNews = [];
let watchSymbols = [];
let newestId = null;     // id berita terbaru yang sudah pernah tampil
let lastNewsHtml = '';
let sectorKey = '';
let loading = false;
const filters = { region: 'ALL', sentiment: 'ALL' };
const PAGE = 40;
let newsLimit = PAGE;
let newsTotal = 0;
let newsCounts = { BULLISH: 0, NETRAL: 0, BEARISH: 0 };
let newsSectors = [];
let newsRequest = 0;     // abaikan jawaban lama jika filter sudah berganti
let locked = true;       // diperbarui dari server
let password = null;     // hanya di memori: tidak pernah disimpan di perangkat

/* ---------- Util ---------- */
// Semua teks dari RSS / AI / user WAJIB lewat sini (cegah XSS)
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const safeUrl = (url) => /^https?:\/\//i.test(url || '') ? esc(url) : '';

function formatMarkdown(text) {
  return esc(text)
    .replace(/^#{1,4}\s*(.+)$/gm, '<strong>$1</strong>')
    .replace(/^\s*[*-]\s+/gm, '• ')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(?!\s)([^*\n]+?)\*/g, '<em>$1</em>')
    .replace(/\n/g, '<br>');
}

const num = (v, digits = 2) => v.toLocaleString('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: digits });
const money = (v, currency) => currency === 'USD'
  ? '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  : 'Rp ' + num(v, 0);
const signed = (v) => (v > 0 ? '+' : '') + num(v) + '%';

async function api(url, body) {
  const headers = {};
  if (password !== null) headers['X-Remi-Password'] = encodeURIComponent(password);
  const options = { headers };
  if (body) {
    options.method = 'POST';
    headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) password = null;
    throw new Error(typeof data.detail === 'string' ? data.detail : 'Server error (' + res.status + ')');
  }
  return data;
}

function sparkline(points, isUp, w = 60, h = 22, area = false) {
  if (!points || points.length < 2) return '<svg width="' + w + '" height="' + h + '"></svg>';
  const min = Math.min(...points), max = Math.max(...points), span = (max - min) || 1;
  const coords = points.map((v, i) =>
    ((i / (points.length - 1)) * w).toFixed(1) + ',' + (h - 2 - ((v - min) / span) * (h - 4)).toFixed(1)).join(' ');
  const color = isUp ? '#10b981' : '#ef4444';
  const fill = area ? '<polygon fill="' + color + '" opacity="0.12" points="0,' + h + ' ' + coords + ' ' + w + ',' + h + '"/>' : '';
  return '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none" aria-hidden="true">' +
    fill + '<polyline fill="none" stroke="' + color + '" stroke-width="1.6" vector-effect="non-scaling-stroke" points="' + coords + '"/></svg>';
}

/* ---------- Jam bursa (hari libur nasional tidak diperhitungkan) ---------- */
function zoneNow(timeZone) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone, weekday: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'
  }).formatToParts(new Date()).map(p => [p.type, p.value]));
  return {
    day: parts.weekday,
    mins: Number(parts.hour) * 60 + Number(parts.minute),
    text: parts.hour + ':' + parts.minute + ':' + parts.second
  };
}

const duration = (m) => Math.floor(m / 60) + 'j ' + (m % 60) + 'm';

function marketState(now, sessions) {
  if (now.day === 'Sat' || now.day === 'Sun') return { cls: 'closed', label: 'TUTUP', note: 'akhir pekan' };
  for (let i = 0; i < sessions.length; i++) {
    const [open, close] = sessions[i];
    if (now.mins < open) {
      return i === 0
        ? { cls: 'closed', label: 'TUTUP', note: 'buka ' + duration(open - now.mins) }
        : { cls: 'break', label: 'ISTIRAHAT', note: 'lanjut ' + duration(open - now.mins) };
    }
    if (now.mins < close) return { cls: 'open', label: 'BUKA', note: 'sisa ' + duration(close - now.mins) };
  }
  return { cls: 'closed', label: 'TUTUP', note: '' };
}

function idxSessions(day) {
  // Jumat: istirahat siang lebih panjang
  return day === 'Fri' ? [[540, 690], [840, 950]] : [[540, 720], [810, 950]];
}

function paintClock(key, clockId, now, state) {
  $(clockId).textContent = now.text;
  $('dot-' + key).className = 'mkt-dot dot-' + state.cls;
  $('status-' + key).textContent = state.label;
  $('cd-' + key).textContent = state.note;
}

function updateClocks() {
  const jkt = zoneNow('Asia/Jakarta'), nyc = zoneNow('America/New_York');
  paintClock('idx', 'clock-wib', jkt, marketState(jkt, idxSessions(jkt.day)));
  paintClock('us', 'clock-nyc', nyc, marketState(nyc, [[570, 960]]));
}

/* ---------- Ticker & watchlist ---------- */
let lastMarket = {};
let btcLive = null;      // { price, pct, at } dari Coinbase

function renderTicker(market) {
  lastMarket = market;
  const items = [['ihsg', 'IHSG', ''], ['usdidr', 'USD/IDR', 'Rp '], ['sp500', 'S&P 500', ''],
                 ['nasdaq', 'NASDAQ', ''], ['gold', 'XAU', '$', 'Au', 'Emas berjangka COMEX (GC=F), bukan harga spot'],
                 ['btc', 'BTC', '$', '₿', 'Bitcoin (USD)']];
  $('ticker').innerHTML = items.map(([key, label, prefix, icon, hint]) => {
    const live = key === 'btc' && btcLive && Date.now() - btcLive.at < 30000;
    const d = live ? btcLive : market[key];
    const value = d
      ? prefix + num(d.price, key === 'usdidr' ? 0 : 2) +
        '<span class="tick-pct ' + (d.pct >= 0 ? 'up-txt' : 'down-txt') + '">' + signed(Math.round(d.pct * 100) / 100) + '</span>'
      : '—';
    const badge = icon ? '<i class="coin coin-' + key + '" aria-hidden="true">' + icon + '</i>' : '';
    return '<div class="tick"' + (hint ? ' title="' + esc(hint) + '"' : '') + '><span class="tick-lbl">' + badge + esc(label) +
      (live ? '<span class="live">LIVE</span>' : '') + '</span><span class="tick-val">' + value + '</span></div>';
  }).join('');
}

// Harga BTC realtime. Jika tersambung gagal / terblokir, ticker memakai data server (tanpa label LIVE).
function connectBtc() {
  const socket = new WebSocket('wss://ws-feed.exchange.coinbase.com');
  socket.onopen = () => socket.send(JSON.stringify(
    { type: 'subscribe', product_ids: ['BTC-USD'], channels: ['ticker'] }));
  socket.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    const price = Number(msg.price), open = Number(msg.open_24h);
    if (msg.type !== 'ticker' || !price || !open) return;
    btcLive = { price, pct: (price - open) / open * 100, at: Date.now() };  // perubahan 24 jam
  };
  socket.onclose = () => setTimeout(connectBtc, 5000);
}

function renderWatchlist(list) {
  watchSymbols = list.map(q => q.symbol.replace('.US', ''));
  if (!list.length) {
    $('watchlist-container').innerHTML = '<div class="empty">Watchlist kosong.<br>Tambahkan kode saham di atas.</div>';
    return;
  }
  $('watchlist-container').innerHTML = list.map(q => {
    const hasData = q.price !== null;
    const up = q.pct >= 0;
    const sym = esc(q.symbol);
    return '<div class="wl-item">' +
      '<button class="wl-open" data-stock="' + sym + '" title="Bedah saham ' + sym + '">' +
        '<span><span class="wl-sym">' + sym + '</span><span class="wl-price">' + (hasData ? money(q.price, q.currency) : 'data n/a') + '</span></span>' +
        sparkline(q.sparkline, up) +
        (hasData ? '<span class="tag ' + (up ? 'tag-up' : 'tag-down') + '">' + signed(q.pct) + '</span>' : '<span></span>') +
      '</button>' +
      '<button class="btn-del" data-remove="' + sym + '" aria-label="Hapus ' + sym + '">×</button>' +
    '</div>';
  }).join('');
}

/* ---------- Berita ---------- */
const sentimentOf = (n) => {
  const s = (n.sentiment || '').toUpperCase();
  return s === 'BULLISH' || s === 'BEARISH' ? s : 'NETRAL';
};

function relativeTime(n) {
  const then = Date.parse(n.published_at || '');
  if (!then) return '';
  const mins = Math.max(0, Math.floor((Date.now() - then) / 60000));
  if (mins < 1) return 'baru saja';
  if (mins < 60) return mins + ' mnt lalu';
  if (mins < 1440) return Math.floor(mins / 60) + ' jam lalu';
  return Math.floor(mins / 1440) + ' hari lalu';
}

function updateSummary() {
  const count = newsCounts;
  const total = count.BULLISH + count.NETRAL + count.BEARISH || 1;
  [['bull', 'BULLISH'], ['neut', 'NETRAL'], ['bear', 'BEARISH']].forEach(([id, key]) => {
    $('m-' + id).style.width = (count[key] / total * 100) + '%';
    $('n-' + id).textContent = count[key];
  });

  // Dropdown hanya dibangun ulang jika daftar sektor berubah (agar tidak menutup sendiri)
  const sectors = newsSectors;
  if (sectors.join('|') === sectorKey) return;
  sectorKey = sectors.join('|');
  const select = $('sector-filter');
  const previous = select.value;
  select.innerHTML = '<option value="ALL">Semua Sektor</option>' +
    sectors.map(s => '<option value="' + esc(s) + '">' + esc(s) + '</option>').join('');
  if (sectors.includes(previous)) select.value = previous;
}

function newsCard(n, isNew) {
  const text = ((n.title || '') + ' ' + (n.summary_points || '')).toUpperCase();
  const hits = watchSymbols.filter(s => new RegExp('\\b' + s.replace(/[.\-]/g, '\\$&') + '\\b').test(text));
  const sentiment = sentimentOf(n);
  const sentCls = { BULLISH: 'sent-bull', BEARISH: 'sent-bear', NETRAL: 'sent-neut' }[sentiment];
  const region = ['ASIA', 'EROPA', 'AMERIKA', 'GLOBAL'].includes(n.region) ? n.region : 'ID';
  const url = safeUrl(n.link);
  const title = url
    ? '<a class="news-title" href="' + url + '" target="_blank" rel="noopener noreferrer">' + esc(n.title) + '</a>'
    : '<div class="news-title">' + esc(n.title) + '</div>';
  const points = (n.summary_points || '').split(' | ').filter(Boolean)
    .map(p => '<li>' + formatMarkdown(p) + '</li>').join('');
  const age = relativeTime(n);

  return '<article class="news-card' + (hits.length ? ' wl-hit' : '') + (isNew ? ' is-new' : '') + '">' +
    '<div class="news-meta mono">' +
      '<span><span class="region ' + region.toLowerCase() + '">' + region + '</span>' +
        '<strong>' + esc(n.source) + '</strong> • ' + esc(n.published_wib) + (age ? ' (' + age + ')' : '') + '</span>' +
      '<span class="sent-badge ' + sentCls + '">' + sentiment + '</span>' +
    '</div>' + title +
    '<ul class="news-pts">' + points + '</ul>' +
    '<div class="news-foot mono"><div class="tags">' +
      '<span class="sector-pill">' + esc(n.sector) + '</span>' +
      hits.map(s => '<span class="ticker-tag">★ ' + esc(s) + '</span>').join('') +
    '</div><button class="btn-analyze" data-analyze="' + Number(n.id) + '">⚡ ANALISA</button></div>' +
  '</article>';
}

function renderNews(previousNewest = null) {
  $('news-count').textContent = newsTotal ? '· ' + newsTotal : '';
  let html = allNews.length
    ? allNews.map(n => newsCard(n, previousNewest !== null && n.id > previousNewest)).join('')
    : '<div class="empty mono">Belum ada berita untuk filter ini.</div>';
  if (newsTotal > allNews.length && newsLimit < 400) {
    html += '<button class="more mono" data-more="1">MUAT LEBIH BANYAK</button>';
  }
  if (html === lastNewsHtml) return;  // hindari kedip & posisi scroll berubah
  lastNewsHtml = html;
  $('news-container').innerHTML = html;
}

async function loadNews() {
  const ticket = ++newsRequest;
  const params = new URLSearchParams({
    ...filters, sector: $('sector-filter').value, topic: $('topic-filter').value,
    q: $('news-search').value.trim(), limit: newsLimit
  });
  try {
    const data = await api('/api/news?' + params);
    if (ticket !== newsRequest) return;
    const previous = newestId;
    allNews = data.items;
    newsTotal = data.total;
    newsCounts = data.counts;
    newsSectors = data.sectors;
    newestId = allNews.reduce((max, n) => Math.max(max, n.id), previous || 0);
    updateSummary();
    renderNews(previous);
  } catch (err) {
    console.error('News error:', err);
  }
}

function resetNews() {
  newsLimit = PAGE;
  newestId = null;
  $('news-container').scrollTop = 0;
  loadNews();
}

async function showSources() {
  const box = $('source-list');
  box.textContent = 'Memuat...';
  $('source-dialog').showModal();
  try {
    const { sources } = await api('/api/sources');
    box.innerHTML = sources.length ? sources.map(s => {
      const fresh = !s.error && s.newest_minutes !== null && s.newest_minutes < 1440;
      const dot = s.error ? 'dot-closed' : fresh ? 'dot-open' : 'dot-break';
      const note = s.error ? 'gagal: ' + s.error
        : s.newest_minutes === null ? 'tanpa tanggal'
        : 'terbaru ' + (s.newest_minutes < 60 ? s.newest_minutes + ' mnt' : Math.round(s.newest_minutes / 60) + ' jam') + ' lalu';
      return '<div class="source-row"><span class="mkt-dot ' + dot + '"></span><span>' +
        esc(s.source) + ' <small>' + esc(s.region) + '</small></span><small>' + esc(note) + '</small></div>';
    }).join('') : 'Radar belum melakukan sapuan pertama.';
  } catch (err) {
    box.textContent = 'Gagal: ' + err.message;
  }
}

/* ---------- Sinkronisasi ---------- */
async function loadDashboard() {
  if (loading) return;
  loading = true;
  try {
    const data = await api('/api/dashboard');
    locked = data.locked !== false;
    renderTicker(data.market || {});
    renderWatchlist(data.watchlist || []);
    await loadNews();
    $('sync-dot').className = 'mkt-dot dot-open';
    $('last-sync').textContent = 'SYNC ' + (data.market?.updated_at || '');
  } catch (err) {
    console.error('Dashboard sync error:', err);
    $('sync-dot').className = 'mkt-dot dot-closed';
    $('last-sync').textContent = 'Koneksi terputus, mencoba lagi...';
  } finally {
    loading = false;
  }
}

/* ---------- Console ---------- */
function switchTab(id) {
  document.querySelectorAll('.panel-sec').forEach(s => s.classList.toggle('mobile-active', s.id === id));
  document.querySelectorAll('.m-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === id));
}

function addMessage(kind, label, bodyHtml) {
  const div = document.createElement('div');
  div.className = 'chat-msg ' + (kind === 'user' ? 'msg-user' : 'msg-remi');
  div.innerHTML = '<div class="msg-label mono' + (kind === 'user' ? '' : ' pink') + '">' + esc(label) + '</div>' +
                  '<div class="chat-body">' + bodyHtml + '</div>';
  $('chat-box').appendChild(div);
  $('chat-box').scrollTop = $('chat-box').scrollHeight;
  return div;
}

/* ---------- Kunci analis ---------- */
let pendingUnlock = null;

function ensureUnlocked() {
  if (!locked || password !== null) return Promise.resolve(true);
  if (pendingUnlock) return Promise.resolve(false);
  $('lock-input').value = '';
  $('lock-error').textContent = '';
  $('lock-dialog').showModal();
  return new Promise(resolve => { pendingUnlock = resolve; });
}

function finishUnlock(ok) {
  const resolve = pendingUnlock;
  pendingUnlock = null;
  $('lock-input').value = '';
  if ($('lock-dialog').open) $('lock-dialog').close();
  if (resolve) resolve(ok);
}

// Keluar dari web / aplikasi = terkunci lagi
function lockAnalyst() {
  password = null;
  if (pendingUnlock) finishUnlock(false);
}

$('lock-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  password = $('lock-input').value;
  try {
    await api('/api/unlock', {});
    finishUnlock(true);
  } catch (err) {
    password = null;
    $('lock-error').textContent = err.message;
  }
});
$('fb-cancel').addEventListener('click', () => $('fb-dialog').close());
$('fb-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const status = $('fb-status'), send = $('fb-send');
  send.disabled = true;
  status.style.color = '';
  status.textContent = '';
  try {
    await api('/api/feedback', {
      kind: $('fb-kind').value, message: $('fb-message').value.trim(),
      contact: $('fb-contact').value.trim(), website: $('fb-website').value
    });
    $('fb-message').value = '';
    status.style.color = 'var(--up)';
    status.textContent = 'Terkirim, terima kasih! 🙏';
    setTimeout(() => { if ($('fb-dialog').open) $('fb-dialog').close(); }, 1500);
  } catch (err) {
    status.textContent = err.message;
  } finally {
    send.disabled = false;
  }
});
$('lock-cancel').addEventListener('click', () => finishUnlock(false));
$('lock-dialog').addEventListener('cancel', (event) => { event.preventDefault(); finishUnlock(false); });
window.addEventListener('pagehide', lockAnalyst);

let busy = false;
async function askRemi(userLabel, userHtml, waiting, request, render) {
  if (busy || !(await ensureUnlocked()) || busy) return false;
  busy = true;
  $('chat-send').disabled = true;
  switchTab('sec-chat');
  addMessage('user', userLabel, userHtml);
  const reply = addMessage('remi', 'REMI', '<span class="typing">' + esc(waiting) + '</span>');
  try {
    const data = await request();
    $('active-model-badge').textContent = (data.model || '').toUpperCase();
    reply.querySelector('.msg-label').textContent = 'REMI // ' + data.model;
    reply.querySelector('.chat-body').innerHTML = render(data);
  } catch (err) {
    reply.querySelector('.chat-body').textContent = 'Gagal: ' + err.message;
  } finally {
    busy = false;
    $('chat-send').disabled = false;
    // Gulir ke awal jawaban, bukan ke paling bawah
    $('chat-box').scrollTop = reply.offsetTop - $('chat-box').offsetTop - 10;
  }
  return true;
}

function sendMessage(text) {
  return askRemi('KAMU', formatMarkdown(text), 'Berpikir...',
    () => api('/api/chat', { message: text }), d => formatMarkdown(d.reply));
}

function quoteCard(q) {
  const up = q.pct >= 0;
  const stat = (label, value) => '<div><span>' + label + '</span>' + value + '</div>';
  return '<div class="quote-card"><div class="quote-top"><span>' + money(q.price, q.currency) + '</span>' +
    '<span class="' + (up ? 'up-txt' : 'down-txt') + '">' + signed(q.pct) + '</span></div>' +
    sparkline(q.sparkline, q.sparkline[q.sparkline.length - 1] >= q.sparkline[0], 300, 56, true) +
    '<div class="quote-stats">' + stat('5 HARI', signed(q.pct_5d)) +
    stat('LOW 5D', money(q.low_5d, q.currency)) + stat('HIGH 5D', money(q.high_5d, q.currency)) + '</div></div>';
}

function inspectStock(symbol) {
  askRemi('BEDAH EMITEN', 'Analisa saham <strong>' + esc(symbol) + '</strong>', 'Menarik data & berita ' + symbol + '...',
    () => api('/api/stock/' + encodeURIComponent(symbol)),
    d => quoteCard(d.quote) + formatMarkdown(d.briefing));
}

/* ---------- Event ---------- */
document.addEventListener('click', async (event) => {
  const el = event.target.closest('button');
  if (!el) return;
  const { tab, value, stock, remove, analyze, ask, more, sources, feedback } = el.dataset;

  if (tab) switchTab(tab);
  else if (more) { newsLimit += PAGE; loadNews(); }
  else if (sources) showSources();
  else if (feedback) { $('fb-status').textContent = ''; $('fb-status').style.color = ''; $('fb-dialog').showModal(); }
  else if (value) {
    const group = el.closest('[data-filter]');
    filters[group.dataset.filter] = value;
    group.querySelectorAll('.f-btn').forEach(b => b.classList.toggle('active', b === el));
    resetNews();
  } else if (stock) inspectStock(stock);
  else if (remove) {
    try {
      await api('/api/watchlist/remove', { symbol: remove });
      await loadDashboard();
    } catch (err) { $('watch-error').textContent = err.message; }
  } else if (analyze) {
    // Cari berdasarkan id, bukan urutan (urutan bisa bergeser saat auto-refresh)
    const item = allNews.find(n => n.id === Number(analyze));
    if (item) sendMessage(('Bedah dampak berita ini terhadap pasar saham & ekonomi Indonesia: "' + item.title + '"').slice(0, 1000));
  } else if (ask) sendMessage(ask);
});

$('chat-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = $('chat-input');
  const text = input.value.trim();
  if (!text || busy) return;
  // Teks baru dikosongkan setelah terkirim, agar tidak hilang jika batal memasukkan password
  if (!(await ensureUnlocked())) return;
  input.value = '';
  sendMessage(text);
});

$('watch-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const input = $('watch-input');
  const button = event.target.querySelector('button');
  const symbol = input.value.trim();
  if (!symbol) return;
  button.disabled = true;
  $('watch-error').textContent = '';
  try {
    await api('/api/watchlist/add', { symbol });
    input.value = '';
    await loadDashboard();
  } catch (err) {
    $('watch-error').textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

let searchTimer;
$('news-search').addEventListener('input', () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(resetNews, 400);
});
$('sector-filter').addEventListener('change', resetNews);
$('topic-filter').addEventListener('change', resetNews);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) lockAnalyst();
  else loadDashboard();
});

setInterval(updateClocks, 1000);
updateClocks();
renderTicker({});
loadDashboard();
connectBtc();
// Digambar ulang maksimal sekali per detik agar ringan
setInterval(() => { if (!document.hidden && btcLive) renderTicker(lastMarket); }, 1000);
setInterval(() => { if (!document.hidden) loadDashboard(); }, REFRESH_MS);

const $ = (sel) => document.querySelector(sel);

// 页面元素一次性取好挂在这里，后面不再重复查询 DOM
const el = {
  input: $('#url-input'),
  parse: $('#btn-parse'),
  clear: $('#btn-clear'),
  paste: $('#btn-paste'),
  result: $('#result'),
  cover: $('#result-cover'),
  title: $('#result-title'),
  meta: $('#result-meta'),
  quality: $('#quality'),
  download: $('#btn-download'),
  notice: $('#notice'),
  list: $('#task-list'),
  empty: $('#task-empty'),
  openFolder: $('#btn-open-folder'),
  clearHistory: $('#btn-clear-history'),
  saveConfig: $('#btn-save-config'),
  pickDir: $('#btn-pick-dir'),
  setDir: $('#set-dir'),
  setBrowser: $('#set-browser'),
  setConcurrent: $('#set-concurrent'),
  setAuthor: $('#set-author'),
  cookieStatus: $('#cookie-status'),
  accountList: $('#account-list'),
  wxList: $('#wx-list'),
  wxEmpty: $('#wx-empty'),
  wxRefresh: $('#wx-refresh'),
  wxBatch: $('#wx-download-all'),
  batch: $('#batch'),
  batchList: $('#batch-list'),
  batchSummary: $('#batch-summary'),
  batchToggle: $('#batch-toggle'),
  batchDownload: $('#batch-download'),
  profileUrl: $('#profile-url'),
  profileBtn: $('#btn-profile'),
  profileResult: $('#profile-result'),
  pfAvatar: $('#pf-avatar'),
  pfName: $('#pf-name'),
  pfBrief: $('#pf-brief'),
  pfFav: $('#pf-fav'),
  pfToggle: $('#pf-toggle'),
  pfMore: $('#pf-more'),
  pfDownload: $('#pf-download'),
  pfQuality: $('#pf-quality'),
  pfSummary: $('#pf-summary'),
  pfList: $('#pf-list'),
  favRow: $('#fav-row'),
  favChips: $('#fav-chips'),
  toastWrap: $('#toast-wrap'),
};

// currentMeta 是最近一次单条解析结果，下载时原样回传给后端
let currentMeta = null;
let polling = null;

// 任务状态的中文说法，后端只给英文状态名
const STATUS_TEXT = {
  queued: '排队中',
  downloading: '下载中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

// ---------- 轻提示 ----------

function toast(message, type = '') {
  const node = document.createElement('div');
  node.className = `toast${type ? ` ${type}` : ''}`;
  node.textContent = message;
  el.toastWrap.appendChild(node);

  // 内容长的提示停留久一些
  const life = message.length > 40 ? 5000 : 2600;
  setTimeout(() => {
    node.style.transition = 'opacity .25s ease';
    node.style.opacity = '0';
    setTimeout(() => node.remove(), 260);
  }, life);
}

function notice(message, ok = false) {
  el.notice.textContent = message;
  el.notice.hidden = false;
  el.notice.classList.toggle('ok', ok);
}

function hideNotice() {
  el.notice.hidden = true;
}

// 服务偶尔会回一句纯文本（网关报错、服务没起来等），
// 直接按 JSON 解析会抛「Unexpected token」，看不懂也查不到。
// 这里统一读一次，读不成 JSON 就换成人话。
async function readJson(res) {
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch (err) {
    const brief = (text || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    throw new Error(`服务没有正常返回（${res.status}）${brief ? '：' + brief : ''}。稍后重试，或看 logs/app.log。`);
  }
}

// ---------- 解析 ----------

async function handleParse() {
  const text = el.input.value.trim();
  if (!text) {
    toast('请先粘贴视频链接', 'err');
    el.input.focus();
    return;
  }

  el.parse.disabled = true;
  el.parse.textContent = '识别中…';
  hideNotice();
  el.result.hidden = true;
  el.batch.hidden = true;

  try {
    // 先识别有几条、各属于哪个平台，再决定走单条还是批量
    const res = await fetch('/api/identify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    const data = await readJson(res);
    if (!res.ok) throw new Error(data.detail || '没有识别到链接。');

    const items = data.items || [];
    if (data.truncated) {
      notice(`这次粘贴里有 ${data.truncated + items.length} 条链接，一次最多处理 ${items.length} 条，剩下的请下一批再贴。`);
    }
    // 识别到多条就走批量卡片，单条才显示原来的结果卡
    if (items.length > 1) {
      await handleBatch(items);
      return;
    }
    await parseSingle(items.length ? items[0].url : text);
  } catch (err) {
    currentMeta = null;
    notice(err.message || '解析没有成功，请稍后重试。');
    toast(err.message || '解析没有成功，请稍后重试。', 'err');
  } finally {
    el.parse.disabled = false;
    el.parse.textContent = '开始解析';
  }
}

async function parseSingle(url) {
  el.parse.textContent = '解析中…';
  const res = await fetch('/api/parse', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  });
  const data = await readJson(res);
  if (!res.ok) throw new Error(data.detail || '解析没有成功，请稍后重试。');

  // 以后端回传的干净链接为准，粘贴文本里的多余内容不带进下载
  currentMeta = { ...data, url: data.url || url };
  renderResult(data);
  if (data.need_login) {
    toast(`${data.platform_label || '这个平台'}要先在上方「账号登录」里扫码，视频地址才拿得到`, 'err');
  } else {
    toast(`解析成功：${data.title || '未命名'}`, 'ok');
  }
}

function renderResult(data) {
  if (data.cover) {
    // 微博、快手的封面直接加载会被拒，交给后端代取
    const proxied = ['weibo', 'kuaishou'].includes(data.platform);
    el.cover.src = proxied ? `/api/cover?url=${encodeURIComponent(data.cover)}` : data.cover;
    el.cover.onerror = () => { el.cover.hidden = true; };
    el.cover.hidden = false;
  } else {
    el.cover.hidden = true;
  }

  el.title.textContent = data.title || '未命名';
  const bits = [];
  if (data.platform_label) bits.push(data.platform_label);
  if (data.author) bits.push(data.author);
  if (data.duration) bits.push(fmtDuration(data.duration));
  if (data.max_height) bits.push(`最高 ${data.max_height}P`);
  el.meta.textContent = bits.join(' · ');

  el.quality.innerHTML = '';
  (data.qualities || []).forEach((q) => {
    const opt = document.createElement('option');
    opt.value = q.id;
    opt.textContent = q.label;
    el.quality.appendChild(opt);
  });

  el.result.hidden = false;
  el.result.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

async function handleDownload() {
  if (!currentMeta) {
    toast('请先解析视频', 'err');
    return;
  }

  el.download.disabled = true;
  el.download.textContent = '正在加入队列…';

  try {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ meta: currentMeta, quality: el.quality.value }),
    });
    const data = await readJson(res);

    if (!res.ok) {
      throw new Error(data.detail || '加入下载队列失败。');
    }

    toast('已加入下载队列，进度见下方记录', 'ok');
    startPolling();
  } catch (err) {
    toast(err.message || '加入下载队列失败', 'err');
  } finally {
    el.download.disabled = false;
    el.download.textContent = '下载原片';
  }
}

// ---------- 批量粘贴 ----------

// 批量条目：状态 ok 才可下载，error 的会被自动取消勾选
let batchItems = [];

function batchSelected() {
  return batchItems.filter((it) => it.status === 'ok' && it.box && it.box.checked);
}

function updateBatchBar() {
  const ready = batchItems.filter((it) => it.status === 'ok').length;
  const n = batchSelected().length;
  el.batchDownload.disabled = n === 0;
  el.batchDownload.textContent = n ? `下载选中 (${n})` : '下载选中';
  el.batchToggle.textContent = n && n === ready ? '全不选' : '全选';

  const done = batchItems.filter((it) => it.status !== 'pending').length;
  const failed = batchItems.filter((it) => it.status === 'error').length;
  const dup = batchItems.filter((it) => it.duplicate_of !== null && it.duplicate_of !== undefined).length;
  const parts = [`共 ${batchItems.length} 条`];
  parts.push(done < batchItems.length ? `已解析 ${done}/${batchItems.length}` : `可下载 ${ready} 条`);
  if (failed) parts.push(`失败 ${failed} 条`);
  if (dup) parts.push(`重复 ${dup} 条`);
  el.batchSummary.textContent = parts.join(' · ');
}

function fillQuality(sel, qualities) {
  sel.innerHTML = '';
  (qualities || [{ id: 'best', label: '最高画质' }]).forEach((q) => {
    const opt = document.createElement('option');
    opt.value = q.id;
    opt.textContent = q.label;
    sel.appendChild(opt);
  });
}

function paintBatchRow(it) {
  const badge = it.badge;
  badge.textContent = it.platform_label;
  badge.classList.toggle('unknown', !it.known);

  if (it.status === 'pending') {
    it.title.textContent = it.url;
    it.meta.textContent = '排队解析中…';
    it.meta.classList.remove('bad');
    it.sel.disabled = true;
    it.btn.disabled = true;
    it.box.disabled = true;
    return;
  }

  it.box.disabled = it.status !== 'ok';
  it.sel.disabled = it.status !== 'ok';
  it.btn.disabled = it.status !== 'ok';

  if (it.status === 'ok') {
    const m = it.meta_data;
    it.title.textContent = m.title || '未命名';
    const bits = [];
    if (m.author) bits.push(m.author);
    if (m.duration) bits.push(fmtDuration(m.duration));
    if (m.max_height) bits.push(`最高 ${m.max_height}P`);
    if (it.duplicate_of !== null && it.duplicate_of !== undefined) {
      bits.push(`与第 ${it.duplicate_of + 1} 条是同一条内容`);
    }
    it.meta.textContent = bits.join(' · ');
    it.meta.classList.remove('bad');
    fillQuality(it.sel, m.qualities);
  } else {
    it.title.textContent = it.url;
    it.meta.textContent = it.error || '解析失败';
    it.meta.classList.add('bad');
  }
}

function renderBatch(items) {
  batchItems = items.map((it) => ({ ...it, status: 'pending', meta_data: null, error: '' }));
  el.batchList.innerHTML = '';
  el.batch.hidden = false;

  batchItems.forEach((it, index) => {
    const li = document.createElement('li');
    li.className = 'wx-item batch-item';

    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = it.duplicate_of === null || it.duplicate_of === undefined;
    box.addEventListener('change', updateBatchBar);

    const badge = document.createElement('span');
    badge.className = 'plat-badge';

    const main = document.createElement('div');
    main.className = 'wx-main';
    const title = document.createElement('p');
    title.className = 'wx-title';
    const meta = document.createElement('p');
    meta.className = 'wx-meta';
    main.append(title, meta);

    const ops = document.createElement('div');
    ops.className = 'wx-ops';
    const sel = document.createElement('select');
    sel.className = 'wx-quality';
    fillQuality(sel, null);
    const btn = document.createElement('button');
    btn.className = 'btn tiny primary';
    btn.textContent = '下载';
    btn.addEventListener('click', () => submitBatch([it], btn));
    ops.append(sel, btn);

    li.append(box, badge, main, ops);
    el.batchList.appendChild(li);

    Object.assign(it, { box, badge, title, meta, sel, btn, index });
    paintBatchRow(it);
  });

  updateBatchBar();
}

async function resolveBatchItem(it) {
  try {
    const res = await fetch('/api/parse', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: it.url }),
    });
    const data = await readJson(res);
    if (!res.ok) throw new Error(data.detail || '解析失败');
    it.status = 'ok';
    it.meta_data = data;
    if (data.platform_label) {
      it.platform_label = data.platform_label;
      it.known = true;
    }
  } catch (err) {
    it.status = 'error';
    it.error = err.message || '解析失败';
    // 解析失败的条目自动取消勾选，避免误提交
    it.box.checked = false;
  }
  paintBatchRow(it);
  updateBatchBar();
}

async function handleBatch(items) {
  currentMeta = null;
  renderBatch(items);
  const counts = {};
  items.forEach((it) => { counts[it.platform_label] = (counts[it.platform_label] || 0) + 1; });
  const brief = Object.entries(counts).map(([k, v]) => `${k} ${v}`).join('、');
  toast(`识别到 ${items.length} 条链接：${brief}`, 'ok');
  el.parse.textContent = `解析中 0/${items.length}`;

  // 三条并行，太多会被平台限流
  let cursor = 0;
  let finished = 0;
  async function worker() {
    while (cursor < batchItems.length) {
      const mine = batchItems[cursor++];
      await resolveBatchItem(mine);
      finished += 1;
      el.parse.textContent = `解析中 ${finished}/${batchItems.length}`;
    }
  }
  // 三个 worker 共用一个游标，谁空谁取下一条
  await Promise.all([worker(), worker(), worker()]);

  const ok = batchItems.filter((it) => it.status === 'ok').length;
  const bad = batchItems.length - ok;
  if (bad) {
    notice(`有 ${bad} 条没解析成功，已在列表里标出原因，其余 ${ok} 条可以直接下载。`);
  }
  toast(ok ? `解析完成，${ok} 条可下载` : '这批链接都没解析成功', ok ? 'ok' : 'err');
}

async function submitBatch(list, btn) {
  const picked = list.filter((it) => it.status === 'ok');
  if (!picked.length) {
    toast('没有选中可下载的条目', 'err');
    return;
  }
  if (btn) btn.disabled = true;
  el.batchDownload.disabled = true;
  let ok = 0;
  // 逐条提交，某条失败不影响其余；真正的并发由后端排队控制
  for (const it of picked) {
    try {
      const res = await fetch('/api/download', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ meta: it.meta_data, quality: it.sel.value }),
      });
      const data = await readJson(res);
      if (!res.ok) throw new Error(data.detail || '提交失败');
      ok += 1;
    } catch (err) {
      toast(`有一条没能加入队列：${err.message}`, 'err');
    }
  }
  if (btn) btn.disabled = false;
  updateBatchBar();
  if (ok) {
    toast(`已加入下载队列 ${ok} 条，进度看下方「下载记录」`, 'ok');
    loadTasks();
  }
}

// ---------- 主页解析 ----------
let pfData = null;
const pfSelected = new Set();

async function reqJson(url, opts) {
  const res = await fetch(url, opts);
  const data = await readJson(res);
  if (!res.ok) throw new Error(data.detail || '请求失败');
  return data;
}

// 主页头像和封面统一走后端代取，浏览器直接加载会被平台拒绝
const proxied = (u) => `/api/cover?url=${encodeURIComponent(u)}`;

function updatePfBar() {
  const n = pfSelected.size;
  const total = pfData ? pfData.items.length : 0;
  // total_hint 是主页显示的作品总数，这次读到的条数可能少于它
  const hint = pfData && pfData.total_hint ? ` / 共 ${pfData.total_hint} 个` : '';
  const skip = pfData && pfData.skipped
    ? `，另有 ${pfData.skipped} 条${pfData.skipped_label || '非视频内容'}已跳过` : '';
  el.pfSummary.textContent = `已读到 ${total} 个作品${hint}${skip}，已选 ${n} 个${pfData && pfData.maybe_more ? '，可点「加载更多」' : ''}`;
  el.pfDownload.textContent = n ? `下载选中（${n}）` : '下载选中';
  el.pfDownload.disabled = !n;
  el.pfToggle.textContent = n ? '全不选' : '全选';
}

function renderProfile(data) {
  pfData = data;
  pfSelected.clear();
  const a = data.author || {};
  el.pfName.textContent = a.name || data.uid;
  el.pfBrief.textContent = a.brief || '';
  if (a.avatar) {
    el.pfAvatar.src = proxied(a.avatar);
    el.pfAvatar.hidden = false;
    el.pfAvatar.onerror = () => { el.pfAvatar.hidden = true; };
  } else {
    el.pfAvatar.hidden = true;
  }

  el.pfList.innerHTML = '';
  data.items.forEach((it, idx) => {
    const li = document.createElement('li');
    li.className = 'wx-item pf-item' + (it.platform === 'bilibili' ? ' wide' : '');
    li.dataset.idx = String(idx);
    li.innerHTML = `
      <input type="checkbox" class="pf-check">
      <img class="wx-cover" alt="">
      <div class="wx-main">
        <p class="wx-title"></p>
        <p class="wx-meta"></p>
      </div>`;
    const img = li.querySelector('.wx-cover');
    img.loading = 'lazy';
    if (it.cover) {
      img.src = proxied(it.cover);
      img.onerror = () => { img.hidden = true; };
    } else {
      img.hidden = true;
    }
    li.querySelector('.wx-title').textContent = it.title || '未命名';
    const bits = [];
    if (it.pinned) bits.push('置顶');
    if (it.plays) bits.push(`${it.plays}次播放`);
    if (it.likes) bits.push(`${it.likes} 赞`);
    if (it.duration_text) bits.push(it.duration_text);
    if (it.date) bits.push(it.date);
    li.querySelector('.wx-meta').textContent = bits.join(' · ') || it.id;
    const check = li.querySelector('.pf-check');
    check.addEventListener('change', () => {
      if (check.checked) pfSelected.add(idx); else pfSelected.delete(idx);
      updatePfBar();
    });
    el.pfList.appendChild(li);
  });

  el.pfMore.hidden = !data.maybe_more;
  el.profileResult.hidden = false;
  updatePfBar();
}

async function loadProfile(want) {
  const url = el.profileUrl.value.trim();
  if (!url) { toast('请先粘贴主页链接', 'err'); return; }
  el.profileBtn.disabled = true;
  el.profileBtn.textContent = '读取中…';
  notice('正在打开主页并翻页收集作品，作品多的时候要等十几秒…');
  try {
    const data = await reqJson('/api/profile', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, want }),
    });
    renderProfile(data);
    notice(`读到「${(data.author || {}).name || data.uid}」的 ${data.total} 个作品，勾选后点「下载选中」。`, true);
    toast(`读到 ${data.total} 个作品`, 'ok');
  } catch (err) {
    el.profileResult.hidden = true;
    notice(err.message);
    toast(err.message, 'err');
  } finally {
    el.profileBtn.disabled = false;
    el.profileBtn.textContent = '读取作品';
  }
}

async function submitProfile() {
  if (!pfData || !pfSelected.size) return;
  const quality = el.pfQuality.value;
  const author = (pfData.author || {}).name || '';
  el.pfDownload.disabled = true;
  let ok = 0;
  // 按列表顺序提交，下载记录里的排列和界面一致
  for (const idx of [...pfSelected].sort((a, b) => a - b)) {
    const it = pfData.items[idx];
    try {
      await reqJson('/api/download', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          meta: {
            url: it.url, platform: it.platform, platform_label: it.platform_label,
            title: it.title, author, cover: it.cover,
          },
          quality,
        }),
      });
      ok += 1;
    } catch (err) {
      toast(`有一条没能加入下载：${err.message}`, 'err');
    }
  }
  updatePfBar();
  if (ok) {
    toast(`已加入 ${ok} 条下载任务，进度见下方记录`, 'ok');
    notice(`${ok} 条已加入下载，下方「下载记录」里可以看进度。`, true);
    startPolling();
    loadTasks();
  }
}

async function loadFavorites() {
  try {
    const { items } = await reqJson('/api/favorites');
    el.favChips.innerHTML = '';
    el.favRow.hidden = !items.length;
    items.forEach((f) => {
      const chip = document.createElement('span');
      chip.className = 'fav-chip';
      chip.innerHTML = '<button type="button" class="fav-open"></button>'
        + '<button type="button" class="fav-del" title="取消收藏">×</button>';
      chip.querySelector('.fav-open').textContent = f.name || f.uid;
      chip.querySelector('.fav-open').addEventListener('click', () => {
        el.profileUrl.value = f.url;
        loadProfile(24);
      });
      chip.querySelector('.fav-del').addEventListener('click', async () => {
        try {
          await reqJson(`/api/favorites/${encodeURIComponent(f.key)}`, { method: 'DELETE' });
          toast('已取消收藏', 'ok');
          loadFavorites();
        } catch (err) {
          toast(err.message, 'err');
        }
      });
      el.favChips.appendChild(chip);
    });
  } catch (_) { /* 收藏列表读不到不影响主流程 */ }
}

async function toggleFavorite() {
  if (!pfData) return;
  try {
    await reqJson('/api/favorites', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        platform: pfData.platform, uid: pfData.uid, url: pfData.url,
        name: (pfData.author || {}).name || '', avatar: (pfData.author || {}).avatar || '',
      }),
    });
    toast('已收藏这个博主，下次点名字就能直接读', 'ok');
    loadFavorites();
  } catch (err) {
    toast(err.message, 'err');
  }
}

// ---------- 图片去水印 ----------
// 单张去水印卡片的全部元素句柄
const im = {
  file: $('#im-file'), pick: $('#im-pick'), empty: $('#im-empty'), work: $('#im-work'),
  stage: $('#im-stage'), canvas: $('#im-canvas'), maskCanvas: $('#im-mask'), frame: $('#im-frame'),
  brush: $('#im-brush'), rect: $('#im-rect'), erase: $('#im-erase'), size: $('#im-size'),
  undo: $('#im-undo'), clear: $('#im-clear'), mode: $('#im-mode'), tiled: $('#im-tiled'),
  tiledPol: $('#im-tiled-pol'),
  info: $('#im-info'), compare: $('#im-compare'), retry: $('#im-retry'),
  reset: $('#im-reset'), run: $('#im-run'), save: $('#im-save'), card: $('#image-card'),
};

let imW = 0;
let imH = 0;
let imMask = null;          // 0/1 蒙版，和图片同尺寸
let imOriginal = null;      // 原始像素，用于对比和还原
let imHistory = [];
let imTool = 'brush';
// 重试次数：每加一次换一批纹理种子，取的区域也更大一圈
let imSeed = 0;
let imName = '';
let imDirty = false;
let imWorker = null;
let imJob = 0;
// 按 jobId 记住每次处理的 Promise，Worker 回消息时按号兑现
const imPending = new Map();

// willReadFrequently：这张画布要反复读像素，提示浏览器别按 GPU 缓存优化
function imCtx() { return im.canvas.getContext('2d', { willReadFrequently: true }); }
function imMaskCtx() { return im.maskCanvas.getContext('2d', { willReadFrequently: true }); }

function imSetTool(tool) {
  imTool = tool;
  [im.brush, im.rect, im.erase].forEach((b) => b.classList.remove('active'));
  ({ brush: im.brush, rect: im.rect, erase: im.erase })[tool].classList.add('active');
}

function imPaintOverlay() {
  const ctx = imMaskCtx();
  const overlay = ctx.createImageData(imW, imH);
  for (let p = 0; p < imMask.length; p++) {
    if (!imMask[p]) continue;
    const i = p * 4;
    overlay.data[i] = 255; overlay.data[i + 1] = 70; overlay.data[i + 2] = 70; overlay.data[i + 3] = 120;
  }
  ctx.putImageData(overlay, 0, 0);
}

// 只存蒙版不存图像，最多留 12 步；撤销的是涂抹，不是修复结果
function imPushHistory() {
  imHistory.push(imMask.slice());
  if (imHistory.length > 12) imHistory.shift();
}

// 一次遍历同时数像素和求外接框，后面按这个框取处理区域
function wmMaskStats(mask, w, h) {
  let n = 0; let minX = w; let minY = h; let maxX = -1; let maxY = -1;
  for (let y = 0; y < h; y++) {
    const row = y * w;
    for (let x = 0; x < w; x++) {
      if (!mask[row + x]) continue;
      n++;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  }
  return { n, minX, minY, maxX, maxY };
}

function imMaskStats() {
  return wmMaskStats(imMask, imW, imH);
}

function imUpdateInfo(extra) {
  const { n } = imMaskStats();
  const bits = [`${imW}×${imH}`, imName];
  bits.push(n ? `已涂 ${n} 个像素` : (imDirty ? '可继续涂下一处' : '还没有涂蒙版'));
  if (extra) bits.push(extra);
  im.info.textContent = bits.filter(Boolean).join(' · ');
  im.run.disabled = !n;
}

function imFit() {
  if (!imW) return;
  // 按可用宽度和最大高度等比缩放显示，长图也要能涂到底部
  const availW = Math.max(200, im.stage.clientWidth - 20);
  const maxH = 560;
  const scale = Math.min(availW / imW, maxH / imH, 2);
  im.frame.style.width = `${Math.round(imW * scale)}px`;
  im.frame.style.height = `${Math.round(imH * scale)}px`;
}

function imLoadFile(file) {
  if (!file || !file.type.startsWith('image/')) { toast('请选择图片文件', 'err'); return; }
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    imW = img.naturalWidth;
    imH = img.naturalHeight;
    // 超大图不拦，只提醒会慢：像素运算耗时随面积增长
    if (Math.max(imW, imH) > 4200) {
      toast('图片尺寸较大，处理会慢一些', 'err');
    }
    im.canvas.width = imW; im.canvas.height = imH;
    im.maskCanvas.width = imW; im.maskCanvas.height = imH;
    imCtx().drawImage(img, 0, 0);
    // 留一份原始像素，用于按住对比和一键还原
    imOriginal = imCtx().getImageData(0, 0, imW, imH);
    imMask = new Uint8Array(imW * imH);
    imHistory = [];
    imSeed = 0;
    imDirty = false;
    imName = file.name;
    imPaintOverlay();
    im.empty.hidden = true;
    im.work.hidden = false;
    imFit();
    im.save.disabled = true;
    im.compare.disabled = true;
    im.retry.disabled = true;
    imUpdateInfo();
    URL.revokeObjectURL(url);
    toast('图片已载入，在水印上涂几笔', 'ok');
  };
  img.onerror = () => { URL.revokeObjectURL(url); toast('这张图片读不出来，换一张试试', 'err'); };
  img.src = url;
}

// 显示是缩放过的，鼠标坐标要换算回图片真实像素并夹在边界内
function imPointFromEvent(e) {
  const rect = im.canvas.getBoundingClientRect();
  const x = Math.floor((e.clientX - rect.left) * (imW / rect.width));
  const y = Math.floor((e.clientY - rect.top) * (imH / rect.height));
  return { x: Math.max(0, Math.min(imW - 1, x)), y: Math.max(0, Math.min(imH - 1, y)) };
}

function imStamp(cx, cy, radius, value) {
  const r2 = radius * radius;
  const x0 = Math.max(0, cx - radius); const x1 = Math.min(imW - 1, cx + radius);
  const y0 = Math.max(0, cy - radius); const y1 = Math.min(imH - 1, cy + radius);
  for (let y = y0; y <= y1; y++) {
    const dy = y - cy;
    const row = y * imW;
    for (let x = x0; x <= x1; x++) {
      const dx = x - cx;
      if (dx * dx + dy * dy <= r2) imMask[row + x] = value;
    }
  }
}

// 按半径的三分之一插值补点，快速拖动时笔画不断线
function imLine(a, b, radius, value) {
  const dist = Math.hypot(b.x - a.x, b.y - a.y);
  const steps = Math.max(1, Math.ceil(dist / Math.max(1, radius / 3)));
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    imStamp(Math.round(a.x + (b.x - a.x) * t), Math.round(a.y + (b.y - a.y) * t), radius, value);
  }
}

function imRectFill(a, b, value) {
  const x0 = Math.min(a.x, b.x); const x1 = Math.max(a.x, b.x);
  const y0 = Math.min(a.y, b.y); const y1 = Math.max(a.y, b.y);
  for (let y = y0; y <= y1; y++) {
    const row = y * imW;
    for (let x = x0; x <= x1; x++) imMask[row + x] = value;
  }
}

let imDrawing = false;
let imLast = null;
let imRectStart = null;
let imRectSnapshot = null;

function imPointerDown(e) {
  if (!imMask) return;
  e.preventDefault();
  imPushHistory();
  imDrawing = true;
  const p = imPointFromEvent(e);
  imLast = p;
  const radius = Math.round(Number(im.size.value) / 2);
  if (imTool === 'rect') {
    imRectStart = p;
    // 框选期间每次移动都从这份快照重来，避免拖出重影
    imRectSnapshot = imMask.slice();
  } else {
    imStamp(p.x, p.y, radius, imTool === 'erase' ? 0 : 1);
    imPaintOverlay();
  }
  // 捕获指针：拖到画布外也能继续画，松手再释放
  im.stage.setPointerCapture(e.pointerId);
}

function imPointerMove(e) {
  if (!imDrawing) return;
  const p = imPointFromEvent(e);
  const radius = Math.round(Number(im.size.value) / 2);
  if (imTool === 'rect') {
    imMask.set(imRectSnapshot);
    imRectFill(imRectStart, p, 1);
  } else {
    imLine(imLast, p, radius, imTool === 'erase' ? 0 : 1);
    imLast = p;
  }
  imPaintOverlay();
}

function imPointerUp(e) {
  if (!imDrawing) return;
  imDrawing = false;
  imRectStart = null;
  imRectSnapshot = null;
  try { im.stage.releasePointerCapture(e.pointerId); } catch (_) { /* 指针已释放 */ }
  imUpdateInfo();
}

// 模块 Worker 只建一次；建不起来或出错就置空，让调用方退回主线程
function imGetWorker() {
  if (imWorker) return imWorker;
  try {
    imWorker = new Worker('/static/wm-worker.js', { type: 'module' });
    imWorker.onmessage = (ev) => {
      const d = ev.data;
      const job = imPending.get(d.jobId);
      if (!job) return;
      imPending.delete(d.jobId);
      if (d.ok) job.resolve(d); else job.reject(new Error(d.error || '处理失败'));
    };
    // Worker 挂了要把在等的任务全部驳回，否则界面一直停在处理中
    imWorker.onerror = () => {
      imWorker = null;
      imPending.forEach((j) => j.reject(new Error('WORKER_UNAVAILABLE')));
      imPending.clear();
    };
    return imWorker;
  } catch (_) {
    imWorker = null;
    return null;
  }
}

function imRunWorker(payload, transfer) {
  const worker = imGetWorker();
  if (!worker) return Promise.reject(new Error('WORKER_UNAVAILABLE'));
  const jobId = ++imJob;
  return new Promise((resolve, reject) => {
    imPending.set(jobId, { resolve, reject });
    // 用 transfer 移交缓冲区省掉一次大数组拷贝；移交后原数组不可再用
    worker.postMessage({ ...payload, jobId }, transfer);
  });
}

// 三条修复路线的中文说法，用于结果说明
const IM_MODE_TEXT = { translucent: '半透明反解', smart: '纹理修补', smooth: '平滑填充' };

function wmFlatAround(ctx, w, h, stats) {
  // 取蒙版外圈 8 像素宽的环，看背景平不平：平坦就用平滑填充，有纹理才用纹理修补
  const band = 8;
  const x0 = Math.max(0, stats.minX - band); const y0 = Math.max(0, stats.minY - band);
  const x1 = Math.min(w - 1, stats.maxX + band); const y1 = Math.min(h - 1, stats.maxY + band);
  const bw = x1 - x0 + 1; const bh = y1 - y0 + 1;
  if (bw < 3 || bh < 3) return true;
  const d = ctx.getImageData(x0, y0, bw, bh).data;
  let sum = 0; let sum2 = 0; let n = 0;
  for (let y = 0; y < bh; y++) {
    for (let x = 0; x < bw; x++) {
      const gx = x0 + x; const gy = y0 + y;
      if (gx >= stats.minX && gx <= stats.maxX && gy >= stats.minY && gy <= stats.maxY) continue;
      const i = (y * bw + x) * 4;
      const lum = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
      sum += lum; sum2 += lum * lum; n++;
    }
  }
  if (!n) return true;
  const mean = sum / n;
  return Math.sqrt(Math.max(0, sum2 / n - mean * mean)) < 18;
}

/** 单张和批量共用：按蒙版取一块区域算完贴回，返回这次走了哪条路线 */
async function wmSolveRoi(ctx, w, h, mask, mode, seed) {
  const stats = wmMaskStats(mask, w, h);
  if (!stats.n) throw new Error('没有蒙版');
  const mw = stats.maxX - stats.minX + 1;
  const mh = stats.maxY - stats.minY + 1;
  let switched = '';
  if (mode === 'auto') {
    // 自动模式先看看涂的是不是"整块不透明色块"。
    // 半透明反解假设笔画是叠加上去的，遇到实心白底 LOGO 会误判，几乎不动手，
    // 所以这里按不透明像素占比改走修补路线。
    const probe = ctx.getImageData(stats.minX, stats.minY, mw, mh);
    let masked = 0; let opaque = 0;
    for (let y = 0; y < mh; y++) {
      for (let x = 0; x < mw; x++) {
        if (!mask[(stats.minY + y) * w + stats.minX + x]) continue;
        masked++;
        const i = (y * mw + x) * 4;
        if (Math.min(probe.data[i], probe.data[i + 1], probe.data[i + 2]) >= 200) opaque++;
      }
    }
    if (masked && opaque / masked > 0.5) {
      mode = wmFlatAround(ctx, w, h, stats) ? 'smooth' : 'smart';
      switched = mode === 'smooth' ? '（识别为实心色块，背景平坦，改用平滑填充）' : '（识别为实心色块，改用纹理修补）';
    }
  }
  // 每重试一次把取的区域再放宽，最多 80 像素
  const retryExpand = seed > 0 ? Math.min(80, seed * 32) : 0;
  const wide = mode === 'smart' || mode === 'auto';
  // 修补要在周围找相似纹理，所以取区域比蒙版大一圈
  const pad = wide
    ? Math.min(260, Math.max(96, Math.round(Math.max(mw, mh) * 1.35)) + retryExpand)
    : Math.min(110, Math.max(40, Math.round(Math.max(mw, mh) * 0.6)) + (retryExpand >> 1));

  let rx0 = Math.max(0, stats.minX - pad);
  let ry0 = Math.max(0, stats.minY - pad);
  let rx1 = Math.min(w - 1, stats.maxX + pad);
  let ry1 = Math.min(h - 1, stats.maxY + pad);
  // 蒙版占了区域近一半时再外扩，保证周围有足够的干净纹理可参考
  if (wide && stats.n > (rx1 - rx0 + 1) * (ry1 - ry0 + 1) * 0.45) {
    rx0 = Math.max(0, rx0 - 160); ry0 = Math.max(0, ry0 - 160);
    rx1 = Math.min(w - 1, rx1 + 160); ry1 = Math.min(h - 1, ry1 + 160);
  }
  const rw = rx1 - rx0 + 1;
  const rh = ry1 - ry0 + 1;

  const src = ctx.getImageData(rx0, ry0, rw, rh);
  const roiMask = new Uint8Array(rw * rh);
  for (let y = 0; y < rh; y++) {
    const srcRow = (ry0 + y) * w + rx0;
    const dstRow = y * rw;
    for (let x = 0; x < rw; x++) if (mask[srcRow + x]) roiMask[dstRow + x] = 1;
  }

  // 蒙版向外扩 2 像素吃掉水印边缘；seedOffset 决定这次取哪批纹理
  const options = { mode, sensitivity: 0.68, maskExpandPx: 2, seedOffset: seed };
  // 复制一份再移交，原图像素留着对比和还原
  const rgbaCopy = new Uint8ClampedArray(src.data);
  const maskCopy = roiMask.slice();
  let out;
  try {
    out = await imRunWorker(
      { type: 'roi', rgbaBuffer: rgbaCopy.buffer, maskBuffer: maskCopy.buffer, rw, rh, maskW: mw, maskH: mh, options },
      [rgbaCopy.buffer, maskCopy.buffer],
    );
  } catch (err) {
    if (err.message !== 'WORKER_UNAVAILABLE') throw err;
    // 老浏览器不支持模块 Worker 时，退回主线程算
    const core = await import('/static/wm-core.js');
    const rgba = new Uint8ClampedArray(src.data);
    const result = core.processWatermarkRoi(rgba, roiMask, rw, rh, mw, mh, options);
    out = { rgbaBuffer: rgba.buffer, result };
  }
  // 只把这块区域贴回原画布，其余像素不动
  ctx.putImageData(new ImageData(new Uint8ClampedArray(out.rgbaBuffer), rw, rh), rx0, ry0);
  return { ...out.result, switched, stats };
}

/** 单张和批量共用：整张图扫平铺的半透明水印 */
async function wmSolveTiled(ctx, w, h, pol) {
  const src = ctx.getImageData(0, 0, w, h);
  const copy = new Uint8ClampedArray(src.data);
  let out;
  try {
    out = await imRunWorker(
      { type: 'tiled', rgbaBuffer: copy.buffer, w, h, polarity: pol, sensitivity: 0.5 },
      [copy.buffer],
    );
  } catch (err) {
    if (err.message !== 'WORKER_UNAVAILABLE') throw err;
    const core = await import('/static/wm-core.js');
    const rgba = new Uint8ClampedArray(src.data);
    const result = core.processFullImageTiledWatermark(rgba, w, h, pol, 0.5);
    out = { rgbaBuffer: rgba.buffer, result };
  }
  ctx.putImageData(new ImageData(new Uint8ClampedArray(out.rgbaBuffer), w, h), 0, 0);
  return out.result;
}

/** 把蒙版拆成连通块，再按距离合并成几处"水印簇"。
 *  必须分簇处理：相距很远的两处水印如果合成一个大框，
 *  实心色块会干扰半透明判定，整块被当成纹理修补，反而把画面弄坏。 */
function wmComponents(mask, w, h) {
  const seen = new Uint8Array(w * h);
  const boxes = [];
  const stack = [];
  for (let p = 0; p < w * h; p++) {
    if (!mask[p] || seen[p]) continue;
    let minX = w; let minY = h; let maxX = -1; let maxY = -1; let n = 0;
    stack.length = 0;
    stack.push(p);
    seen[p] = 1;
    while (stack.length) {
      const q = stack.pop();
      const x = q % w; const y = (q - x) / w;
      n++;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      if (x > 0 && mask[q - 1] && !seen[q - 1]) { seen[q - 1] = 1; stack.push(q - 1); }
      if (x < w - 1 && mask[q + 1] && !seen[q + 1]) { seen[q + 1] = 1; stack.push(q + 1); }
      if (y > 0 && mask[q - w] && !seen[q - w]) { seen[q - w] = 1; stack.push(q - w); }
      if (y < h - 1 && mask[q + w] && !seen[q + w]) { seen[q + w] = 1; stack.push(q + w); }
    }
    // 少于 16 像素的碎点忽略，多半是误涂
    if (n >= 16) boxes.push({ minX, minY, maxX, maxY, n });
  }
  return boxes;
}

function wmClusters(boxes) {
  const list = boxes.map((b) => ({ ...b }));
  let merged = true;
  while (merged) {
    merged = false;
    for (let i = 0; i < list.length && !merged; i++) {
      for (let j = i + 1; j < list.length && !merged; j++) {
        const a = list[i]; const b = list[j];
        // 间距阈值随块尺寸放大：同一处水印的零散笔画会被并成一簇
        const gap = Math.max(40, Math.round(Math.max(a.maxX - a.minX, a.maxY - a.minY,
          b.maxX - b.minX, b.maxY - b.minY) * 0.35));
        if (a.minX - gap <= b.maxX && b.minX - gap <= a.maxX
          && a.minY - gap <= b.maxY && b.minY - gap <= a.maxY) {
          list[i] = {
            minX: Math.min(a.minX, b.minX), minY: Math.min(a.minY, b.minY),
            maxX: Math.max(a.maxX, b.maxX), maxY: Math.max(a.maxY, b.maxY),
            n: a.n + b.n,
          };
          list.splice(j, 1);
          merged = true;
        }
      }
    }
  }
  return list;
}

/** 按簇逐处处理，单张和批量共用 */
async function wmSolveMask(ctx, w, h, mask, mode, seed) {
  const clusters = wmClusters(wmComponents(mask, w, h));
  if (!clusters.length) throw new Error('没有蒙版');
  const t0 = performance.now();
  let repaired = 0;
  const modes = [];
  let switched = '';
  for (const c of clusters) {
    // 每簇单独造一份蒙版，逐簇处理，互不干扰
    const part = new Uint8Array(w * h);
    for (let y = c.minY; y <= c.maxY; y++) {
      const row = y * w;
      for (let x = c.minX; x <= c.maxX; x++) if (mask[row + x]) part[row + x] = 1;
    }
    const r = await wmSolveRoi(ctx, w, h, part, mode, seed);
    repaired += r.repairedPixels;
    const label = IM_MODE_TEXT[r.effectiveMode] || r.effectiveMode;
    if (!modes.includes(label)) modes.push(label);
    if (r.switched && !switched) switched = r.switched;
  }
  return { repairedPixels: repaired, modes, clusters: clusters.length, switched, elapsedMs: performance.now() - t0 };
}

async function imProcess() {
  if (!imMask) return;
  if (!imMaskStats().n) { toast('先在水印上涂几笔或框一下', 'err'); return; }
  im.run.disabled = true;
  im.run.textContent = '处理中…';
  try {
    const r = await wmSolveMask(imCtx(), imW, imH, imMask, im.mode.value, imSeed);
    // 处理完清空蒙版，接着涂下一处，已修复的像素不会被重复处理
    imMask.fill(0);
    imHistory = [];
    imPaintOverlay();
    imDirty = true;
    im.save.disabled = false;
    im.compare.disabled = false;
    im.retry.disabled = false;
    const how = r.modes.join('＋');
    const where = r.clusters > 1 ? `${r.clusters} 处分别处理，` : '';
    imUpdateInfo(`${where}本次走${how}，修复 ${r.repairedPixels} 像素，耗时 ${Math.round(r.elapsedMs)} 毫秒${r.switched}`);
    toast(`处理完成（${how}）`, 'ok');
  } catch (err) {
    toast(`处理失败：${err.message}`, 'err');
    imUpdateInfo();
  } finally {
    im.run.textContent = '去掉水印';
    im.run.disabled = !imMaskStats().n;
  }
}

async function imTiled() {
  if (!imMask) return;
  im.tiled.disabled = true;
  im.tiled.textContent = '扫描中…';
  // 水印本身是白字还是深字，让用户直接说。实测自动判极性在亮底和暗底都会误判成深色，
  // 反而把画面弄花，所以这里不做自动。
  const pol = im.tiledPol.value === 'dark' ? 'dark' : 'light';
  const t0 = performance.now();
  try {
    const r = await wmSolveTiled(imCtx(), imW, imH, pol);
    imDirty = true;
    im.save.disabled = false;
    im.compare.disabled = false;
    const n = r.repairedPixels;
    imUpdateInfo(`全图扫描修复 ${n} 像素，耗时 ${Math.round(performance.now() - t0)} 毫秒`);
    toast(n ? `全图扫描完成，修复 ${n} 像素` : '全图没找到平铺的半透明水印', n ? 'ok' : 'err');
  } catch (err) {
    toast(`全图扫描失败：${err.message}`, 'err');
  } finally {
    im.tiled.disabled = false;
    im.tiled.textContent = '全图平铺水印';
  }
}

function imShowOriginal(on) {
  if (!imOriginal) return;
  if (on) {
    // 按住对比时先备份当前结果，松开再贴回来
    im._backup = imCtx().getImageData(0, 0, imW, imH);
    imCtx().putImageData(imOriginal, 0, 0);
  } else if (im._backup) {
    imCtx().putImageData(im._backup, 0, 0);
    im._backup = null;
  }
}

async function imSave() {
  if (!imDirty) return;
  im.save.disabled = true;
  im.save.textContent = '保存中…';
  try {
    // 用 PNG 无损导出再交后端落盘：浏览器不能直接写磁盘
    const dataUrl = im.canvas.toDataURL('image/png');
    const base = imName.replace(/\.[^.]+$/, '') || '图片';
    const res = await fetch('/api/image/save', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ data_url: dataUrl, filename: `${base}_去水印.png` }),
    });
    const data = await readJson(res);
    if (!res.ok) throw new Error(data.detail || '保存失败');
    toast('已保存到下载目录', 'ok');
    imUpdateInfo(`已保存：${data.path}`);
  } catch (err) {
    toast(err.message, 'err');
  } finally {
    im.save.textContent = '保存到下载目录';
    im.save.disabled = !imDirty;
  }
}

// ---------- 批量图片去水印 ----------

const bi = {
  pick: $('#bi-pick'), empty: $('#bi-empty'), work: $('#bi-work'), folder: $('#bi-folder'),
  mode: $('#bi-mode'), take: $('#bi-take'), pol: $('#bi-pol'),
  all: $('#bi-all'), none: $('#bi-none'), same: $('#bi-same'),
  list: $('#bi-list'), template: $('#bi-template'), info: $('#bi-info'),
  run: $('#bi-run'), stop: $('#bi-stop'), open: $('#bi-open'),
};

// 批量条目状态：idle/run/ok/err/skip，单张失败只标记，不中断整批
let biItems = [];
let biTemplate = null;      // {w, h, mask, regions}
let biRunning = false;
let biStop = false;
let biFolder = '';
let biOutDir = '';

function biLayout(w, h) {
  // 版式指纹：长宽比保留两位，用来判断能不能套同一个位置
  return (w / h).toFixed(2);
}

function biRegions(mask, w, h) {
  // 样图上的几处水印位置，套到别的尺寸时按比例缩放
  return wmClusters(wmComponents(mask, w, h));
}

function biTakeTemplate() {
  if (!imMask || !imMaskStats().n) {
    toast('先在上面的单张卡片里涂好水印，再点这里取样', 'err');
    return;
  }
  const regions = biRegions(imMask, imW, imH);
  if (!regions.length) { toast('蒙版太碎，涂成块或框一下再取样', 'err'); return; }
  biTemplate = { w: imW, h: imH, regions, name: imName };
  bi.mode.value = 'template';
  biModeChanged();
  biUpdateTemplate();
  biRender();
  toast(`已取样：${regions.length} 处位置，来自 ${imName}`, 'ok');
}

function biUpdateTemplate() {
  if (bi.mode.value === 'tiled') {
    bi.template.textContent = '逐张整图扫描平铺的半透明水印，不需要样图。扫完可能剩淡影，可对个别图再用单张卡片补涂。';
    return;
  }
  if (!biTemplate) {
    bi.template.textContent = '还没有样图。先在上面的单张卡片里把水印涂好（不用点去掉水印），再点「取当前蒙版当样」。';
    return;
  }
  const boxes = biTemplate.regions
    .map((r) => `${r.maxX - r.minX + 1}×${r.maxY - r.minY + 1}`)
    .join('、');
  bi.template.textContent = `样图 ${biTemplate.name}（${biTemplate.w}×${biTemplate.h}），${biTemplate.regions.length} 处位置：${boxes}。按相对位置套用到每张图，尺寸不同会自动缩放。`;
}

function biModeChanged() {
  const tiled = bi.mode.value === 'tiled';
  bi.pol.hidden = !tiled;
  bi.take.hidden = tiled;
  bi.same.hidden = tiled;
  biUpdateTemplate();
  biUpdateInfo();
}

function biSelected() {
  return biItems.filter((it) => it.checked);
}

function biUpdateInfo(extra) {
  const sel = biSelected();
  const done = biItems.filter((it) => it.state === 'ok').length;
  const bad = biItems.filter((it) => it.state === 'err').length;
  const bits = [`共 ${biItems.length} 张，已选 ${sel.length} 张`];
  if (done || bad) bits.push(`成功 ${done} 张${bad ? `，失败 ${bad} 张` : ''}`);
  if (biOutDir) bits.push(`保存在 ${biOutDir}`);
  if (extra) bits.push(extra);
  bi.info.textContent = bits.join(' · ');
  bi.run.disabled = biRunning || !sel.length;
}

function biRender() {
  bi.list.innerHTML = '';
  biItems.forEach((it) => {
    const row = document.createElement('div');
    row.className = 'bi-item';
    const ratio = biLayout(it.width, it.height);
    // 长宽比和样图不同的图会标黄提示：套同一位置可能偏
    const mismatch = bi.mode.value === 'template' && biTemplate
      && ratio !== biLayout(biTemplate.w, biTemplate.h);

    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = it.checked;
    box.addEventListener('change', () => { it.checked = box.checked; biUpdateInfo(); });

    const thumb = document.createElement('img');
    thumb.className = 'bi-thumb';
    thumb.src = it.result || `/api/image/local?id=${encodeURIComponent(it.id)}`;
    thumb.alt = it.name;
    thumb.title = '点击看大图';
    thumb.addEventListener('click', () => window.open(thumb.src, '_blank'));

    const main = document.createElement('div');
    main.className = 'bi-main';
    const title = document.createElement('p');
    title.className = 'bi-title';
    title.textContent = it.name;
    const meta = document.createElement('p');
    meta.className = 'bi-meta';
    const bits = [`${it.width}×${it.height}`, fmtSize(it.size)];
    if (mismatch) bits.push('版式与样图不同，位置可能偏');
    if (it.note) bits.push(it.note);
    meta.textContent = bits.join(' · ');
    if (mismatch) meta.classList.add('warn-text');
    main.append(title, meta);

    const state = document.createElement('span');
    state.className = `bi-state ${it.state || 'idle'}`;
    state.textContent = { idle: '待处理', run: '处理中…', ok: '已完成', err: '失败', skip: '已跳过' }[it.state || 'idle'];

    row.append(box, thumb, main, state);
    it.row = row;
    it.stateEl = state;
    it.metaEl = meta;
    it.thumbEl = thumb;
    bi.list.append(row);
  });
  biUpdateInfo();
}

function biSetState(it, state, note) {
  it.state = state;
  if (note !== undefined) it.note = note;
  if (it.stateEl) {
    it.stateEl.className = `bi-state ${state}`;
    it.stateEl.textContent = { idle: '待处理', run: '处理中…', ok: '已完成', err: '失败', skip: '已跳过' }[state];
  }
  if (it.metaEl) {
    const ratio = biLayout(it.width, it.height);
    const mismatch = bi.mode.value === 'template' && biTemplate
      && ratio !== biLayout(biTemplate.w, biTemplate.h);
    const bits = [`${it.width}×${it.height}`, fmtSize(it.size)];
    if (mismatch) bits.push('版式与样图不同，位置可能偏');
    if (it.note) bits.push(it.note);
    it.metaEl.textContent = bits.join(' · ');
  }
}

async function biPickFolder() {
  bi.pick.disabled = true;
  const original = bi.pick.textContent;
  bi.pick.textContent = '请选择…';
  try {
    const res = await fetch('/api/image/pick-folder', { method: 'POST' });
    const data = await readJson(res);
    if (data.unsupported) { toast('当前环境打不开文件夹选择框', 'err'); return; }
    if (!data.path) return;
    await biScan(data.path);
  } catch (err) {
    toast('打开文件夹选择框失败', 'err');
  } finally {
    bi.pick.disabled = false;
    bi.pick.textContent = original;
  }
}

async function biScan(folder) {
  const res = await fetch('/api/image/scan', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folder }),
  });
  const data = await readJson(res);
  if (!res.ok) { toast(data.detail || '读文件夹失败', 'err'); return; }
  if (!data.items.length) { toast('这个文件夹里没有图片（支持 jpg / png / webp / bmp）', 'err'); return; }
  biFolder = data.folder;
  // 默认全选、状态 idle；result 存处理后的图，缩略图直接换成成品
  biItems = data.items.map((it) => ({ ...it, checked: true, state: 'idle', note: '', result: '' }));
  biOutDir = '';
  bi.open.disabled = true;
  bi.folder.textContent = `文件夹：${data.folder}`
    + (data.skipped ? ` · 另有 ${data.skipped} 张未列出（一次最多 ${data.limit} 张，或格式不支持）` : '');
  bi.empty.hidden = true;
  bi.work.hidden = false;
  biModeChanged();
  biRender();
  toast(`读到 ${biItems.length} 张图片`, 'ok');
}

function biScaleMask(tpl, w, h) {
  // 按相对位置把样图的每块蒙版缩放贴到目标尺寸
  const mask = new Uint8Array(w * h);
  const sx = w / tpl.w; const sy = h / tpl.h;
  tpl.regions.forEach((r) => {
    const x0 = Math.max(0, Math.round(r.minX * sx));
    const y0 = Math.max(0, Math.round(r.minY * sy));
    const x1 = Math.min(w - 1, Math.round((r.maxX + 1) * sx) - 1);
    const y1 = Math.min(h - 1, Math.round((r.maxY + 1) * sy) - 1);
    for (let y = y0; y <= y1; y++) {
      const row = y * w;
      for (let x = x0; x <= x1; x++) mask[row + x] = 1;
    }
  });
  return mask;
}

function biLoadImage(id) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('图片读不出来'));
    img.src = `/api/image/local?id=${encodeURIComponent(id)}`;
  });
}

function biStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `去水印_${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`;
}

async function biRun() {
  const sel = biSelected();
  if (!sel.length) { toast('先勾选要处理的图片', 'err'); return; }
  const tiled = bi.mode.value === 'tiled';
  if (!tiled && !biTemplate) { toast('先取一张样图的蒙版位置', 'err'); return; }

  biRunning = true;
  biStop = false;
  bi.run.disabled = true;
  bi.stop.disabled = false;
  bi.run.textContent = '处理中…';
  // 每批一个时间戳子文件夹，成品不和原图混在一起
  const sub = biStamp();
  const pol = bi.pol.value === 'dark' ? 'dark' : 'light';
  // 批量沿用单张卡片选的模式，两处保持一致
  const mode = im.mode.value;
  let ok = 0; let bad = 0; let skipped = 0;
  // 复用同一张离屏画布，逐张改尺寸，避免反复创建
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d', { willReadFrequently: true });

  for (let i = 0; i < sel.length; i++) {
    if (biStop) { skipped = sel.length - i; break; }
    const it = sel[i];
    biSetState(it, 'run', '');
    biUpdateInfo(`正在处理第 ${i + 1}/${sel.length} 张`);
    try {
      const img = await biLoadImage(it.id);
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0);
      const t0 = performance.now();
      let note;
      if (tiled) {
        const r = await wmSolveTiled(ctx, canvas.width, canvas.height, pol);
        note = `平铺扫描修复 ${r.repairedPixels} 像素`;
      } else {
        const mask = biScaleMask(biTemplate, canvas.width, canvas.height);
        const r = await wmSolveMask(ctx, canvas.width, canvas.height, mask, mode, 0);
        note = `${r.modes.join('＋')}修复 ${r.repairedPixels} 像素`;
        if (r.clusters > 1) note += `（${r.clusters} 处）`;
      }
      note += ` · ${Math.round(performance.now() - t0)} 毫秒`;
      const dataUrl = canvas.toDataURL('image/png');
      const base = it.name.replace(/\.[^.]+$/, '') || '图片';
      const res = await fetch('/api/image/save', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data_url: dataUrl, filename: `${base}_去水印.png`, subfolder: sub }),
      });
      const saved = await readJson(res);
      if (!res.ok) throw new Error(saved.detail || '保存失败');
      // 从返回路径里取出目录，供「打开文件夹」用
      biOutDir = saved.path.replace(/[\\/][^\\/]+$/, '');
      it.result = dataUrl;
      if (it.thumbEl) it.thumbEl.src = dataUrl;
      biSetState(it, 'ok', note);
      ok++;
    } catch (err) {
      biSetState(it, 'err', err.message);
      bad++;
    }
    biUpdateInfo(`正在处理第 ${Math.min(i + 1, sel.length)}/${sel.length} 张`);
    // 让界面有机会喘口气，长批次也不至于卡住
    await new Promise((r) => setTimeout(r, 0));
  }

  biRunning = false;
  bi.run.textContent = '开始批量处理';
  bi.stop.disabled = true;
  bi.open.disabled = !biOutDir;
  biUpdateInfo(skipped ? `已停止，剩 ${skipped} 张没处理` : '');
  toast(`批量完成：成功 ${ok} 张${bad ? `，失败 ${bad} 张` : ''}${skipped ? `，停止时剩 ${skipped} 张` : ''}`, bad ? 'err' : 'ok');
}

async function biOpenFolder() {
  try {
    await fetch('/api/open-folder', { method: 'POST' });
    toast('已打开下载目录，成品在里面的批次子文件夹', 'ok');
  } catch (err) {
    toast('打开目录失败', 'err');
  }
}

// ---------- 微信视频号 ----------

let wxItems = [];

function fmtDuration(sec) {
  if (!sec) return '';
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return m ? `${m}分${s}秒` : `${s}秒`;
}

function fmtSize(bytes) {
  if (!bytes) return '';
  return `${(bytes / 1048576).toFixed(1)}MB`;
}

function wxSelected() {
  return Array.from(el.wxList.querySelectorAll('input[type=checkbox]:checked'))
    .map((box) => box.dataset.ident);
}

function updateWxBatch() {
  const n = wxSelected().length;
  el.wxBatch.disabled = n === 0;
  el.wxBatch.textContent = n ? `下载选中 (${n})` : '下载选中';
}

function renderWx(items) {
  wxItems = items;
  el.wxList.innerHTML = '';
  el.wxEmpty.hidden = items.length > 0;

  items.forEach((v) => {
    const li = document.createElement('li');
    li.className = 'wx-item';

    const box = document.createElement('input');
    box.type = 'checkbox';
    box.dataset.ident = v.ident;
    box.addEventListener('change', updateWxBatch);

    const cover = document.createElement('img');
    cover.className = 'wx-cover';
    cover.alt = '';
    cover.loading = 'lazy';
    if (v.cover) {
      cover.src = `/api/wechat/cover?ident=${encodeURIComponent(v.ident)}`;
    } else {
      cover.hidden = true;
    }
    cover.addEventListener('error', () => { cover.hidden = true; });

    const main = document.createElement('div');
    main.className = 'wx-main';

    const title = document.createElement('p');
    title.className = 'wx-title';
    title.textContent = v.title || '（这条没取到标题，可按封面和时长辨认）';

    const meta = document.createElement('p');
    meta.className = 'wx-meta';
    const bits = [];
    if (v.author) bits.push(v.author);
    if (v.duration) bits.push(fmtDuration(v.duration));
    if (v.width && v.height) bits.push(`${v.width}×${v.height}`);
    if (v.file_size) bits.push(fmtSize(v.file_size));
    meta.textContent = bits.join(' · ');

    main.append(title, meta);

    const ops = document.createElement('div');
    ops.className = 'wx-ops';

    const sel = document.createElement('select');
    sel.className = 'wx-quality';
    const best = document.createElement('option');
    best.value = 'best';
    best.textContent = '最高画质';
    sel.appendChild(best);
    (v.qualities || [])
      .slice()
      .sort((a, b) => (b.height * b.width) - (a.height * a.width) || b.bitrate - a.bitrate)
      .forEach((q) => {
        const opt = document.createElement('option');
        opt.value = q.file_format;
        opt.textContent = `${q.width}×${q.height} ${q.codec} ${fmtSize(q.file_size)}`;
        sel.appendChild(opt);
      });

    const btn = document.createElement('button');
    btn.className = 'btn tiny primary';
    btn.textContent = '下载';
    btn.addEventListener('click', () => downloadWx(v.ident, sel.value, btn));

    ops.append(sel, btn);
    li.append(box, cover, main, ops);
    el.wxList.appendChild(li);
  });

  updateWxBatch();
}

async function loadWx(refresh = false) {
  el.wxRefresh.disabled = true;
  const original = el.wxRefresh.textContent;
  el.wxRefresh.textContent = refresh ? '读取中…' : original;
  try {
    const res = await fetch(`/api/wechat/played?refresh=${refresh ? 1 : 0}`);
    const data = await readJson(res);
    if (!res.ok) throw new Error(data.detail || '读取失败');
    renderWx(data.items || []);
    if (refresh) {
      toast(
        (data.items || []).length
          ? `读取到 ${data.items.length} 条视频`
          : '没有读取到视频。请先在电脑版微信里播放要保存的视频',
        (data.items || []).length ? 'ok' : 'err'
      );
    }
  } catch (err) {
    if (refresh) toast(err.message || '读取失败', 'err');
  } finally {
    el.wxRefresh.disabled = false;
    el.wxRefresh.textContent = original;
  }
}

async function downloadWx(ident, quality, btn) {
  if (btn) {
    btn.disabled = true;
    btn.textContent = '加入中…';
  }
  try {
    const res = await fetch('/api/wechat/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ident, quality }),
    });
    const data = await readJson(res);
    if (!res.ok) throw new Error(data.detail || '加入下载队列失败');
    startPolling();
    return true;
  } catch (err) {
    toast(err.message || '加入下载队列失败', 'err');
    return false;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = '下载';
    }
  }
}

el.wxRefresh.addEventListener('click', () => loadWx(true));

el.wxBatch.addEventListener('click', async () => {
  const picked = wxSelected();
  if (!picked.length) return;
  el.wxBatch.disabled = true;
  let ok = 0;
  for (const ident of picked) {
    const row = el.wxList.querySelector(`input[data-ident="${CSS.escape(ident)}"]`)
      ?.closest('.wx-item');
    const quality = row?.querySelector('.wx-quality')?.value || 'best';
    if (await downloadWx(ident, quality)) ok += 1;
  }
  toast(`已加入 ${ok} 条下载任务，进度见下方记录`, ok ? 'ok' : 'err');
  updateWxBatch();
});

// ---------- 记录 ----------

function renderTasks(tasks) {
  el.list.innerHTML = '';
  el.empty.hidden = tasks.length > 0;

  tasks.forEach((t) => {
    const li = document.createElement('li');
    li.className = 'task';

    const top = document.createElement('div');
    top.className = 'task-top';

    const title = document.createElement('p');
    title.className = 'task-title';
    title.textContent = t.title || t.url;

    const status = document.createElement('span');
    status.className = `task-status ${t.status}`;
    status.textContent = STATUS_TEXT[t.status] || t.status;

    top.append(title, status);

    const bar = document.createElement('div');
    bar.className = 'task-bar';
    const inner = document.createElement('i');
    // 进度封顶 100%，防止瞬时值越界把进度条撑破
    inner.style.width = `${Math.min(t.progress || 0, 100)}%`;
    bar.appendChild(inner);

    const foot = document.createElement('div');
    foot.className = 'task-foot';

    const info = document.createElement('span');
    info.className = t.status === 'failed' ? 'task-error' : '';
    if (t.status === 'failed' || t.status === 'cancelled') {
      info.textContent = t.error || '';
    } else if (t.status === 'downloading') {
      info.textContent = `${Math.round(t.progress || 0)}%　${t.speed || ''}`;
    } else {
      info.textContent = t.finished_at || '';
    }

    const ops = document.createElement('div');
    ops.className = 'task-ops';
    ops.appendChild(actionBtn('删除', () => removeTask(t.id), true));
    if (t.status === 'failed' || t.status === 'cancelled') {
      ops.appendChild(actionBtn('重试', () => retryTask(t.id)));
    }
    if (t.status === 'downloading' || t.status === 'queued') {
      ops.appendChild(actionBtn('取消', () => cancelTask(t.id)));
    }

    foot.append(info, ops);
    li.append(top, bar, foot);
    el.list.appendChild(li);
  });
}

function actionBtn(text, handler, danger = false) {
  const btn = document.createElement('button');
  btn.className = `link-btn${danger ? ' danger' : ''}`;
  btn.textContent = text;
  btn.addEventListener('click', handler);
  return btn;
}

async function loadTasks() {
  try {
    const res = await fetch('/api/tasks');
    const data = await readJson(res);
    renderTasks(data.tasks || []);

    // 没有排队或下载中的任务就停轮询，空闲时不空转
    const active = (data.tasks || []).some(
      (t) => t.status === 'downloading' || t.status === 'queued'
    );
    if (!active) stopPolling();
  } catch (err) {
    /* 界面保持原样，下一轮再试 */
  }
}

// 每秒拉一次任务列表；已在轮询就不重复开定时器
function startPolling() {
  if (polling) return;
  loadTasks();
  polling = setInterval(loadTasks, 1000);
}

function stopPolling() {
  if (!polling) return;
  clearInterval(polling);
  polling = null;
}

async function removeTask(id) {
  try {
    await fetch(`/api/tasks/${id}`, { method: 'DELETE' });
    toast('已删除这条记录', 'ok');
    loadTasks();
  } catch (err) {
    toast('删除失败', 'err');
  }
}

async function retryTask(id) {
  try {
    const res = await fetch(`/api/tasks/${id}/retry`, { method: 'POST' });
    if (res.ok) {
      toast('已重新加入下载队列', 'ok');
      startPolling();
      loadTasks();
    } else {
      toast('重试失败', 'err');
    }
  } catch (err) {
    toast('重试失败', 'err');
  }
}

async function cancelTask(id) {
  try {
    await fetch(`/api/tasks/${id}/cancel`, { method: 'POST' });
    toast('已取消下载', 'ok');
    loadTasks();
  } catch (err) {
    toast('取消失败', 'err');
  }
}

// ---------- 账号登录 ----------

function fmtTime(text) {
  if (!text) return '';
  return String(text).replace('T', ' ').slice(0, 16);
}

function renderAccounts(list) {
  if (!el.accountList) return;
  el.accountList.innerHTML = '';

  list.forEach((a) => {
    const li = document.createElement('li');
    li.className = 'account';

    const main = document.createElement('div');
    main.className = 'account-main';

    const name = document.createElement('p');
    name.className = 'account-name';

    const dot = document.createElement('span');
    dot.className = 'dot';
    if (a.state === 'waiting') {
      dot.classList.add('wait');
    } else if (a.logged_in) {
      dot.classList.add('on');
    } else {
      dot.classList.add('off');
    }

    const label = document.createElement('span');
    label.textContent = a.label;

    name.append(dot, label);

    const state = document.createElement('p');
    state.className = 'account-state';
    if (a.state === 'waiting') {
      state.textContent = a.message || '请在弹出的窗口里扫码';
    } else if (a.state === 'success') {
      state.textContent = a.message || '登录成功';
      state.classList.add('ok');
    } else if (a.state === 'failed') {
      state.textContent = a.message || '登录没有完成';
      state.classList.add('warn');
    } else if (a.logged_in) {
      const when = fmtTime(a.login_time);
      state.textContent = when ? `已登录 · ${when}` : '已登录';
      state.classList.add('ok');
    } else {
      state.textContent = a.tip || '未登录';
    }

    main.append(name, state);

    const ops = document.createElement('div');
    ops.className = 'account-ops';

    if (a.state === 'waiting') {
      ops.appendChild(accountBtn('我已扫码', () => confirmAccount(a.key)));
      ops.appendChild(accountBtn('取消', () => cancelAccount(a.key), true));
    } else {
      ops.appendChild(accountBtn(a.logged_in ? '重新扫码' : '扫码登录', () => startAccount(a.key)));
      if (a.logged_in) {
        const out = document.createElement('button');
        out.className = 'link-btn danger';
        out.textContent = '退出';
        out.addEventListener('click', () => logoutAccount(a.key));
        ops.appendChild(out);
      }
    }

    li.append(main, ops);
    el.accountList.appendChild(li);
  });
}

function accountBtn(text, handler, ghost = false) {
  const btn = document.createElement('button');
  btn.className = `btn tiny${ghost ? ' ghost' : ' primary'}`;
  btn.textContent = text;
  btn.addEventListener('click', handler);
  return btn;
}

let accountTimer = null;

async function loadAccounts() {
  try {
    const res = await fetch('/api/accounts');
    const data = await readJson(res);
    const list = data.accounts || [];
    renderAccounts(list);

    // 只有正在等扫码时才轮询账号状态，扫完自动停
    if (list.some((a) => a.state === 'waiting')) {
      startAccountPolling();
    } else {
      stopAccountPolling();
    }
  } catch (err) {
    /* 下一轮再试 */
  }
}

function startAccountPolling() {
  if (accountTimer) return;
  accountTimer = setInterval(loadAccounts, 1500);
}

function stopAccountPolling() {
  if (!accountTimer) return;
  clearInterval(accountTimer);
  accountTimer = null;
}

async function startAccount(key) {
  try {
    const res = await fetch(`/api/accounts/${key}/login`, { method: 'POST' });
    if (!res.ok) {
      const data = await readJson(res).catch(() => ({}));
      throw new Error(data.detail || '启动登录失败');
    }
    toast('登录窗口已打开，请在窗口里扫码', 'ok');
    loadAccounts();
  } catch (err) {
    toast(err.message || '启动登录失败', 'err');
  }
}

async function confirmAccount(key) {
  try {
    await fetch(`/api/accounts/${key}/confirm`, { method: 'POST' });
    toast('正在保存登录凭证', 'ok');
    // 后端要等几秒才把凭证落盘，延迟再查一次状态
    setTimeout(loadAccounts, 1500);
  } catch (err) {
    toast('保存失败', 'err');
  }
}

async function cancelAccount(key) {  try {
    await fetch(`/api/accounts/${key}/cancel`, { method: 'POST' });
    toast('已取消扫码', 'ok');
    loadAccounts();
  } catch (err) {
    toast('取消失败', 'err');
  }
}

async function logoutAccount(key) {
  try {
    await fetch(`/api/accounts/${key}/logout`, { method: 'POST' });
    toast('已清除本机保存的登录凭证', 'ok');
    loadAccounts();
    loadConfig();
  } catch (err) {
    toast('退出失败', 'err');
  }
}

// ---------- 设置 ----------

async function loadConfig() {
  // 浏览器可选项由后端按本机实际装了哪些给出
  const cfg = await (await fetch('/api/config')).json();

  el.setDir.value = cfg.download_dir || '';
  el.setConcurrent.value = String(cfg.max_concurrent);
  el.setAuthor.checked = Boolean(cfg.filename_with_author);

  if (el.cookieStatus) {
    if (cfg.cookie_file_ready) {
      el.cookieStatus.textContent = '已有登录凭证，需要登录的平台会优先使用它。';
      el.cookieStatus.classList.add('ok');
    } else {
      el.cookieStatus.textContent = '还没有登录凭证。抖音、微博、快手不用登录；B站、小红书建议在上方「账号登录」里扫码。';
      el.cookieStatus.classList.remove('ok');
    }
  }

  el.setBrowser.innerHTML = '';
  (cfg.browser_choices || []).forEach((b) => {
    const opt = document.createElement('option');
    opt.value = b.value;
    opt.textContent = b.label;
    if (cfg.browser === b.value) opt.selected = true;
    el.setBrowser.appendChild(opt);
  });
}

async function pickFolder() {
  el.pickDir.disabled = true;
  const original = el.pickDir.textContent;
  el.pickDir.textContent = '请选择…';

  try {
    const res = await fetch('/api/pick-folder', { method: 'POST' });
    const data = await readJson(res);

    if (data.unsupported) {
      toast('当前环境无法打开文件夹选择框', 'err');
      return;
    }
    if (data.path) {
      el.setDir.value = data.path;
      toast('已选择，记得点“保存设置”生效', 'ok');
    }
  } catch (err) {
    toast('打开文件夹选择框失败', 'err');
  } finally {
    el.pickDir.disabled = false;
    el.pickDir.textContent = original;
  }
}

async function saveConfig() {
  const body = {
    browser: el.setBrowser.value,
    max_concurrent: Number(el.setConcurrent.value),
    filename_with_author: el.setAuthor.checked,
    download_dir: el.setDir.value.trim(),
  };

  try {
    const res = await fetch('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.ok) {
      toast('设置已保存', 'ok');
    } else {
      toast('保存失败，请检查下载目录是否有效', 'err');
    }
  } catch (err) {
    toast('保存失败', 'err');
  }
}

// ---------- 事件 ----------

el.parse.addEventListener('click', handleParse);
el.download.addEventListener('click', handleDownload);
el.pickDir.addEventListener('click', pickFolder);
el.saveConfig.addEventListener('click', saveConfig);

el.clear.addEventListener('click', () => {
  el.input.value = '';
  el.result.hidden = true;
  el.batch.hidden = true;
  batchItems = [];
  currentMeta = null;
  hideNotice();
  toast('已清空', 'ok');
  el.input.focus();
});

el.batchToggle.addEventListener('click', () => {
  const ready = batchItems.filter((it) => it.status === 'ok');
  const allOn = ready.length > 0 && ready.every((it) => it.box.checked);
  ready.forEach((it) => { it.box.checked = !allOn; });
  updateBatchBar();
});

el.batchDownload.addEventListener('click', () => submitBatch(batchSelected(), null));

el.profileBtn.addEventListener('click', () => loadProfile(24));
el.profileUrl.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') loadProfile(24);
});
el.pfMore.addEventListener('click', () => {
  // 每次多要 24 条、最多 200：重新读一遍主页，不是接着上次的位置滚
  const have = pfData ? pfData.items.length : 24;
  loadProfile(Math.min(have + 24, 200));
});
el.pfToggle.addEventListener('click', () => {
  if (!pfData) return;
  const allOn = pfSelected.size > 0;
  pfSelected.clear();
  el.pfList.querySelectorAll('.pf-item').forEach((li) => {
    const idx = Number(li.dataset.idx);
    if (!allOn) pfSelected.add(idx);
    li.querySelector('.pf-check').checked = !allOn;
  });
  updatePfBar();
});
el.pfDownload.addEventListener('click', submitProfile);
el.pfFav.addEventListener('click', toggleFavorite);

im.pick.addEventListener('click', () => im.file.click());
im.file.addEventListener('change', () => {
  if (im.file.files && im.file.files[0]) imLoadFile(im.file.files[0]);
  im.file.value = '';
});
im.card.addEventListener('dragover', (e) => { e.preventDefault(); im.card.classList.add('dragover'); });
im.card.addEventListener('dragleave', () => im.card.classList.remove('dragover'));
im.card.addEventListener('drop', (e) => {
  e.preventDefault();
  im.card.classList.remove('dragover');
  const f = e.dataTransfer.files && e.dataTransfer.files[0];
  if (f) imLoadFile(f);
});
im.brush.addEventListener('click', () => imSetTool('brush'));
im.rect.addEventListener('click', () => imSetTool('rect'));
im.erase.addEventListener('click', () => imSetTool('erase'));
im.stage.addEventListener('pointerdown', imPointerDown);
im.stage.addEventListener('pointermove', imPointerMove);
im.stage.addEventListener('pointerup', imPointerUp);
im.stage.addEventListener('pointercancel', imPointerUp);
im.undo.addEventListener('click', () => {
  if (!imMask || !imHistory.length) { toast('没有可撤销的涂抹', 'err'); return; }
  imMask = imHistory.pop();
  imPaintOverlay();
  imUpdateInfo();
});
im.clear.addEventListener('click', () => {
  if (!imMask) return;
  imPushHistory();
  imMask.fill(0);
  imPaintOverlay();
  imUpdateInfo();
  toast('蒙版已清空', 'ok');
});
im.run.addEventListener('click', imProcess);
im.tiled.addEventListener('click', imTiled);
// 换个种子重算，需要先重新涂蒙版（上一次处理完已清空）
im.retry.addEventListener('click', () => { imSeed += 1; toast('换一批纹理再算一次，先涂要处理的区域', 'ok'); imUpdateInfo(`第 ${imSeed + 1} 次尝试`); });
im.reset.addEventListener('click', () => {
  if (!imOriginal) return;
  imCtx().putImageData(imOriginal, 0, 0);
  imMask.fill(0);
  imHistory = [];
  imSeed = 0;
  imDirty = false;
  imPaintOverlay();
  im.save.disabled = true;
  im.compare.disabled = true;
  im.retry.disabled = true;
  imUpdateInfo();
  toast('已还原成原图', 'ok');
});
im.compare.addEventListener('pointerdown', () => imShowOriginal(true));
im.compare.addEventListener('pointerup', () => imShowOriginal(false));
im.compare.addEventListener('pointerleave', () => imShowOriginal(false));
im.save.addEventListener('click', imSave);
window.addEventListener('resize', imFit);

bi.pick.addEventListener('click', biPickFolder);
bi.mode.addEventListener('change', biModeChanged);
bi.take.addEventListener('click', biTakeTemplate);
bi.all.addEventListener('click', () => { biItems.forEach((it) => { it.checked = true; }); biRender(); });
bi.none.addEventListener('click', () => { biItems.forEach((it) => { it.checked = false; }); biRender(); });
bi.same.addEventListener('click', () => {
  if (!biTemplate) { toast('先取一张样图，才知道按哪个版式筛', 'err'); return; }
  // 按长宽比筛同版式：比例一致的图，水印相对位置才大概率相同
  const want = biLayout(biTemplate.w, biTemplate.h);
  let n = 0;
  biItems.forEach((it) => {
    it.checked = biLayout(it.width, it.height) === want;
    if (it.checked) n++;
  });
  biRender();
  toast(`已选中 ${n} 张与样图同版式的图片`, 'ok');
});
bi.run.addEventListener('click', biRun);
bi.stop.addEventListener('click', () => { biStop = true; bi.stop.disabled = true; toast('正在停下，当前这张算完就停', 'ok'); });
bi.open.addEventListener('click', biOpenFolder);

el.paste.addEventListener('click', async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      el.input.value = text.trim();
      el.input.focus();
      toast('已粘贴', 'ok');
    } else {
      toast('剪贴板里没有内容', 'err');
    }
  } catch (err) {
    toast('浏览器没有授权读取剪贴板，请直接按 Ctrl+V 粘贴', 'err');
  }
});

el.input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) handleParse();
});

el.openFolder.addEventListener('click', async () => {
  try {
    await fetch('/api/open-folder', { method: 'POST' });
    toast('已打开下载目录', 'ok');
  } catch (err) {
    toast('打开目录失败', 'err');
  }
});

el.clearHistory.addEventListener('click', async () => {
  try {
    const res = await fetch('/api/tasks/clear', { method: 'POST' });
    const data = await readJson(res);
    toast(`已清理 ${data.removed || 0} 条记录`, 'ok');
    loadTasks();
  } catch (err) {
    toast('清理失败', 'err');
  }
});

// 交给别人前的一键清理：先二次确认，成功后把账号、记录、收藏一并刷新
document.getElementById('reset-all').addEventListener('click', async () => {
  const ok = window.confirm(
    '恢复默认状态：把工具变回刚拿到手的样子。\n\n' +
    '会清掉：全部扫码登录信息、下载记录、收藏的博主、运行日志、本机路径记录，设置回到默认。\n\n' +
    '不会动：已经下载到硬盘的视频和图片。\n\n' +
    '打包发给别人之前点一次就行。确定恢复吗？'
  );
  if (!ok) return;
  try {
    const res = await fetch('/api/reset', { method: 'POST' });
    if (!res.ok) throw new Error('恢复失败');
    const data = await readJson(res);
    const logs = data.removed_logs ? `，清掉 ${data.removed_logs} 个日志文件` : '';
    toast(`已恢复默认状态${logs}，可以打包发给别人了`, 'ok');
    loadAccounts();
    loadConfig();
    loadTasks();
    pfData = null;
    pfSelected.clear();
    el.profileResult.hidden = true;
    el.profileUrl.value = '';
    loadFavorites();
  } catch (err) {
    toast(err.message || '恢复失败', 'err');
  }
});

// 首屏依次拉设置、记录、账号、视频号列表和收藏，各自失败不影响其它卡片
loadConfig();
loadTasks();
loadAccounts();
loadWx(false);
loadFavorites();

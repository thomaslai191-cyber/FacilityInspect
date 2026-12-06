/* 内部工单 —— F2 离线暂存与自动补交（车间只有 Android）
 *
 * 依赖：无。不引外部脚本源、不引构建链，单文件手写（Done-When d 的 grep 口径）。
 * 逻辑抄自 jakearchibald/idb（https://github.com/jakearchibald/idb ，ISC）——
 *   只抄它做的那一件事：把 IndexedDB 的 request 事件包成 Promise（见下面 req2p / openDB）。
 *   没有引入它的代码文件，也没有引它的打包版。
 *
 * 队列：库 facility-inspect-offline / store pending / 主键 key = `设备code|检查项id|日期`
 *   值：{key, equipment_id, eq_code, check_item_id, reading_date, value_number, value_text,
 *        recorded_by, note, client_ts, tries}
 * 重放：window 'online' 事件 + 每 60s 一次轻量探测（HEAD /api/readings?equipment_id=1），
 *   探测成功就按 (设备,日期) 分组 POST 到现有 /api/readings/batch —— 服务端
 *   ON CONFLICT(equipment_id,check_item_id,reading_date) DO UPDATE 天然去重，所以补交不需要新接口。
 * 注意：IndexedDB 按 origin 隔离，换端口/换地址就是另一个队列；离线录入的数据只在
 *   同一 origin 下才会自动补交。
 */
const OFF_DB = 'facility-inspect-offline';
const OFF_STORE = 'pending';

function req2p(req) {
  return new Promise((res, rej) => {
    req.onsuccess = () => res(req.result);
    req.onerror = () => rej(req.error);
  });
}

function openDB() {
  return new Promise((res, rej) => {
    const rq = indexedDB.open(OFF_DB, 1);
    rq.onupgradeneeded = (ev) => {
      const db = ev.target.result;
      if (!db.objectStoreNames.contains(OFF_STORE)) {
        db.createObjectStore(OFF_STORE, { keyPath: 'key' });
      }
    };
    rq.onsuccess = () => res(rq.result);
    rq.onerror = () => rej(rq.error);
  });
}

async function tx(mode, fn) {
  const db = await openDB();
  try {
    const t = db.transaction(OFF_STORE, mode);
    const out = fn(t.objectStore(OFF_STORE));
    // 等事务真正确认提交（写完就 close 会丢数据）：优先用 tx.done，没有就手接事件
    await (t.done || new Promise((r, j) => {
      t.oncomplete = () => r(); t.onerror = () => j(t.error); t.onabort = () => j(t.error);
    }));
    return out;
  } finally {
    db.close();
  }
}

function qKey(eqCode, itemId, date) { return eqCode + '|' + itemId + '|' + date; }

async function offlinePut(rec) {
  return tx('readwrite', (st) => { st.put(rec); return rec.key; });
}
async function offlineAll() {
  return tx('readonly', (st) => req2p(st.getAll()));
}
async function offlineDel(key) {
  return tx('readwrite', (st) => { st.delete(key); return key; });
}
async function offlineCount() {
  return tx('readonly', (st) => req2p(st.count()));
}

/* 提交失败时按"一项一条"入队（键里带检查项 id，天然同项同日只留最新一条） */
async function enqueueBatch(eqCode, equipmentId, readingDate, recordedBy, readings) {
  let n = 0;
  for (const r of readings) {
    const rec = {
      key: qKey(eqCode, r.check_item_id, readingDate),
      equipment_id: equipmentId, eq_code: eqCode, check_item_id: r.check_item_id,
      reading_date: readingDate, value_number: (r.value_number === undefined ? null : r.value_number),
      value_text: r.value_text || null, recorded_by: recordedBy || '', note: r.note || '',
      client_ts: new Date().toISOString(), tries: 0,
    };
    await offlinePut(rec); n++;
  }
  return n;
}

function groupForReplay(all) {
  const g = {};
  for (const rec of all) {
    const k = rec.equipment_id + '@' + rec.reading_date;
    (g[k] = g[k] || { equipment_id: rec.equipment_id, reading_date: rec.reading_date, items: [], keys: [] });
    g[k].items.push({
      check_item_id: rec.check_item_id, value_number: rec.value_number, value_text: rec.value_text,
      note: rec.note, recorded_by: rec.recorded_by,
    });
    g[k].keys.push(rec.key);
  }
  return Object.values(g);
}

let replaying = false;

async function probeOnline() {
  try {
    const r = await fetch('/api/readings?equipment_id=1&lang=' + (typeof PI_LANG !== 'undefined' ? PI_LANG : 'zh'),
                          { method: 'HEAD', cache: 'no-store' });
    return r.ok || r.status < 500;
  } catch (e) {
    return false;
  }
}

async function replayOffline(onDone) {
  if (replaying) return { sent: 0, left: await offlineCount(), skipped: 'already-running' };
  replaying = true;
  let sent = 0, failed = 0, left = 0;
  try {
    const all = await offlineAll();
    if (!all.length) { if (onDone) onDone(0); return { sent: 0, left: 0 }; }
    if (!await probeOnline()) {
      left = all.length;
      return { sent: 0, left, skipped: 'offline' };
    }
    for (const grp of groupForReplay(all)) {
      try {
        const r = await fetch('/api/readings/batch', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            equipment_id: grp.equipment_id, reading_date: grp.reading_date,
            recorded_by: grp.items[0].recorded_by, readings: grp.items,
          }),
        });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        for (const k of grp.keys) await offlineDel(k);
        sent += grp.keys.length;
      } catch (e) {
        failed += grp.keys.length;
        for (const rec of all.filter(x => grp.keys.includes(x.key))) {
          await offlinePut(Object.assign({}, rec, { tries: (rec.tries || 0) + 1, last_error: String(e.message || e) }));
        }
      }
    }
    left = await offlineCount();
    if (onDone) onDone(left, sent, failed);
    return { sent, left, failed };
  } finally {
    replaying = false;
  }
}

/* 角标：页面顶部常驻「待补交 N 条」，N=0 时隐藏 */
async function renderOfflineBadge(elId) {
  const el = document.getElementById(elId || 'offlineBadge');
  if (!el) return 0;
  let n = 0;
  try { n = await offlineCount(); } catch (e) { n = 0; }
  el.textContent = t('offline.badge', {n: n});
  el.style.display = n ? 'inline-flex' : 'none';
  el.title = n ? t('offline.title') : '';
  return n;
}

function startOfflineAutoloop(elId, onRefresh, onReplayed) {
  const after = (left, sent, failed) => { renderOfflineBadge(elId); if (sent && onReplayed) onReplayed(sent); if (onRefresh) onRefresh(); };
  window.addEventListener('online', () => replayOffline(after));
  window.addEventListener('offline', () => renderOfflineBadge(elId));
  setInterval(() => replayOffline(after), 60000);
  const el = document.getElementById(elId);
  if (el) el.onclick = () => replayOffline(after);
  renderOfflineBadge(elId);
  replayOffline(() => renderOfflineBadge(elId));
}

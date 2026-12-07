/* 采集设备档案 UI。
 *
 * 铁律在界面上的落点：
 *   · 功能码下拉**只有 0x01/0x02/0x03/0x04**（读）。写码在库层也进不去，这里是第一道眼。
 *   · host / COM / 站号 / 寄存器 / 字序 / 倍率 / 周期 / 映射项全部是表单字段，
 *     一个都不写死 —— 公开版给别人用，别人填自己的设备。
 *   · token 明文只在创建/轮换那一刻显示一次，页面不存、日志不打。
 */
const COL = { devs: [], pts: [], selDev: null, equip: [], items: [] };

async function cFetch(path, method, body) {
  const opt = { method, headers: { 'Content-Type': 'application/json', 'X-Role': role === 'manager' ? 'manager' : 'tech' } };
  if (body !== undefined) opt.body = JSON.stringify(body);
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = j.detail;
    throw new Error(typeof d === 'string' ? d : JSON.stringify(d));
  }
  return j;
}
function sel(name, label, opts, val) {
  return '<label class="muted">' + esc(label) + '</label><select data-f="' + name + '">' +
    opts.map(o => '<option value="' + esc(o[0]) + '"' + (String(o[0]) === String(val == null ? '' : val) ? ' selected' : '') + '>' + esc(o[1]) + '</option>').join('') + '</select>';
}
function inp(name, label, val, type) {
  return '<label class="muted">' + esc(label) + '</label><input type="' + (type || 'text') + '" data-f="' + name + '" value="' + (val == null ? '' : esc(val)) + '">';
}
const PL_KEY = { yes: 'col.pl_yes', no: 'col.pl_no', unknown: 'col.pl_unknown' };
const KINDS = () => [['none', t('col.kNone')], ['modbus_tcp', 'Modbus TCP'], ['modbus_rtu_over_tcp', 'Modbus RTU over TCP'],
                     ['rtu_serial', t('col.kRtu')], ['esp32_push', t('col.kPush')], ['daikin_local', t('col.kDaikin')]];

function paintRole(){
  const l = document.getElementById('roleLabel'), b = document.getElementById('roleToggle');
  if (l) l.textContent = role === 'manager' ? t('dash.roleManager') : t('dash.roleTech');
  if (b) b.textContent = role === 'manager' ? t('dash.toTech') : t('dash.toManager');
}

async function loadCollect() {
  const q = document.getElementById('showOff').checked ? '?all=1' : '';
  try {
    COL.devs = await cFetch('/api/collect/devices' + q);
    const e = await cFetch('/api/equipment?all=1&lang=' + PI_LANG);
    COL.equip = e.equipment || [];
  } catch (err) { flash('bad', esc(err.message)); return; }
  document.getElementById('today').textContent = new Date().toLocaleDateString('sv');
  document.getElementById('colHint').textContent = t('col.hintN', { a: COL.devs.length });
  const tb = document.getElementById('devTbl');
  if (!COL.devs.length) { tb.innerHTML = '<tr><td colspan=14 class="muted">' + esc(t('col.none')) + '</td></tr>'; return; }
  tb.innerHTML = COL.devs.map(d => '<tr' + (d.id === COL.selDev ? ' class="sel"' : '') + '>' +
    '<td><a href="#" data-dev="' + d.id + '">' + esc(d.equipment_code) + '</a> <span class="muted">' + esc(d.equipment_name) + '</span></td>' +
    '<td class="muted">' + esc(d.conn_kind) + '</td>' +
    '<td class="mono">' + esc(d.host ? (d.host + (d.port ? ':' + d.port : '')) : (d.serial_port || '—')) + '</td>' +
    '<td class="num">' + (d.unit_id == null ? '—' : d.unit_id) + '</td>' +
    '<td>' + esc(d.controller_model || t('col.unverified')) + '</td>' +
    '<td class="muted">' + esc(d.iface || '—') + '</td>' +
    '<td class="muted">' + esc(t(PL_KEY[d.pointlist_available] || 'col.pl_unknown')) + '</td>' +
    '<td class="num">' + d.n_points + '</td>' +
    '<td class="num">' + d.n_rows + '</td>' +
    '<td class="muted mono">' + (d.last_ok_at ? esc(relAgo(d.last_ok_at)) : '—') +
      (d.last_value != null && d.last_value !== '' ? ' · ' + esc(d.last_value) : '') + '</td>' +
    '<td class="num' + ((d.max_consec_fails || 0) > 0 ? ' tick n' : '') + '">' + (d.max_consec_fails || 0) + '</td>' +
    '<td>' + (d.has_token ? '<span class="tick y">' + esc(t('col.tokenOn')) + '</span>' : '<span class="muted">' + esc(t('col.tokenOff')) + '</span>') + '</td>' +
    '<td class="tick ' + (d.enabled ? 'y' : 'n') + '">' + esc(d.enabled ? t('dash.on') : t('dash.off')) + '</td>' +
    '<td class="row"><button class="sm" data-edit="' + d.id + '">' + esc(t('dash.edit')) + '</button>' +
      (role === 'manager' ? '<button class="sm" data-unit="' + d.id + '">' + esc(t('col.addUnit')) + '</button>' +
        '<button class="sm" data-tok="' + d.id + '">' + esc(t('col.token')) + '</button>' +
        '<button class="sm" data-off="' + d.id + '" data-on="' + d.enabled + '">' + esc(d.enabled ? t('dash.disable') : t('dash.enable')) + '</button>' : '') +
    '</td></tr>').join('');
  document.querySelectorAll('[data-dev]').forEach(a => a.onclick = ev => { ev.preventDefault(); COL.selDev = +a.dataset.dev; openPoints(); });
  document.querySelectorAll('[data-edit]').forEach(b => b.onclick = () => devForm(COL.devs.find(x => x.id === +b.dataset.edit)));
  // R3：同机再加站号 —— 预填设备/host/port，站号留空，避免现场手抄 IP 抄错
  document.querySelectorAll('[data-unit]').forEach(b => b.onclick = () => {
    const d = COL.devs.find(x => x.id === +b.dataset.unit) || {};
    devForm(null, d);
  });
  document.querySelectorAll('[data-tok]').forEach(b => b.onclick = () => tokenFlow(+b.dataset.tok));
  document.querySelectorAll('[data-off]').forEach(b => b.onclick = async () => {
    try {
      await cFetch('/api/collect/devices/' + b.dataset.off, 'PATCH', { enabled: b.dataset.on === '1' ? 0 : 1 });
      flash('ok', esc(t('dash.saved'))); loadCollect();
    } catch (err) { flash('bad', esc(err.message)); }
  });
}

function devForm(d, cloneFrom) {
  d = d || null;
  const cf = cloneFrom || null;                 // R3：从已有档案复制设备与地址，只换站号
  const eqOpts = COL.equip.map(e => [e.id, e.code + ' ' + e.name]);
  const form = (d ? '' : sel('equipment_id', t('col.dev'), eqOpts, cf ? String(cf.equipment_id) : '')) +
    sel('conn_kind', t('col.kind'), KINDS(), cf ? cf.conn_kind : (d ? d.conn_kind : 'modbus_tcp')) +
    inp('host', t('col.host'), cf ? (cf.host || '') : (d ? d.host : '')) +
    inp('port', t('col.port'), cf ? (cf.port || 502) : (d ? d.port : 502), 'number') +
    inp('serial_port', t('col.com'), d ? d.serial_port : '') +
    inp('baudrate', t('col.baud'), d ? d.baudrate : 9600, 'number') +
    sel('parity', t('col.parity'), [['E', 'Even'], ['N', 'None'], ['O', 'Odd']], d ? d.parity : 'E') +
    inp('unit_id', t('col.unit'), d ? d.unit_id : '', 'number') +   // clone 时故意留空：站号必须现场填或从扫描带入
    inp('rs485_bus_key', t('col.bus'), d ? d.rs485_bus_key : '') +
    inp('controller_model', t('col.model'), d ? d.controller_model : '') +
    sel('iface', t('col.iface'), [['', '—'], ['RS485', 'RS485'], ['Ethernet', 'Ethernet'], ['WiFi', 'WiFi'], ['none', t('col.ifNone')]], d ? d.iface : '') +
    sel('pointlist_available', t('col.pointlist'), [['unknown', t('col.pl_unknown')], ['yes', t('col.pl_yes')], ['no', t('col.pl_no')]], d ? d.pointlist_available : 'unknown') +
    inp('poll_seconds', t('col.period'), d ? d.poll_seconds : 300, 'number') +
    inp('notes', t('col.notes'), d ? d.notes : '');
  openMd((d ? t('dash.edit') : (cf ? t('col.addUnit') : t('col.addDev'))) + ' · ' + t('col.title'), form);
  window.MD_HOOK = async v => {
    const body = { conn_kind: v.conn_kind, host: v.host || null, port: v.port ? +v.port : null,
      serial_port: v.serial_port || null, baudrate: v.baudrate ? +v.baudrate : 9600, parity: v.parity,
      unit_id: v.unit_id ? +v.unit_id : null, rs485_bus_key: v.rs485_bus_key || null,
      controller_model: v.controller_model || null, iface: v.iface || null,
      pointlist_available: v.pointlist_available, poll_seconds: v.poll_seconds ? +v.poll_seconds : 300,
      notes: v.notes || null };
    if (d) await cFetch('/api/collect/devices/' + d.id, 'PATCH', body);
    else { body.equipment_id = +v.equipment_id; body.enabled = 1; await cFetch('/api/collect/devices', 'POST', body); }
    await loadCollect();
  };
}

async function tokenFlow(id) {
  const form = '<div class="muted">' + esc(t('col.tokenNote')) + '</div>';
  openMd(t('col.token'), form);
  window.MD_HOOK = async () => {
    const r = await cFetch('/api/collect/devices/' + id + '/token', 'POST', {});
    document.getElementById('mdBody').innerHTML =
      '<label class="muted">' + esc(t('col.tokenOnce')) + '</label>' +
      '<input readonly value="' + esc(r.token) + '" onclick="this.select()" style="width:100%">' +
      '<div class="muted" style="margin-top:6px">' + esc(t('col.tokenHint')) + '</div>';
    document.getElementById('mdSave').style.display = 'none';
    flash('warn', esc(t('col.tokenCopy')));
  };
}

async function openPoints() {
  const d = COL.devs.find(x => x.id === COL.selDev); if (!d) return;
  document.getElementById('ptCard').style.display = '';
  document.getElementById('ptTitle').textContent = d.equipment_code + ' · ' + t('col.points');
  try { COL.pts = await cFetch('/api/collect/devices/' + d.id + '/points'); }
  catch (err) { flash('bad', esc(err.message)); return; }
  const e = await cFetch('/api/equipment/' + d.equipment_id + '/items?lang=' + PI_LANG);
  COL.items = e.items || [];
  document.getElementById('ptHint').textContent = t('col.ptHint', { a: COL.pts.length });
  document.getElementById('ptTbl').innerHTML = COL.pts.length ? COL.pts.map(p => '<tr>' +
    '<td>' + esc(p.item_name || '—') + '</td><td>' + esc(p.name || '—') + '</td>' +
    '<td class="mono">0x' + Number(p.fc).toString(16).padStart(2, '0').toUpperCase() + '</td>' +
    '<td class="num">' + p.register + '</td><td class="num">' + p.count + '</td>' +
    '<td class="muted">' + esc(p.dtype) + '</td><td class="muted">' + esc(p.word_order) + '</td>' +
    '<td class="num">' + p.scale + '</td><td class="num">' + p.offset + '</td>' +
    '<td class="muted">' + esc(p.unit || '—') + '</td><td class="num">' + (p.poll_seconds || '—') + '</td>' +
    '<td class="muted">' + esc((p.updated_at || p.created_at || '').slice(0, 16) + (p.updated_by ? ' · ' + p.updated_by : '')) + '</td>' +
    '<td>' + (p.consec_fails >= 3 ? '<span class="badge no">' + esc(t('col.down')) + '</span>' : '') +
      (p.last_error ? '<span class="muted">' + esc(String(p.last_error).slice(0, 40)) + '</span>' : '—') + '</td>' +
    '<td class="row">' + (role === 'manager' ? '<button class="sm" data-ptedit="' + p.id + '">' + esc(t('dash.edit')) + '</button>' +
      '<button class="sm" data-ptoff="' + p.id + '">' + esc(t('dash.disable')) + '</button>' : '') + '</td></tr>').join('')
    : '<tr><td colspan=14 class="muted">' + esc(t('col.ptNone')) + '</td></tr>';
  document.querySelectorAll('[data-ptedit]').forEach(b => b.onclick = () => ptForm(COL.pts.find(x => x.id === +b.dataset.ptedit)));
  document.querySelectorAll('[data-ptoff]').forEach(b => b.onclick = async () => {
    try { await cFetch('/api/collect/points/' + b.dataset.ptoff, 'DELETE'); flash('ok', esc(t('dash.saved'))); openPoints(); }
    catch (err) { flash('bad', esc(err.message)); }
  });
  document.getElementById('btnAddPt').onclick = () => ptForm(null);
}

function ptForm(p) {
  p = p || null;
  const itemOpts = COL.items.map(i => [i.id, i.item_name]);
  const form = sel('check_item_id', t('col.item'), itemOpts, p ? p.check_item_id : '') +
    inp('name', t('col.name'), p ? p.name : '') +
    sel('fc', t('col.fc'), [['3', '0x03 ' + t('col.fcHold')], ['4', '0x04 ' + t('col.fcInput')],
                            ['1', '0x01 ' + t('col.fcCoil')], ['2', '0x02 ' + t('col.fcDisc')]], p ? p.fc : 3) +
    inp('register', t('col.reg'), p ? p.register : 0, 'number') +
    inp('count', t('col.count'), p ? p.count : 1, 'number') +
    sel('dtype', t('col.dtype'), [['uint16', 'uint16'], ['int16', 'int16'], ['uint32', 'uint32'],
                                  ['int32', 'int32'], ['float32', 'float32'], ['bits', 'bits']], p ? p.dtype : 'uint16') +
    sel('word_order', t('col.word'), [['ABCD', 'ABCD'], ['CDAB', 'CDAB'], ['BADC', 'BADC'], ['DCBA', 'DCBA']], p ? p.word_order : 'ABCD') +
    inp('bit_index', t('col.bit'), p ? p.bit_index : '', 'number') +
    inp('scale', t('col.scale'), p ? p.scale : 1, 'number') +
    inp('offset', t('col.offset'), p ? p.offset : 0, 'number') +
    inp('unit', t('col.unit2'), p ? p.unit : '') +
    inp('enum_map', t('col.enum'), p ? p.enum_map : '') +
    inp('poll_seconds', t('col.period'), p ? p.poll_seconds : '', 'number');
  openMd((p ? t('dash.edit') : t('col.addPt')) + ' · ' + t('col.points'), form);
  window.MD_HOOK = async v => {
    const body = { check_item_id: +v.check_item_id, name: v.name || '', fc: +v.fc, register: +v.register,
      count: v.count ? +v.count : 1, dtype: v.dtype, word_order: v.word_order,
      bit_index: v.bit_index === '' ? null : +v.bit_index, scale: v.scale === '' ? 1 : +v.scale,
      offset: v.offset === '' ? 0 : +v.offset, unit: v.unit || null, enum_map: v.enum_map || null,
      poll_seconds: v.poll_seconds ? +v.poll_seconds : null };
    if (p) await cFetch('/api/collect/points/' + p.id, 'PATCH', body);
    else await cFetch('/api/collect/devices/' + COL.selDev + '/points', 'POST', body);
    await openPoints();
  };
}

async function runOnce() {
  try {
    const r = await cFetch('/api/collect/run-once', 'POST', {});
    flash('ok', esc(t('col.pollResult') + ' ' + Object.keys(r).map(k => k + '=' + r[k]).join(' · ')));
    loadCollect();
  } catch (err) { flash('bad', esc(err.message)); }
}

async function cfgForm() {
  const c = await cFetch('/api/collect/config');
  const form = inp('retention_days', t('col.retention'), c.retention_days, 'number') +
    sel('prune_enabled', t('col.pruneSwitch'), [['0', t('col.pruneOff')], ['1', t('col.pruneOn')]], c.prune_enabled) +
    '<div class="muted">' + esc(t('col.pruneNote')) + '</div>';
  openMd(t('col.cfg'), form);
  window.MD_HOOK = async v => {
    await cFetch('/api/collect/config', 'PATCH', { retention_days: +v.retention_days, prune_enabled: +v.prune_enabled });
    flash('ok', esc(t('dash.saved')));
  };
}

async function refreshStatus() {
  try {
    const st = await cFetch('/api/collect/status');
    const b = document.getElementById('colStatus');
    b.className = 'badge ' + (st.running ? 'yes' : 'no');
    b.textContent = st.running
      ? t('col.stRun', {n: st.rounds, s: st.stored, f: st.fails})
      : t('col.stStop');
    if (st.backoff_seconds) b.textContent += ' · ' + t('col.stBack', {s: st.backoff_seconds});
    if (st.last_error) b.textContent += ' · ' + t('col.stErr') + ': ' + String(st.last_error).slice(0, 40);
  } catch (e) { /* 状态取不到不影响页面主体 */ }
}

function relAgo(iso) {
  // R5③：现场看"多久没读到"比看时间戳有用，所以显示相对值
  const t = Date.parse(String(iso).replace(/(\d{4}-\d{2}-\d{2})/, '$1') + (/[zZ]$/.test(iso) ? '' : 'Z'));
  if (!isFinite(t)) return String(iso).slice(0, 16);
  const m = Math.max(0, Math.round((Date.now() - t) / 60000));
  if (m < 60) return m + 'm';
  if (m < 60 * 48) return Math.round(m / 60) + 'h';
  return Math.round(m / 1440) + 'd';
}

function unitCell(h) {
  // R4：三种情况必须分开写清楚 —— 没探 / 端口开但一个站号都不答 / 探到 N 个。
  // **绝不把"无响应"显示成站号 1**，那会让人以为已经配好了。
  const up = h.unit_probe || {};
  if (!up.attempted) return esc(t('col.unitNotProbed')) + (up.reason ? ' · ' + esc(up.reason) : '');
  // 状态标签已经说清"端口开但不答站号"时，reason 为空就别再拖一个孤零零的"·"（12-07 实测）
  if (!up.units || !up.units.length) return '<span class="muted">' + esc(t('col.unitNone')) +
    (up.reason ? ' · ' + esc(up.reason) : '') + '</span>';
  return up.units.map(u => '<label class="mono" style="display:inline-block;margin-right:6px">'
    + '<input type="checkbox" data-hu="' + esc(h.ip) + '" data-port="' + (up.port || 502)
    + '" value="' + u.unit + '" checked> ' + u.unit + '</label>').join('');
}

async function scanNet() {
  const box = document.getElementById('scanBox');
  box.style.display = '';
  box.innerHTML = '<div class="muted">' + esc(t('col.scanning')) + '</div>';
  try {
    const r = await cFetch('/api/collect/scan?limit=254', 'POST', {});
    if (!r.hosts || !r.hosts.length) {
      box.innerHTML = '<div class="result warn">' + esc(t('col.scanNone', {subnet: r.subnet || '', n: r.scanned || 0}))
        + '</div><div class="muted">' + esc(r.note || '') + '</div>';
      return;
    }
    box.innerHTML = '<div class="muted">' + esc(t('col.scanN', {a: r.hosts.length, b: r.scanned, s: r.subnet})) + '</div>'
      + '<table><thead><tr><th></th><th>IP</th><th>MAC</th><th>' + esc(t('col.scanPorts')) + '</th><th>'
      + esc(t('col.scanGuess')) + '</th><th></th></tr></thead><tbody>'
      + r.hosts.map((h, i) => '<tr><td><input type="checkbox" data-sel="' + i + '"'
        + (h.open_ports && h.open_ports.length ? ' checked' : '') + '></td><td class="mono">' + esc(h.ip)
        + '</td><td class="mono muted">' + esc(h.mac || '—') + '</td><td class="mono">'
        + esc((h.open_ports || []).join(', ') || '—') + '</td><td class="muted">' + esc(h.guess || '—')
        + (h.mdns_names && h.mdns_names.length ? '<br><span class="mono">' + esc(t('col.scanMdns')) + ': '
          + esc(h.mdns_names.join(', ')) + '</span>' : '')
        + '</td><td class="mono">' + unitCell(h)
        + '</td><td><button class="sm" data-units="' + i + '">' + esc(t('col.scanUnits')) + '</button></td></tr>').join('')
      + '</tbody></table><div class="row"><button class="sm" id="btnScanImport">'
      + esc(t('col.scanImport')) + '</button></div><div class="muted">' + esc(r.note || '') + '</div>'
      + '<div id="unitsOut"></div>';
    document.getElementById('btnScanImport').onclick = async () => {
      const pick = [...box.querySelectorAll('[data-sel]')].filter(c => c.checked)
        .map(c => r.hosts[+c.dataset.sel]);
      if (!pick.length) { flash('bad', esc(t('col.scanPick'))); return; }
      // R4：带上现场勾选的站号，一台机可以一次建多行档案（R3 之后库允许）
      const byIp = {};
      pick.forEach(h => { byIp[h.ip] = h; });
      const rows = [];
      box.querySelectorAll('[data-hu]').forEach(cb => {
        if (!cb.checked || !byIp[cb.dataset.hu]) return;
        const h = byIp[cb.dataset.hu];
        rows.push(Object.assign({}, h, {port: +cb.dataset.port, units: [Number(cb.value)]}));
      });
      // 没探到站号的主机仍按整台建一行（站号留空，让厂务现场补），但界面会标"站号未确认"
      pick.forEach(h => { if (!rows.some(x => x.ip === h.ip)) rows.push(Object.assign({}, h, {units: []})); });
      const out = await cFetch('/api/collect/scan/import', 'POST', {hosts: rows, conn_kind: 'modbus_tcp'});
      flash('ok', esc(t('col.scanMade', {n: (out.created || []).length}))
        + ((out.skipped || []).length ? ' · ' + esc(t('col.scanSkipN', {n: out.skipped.length})) : ''));
      loadCollect();
    };
    // 逐台只读探站号：把「哪台设备真的在应答 Modbus、哪些站号存在」变成现场能点一下看到的东西
    box.querySelectorAll('[data-units]').forEach(btn => {
      btn.onclick = async () => {
        const h = r.hosts[+btn.dataset.units];
        // 端口优先取扫到的 502/5020/5021，否则默认 502（Modbus TCP 标准口）
        const pt = (h.open_ports || []).find(x => [502, 5020, 5021].includes(+x)) || 502;
        const out = document.getElementById('unitsOut');
        out.innerHTML = '<div class="muted">' + esc(t('col.unitsProbing', {ip: h.ip, p: pt})) + '</div>';
        try {
          const u = await cFetch('/api/collect/scan-units?host=' + encodeURIComponent(h.ip)
            + '&port=' + pt + '&unit_min=1&unit_max=247', 'POST', {});
          if (!u.found) {
            out.innerHTML = '<div class="result warn">'
              + esc(t('col.unitsNone', {ip: h.ip, p: pt, n: u.scanned})) + '</div>';
            return;
          }
          out.innerHTML = '<div class="muted">'
            + esc(t('col.unitsFound', {ip: h.ip, p: pt, a: u.found, b: u.scanned, ms: u.timeout_ms}))
            + '</div><table><thead><tr><th>' + esc(t('col.thUnit')) + '</th><th>FC</th><th>'
            + esc(t('col.thAddr')) + '</th><th>' + esc(t('col.thRegs')) + '</th><th>ms</th></tr></thead><tbody>'
            + u.units.map(x => '<tr><td class="mono">' + x.unit + '</td><td class="mono">' + esc(String(x.fc))
              + '</td><td class="mono">' + x.address + '</td><td class="mono">' + (x.registers || []).join(' ')
              + '</td><td class="mono">' + (x.latency_ms == null ? '—' : x.latency_ms) + '</td></tr>').join('')
            + '</tbody></table><div class="muted">' + esc(u.note || '') + '</div>';
        } catch (e) { out.innerHTML = '<div class="result bad">' + esc(e.message) + '</div>'; }
      };
    });
  } catch (e) { box.innerHTML = '<div class="result bad">' + esc(e.message) + '</div>'; }
}

function setTxt(id, txt) {
  const el = document.getElementById(id);
  if (el) el.textContent = txt;
}

function paintLabels() {
  // 12-07 实测：切中/EN 后这几个按钮还是上一种语言 —— 它们的文案是 JS 设的，
  // applyI18n() 只重画 data-i18n 元素，所以必须显式重跑一遍。
  setTxt('btnScan', t('col.scanBtn'));
  setTxt('btnStart', t('col.startBtn'));
  setTxt('btnStop', t('col.stopBtn'));
  setTxt('mdSave', t('dash.save'));
  setTxt('mdCancel', t('dash.cancel'));
  setTxt('btnAddDev', t('col.addDev'));
  setTxt('btnRunOnce', t('col.runOnce'));
  setTxt('btnCfg', t('col.cfg'));
  setTxt('btnAddPt', t('col.addPt'));
  setTxt('btnClosePt', t('col.close'));
}

function bindCollect() {
  paintLabels();
  paintRole();
  // 12-07 回归：抽 paintLabels() 时把这段事件绑定一起删掉了 ⇒ 采集页"切换为管理者"点了没反应，
  // 扫描接口全部 403。文案与事件是两回事，重构时不能顺手删。
  const rt = document.getElementById('roleToggle');
  if (rt) rt.onclick = () => {
    role = role === 'manager' ? 'tech' : 'manager';
    localStorage.setItem('pi_role', role);
    paintRole(); loadCollect();
  };
  document.getElementById('btnAddDev').onclick = () => devForm(null);
  document.getElementById('btnRunOnce').onclick = runOnce;
  document.getElementById('btnCfg').onclick = cfgForm;
  document.getElementById('btnClosePt').onclick = () => { document.getElementById('ptCard').style.display = 'none'; COL.selDev = null; loadCollect(); };
  document.getElementById('btnScan').onclick = scanNet;
  document.getElementById('btnStart').onclick = async () => {
    try { await cFetch('/api/collect/start', 'POST', {}); flash('ok', esc(t('col.started'))); refreshStatus(); }
    catch (e) { flash('bad', esc(e.message)); }
  };
  document.getElementById('btnStop').onclick = async () => {
    try { await cFetch('/api/collect/stop', 'POST', {}); flash('ok', esc(t('col.stopped'))); refreshStatus(); }
    catch (e) { flash('bad', esc(e.message)); }
  };
  refreshStatus();
  setInterval(refreshStatus, 5000);
  document.getElementById('showOff').onchange = loadCollect;
  loadCollect();
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindCollect);
else bindCollect();

/* 内部工单 需求 C — 机器资料自编辑（挂在 /dashboard）
   写操作全部带 X-Role，服务端 auth.require_manager 是唯一闸；
   「删除」一律是软停用（is_active=0），历史读数不断链。 */
// 变量名必须与 dashboard.html 内联脚本错开：内联里已有 `editing`（改基准弹窗用）。
// 12-04 实测：两个 <script> 用同一个 let 名字会让后一个脚本直接 SyntaxError（页面静默半瘫）。
let MASTER = { eq: [], items: [] }, mdEditing = null, EQNAMES = [];

async function mgrFetch(path, method, body) {
  const opt = { method, headers: { 'Content-Type': 'application/json', 'X-Role': role === 'manager' ? 'manager' : 'tech' } };
  if (body !== undefined) opt.body = JSON.stringify(body);
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = j.detail;
    throw new Error(Array.isArray(d) ? ((d[0].msg || '') + ' @ ' + (d[0].loc || []).join('.')) : (d || ('HTTP ' + r.status)));
  }
  return j;
}
function fld(name, label, val, type) {
  const t = type || 'text';
  const lab = '<label class="muted">' + esc(label) + '</label>';
  if (t === 'select') {
    return lab + '<select data-f="' + name + '">' +
      '<option value="number"' + (val === 'number' ? ' selected' : '') + '>number（数值）</option>' +
      '<option value="select"' + (val === 'select' ? ' selected' : '') + '>select（文本）</option></select>';
  }
  return lab + '<input type="' + t + '" data-f="' + name + '" value="' + (val == null ? '' : esc(val)) + '">';
}
function eqForm(e) {
  e = e || {};
  return fld('name', '设备中文名 *', e.name) + fld('code', '编号 code *（QR 与告警都靠它）', e.code) +
    fld('category', '类别', e.category) + fld('location', '位置', e.location);
}
function itemForm(it) {
  it = it || {};
  const opts = EQNAMES.map(x => '<option value="' + x.id + '"' + (x.id === it.equipment_id ? ' selected' : '') + '>' +
    esc(x.name) + ' ' + esc(x.code) + '</option>').join('');
  return '<label class="muted">属于设备 *</label><select data-f="equipment_id">' + opts + '</select>' +
    fld('item_name', '检查项名 *', it.item_name) + fld('unit', '单位', it.unit) +
    fld('input_type', '类型', it.input_type || 'number', 'select') +
    '<div class="row">' + fld('min_safe', 'min_safe（数值项必填）', it.min_safe, 'number') +
    fld('max_safe', 'max_safe（数值项必填）', it.max_safe, 'number') + '</div>' +
    fld('options', 'select 选项（JSON 数组，首项=正常态）', it.options) +
    fld('out_of_range_action', '超范围处置文案', it.out_of_range_action) +
    '<div class="row">' + fld('is_cumulative', '累计量 0/1', (it.is_cumulative == null ? 0 : it.is_cumulative), 'number') +
    fld('sort_order', '排序 sort_order', (it.sort_order == null ? 0 : it.sort_order), 'number') + '</div>';
}
function openMd(title, form) {
  if (role !== 'manager') { flash('bad', '要编辑请先切到管理者角色'); return; }
  $('#mdTitle').textContent = title; $('#mdBody').innerHTML = form; $('#mdErr').textContent = '';
  $('#md').showModal();
}
function collect() {
  const o = {};
  document.querySelectorAll('#mdBody [data-f]').forEach(el => {
    const k = el.dataset.f, v = el.value;
    if (v === '') return;
    o[k] = (el.type === 'number') ? Number(v) : v;
  });
  return o;
}
async function loadMaster() {
  const showOff = document.getElementById('showOff').checked;
  const q = showOff ? '?all=1' : '';
  let e, it;
  try {
    e = await mgrFetch('/api/equipment' + q);
    it = await mgrFetch('/api/check-items/list' + q);
  } catch (err) { $('#eqTbl').innerHTML = '<tr><td colspan=7>读取失败：' + esc(err.message) + '</td></tr>'; return; }
  MASTER.eq = e.equipment || [];
  MASTER.items = it.items || [];
  EQNAMES = MASTER.eq.filter(x => x.is_active).map(x => ({ id: x.id, name: x.name, code: x.code }));
  $('#masterHint').textContent = role === 'manager'
    ? '管理者模式：' + MASTER.eq.length + ' 台 / ' + MASTER.items.length + ' 项'
    : '切到管理者才能编辑';
  $('#eqTbl').innerHTML = MASTER.eq.map(x => '<tr>' +
    '<td>' + esc(x.name) + '</td><td>' + esc(x.code) + '</td><td class="muted">' + esc(x.category || '—') + '</td>' +
    '<td class="muted">' + esc(x.location || '—') + '</td><td class="num">' + (x.items_total == null ? '—' : x.items_total) + '</td>' +
    '<td class="tick ' + (x.is_active ? 'y' : 'n') + '">' + (x.is_active ? '在用' : '已停用') + '</td>' +
    '<td class="row"><button class="sm" data-eqedit="' + x.id + '">改</button>' +
    (role === 'manager' ? '<button class="sm" data-eqoff="' + x.id + '" data-on="' + x.is_active + '">' + (x.is_active ? '停用' : '启用') + '</button>' : '') +
    '</td></tr>').join('');
  $('#itTbl').innerHTML = MASTER.items.map(x => '<tr>' +
    '<td>' + esc(x.item_name) + '</td><td class="muted">' + esc(x.equipment || '') + ' ' + esc(x.equipment_code || '') + '</td>' +
    '<td class="muted">' + esc(x.unit || '—') + '</td>' +
    '<td class="muted">' + (x.input_type === 'select' ? esc(x.options || '') : (esc(x.min_safe) + ' – ' + esc(x.max_safe))) + '</td>' +
    '<td class="muted">' + esc(x.input_type) + (x.is_cumulative ? '·累计' : '') + '</td>' +
    '<td class="tick ' + (x.is_active ? 'y' : 'n') + '">' + (x.is_active ? '在用' : '已停用') + '</td>' +
    '<td class="row"><button class="sm" data-itemedit="' + x.id + '">改</button>' +
    (role === 'manager' ? '<button class="sm" data-itemoff="' + x.id + '" data-on="' + x.is_active + '">' + (x.is_active ? '停用' : '启用') + '</button>' : '') +
    '</td></tr>').join('');
  document.querySelectorAll('[data-eqedit]').forEach(b => b.onclick = () => {
    mdEditing = { kind: 'eq', id: +b.dataset.eqedit }; openMd('改设备', eqForm(MASTER.eq.find(x => x.id === mdEditing.id))); });
  document.querySelectorAll('[data-itemedit]').forEach(b => b.onclick = () => {
    mdEditing = { kind: 'item', id: +b.dataset.itemedit }; openMd('改检查项', itemForm(MASTER.items.find(x => x.id === mdEditing.id))); });
  document.querySelectorAll('[data-eqoff]').forEach(b => b.onclick = () => flip('eq', b.dataset.eqoff, b.dataset.on === '1'));
  document.querySelectorAll('[data-itemoff]').forEach(b => b.onclick = () => flip('item', b.dataset.itemoff, b.dataset.on === '1'));
}
async function flip(kind, id, turningOff) {
  const path = (kind === 'eq' ? '/api/equipment/' : '/api/check-items/') + id;
  try {
    await mgrFetch(path, turningOff ? 'DELETE' : 'PATCH', turningOff ? undefined : { is_active: 1 });
    flash('ok', turningOff ? '已软停用：列表与录入页不再出现，历史读数照旧可查' : '已重新启用');
    refresh();
  } catch (err) { flash('bad', '操作失败：' + err.message); }
}
function bindMasterButtons() {
  $('#mdSave').onclick = async () => {
    if (!mdEditing) return;
    const body = collect();
    try {
      if (mdEditing.kind === 'eq')
        await mgrFetch(mdEditing.id ? '/api/equipment/' + mdEditing.id : '/api/equipment', mdEditing.id ? 'PATCH' : 'POST', body);
      else
        await mgrFetch(mdEditing.id ? '/api/check-items/' + mdEditing.id : '/api/check-items', mdEditing.id ? 'PATCH' : 'POST', body);
      $('#md').close();
      flash('ok', '已保存并即时生效（改基准/选项会重算历史超范围标记）');
      refresh();
    } catch (err) { $('#mdErr').textContent = '保存失败：' + err.message; }
  };
  $('#addEq').onclick = () => { mdEditing = { kind: 'eq', id: null }; openMd('加一台设备', eqForm()); };
  $('#addItem').onclick = () => { mdEditing = { kind: 'item', id: null }; openMd('加一个检查项', itemForm({ equipment_id: EQNAMES.length ? EQNAMES[0].id : null })); };
  $('#showOff').onchange = () => loadMaster();
}

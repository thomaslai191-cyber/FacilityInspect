/* 内部工单 需求 C + 机器资料自编辑（挂在 /dashboard）
 * 写操作全部带 X-Role，服务端 auth.require_manager 是唯一闸；
 * 「删除」一律是软停用（is_active=0），历史读数不断链。
 * 文案全部走 i18n 字典（t()），本文件不许出现硬编中文。
 */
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
  const tpe = type || 'text';
  const lab = '<label class="muted">' + esc(label) + '</label>';
  if (tpe === 'select') {
    return lab + '<select data-f="' + name + '">' +
      '<option value="number"' + (val === 'number' ? ' selected' : '') + '>' + esc(t('dash.fTypeNumber')) + '</option>' +
      '<option value="select"' + (val === 'select' ? ' selected' : '') + '>' + esc(t('dash.fTypeSelect')) + '</option></select>';
  }
  return lab + '<input type="' + tpe + '" data-f="' + name + '" value="' + (val == null ? '' : esc(val)) + '">';
}
function eqForm(e) {
  e = e || {};
  return fld('name', t('dash.fName'), e.name) + fld('code', t('dash.fCode'), e.code) +
    fld('category', t('dash.fCategory'), e.category) + fld('location', t('dash.fLocation'), e.location);
}
function itemForm(it) {
  it = it || {};
  const opts = EQNAMES.map(x => '<option value="' + x.id + '"' + (x.id === it.equipment_id ? ' selected' : '') + '>' +
    esc(x.name) + ' ' + esc(x.code) + '</option>').join('');
  return '<label class="muted">' + esc(t('dash.fBelong')) + '</label><select data-f="equipment_id">' + opts + '</select>' +
    fld('item_name', t('dash.fItemName'), it.item_name) + fld('unit', t('dash.fUnit'), it.unit) +
    fld('input_type', t('dash.fType'), it.input_type || 'number', 'select') +
    '<div class="row">' + fld('min_safe', t('dash.fMin'), it.min_safe, 'number') +
    fld('max_safe', t('dash.fMax'), it.max_safe, 'number') + '</div>' +
    fld('options', t('dash.fOptions'), it.options) +
    fld('out_of_range_action', t('dash.fAction'), it.out_of_range_action) +
    '<div class="row">' + fld('is_cumulative', t('dash.fCum'), (it.is_cumulative == null ? 0 : it.is_cumulative), 'number') +
    fld('sort_order', t('dash.fSort'), (it.sort_order == null ? 0 : it.sort_order), 'number') + '</div>';
}
function openMd(title, form) {
  window.MD_HOOK = null;          // 主数据自己的表单：清掉 flex 注入的钩子
  if (role !== 'manager') { flash('bad', esc(t('dash.needManager'))); return; }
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
  const q = (showOff ? '?all=1&' : '?') + 'lang=' + PI_LANG;
  let e, it;
  try {
    e = await mgrFetch('/api/equipment' + q);
    it = await mgrFetch('/api/check-items/list' + q);
  } catch (err) {
    flash('bad', esc(t('dash.fail', { msg: err.message })));
    $('#eqTbl').innerHTML = '<tr><td colspan=7>' + esc(t('dash.readFail', { msg: err.message })) + '</td></tr>';
    return;
  }
  MASTER.eq = e.equipment || [];
  MASTER.items = it.items || [];
  EQNAMES = MASTER.eq.filter(x => x.is_active).map(x => ({ id: x.id, name: x.name, code: x.code }));
  $('#masterHint').textContent = role === 'manager'
    ? t('dash.masterHintManager', { a: MASTER.eq.length, b: MASTER.items.length })
    : t('dash.masterHintTech');
  $('#eqTbl').innerHTML = MASTER.eq.map(x => '<tr>' +
    '<td>' + esc(x.name) + '</td><td>' + esc(x.code) + '</td><td class="muted">' + esc(x.category || '—') + '</td>' +
    '<td class="muted">' + esc(x.location || '—') + '</td><td class="num">' + (x.items_total == null ? '—' : x.items_total) + '</td>' +
    '<td class="tick ' + (x.is_active ? 'y' : 'n') + '">' + esc(x.is_active ? t('dash.on') : t('dash.off')) + '</td>' +
    '<td class="row"><button class="sm" data-eqedit="' + x.id + '">' + esc(t('dash.edit')) + '</button>' +
    (role === 'manager' ? '<button class="sm" data-eqoff="' + x.id + '" data-on="' + x.is_active + '">' +
      esc(x.is_active ? t('dash.disable') : t('dash.enable')) + '</button>' : '') +
    '</td></tr>').join('');
  $('#itTbl').innerHTML = MASTER.items.map(x => '<tr>' +
    '<td>' + esc(x.item_name) + '</td><td class="muted">' + esc(x.equipment || '') + ' ' + esc(x.equipment_code || '') + '</td>' +
    '<td class="muted">' + esc(x.unit || '—') + '</td>' +
    '<td class="muted">' + (x.input_type === 'select' ? esc(x.options || '') : (esc(x.min_safe) + ' – ' + esc(x.max_safe))) + '</td>' +
    '<td class="muted">' + esc(x.input_type) + (x.is_cumulative ? ' · ' + esc(t('entry.cumulative')) : '') + '</td>' +
    '<td class="tick ' + (x.is_active ? 'y' : 'n') + '">' + esc(x.is_active ? t('dash.on') : t('dash.off')) + '</td>' +
    '<td class="row"><button class="sm" data-itemedit="' + x.id + '">' + esc(t('dash.edit')) + '</button>' +
    (role === 'manager' ? '<button class="sm" data-itemoff="' + x.id + '" data-on="' + x.is_active + '">' +
      esc(x.is_active ? t('dash.disable') : t('dash.enable')) + '</button>' : '') +
    '</td></tr>').join('');
  document.querySelectorAll('[data-eqedit]').forEach(b => b.onclick = () => {
    mdEditing = { kind: 'eq', id: +b.dataset.eqedit };
    openMd(t('dash.editDevice'), eqForm(MASTER.eq.find(x => x.id === mdEditing.id)));
  });
  document.querySelectorAll('[data-itemedit]').forEach(b => b.onclick = () => {
    mdEditing = { kind: 'item', id: +b.dataset.itemedit };
    openMd(t('dash.editItem'), itemForm(MASTER.items.find(x => x.id === mdEditing.id)));
  });
  document.querySelectorAll('[data-eqoff]').forEach(b => b.onclick = () => flip('eq', b.dataset.eqoff, b.dataset.on === '1'));
  document.querySelectorAll('[data-itemoff]').forEach(b => b.onclick = () => flip('item', b.dataset.itemoff, b.dataset.on === '1'));
}
async function flip(kind, id, turningOff) {
  const path = (kind === 'eq' ? '/api/equipment/' : '/api/check-items/') + id;
  try {
    await mgrFetch(path, turningOff ? 'DELETE' : 'PATCH', turningOff ? undefined : { is_active: 1 });
    flash('ok', esc(turningOff ? t('dash.disabled') : t('dash.enabled')));
    refresh();
  } catch (err) { flash('bad', esc(t('dash.opFail', { msg: err.message }))); }
}
function bindMasterButtons() {
  $('#mdSave').onclick = async () => {
    if (window.MD_HOOK) {                     // 内部工单：flex.js 借用同一个弹框
      const vals = collect();
      try { await window.MD_HOOK(vals); $('#md').close(); flash('ok', esc(t('dash.saved'))); }
      catch (err) { $('#mdErr').textContent = t('dash.saveFail', { msg: err.message }); }
      return;
    }
    if (!mdEditing) return;
    const body = collect();
    try {
      if (mdEditing.kind === 'eq')
        await mgrFetch(mdEditing.id ? '/api/equipment/' + mdEditing.id : '/api/equipment', mdEditing.id ? 'PATCH' : 'POST', body);
      else
        await mgrFetch(mdEditing.id ? '/api/check-items/' + mdEditing.id : '/api/check-items', mdEditing.id ? 'PATCH' : 'POST', body);
      $('#md').close();
      flash('ok', esc(t('dash.saved')));
      refresh();
    } catch (err) { $('#mdErr').textContent = t('dash.saveFail', { msg: err.message }); }
  };
  $('#addEq').onclick = () => { mdEditing = { kind: 'eq', id: null }; openMd(t('dash.newDevice'), eqForm()); };
  $('#addItem').onclick = () => {
    mdEditing = { kind: 'item', id: null };
    openMd(t('dash.newItem'), itemForm({ equipment_id: EQNAMES.length ? EQNAMES[0].id : null }));
  };
  $('#showOff').onchange = () => loadMaster();
}

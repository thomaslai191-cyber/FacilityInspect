/* 通用化配置 UI：族 / 模板 / 批量编号 / 药剂 / 批量改范围。
 *
 * 全走 api_flex.py，页面里没有任何按机器代号写死的判断（§8 要求 2）。
 * 复用 master.js 的 mgrFetch / openMd / fld / collect / flash：弹框只有一套，
 * 保存动作通过 window.MD_HOOK 注入（openMd 每次会把它清空，主数据表单不受影响）。
 */
const FLEX = { families: [], sel: null, templates: [], chemicals: [] };
const FREQ_KEYS = { daily: 'flex.freqDaily', per_shift: 'flex.freqPerShift', weekly: 'flex.freqWeekly',
                    monthly: 'flex.freqMonthly', yearly: 'flex.freqYearly' };
const MODE_KEYS = { off: 'flex.modeOff', optional: 'flex.modeOptional', required: 'flex.modeRequired' };
const MODES = ['off', 'optional', 'required'];

function selFld(name, label, opts, val) {
  return '<label class="muted">' + esc(label) + '</label><select data-f="' + name + '">' +
    opts.map(o => '<option value="' + esc(o[0]) + '"' + (String(o[0]) === String(val == null ? '' : val) ? ' selected' : '') +
      '>' + esc(o[1]) + '</option>').join('') + '</select>';
}
function flexModal(title, form, hook) {
  openMd(title, form);
  if (hook) window.MD_HOOK = hook;
}
function flexSel() { return FLEX.families.find(f => f.id === FLEX.sel) || FLEX.families[0]; }

async function loadFlex() {
  const q = (document.getElementById('showOff') && document.getElementById('showOff').checked) ? '?all=1' : '';
  try {
    FLEX.families = await mgrFetch('/api/families' + q);
  } catch (err) { flash('bad', esc(t('dash.readFail', { msg: err.message }))); return; }
  const tb = document.getElementById('famTbl'); if (!tb) return;
  if (!FLEX.families.length) {
    tb.innerHTML = '<tr><td colspan=6 class="muted">' + esc(t('flex.entry.none')) + '</td></tr>';
    document.getElementById('tplTbl').innerHTML = '';
    return;
  }
  if (!FLEX.families.some(f => f.id === FLEX.sel)) FLEX.sel = FLEX.families[0].id;
  tb.innerHTML = FLEX.families.map(f => '<tr' + (f.id === FLEX.sel ? ' class="sel"' : '') + '>' +
    '<td><a href="#" data-famsel="' + f.id + '">' + esc(f.name) + '</a>' +
      (f.name_en ? ' <span class="muted">' + esc(f.name_en) + '</span>' : '') + '</td>' +
    '<td class="mono">' + (f.code_prefix ? esc(f.code_prefix)
      : '— <span class="muted">' + esc(t('flex.noPrefix')) + '</span>') + '</td>' +
    '<td class="num">' + f.code_digits + '</td>' +
    '<td>' + esc(t(MODE_KEYS[f.checked_by_mode] || MODE_KEYS.optional)) + '</td>' +
    '<td>' + esc(t(FREQ_KEYS[f.default_frequency] || FREQ_KEYS.daily)) + '</td>' +
    '<td class="num">' + f.n_templates + ' ' + esc(t('flex.nTemplates')) + ' / ' + f.n_equipment + ' ' + esc(t('flex.nMachines')) + '</td>' +
    '<td class="row"><button class="sm" data-famedit="' + f.id + '">' + esc(t('dash.edit')) + '</button>' +
      (role === 'manager' ? '<button class="sm" data-famoff="' + f.id + '" data-on="' + f.is_active + '">' +
        esc(t(f.is_active ? 'dash.disable' : 'dash.enable')) + '</button>' : '') + '</td></tr>').join('');
  document.querySelectorAll('[data-famsel]').forEach(a => a.onclick = e => {
    e.preventDefault(); FLEX.sel = +a.dataset.famsel; loadFlex(); });
  document.querySelectorAll('[data-famedit]').forEach(b => b.onclick = () =>
    famForm(FLEX.families.find(x => x.id === +b.dataset.famedit)));
  document.querySelectorAll('[data-famoff]').forEach(b => b.onclick = async () => {
    try {
      if (b.dataset.on === '1') await mgrFetch('/api/families/' + b.dataset.famoff, 'DELETE');
      else await mgrFetch('/api/families/' + b.dataset.famoff, 'PATCH', { is_active: 1 });
      flash('ok', esc(t('dash.saved'))); loadFlex();
    } catch (err) { flash('bad', esc(t('dash.opFail', { msg: err.message }))); }
  });
  await loadTemplates();
}

async function loadTemplates() {
  const f = flexSel(); if (!f) return;
  const q = (document.getElementById('showOff') && document.getElementById('showOff').checked) ? '?all=1' : '';
  try { FLEX.templates = await mgrFetch('/api/families/' + f.id + '/templates' + q); }
  catch (err) { flash('bad', esc(err.message)); return; }
  const tb = document.getElementById('tplTbl'); if (!tb) return;
  const head = '<div class="row" style="margin:6px 0 4px"><strong>' + esc(f.name) + ' · ' + esc(t('flex.templates')) + '</strong>' +
    (role === 'manager' ? '<button class="sm" id="btnAddTpl">' + esc(t('flex.addTemplate')) + '</button>' +
      '<button class="sm" id="btnRangeBatch">' + esc(t('flex.rangeBatch')) + '</button>' +
      '<button class="sm" id="btnBatchEq">' + esc(t('flex.batch')) + '</button>' : '') + '</div>';
  tb.innerHTML = head + (FLEX.templates.length ? '<table><thead><tr>' +
    '<th>' + esc(t('flex.itemName')) + '</th><th>' + esc(t('dash.fUnit')) + '</th><th>' + esc(t('dash.colRange')) + '</th>' +
    '<th>' + esc(t('dash.fType')) + '</th><th>' + esc(t('flex.freq')) + '</th><th>source_ref</th><th></th></tr></thead><tbody>' +
    FLEX.templates.map(x => '<tr><td>' + esc(x.item_name) +
      (x.item_name_en && x.item_name_en !== x.item_name ? ' <span class="muted">' + esc(x.item_name_en) + '</span>' : '') + '</td>' +
      '<td class="muted">' + esc(x.unit || '—') + '</td>' +
      '<td class="num">' + ((x.min_safe == null && x.max_safe == null)
        ? '<span class="muted">' + esc(t('flex.noBaseline')) + '</span>'
        : (x.min_safe == null ? '—' : x.min_safe) + ' – ' + (x.max_safe == null ? '—' : x.max_safe)) + '</td>' +
      '<td class="muted">' + esc(x.input_type) + '</td>' +
      '<td class="muted">' + esc(x.frequency ? t(FREQ_KEYS[x.frequency]) : '—') + '</td>' +
      '<td class="muted">' + esc(x.source_ref || '—') + '</td>' +
      '<td class="row">' + (role === 'manager' ? '<button class="sm" data-tpledit="' + x.id + '">' + esc(t('dash.edit')) + '</button>' : '') + '</td></tr>').join('') +
    '</tbody></table>' : '<div class="muted">' + esc(t('flex.hint')) + '</div>');
  document.querySelectorAll('[data-tpledit]').forEach(b => b.onclick = () =>
    tplForm(FLEX.templates.find(x => x.id === +b.dataset.tpledit)));
  const b1 = document.getElementById('btnAddTpl'); if (b1) b1.onclick = () => tplForm(null);
  const b2 = document.getElementById('btnRangeBatch'); if (b2) b2.onclick = rangeBatchForm;
  const b3 = document.getElementById('btnBatchEq'); if (b3) b3.onclick = batchEqForm;
}

function famForm(f) {
  f = f || null;
  const copyOpts = [['', '—']].concat(FLEX.families.filter(x => !f || x.id !== f.id)
    .map(x => [x.id, x.name + ' (' + x.n_templates + ')']));
  const form = fld('name', t('dash.fName'), f ? f.name : '') +
    fld('name_en', 'name_en', f ? f.name_en : '') +
    fld('code_prefix', t('flex.prefix'), f ? f.code_prefix : '') +
    fld('code_digits', t('flex.digits'), f ? f.code_digits : 2, 'number') +
    selFld('checked_by_mode', t('flex.mode'), MODES.map(m => [m, t(MODE_KEYS[m])]), f ? f.checked_by_mode : 'optional') +
    selFld('default_frequency', t('flex.freq'), Object.keys(FREQ_KEYS).map(m => [m, t(FREQ_KEYS[m])]),
           f ? f.default_frequency : 'daily') +
    (f ? '' : selFld('copy_templates_from', t('flex.copyFrom'), copyOpts, ''));
  flexModal((f ? t('dash.edit') : t('flex.addFamily')) + ' · ' + t('flex.families'), form, async v => {
    const body = { name: v.name, name_en: v.name_en || null, code_prefix: v.code_prefix || null,
      code_digits: +(v.code_digits || 2), checked_by_mode: v.checked_by_mode, default_frequency: v.default_frequency };
    let r;
    if (f) r = await mgrFetch('/api/families/' + f.id, 'PATCH', body);
    else { body.copy_templates_from = v.copy_templates_from ? +v.copy_templates_from : null;
           r = await mgrFetch('/api/families', 'POST', body); }
    if (r && r.templates_copied) flash('ok', esc(t('dash.saved') + ' · +' + r.templates_copied + ' ' + t('flex.templates')));
    await loadFlex();
  });
}

function tplForm(x) {
  x = x || null; const f = flexSel();
  const form = fld('item_name', t('flex.itemName'), x ? x.item_name : '') +
    fld('item_name_en', 'item_name_en', x ? x.item_name_en : '') +
    fld('unit', t('dash.fUnit'), x ? x.unit : '') +
    '<div class="row">' + fld('min_safe', t('dash.fMin'), x ? x.min_safe : '', 'number') +
    fld('max_safe', t('dash.fMax'), x ? x.max_safe : '', 'number') + '</div>' +
    selFld('input_type', t('dash.fType'), [['number', t('dash.fTypeNumber')], ['select', t('dash.fTypeSelect')]],
           x ? x.input_type : 'number') +
    fld('options', t('dash.fOptions'), x ? x.options : '') +
    selFld('frequency', t('flex.freq'), [['', '—']].concat(Object.keys(FREQ_KEYS).map(m => [m, t(FREQ_KEYS[m])])),
           x ? x.frequency : '') +
    fld('out_of_range_action', t('dash.fAction'), x ? x.out_of_range_action : '');
  flexModal((x ? t('dash.edit') : t('flex.addTemplate')), form, async v => {
    const body = { item_name: v.item_name, item_name_en: v.item_name_en || null, unit: v.unit || null,
      min_safe: v.min_safe == null ? null : +v.min_safe, max_safe: v.max_safe == null ? null : +v.max_safe,
      input_type: v.input_type, options: v.options || null, frequency: v.frequency || null,
      out_of_range_action: v.out_of_range_action || null };
    if (x) await mgrFetch('/api/templates/' + x.id, 'PATCH', body);
    else await mgrFetch('/api/families/' + f.id + '/templates', 'POST', body);
    await loadFlex();
  });
}

function batchEqForm() {
  const f = flexSel(); if (!f) return;
  const form = '<div class="muted">' + esc(t('flex.families')) + ': ' + esc(f.name) +
    ' · ' + esc(f.code_prefix || t('flex.noPrefix')) + '</div>' +
    fld('count', t('flex.count'), 3, 'number') +
    fld('name_zh', t('dash.fName'), f.name) +
    fld('location', t('dash.fLocation'), '') +
    '<label><input type="checkbox" data-f="apply_templates" value="1" checked> ' + esc(t('flex.applyT')) + '</label>';
  flexModal(t('flex.batch'), form, async v => {
    const r = await mgrFetch('/api/equipment/batch', 'POST', {
      family_id: f.id, count: +(v.count || 1), name_zh: v.name_zh || null, location: v.location || null,
      apply_templates: v.apply_templates ? 1 : 0 });
    flash('ok', esc(t('flex.codesMade', { codes: r.created.map(c => c.code).join(', ') }) +
      (r.templates_applied_items ? ' · ' + t('flex.appliedT', { n: r.created.length,
        items: r.templates_applied_items, skipped: 0 }) : '') + (r.note ? ' · ' + r.note : '')));
    await loadFlex();
  });
}

function rangeBatchForm() {
  const f = flexSel(); if (!f) return;
  const names = FLEX.templates.map(x => x.item_name);
  if (!names.length) { flash('bad', esc(t('flex.hint'))); return; }
  const form = '<div class="muted">' + esc(t('flex.families')) + ': ' + esc(f.name) + '</div>' +
    selFld('item_name', t('flex.itemName'), names.map(n => [n, n]), names[0]) +
    '<div class="row">' + fld('min_safe', t('dash.fMin'), '', 'number') +
    fld('max_safe', t('dash.fMax'), '', 'number') + '</div>' +
    '<div class="muted">' + esc(t('flex.hint')) + '</div>';
  flexModal(t('flex.rangeBatch'), form, async v => {
    const r = await mgrFetch('/api/check-items/batch-range', 'POST', {
      family_id: f.id, item_name: v.item_name,
      min_safe: v.min_safe == null ? null : +v.min_safe, max_safe: v.max_safe == null ? null : +v.max_safe });
    flash('ok', esc(t('flex.changedN', { n: r.changed, r: r.recalculated_rows })));
  });
}

async function loadChemicals() {
  const tb = document.getElementById('chemTbl'); if (!tb) return;
  const q = (document.getElementById('showOff') && document.getElementById('showOff').checked) ? '?all=1' : '';
  try { FLEX.chemicals = await mgrFetch('/api/chemicals' + q); }
  catch (err) { flash('bad', esc(err.message)); return; }
  tb.innerHTML = FLEX.chemicals.length ? FLEX.chemicals.map(c => '<tr>' +
    '<td class="mono">' + esc(c.code) + '</td><td>' + esc(c.name || '—') + '</td>' +
    '<td class="muted">' + esc(c.name_en || '—') + '</td>' +
    '<td class="tick ' + (c.is_active ? 'y' : 'n') + '">' + esc(t(c.is_active ? 'dash.on' : 'dash.off')) + '</td>' +
    '<td class="row">' + (role === 'manager' ? '<button class="sm" data-chemoff="' + c.id + '" data-on="' + c.is_active + '">' +
      esc(t(c.is_active ? 'dash.disable' : 'dash.enable')) + '</button>' : '') + '</td></tr>').join('')
    : '<tr><td colspan=5 class="muted">' + esc(t('flex.chemicals')) + ' — ' + esc(t('flex.hint')) + '</td></tr>';
  document.querySelectorAll('[data-chemoff]').forEach(b => b.onclick = async () => {
    try {
      await mgrFetch('/api/chemicals/' + b.dataset.chemoff, 'PATCH', { is_active: b.dataset.on === '1' ? 0 : 1 });
      flash('ok', esc(t('dash.saved'))); loadChemicals();
    } catch (err) { flash('bad', esc(err.message)); }
  });
}

function chemForm() {
  const form = fld('code', t('dash.fCode'), '') + fld('name', t('dash.fName'), '') + fld('name_en', 'name_en', '');
  flexModal(t('flex.addChemical'), form, async v => {
    await mgrFetch('/api/chemicals', 'POST', { code: v.code, name: v.name || null, name_en: v.name_en || null });
    await loadChemicals();
  });
}

function bindFlex() {
  const b = document.getElementById('btnAddFamily'); if (b) { b.textContent = t('flex.addFamily'); b.onclick = () => famForm(null); }
  const c = document.getElementById('btnAddChem'); if (c) { c.textContent = t('flex.addChemical'); c.onclick = chemForm; }
  loadFlex(); loadChemicals();
}
if (document.getElementById('famTbl')) {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindFlex);
  else bindFlex();
}

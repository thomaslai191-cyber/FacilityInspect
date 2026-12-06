/* 内部工单 —— 前端语言层（中英双语）
 * 约束：零构建链、不引外部脚本源、不引 i18n 框架；字典就在本文件里两份。
 * 用法：静态文案写 data-i18n="entry.pickDevice"，动态文案写 t('entry.saved', {n: 4})。
 * 语言优先级：?lang= > localStorage('pi_lang') > navigator.language（zh* → 中，否则 EN）> 中。
 * 覆盖率由 scripts/i18n_check.py 把门：漏译或页面里残留中文 → exit 1。
 */
const I18N = {
  zh: {
    "app.title": "厂务日常点检",
    "nav.entry": "录入", "nav.chart": "图表", "nav.dashboard": "管理", "nav.labels": "贴纸",
    "lang.label": "语言", "lang.zh": "中", "lang.en": "EN",

    "offline.badge": "待补交 {n} 条",
    "offline.title": "这些读数存在本机浏览器里，联网后 60 秒内自动补交；点一下立刻试一次",
    "offline.nowOffline": "当前离线：已把 {n} 项暂存到本机浏览器，联网后自动补交（同设备同项同一天只留最新一条）。",
    "offline.serverErr": "服务器 {status} 出错：已把 {n} 项暂存到本机浏览器，联网后自动补交。",
    "offline.replayed": "已自动补交 {n} 项",

    "entry.pickDevice": "1. 选设备",
    "entry.filledOf": "本机当天已填 {a}/{b} 项",
    "entry.notFilledN": "未填 {n} 项",
    "entry.filled": "已填 {n}",
    "entry.formTitle": "2. 填报当天读数",
    "entry.judgeHint": "判定即时：",
    "entry.inRangeWord": "绿=范围内",
    "entry.outRangeWord": "红=超范围",
    "entry.recorder": "填报人",
    "entry.submit": "提交本机今日全部读数",
    "entry.baseline": "基准 {min} – {max} {unit}",
    "entry.baselineSelect": "基准 {opts}（正常＝{ok}）",
    "entry.cumulative": "累计读数",
    "entry.filledAt": "已于 {time} 填报",
    "entry.editedAt": "改于 {time}",
    "entry.notFilled": "未填",
    "entry.noteSummary": "备注（可空）",
    "entry.notePlaceholder": "异常经过、已采取动作…",
    "entry.actionLabel": "超范围处置：",
    "entry.belowMin": "（低于下限 {v}）",
    "entry.aboveMax": "（高于上限 {v}）",
    "entry.notNumber": "（不是数字）",
    "entry.saved": "已存 {n} 项，其中 {m} 项超范围。",
    "entry.reject": "提交被拒绝（HTTP {status}）：{msg}",
    "entry.rejectHint": "校验类错误不入离线队列，改了再交。",
    "entry.fail": "提交失败：{msg}",
    "entry.pickFirst": "先选设备。",
    "entry.noItems": "此设备无检查项",
    "entry.deepLink": "扫码直达：{name} {code} · {date}",
    "entry.notFound": "没找到编号 {code} 这台设备。",
    "entry.notFoundOptions": "可选：{list}",
    "entry.notFoundFallback": "已按默认设备打开，仍可正常填报。",
    "entry.dateUnsupported": "链接里的 date={v} 暂不支持：录入页固定填报今天（{today}）。",
    "entry.copy": "复制异常",
    "entry.copied": "已复制，可直接粘给主管",
    "entry.copyFail": "复制失败：{msg}",
    "entry.warn": "⚠",

    "chart.title": "趋势与异常",
    "chart.range": "时间范围", "chart.days7": "7 天", "chart.days30": "30 天", "chart.days90": "90 天",
    "chart.custom": "自定义", "chart.apply": "应用", "chart.device": "设备", "chart.all": "全部",
    "chart.legend": "绿带 = 基准 {min}–{max} 区间；{red} = 超范围，点红点看当天备注与填报人。",
    "chart.redWord": "红点",
    "chart.outN": "{n} 点超范围", "chart.allIn": "全部在范围内",
    "chart.dailySuffix": " 日增量",
    "chart.skipN": "跳过 {n} 天（{list}）",
    "chart.gapN": "■ 橙色 {n} 根 = 跨天柱（缺填报）：{list}",
    "chart.gapItem": "{d} 跨{g}天 日均{v}",
    "chart.skipped": "跳过：{why}",
    "chart.crossDays": "跨 {n} 天（缺填报）· 日均 {v}",
    "chart.statusTable": "· {action}（文本项，不画线）",
    "chart.noData": "此区间无数据（先跑 python seed.py 或扩大时间范围）",
    "chart.monthCum": "（累计量 · {period}）",
    "chart.thisMonth": "当月至今", "chart.lastMonth": "上月同期", "chart.change": "变化",
    "chart.daysCount": "计入天数", "chart.daysCountV": "本 {a} / 上 {b}",
    "chart.noCum": "无累计型检查项",
    "chart.colDate": "日期", "chart.colStatus": "状态", "chart.colJudge": "判定",
    "chart.colWho": "填报人", "chart.colNote": "备注", "chart.noRecord": "无数据",

    "point.date": "日期", "point.reading": "读数", "point.baseline": "基准", "point.judge": "判定",
    "point.ok": "正常 ✓", "point.bad": "超范围 ✗", "point.who": "填报人", "point.note": "备注",
    "point.noNote": "（无）", "point.action": "处置", "point.editedAt": "改于", "point.notEdited": "未修改",
    "point.close": "关闭",

    "dash.title": "管理台",
    "dash.role": "角色：",
    "dash.roleManager": "管理者（可改基准与机器资料）",
    "dash.roleTech": "填报人（只读）",
    "dash.roleNote": "（仅区分权限，未做真认证；上线位置见 README）",
    "dash.toTech": "切换为填报人", "dash.toManager": "切换为管理者",
    "dash.unfilled": "今日未填报",
    "dash.allFilled": "全部已填 ✓",
    "dash.filled": "今日已填报",
    "dash.lastSubmit": "各设备最后一次提交",
    "dash.lastSubmitHint": "（离线补交的也算；时间按本机浏览器时区显示）",
    "dash.colDevice": "设备", "dash.colCode": "编号", "dash.colCategory": "类别",
    "dash.colLocation": "位置", "dash.colItems": "项数", "dash.colState": "状态",
    "dash.colLastAt": "最后提交", "dash.colLastDay": "最新填报日",
    "dash.never": "从没提交过", "dash.minAgo": "（{n} 分钟前）", "dash.hourAgo": "（{n} 小时前）",
    "dash.dayAgo": "（{n} 天前）",
    "dash.over7": "过去 7 天超范围事件（按台数降序，点设备名看趋势）",
    "dash.overN": "超范围次数",
    "dash.snapshot": "各设备关键读数快照（每台第 1 个检查项）",
    "dash.snapshotItem": "项目", "dash.snapshotBaseline": "基准", "dash.snapshotLatest": "最新值",
    "dash.snapshotDate": "日期", "dash.snapshotJudge": "判定",
    "dash.master": "机器资料（可自编辑）",
    "dash.masterHintManager": "管理者模式：{a} 台 / {b} 项",
    "dash.masterHintTech": "切到管理者才能编辑",
    "dash.addEq": "＋ 加一台设备", "dash.addItem": "＋ 加一个检查项",
    "dash.showOff": "显示已停用",
    "dash.softNote": "这里的“删除”一律是软停用（is_active=0）：列表与录入页不再出现，历史读数照旧可查——真删会让读数断链。",
    "dash.colItem": "检查项", "dash.colBelong": "属于", "dash.colUnit": "单位",
    "dash.colRange": "基准 / 选项", "dash.colType": "类型",
    "dash.on": "在用", "dash.off": "已停用",
    "dash.edit": "改", "dash.disable": "停用", "dash.enable": "启用",
    "dash.savedBaseline": "已保存：{name} 基准 {min} – {max}；重算 {n} 条历史读数的超范围标记。",
    "dash.viewChart": "到图表看带区变化",
    "dash.saved": "已保存并即时生效（改基准/选项会重算历史超范围标记）",
    "dash.disabled": "已软停用：列表与录入页不再出现，历史读数照旧可查",
    "dash.enabled": "已重新启用",
    "dash.fail": "失败：{msg}", "dash.saveFail": "保存失败：{msg}", "dash.opFail": "操作失败：{msg}",
    "dash.editDevice": "改设备", "dash.editItem": "改检查项",
    "dash.newDevice": "加一台设备", "dash.newItem": "加一个检查项",
    "dash.fName": "设备中文名 *", "dash.fCode": "编号 code *（QR 与告警都靠它）",
    "dash.fCategory": "类别", "dash.fLocation": "位置",
    "dash.fBelong": "属于设备 *", "dash.fItemName": "检查项名 *", "dash.fUnit": "单位",
    "dash.fType": "类型", "dash.fTypeNumber": "number（数值）", "dash.fTypeSelect": "select（文本）",
    "dash.fMin": "min_safe（数值项必填）", "dash.fMax": "max_safe（数值项必填）",
    "dash.fOptions": "select 选项（JSON 数组，首项=正常态）", "dash.fAction": "超范围处置文案",
    "dash.fCum": "累计量 0/1", "dash.fSort": "排序 sort_order",
    "dash.save": "保存", "dash.cancel": "取消",
    "dash.needManager": "要编辑请先切到管理者角色",
    "dash.readFail": "读取失败：{msg}",

    "labels.title": "设备贴纸",
    "labels.baseLabel": "链接前缀（base URL）",
    "labels.hint": "在装了 exe 的那台电脑上打开本页打印（每台电脑各自一份服务与数据）。同一网段的手机/其他电脑只开浏览器访问横幅上那个地址。默认 = 你现在打开本页的地址（location.origin），源码里不写死 IP 或协议；换端口/换机器后请重新打印。QR 内容 = <base>/entry?eq=<编号>&date=today。",
    "labels.print": "打印（A4）",
    "labels.printTip": "建议：A4、无边距或窄边距、每页 6 张",
    "labels.tipScan": "扫码 = 直接打开本机当天填报表",
    "labels.tipReprint": "若换服务器 / 换端口，需重新打印",
    "labels.loading": "读取设备清单…",
  },
  en: {
    "app.title": "Facility Inspection",
    "nav.entry": "Entry", "nav.chart": "Charts", "nav.dashboard": "Admin", "nav.labels": "Labels",
    "lang.label": "Language", "lang.zh": "中", "lang.en": "EN",

    "offline.badge": "{n} pending",
    "offline.title": "Stored in this browser; auto-submitted within 60s once online. Tap to retry now.",
    "offline.nowOffline": "Offline: {n} value(s) saved in this browser and will be submitted automatically.",
    "offline.serverErr": "Server error {status}: {n} value(s) saved locally and will be retried.",
    "offline.replayed": "Auto-submitted {n} value(s)",

    "entry.pickDevice": "1. Select equipment",
    "entry.filledOf": "Today {a}/{b} recorded",
    "entry.notFilledN": "{n} missing",
    "entry.filled": "{n} done",
    "entry.formTitle": "2. Record today's readings",
    "entry.judgeHint": "Live check: ",
    "entry.inRangeWord": "green = in range",
    "entry.outRangeWord": "red = out of range",
    "entry.recorder": "Recorded by",
    "entry.submit": "Submit all readings for this machine",
    "entry.baseline": "Limit {min} – {max} {unit}",
    "entry.baselineSelect": "Options {opts} (normal = {ok})",
    "entry.cumulative": "cumulative",
    "entry.filledAt": "recorded {time}",
    "entry.editedAt": "edited {time}",
    "entry.notFilled": "empty",
    "entry.noteSummary": "Note (optional)",
    "entry.notePlaceholder": "What happened, what you did…",
    "entry.actionLabel": "Action required: ",
    "entry.belowMin": "(below {v})",
    "entry.aboveMax": "(above {v})",
    "entry.notNumber": "(not a number)",
    "entry.saved": "Saved {n} value(s); {m} out of range.",
    "entry.reject": "Rejected (HTTP {status}): {msg}",
    "entry.rejectHint": "Validation errors are not queued; fix and submit again.",
    "entry.fail": "Submit failed: {msg}",
    "entry.pickFirst": "Select a machine first.",
    "entry.noItems": "This machine has no check items",
    "entry.deepLink": "QR direct: {name} {code} · {date}",
    "entry.notFound": "No machine with code {code}.",
    "entry.notFoundOptions": "Available: {list}",
    "entry.notFoundFallback": "Opened the default machine; you can still record.",
    "entry.dateUnsupported": "date={v} is not supported: this form always records today ({today}).",
    "entry.copy": "Copy issue",
    "entry.copied": "Copied - paste it to your supervisor",
    "entry.copyFail": "Copy failed: {msg}",
    "entry.warn": "⚠",

    "chart.title": "Trends & Exceptions",
    "chart.range": "Range", "chart.days7": "7 d", "chart.days30": "30 d", "chart.days90": "90 d",
    "chart.custom": "Custom", "chart.apply": "Apply", "chart.device": "Machine", "chart.all": "All",
    "chart.legend": "Green band = limits {min}-{max}; {red} = out of range, tap it for note and recorder.",
    "chart.redWord": "red dot",
    "chart.outN": "{n} out of range", "chart.allIn": "All in range",
    "chart.dailySuffix": " daily delta",
    "chart.skipN": "Skipped {n} day(s) ({list})",
    "chart.gapN": "■ {n} orange bar(s) span missing days: {list}",
    "chart.gapItem": "{d} spans {g}d, avg {v}",
    "chart.skipped": "Skipped: {why}",
    "chart.crossDays": "Spans {n} days (missing report) · avg/day {v}",
    "chart.statusTable": "· {action} (text item, no line chart)",
    "chart.noData": "No data in this range (run python seed.py or widen the range)",
    "chart.monthCum": "(cumulative · {period})",
    "chart.thisMonth": "This month", "chart.lastMonth": "Last month same period", "chart.change": "Change",
    "chart.daysCount": "Days counted", "chart.daysCountV": "now {a} / last {b}",
    "chart.noCum": "No cumulative items",
    "chart.colDate": "Date", "chart.colStatus": "Status", "chart.colJudge": "Check",
    "chart.colWho": "By", "chart.colNote": "Note", "chart.noRecord": "No records",

    "point.date": "Date", "point.reading": "Reading", "point.baseline": "Limits", "point.judge": "Result",
    "point.ok": "In range ✓", "point.bad": "Out of range ✗", "point.who": "Recorded by", "point.note": "Note",
    "point.noNote": "(none)", "point.action": "Action", "point.editedAt": "Edited", "point.notEdited": "never",
    "point.close": "Close",

    "dash.title": "Admin",
    "dash.role": "Role: ",
    "dash.roleManager": "Manager (can edit limits & machines)",
    "dash.roleTech": "Technician (read only)",
    "dash.roleNote": "(permission only, no real auth yet - see README)",
    "dash.toTech": "Switch to technician", "dash.toManager": "Switch to manager",
    "dash.unfilled": "Not recorded today",
    "dash.allFilled": "All recorded ✓",
    "dash.filled": "Recorded today",
    "dash.lastSubmit": "Last submission per machine",
    "dash.lastSubmitHint": "(offline replays count; times shown in your browser's timezone)",
    "dash.colDevice": "Machine", "dash.colCode": "Code", "dash.colCategory": "Category",
    "dash.colLocation": "Location", "dash.colItems": "Items", "dash.colState": "State",
    "dash.colLastAt": "Last submitted", "dash.colLastDay": "Latest record date",
    "dash.never": "never", "dash.minAgo": "({n} min ago)", "dash.hourAgo": "({n} h ago)",
    "dash.dayAgo": "({n} d ago)",
    "dash.over7": "Out-of-range events in 7 days (sorted, click name for trend)",
    "dash.overN": "Events",
    "dash.snapshot": "Key reading per machine (first check item)",
    "dash.snapshotItem": "Item", "dash.snapshotBaseline": "Limits", "dash.snapshotLatest": "Latest",
    "dash.snapshotDate": "Date", "dash.snapshotJudge": "Check",
    "dash.master": "Machine data (editable)",
    "dash.masterHintManager": "Manager mode: {a} machines / {b} items",
    "dash.masterHintTech": "Switch to manager to edit",
    "dash.addEq": "+ Add machine", "dash.addItem": "+ Add check item",
    "dash.showOff": "Show disabled",
    "dash.softNote": "\"Delete\" here is always a soft disable (is_active=0): hidden from lists and entry, but historical readings stay queryable.",
    "dash.colItem": "Check item", "dash.colBelong": "Machine", "dash.colUnit": "Unit",
    "dash.colRange": "Limits / options", "dash.colType": "Type",
    "dash.on": "active", "dash.off": "disabled",
    "dash.edit": "Edit", "dash.disable": "Disable", "dash.enable": "Enable",
    "dash.savedBaseline": "Saved: {name} limits {min} – {max}; recalculated {n} historical reading(s).",
    "dash.viewChart": "See the band in Charts",
    "dash.saved": "Saved and applied (limits/options recalculate history)",
    "dash.disabled": "Soft disabled: hidden from lists, history kept",
    "dash.enabled": "Re-enabled",
    "dash.fail": "Failed: {msg}", "dash.saveFail": "Save failed: {msg}", "dash.opFail": "Operation failed: {msg}",
    "dash.editDevice": "Edit machine", "dash.editItem": "Edit check item",
    "dash.newDevice": "Add machine", "dash.newItem": "Add check item",
    "dash.fName": "Name (local) *", "dash.fCode": "Code * (used by QR and alerts)",
    "dash.fCategory": "Category", "dash.fLocation": "Location",
    "dash.fBelong": "Machine *", "dash.fItemName": "Check item name *", "dash.fUnit": "Unit",
    "dash.fType": "Type", "dash.fTypeNumber": "number", "dash.fTypeSelect": "select",
    "dash.fMin": "min_safe (required for number)", "dash.fMax": "max_safe (required for number)",
    "dash.fOptions": "select options (JSON array, first = normal)", "dash.fAction": "Out-of-range action",
    "dash.fCum": "Cumulative 0/1", "dash.fSort": "sort_order",
    "dash.save": "Save", "dash.cancel": "Cancel",
    "dash.needManager": "Switch to manager role to edit",
    "dash.readFail": "Load failed: {msg}",

    "labels.title": "Machine labels",
    "labels.baseLabel": "Link prefix (base URL)",
    "labels.hint": "Open this page on the PC that runs the exe and print (each PC keeps its own service and data). Phones on the same network just open the address printed at startup. Default = the address you are using now (location.origin); no IP is hard-coded. Re-print after changing host or port. QR content = <base>/entry?eq=<code>&date=today.",
    "labels.print": "Print (A4)",
    "labels.printTip": "Suggested: A4, narrow margins, 6 labels per page",
    "labels.tipScan": "Scan = open today's form for this machine",
    "labels.tipReprint": "Re-print if the host or port changes",
    "labels.loading": "Loading machine list…",
  },
};

let PI_LANG = "zh";

function piPickLang() {
  const u = new URLSearchParams(location.search);
  const q = (u.get("lang") || "").trim().toLowerCase();
  if (q.startsWith("zh")) return "zh";
  if (q.startsWith("en")) return "en";
  const saved = (localStorage.getItem("pi_lang") || "").toLowerCase();
  if (saved === "zh" || saved === "en") return saved;
  const nav = (navigator.language || "zh").toLowerCase();
  return nav.startsWith("zh") ? "zh" : "en";
}

function t(key, vars) {
  const dict = I18N[PI_LANG] || I18N.zh;
  let s = dict[key];
  if (s == null) s = I18N.zh[key];
  if (s == null) return key;
  if (vars) for (const k of Object.keys(vars)) s = s.split("{" + k + "}").join(String(vars[k]));
  return s;
}

function applyI18n(root) {
  const scope = root || document;
  scope.querySelectorAll("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
  scope.querySelectorAll("[data-i18n-ph]").forEach(el => { el.placeholder = t(el.dataset.i18nPh); });
  scope.querySelectorAll("[data-i18n-title]").forEach(el => { el.title = t(el.dataset.i18nTitle); });
  document.documentElement.lang = PI_LANG === "en" ? "en" : "zh-CN";
  const bt = document.querySelector("title[data-i18n]");
  if (bt) document.title = t(bt.dataset.i18n);
}

function setLang(lang, refreshFn) {
  PI_LANG = (lang === "en") ? "en" : "zh";
  localStorage.setItem("pi_lang", PI_LANG);
  const u = new URL(location.href);
  u.searchParams.set("lang", PI_LANG);
  history.replaceState(null, "", u.toString());
  applyI18n();
  const el = document.getElementById("langSwitch");
  if (el) el.querySelectorAll("[data-lang]").forEach(b => b.classList.toggle("on", b.dataset.lang === PI_LANG));
  if (refreshFn) refreshFn();
}

function injectLangSwitch() {
  const host = document.querySelector("header");
  if (!host || document.getElementById("langSwitch")) return;
  const box = document.createElement("span");
  box.id = "langSwitch";
  box.innerHTML = '<span class="muted" data-i18n="lang.label"></span>' +
    '<button class="sm lang" data-lang="zh" data-i18n="lang.zh"></button>' +
    '<button class="sm lang" data-lang="en" data-i18n="lang.en"></button>';
  host.appendChild(box);
  box.querySelectorAll("[data-lang]").forEach(b => { b.onclick = () => setLang(b.dataset.lang, window.PI_ON_LANG_CHANGE); });
}

PI_LANG = piPickLang();
document.addEventListener("DOMContentLoaded", () => {
  injectLangSwitch();
  applyI18n();
  const el = document.getElementById("langSwitch");
  if (el) el.querySelectorAll("[data-lang]").forEach(b => b.classList.toggle("on", b.dataset.lang === PI_LANG));
});

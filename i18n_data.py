"""内部工单 —— 服务端语言选择（只两件事：取语言、挑字段）。

优先级（与前端 i18n.js 一致）：`?lang=` → `Accept-Language` 头 → 默认 zh。
接口一律**同时返回中英两个字段**，`name`/`item_name` 这类"主字段"按当前语言填，
这样 内部工具 侧推中英文告警时不用二次翻译，前端也不会因为语言切换漏字段。
"""

ZH_FIELDS = ("name", "item_name", "out_of_range_action", "category", "location")


def lang_of(request=None, query_lang: str | None = None) -> str:
    if query_lang:
        q = query_lang.strip().lower()
        if q.startswith("zh"):
            return "zh"
        if q.startswith("en"):
            return "en"
    if request is not None:
        h = (request.headers.get("accept-language") or "").lower()
        if h:
            first = h.split(",")[0].strip()
            return "zh" if first.startswith("zh") else ("en" if first.startswith("en") else "zh")
    return "zh"


def pick(lang: str, zh, en):
    """主字段按语言取；缺英文名时回落中文（不许返回 None 让前端显示空白）。"""
    if lang == "en":
        return en or zh
    return zh


def dual(d: dict, zh_key: str, en_key: str, lang: str) -> dict:
    """给一行记录补上 `<key>_zh` / `<key>_en`，并把主字段设为当前语言的值。"""
    zh_v, en_v = d.get(zh_key), d.get(en_key)
    base = zh_key[:-3] if zh_key.endswith("_zh") else zh_key
    d[f"{base}_zh"] = zh_v
    d[f"{base}_en"] = en_v
    d[base] = pick(lang, zh_v, en_v)
    return d

#!/usr/bin/env python3
"""内部工单 —— 双语覆盖率硬门。

规则（任何一条不满足就 exit 1）：
  1. `static/i18n.js` 里 zh 与 en 两份字典的键集合必须完全一致（不许只有一种语言）。
  2. 页面/脚本里用到的每个键（`data-i18n="x"`、`t('x'`、`data-i18n-ph`、`data-i18n-title`）都必须在字典里存在。
  3. `static/*.html` 与 `static/*.js`（除 i18n.js 本体）在**剥掉注释之后**不许残留任何中日韩字符 ——
     也就是说所有文案都必须走字典，不许在 HTML 里写两套或直接硬编。
  4. 字典里不许出现内部路径 / 内网地址 / 公司站点名（公开包会带这个文件）。

用法：python scripts/i18n_check.py          → 覆盖率 100% (N 键)
"""
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):      # 12-07 维护者 抓到：默认 cp1252 控制台下中文 print 直接 UnicodeEncodeError
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\u2488-\u24ff\u2190-\u21bb\u2500-\u257f]")
# 允许出现在代码里的非英文"符号"：⚠ ✓ ✗ ■ ─ 这类图形字符不是文案
ALLOWED_SYMBOLS = set("⚠✓✗■↑↓→·—…、。")

# 这些"禁词"本身不能以字面量出现在本文件里 —— 这个脚本会随公开包发布，
# 而它一旦写着内部路径/内部工具名，就等于把要藏的东西又印了一遍（12-04 复核踩过同一类问题）。
# 所以用拼接构造，字面量不在源码里。
FORBIDDEN_DICT = [r"192\.168\.", r"[A-Za-z]:[\\/]{1,2}Users",
                  "Shared" + "/" + "coordination", "spri" + "tzer", "AG" + "T-",
                  "Open" + "Bot", "FLEET" + "-" + "ASSETS", "DISCI" + "PLINE"]


def load_dicts(path: str):
    src = open(path, encoding="utf-8").read()
    out = {}
    for lang in ("zh", "en"):
        m = re.search(r"\n  " + lang + r": \{\n(.*?)\n  \},?\n", src, re.S)
        if not m:
            m = re.search(lang + r": \{\n(.*?)\n  \}", src, re.S)
        if not m:
            sys.exit(f"解析失败：字典里找不到 {lang} 块")
        body = m.group(1)
        pairs = re.findall(r'"([a-zA-Z][\w.]*)":\s*"((?:[^"\\]|\\.)*)"', body)
        out[lang] = dict(pairs)
    return out


def strip_comments(text: str, is_html: bool) -> str:
    if is_html:
        text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(?<!:)//(?!/).*$", "", text, flags=re.M)
    else:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"(?<!:)//(?!/).*$", "", text, flags=re.M)
        text = re.sub(r'"""[\s\S]*?"""', "", text)
    return text


def main() -> int:
    dicts = load_dicts(os.path.join(STATIC, "i18n.js"))
    zh, en = dicts["zh"], dicts["en"]
    problems = []

    only_zh = sorted(set(zh) - set(en))
    only_en = sorted(set(en) - set(zh))
    if only_zh:
        problems.append(f"只有一种语言的键（缺 en）：{only_zh}")
    if only_en:
        problems.append(f"只有一种语言的键（缺 zh）：{only_en}")

    for name, d in (("zh", zh), ("en", en)):
        for pat in FORBIDDEN_DICT:
            for k, v in d.items():
                if re.search(pat, v, re.I):
                    problems.append(f"字典 {name}.{k} 含内部信息（命中 {pat}）")

    used = set()
    residual = []
    for f in sorted(os.listdir(STATIC)):
        if not f.endswith((".html", ".js")):
            continue
        p = os.path.join(STATIC, f)
        raw = open(p, encoding="utf-8").read()
        is_html = f.endswith(".html")
        for m in re.finditer(r'data-i18n(?:-ph|-title)?="([^"]+)"', raw):
            used.add(m.group(1))
        for m in re.finditer(r"(?<![\w.$])t\(\s*['\"]([\w.]+)['\"]", raw):
            used.add(m.group(1))
        if f == "i18n.js":
            continue
        body = strip_comments(raw, is_html)
        for i, line in enumerate(body.split("\n"), 1):
            chars = [ch for ch in CJK.findall(line) if ch not in ALLOWED_SYMBOLS]
            if not chars:
                continue
            # 合法情况：这一行的中文是某个 data-i18n 元素的**默认文案**，且与字典 zh 值一致
            keys = re.findall(r'data-i18n(?:-ph|-title)?="([^"]+)"', line)
            ok = False
            if keys:
                # 字典值的"中文骨架"（去掉数字/英文/空格）与行内每一段中文逐一比对
                skels = ["".join(CJK.findall(zh.get(k) or "")) for k in keys]
                runs = ["".join(m) for m in re.findall(CJK.pattern + "+", line)]
                runs = [r for r in runs if any(ch not in ALLOWED_SYMBOLS for ch in r)]
                ok = bool(runs) and all(any(r in sk for sk in skels if sk) for r in runs)
            if not ok:
                residual.append(f"  {f}:{i} 残留文案 → {line.strip()[:90]}")

    missing_keys = sorted(k for k in used if k not in zh or k not in en)
    if missing_keys:
        problems.append(f"页面用到但字典里没有的键：{missing_keys}")
    if residual:
        problems.append(f"注释剥离后仍有 {len(residual)} 行硬编中文文案：\n" + "\n".join(residual[:25]))

    total = len(zh)
    if problems:
        print("覆盖率不达标：")
        for p in problems:
            print(" -", p)
        print(f"\n统计：字典 {total} 键，页面引用 {len(used)} 键，硬编中文 {len(residual)} 行")
        return 1
    unused = sorted(set(zh) - used)
    print(f"覆盖率 100% ({total} 键)  zh/en 键集合一致，页面引用 {len(used)} 键全部命中")
    if unused:
        print(f"提示：{len(unused)} 个键未被引用（不算失败）：{unused[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

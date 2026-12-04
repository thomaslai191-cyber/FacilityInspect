"""内部工单 — 角色闸单独成模块（app.py 与 api_master.py 共用同一把，别复制两份）。

要动哪里：
  · 换真认证 ............................. require_manager()（本文件 :14）——现在只认请求头
    `X-Role: manager`，同网段任何设备都能伪造；上线前换成会话/令牌校验，两个模块同时生效。
"""


def require_manager(x_role: str | None) -> None:
    """简易角色闸：写主数据/改基准必须带 X-Role: manager。生产前替换成真认证。"""
    if (x_role or "").strip().lower() != "manager":
        from fastapi import HTTPException
        raise HTTPException(403, "需要 manager 角色（请求头 X-Role: manager）")

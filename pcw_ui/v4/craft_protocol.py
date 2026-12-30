"""v4 protocol adapter for ``pcw-headless craft-serve`` (real core) + service locator.

The UI only consumes the frozen v4 JSON-Lines ops.  Legacy ``fetch_catalog`` (serve --script)
is deliberately **not** used here; all catalogs come from the ``catalog`` op as required by
``agent_docs/06_ui_layer_v4.md`` §2.2.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..design import craft_client as cc
from ..design.craft_client import CraftServeError
from .mock_core import MockCraftServeClient

V4_FRIENDLY = {
    "not_parametric": "该零件不支持自由外形几何",
    "invalid_geometry": "几何参数超出目录允许范围",
    "geometry_not_editable": "该零件几何不可编辑",
    "unknown_op": "核心 craft-serve 尚未实现该 v4 操作",
    "invalid_move": "不能移动该零件",
    "invalid_stage_plan": "分级计划无效",
    "invalid_property": "属性值无效",
    "property_not_editable": "该属性不可编辑",
    "auto_resize_out_of_range": "自动调整尺寸失败：相邻接口半径超出允许范围",
    "cannot_move_root": "不能移动主指令舱根",
    "cannot_detach_root": "主指令舱不能断开为自由集合体",
    "invalid_request": "请求缺少必要字段或数值无效",
    "node_occupied": "接口节点已被占用",
    "node_not_found": "接口节点不存在",
    "has_children": "该零件仍有子零件（需要确认级联删除）",
    "cannot_remove_root": "不能删除根控制舱",
    "no_root": "空载具只能先放置控制舱根",
    "root_exists": "载具已存在根控制舱",
    "not_found": "找不到指定的零件",
    "cycle": "不能把零件移动到自身的子树中",
    "no_craft": "尚未新建设计或打开载具",
    "no_path": "未指定保存路径（请使用另存为）",
    "io_error": "读写文件失败",
    "invalid_json": "车辆文件不是有效 JSON",
    "invalid_craft": "载具数据无效",
    "undo_empty": "没有可撤销的操作",
    "redo_empty": "没有可重做的操作",
    "service_timeout": "核心服务响应超时",
    "service_closed": "核心服务已退出",
}


def friendly_v4(exc: Any) -> str:
    code = str(getattr(exc, "code", "") or "")
    msg = str(getattr(exc, "message", "") or str(exc))
    zh = V4_FRIENDLY.get(code)
    return f"{zh}（{code}：{msg}）" if zh else f"{code or '错误'}：{msg}"


class V4CraftServeClient(cc.CraftServeClient):
    """Thin v4 extension of the v3 JSON-Lines transport (same envelope, new ops)."""

    is_mock = False

    def catalog(self) -> Dict[str, Any]:
        resp = self.request("catalog")
        cat = resp.get("catalog")
        if not isinstance(cat, dict) and isinstance(resp.get("result"), dict):
            cat = resp["result"].get("catalog") if isinstance(resp["result"].get("catalog"), dict) else resp["result"]
        out = cat if isinstance(cat, dict) else {"parts": []}
        for pdef in out.get("parts") or []:
            if isinstance(pdef, dict) and not pdef.get("property_schema") and isinstance(pdef.get("properties"), list):
                pdef["property_schema"] = pdef.get("properties")
            if isinstance(pdef, dict) and not pdef.get("properties") and isinstance(pdef.get("property_schema"), list):
                pdef["properties"] = pdef.get("property_schema")
        return {"ok": True, "catalog": out}

    def open_path(self, path: str | Path) -> Dict[str, Any]:
        """Controller-facing alias for the inherited v3 transport ``open`` op."""
        return self.open(path)

    def new(self, controller: str = "ctrl_uncrewed") -> Dict[str, Any]:
        resp = self.request("new", controller=str(controller))
        self.active_path = None
        self.saved_path = None
        return resp

    def add_part(self, def_id: str, attach_to: Optional[Dict[str, Any]] = None, geometry: Optional[Dict[str, Any]] = None, property_overrides: Optional[Dict[str, Any]] = None, as_root: bool = False, position_local_m: Optional[List[float]] = None) -> dict:
        fields: Dict[str, Any] = {"def": str(def_id)}
        if attach_to is not None:
            fields["attach_to"] = attach_to
        if geometry is not None:
            fields["geometry"] = geometry
        if property_overrides:
            fields["property_overrides"] = property_overrides
        if as_root:
            fields["as_root"] = True
        if position_local_m is not None:
            fields["position_local_m"] = list(position_local_m)
        return self.request("add_part", **fields)

    def set_geometry(self, uid: int, r_bottom_m: Optional[float] = None, r_top_m: Optional[float] = None, height_m: Optional[float] = None,
                     extend_end: Optional[str] = None, auto_resize: Optional[bool] = None) -> dict:
        fields: Dict[str, Any] = {"uid": int(uid)}
        if r_bottom_m is not None:
            fields["r_bottom_m"] = float(r_bottom_m)
        if r_top_m is not None:
            fields["r_top_m"] = float(r_top_m)
        if height_m is not None:
            fields["height_m"] = float(height_m)
        if extend_end in ("top", "bottom"):
            fields["extend_end"] = extend_end
        if auto_resize is not None:
            fields["auto_resize"] = bool(auto_resize)
        return self.request("set_geometry", **fields)

    def move_part(self, uid: int, attach_to: Optional[Dict[str, Any]] = None, position_local_m: Optional[List[float]] = None) -> dict:
        fields: Dict[str, Any] = {"uid": int(uid)}
        if attach_to is not None:
            fields["attach_to"] = attach_to
        if position_local_m is not None:
            fields["position_local_m"] = list(position_local_m)
        return self.request("move_part", **fields)

    def detach_part(self, uid: int) -> dict:
        return self.request("detach_part", uid=int(uid))

    def set_property(self, uid: int, key: str, value: Any) -> dict:
        # v3/v4 envelope uses the field name "key" for the property key
        return self.request("set_property", uid=int(uid), key=str(key), value=value)


def locate_headless(exe: Optional[str | Path] = None, root: Optional[str | Path] = None) -> Optional[Path]:
    return cc.locate_headless(exe, Path(root) if root is not None else None)


def create_craft_client(*, mock: bool = False, exe: Optional[str | Path] = None, cwd: Optional[str | Path] = None):
    if mock:
        return MockCraftServeClient(cwd=cwd)
    headless = locate_headless(exe, cwd)
    if headless is None:
        return None
    return V4CraftServeClient(headless, cwd=cwd)


def mock_mode_requested(argv: Optional[List[str]] = None) -> bool:
    argv = argv or []
    return "--mock" in argv or str(os.environ.get("PCW_UI_V4_MOCK", "")).strip() in ("1", "true", "yes")
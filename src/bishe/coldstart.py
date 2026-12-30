"""冷启动视觉线索识别：地图未建成时，从当前帧直接找出目标线索，边走边补齐地图。

解决的问题：用户刚进入陌生室内就说"带我去洗手间"，此时蓝图还是空的。
策略不是拒绝，也不是凭空编造路径，而是降级为**探索引导**：
  1. 在当前帧识别结果中按别名/语义匹配目标（如"洗手间标识""电梯门"）；
  2. 若目标就在当前视野内 → 直接给出"左前方约 X 步"的即时视觉引导；
  3. 若不在视野内 → 给出探索性语音（"暂时没看到洗手间，先沿走廊向前找标识"），
     同时持续把观测写入蓝图，等目标被看到后再自动切换成地图路径规划。
"""

from __future__ import annotations

from typing import List, Optional

from .dialogue import DIRECTION_CN, DISTANCE_CN, describe_view
from .types import MapObject, Vec3, VisionResult

# 冷启动阶段的目标别名：目标词 → 可能在画面中出现的线索标签
CLUE_ALIASES: dict[str, set[str]] = {
    "洗手间": {"洗手间", "卫生间", "厕所", "洗手间标识", "卫生间标识"},
    "卫生间": {"洗手间", "卫生间", "厕所", "洗手间标识"},
    "厕所": {"洗手间", "卫生间", "厕所"},
    "电梯": {"电梯", "电梯门", "电梯厅", "升降梯", "电梯按钮"},
    "楼梯": {"楼梯", "台阶", "楼梯间", "扶梯"},
    "出口": {"出口", "安全出口", "出口标识", "大门"},
    "大厅": {"大厅", "前台", "接待处"},
}


def match_clues(target: str, vision: Optional[VisionResult],
                current_objects: Optional[List[MapObject]] = None) -> List[MapObject]:
    """在当前帧观测（含动态）中查找目标线索，返回按距离相关的候选对象。"""
    q = target.strip().lower()
    keys = CLUE_ALIASES.get(q, {q})
    candidates: List[MapObject] = []
    if vision is not None:
        obs_by_label = {}
        for obs in vision.observations:
            obs_by_label.setdefault(obs.label, obs)
        for label, obs in obs_by_label.items():
            if any(k in label.lower() or label.lower() in k for k in keys):
                candidates.append(MapObject(
                    id=f"clue_{label}", label=label, zone_id="",
                    map_position=Vec3(0, 0, 0),
                    danger=obs.danger, traversable=obs.traversable,
                ))
    for obj in (current_objects or []):
        if any(k in obj.label.lower() or obj.label.lower() in k for k in keys):
            candidates.append(obj)
    return candidates


def describe_clue(target: str, vision: Optional[VisionResult],
                  current_objects: Optional[List[MapObject]],
                  current_view: List[tuple], zone_name: str) -> str:
    """冷启动探索引导：命中线索给即时方位，未命中给安全的探索建议。"""
    clues = match_clues(target, vision, current_objects)
    if clues:
        labels = {c.label for c in clues}
        for item in current_view:
            obj, direction, level, _ = item
            if obj.label in labels or any(k in obj.label for k in keys_of(target)):
                prefix = f"地图还在建立中，我先看到{obj.label}："
                return prefix + describe_view(item)
        # 当前帧有线索但尚未投影到地图坐标，用观测的相对方位直接说明
        if vision is not None:
            obs = next((o for o in vision.observations
                        if any(k in o.label.lower() or o.label.lower() in k for k in keys_of(target))),
                       None)
            if obs is not None:
                where = DIRECTION_CN.get(obs.direction, obs.direction)
                dist = DISTANCE_CN.get(obs.distance_level, "")
                return f"地图还在建立中，{where}{dist}看到{obs.label}，请沿此方向缓慢前行并注意脚下"
    return _exploration_hint(target, current_view, zone_name)


def keys_of(target: str) -> set[str]:
    q = target.strip().lower()
    return CLUE_ALIASES.get(q, {q})


def _exploration_hint(target: str, current_view: List[tuple], zone_name: str) -> str:
    """目标不在视野内：给保守、可执行的探索建议，绝不编造距离或转向。"""
    zone = zone_name or "当前区域"
    hazards = [describe_view(i) for i in current_view if i[0].danger and i[1] != "back"]
    hint = f"地图还在建立中，暂时没看到{target}。请先沿当前{zone}缓慢前行并留意标识，我正边走边记录"
    if hazards:
        hint += "；" + hazards[0]
    return hint

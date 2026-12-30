"""本地地图处理模块 MapEngine：持有完整语义蓝图，只接收 AI 的简短命令，不把大地图传给网络端。

设计动机（学长的建议）：语义地图数据量大，若整张地图随每次请求上传网络会卡顿；
因此把地图管理与 AI 解耦——
  1. AI 每次只收到"当前帧 + 当前区域/附近精简摘要 + 当前建图半径"；
  2. AI 只返回简短命令（UPSERT / REPORT_DYNAMIC），由本地 MapEngine 执行；
  3. 渐进建图：build_radius 由近到远扩张（默认 3m → 8m），杜绝突发大数据传输。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from .localization import PoseTracker
from .navigation import Navigator
from .semantic_map import SemanticMap
from .types import (
    DYNAMIC,
    CameraFrame,
    MapObject,
    Pose3D,
    SemanticObservation,
    Vec3,
    VisionResult,
)

INITIAL_BUILD_RADIUS = 3.0
MAX_BUILD_RADIUS = 8.0
RADIUS_STEP = 1.0
# 发给 AI 的「已知对象摘要」不再是固定条数，而是按字节预算限流：
# 复杂场景先按"标签+方位"聚合（如"座椅×3"），再按字节预算截断。
# 这只是辅助去重提示，不限制本帧画面识别数量，也不限制本地地图容量。
MAX_CONTEXT_BYTES = 1024           # 摘要 JSON 的 UTF-8 字节上限（约 1 KB）
MAX_CONTEXT_OBJECTS = 16           # 聚合后的兜底硬上限（防止极端情况条目爆炸）
CONTEXT_DIRECTION_QUOTA = 3        # 每个方向桶至少保留的条目数，避免近处零散物体挤掉远处关键目标
NAVIGATION_KEYWORDS = ("洗手间", "卫生间", "厕所", "电梯", "楼梯", "台阶", "出口",
                       "入口", "门", "标识", "指示牌", "服务台", "分诊台", "玻璃门")
DIRECTIONS = ("front", "front-left", "front-right", "left", "right", "back")


class MapEngine:
    """手机本地的地图处理模块：执行 AI 命令、维护渐进建图半径与精简上下文。"""

    def __init__(self, pose: Optional[Pose3D] = None,
                 initial_radius: float = INITIAL_BUILD_RADIUS,
                 max_radius: float = MAX_BUILD_RADIUS,
                 context_budget_bytes: int = MAX_CONTEXT_BYTES,
                 scale: Optional[ScaleModel] = None) -> None:
        self.smap = SemanticMap()
        self.pose_tracker = PoseTracker(scale=scale)
        if pose is not None:
            self.pose_tracker.pose = pose
        self.build_radius = initial_radius
        self.max_radius = max_radius
        self.context_budget_bytes = context_budget_bytes
        self.navigator = Navigator()
        self.current_plan = None
        self.executed_commands: List[Dict] = []
        self.last_context_truncated = 0      # 最近一次摘要因预算被截断的条目数（可观测）

    @property
    def pose(self) -> Pose3D:
        return self.pose_tracker.pose

    def move(self, yaw_delta: float = 0.0, steps: float = 0.0,
             delta_m: Optional[Vec3] = None) -> Pose3D:
        return self.pose_tracker.update(yaw_delta, steps, delta_m)

    def expand_radius(self, zone_changed: bool = False) -> float:
        """渐进扩张建图半径：由近到远，避免一次铺开大范围建图。"""
        step = RADIUS_STEP * (2 if zone_changed else 1)
        self.build_radius = min(self.max_radius, self.build_radius + step)
        return self.build_radius

    @staticmethod
    def _summary(item: Dict) -> Dict:
        """单条摘要：只带去重和安全提示所需字段，不带地图坐标。"""
        return {
            "label": item["label"], "direction": item["direction"],
            "level": item["level"], "stability": item["stability"],
            "danger": item["danger"], "age": item["age"],
        }

    def compact_context(self, zone_name: str = "", frame_idx: int = 0) -> Dict:
        """给 AI 的精简上下文：按字节预算而非固定条数限流。

        1. 范围取当前语义区 + 建图半径内相邻语义区的对象（避免站在走廊口漏看电梯厅）；
        2. 同一标签+方位+距离等级的重复物体聚合成 count，节省名额；
        3. 排序「危险 > 导航关键目标 > 其余」，并给每个方位留配额；
        4. 追加摘要直到接近预算上限，被截断的只是旧提示，本帧所有目标仍由云端完整识别。
        """
        tracker = self.pose_tracker
        current_zone = self.smap.find_zone(zone_name) if zone_name else None
        current_pos = current_zone.center if current_zone else tracker.pose.position
        items: List[Dict] = []
        for obj in self.smap.objects.values():
            z = self.smap.zones.get(obj.zone_id)
            direction, level, dist = tracker.relative_to_pose(obj.map_position)
            if direction == "back":
                continue
            # 当前区全部纳入；相邻区仅在建图半径内纳入
            same_zone = bool(zone_name and z is not None and z.name == zone_name)
            near_zone = bool(z is not None and
                             z.center.horizontal_distance_to(current_pos) <= self.build_radius + 3.0)
            if zone_name and not (same_zone or near_zone):
                continue
            if not same_zone and dist > self.build_radius + 5.0:
                continue
            items.append({
                "label": obj.label, "direction": direction, "level": level,
                "stability": obj.stability, "danger": obj.danger,
                "age": max(0, frame_idx - obj.last_refresh_frame),
                "dist": dist,
                "key": (obj.label, direction, level),
                "priority": (not obj.danger,
                             not any(kw in obj.label for kw in NAVIGATION_KEYWORDS),
                             obj.last_refresh_frame < frame_idx - 30),
            })
        # 同标签+同方位+同距离等级聚合，避免一排座椅占满上下文
        buckets: Dict[tuple, Dict] = {}
        for it in items:
            b = buckets.get(it["key"])
            if b is None:
                buckets[it["key"]] = {**it, "count": 1}
            else:
                b["count"] += 1
                b["priority"] = min(b["priority"], it["priority"])
                b["age"] = min(b["age"], it["age"])
                b["dist"] = min(b["dist"], it["dist"])
        merged = sorted(buckets.values(), key=lambda x: (x["priority"], x["dist"]))

        # 先给每个方向留配额，再按优先级补齐剩余名额
        chosen: List[Dict] = []
        used_keys: set = set()
        for direction in DIRECTIONS:
            for it in merged:
                if it["direction"] == direction:
                    chosen.append(it)
                    used_keys.add(it["key"])
                    if sum(1 for c in chosen if c["direction"] == direction) >= CONTEXT_DIRECTION_QUOTA:
                        break
        for it in merged:
            if it["key"] not in used_keys:
                chosen.append(it)

        nearby: List[Dict] = []
        used_bytes = 2  # []
        truncated = 0
        for it in chosen[:MAX_CONTEXT_OBJECTS]:
            summary = self._summary(it)
            if it["count"] > 1:
                summary["count"] = it["count"]
            cost = len(json.dumps(summary, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if used_bytes + cost > self.context_budget_bytes:
                truncated += 1
                continue
            nearby.append(summary)
            used_bytes += cost
        self.last_context_truncated = truncated
        return {
            "zone": zone_name,
            "build_radius_m": self.build_radius,
            "context_budget_bytes": self.context_budget_bytes,
            "nearby": nearby,
        }

    def commands_from_vision(self, vision: VisionResult) -> List[Dict]:
        """AI 输出 → 简短命令列表（网络只传这类短文本，不传地图）。"""
        return [{
            "op": "UPSERT" if obs.resolved_stability != DYNAMIC else "REPORT_DYNAMIC",
            "label": obs.label,
            "direction": obs.direction,
            "distance_level": obs.distance_level,
            "height_level": obs.height_level,
            "stability": obs.resolved_stability,
            "danger": obs.danger,
            "traversable": obs.traversable,
            "detail": obs.detail,
        } for obs in vision.observations]

    def apply_vision(self, frame: CameraFrame, vision: VisionResult,
                     frame_idx: int = 0) -> List[MapObject]:
        """把 AI 的分析结果转换为命令，再由本地命令执行器逐条写入地图。"""
        zone = self.smap._ensure_zone(vision.zone_type, vision.zone_name, self.pose.position)
        self.smap._record_transition(zone.id)
        self.smap.dynamic_objects.clear()
        touched: List[MapObject] = []
        for cmd in self.commands_from_vision(vision):
            obs = SemanticObservation(
                label=cmd["label"],
                direction=cmd.get("direction", "front"),
                distance_level=cmd.get("distance_level", "mid"),
                height_level=cmd.get("height_level", "ground"),
                danger=bool(cmd.get("danger", False)),
                traversable=bool(cmd.get("traversable", True)),
                stability=cmd.get("stability", ""),
                detail=cmd.get("detail", ""),
            )
            map_pos = self.pose_tracker.observation_to_map(
                obs.direction, obs.distance_level, obs.height_level,
                frame.pixel_height, frame.reference_label,
            )
            obj = self.smap.apply_observation(zone, obs, map_pos, frame, frame_idx)
            self.executed_commands.append({"op": cmd["op"], "label": obs.label})
            touched.append(obj)
        self.smap._mark_missing(touched)
        return touched

    def pose_status(self, zone_name: str = "") -> Dict:
        """内部位姿状态：地图坐标、朝向（角度+罗盘）、所在区域与附近语义对象。"""
        if not zone_name and self.smap.last_zone_id in self.smap.zones:
            zone_name = self.smap.zones[self.smap.last_zone_id].name
        return self.navigator.pose_status(self.pose, zone_name, self.smap)

    def plan_to(self, target: str, start_zone_id: str = ""):
        """基于本地地图坐标构建通往目标的路径与语音转向指令。"""
        plan = self.navigator.plan_to(self.smap, self.pose, target, start_zone_id)
        self.current_plan = plan if plan.success else self.current_plan
        return plan

    def next_guidance(self) -> str:
        """行走中按当前位姿播报下一步方向（闭环导航）。"""
        if self.current_plan is None:
            return "尚未规划导航路线"
        return self.navigator.guide_along(self.current_plan, self.pose, self.navigator.step_length)

    def save_json(self, path) -> None:
        Path(path).write_text(
            json.dumps(self.smap.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

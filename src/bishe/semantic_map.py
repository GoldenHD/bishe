"""自主增量室内语义蓝图（缓存）：地图坐标存储 + 按语义区组织 + 自适应稳定性分级。

- 静态层 / 半静态层进入长期蓝图缓存（可导出 JSON），存的是地图坐标而非"拍照时的右前方"；
- 动态目标（行人、临时障碍）只更新当前帧状态，不污染长期蓝图；
- 稳定性不写死：按跨帧观测历史自适应调整（位移/缺失 → 快速降级，多次一致 → 缓慢升级）；
- 同区 + 同标签 + 地图坐标接近的多次观测融合去重；危险标记只增不减。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from .localization import PoseTracker
from .types import (
    DYNAMIC,
    SEMI_STATIC,
    STATIC,
    STABILITY_DOWNGRADE_MISS,
    STABILITY_DOWNGRADE_SHIFT,
    STABILITY_UPGRADE_CONSISTENT,
    CameraFrame,
    MapObject,
    Pose3D,
    SemanticObservation,
    SemanticZone,
    Vec3,
    VisionResult,
    ZoneLink,
)


class SemanticMap:
    """地图坐标系下的轻量三维语义蓝图缓存，不依赖人工预画。"""

    def __init__(self, matching_radius: float = 1.2) -> None:
        self.zones: Dict[str, SemanticZone] = {}
        self.objects: Dict[str, MapObject] = {}
        self.dynamic_objects: Dict[str, MapObject] = {}
        self.zone_links: List[ZoneLink] = []
        self.last_zone_id: str = ""
        self.matching_radius = matching_radius
        self._zone_order = 0
        self._obj_order = 0
        self._dyn_order = 0

    def observe(self, frame: CameraFrame, vision: VisionResult, frame_idx: int = 0,
                pose: Optional[Pose3D] = None) -> List[MapObject]:
        """把一帧分析结果按观测位姿反算到地图坐标，融合进蓝图。"""
        current_pose = pose or Pose3D(Vec3(0.0, 0.0, 0.0), 0.0)
        tracker = PoseTracker()
        tracker.pose = current_pose
        zone = self._ensure_zone(vision.zone_type, vision.zone_name, current_pose.position)
        self._record_transition(zone.id)
        touched: List[MapObject] = []
        self.dynamic_objects.clear()
        for obs in vision.observations:
            map_pos = tracker.observation_to_map(obs.direction, obs.distance_level, obs.height_level)
            touched.append(self.apply_observation(zone, obs, map_pos, frame, frame_idx))
        self._mark_missing(touched)
        return touched

    def apply_observation(self, zone: SemanticZone, obs: SemanticObservation, map_pos: Vec3,
                          frame: CameraFrame, frame_idx: int = 0,
                          tracker: Optional[PoseTracker] = None) -> MapObject:
        """执行单条观测命令（坐标换算在本地完成），供 MapEngine 逐命令调用。"""
        stab = obs.resolved_stability
        if stab == DYNAMIC:
            self._dyn_order += 1
            dyn = MapObject(
                id=f"dyn_{self._dyn_order}", label=obs.label, zone_id=zone.id,
                map_position=map_pos, stability=DYNAMIC,
                danger=obs.danger, traversable=obs.traversable, detail=obs.detail,
                first_seen=frame.timestamp, last_seen=frame.timestamp,
                source_frame=frame.frame_id, last_refresh_frame=frame_idx,
            )
            self.dynamic_objects[dyn.id] = dyn
            return dyn
        return self._merge_or_create(zone.id, obs, map_pos, frame, frame_idx)

    def _mark_missing(self, touched: List[MapObject]) -> None:
        """本帧在预期位置未再观测到的对象累计 missed_count，触发自适应降级。"""
        seen_ids = {o.id for o in touched}
        for obj in self.objects.values():
            if obj.stability != DYNAMIC and obj.id not in seen_ids:
                obj.missed_count += 1
                if obj.missed_count >= STABILITY_DOWNGRADE_MISS and obj.stability == STATIC:
                    obj.stability = SEMI_STATIC
                    obj.consistent_count = 0

    def _ensure_zone(self, zone_type: str, zone_name: str,
                     position: Optional[Vec3] = None) -> SemanticZone:
        for z in self.zones.values():
            # 同一名称直接合并；同类型泛称走廊/房间也允许聚合，但要求访问位置接近，防止跨楼层/远端误并
            same_name = (z.name == zone_name and (position is None
                         or z.center.horizontal_distance_to(position) <= self.matching_radius * 5))
            same_generic = (z.zone_type == zone_type and zone_type in {"corridor", "room"}
                            and position is not None
                            and z.center.horizontal_distance_to(position) <= self.matching_radius * 3)
            if same_name or same_generic or (z.zone_type == zone_type and zone_type not in {"room", "corridor"}):
                if position is not None:
                    # 用访问位置增量更新区域中心，区域中心随行走自然落在可通行空间
                    c = z.center
                    updated = Vec3(
                        c.x + (position.x - c.x) * 0.08,
                        c.y + (position.y - c.y) * 0.08,
                        c.z,
                    )
                    self.zones[z.id] = SemanticZone(z.id, z.name, z.zone_type, updated)
                    return self.zones[z.id]
                return z
        self._zone_order += 1
        zone = SemanticZone(f"zone_{self._zone_order}", zone_name, zone_type, position or Vec3(0, 0, 0))
        self.zones[zone.id] = zone
        return zone

    def _record_transition(self, zone_id: str) -> None:
        """用户从一个语义区走到另一个语义区时，记录连通边（导航路网由行走自动生长）。"""
        prev = self.last_zone_id
        if prev and prev != zone_id:
            if not any({link.a, link.b} == {prev, zone_id} for link in self.zone_links):
                p1, p2 = self.zones[prev].center, self.zones[zone_id].center
                cost = max(1.0, round(p1.horizontal_distance_to(p2), 1))
                self.zone_links.append(ZoneLink(prev, zone_id, cost))
        self.last_zone_id = zone_id

    def link_zones(self, a: str, b: str, cost: float = 1.0) -> None:
        """显式绑定两个语义区连通（如人工校准或由轨迹补充）。"""
        if a in self.zones and b in self.zones and a != b:
            if not any({ln.a, ln.b} == {a, b} for ln in self.zone_links):
                self.zone_links.append(ZoneLink(a, b, cost))

    def _merge_or_create(self, zone_id: str, obs: SemanticObservation, map_pos: Vec3,
                         frame: CameraFrame, frame_idx: int) -> MapObject:
        # 同区域 + 同标签 + 地图坐标接近 → 视为同一物体的重复观测
        for obj in self.objects.values():
            if obj.zone_id == zone_id and obj.label == obs.label and \
                    obj.map_position.horizontal_distance_to(map_pos) <= self.matching_radius:
                shift = obj.map_position.horizontal_distance_to(map_pos)
                obj.observations_count += 1
                obj.last_seen = frame.timestamp
                obj.last_refresh_frame = frame_idx
                obj.danger = obj.danger or obs.danger
                obj.traversable = obj.traversable and obs.traversable
                if obs.detail and not obj.detail:
                    obj.detail = obs.detail
                obj.position_samples.append(map_pos)
                recent = obj.position_samples[-5:]
                obj.map_position = Vec3(
                    sorted(p.x for p in recent)[len(recent) // 2],
                    sorted(p.y for p in recent)[len(recent) // 2],
                    map_pos.z,
                )
                # 与中位坐标的偏差作为稳定性判据，单次异常不会污染位置
                jump = obj.map_position.horizontal_distance_to(map_pos)
                self._adapt_stability(obj, shift if shift <= jump else 0.0, obs.resolved_stability)
                return obj
        self._obj_order += 1
        given = obs.resolved_stability
        obj = MapObject(
            id=f"obj_{self._obj_order}",
            label=obs.label,
            zone_id=zone_id,
            map_position=map_pos,
            stability=STATIC if given == STATIC else SEMI_STATIC,
            danger=obs.danger,
            traversable=obs.traversable,
            detail=obs.detail,
            position_samples=[map_pos],
            first_seen=frame.timestamp,
            last_seen=frame.timestamp,
            source_frame=frame.frame_id,
            last_refresh_frame=frame_idx,
        )
        self.objects[obj.id] = obj
        return obj

    @staticmethod
    def _adapt_stability(obj: MapObject, shift: float, observed_stability: str) -> None:
        """稳定性自适应：位移/缺失 → 快速降级；多次位置一致 → 缓慢升级为静态。

        observed_stability 已是本地按标签判定的类别，而非 VLM 单帧猜测。
        """
        obj.missed_count = 0
        if shift > STABILITY_DOWNGRADE_SHIFT or observed_stability == DYNAMIC:
            obj.stability = SEMI_STATIC
            obj.consistent_count = 0
            return
        obj.consistent_count += 1
        if obj.consistent_count >= STABILITY_UPGRADE_CONSISTENT and obj.traversable:
            obj.stability = STATIC

    def current_frame_view(self, pose: Pose3D, current_objects: List[MapObject]) -> List[tuple]:
        """把当前帧对象（含动态）换算成相对用户此刻位姿的 (对象, 方位, 距离等级, 距离)。"""
        tracker = PoseTracker()
        tracker.pose = pose
        return [(o, *tracker.relative_to_pose(o.map_position, pose)) for o in current_objects]

    def query(self, keyword: str, zone_id: Optional[str] = None) -> List[MapObject]:
        """按名称/别名查询长期蓝图（静态 + 半静态），可限定当前语义区。"""
        kw = keyword.strip().lower()
        if not kw:
            return []
        result = []
        for obj in self.objects.values():
            if zone_id and obj.zone_id != zone_id:
                continue
            keys = obj.keywords()
            if kw in keys or any(kw in k for k in keys) or kw in obj.label.lower():
                result.append(obj)
        return result

    def objects_in_zone(self, zone_id: str) -> List[MapObject]:
        return [o for o in self.objects.values() if o.zone_id == zone_id]

    def current_zone_hazards(self, zone_id: str) -> List[MapObject]:
        return [o for o in self.objects_in_zone(zone_id) if o.danger]

    def find_zone(self, zone_name: str) -> Optional[SemanticZone]:
        for z in self.zones.values():
            if z.name == zone_name:
                return z
        return None

    def nearest_zone(self, pos: Vec3) -> Optional[SemanticZone]:
        if not self.zones:
            return None
        return min(self.zones.values(), key=lambda z: z.center.horizontal_distance_to(pos))

    def find_target(self, keyword: str) -> Optional[MapObject]:
        """按名称/别名在全图查找目标对象（供导航使用）。"""
        matches = self.query(keyword)
        if not matches:
            return None
        return min(matches, key=lambda o: o.label != keyword.strip())

    def to_dict(self) -> Dict:
        return {
            "zones": [
                {**vars(z), "center": [z.center.x, z.center.y, z.center.z]}
                for z in self.zones.values()
            ],
            "links": [vars(ln) for ln in self.zone_links],
            "last_zone_id": self.last_zone_id,
            "objects": [
                {**{k: v for k, v in vars(o).items() if k != "position_samples"},
                 "map_position": [o.map_position.x, o.map_position.y, o.map_position.z],
                 "position_samples": [[p.x, p.y, p.z] for p in o.position_samples[-5:]]}
                for o in self.objects.values()
            ],
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "SemanticMap":
        """从本地蓝图 JSON 恢复地图（地图始终留在本机，不经网络传输）。"""
        smap = cls()
        for z in data.get("zones", []):
            c = z.get("center", [0, 0, 0])
            zone = SemanticZone(z["id"], z["name"], z.get("zone_type", "room"),
                                Vec3(c[0], c[1], c[2]))
            smap.zones[zone.id] = zone
            smap._zone_order = max(smap._zone_order, int(z["id"].split("_")[-1]))
        for ln in data.get("links", []):
            smap.zone_links.append(ZoneLink(ln["a"], ln["b"], float(ln.get("cost", 1.0))))
        smap.last_zone_id = data.get("last_zone_id", "")
        for o in data.get("objects", []):
            p = o.get("map_position", [0, 0, 0])
            obj = MapObject(
                id=o["id"], label=o["label"], zone_id=o["zone_id"],
                map_position=Vec3(p[0], p[1], p[2]),
                stability=o.get("stability", SEMI_STATIC),
                danger=bool(o.get("danger", False)),
                traversable=bool(o.get("traversable", True)),
                detail=o.get("detail", ""),
                observations_count=int(o.get("observations_count", 1)),
                consistent_count=int(o.get("consistent_count", 1)),
                missed_count=int(o.get("missed_count", 0)),
                position_samples=[Vec3(*s) for s in o.get("position_samples", [])] or [Vec3(p[0], p[1], p[2])],
                last_refresh_frame=int(o.get("last_refresh_frame", 0)),
                first_seen=o.get("first_seen", ""),
                last_seen=o.get("last_seen", ""),
                source_frame=o.get("source_frame", ""),
            )
            smap.objects[obj.id] = obj
            smap._obj_order = max(smap._obj_order, int(obj.id.split("_")[-1]))
        return smap

    def save_json(self, path) -> None:
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

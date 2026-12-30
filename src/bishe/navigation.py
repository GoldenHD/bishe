"""导航核心：地图坐标路径构建 + 纯语音位置/朝向/转向播报。

导航是地图存在的意义；服务对象是视障人士，因此**用户端只有语音，没有可视化界面**：
  1. 随时用语音回答"我在哪、朝向哪、周围有什么"；
  2. 由语义区连通图（行走自动学习，必要时按距离粗略推测）与对象地图坐标构建路径；
  3. 把路径转成"直行/左转/右转约 X 步"的语音指令（距离内部仍按米算，按个人步长换算成步），并叠加沿途危险提醒；
  4. 行走中按当前位姿持续语音引导，危险信息可抢占普通播报。
内部仍维护坐标/朝向/连通图等地图状态，但不把可视化当作用户交互。
不做厘米级 SLAM/自动避障；路径与定位均为辅助级粗略估计。
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .localization import PoseTracker
from .semantic_map import SemanticMap
from .spatial_scale import OdometryScale
from .types import MapObject, Pose3D, Vec3

COMPASS = (
    (22.5, "北"), (67.5, "东北"), (112.5, "东"), (157.5, "东南"),
    (202.5, "南"), (247.5, "西南"), (292.5, "西"), (337.5, "西北"),
)


@dataclass
class NavigationPlan:
    """一次导航结果：路径上的地图坐标路点与逐步语音指令。"""
    success: bool
    target: str
    target_object: Optional[MapObject] = None
    zone_path: Tuple[str, ...] = ()
    waypoints: Tuple[Vec3, ...] = ()
    instructions: Tuple[str, ...] = ()
    total_length: float = 0.0
    message: str = ""
    inferred_links: bool = False   # 是否用到了未经行走验证的粗略连通推测

    @property
    def summary(self) -> str:
        if not self.success:
            return self.message
        return "；".join(self.instructions)


class Navigator:
    """基于地图坐标的语义区路径规划与纯语音位置/朝向播报。"""

    def __init__(self, max_inferred_distance: float = 20.0,
                 step_length: float = OdometryScale.step_length) -> None:
        self.max_inferred_distance = max_inferred_distance
        self.step_length = step_length

    @staticmethod
    def _steps_text(distance_m: float, step_length: float = OdometryScale.step_length) -> str:
        """把内部米制距离换成用户可感知的步数；很短的距离直接说「几步」。"""
        steps = max(1, round(distance_m / step_length))
        if steps <= 2:
            return "几步"
        return f"约{steps}步"

    # ---------- 1. 实时位姿的语音表达（内部保留坐标，用户只听语义） ----------
    @staticmethod
    def pose_status(pose: Pose3D, zone_name: str = "",
                    smap: Optional[SemanticMap] = None,
                    current_objects: Optional[List[MapObject]] = None) -> Dict:
        """内部位姿状态：坐标/朝向/区域/周边对象，供地图计算与日志，不作为用户可视化界面。"""
        deg = math.degrees(pose.yaw) % 360.0
        compass = next((name for limit, name in COMPASS if deg < limit), "北")
        status: Dict = {
            "x": round(pose.position.x, 2),
            "y": round(pose.position.y, 2),
            "z": round(pose.position.z, 2),
            "yaw_rad": round(pose.yaw, 3),
            "yaw_deg": round(deg, 1),
            "heading": compass,
            "forward": [round(pose.forward().x, 3), round(pose.forward().y, 3)],
            "zone": zone_name,
        }
        if smap is not None:
            tracker = PoseTracker()
            tracker.pose = pose
            refs = current_objects if current_objects is not None else list(smap.objects.values())
            nearby = []
            for obj in refs:
                direction, level, dist = tracker.relative_to_pose(obj.map_position, pose)
                if dist <= 8.0:
                    nearby.append({
                        "label": obj.label, "direction": direction,
                        "distance_level": level, "distance_m": round(dist, 1),
                        "danger": obj.danger,
                    })
            status["nearby"] = sorted(nearby, key=lambda i: i["distance_m"])[:8]
        return status

    @staticmethod
    def describe_pose(status: Dict) -> str:
        """把内部位姿转成视障用户可直接听懂的语义语音（不报数字坐标）。"""
        zone = status.get("zone") or "未知区域"
        text = f"您现在位于{zone}，面朝{status['heading']}方向"
        hazards = [i for i in status.get("nearby", []) if i["danger"]]
        if hazards:
            from .dialogue import DIRECTION_CN, describe_view
            h = hazards[0]
            obj = MapObject(id="", label=h["label"], zone_id="",
                            map_position=Vec3(0, 0, 0), danger=True)
            text += "；" + describe_view((obj, h["direction"], h["distance_level"], h["distance_m"]))
        return text

    @staticmethod
    def pose_briefing(smap: SemanticMap, pose: Pose3D, zone_name: str = "") -> str:
        """位置/朝向发生变化时主动语音简报（仅语义，不报坐标数字）。"""
        tracker = PoseTracker()
        tracker.pose = pose
        z = smap.find_zone(zone_name) or smap.nearest_zone(pose.position)
        name = z.name if z else "未知区域"
        deg = math.degrees(pose.yaw) % 360.0
        heading = next((n for limit, n in COMPASS if deg < limit), "北")
        return f"您现在位于{name}，面朝{heading}方向"

    # ---------- 2. 语义区连通图与 A* ----------
    def _effective_links(self, smap: SemanticMap) -> Tuple[Dict[str, List[Tuple[str, float]]], bool]:
        """优先使用行走学到的连通边；若目标区尚未连通，按中心距离做粗略推测并标记。"""
        adj: Dict[str, List[Tuple[str, float]]] = {z: [] for z in smap.zones}
        for ln in smap.zone_links:
            if ln.a in adj and ln.b in adj:
                adj[ln.a].append((ln.b, ln.cost))
                adj[ln.b].append((ln.a, ln.cost))
        inferred = False
        ids = list(smap.zones)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if any(nb == b for nb, _ in adj[a]):
                    continue
                d = smap.zones[a].center.horizontal_distance_to(smap.zones[b].center)
                if d <= self.max_inferred_distance:
                    adj[a].append((b, round(d, 1)))
                    adj[b].append((a, round(d, 1)))
                    inferred = True
        return adj, inferred

    @staticmethod
    def _zone_risk(smap: SemanticMap, zone_id: str) -> float:
        hazards = sum(1 for o in smap.objects_in_zone(zone_id) if o.danger)
        return min(2.0, 0.25 * hazards)

    def zone_path(self, smap: SemanticMap, start_zone: str, goal_zone: str) -> Tuple[List[str], bool]:
        """A* 求语义区序列；代价 = 连通距离 × (1 + 区域危险惩罚)。"""
        adj, inferred = self._effective_links(smap)
        if start_zone not in adj or goal_zone not in adj:
            return [], inferred
        if start_zone == goal_zone:
            return [start_zone], inferred
        heap = [(smap.zones[start_zone].center.horizontal_distance_to(
            smap.zones[goal_zone].center), 0.0, start_zone)]
        g = {start_zone: 0.0}
        came_from: Dict[str, str] = {}
        visited: set[str] = set()
        while heap:
            _, cost, cur = heapq.heappop(heap)
            if cur in visited:
                continue
            visited.add(cur)
            if cur == goal_zone:
                path = [cur]
                while path[-1] != start_zone:
                    path.append(came_from[path[-1]])
                return path[::-1], inferred
            for nb, dist in adj[cur]:
                step = dist * (1.0 + self._zone_risk(smap, nb))
                new_cost = cost + step
                if new_cost < g.get(nb, math.inf):
                    g[nb] = new_cost
                    came_from[nb] = cur
                    h = smap.zones[nb].center.horizontal_distance_to(smap.zones[goal_zone].center)
                    heapq.heappush(heap, (new_cost + h, new_cost, nb))
        return [], inferred

    # ---------- 3. 由路径生成转向语音指令 ----------
    @staticmethod
    def turn_instruction(prev: Vec3, cur: Vec3, pose: Pose3D,
                         step_length: float = OdometryScale.step_length) -> str:
        """按用户当前朝向，把一段地图坐标位移转成"直行/左转/右转约 X 步"。"""
        dist = prev.horizontal_distance_to(cur)
        if dist < 0.2:
            return ""
        world_heading = math.atan2(cur.x - prev.x, cur.y - prev.y)
        diff = math.atan2(math.sin(world_heading - pose.yaw), math.cos(world_heading - pose.yaw))
        deg = math.degrees(diff)
        if abs(deg) < 22.5:
            turn = "直行"
        elif 22.5 <= deg < 112.5:
            turn = "右转"
        elif -112.5 < deg <= -22.5:
            turn = "左转"
        else:
            turn = "向后转"
        if dist / step_length <= 2:
            return f"{turn}几步"
        return f"{turn}约{round(dist / step_length)}步"

    @staticmethod
    def _along_route_hazards(smap: SemanticMap, wps: Tuple[Vec3, ...]) -> List[str]:
        """检查路径附近（1m 内）的危险对象，给出沿途提醒。"""
        labels: List[str] = []
        for obj in smap.objects.values():
            if not obj.danger:
                continue
            p = obj.map_position
            for a, b in zip(wps, wps[1:]):
                vx, vy = b.x - a.x, b.y - a.y
                seg2 = vx * vx + vy * vy
                if seg2 < 1e-6:
                    continue
                t = max(0.0, min(1.0, ((p.x - a.x) * vx + (p.y - a.y) * vy) / seg2))
                proj = Vec3(a.x + vx * t, a.y + vy * t, 0.0)
                if p.horizontal_distance_to(proj) <= 1.0 and obj.label not in labels:
                    labels.append(obj.label)
                    break
        return labels

    def plan_to(self, smap: SemanticMap, pose: Pose3D, target_keyword: str,
                start_zone_id: str = "") -> NavigationPlan:
        """从当前地图坐标到目标对象构建路径，并给出语音转向指令。"""
        target = smap.find_target(target_keyword)
        if target is None:
            return NavigationPlan(False, target_keyword, message=f"地图中还没有找到“{target_keyword}”")
        start_zone = start_zone_id or (
            smap.last_zone_id if smap.last_zone_id in smap.zones else
            (smap.nearest_zone(pose.position).id if smap.nearest_zone(pose.position) else "")
        )
        if not start_zone or target.zone_id not in smap.zones:
            return NavigationPlan(False, target_keyword, target, message="区域信息不足，暂无法规划路线")

        zpath, inferred = self.zone_path(smap, start_zone, target.zone_id)
        if not zpath:
            return NavigationPlan(False, target_keyword, target,
                                  message="尚未走过通往该区域的路线，请先探索附近再规划",
                                  inferred_links=inferred)

        wps: List[Vec3] = [pose.position]
        for zid in zpath:
            c = smap.zones[zid].center
            if c.horizontal_distance_to(wps[-1]) > 0.4:
                wps.append(c)
        if target.map_position.horizontal_distance_to(wps[-1]) > 0.3:
            wps.append(target.map_position)
        if len(wps) < 2:
            return NavigationPlan(True, target_keyword, target, tuple(zpath), tuple(wps),
                                  (f"已到达{target.label}附近",), 0.0, "已到达", inferred)

        segments = [self.turn_instruction(a, b, pose, self.step_length)
                    for a, b in zip(wps, wps[1:])]
        instructions = [s for s in segments if s]
        total = sum(a.horizontal_distance_to(b) for a, b in zip(wps, wps[1:]))
        hazards = self._along_route_hazards(smap, tuple(wps))
        intro = f"前往{target.label}，"
        if inferred:
            intro += "按粗略推测路线，"
        if hazards:
            intro += "注意沿途有" + "、".join(hazards) + "，"
        instructions[0] = intro + instructions[0]
        instructions.append(f"到达{target.label}附近")
        return NavigationPlan(True, target_keyword, target, tuple(zpath), tuple(wps),
                              tuple(instructions), round(total, 1), "规划成功", inferred)

    @staticmethod
    def guide_along(plan: NavigationPlan, pose: Pose3D,
                    step_length: float = OdometryScale.step_length) -> str:
        """行走过程中按当前位姿给出下一步语音提示（闭环导航）。"""
        if not plan.success or len(plan.waypoints) < 2:
            return plan.message
        target = plan.target_object
        if target is not None and pose.position.horizontal_distance_to(target.map_position) <= 1.5:
            return f"已到达{target.label}附近"
        tracker = PoseTracker()
        tracker.pose = pose
        nxt = plan.waypoints[1]
        direction, level, dist = tracker.relative_to_pose(nxt, pose)
        from .dialogue import DIRECTION_CN, DISTANCE_CN
        steps = Navigator._steps_text(dist, step_length)
        return f"继续向{DIRECTION_CN.get(direction, direction)}走{steps}（{DISTANCE_CN.get(level, '')}）"

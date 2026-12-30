"""粗略定位与坐标换算：维护用户位姿，并把观测/蓝图在"自我中心"与"地图坐标"间换算。

- 手机端 IMU 计步 + 航向给出用户粗略位姿（不做精确 SLAM）；
- 观测时：把"此刻的相对方位 + 粗略距离"反算成地图坐标再写入蓝图；
- 问答时：把蓝图对象的地图坐标换算成"相对此刻用户的方位与远近"，转身后回答依然正确。
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Tuple

from .spatial_scale import DISTANCE_METERS, HEIGHT_METERS, OdometryScale, ScaleModel
from .types import Pose3D, Vec3


# 自我中心方位标签对应的偏航角（弧度，0=正前方，正=向右）
DIRECTION_ANGLE: Dict[str, float] = {
    "front": 0.0,
    "front-left": -math.pi / 4,
    "front-right": math.pi / 4,
    "left": -math.pi / 2,
    "right": math.pi / 2,
    "back": math.pi,
}

def direction_to_angle(direction: str) -> float:
    return DIRECTION_ANGLE.get(direction, 0.0)


def angle_to_direction(angle: float) -> str:
    """把相对朝向角（弧度，-π~π，正=右）量化为 5 个方位标签。"""
    a = math.atan2(math.sin(angle), math.cos(angle))
    deg = math.degrees(a)
    if -22.5 <= deg < 22.5:
        return "front"
    if 22.5 <= deg < 67.5:
        return "front-right"
    if 67.5 <= deg < 112.5:
        return "right"
    if -67.5 <= deg < -22.5:
        return "front-left"
    if -112.5 <= deg < -67.5:
        return "left"
    return "back"


def distance_to_level(dist: float) -> str:
    if dist < 1.5:
        return "near"
    if dist < 4.0:
        return "mid"
    return "far"


class PoseTracker:
    """位姿估计与自我中心/地图坐标换算；尺度策略由 ScaleModel 注入。

    默认 OdometryScale（IMU 计步 + 粗距离等级），真机可注入 ArCoreScale
    或标定后的 OdometryScale，上层业务代码无需改动。
    """

    def __init__(self, step_length: float = 0.65,
                 scale: Optional[ScaleModel] = None) -> None:
        self.scale: ScaleModel = scale or OdometryScale(step_length=step_length)
        self.pose = Pose3D(Vec3(0.0, 0.0, 0.0), 0.0)

    @property
    def step_length(self) -> float:
        if isinstance(self.scale, OdometryScale):
            return self.scale.step_length
        return 0.0

    def update(self, yaw_delta: float = 0.0, steps: float = 0.0,
               delta_m: Optional[Vec3] = None) -> Pose3D:
        self.pose = self.scale.pose_after_move(self.pose, yaw_delta, steps, delta_m)
        return self.pose

    def observation_to_map(self, direction: str, distance_level: str,
                           height_level: str = "ground",
                           pixel_height: Optional[float] = None,
                           reference_label: str = "") -> Vec3:
        """把当前帧的自我中心观测反算成地图坐标（单位：米）。"""
        angle = self.pose.yaw + direction_to_angle(direction)
        dist = self.scale.frame_distance_m(distance_level, height_level,
                                           pixel_height, reference_label)
        z = HEIGHT_METERS.get(height_level, 0.0)
        return Vec3(
            self.pose.position.x + math.sin(angle) * dist,
            self.pose.position.y + math.cos(angle) * dist,
            z,
        )

    def relative_to_pose(self, target: Vec3, pose: Pose3D | None = None) -> Tuple[str, str, float]:
        """把地图坐标换算为相对指定位姿（默认当前位姿）的方位、距离等级与距离。"""
        p = pose or self.pose
        dx = target.x - p.position.x
        dy = target.y - p.position.y
        dist = math.hypot(dx, dy)
        # 目标绝对朝向角（0=地图 +y，正=右）
        world_angle = math.atan2(dx, dy)
        relative_angle = world_angle - p.yaw
        return angle_to_direction(relative_angle), distance_to_level(dist), dist

    @staticmethod
    def angle_diff(a: float, b: float) -> float:
        return math.atan2(math.sin(a - b), math.cos(a - b))

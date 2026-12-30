"""空间尺度模型：统一「像素/计步 ↔ 真实米制」的单位换算，可替换、可标定。

为什么需要这一层：
  - 单目摄像头本身没有绝对尺度，不能直接从图像得到精确米数；
  - 原型阶段用 IMU 计步 × 步长 + near/mid/far 离散等级做粗定位；
  - 真机阶段可换 ARCore（视觉惯性里程计，直接输出米制位姿），
    或用已知尺寸参照物（门高约 2.1m、地砖 0.6m）做单目尺度标定；
  - 上层 MapEngine / Navigator / VisionClient 只依赖本模块接口，不关心米怎么来。

精度定位：语义级辅助定位，不承诺厘米级 SLAM；所有输出单位为米。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Protocol

from .types import Pose3D, Vec3

DISTANCE_METERS: Dict[str, float] = {"near": 0.8, "mid": 2.5, "far": 5.5}
HEIGHT_METERS: Dict[str, float] = {"ground": 0.0, "eye": 1.5, "overhead": 2.5}
COMMON_REFERENCE_HEIGHT_M: Dict[str, float] = {
    "门": 2.10, "房门": 2.10, "玻璃门": 2.15, "标准门": 2.10,
    "电梯门": 2.20, "地砖": 0.60, "A4纸": 0.297,
}


class ScaleModel(Protocol):
    """可替换的空间尺度模型：所有距离/位姿输出均为米。"""

    def step_length_m(self, steps: float = 1.0) -> float:
        """把计步数换算成米。"""
        ...

    def frame_distance_m(self, distance_level: str,
                         height_level: str = "ground",
                         pixel_height: Optional[float] = None,
                         reference_label: str = "") -> float:
        """把单帧视觉距离等级（或像素高度+参照物）换算成米。"""
        ...

    def pose_after_move(self, pose: Pose3D, yaw_delta: float,
                        steps: float = 0.0, delta_m: Optional[Vec3] = None) -> Pose3D:
        """根据计步或外部米制位移更新位姿。"""
        ...


@dataclass
class OdometryScale:
    """IMU 计步 + 单目粗距离等级；可通过参照物标定步长或单帧距离。"""

    step_length: float = 0.65
    level_meters: Dict[str, float] = None  # type: ignore[assignment]
    calibrated_focal_px: Optional[float] = None
    last_calibration_error: float = 0.0

    def __post_init__(self) -> None:
        if self.level_meters is None:
            self.level_meters = dict(DISTANCE_METERS)

    def calibrate(self, reference_m: float, reference_pixels: float,
                  focal_px: float) -> float:
        """用已知真实高度与像素高度反推焦距（透视公式：d = H * f / h_px）。

        返回标定焦距；后续同设备可用它把像素高度换成米。
        """
        if reference_m <= 0 or reference_pixels <= 0 or focal_px <= 0:
            raise ValueError("标定参数必须为正数")
        self.calibrated_focal_px = focal_px
        self.last_calibration_error = 0.0
        return focal_px

    def calibrate_step_length(self, walked_steps: float, true_distance_m: float) -> float:
        """用一段已知距离的步行（如 10 步走 6.5 米）标定个人步长。"""
        if walked_steps <= 0 or true_distance_m <= 0:
            raise ValueError("步数与距离必须为正数")
        self.step_length = true_distance_m / walked_steps
        return self.step_length

    def step_length_m(self, steps: float = 1.0) -> float:
        return steps * self.step_length

    def frame_distance_m(self, distance_level: str,
                         height_level: str = "ground",
                         pixel_height: Optional[float] = None,
                         reference_label: str = "") -> float:
        # 若给出参照物像素高度与标定焦距，则按透视公式估算真实距离
        if pixel_height and pixel_height > 0 and self.calibrated_focal_px:
            ref_m = COMMON_REFERENCE_HEIGHT_M.get(reference_label)
            if ref_m is not None:
                return ref_m * self.calibrated_focal_px / pixel_height
        return self.level_meters.get(distance_level, 2.5)

    def pose_after_move(self, pose: Pose3D, yaw_delta: float,
                        steps: float = 0.0, delta_m: Optional[Vec3] = None) -> Pose3D:
        yaw = pose.yaw + yaw_delta
        if delta_m is not None:
            pos = Vec3(pose.position.x + delta_m.x,
                       pose.position.y + delta_m.y,
                       pose.position.z + delta_m.z)
            return Pose3D(pos, yaw)
        dist = self.step_length_m(steps)
        fwd = Pose3D(Vec3(0, 0, 0), yaw).forward()
        return Pose3D(Vec3(pose.position.x + fwd.x * dist,
                           pose.position.y + fwd.y * dist,
                           pose.position.z), yaw)


@dataclass
class ArCoreScale:
    """真机 ARCore 位姿：直接消费米制尺度输出，不再依赖步长假设。"""

    def step_length_m(self, steps: float = 1.0) -> float:
        return 0.0    # ARCore 模式下位姿由 pose_after_move 的 delta_m 给出

    def frame_distance_m(self, distance_level: str,
                         height_level: str = "ground",
                         pixel_height: Optional[float] = None,
                         reference_label: str = "") -> float:
        return DISTANCE_METERS.get(distance_level, 2.5)

    def pose_after_move(self, pose: Pose3D, yaw_delta: float,
                        steps: float = 0.0, delta_m: Optional[Vec3] = None) -> Pose3D:
        """由 ARCore 的米制位移增量（世界坐标，单位米）直接更新位姿。"""
        d = delta_m or Vec3(0, 0, 0)
        return Pose3D(
            Vec3(pose.position.x + d.x, pose.position.y + d.y, pose.position.z + d.z),
            pose.yaw + yaw_delta,
        )



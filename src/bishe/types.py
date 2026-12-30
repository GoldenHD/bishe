"""空间语义智能体的核心数据模型（纯标准库，简单可读）。

设计主线：手机后置摄像头逐帧变化检测（廉价）→ 分层触发视觉语义分析（昂贵）
          → 构建/刷新地图坐标系下的静态语义蓝图（3D 语义地图）→ 用户语音问答优先查蓝图，
          并按用户当前位姿把“地图坐标”换算成“此刻的自我中心方位”。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Dict, List, Set

# 三类稳定性分级：静态 / 半静态 / 动态
STATIC = "static"             # 一般不移动：墙、楼梯、电梯井、固定指示牌
SEMI_STATIC = "semi_static"   # 可能会移动：座椅、桌子、柜台、临时牌
DYNAMIC = "dynamic"           # 经常移动：行人、推车、临时障碍、开合的门
STABILITIES = (STATIC, SEMI_STATIC, DYNAMIC)

# 各类别的视觉语义复核间隔（帧数）
REFRESH_INTERVAL_FRAMES: Dict[str, int] = {
    STATIC: 30,        # 静态蓝图长时间缓存，仅在重访或低频复核
    SEMI_STATIC: 6,    # 半静态定期校正存在性与位置
    DYNAMIC: 1,        # 动态目标每帧做廉价变化/存在性判断，不入长期蓝图
}

# 默认类别归属（VLM 未给出 stability 时使用；运行期会被观测历史自适应修正）
DEFAULT_STABILITY: Dict[str, str] = {
    "墙": STATIC, "墙面": STATIC, "楼梯": STATIC, "台阶": STATIC,
    "电梯": STATIC, "电梯井": STATIC, "门框": STATIC, "固定指示牌": STATIC,
    "走廊": STATIC, "大厅": STATIC, "玻璃门": STATIC,
    "座椅": SEMI_STATIC, "椅子": SEMI_STATIC, "候诊椅": SEMI_STATIC,
    "桌子": SEMI_STATIC, "柜台": SEMI_STATIC, "垃圾桶": SEMI_STATIC,
    "临时牌": SEMI_STATIC, "门": SEMI_STATIC, "洗手间": STATIC,
    "行人": DYNAMIC, "推车": DYNAMIC, "障碍物": DYNAMIC,
    "施工区": DYNAMIC, "轮椅": DYNAMIC,
}

# 自适应稳定性阈值（降级快、升级慢，安全优先）
STABILITY_DOWNGRADE_SHIFT = 0.35     # 地图坐标位移超过 0.35m 立即降为 semi_static
STABILITY_DOWNGRADE_MISS = 1         # 在预期位置未再观测到 1 次即降级
STABILITY_UPGRADE_CONSISTENT = 5     # 连续 ≥5 次观测位置一致才升为 static


def classify_stability(label: str, given: str = "") -> str:
    """本地默认稳定性：VLM 的单帧猜测只作为弱先验，最终分级由跨帧观测历史决定。"""
    return DEFAULT_STABILITY.get(label, SEMI_STATIC)


@dataclass(frozen=True)
class Vec3:
    """局部/地图三维坐标：x=右, y=前, z=上（单位：米，单目估计为粗略值）。"""

    x: float
    y: float
    z: float = 0.0

    def distance_to(self, other: Vec3) -> float:
        return math.hypot(self.x - other.x, self.y - other.y, self.z - other.z)

    def horizontal_distance_to(self, other: Vec3) -> float:
        return math.hypot(self.x - other.x, self.y - other.y)


@dataclass(frozen=True)
class Pose3D:
    """用户位置与朝向（弧度，0 表示朝地图 +y 方向，正值表示向右转）。"""

    position: Vec3
    yaw: float = 0.0

    def forward(self) -> Vec3:
        return Vec3(math.sin(self.yaw), math.cos(self.yaw), 0.0)

    def right(self) -> Vec3:
        return Vec3(math.cos(self.yaw), -math.sin(self.yaw), 0.0)


@dataclass(frozen=True)
class SemanticZone:
    id: str
    name: str
    zone_type: str = "room"  # corridor / lobby / elevator_hall / room / restroom
    center: Vec3 = Vec3(0.0, 0.0, 0.0)  # 语义区中心（地图坐标，随观测更新）


@dataclass(frozen=True)
class ZoneLink:
    """两个语义区之间的连通关系（由行走轨迹自动学习，用于跨区导航）。"""
    a: str
    b: str
    cost: float = 1.0


@dataclass(frozen=True)
class CameraFrame:
    """手机摄像头采集的一帧（图像字节或离线测试帧文件名）。"""

    frame_id: str
    image_path: str = ""      # 真机/离线图片路径，供多模态模型读取
    note: str = ""            # 离线标注帧的说明
    timestamp: str = ""
    scene_signature: str = "" # 廉价变化检测签名（真机可为缩略图感知哈希；离线为场景标签）
    pixel_height: float = 0.0      # 可选：参照物在画面中的像素高度（配合尺度标定估算米数）
    reference_label: str = ""      # 可选：参照物标签（如"门"→约 2.10m），真机 ARCore 可不填


@dataclass(frozen=True)
class SemanticObservation:
    """单帧画面里识别到的一条空间语义观测（自我中心方位 + 粗略远近）。"""

    label: str
    direction: str = "front"          # front / front-left / front-right / left / right
    distance_level: str = "mid"       # near / mid / far（单目粗略估计，约 0.8 / 2.5 / 5.5 米）
    height_level: str = "ground"      # ground / eye / overhead（粗略三维层高线索）
    danger: bool = False
    traversable: bool = True
    stability: str = ""               # 仅保留兼容字段；最终分级由本地按观测历史判定
    op: str = ""                      # 云端帧内命令：UPSERT / REPORT_DYNAMIC（仅影响当前帧动态层）
    detail: str = ""

    @property
    def resolved_stability(self) -> str:
        """稳定性以本地多帧统计为准：这里只按标签取默认类别，不采信模型单帧猜测。"""
        return classify_stability(self.label)


@dataclass(frozen=True)
class VisionResult:
    """一帧画面的空间语义分析结果。"""

    frame_id: str
    zone_type: str = "corridor"
    zone_name: str = "走廊"
    observations: List[SemanticObservation] = field(default_factory=list)
    summary: str = ""


@dataclass
class MapObject:
    """地图坐标系下的对象节点：由多次摄像头观测融合而来，稳定性可自适应更新。"""

    id: str
    label: str
    zone_id: str
    map_position: Vec3                # 地图坐标系下的粗略三维位置（核心：不随用户转身而变）
    stability: str = SEMI_STATIC      # 初始分级，运行期按观测历史自适应调整
    danger: bool = False
    traversable: bool = True
    detail: str = ""
    observations_count: int = 1
    consistent_count: int = 1         # 连续位置一致次数（用于升级）
    missed_count: int = 0             # 在预期位置未再出现的次数（用于降级）
    position_samples: List[Vec3] = field(default_factory=list)  # 最近若干次观测坐标（抗异常值）
    last_refresh_frame: int = 0
    first_seen: str = ""
    last_seen: str = ""
    source_frame: str = ""

    def keywords(self) -> Set[str]:
        alias_map: Dict[str, Set[str]] = {
            "楼梯": {"台阶", "楼梯间", "扶梯"},
            "电梯": {"升降梯", "电梯口"},
            "洗手间": {"卫生间", "厕所", "洗手间标识"},
            "座椅": {"椅子", "候诊椅", "凳子"},
            "玻璃门": {"玻璃墙", "透明门"},
            "障碍物": {"路障", "杂物", "施工区"},
            "门": {"房门", "入口"},
        }
        return {self.label.lower()} | {a.lower() for a in alias_map.get(self.label, set())}


@dataclass(frozen=True)
class GuidanceMessage:
    """语音播报消息，priority 越大越紧急。"""

    priority: int
    text: str
    kind: str = "answer"  # answer / safety_alert / description


@dataclass
class AgentStepResult:
    """智能体一次取帧决策的结果。"""

    vision: VisionResult | None
    analyzed: bool               # 本帧是否触发了昂贵的视觉语义分析
    reason: str                  # 触发/跳过原因（便于测试与答辩解释）
    alerts: List[GuidanceMessage]
    answer: GuidanceMessage | None
    zone_id: str
    blueprint_objects: int       # 长期蓝图（静态+半静态）对象数
    dynamic_objects: int         # 当前帧动态目标数
    pose: Pose3D | None = None   # 本帧处理后的实时用户位姿（坐标/朝向）

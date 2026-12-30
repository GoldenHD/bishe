"""语音问答与主动安全告警：以语音为主的交互与决策层。

回答基于缓存蓝图，但方位/距离按"用户此刻位姿"实时换算，纠正转身与行走后的自我中心描述；
动态目标仅来自当前帧状态；危险告警优先级高于普通回答。
"""

from __future__ import annotations

from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from .types import GuidanceMessage, MapObject

DIRECTION_CN = {
    "front": "正前方", "front-left": "左前方", "front-right": "右前方",
    "left": "左侧", "right": "右侧", "back": "后方",
}
DISTANCE_CN = {"near": "很近", "mid": "不远处", "far": "较远处"}

ViewItem = Tuple[MapObject, str, str, float]  # (对象, 此刻方位, 此刻距离等级, 距离米数)


def describe_view(item: ViewItem) -> str:
    obj, direction, level, _ = item
    where = DIRECTION_CN.get(direction, direction)
    dist = DISTANCE_CN.get(level, "")
    if obj.danger:
        prefix = "注意，"
        if obj.label in {"楼梯", "台阶"}:
            return f"{prefix}{where}有{obj.label}（{dist}），请绕行，注意踏空"
        if obj.label in {"玻璃门", "玻璃墙", "透明门"}:
            return f"{prefix}{where}是{obj.label}（{dist}），请小心防撞"
        return f"{prefix}{where}有{obj.label}（{dist}），请注意避让"
    return f"{where}{dist}有{obj.label}"


class VoiceGuide:
    """按优先级队列组织播报，紧急告警抢占普通回答，同类告警带冷却去重。"""

    def __init__(self, alert_cooldown: int = 6) -> None:
        self._queue: Deque[GuidanceMessage] = deque()
        self.history: List[GuidanceMessage] = []
        self.alert_cooldown = alert_cooldown
        self._last_alert_frame: Dict[str, int] = {}
        self._frame_idx: int = 0

    def tick(self, frame_idx: int) -> None:
        self._frame_idx = frame_idx

    def emit(self, msg: GuidanceMessage, key: Optional[str] = None,
             returned: bool = True) -> None:
        if any(m.text == msg.text for m in self._queue):
            return
        # 同一危险目标在冷却帧内只播报一次，避免连续帧反复提示同一障碍
        if msg.kind == "safety_alert":
            k = key or msg.text
            if self._frame_idx - self._last_alert_frame.get(k, -999) < self.alert_cooldown:
                return
            self._last_alert_frame[k] = self._frame_idx
        if msg.priority >= 9:
            self._queue = deque(m for m in self._queue if m.priority >= 9)
        self._queue.append(msg)
        self._queue = deque(sorted(self._queue, key=lambda m: -m.priority))
        if returned:
            self.history.append(msg)

    def pop_next(self) -> Optional[GuidanceMessage]:
        if not self._queue:
            return None
        msg = self._queue.popleft()
        self.history.append(msg)
        return msg

    def drain(self) -> List[GuidanceMessage]:
        result: List[GuidanceMessage] = []
        while (msg := self.pop_next()) is not None:
            result.append(msg)
        return result


class VoiceAgent:
    """语音问答生成器：查缓存蓝图 + 按当前位姿换算自我中心方位。"""

    def respond(self, question: str, current_view: List[ViewItem],
                remembered_view: List[ViewItem], zone_name: str) -> GuidanceMessage:
        q = question.strip()
        if not q:
            return GuidanceMessage(3, "我没有听清，请再说一遍")

        if any(k in q for k in ("安全", "危险", "障碍", "能走", "能不能过")):
            hazards = [item for item in current_view if item[0].danger]
            if hazards:
                return GuidanceMessage(9, "；".join(describe_view(i) for i in hazards), "safety_alert")
            return GuidanceMessage(3, f"根据已建地图，当前{zone_name}未发现明显危险，但仍请缓慢前行")

        if any(k in q for k in ("前面", "眼前", "现在", "周围", "附近", "什么")):
            visible = [i for i in current_view if i[0].label not in {"走廊", "大厅", "房间"}]
            if not visible:
                visible = list(current_view)
            if not any(i[0].label not in {"走廊", "大厅", "房间"} for i in visible):
                visible = [i for i in remembered_view if i[0].label not in {"走廊", "大厅", "房间"}] or visible
            if not visible:
                return GuidanceMessage(3, f"当前位于{zone_name}，暂未识别到具体目标")
            current_ids = {i[0].id for i in current_view}
            from_memory = any(i[0].id not in current_ids for i in visible)
            answer = "；".join(describe_view(i) for i in visible[:3])
            if from_memory:
                answer = f"根据已建地图，{answer}（此前经过）"
            return GuidanceMessage(4 if not from_memory else 3, answer, "description")

        for item in current_view:
            if self._matches(item[0], q):
                return GuidanceMessage(4, describe_view(item), "answer")
        for item in remembered_view:
            if self._matches(item[0], q):
                return GuidanceMessage(3, f"根据已建地图，{describe_view(item)}（此前经过）", "answer")
        return GuidanceMessage(3, f"当前{zone_name}和已建地图里没有找到“{q}”相关的目标")

    @staticmethod
    def _matches(obj: MapObject, question: str) -> bool:
        q = question.lower()
        return any(k in q for k in obj.keywords())

"""画面空间语义分析：Facade（离线标注帧 / 可复用云端 VisionClient）。

端云请求契约、体积守卫、JSON 校验与失败降级统一在 cloud_client.py；
本模块只保留离线演示场景与向上兼容的 VisionAnalyzer 接口。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional

from .cloud_client import (
    DANGEROUS_LABELS,
    PROMPTS,
    SCHEMA_VERSION,
    SYSTEM_PROMPT,
    VisionAPIError,
    VisionClient,
    VisionRequest,
    request_from_frame,
)
from .types import CameraFrame, VisionResult

# 离线演示/测试用的真实室内场景帧标签（仅离线模式使用，不用于最终评测）
OFFLINE_SCENES: Dict[str, Dict] = {
    "corridor_seats": {
        "zone_type": "corridor", "zone_name": "主走廊",
        "observations": [
            {"label": "走廊", "direction": "front", "distance_level": "far", "detail": "通道通畅"},
            {"label": "座椅", "direction": "front-left", "distance_level": "mid", "detail": "靠墙候诊座椅"},
        ],
    },
    "stairs_ahead": {
        "zone_type": "corridor", "zone_name": "主走廊",
        "observations": [
            {"label": "楼梯", "direction": "front-right", "distance_level": "near",
             "danger": True, "traversable": False, "detail": "下行台阶，注意踏空"},
            {"label": "走廊", "direction": "front", "distance_level": "mid", "detail": "可绕行通道"},
        ],
    },
    "elevator_hall": {
        "zone_type": "elevator_hall", "zone_name": "电梯厅",
        "observations": [
            {"label": "电梯", "direction": "front", "distance_level": "near",
             "detail": "电梯门与上下按钮"},
            {"label": "玻璃门", "direction": "front-left", "distance_level": "near",
             "danger": True, "traversable": True, "detail": "透明玻璃，注意防撞"},
        ],
    },
    "restroom_sign": {
        "zone_type": "restroom", "zone_name": "洗手间入口",
        "observations": [
            {"label": "洗手间", "direction": "front-right", "distance_level": "mid",
             "detail": "门口有洗手间标识"},
            {"label": "门", "direction": "front-right", "distance_level": "mid", "detail": "洗手间门"},
        ],
    },
    "crowd_passing": {
        "zone_type": "corridor", "zone_name": "主走廊",
        "observations": [
            {"label": "行人", "direction": "front", "distance_level": "near",
             "stability": "dynamic", "danger": True, "detail": "迎面走过的行人"},
            {"label": "障碍物", "direction": "front-left", "distance_level": "near",
             "stability": "dynamic", "danger": True, "detail": "临时摆放的路障"},
        ],
    },
}


class VisionAnalyzer:
    """多模态视觉分析 Facade；仅离线模式显式开启时使用预置标注帧。

    真实模式把请求委托给可复用的 VisionClient，请求契约/限流/校验集中在一处。
    """

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str = "qwen-vl-max-latest", offline: bool | None = None,
                 strict: bool = False, client: Optional[VisionClient] = None) -> None:
        self.api_key = api_key or os.getenv("VISION_API_KEY")
        self.base_url = base_url or os.getenv("VISION_BASE_URL", "https://api.openai.com/v1")
        self.model = model
        self.offline = offline if offline is not None else not bool(self.api_key)
        self.strict = strict
        self.client = client or VisionClient(
            base_url=self.base_url, api_key=self.api_key or "", model=self.model,
            strict=self.strict,
        )

    @property
    def last_request_bytes(self) -> int:
        return self.client.last_request_bytes

    @property
    def last_error(self) -> str:
        return self.client.last_error

    @property
    def last_contract(self) -> Dict:
        return self.client.last_contract

    def analyze(self, frame: CameraFrame, context: Dict | None = None) -> VisionResult:
        """根据当前帧 + 精简上下文输出命令；实际地图更新由 MapEngine 执行。"""
        if self.offline or not frame.image_path:
            raw = self._offline_result(frame)
            validated = VisionClient.validate(raw)
            return VisionResult(
                frame_id=frame.frame_id, zone_type=validated.zone_type,
                zone_name=validated.zone_name, observations=validated.observations,
                summary=validated.summary,
            )
        req = request_from_frame(frame, context=context,
                                 zone_name=self.base_zone_name(frame))
        response = self.client.analyze(req)
        if response is None:
            if self.strict:
                raise VisionAPIError(self.last_error or "视觉 API 调用失败")
            return VisionResult(frame_id=frame.frame_id, zone_type="", zone_name="",
                                observations=[], summary="视觉分析暂不可用")
        return VisionResult(
            frame_id=frame.frame_id, zone_type=response.zone_type,
            zone_name=response.zone_name, observations=response.observations,
            summary=response.summary,
        )

    @staticmethod
    def base_zone_name(frame: CameraFrame) -> str:
        return Path(frame.image_path).stem if frame.image_path else frame.note

    def _offline_result(self, frame: CameraFrame) -> Dict:
        key = frame.note
        if key in OFFLINE_SCENES:
            return OFFLINE_SCENES[key]
        for name, scene in OFFLINE_SCENES.items():
            if name.split("_")[0] in key:
                return scene
        return {
            "zone_type": "room", "zone_name": "室内区域",
            "observations": [{"label": "门", "direction": "front", "distance_level": "mid"}],
            "summary": "室内门与墙面",
        }

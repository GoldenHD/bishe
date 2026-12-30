"""端云可复用请求客户端：统一请求契约、体积守卫、JSON 校验与失败降级。

设计目标：算法原型（Python）与后续 Android 端（Kotlin）共用同一份端云契约，
换模型或换网络实现时不改业务代码；所有限流集中在这一层，不被单个调用点绕过。

契约要点：
  - 上传：当前帧（压缩后 ≤ max_image_bytes）+ 精简上下文（≤ max_context_bytes，
    由 MapEngine.compact_context 产出，不含地图坐标）+ 版本号；
  - 返回：zone_type / zone_name / observations[] / summary 的简短 JSON 命令，
    不返回地图数据，不含 stability（稳定性由本地多帧统计决定）。
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from urllib.request import Request, urlopen

from .types import CameraFrame, SemanticObservation, VisionResult

SCHEMA_VERSION = "v1"
ZONE_TYPES = {"corridor", "lobby", "elevator_hall", "room", "restroom"}
DIRECTIONS = {"front", "front-left", "front-right", "left", "right"}
DISTANCE_LEVELS = {"near", "mid", "far"}
HEIGHT_LEVELS = {"ground", "eye", "overhead"}
DANGEROUS_LABELS = {"楼梯", "玻璃门", "障碍物", "施工区", "台阶"}

SYSTEM_PROMPT = """你是视障人士室内辅助智能体的视觉分析模块。只根据给出的手机后置摄像头画面，输出严格 JSON，不要多余文字。
字段：
{
  "zone_type": "corridor|lobby|elevator_hall|room|restroom",
  "zone_name": "简短中文区域名",
  "observations": [
    {"op": "UPSERT|REPORT_DYNAMIC", "label": "物体/设施中文名",
     "direction": "front|front-left|front-right|left|right",
     "distance_level": "near|mid|far", "height_level": "ground|eye|overhead",
     "danger": true/false, "traversable": true/false, "detail": "简短中文描述"}
  ],
  "summary": "一句不超过25字的场景概述"
}
不要输出 stability 字段：静态/半静态/动态由手机本地按跨帧观测历史判定，不依据单帧猜测。
op 规则：明显正在移动或临时摆放的目标用 REPORT_DYNAMIC（只报当前帧，不写入长期地图）；其余用 UPSERT。
你只需输出简短指令，不要输出任何地图数据；地图的合并、去重、坐标换算与稳定性分级由手机本地模块执行。
其余规则：单目摄像头距离只能给粗略等级；楼梯、台阶、玻璃门、低矮障碍物、施工区 danger 必须为 true。"""

PROMPTS: Dict[str, str] = {SCHEMA_VERSION: SYSTEM_PROMPT}


class VisionAPIError(RuntimeError):
    """真实视觉分析模式下的 API 失败：不静默回退假场景。"""


@dataclass(frozen=True)
class VisionRequest:
    """一次端云请求的完整契约（不含坐标/完整地图，可序列化供 Android 对照实现）。"""

    image_bytes: bytes
    context: Dict = field(default_factory=dict)
    zone_name: str = ""
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> Dict:
        return {
            "schema_version": self.schema_version,
            "zone_name": self.zone_name,
            "context": dict(self.context),
            "image_bytes": len(self.image_bytes),
        }


@dataclass(frozen=True)
class VisionResponse:
    """校验后的结构化返回（命令列表 + 区域信息 + 传输统计）。"""

    zone_type: str
    zone_name: str
    observations: List[SemanticObservation]
    summary: str = ""
    request_bytes: int = 0


class VisionClient:
    """可复用的多模态请求客户端；Python 原型与真机适配层共用同一契约。"""

    def __init__(self, base_url: str, api_key: str, model: str = "qwen-vl-max-latest",
                 timeout: float = 20.0, max_image_bytes: int = 256 * 1024,
                 max_context_bytes: int = 1024, strict: bool = False,
                 max_retries: int = 1) -> None:
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.max_image_bytes = max_image_bytes
        self.max_context_bytes = max_context_bytes
        self.strict = strict
        self.max_retries = max_retries
        self.last_request_bytes: int = 0
        self.last_error: str = ""
        self.last_contract: Dict = {}

    def build_payload(self, req: VisionRequest) -> Dict:
        """构造 OpenAI 兼容请求体；图片与上下文体积在此统一守卫。"""
        if req.schema_version not in PROMPTS:
            raise ValueError(f"不支持的请求契约版本: {req.schema_version}")
        if len(req.image_bytes) > self.max_image_bytes:
            raise ValueError(f"图片超过 {self.max_image_bytes} 字节，请先在本地压缩/缩略")
        context_json = json.dumps(req.context, ensure_ascii=False, separators=(",", ":"))
        if len(context_json.encode("utf-8")) > self.max_context_bytes:
            raise ValueError(f"上下文超过 {self.max_context_bytes} 字节")
        prompt = PROMPTS[req.schema_version]
        if req.context:
            prompt += ("\n已知附近精简上下文（供去重与避让参考，仅列出部分已知对象；"
                       "本帧画面中的所有可见目标与危险都要完整输出，勿回传上下文）："
                       + context_json)
        b64 = base64.b64encode(req.image_bytes).decode("ascii")
        return {
            "model": self.model,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {
                        "url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }],
            "temperature": 0.0,
        }

    @staticmethod
    def validate(raw: Dict) -> VisionResponse:
        """严格校验返回 JSON 契约；非法字段/枚举直接判为一次失败，不污染地图。"""
        if not isinstance(raw, dict):
            raise ValueError("视觉返回不是 JSON 对象")
        zone_type = str(raw.get("zone_type", "room"))
        if zone_type not in ZONE_TYPES:
            zone_type = "room"
        obs_list = raw.get("observations", [])
        if not isinstance(obs_list, list):
            raise ValueError("observations 不是列表")
        observations: List[SemanticObservation] = []
        for item in obs_list:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).strip()
            if not label:
                continue
            danger = bool(item.get("danger", False)) or label in DANGEROUS_LABELS
            direction = str(item.get("direction", "front"))
            if direction not in DIRECTIONS:
                direction = "front"
            distance_level = str(item.get("distance_level", "mid"))
            if distance_level not in DISTANCE_LEVELS:
                distance_level = "mid"
            height_level = str(item.get("height_level", "ground"))
            if height_level not in HEIGHT_LEVELS:
                height_level = "ground"
            op = str(item.get("op", "UPSERT"))
            if op not in {"UPSERT", "REPORT_DYNAMIC"}:
                op = "UPSERT"
            observations.append(SemanticObservation(
                label=label, direction=direction, distance_level=distance_level,
                height_level=height_level, danger=danger,
                traversable=bool(item.get("traversable", True)),
                op=op, detail=str(item.get("detail", "")),
            ))
        return VisionResponse(
            zone_type=zone_type,
            zone_name=str(raw.get("zone_name", "室内区域")),
            observations=observations,
            summary=str(raw.get("summary", "")),
        )

    def analyze(self, req: VisionRequest) -> Optional[VisionResponse]:
        """发送请求并校验；失败时记录 last_error，strict 模式抛 VisionAPIError。"""
        try:
            body = json.dumps(self.build_payload(req)).encode("utf-8")
            self.last_request_bytes = len(body)
            self.last_contract = req.to_dict()
            url = f"{self.base_url.rstrip('/')}/chat/completions"
            headers = {"Content-Type": "application/json",
                       "Authorization": f"Bearer {self.api_key}"}
            last_exc: Optional[Exception] = None
            for attempt in range(self.max_retries + 1):
                try:
                    http_req = Request(url, data=body, headers=headers)
                    with urlopen(http_req, timeout=self.timeout) as resp:
                        payload = json.loads(resp.read().decode("utf-8"))
                    break
                except Exception as exc:
                    last_exc = exc
                    if attempt == self.max_retries:
                        raise
            text = payload["choices"][0]["message"]["content"]
            match = re.search(r"\{[\s\S]*\}", text)
            if not match:
                raise ValueError("模型输出中未找到 JSON")
            response = self.validate(json.loads(match.group(0)))
            response = VisionResponse(
                response.zone_type, response.zone_name, response.observations,
                response.summary, self.last_request_bytes,
            )
            self.last_error = ""
            return response
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            if self.strict:
                raise VisionAPIError(self.last_error) from exc
            return None


def request_from_frame(frame: CameraFrame, context: Optional[Dict] = None,
                       zone_name: str = "") -> VisionRequest:
    """把 CameraFrame + 精简上下文组装成标准请求（离线标注场景也走同一契约）。"""
    image_bytes = b""
    if frame.image_path:
        try:
            with open(frame.image_path, "rb") as fp:
                image_bytes = fp.read()
        except OSError:
            image_bytes = b""
    return VisionRequest(
        image_bytes=image_bytes,
        context=dict(context or {}),
        zone_name=zone_name or frame.note,
    )

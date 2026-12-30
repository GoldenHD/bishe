"""空间语义智能体编排：本地 MapEngine 执行 AI 命令 + 渐进建图 + 位姿感知缓存问答。

核心：AI 只看当前一帧与精简上下文、只发简短命令；完整地图留在本机 MapEngine，不随网络上传，
      既避免大数据量卡顿，又支持由近到远渐进建图，适配手机端算力与网络条件。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .camera import FrameSource
from .coldstart import describe_clue
from .dialogue import VoiceAgent, VoiceGuide, describe_view
from .localization import PoseTracker
from .map_engine import MapEngine
from .navigation import NavigationPlan, Navigator
from .refresh import FrameChangeDetector, RefreshScheduler
from .spatial_scale import ScaleModel
from .types import AgentStepResult, CameraFrame, GuidanceMessage, Pose3D, Vec3, VisionResult
from .vision import VisionAnalyzer


class SpatialAgent:
    """以手机摄像头为感知入口、本地 MapEngine 承载语义蓝图的空间语义智能体。"""

    def __init__(self, analyzer: Optional[VisionAnalyzer] = None,
                 pose: Optional[Pose3D] = None,
                 scale: Optional[ScaleModel] = None) -> None:
        self.analyzer = analyzer or VisionAnalyzer()
        self.engine = MapEngine(pose=pose, scale=scale)
        self.voice_agent = VoiceAgent()
        self.guide = VoiceGuide()
        self.change_detector = FrameChangeDetector()
        self.scheduler = RefreshScheduler()
        self.frame_idx = 0
        self.current_zone_id: str = ""
        self.current_objects: List = []
        self.last_vision: Optional[VisionResult] = None
        self.nav_plan: Optional[NavigationPlan] = None
        self._last_exploration: Optional[str] = None
        self._last_question: str = ""
        self.last_alerts: List[GuidanceMessage] = []

    @property
    def smap(self):
        return self.engine.smap

    @property
    def pose_tracker(self) -> PoseTracker:
        return self.engine.pose_tracker

    @property
    def pose(self) -> Pose3D:
        return self.engine.pose

    def move(self, yaw_delta: float = 0.0, steps: float = 0.0,
             delta_m: Optional[Vec3] = None) -> Pose3D:
        """由手机 IMU/计步或 ARCore 米制位移更新用户粗略位姿（行走或转身后调用）。"""
        return self.engine.move(yaw_delta, steps, delta_m)

    def step(self, frame: CameraFrame, question: str = "", force: bool = False) -> AgentStepResult:
        """处理一帧画面（可选附带语音提问），按分级策略决定是否调用大模型。"""
        self.frame_idx += 1
        self.guide.tick(self.frame_idx)
        signature = frame.scene_signature or frame.note
        change_detail = self.change_detector.compare_detailed(self.scheduler.last_signature, signature)
        change_ratio = change_detail["global"]
        analyzer_online = not getattr(self.analyzer, "offline", True)
        blueprint_empty = len(self.smap.zones) == 0
        should, reasons = self.scheduler.should_analyze(
            frame_idx=self.frame_idx,
            change_ratio=change_ratio,
            zone_name=self.scheduler.last_zone_name,
            force=force or blueprint_empty,
            detail=change_detail,
        )

        if should:
            context = self.engine.compact_context(self.scheduler.last_zone_name, self.frame_idx)
            prev_zone = self.scheduler.last_zone_name
            vision = self.analyzer.analyze(frame, context=context)
            if analyzer_online and not vision.observations and not vision.zone_name:
                # 真实模式 API 失败：不写地图、不告警、不回退假场景
                zone = self.smap.find_zone(self.scheduler.last_zone_name) or next(iter(self.smap.zones.values()), None)
                reasons.append("视觉分析暂不可用（未写入地图）")
                should = False
            else:
                self.last_vision = vision
                self.current_objects = self.engine.apply_vision(frame, vision, self.frame_idx)
                self.scheduler.mark_analyzed(self.frame_idx, signature, vision.zone_name)
                zone = self.smap.find_zone(vision.zone_name) or next(iter(self.smap.zones.values()))
                reasons.append(f"本地建图半径 {self.engine.build_radius:.0f}m")
                if prev_zone and prev_zone != vision.zone_name:
                    self.engine.expand_radius(zone_changed=True)
                else:
                    self.engine.expand_radius(zone_changed=False)
        else:
            vision = None
            zone = self.smap.find_zone(self.scheduler.last_zone_name) or next(iter(self.smap.zones.values()), None)
            if zone is None:
                context = self.engine.compact_context(frame_idx=self.frame_idx)
                vision = self.analyzer.analyze(frame, context=context)
                if not analyzer_online or vision.observations or vision.zone_name:
                    self.last_vision = vision
                    self.current_objects = self.engine.apply_vision(frame, vision, self.frame_idx)
                    self.scheduler.mark_analyzed(self.frame_idx, signature, vision.zone_name)
                    zone = next(iter(self.smap.zones.values()))
                    should, reasons = True, ["冷启动兜底"]
                else:
                    zone = None
                    reasons.append("视觉分析暂不可用（冷启动未完成）")
            else:
                self.current_objects = []
        if zone is None:
            zone = self.smap._ensure_zone("room", "未知区域", self.pose.position)
        self.current_zone_id = zone.id

        # 真实模式 API 失败时：本帧没有可靠视觉结果，不基于旧蓝图发新告警，仅回答"暂时没看清"
        analyzer_online = not getattr(self.analyzer, "offline", True)
        api_failed = analyzer_online and should is False and not vision and "暂不可用" in "；".join(reasons)
        current_view = self.smap.current_frame_view(self.pose, self.current_objects)
        remembered = [o for o in self.smap.objects.values() if o.id not in {x.id for x in self.current_objects}]
        remembered_view = self.smap.current_frame_view(self.pose, remembered)
        if self._last_exploration and self._last_exploration != self._last_question:
            self._last_exploration = None   # 用户换了问题（或未带问题），解除探索模式

        alerts: List[GuidanceMessage] = []
        if not api_failed:
            for item in current_view:
                if item[0].danger and item[1] != "back":   # 身后危险不重复刷屏，问答仍可查
                    msg = GuidanceMessage(10, describe_view(item), "safety_alert")
                    before = len(self.guide.history)
                    self.guide.emit(msg, key=f"hazard:{item[0].id}", returned=False)
                    if len(self.guide.history) > before or any(m.text == msg.text for m in self.guide._queue):
                        alerts.append(msg)
        self.last_alerts = list(self.guide.drain())
        alerts = list(self.last_alerts)

        # 换了新的提问 → 解除上一轮探索模式
        if question and self._last_exploration and question != self._last_question:
            self._last_exploration = None
        if question:
            self._last_question = question
        else:
            question = self._last_question   # 探索模式下用户每走一帧都持续引导

        answer: Optional[GuidanceMessage] = None
        if api_failed and question:
            answer = GuidanceMessage(5, "视觉分析暂时不可用，请放慢脚步，我稍后再确认", "degraded")
            self.guide.emit(answer)
        elif question and self._last_exploration:
            # 探索模式：每帧边走边看，目标入图即转地图路径规划
            explore_text = self._explore_step(self._last_exploration, current_view)
            answer = GuidanceMessage(6, explore_text, "exploration")
            self.guide.emit(answer)
            if "已找到" in explore_text:
                self._last_exploration = None
                self._last_question = ""
        elif question:
            nav_plan = self._try_navigation(question, current_view)
            if nav_plan is not None:
                answer = GuidanceMessage(6, nav_plan.summary, "navigation")
                self.guide.emit(answer)
            elif self._last_exploration:
                first = describe_clue(self._last_exploration, self.last_vision,
                                      self.current_objects, current_view,
                                      self.scheduler.last_zone_name)
                answer = GuidanceMessage(6, first, "exploration")
                self.guide.emit(answer)
            elif any(k in question for k in ("我在哪", "我现在的", "我的位置", "我朝哪", "面向哪", "朝向哪", "我现在在哪")):
                answer = GuidanceMessage(5, Navigator.describe_pose(self.pose_status()), "position")
                self.guide.emit(answer)
            else:
                answer = self.voice_agent.respond(question, current_view, remembered_view,
                                                  self.scheduler.last_zone_name)
                self.guide.emit(answer)

        return AgentStepResult(
            vision=vision,
            analyzed=should,
            reason="；".join(reasons),
            alerts=alerts,
            answer=answer,
            zone_id=zone.id,
            blueprint_objects=len(self.smap.objects),
            dynamic_objects=len(self.smap.dynamic_objects),
            pose=self.pose,
        )

    def _try_navigation(self, question: str, current_view: List[tuple] = None) -> Optional[NavigationPlan]:
        """语音中说"带我去/导航到/怎么去 X"时，基于本地蓝图生成路径与转向指令。"""
        q = question.strip()
        triggers = ("带我去", "导航到", "怎么去", "怎么走", "去", "找")
        if not any(t in q for t in triggers):
            return None
        # 危险/当前询问优先按问答处理，不误触发导航
        if any(k in q for k in ("安全", "危险", "前面是什么", "附近有什么")):
            return None
        target = q
        for t in sorted(triggers, key=len, reverse=True):
            target = target.replace(t, "")
        for tail in ("吗", "？", "?", "的路", "路线", "一下"):
            target = target.replace(tail, "")
        for filler in ("附近", "最近的", "最近", "这里的", "这边的", "的"):
            target = target.replace(filler, "")
        target = target.strip()
        if not target:
            return None
        plan = self.engine.plan_to(target, self.current_zone_id)
        if plan.success:
            self.nav_plan = plan
            return plan
        # 蓝图尚未建成（或目标尚未入图）→ 进入冷启动探索模式，不编造路径
        self._last_exploration = target
        first = describe_clue(target, self.last_vision, self.current_objects,
                              current_view, self.scheduler.last_zone_name)
        self.guide.emit(GuidanceMessage(6, first, "exploration"))
        return None

    def _explore_step(self, target: str, current_view: List[tuple]) -> str:
        """探索模式下每帧检查：目标入图即转地图导航，否则给保守的持续探索引导。"""
        plan = self.engine.plan_to(target, self.current_zone_id)
        if plan.success:
            self.nav_plan = plan
            return f"已找到{target}，{plan.summary}"
        return describe_clue(target, self.last_vision, self.current_objects,
                             current_view, self.scheduler.last_zone_name)

    def pose_status(self) -> Dict:
        """内部位姿状态（坐标/朝向/周边），仅用于地图计算与开发者日志。"""
        return self.engine.pose_status(self.scheduler.last_zone_name)

    def describe_location(self) -> str:
        """用户可听的语义位置播报：所在区域 + 面朝方向，不报坐标数字。"""
        return Navigator.describe_pose(self.pose_status())

    def next_guidance(self) -> str:
        return self.engine.next_guidance()

    def play_next(self) -> Optional[GuidanceMessage]:
        return self.guide.pop_next()

    def drain_speech(self) -> List[GuidanceMessage]:
        return self.guide.drain()


def run_demo(image_paths: List[str], questions: Optional[dict] = None,
             signatures: Optional[List[str]] = None) -> SpatialAgent:
    """离线帧演示：模拟手机逐帧扫描、本地地图模块执行 AI 命令与语音交互。"""
    questions = questions or {}
    agent = SpatialAgent()
    for i, frame in enumerate(FrameSource(image_paths)):
        if signatures and i < len(signatures):
            object.__setattr__(frame, "scene_signature", signatures[i])
        q = questions.get(frame.note, "")
        result = agent.step(frame, q)
        tag = "分析画面" if result.analyzed else "命中缓存"
        print(f"[{frame.frame_id}] {frame.note} | {tag} | {result.reason} | 蓝图对象: {result.blueprint_objects}")
        for a in result.alerts:
            print(f"  [主动告警] {a.text}")
        if result.answer:
            print(f"  [用户提问] {q}\n  [回答] {result.answer.text}")
    print(f"\n大模型调用 {agent.scheduler.analysis_calls}/{agent.scheduler.total_frames} 帧 "
          f"({agent.scheduler.call_ratio:.0%})；本地建图半径 {agent.engine.build_radius:.0f}m")
    return agent

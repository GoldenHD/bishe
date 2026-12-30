"""核心模块单元测试：位姿换算 → 分级缓存刷新 → 自适应稳定性 → 语音问答与告警。"""

from __future__ import annotations

import math
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.dialogue import VoiceAgent, VoiceGuide  # noqa: E402
from bishe.localization import PoseTracker  # noqa: E402
from bishe.refresh import RefreshScheduler  # noqa: E402
from bishe.types import (  # noqa: E402
    DYNAMIC, SEMI_STATIC, STATIC, CameraFrame, GuidanceMessage, Pose3D, Vec3, classify_stability,
)
from bishe.vision import VisionAnalyzer  # noqa: E402


def make_agent(pose: Pose3D | None = None) -> SpatialAgent:
    return SpatialAgent(analyzer=VisionAnalyzer(), pose=pose)


def frame(note: str, num: int = 1) -> CameraFrame:
    return CameraFrame(
        frame_id=f"frame_{num:03d}",
        image_path=f"data/frames/{note}.jpg",
        note=note,
        scene_signature=note,
    )


class TestPoseAndCoordinates(unittest.TestCase):
    def test_observation_to_map_and_back(self):
        tracker = PoseTracker()
        pos = tracker.observation_to_map("front-right", "near", "ground")
        direction, level, dist = tracker.relative_to_pose(pos, tracker.pose)
        self.assertEqual(direction, "front-right")
        self.assertEqual(level, "near")
        self.assertAlmostEqual(dist, 0.8)

    def test_turning_changes_egocentric_direction(self):
        """转身 90° 后，同一地图对象的自我中心方位由右前方变到左后方/左侧。"""
        tracker = PoseTracker()
        pos = tracker.observation_to_map("front", "mid")
        # 用户原地左转 90°（yaw 减小）
        tracker.update(yaw_delta=-math.pi / 2, steps=0.0)
        direction, _, _ = tracker.relative_to_pose(pos)
        self.assertEqual(direction, "right")

    def test_moving_changes_distance_level(self):
        tracker = PoseTracker()
        pos = tracker.observation_to_map("front", "mid")
        tracker.update(yaw_delta=0.0, steps=12.0)
        _, level, dist = tracker.relative_to_pose(pos)
        self.assertEqual(level, "far")
        self.assertGreater(dist, 4.0)


class TestVisionAndMapping(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_frame_analysis_returns_zone_and_objects(self):
        res = self.agent.step(frame("corridor_seats"), "前面是什么？")
        self.assertEqual(res.vision.zone_name, "主走廊")
        self.assertEqual(len(res.vision.observations), 2)
        self.assertIsNotNone(res.answer)

    def test_stairs_trigger_active_alert(self):
        res = self.agent.step(frame("stairs_ahead"))
        self.assertEqual(len(res.alerts), 1)
        self.assertIn("楼梯", res.alerts[0].text)
        self.assertGreaterEqual(res.alerts[0].priority, 9)

    def test_glass_door_is_dangerous(self):
        res = self.agent.step(frame("elevator_hall"))
        self.assertTrue(any("玻璃门" in a.text for a in res.alerts))

    def test_alert_cooldown_suppresses_repeat(self):
        """同一危险目标在冷却帧内只播报一次，避免连续帧刷屏。"""
        guide = VoiceGuide(alert_cooldown=5)
        guide.tick(1)
        guide.emit(GuidanceMessage(10, "注意前方有楼梯", "safety_alert"), key="hazard:obj_1", returned=False)
        guide.tick(2)
        guide.emit(GuidanceMessage(10, "注意前方有楼梯", "safety_alert"), key="hazard:obj_1", returned=False)
        self.assertEqual(len(guide.drain()), 1)
        guide.tick(8)
        guide.emit(GuidanceMessage(10, "注意前方有楼梯", "safety_alert"), key="hazard:obj_1", returned=False)
        self.assertEqual(len(guide.drain()), 1)

    def test_incremental_mapping_creates_zones(self):
        self.agent.step(frame("corridor_seats", 1))
        self.agent.step(frame("elevator_hall", 2))
        self.agent.step(frame("restroom_sign", 3))
        self.assertEqual(len(self.agent.smap.zones), 3)

    def test_repeated_observation_merges_without_duplicates(self):
        for i in range(1, 4):
            self.agent.step(frame("stairs_ahead", i), force=True)
        stairs = [o for o in self.agent.smap.objects.values() if o.label == "楼梯"]
        self.assertEqual(len(stairs), 1)
        self.assertEqual(stairs[0].observations_count, 3)

    def test_stability_classification(self):
        self.assertEqual(classify_stability("楼梯"), STATIC)
        self.assertEqual(classify_stability("座椅"), SEMI_STATIC)
        self.assertEqual(classify_stability("行人"), DYNAMIC)
        # 稳定性由本地多帧统计决定，不采信模型单帧给出的 given 参数
        self.assertEqual(classify_stability("未知物", "static"), SEMI_STATIC)

    def test_dynamic_objects_not_in_blueprint(self):
        self.agent.step(frame("crowd_passing"))
        self.assertEqual(len(self.agent.smap.objects), 0)
        self.assertEqual(len(self.agent.smap.dynamic_objects), 2)

    def test_danger_flag_never_clears(self):
        self.agent.step(frame("stairs_ahead", 1))

        class SafeAnalyzer(VisionAnalyzer):
            def analyze(self, f, context=None):
                r = super().analyze(f, context=context)
                return replace(r, observations=[replace(o, danger=False, traversable=True)
                                                for o in r.observations])

        safe_agent = SpatialAgent(analyzer=SafeAnalyzer())
        safe_agent.engine.smap = self.agent.smap
        safe_agent.step(frame("stairs_ahead", 2), force=True)
        stairs = [o for o in safe_agent.smap.objects.values() if o.label == "楼梯"]
        self.assertEqual(len(stairs), 1)
        self.assertTrue(stairs[0].danger)

    def test_adaptive_upgrade_to_static(self):
        for i in range(1, 8):
            self.agent.step(frame("corridor_seats", i), force=True)
        seat = [o for o in self.agent.smap.objects.values() if o.label == "座椅"][0]
        self.assertEqual(seat.stability, STATIC)
        self.assertGreaterEqual(seat.consistent_count, 5)

    def test_adaptive_downgrade_on_shift(self):
        for i in range(1, 7):
            self.agent.step(frame("corridor_seats", i), force=True)
        seat = [o for o in self.agent.smap.objects.values() if o.label == "座椅"][0]
        self.assertEqual(seat.stability, STATIC)
        # 用户向前走 4 米后再看同一张座椅（地图坐标随之改变）→ 立即降级
        self.agent.move(yaw_delta=0.0, steps=6.0)
        self.agent.step(frame("corridor_seats", 7), force=True)
        self.assertEqual(seat.stability, SEMI_STATIC)
        self.assertEqual(seat.consistent_count, 0)


class TestCachedRefresh(unittest.TestCase):
    def test_unchanged_frame_hits_cache(self):
        agent = make_agent()
        agent.step(frame("corridor_seats", 1))
        calls = agent.scheduler.analysis_calls
        res = agent.step(frame("corridor_seats", 2))
        self.assertFalse(res.analyzed)
        self.assertEqual(agent.scheduler.analysis_calls, calls)
        self.assertEqual(res.blueprint_objects, 2)
        self.assertIn("命中缓存", res.reason)

    def test_scheduler_skips_when_not_due(self):
        s = RefreshScheduler()
        s.mark_analyzed(1, "sig_a", "主走廊")
        self.assertFalse(s.should_analyze(2, 0.0, "主走廊")[0])
        self.assertAlmostEqual(s.call_ratio, 0.0)

    def test_scheduler_triggers_on_new_zone(self):
        s = RefreshScheduler()
        s.mark_analyzed(1, "sig_a", "主走廊")
        should, reasons = s.should_analyze(2, 0.0, "电梯厅")
        self.assertTrue(should)
        self.assertIn("进入新语义区", reasons[0])

    def test_scheduler_call_ratio_reduces_api_load(self):
        s = RefreshScheduler()
        s.mark_analyzed(1, "sig_a", "主走廊")
        for i in range(2, 31):
            s.should_analyze(i, 0.0, "主走廊")
        self.assertLess(s.call_ratio, 0.1)


class TestVoiceInteraction(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_answer_front_question(self):
        res = self.agent.step(frame("corridor_seats"), "前面是什么？")
        self.assertIn("座椅", res.answer.text)

    def test_safety_question_reports_hazard(self):
        res = self.agent.step(frame("stairs_ahead"), "前面安全吗？")
        self.assertIn("楼梯", res.answer.text)

    def test_cross_frame_blueprint_query(self):
        self.agent.step(frame("corridor_seats", 1))
        self.agent.step(frame("elevator_hall", 2))
        self.agent.step(frame("restroom_sign", 3))
        from bishe.types import MapObject  # noqa: E402
        remembered = list(self.agent.smap.objects.values())
        view = self.agent.smap.current_frame_view(self.agent.pose, remembered)
        msg = self.agent.voice_agent.respond("附近有座椅吗？", [], view, "洗手间入口")
        self.assertIn("座椅", msg.text)
        self.assertIn("已建地图", msg.text)

    def test_answer_direction_after_turning(self):
        """先建图记录正前方电梯，再原地转身 90°，回答中方位应更新。"""
        agent = make_agent()
        agent.step(frame("elevator_hall", 1), force=True)
        elevator = [o for o in agent.smap.objects.values() if o.label == "电梯"][0]
        before = agent.smap.current_frame_view(agent.pose, [elevator])[0]
        self.assertEqual(before[1], "front")
        agent.move(yaw_delta=-math.pi / 2, steps=0.0)
        after = agent.smap.current_frame_view(agent.pose, [elevator])[0]
        self.assertEqual(after[1], "right")
        msg = agent.voice_agent.respond("电梯在哪？", [after], [], "电梯厅")
        self.assertIn("右侧", msg.text)

    def test_alias_query(self):
        self.agent.step(frame("restroom_sign"))
        view = self.agent.smap.current_frame_view(self.agent.pose, self.agent.current_objects)
        msg = self.agent.voice_agent.respond("厕所在哪？", view, [], "洗手间入口")
        self.assertIn("洗手间", msg.text)

    def test_unknown_target(self):
        msg = VoiceAgent().respond("前台在哪？", [], [], "主走廊")
        self.assertIn("没有找到", msg.text)

    def test_empty_question(self):
        msg = VoiceAgent().respond("", [], [], "主走廊")
        self.assertIn("没有听清", msg.text)


class TestPriorityAndLocalization(unittest.TestCase):
    def test_alert_preempts_normal_answer(self):
        guide = VoiceGuide()
        guide.emit(GuidanceMessage(4, "前方有座椅"))
        guide.emit(GuidanceMessage(10, "注意！前方有楼梯，请绕行", "safety_alert"))
        self.assertEqual(guide.pop_next().priority, 10)

    def test_multiple_alerts_sorted(self):
        guide = VoiceGuide()
        guide.emit(GuidanceMessage(9, "低优先级告警"))
        guide.emit(GuidanceMessage(10, "高优先级告警"))
        self.assertEqual([m.priority for m in guide.drain()], [10, 9])

    def test_pose_tracker_updates_position(self):
        tracker = PoseTracker()
        tracker.update(yaw_delta=0.0, steps=2.0)
        self.assertAlmostEqual(tracker.pose.position.y, 1.3)
        tracker.update(yaw_delta=math.pi / 2, steps=1.0)
        self.assertAlmostEqual(tracker.pose.position.x, 0.65, places=5)


if __name__ == "__main__":
    unittest.main()

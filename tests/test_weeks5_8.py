"""第 5–8 周新增能力单元测试：冷启动探索、污染鲁棒、区域防膨胀、离线评测。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.map_engine import MAX_CONTEXT_BYTES, MAX_CONTEXT_OBJECTS, MapEngine  # noqa: E402
from bishe.refresh import FrameChangeDetector, RefreshScheduler  # noqa: E402
from bishe.semantic_map import SemanticMap  # noqa: E402
from bishe.types import (  # noqa: E402
    SEMI_STATIC, STATIC, CameraFrame, MapObject, Pose3D, SemanticObservation, Vec3, VisionResult,
)
from evaluate import run_eval  # noqa: E402

def frame(note: str, num: int = 1) -> CameraFrame:
    return CameraFrame(frame_id=f"frame_{num:03d}", note=note, scene_signature=note)


class TestColdStartExploration(unittest.TestCase):
    def test_unknown_target_enters_exploration_not_failure(self):
        agent = SpatialAgent()
        res = agent.step(frame("corridor_seats", 1), "带我去洗手间")
        self.assertIsNotNone(res.answer)
        self.assertEqual(res.answer.kind, "exploration")
        self.assertIn("地图还在建立中", res.answer.text)
        self.assertIn("洗手间", res.answer.text)

    def test_exploration_handoff_to_map_navigation(self):
        agent = SpatialAgent()
        agent.step(frame("corridor_seats", 1), "带我去洗手间")
        handoff = False
        for i, note in enumerate(("stairs_ahead", "elevator_hall", "restroom_sign"), 2):
            agent.move(yaw_delta=0.2, steps=3.0)
            res = agent.step(frame(note, i))
            if res.answer and res.answer.kind == "navigation":
                handoff = True
                self.assertIn("前往洗手间", res.answer.text)
                break
        self.assertTrue(handoff, "目标入图后应自动从探索模式切换为地图导航")

    def test_new_question_exits_exploration(self):
        agent = SpatialAgent()
        agent.step(frame("corridor_seats", 1), "带我去洗手间")
        res = agent.step(frame("stairs_ahead", 2), "我在哪")
        self.assertEqual(res.answer.kind, "position")


class TestMappingRobustness(unittest.TestCase):
    def test_median_fusion_suppresses_outlier(self):
        """单次误识别造成的坐标跳变不应把已稳定的物体拖走。"""
        smap = SemanticMap()
        zone = smap._ensure_zone("corridor", "主走廊", Vec3(0, 0, 0))
        obs = SemanticObservation(label="分诊台", direction="front", distance_level="mid")
        base = Vec3(0, 2.5, 0)
        for i in range(5):
            smap.apply_observation(zone, obs, base, frame("f", i + 1), i)
        obj = next(iter(smap.objects.values()))
        self.assertAlmostEqual(obj.map_position.y, 2.5)
        self.assertEqual(obj.stability, STATIC)
        # 一次异常跳变：中位融合应保持位置稳定，不因单次噪声降级
        smap.apply_observation(zone, obs, Vec3(0, 2.8, 0), frame("f", 5), 5)
        self.assertLess(abs(obj.map_position.y - 2.5), 0.2)
        self.assertEqual(obj.stability, STATIC)

    def test_missing_object_downgrades_and_zone_does_not_inflate(self):
        smap = SemanticMap()
        obs = SemanticObservation(label="座椅", direction="front", distance_level="near")
        z1 = smap._ensure_zone("corridor", "走廊A", Vec3(0, 0, 0))
        smap.apply_observation(z1, obs, Vec3(0, 1, 0), frame("a"), 1)
        obj = next(iter(smap.objects.values()))
        for i in range(4):
            smap.observe(frame("b", i + 2),
                         VisionResult(frame_id="f", zone_name="走廊A", zone_type="corridor",
                                      observations=[]), i + 2,
                         Pose3D(Vec3(0, 1 + i, 0), 0.0))
        self.assertEqual(obj.stability, SEMI_STATIC)
        # 相距很远的同名泛称走廊不应被误并成同一个区域
        far = smap._ensure_zone("corridor", "走廊A", Vec3(0, 100, 0))
        self.assertNotEqual(far.id, z1.id)
        self.assertGreaterEqual(len(smap.zones), 2)


class TestFrameChangeDetector(unittest.TestCase):
    def test_identical_and_different_signatures(self):
        det = FrameChangeDetector()
        self.assertEqual(det.compare("corridor_a", "corridor_a"), 0.0)
        self.assertEqual(det.compare("corridor_a", "stairs_b"), 1.0)
        self.assertEqual(det.compare("", "stairs_b"), 1.0)


    def test_grayscale_image_diff(self):
        """真实图片路径走缩略图灰度差分：同图 0.0，亮度显著变化 > 0.15。"""
        det = FrameChangeDetector()
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.pgm"
            b = Path(tmp) / "b.pgm"
            a.write_bytes(b"P5\n16 16\n255\n" + bytes([100] * 256))
            b.write_bytes(b"P5\n16 16\n255\n" + bytes([200] * 256))
            self.assertEqual(det.compare(str(a), str(a)), 0.0)
            self.assertGreater(det.compare(str(a), str(b)), 0.15)

    def test_filler_words_are_stripped_from_target(self):
        agent = SpatialAgent()
        agent.step(frame("corridor_seats", 1), "带我去附近的电梯")
        self.assertEqual(agent._last_exploration, "电梯")

    def test_from_dict_preserves_position_samples(self):
        smap = SemanticMap()
        zone = smap._ensure_zone("corridor", "主走廊", Vec3(0, 0, 0))
        obs = SemanticObservation(label="座椅", direction="front", distance_level="mid")
        smap.apply_observation(zone, obs, Vec3(0, 2.5, 0), frame("a"), 1)
        restored = SemanticMap.from_dict(smap.to_dict())
        self.assertEqual(restored.objects["obj_1"].position_samples,
                         smap.objects["obj_1"].position_samples)


class TestOfflineEvaluation(unittest.TestCase):
    def test_eval_report_contains_core_metrics(self):
        report = run_eval()
        for key in ("semantic_precision", "semantic_recall", "cache_hit_rate",
                    "stationary_cache_hit_rate", "navigation_success_rate",
                    "cold_start_to_navigation"):
            self.assertIn(key, report)
        self.assertEqual(report["semantic_precision"], 1.0)
        self.assertEqual(report["semantic_recall"], 1.0)
        self.assertEqual(report["hazard_recall"], 1.0)
        self.assertGreaterEqual(report["hazard_alert_count"], 1)
        self.assertTrue(report["cold_start_to_navigation"])
        self.assertLessEqual(report["max_context_objects"], MAX_CONTEXT_OBJECTS)
        self.assertLessEqual(report["max_context_bytes"], MAX_CONTEXT_BYTES)


class TestReliableAILoop(unittest.TestCase):
    """预算制上下文 / 告警缓存分离 / 分块检测 / API 失败不污染 / 稳定性口径统一。"""

    def test_context_uses_byte_budget_aggregation_and_direction_quota(self):
        engine = MapEngine()
        zone = engine.smap._ensure_zone("corridor", "主走廊", Vec3(0, 0, 0))
        # 25 个同方向近处座椅 + 一个远处危险楼梯 + 一个导航目标
        for i in range(25):
            engine.smap.objects[f"seat_{i}"] = MapObject(
                id=f"seat_{i}", label="座椅", zone_id=zone.id,
                map_position=Vec3(-0.2 + 0.02 * i, 0.8, 0.0), stability=STATIC,
            )
        engine.smap.objects["stairs"] = MapObject(
            id="stairs", label="楼梯", zone_id=zone.id,
            map_position=Vec3(0.0, 4.5, 0.0), stability=STATIC, danger=True,
        )
        engine.smap.objects["restroom"] = MapObject(
            id="restroom", label="洗手间标识", zone_id=zone.id,
            map_position=Vec3(2.5, 3.0, 0.0), stability=STATIC,
        )
        ctx = engine.compact_context("主走廊")
        nearby = ctx["nearby"]
        self.assertLessEqual(len(json.dumps(nearby, ensure_ascii=False).encode("utf-8")),
                             MAX_CONTEXT_BYTES)
        labels = [item["label"] for item in nearby]
        self.assertIn("楼梯", labels)              # 危险不被挤出预算
        self.assertIn("洗手间标识", labels)        # 导航关键目标保留
        self.assertIn("座椅", labels)
        seat_item = next(item for item in nearby if item["label"] == "座椅")
        self.assertEqual(seat_item["count"], 25)   # 同标签同方位聚合，不占 25 条名额
        self.assertIn("age", seat_item)

    def test_context_includes_adjacent_zone_nearby(self):
        engine = MapEngine()
        z1 = engine.smap._ensure_zone("corridor", "主走廊", Vec3(0, 0, 0))
        z2 = engine.smap._ensure_zone("elevator_hall", "电梯厅", Vec3(0, 4, 0))
        engine.smap.objects["elev"] = MapObject(
            id="elev", label="电梯", zone_id=z2.id,
            map_position=Vec3(0, 4.0, 0), stability=STATIC,
        )
        ctx = engine.compact_context("主走廊")
        self.assertIn("电梯", [item["label"] for item in ctx["nearby"]])

    def test_alert_never_comes_from_cached_blueprint(self):
        """缓存命中帧不能拿记忆里的旧危险发新告警。"""
        agent = SpatialAgent()
        agent.step(frame("stairs_ahead", 1))        # 本帧有楼梯 → 告警
        self.assertEqual(len(agent.last_alerts), 1)
        agent.guide.drain()
        for i in range(2, 8):
            res = agent.step(frame("stairs_ahead", i))  # 完全相同画面 → 命中缓存
            if not res.analyzed:
                self.assertEqual(res.alerts, [], "缓存帧不得基于旧蓝图重复发起危险告警")
                self.assertEqual(agent.current_objects, [])

    def test_local_cell_change_triggers_safety_review(self):
        """全图变化很小但局部网格突变（如角落出现障碍）时，应触发安全复核。"""
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.pgm"
            b = Path(tmp) / "b.pgm"
            a.write_bytes(b"P5\n18 18\n255\n" + bytes([100] * 324))
            data = bytearray([100] * 324)
            for y in range(12, 18):
                for x in range(12, 18):
                    data[y * 18 + x] = 240
            b.write_bytes(b"P5\n18 18\n255\n" + bytes(data))
            det = FrameChangeDetector()
            detail = det.compare_detailed(str(a), str(b))
            self.assertLess(detail["global"], 0.15)
            self.assertTrue(detail["local_change"])
            self.assertGreaterEqual(detail["lower_max_cell"], 0.10)
            self.assertTrue(detail["scene_cut"] is False)
            s = RefreshScheduler()
            s.mark_analyzed(1, str(a), "主走廊")
            should, reasons = s.should_analyze(2, detail["global"], "主走廊", detail=detail)
            self.assertTrue(should)
            self.assertIn("局部画面突变", "；".join(reasons))

    def test_api_failure_does_not_write_fake_scene(self):
        """真实视觉模式 API 失败：不写地图、不发假告警、不回退离线场景。"""
        from bishe.vision import VisionAnalyzer  # noqa: E402
        analyzer = VisionAnalyzer(api_key="invalid-key", base_url="http://127.0.0.1:1/v1",
                                  offline=False)
        agent = SpatialAgent(analyzer=analyzer)
        res = agent.step(CameraFrame("f_001", image_path="data/frames/stairs_ahead.jpg",
                                     note="stairs_ahead", scene_signature="stairs_ahead"))
        self.assertFalse(res.analyzed)
        self.assertEqual(res.alerts, [])
        self.assertEqual(res.blueprint_objects, 0)
        self.assertTrue(bool(analyzer.last_error))
        # 严格模式直接抛异常
        strict = VisionAnalyzer(api_key="invalid-key", base_url="http://127.0.0.1:1/v1",
                                offline=False, strict=True)
        with self.assertRaises(Exception):
            strict.analyze(CameraFrame("f_002", image_path="data/frames/stairs_ahead.jpg"))

    def test_stability_from_local_history_not_single_frame(self):
        """VLM 单帧给出的 stability 不采信，稳定性由本地连续观测决定。"""
        from dataclasses import replace  # noqa: E402
        from bishe.vision import VisionAnalyzer  # noqa: E402
        base = VisionAnalyzer().analyze(frame("corridor_seats"))

        class NoisyAnalyzer(VisionAnalyzer):
            def analyze(self, f, context=None):
                r = super().analyze(f, context=context)
                return replace(r, observations=[
                    replace(o, stability="dynamic" if i == 3 else "static")
                    for i, o in enumerate(r.observations)
                ])

        agent = SpatialAgent(analyzer=NoisyAnalyzer())
        for i in range(1, 8):
            agent.step(frame("corridor_seats", i), force=True)
        seat = [o for o in agent.smap.objects.values() if o.label == "座椅"][0]
        self.assertEqual(seat.stability, STATIC)
        self.assertGreaterEqual(seat.consistent_count, 5)


if __name__ == "__main__":
    unittest.main()

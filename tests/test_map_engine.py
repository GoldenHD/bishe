"""MapEngine（本地地图处理模块）单元测试：命令执行、精简上下文、渐进建图半径。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.map_engine import (  # noqa: E402
    INITIAL_BUILD_RADIUS, MAX_BUILD_RADIUS, MAX_CONTEXT_BYTES, MAX_CONTEXT_OBJECTS, MapEngine,
)
from bishe.types import STATIC, CameraFrame, MapObject, SemanticZone, Vec3, VisionResult  # noqa: E402
from bishe.vision import VisionAnalyzer  # noqa: E402


def make_frame(note: str, num: int = 1) -> CameraFrame:
    return CameraFrame(frame_id=f"frame_{num:03d}", note=note, scene_signature=note)


class TestMapEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = MapEngine()

    def test_compact_context_is_bounded(self):
        engine = MapEngine()
        frame = make_frame("corridor_seats")
        vision = VisionAnalyzer().analyze(frame)
        for _ in range(6):
            engine.apply_vision(frame, vision)
        ctx = engine.compact_context("主走廊")
        self.assertEqual(ctx["build_radius_m"], INITIAL_BUILD_RADIUS)
        self.assertLessEqual(len(ctx["nearby"]), MAX_CONTEXT_OBJECTS)
        self.assertLessEqual(len(json.dumps(ctx["nearby"], ensure_ascii=False).encode("utf-8")),
                             MAX_CONTEXT_BYTES)
        self.assertTrue(all({"label", "direction", "level", "stability", "danger", "age"} <= set(item)
                            for item in ctx["nearby"]))
        self.assertTrue(all("map_position" not in item for item in ctx["nearby"]))

    # 摘要截断不影响本帧识别与本地地图：只需验证危险目标在窗口内优先保留
    def test_compact_context_prioritizes_danger_under_crowding(self):
        engine = MapEngine()
        frame = make_frame("corridor_seats")
        for i in range(7):
            obj = MapObject(
                id=f"plain_{i}", label=f"座椅{i}", zone_id="zone_1",
                map_position=Vec3(0.3 + i * 0.05, 0.8, 0.0),
                stability=STATIC, danger=False,
            )
            engine.smap.objects[obj.id] = obj
        for i in range(7):
            obj = MapObject(
                id=f"plain_{i}", label=f"座椅{i}", zone_id="zone_1",
                map_position=Vec3(0.3 + i * 0.05, 0.8, 0.0),
                stability=STATIC, danger=False,
            )
            engine.smap.objects[obj.id] = obj
        hazard = MapObject(
            id="hazard_1", label="楼梯", zone_id="zone_1",
            map_position=Vec3(0.0, 2.8, 0.0),  # 半径内，但比 7 条近处普通摘要更远
            stability=STATIC, danger=True,
        )
        engine.smap.objects[hazard.id] = hazard
        engine.smap.zones["zone_1"] = SemanticZone("zone_1", "主走廊", "corridor", Vec3(0.0, 0.0, 0.0))
        ctx = engine.compact_context("主走廊")
        self.assertLessEqual(len(ctx["nearby"]), MAX_CONTEXT_OBJECTS)
        self.assertIn("楼梯", [item["label"] for item in ctx["nearby"]])

    def test_commands_from_vision_are_short_text(self):
        vision = VisionAnalyzer().analyze(make_frame("crowd_passing"))
        cmds = self.engine.commands_from_vision(vision)
        self.assertEqual(len(cmds), 2)
        self.assertEqual(cmds[0]["op"], "REPORT_DYNAMIC")
        for cmd in cmds:
            self.assertIsInstance(cmd, dict)
            self.assertTrue(all(isinstance(v, (str, bool, float, int)) for v in cmd.values()))

    def test_radius_expands_gradually(self):
        agent = SpatialAgent()
        agent.step(make_frame("corridor_seats", 1))
        r1 = agent.engine.build_radius
        self.assertEqual(r1, INITIAL_BUILD_RADIUS + 1)
        agent.step(make_frame("elevator_hall", 2))
        self.assertEqual(agent.engine.build_radius, r1 + 2)   # 换区扩 2m
        for _ in range(20):
            agent.engine.expand_radius()
        self.assertEqual(agent.engine.build_radius, MAX_BUILD_RADIUS)

    def test_ai_receives_compact_context(self):
        class SpyAnalyzer(VisionAnalyzer):
            def __init__(self):
                super().__init__()
                self.contexts = []

            def analyze(self, frame, context=None):
                self.contexts.append(context)
                return super().analyze(frame, context)

        spy = SpyAnalyzer()
        agent = SpatialAgent(analyzer=spy)
        for i in range(1, 5):
            agent.step(make_frame("corridor_seats", i), force=True)
        self.assertTrue(all(len(c["nearby"]) <= MAX_CONTEXT_OBJECTS for c in spy.contexts))
        self.assertTrue(all(len(json.dumps(c["nearby"], ensure_ascii=False).encode("utf-8"))
                            <= MAX_CONTEXT_BYTES for c in spy.contexts))
        self.assertTrue(all(c["build_radius_m"] <= MAX_BUILD_RADIUS for c in spy.contexts))


if __name__ == "__main__":
    unittest.main()

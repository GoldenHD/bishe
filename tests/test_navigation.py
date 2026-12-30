"""导航链路单元测试：实时位姿显示、路径构建、转向指令与闭环引导。"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.navigation import Navigator  # noqa: E402
from bishe.semantic_map import SemanticMap  # noqa: E402
from bishe.types import CameraFrame, Pose3D, Vec3  # noqa: E402


def frame(note: str, num: int = 1) -> CameraFrame:
    return CameraFrame(frame_id=f"frame_{num:03d}", note=note, scene_signature=note)


def build_explored_agent() -> SpatialAgent:
    """走完 4 个语义区并学习区之间连通关系。"""
    agent = SpatialAgent()
    for i, note in enumerate(("corridor_seats", "stairs_ahead", "elevator_hall", "restroom_sign"), 1):
        agent.step(frame(note, i), force=True)
        agent.move(yaw_delta=0.2, steps=2.0)
    return agent


class TestNavigation(unittest.TestCase):
    def test_pose_status_reports_coordinates_heading_and_nearby(self):
        agent = build_explored_agent()
        status = agent.pose_status()
        self.assertIn("x", status)
        self.assertIn("y", status)
        self.assertIn("yaw_deg", status)
        self.assertIn("heading", status)
        self.assertTrue(status["zone"])
        self.assertLessEqual(len(status["nearby"]), 8)
        text = Navigator.describe_pose(status)
        self.assertIn("您现在位于", text)
        self.assertIn("面朝", text)
        self.assertNotIn("坐标", text)

    def test_heading_changes_when_user_turns(self):
        agent = SpatialAgent()
        agent.step(frame("corridor_seats", 1))
        before = agent.pose_status()["heading"]
        agent.move(yaw_delta=math.pi / 2)
        after = agent.pose_status()["heading"]
        self.assertNotEqual(before, after)
        self.assertAlmostEqual(agent.pose_status()["yaw_deg"], 90.0, places=1)

    def test_plan_to_target_with_turn_instructions(self):
        agent = build_explored_agent()
        plan = agent.engine.plan_to("电梯")
        self.assertTrue(plan.success)
        self.assertEqual(plan.target_object.label, "电梯")
        self.assertGreaterEqual(len(plan.zone_path), 2)
        self.assertGreaterEqual(len(plan.waypoints), 2)
        self.assertTrue(any("步" in s for s in plan.instructions))

    def test_navigation_query_through_voice(self):
        agent = build_explored_agent()
        res = agent.step(frame("corridor_seats", 9), "带我去洗手间")
        self.assertIsNotNone(res.answer)
        self.assertEqual(res.answer.kind, "navigation")
        self.assertIn("前往洗手间", res.answer.text)
        self.assertIsNotNone(agent.nav_plan)
        guidance = agent.next_guidance()
        self.assertIn("步", guidance)

    def test_position_query_is_spoken_semantically(self):
        agent = build_explored_agent()
        res = agent.step(frame("corridor_seats", 9), "我在哪，朝向哪里？")
        self.assertEqual(res.answer.kind, "position")
        self.assertIn("您现在位于", res.answer.text)
        self.assertIn("面朝", res.answer.text)
        self.assertNotIn("坐标", res.answer.text)

    def test_unknown_target_plan_fails_gracefully(self):
        agent = build_explored_agent()
        plan = agent.engine.plan_to("不存在的目标")
        self.assertFalse(plan.success)
        self.assertIn("没有找到", plan.message)

    def test_turn_instruction_reflects_pose(self):
        a, b = Vec3(0, 0, 0), Vec3(0, 5, 0)   # 路径指向地图 +y
        fwd = Pose3D(Vec3(0, 0, 0), 0.0)
        self.assertIn("直行", Navigator.turn_instruction(a, b, fwd))
        turned = Pose3D(Vec3(0, 0, 0), -math.pi / 2)   # 用户朝地图 -x（左）
        self.assertIn("右转", Navigator.turn_instruction(a, b, turned))

    def test_duplicate_zone_links_are_not_created(self):
        agent = build_explored_agent()
        agent.step(frame("elevator_hall", 9), force=True)
        pairs = [frozenset((ln.a, ln.b)) for ln in agent.smap.zone_links]
        self.assertEqual(len(pairs), len(set(pairs)))

    def test_map_serialization_roundtrip(self):
        agent = build_explored_agent()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blueprint.json"
            agent.engine.save_json(path)
            data = json.loads(path.read_text(encoding="utf-8"))
            restored = SemanticMap.from_dict(data)
        self.assertEqual(len(restored.zones), len(agent.smap.zones))
        self.assertEqual(len(restored.objects), len(agent.smap.objects))
        self.assertEqual(len(restored.zone_links), len(agent.smap.zone_links))
        # 恢复后的地图仍可用于导航
        plan = Navigator().plan_to(restored, Pose3D(Vec3(0, 0, 0), 0.0), "电梯")
        self.assertTrue(plan.success)


if __name__ == "__main__":
    unittest.main()

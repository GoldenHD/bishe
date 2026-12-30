r"""导航演示：探索建图 → 纯语音位置/朝向问答 → 语音目标导航 → 行走中闭环语音引导。

运行：py -3.14 examples\navigation_demo.py
用户端只有语义与语音；坐标与地图均为内部状态，仅用于开发者日志。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.navigation import Navigator  # noqa: E402
from bishe.types import CameraFrame  # noqa: E402


def frame(note: str, num: int) -> CameraFrame:
    return CameraFrame(frame_id=f"frame_{num:03d}", note=note, scene_signature=note)


def main() -> None:
    agent = SpatialAgent()
    print("=== 阶段 1：边走边建图（内部位置状态，用户不看图） ===")
    explore = [
        ("corridor_seats", 0.0, 0.0),
        ("stairs_ahead", 0.0, 3.0),
        ("elevator_hall", 0.3, 3.0),
        ("restroom_sign", 0.3, 4.0),
    ]
    for i, (note, yaw_delta, steps) in enumerate(explore, 1):
        agent.move(yaw_delta, steps)
        agent.step(frame(note, i))
        status = agent.pose_status()
        print(f"[{i}] 内部日志 x={status['x']:.2f}, y={status['y']:.2f}, 朝向={status['yaw_deg']:.0f}°"
              f" | 语音可答：{Navigator.describe_pose(status)}")

    print("\n=== 阶段 2：语音询问位置与朝向 ===")
    res = agent.step(frame("corridor_seats", 5), "我在哪，朝向哪里？")
    print(f"  [用户] 我在哪，朝向哪里？\n  [回答] {res.answer.text}")

    print("\n=== 阶段 3：语音目标导航 ===")
    agent.move(yaw_delta=-math.pi / 2, steps=2.0)
    res = agent.step(frame("corridor_seats", 6), "带我去洗手间")
    print("  [用户] 带我去洗手间")
    print("  [路径区域]", " → ".join(agent.smap.zones[z].name for z in agent.nav_plan.zone_path))
    print("  [语音指令]", res.answer.text)

    print("\n=== 阶段 4：行走中的闭环语音引导 ===")
    for k in range(1, 4):
        agent.move(yaw_delta=0.0, steps=1.0)
        print(f"  走 {k} 步 → {agent.next_guidance()}")

    print(f"\n大模型调用 {agent.scheduler.analysis_calls}/{agent.scheduler.total_frames} 帧；"
          f"连通区边 {len(agent.smap.zone_links)} 条")


if __name__ == "__main__":
    main()

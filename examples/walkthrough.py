r"""逐步演示：模拟用户行走时手机逐帧扫描、分级刷新蓝图与语音交互。

运行：py -3.14 examples\walkthrough.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.localization import PoseTracker  # noqa: E402
from bishe.types import CameraFrame  # noqa: E402

STEPS = [
    ("corridor_seats", "前面是什么？", 0.0, 0.0),
    ("stairs_ahead", "前面安全吗？", 0.0, 3.0),
    ("elevator_hall", "电梯在哪？", 0.4, 3.0),
    ("restroom_sign", "附近有洗手间吗？", 0.4, 6.0),
    ("crowd_passing", "前面安全吗？", 0.4, 2.0),
]


def main() -> None:
    agent = SpatialAgent()
    tracker = PoseTracker()
    for i, (note, question, yaw_delta, steps) in enumerate(STEPS, 1):
        pose = tracker.update(yaw_delta, steps)
        frame = CameraFrame(
            frame_id=f"frame_{i:03d}",
            image_path=f"data/frames/{note}.jpg",
            note=note,
            scene_signature=note,
        )
        res = agent.step(frame, question)
        print(f"\n第 {i} 步 | 位姿 ({pose.position.x:.2f}, {pose.position.y:.2f}) | 区域: {agent.scheduler.last_zone_name}")
        print(f"  [调度] {'分析画面' if res.analyzed else '命中缓存'}：{res.reason}")
        for a in res.alerts:
            print(f"  [主动告警] {a.text}")
        if res.answer:
            print(f"  [语音提问] {question}\n  [回答] {res.answer.text}")
        print("  [待播报队列]", " → ".join(m.text for m in agent.drain_speech()))
    print(f"\n累计建立 {len(agent.smap.zones)} 个语义区、{len(agent.smap.objects)} 个蓝图对象；"
          f"大模型调用 {agent.scheduler.analysis_calls}/{agent.scheduler.total_frames} 帧")


if __name__ == "__main__":
    main()

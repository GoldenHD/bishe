r"""离线真实室内帧演示：模拟手机逐帧扫描、分级刷新语义蓝图缓存与语音问答。

运行：py -3.14 examples\demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import run_demo  # noqa: E402

# 真实图片路径（配置 VISION_API_KEY 后调用多模态模型分析真实图片；否则用离线标注演示）
FRAMES = [
    "data/frames/corridor_seats.jpg",
    "data/frames/corridor_seats.jpg",   # 画面几乎未变 → 命中缓存
    "data/frames/corridor_seats.jpg",
    "data/frames/corridor_seats.jpg",
    "data/frames/corridor_seats.jpg",
    "data/frames/corridor_seats.jpg",
    "data/frames/corridor_seats.jpg",
    "data/frames/stairs_ahead.jpg",     # 显著变化 → 立即复核并告警
    "data/frames/elevator_hall.jpg",
    "data/frames/restroom_sign.jpg",
    "data/frames/crowd_passing.jpg",    # 动态行人与临时障碍
    "data/frames/elevator_hall.jpg",
]

QUESTIONS = {
    "corridor_seats": "前面是什么？",
    "stairs_ahead": "前面安全吗？",
    "elevator_hall": "电梯在哪？",
    "restroom_sign": "附近有洗手间吗？",
    "crowd_passing": "前面安全吗？",
}

# 场景签名：相同签名代表画面几乎未变（廉价变化检测结果为 0.0），直接命中蓝图缓存
SIGNATURES = [
    "corridor_seats", "corridor_seats", "corridor_seats",
    "corridor_seats", "corridor_seats", "corridor_seats", "corridor_seats",
    "stairs_ahead", "elevator_hall", "restroom_sign",
    "crowd_passing", "elevator_hall",
]


if __name__ == "__main__":
    agent = run_demo(FRAMES, QUESTIONS, SIGNATURES)
    print("\n=== 自主构建的语义蓝图缓存（静态 + 半静态）===")
    print("语义区:", [z.name for z in agent.smap.zones.values()])
    for obj in agent.smap.objects.values():
        danger = "【危险】" if obj.danger else ""
        direction, level, _ = agent.pose_tracker.relative_to_pose(obj.map_position)
        print(f"  {obj.id}: {danger}{obj.label} | {obj.stability} | {direction}/{level} | 观测{obj.observations_count}次")
    print("\n=== 跨帧蓝图查询（按当前位姿换算方位，无需再次调模型）===")
    remembered_view = agent.smap.current_frame_view(agent.pose, list(agent.smap.objects.values()))
    for q in ("楼梯在哪？", "附近有座椅吗？"):
        msg = agent.voice_agent.respond(q, [], remembered_view, "主走廊")
        print(f"  [用户] {q}\n  [回答] {msg.text}")

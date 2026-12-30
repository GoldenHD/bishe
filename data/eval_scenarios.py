"""离线算法评测集：第 7–8 周算法预研验证用的可复现基准场景。

每条样本给出：帧标识、场景签名、目标真值标签、用户位姿变化以及该帧应出现的观测。
评测脚本据此统计：语义识别精确率/召回率、缓存命中率、导航路径正确率、
冷启动探索转导航成功率、危险告警召回率。
"""

from __future__ import annotations

from typing import Dict, List

# 场景 A：医院门诊楼，沿主走廊 → 分诊台 → 电梯厅 → 洗手间
DANGEROUS_LABELS = {"楼梯", "台阶", "玻璃门", "玻璃墙", "障碍物", "路障"}

HOSPITAL_WALK: List[Dict] = [
    {
        "frame": "frame_001", "signature": "main_corridor_a", "zone": "主走廊",
        "yaw_delta": 0.0, "steps": 0.0,
        "observations": [
            {"label": "座椅", "direction": "front-left", "distance_level": "mid", "height_level": "ground"},
            {"label": "玻璃门", "direction": "front-right", "distance_level": "near", "height_level": "eye"},
            {"label": "导诊牌", "direction": "front", "distance_level": "far", "height_level": "eye"},
        ],
        "hazards": ["玻璃门"],
    },
    {
        "frame": "frame_002", "signature": "triage_desk", "zone": "分诊台",
        "yaw_delta": 0.3, "steps": 3.0,
        "observations": [
            {"label": "分诊台", "direction": "front", "distance_level": "near", "height_level": "ground"},
            {"label": "座椅", "direction": "front-left", "distance_level": "mid", "height_level": "ground"},
            {"label": "楼梯", "direction": "front-right", "distance_level": "near", "height_level": "ground"},
        ],
        "hazards": ["楼梯"],
    },
    {
        "frame": "frame_003", "signature": "elevator_hall", "zone": "电梯厅",
        "yaw_delta": -0.3, "steps": 4.0,
        "observations": [
            {"label": "电梯", "direction": "front", "distance_level": "mid", "height_level": "eye"},
            {"label": "玻璃门", "direction": "left", "distance_level": "near", "height_level": "eye"},
            {"label": "洗手间标识", "direction": "front-right", "distance_level": "mid", "height_level": "eye"},
        ],
        "hazards": ["玻璃门"],
    },
    {
        "frame": "frame_004", "signature": "restroom_entry", "zone": "洗手间门口",
        "yaw_delta": 0.4, "steps": 3.0,
        "observations": [
            {"label": "洗手间", "direction": "front", "distance_level": "near", "height_level": "eye"},
            {"label": "障碍物", "direction": "front-left", "distance_level": "near", "height_level": "ground"},
        ],
        "hazards": ["障碍物"],
    },
]

# 场景 B：冷启动——开场就要去洗手间，地图为空
COLD_START_TARGET = "洗手间"

# 期望导航目标与关键路径约束
NAVIGATION_CASES: List[Dict] = [
    {"target": "洗手间", "expect_zone": "洗手间门口", "expect_hazard": True},
    {"target": "电梯", "expect_zone": "电梯厅", "expect_hazard": False},
]


def load_scenario(name: str = "hospital_walk") -> List[Dict]:
    if name == "hospital_walk":
        return [dict(s, observations=[dict(o) for o in s["observations"]]) for s in HOSPITAL_WALK]
    raise ValueError(f"未知评测场景：{name}")

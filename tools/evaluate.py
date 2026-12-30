"""第 7–8 周离线评测脚本：在可复现基准场景上跑完整智能体流程并输出指标。

用法：
    py -3.14 tools/evaluate.py
    py -3.14 tools/evaluate.py --json results/eval.json

输出指标（对应开题报告第 7–8 周"算法预研与验证"）：
  - 语义识别精确率 / 召回率（与标注真值逐帧比对）
  - 缓存命中率 / 大模型调用率（手机端负荷核心指标）
    - 危险告警召回率（视障安全核心指标）
  - 导航成功率（目标可达 + 未编造路径）
  - 冷启动探索→导航自动切换成功率
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "data"))

from bishe.agent import SpatialAgent
from bishe.types import CameraFrame, SemanticObservation, VisionResult
from eval_scenarios import COLD_START_TARGET, NAVIGATION_CASES, DANGEROUS_LABELS, load_scenario


class BenchmarkAnalyzer:
    """真值模拟器：按评测集逐帧产出观测，并记录模型实际收到的紧凑上下文。"""

    def __init__(self, frames: List[Dict]) -> None:
        self.frames = frames
        self.contexts: List[Dict] = []
        self.ground_truth: List[set[str]] = []

    def analyze(self, frame: CameraFrame, context=None) -> VisionResult:
        self.contexts.append(context or {})
        spec = self.frames[(int(frame.frame_id.split("_")[-1]) - 1) % len(self.frames)]
        obs = [SemanticObservation(
            **{**dict(o), "danger": o["label"] in DANGEROUS_LABELS}
        ) for o in spec["observations"]]
        self.ground_truth.append({o.label for o in obs})
        return VisionResult(
            zone_name=spec["zone"],
            zone_type="corridor" if "走廊" in spec["zone"] else "room",
            observations=obs,
            frame_id=frame.frame_id,
        )


def _precision_recall(pred: set[str], truth: set[str]) -> tuple[float, float]:
    if not pred and not truth:
        return 1.0, 1.0
    hits = len(pred & truth)
    p = hits / len(pred) if pred else 0.0
    r = hits / len(truth) if truth else 0.0
    return p, r


def run_eval() -> Dict:
    frames_spec = load_scenario("hospital_walk")
    analyzer = BenchmarkAnalyzer(frames_spec)
    agent = SpatialAgent(analyzer=analyzer)

    tp = fp = fn = 0
    hazard_truth = hazard_hits = 0
    alerts: List[str] = []
    frames: List[CameraFrame] = []

    for spec in frames_spec:
        frame = CameraFrame(spec["frame"], note=spec["signature"], scene_signature=spec["signature"])
        frames.append(frame)
        agent.move(yaw_delta=spec["yaw_delta"], steps=spec["steps"])
        result = agent.step(frame)
        pred = {o.label for o in (result.vision.observations if result.vision else [])}
        truth = {o["label"] for o in spec["observations"]}
        tp += len(pred & truth)
        fp += len(pred - truth)
        fn += len(truth - pred)
        hazard_truth += len(spec["hazards"])
        hazard_hits += sum(any(h in m.text for h in spec["hazards"]) for m in result.alerts)
        alerts.extend(m.text for m in result.alerts)

    # 导航成功率：基于已建蓝图逐目标规划
    nav_success = 0
    for case in NAVIGATION_CASES:
        plan = agent.engine.plan_to(case["target"], agent.current_zone_id)
        if plan.success:
            nav_success += 1

    # 冷启动测试：空地图 → 探索 → 目标入图后自动切换导航
    cold = SpatialAgent(analyzer=BenchmarkAnalyzer(frames_spec))
    cold_first = cold.step(CameraFrame("frame_001", note="main_corridor_a",
                                      scene_signature="main_corridor_a"),
                           f"带我去{COLD_START_TARGET}")
    cold_handoff = False
    for spec in frames_spec[1:]:
        cold.move(yaw_delta=spec["yaw_delta"], steps=spec["steps"])
        r = cold.step(CameraFrame(spec["frame"], note=spec["signature"],
                                  scene_signature=spec["signature"]))
        if r.answer and r.answer.kind == "navigation":
            cold_handoff = True
            break

    # 缓存指标：行走场景逐帧换景所以调用率高；另测静止连拍缓存命中率
    cache_hit_rate = 1.0 - agent.scheduler.call_ratio
    max_context = max((len(c.get("nearby", [])) for c in analyzer.contexts), default=0)
    max_context_bytes = max(
        (len(json.dumps(c.get("nearby", []), ensure_ascii=False,
                        separators=(",", ":")).encode("utf-8")) for c in analyzer.contexts),
        default=0,
    )
    still = SpatialAgent(analyzer=BenchmarkAnalyzer(frames_spec))
    still_frame = CameraFrame("frame_001", note="main_corridor_a", scene_signature="main_corridor_a")
    for _ in range(10):
        still.step(still_frame)
    stationary_cache_hit_rate = 1.0 - still.scheduler.call_ratio

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    hazard_recall = min(1.0, hazard_hits / hazard_truth) if hazard_truth else 0.0

    return {        "scenario": "hospital_walk",
        "frames": len(frames_spec),
        "semantic_precision": round(precision, 4),
        "semantic_recall": round(recall, 4),
        "cache_hit_rate": round(cache_hit_rate, 4),
        "stationary_cache_hit_rate": round(stationary_cache_hit_rate, 4),
        "vlm_call_ratio": round(agent.scheduler.call_ratio, 4),
        "max_context_objects": max_context,
        "max_context_bytes": max_context_bytes,
        "hazard_alert_count": len(alerts),
        "hazard_recall": round(hazard_recall, 4),
        "navigation_success_rate": round(nav_success / len(NAVIGATION_CASES), 4),
        "cold_start_exploration": cold_first.answer.kind if cold_first.answer else "none",
        "cold_start_to_navigation": cold_handoff,
        "zones_discovered": len(agent.smap.zones),
        "objects_discovered": len(agent.smap.objects),
        "zone_links": len(agent.smap.zone_links),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="离线算法评测")
    parser.add_argument("--json", type=str, default="", help="保存结果到 JSON 文件")
    args = parser.parse_args()
    report = run_eval()
    print("=== 离线算法评测报告（第 7–8 周）===")
    for k, v in report.items():
        print(f"  {k:28s}: {v}")
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {out}")


if __name__ == "__main__":
    main()

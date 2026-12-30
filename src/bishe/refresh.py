"""廉价画面变化检测：离线场景签名 / 缩略图灰度差分 / 感知哈希。

手机端无需逐帧调用大模型：每帧只做毫秒级本地变化检测，只有显著变化
或到达分级复核周期时才触发昂贵的视觉语义分析。
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .types import CameraFrame, REFRESH_INTERVAL_FRAMES, SEMI_STATIC, STATIC


class FrameChangeDetector:
    """分块变化检测器：
    - 真实图片路径：缩略图灰度采样 + 8x8 感知哈希（dHash），并按 3x3 网格检测局部突变；
    - 离线场景签名：不同签名视为显著变化（用于无真实图片的仿真与单元测试）。
    """

    def __init__(self, thumb_size: int = 18, threshold: float = 0.15,
                 grid: int = 3, cell_threshold: float = 0.10) -> None:
        self.thumb_size = thumb_size          # 18 = 3x3 网格，每格 6x6 像素
        self.threshold = threshold
        self.grid = grid
        self.cell_threshold = cell_threshold  # 单个分块突变即触发安全复核
        self._cache: dict[str, tuple[bytes, bytes]] = {}

    def compare(self, prev: str, curr: str) -> float:
        """返回 0.0（完全没变）~ 1.0（完全变化）的全局变化比例。"""
        if not prev or not curr:
            return 1.0
        if prev == curr:
            return 0.0
        p_gray, p_hash = self._signature(prev)
        c_gray, c_hash = self._signature(curr)
        if p_gray is None or c_gray is None:
            return 1.0
        if len(p_gray) != len(c_gray):
            return 1.0
        diff = sum(abs(a - b) for a, b in zip(p_gray, c_gray)) / (len(p_gray) * 255)
        ham = sum(bin(a ^ b).count("1") for a, b in zip(p_hash, c_hash)) / (len(p_hash) * 8)
        return max(diff, ham)

    def compare_detailed(self, prev: str, curr: str) -> Dict:
        """同时返回全局变化与分块突变信息，用于安全优先复核。

        cell_ratios 按 3x3 网格记录变化幅度；lower_half 关注画面下半部
        （低矮障碍物、台阶、施工区通常在下方）。
        """
        global_diff = self.compare(prev, curr)
        p_gray, _ = self._signature(prev)
        c_gray, _ = self._signature(curr)
        if p_gray is None or c_gray is None or len(p_gray) != len(c_gray):
            return {"global": global_diff, "max_cell": global_diff,
                    "lower_max_cell": global_diff, "local_change": global_diff > 0,
                    "scene_cut": bool(prev and curr and prev != curr),
                    "cell_ratios": []}
        n = self.thumb_size
        g = self.grid
        cell = n // g
        ratios = []
        for gy in range(g):
            row = []
            for gx in range(g):
                vals = []
                for y in range(gy * cell, (gy + 1) * cell):
                    for x in range(gx * cell, (gx + 1) * cell):
                        i = y * n + x
                        vals.append(abs(p_gray[i] - c_gray[i]) / 255)
                row.append(sum(vals) / len(vals) if vals else 0.0)
            ratios.append(row)
        flat = [v for row in ratios for v in row]
        lower = [v for row in ratios[g // 2:] for v in row]
        max_cell = max(flat, default=0.0)
        lower_max = max(lower, default=0.0)
        return {
            "global": global_diff,
            "max_cell": max_cell,
            "lower_max_cell": lower_max,
            "local_change": max_cell >= self.cell_threshold,
            "scene_cut": False,
            "cell_ratios": ratios,
        }

    def compare_frames(self, prev: Optional[CameraFrame],
                       curr: Optional[CameraFrame]) -> float:
        if prev is None or curr is None:
            return 1.0
        return self.compare(prev.image_path or prev.scene_signature or prev.note,
                            curr.image_path or curr.scene_signature or curr.note)

    def _signature(self, key: str) -> tuple[Optional[bytes], Optional[bytes]]:
        if key in self._cache:
            return self._cache[key]
        path = Path(key)
        result: tuple[Optional[bytes], Optional[bytes]] = (None, None)
        if path.is_file():
            try:
                result = self._image_signature(path)
            except Exception:
                result = (None, None)
        self._cache[key] = result
        return result

    def _image_signature(self, path: Path) -> tuple[bytes, bytes]:
        """用 Pillow 缩略图灰度采样；无 Pillow 时用标准库解析 PGM/PPM 或文件哈希占位。"""
        try:
            from PIL import Image
        except ImportError:
            return self._stdlib_signature(path)
        with Image.open(path) as img:
            small = img.convert("L").resize((self.thumb_size, self.thumb_size))
            gray = bytes(small.getdata())
        return gray, self._dhash(gray)

    def _stdlib_signature(self, path: Path) -> tuple[bytes, bytes]:
        """无第三方依赖时解析 PGM（P5）/PPM（P6）灰度缩略图，其余格式退化为文件哈希。"""
        data = path.read_bytes()
        if data[:2] in (b"P5", b"P6"):
            parts: List[bytes] = []
            pos = 2
            while len(parts) < 4 and pos < len(data):
                while pos < len(data) and data[pos] in b" \t\r\n":
                    pos += 1
                if pos < len(data) and data[pos:pos + 1] == b"#":
                    pos = data.find(b"\n", pos) + 1
                    continue
                start = pos
                while pos < len(data) and data[pos] not in b" \t\r\n":
                    pos += 1
                parts.append(data[start:pos])
            if len(parts) >= 4:
                w, h = int(parts[0]), int(parts[1])
                pos += 1  # 单个空白分隔头与像素数据
                channels = 1 if data[:2] == b"P5" else 3
                if w > 0 and h > 0 and pos + w * h * channels <= len(data):
                    n = self.thumb_size
                    gray = bytearray()
                    for ty in range(n):
                        sy = min(h - 1, ty * h // n)
                        for tx in range(n):
                            sx = min(w - 1, tx * w // n)
                            idx = pos + (sy * w + sx) * channels
                            r = data[idx]
                            g = data[idx + 1] if channels == 3 else r
                            b = data[idx + 2] if channels == 3 else r
                            gray.append((r * 299 + g * 587 + b * 114) // 1000)
                    gb = bytes(gray)
                    return gb, self._dhash(gb)
        digest = hashlib.sha256(data).digest()
        return bytes(data[:64]).ljust(64, b"\0"), digest[:8]

    def _dhash(self, gray: bytes) -> bytes:
        """8×8 差分哈希：按行等距采样，比较相邻采样点灰度，位为 1 表示左亮于右。"""
        n = 8
        bits = bytearray(n)
        step = self.thumb_size / n
        for y in range(n):
            sy = min(self.thumb_size - 1, int(y * step))
            row = gray[sy * self.thumb_size: (sy + 1) * self.thumb_size]
            for x in range(n):
                sx = min(self.thumb_size - 2, int(x * step))
                if row[sx] > row[sx + 1]:
                    bits[y] |= 1 << (n - 1 - x)
        return bytes(bits)


@dataclass
class RefreshScheduler:
    """按稳定性分级 + 局部突变控制昂贵语义分析触发时机。

    建图复核（静态/半静态）与安全复核解耦：
    - 局部分块突变（尤其是下半画面）可触发安全复核，不必等分级周期；
    - 安全复核有最小间隔，避免镜头抖动造成连续刷 API。
    """

    intervals: Dict[str, int] = field(default_factory=lambda: dict(REFRESH_INTERVAL_FRAMES))
    change_threshold: float = 0.15       # 显著变化：安全优先，立即复核
    minor_threshold: float = 0.02        # 轻微变化：等到达分级周期再复核
    safety_review_interval: int = 4      # 局部突变触发安全复核的最小间隔（帧）
    last_analysis_frame: Dict[str, int] = field(
        default_factory=lambda: {STATIC: -999, SEMI_STATIC: -999}
    )
    last_safety_frame: int = -999
    last_signature: str = ""
    last_zone_name: str = ""
    analysis_calls: int = 0
    total_frames: int = 0

    def should_analyze(self,
                       frame_idx: int,
                       change_ratio: float,
                       zone_name: str = "",
                       force: bool = False,
                       detail: Optional[Dict] = None) -> Tuple[bool, List[str]]:
        """决定当前帧是否需要调用昂贵的视觉语义分析。"""
        self.total_frames += 1
        reasons: List[str] = []
        zone_changed = bool(zone_name and zone_name != self.last_zone_name)
        if zone_changed:
            reasons.append("进入新语义区")
        if force:
            reasons.append("主动强制建图/复核")
        detail = detail or {}
        local_change = bool(detail.get("local_change", False))
        lower_change = float(detail.get("lower_max_cell", 0.0)) >= 0.10
        # 离线场景签名的「换景」视同完整新画面，无需等待安全复核冷却
        scene_cut = bool(detail.get("scene_cut", False)) and change_ratio >= self.change_threshold
        safety_due = frame_idx - self.last_safety_frame >= self.safety_review_interval
        # 安全优先：分块突变（尤其下半画面的低矮障碍/台阶）独立提频，不等建图周期
        if not reasons and (scene_cut or (safety_due and change_ratio >= self.change_threshold)):
            reasons.append("画面显著变化，安全优先复核")
        elif not reasons and safety_due and (local_change or lower_change):
            reasons.append("局部画面突变，安全优先复核")
        if not reasons and change_ratio >= self.minor_threshold:
            due = [cat for cat, iv in self.intervals.items()
                   if cat in (STATIC, SEMI_STATIC) and frame_idx - self.last_analysis_frame[cat] >= iv]
            if due:
                names = {STATIC: "静态", SEMI_STATIC: "半静态"}
                reasons.append("轻微变化且" + "/".join(names[c] + "到达复核周期" for c in due))

        if reasons:
            self.analysis_calls += 1
            if any("安全优先" in r for r in reasons) and not scene_cut:
                self.last_safety_frame = frame_idx
            return True, reasons
        return False, ["命中缓存蓝图（未调用大模型）"]

    def mark_analyzed(self, frame_idx: int, signature: str, zone_name: str, categories=None) -> None:
        for cat in (categories or (STATIC, SEMI_STATIC)):
            self.last_analysis_frame[cat] = frame_idx
        self.last_signature = signature
        self.last_zone_name = zone_name

    @property
    def call_ratio(self) -> float:
        return self.analysis_calls / self.total_frames if self.total_frames else 0.0

"""手机摄像头取帧抽象：真机 Android 端可替换实现，原型支持离线图片帧。"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, List

from .types import CameraFrame


class FrameSource:
    """离线帧源：按序提供真实室内图片路径，用于算法联调与测试。"""

    def __init__(self, image_paths: List[str]) -> None:
        self._paths = list(image_paths)
        self._index = 0

    def next_frame(self) -> CameraFrame | None:
        if self._index >= len(self._paths):
            return None
        path = self._paths[self._index]
        self._index += 1
        return CameraFrame(
            frame_id=f"frame_{self._index:03d}",
            image_path=path,
            note=Path(path).stem,
        )

    def __iter__(self) -> Iterator[CameraFrame]:
        while (frame := self.next_frame()) is not None:
            yield frame

"""端云复用请求模块与空间尺度模型单元测试。"""

from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bishe.agent import SpatialAgent  # noqa: E402
from bishe.cloud_client import (  # noqa: E402
    SCHEMA_VERSION, VisionAPIError, VisionClient, VisionRequest, request_from_frame,
)
from bishe.spatial_scale import ArCoreScale, OdometryScale  # noqa: E402
from bishe.types import CameraFrame, Pose3D, Vec3  # noqa: E402
from bishe.vision import VisionAnalyzer  # noqa: E402


class TestCloudClient(unittest.TestCase):
    def _client(self, port: int, **kwargs):
        return VisionClient(base_url=f"http://127.0.0.1:{port}/v1",
                            api_key="test-key", max_retries=0, **kwargs)

    def test_build_payload_enforces_size_guards(self):
        client = self._client(1, max_image_bytes=128, max_context_bytes=200)
        req = VisionRequest(image_bytes=b"x" * 129, schema_version=SCHEMA_VERSION)
        with self.assertRaises(ValueError):
            client.build_payload(req)
        req = VisionRequest(image_bytes=b"x" * 10,
                            context={"nearby": [{"label": "座椅"}] * 100})
        with self.assertRaises(ValueError):
            client.build_payload(req)
        req = VisionRequest(image_bytes=b"x" * 10, context={"nearby": [{"label": "楼梯"}]})
        payload = client.build_payload(req)
        self.assertEqual(payload["model"], "qwen-vl-max-latest")
        self.assertIn("data:image/jpeg;base64,", payload["messages"][0]["content"][1]["image_url"]["url"])
        self.assertIn("楼梯", payload["messages"][0]["content"][0]["text"])
        self.assertNotIn('"stability":', payload["messages"][0]["content"][0]["text"])

    def test_validate_normalizes_and_rejects_bad_envelope(self):
        data = {"zone_type": "unknown", "zone_name": "主走廊", "observations": [
            {"label": "楼梯", "direction": "weird", "distance_level": "invalid",
             "height_level": "bad", "op": "bad", "danger": True},
            {"label": "", "direction": "front"},
        ]}
        resp = VisionClient.validate(data)
        self.assertEqual(resp.zone_type, "room")
        self.assertEqual(len(resp.observations), 1)
        obs = resp.observations[0]
        self.assertEqual(obs.direction, "front")
        self.assertEqual(obs.distance_level, "mid")
        self.assertEqual(obs.height_level, "ground")
        self.assertEqual(obs.op, "UPSERT")
        self.assertTrue(obs.danger)
        with self.assertRaises(ValueError):
            VisionClient.validate("not a dict")

    def test_real_http_roundtrip_and_contract_log(self):
        seen: list[dict] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                seen.append(json.loads(self.rfile.read(length).decode("utf-8")))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                body = json.dumps({"choices": [{"message": {"content":
                    '{"zone_type":"corridor","zone_name":"主走廊","observations":'
                    '[{"op":"UPSERT","label":"电梯","direction":"front",'
                    '"distance_level":"near","danger":false,"traversable":true,"detail":"电梯门"}]}'
                }}]}).encode("utf-8")
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = self._client(server.server_port)
            req = request_from_frame(
                CameraFrame("f_001", image_path="", note="corridor_seats"),
                context={"zone": "主走廊", "nearby": [{"label": "座椅"}]},
                zone_name="主走廊",
            )
            resp = client.analyze(req)
            self.assertIsNotNone(resp)
            self.assertEqual(resp.zone_name, "主走廊")
            self.assertEqual(resp.observations[0].label, "电梯")
            self.assertGreater(client.last_request_bytes, 0)
            self.assertEqual(client.last_contract["schema_version"], SCHEMA_VERSION)
            self.assertEqual(client.last_contract["image_bytes"], 0)
            self.assertEqual(seen[0]["temperature"], 0.0)
        finally:
            server.shutdown()
            server.server_close()

    def test_api_failure_and_strict_mode(self):
        client = self._client(1, strict=False)
        resp = client.analyze(VisionRequest(image_bytes=b"abc"))
        self.assertIsNone(resp)
        self.assertTrue(client.last_error)
        strict = self._client(1, strict=True)
        with self.assertRaises(VisionAPIError):
            strict.analyze(VisionRequest(image_bytes=b"abc"))

    def test_vision_analyzer_delegates_to_client(self):
        client = self._client(1)
        analyzer = VisionAnalyzer(api_key="test-key", base_url=client.base_url,
                                  offline=False, client=client)
        result = analyzer.analyze(CameraFrame("f_001", image_path="", note="stairs_ahead"))
        self.assertEqual(result.zone_name, "主走廊")   # 离线场景，未触发网络
        self.assertEqual(client.last_request_bytes, 0)


class TestSpatialScale(unittest.TestCase):
    def test_odometry_default_and_calibration(self):
        scale = OdometryScale()
        self.assertAlmostEqual(scale.step_length_m(10), 6.5)
        self.assertAlmostEqual(scale.frame_distance_m("mid"), 2.5)
        # 用 10 步走 7.2 米标定步长
        self.assertAlmostEqual(scale.calibrate_step_length(10, 7.2), 0.72)
        self.assertAlmostEqual(scale.step_length_m(10), 7.2)
        # 用门高 2.10m、像素高 105px、焦距 500px 标定 → 距离 10m
        scale.calibrate(reference_m=2.10, reference_pixels=105.0, focal_px=500.0)
        dist = scale.frame_distance_m("far", pixel_height=105.0, reference_label="门")
        self.assertAlmostEqual(dist, 10.0)
        self.assertAlmostEqual(scale.frame_distance_m("far", reference_label="未知"), 5.5)

    def test_pose_tracker_uses_injected_scale(self):
        scale = OdometryScale()
        scale.calibrate_step_length(10, 7.2)
        agent = SpatialAgent(scale=scale)
        agent.move(steps=10.0)
        self.assertAlmostEqual(agent.pose.position.y, 7.2)
        frame = CameraFrame("f_001", note="door", pixel_height=105.0, reference_label="门")
        scale.calibrate(reference_m=2.10, reference_pixels=105.0, focal_px=500.0)
        agent.step(frame, force=True)
        door = next(o for o in agent.smap.objects.values() if o.label == "门")
        self.assertAlmostEqual(door.map_position.y, 7.2 + 10.0, delta=0.01)

    def test_ar_core_metric_pose(self):
        agent = SpatialAgent(scale=ArCoreScale())
        agent.move(yaw_delta=0.0, delta_m=Vec3(1.2, 3.4, 0.0))
        self.assertAlmostEqual(agent.pose.position.x, 1.2)
        self.assertAlmostEqual(agent.pose.position.y, 3.4)
        # ARCore 模式不使用固定步长
        agent.move(steps=5.0)
        self.assertAlmostEqual(agent.pose.position.y, 3.4)


if __name__ == "__main__":
    unittest.main()

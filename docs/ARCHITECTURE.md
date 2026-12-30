# 系统架构与模块接口说明

> 对应《初期答辩_毕设进展与规划.md》第二章。主线：**地图是为导航服务的**，面向视障用户只输出语义化语音，不要求看屏幕。

## 1. 目录结构

> 核心代码为 **13 个功能模块 + 1 个包入口 `__init__.py`**（共 14 个 Python 文件）；依赖严格单向：`types` 为底座，`spatial_scale` 等基础层不反向依赖上层。

```text
src/bishe/
├── types.py          核心数据模型：CameraFrame / VisionResult / SemanticObservation /
│                     MapObject / SemanticZone / ZoneLink / Pose3D / GuidanceMessage /
│                     AgentStepResult；三类稳定性与刷新周期
├── cloud_client.py   VisionClient / VisionRequest / VisionResponse：版本化端云契约、图片与上下文字节守卫、JSON 校验、失败降级
├── spatial_scale.py  ScaleModel / OdometryScale / ArCoreScale：像素·计步 ⇄ 米制换算与参照物标定（可替换尺度后端）
├── camera.py         FrameSource：手机摄像头/离线图片帧采集抽象
├── refresh.py        FrameChangeDetector（18×18 缩略图 3×3 分块差分+dHash / 离线签名）+ RefreshScheduler 分级与安全复核调度
├── vision.py         VisionAnalyzer Facade：离线标注帧或委托 VisionClient；向上兼容 analyze(frame, context)
├── localization.py   PoseTracker：注入 ScaleModel 维护位姿；自我中心方位 ⇄ 地图坐标换算（米制）
├── semantic_map.py   SemanticMap：地图坐标蓝图、按语义区组织、融合去重、连通边学习、JSON 存取
├── map_engine.py     MapEngine：手机本地地图处理模块，执行 AI 短命令、渐进建图半径、精简上下文
├── navigation.py     Navigator：路径构建（语义区 A*）、转向语音指令、纯语音位置/朝向播报
├── dialogue.py       VoiceAgent 蓝图问答 + VoiceGuide 优先级播报（危险告警抢占、去重冷却）
├── coldstart.py      冷启动目标线索识别与保守探索引导（地图未建成时使用）
├── agent.py          SpatialAgent：变化检测→按需分析→本地执行命令→建图→问答/导航/探索/告警编排
└── __init__.py
examples/demo.py            离线 12 帧演示（缓存命中、告警、跨帧问答）
examples/walkthrough.py     行走演示（位姿推进、分级建图、距离变化）
examples/navigation_demo.py 导航演示（语音位置 → 语音目标导航 → 闭环引导）
data/eval_scenarios.py      离线评测基准行走场景
tools/evaluate.py           离线评测脚本（精确率/召回率/缓存命中/导航成功率）
tests/                      66 项单元测试（test_assistant / test_map_engine / test_navigation / test_weeks5_8 / test_cloud_and_scale）
```

## 2. 模块接口

| 模块 | 主要接口 | 说明 |
| --- | --- | --- |
| `FrameSource` | `next_frame()`、`__iter__()` | 真机端替换为摄像头取帧，原型读取真实室内图片路径 |
| `FrameChangeDetector` | `compare(prev, curr)`、`compare_detailed()` → 分块突变信息 | 真实图片用 18×18 缩略图灰度差分 + dHash + 3×3 分块检测；离线用场景签名，毫秒级本地完成 |
| `RefreshScheduler` | `should_analyze(frame_idx, change_ratio, zone_name, force, detail)`、`mark_analyzed()`、`call_ratio` | 新语义区/显著变化（`≥0.15`）或局部突变安全复核（最小间隔 4 帧）/轻微变化到达分级周期/强制请求才触发大模型；统计调用比例 |
| `VisionClient` | `build_payload(req)`、`validate(raw)`、`analyze(VisionRequest)` → `VisionResponse` | 可复用端云请求模块：契约版本 `v1`、图片 ≤256 KB、上下文 ≤1 KB、严格 JSON 枚举校验、失败记录 `last_error`（`strict=True` 抛 `VisionAPIError`） |
| `VisionAnalyzer` | `analyze(frame, context=None)` → `VisionResult` | Facade：离线模式用标注帧，真实模式委托 `VisionClient`；稳定性分级交给本地多帧统计 |
| `ScaleModel` | `OdometryScale` / `ArCoreScale`：`step_length_m()`、`frame_distance_m()`、`pose_after_move()` | 可替换空间尺度后端；`OdometryScale` 支持步长标定与参照物透视标定（`d = H·f/h_px`），`ArCoreScale` 直接消费 ARCore 米制位姿 |
| `PoseTracker` | `update(yaw_delta, steps, delta_m)`、`observation_to_map()`、`relative_to_pose()` | 注入 `ScaleModel` 管理米制位姿；自我中心 ⇄ 地图坐标换算；不做厘米级 SLAM |
| `SemanticMap` | `observe()`、`query()`、`find_target()`、`objects_in_zone()`、`current_frame_view()`、`to_dict()/from_dict()` | 存地图坐标；同区同标签且坐标 ≤1.2m 合并（最近 5 次中位融合抗跳变）；危险标记只增不减；同名远距区域防误并；行走经过两区自动记录连通边 |
| `MapEngine` | `apply_vision()`、`commands_from_vision()`、`compact_context()`、`expand_radius()`、`plan_to()`、`next_guidance()`、`pose_status()` | 本地执行 AI 命令；建图半径 3m 起步、每帧 +1m、换区 +2m、上限 8m；完整地图不上网 |
| `Navigator` | `plan_to()`、`zone_path()`、`turn_instruction()`、`guide_along()`、`describe_pose()` | 语义区连通图 A*；内部按米计算、按个人步长换算出"直行/左转/右转约 X 步"语音；位置语音只报区域与朝向 |
| `VoiceAgent` | `respond(question, current_view, remembered_view, zone_name)` | 基于缓存蓝图回答，支持别名与安全确认 |
| `VoiceGuide` | `emit()`、`pop_next()`、`drain()` | 优先级 10 告警抢占普通回答，相同文本不重复播报；按危险目标 ID + 6 帧冷却去重 |
| `coldstart` | `describe_clue()`、`match_clues()` | 目标未入图时按别名在当前帧找线索，给即时方位或保守探索引导，命中后转地图导航 |
| `SpatialAgent` | `step(frame, question, force)` → `AgentStepResult`、`move()`、`pose_status()`、`describe_location()` | 端到端一次决策；语音可问位置、目标导航、冷启动探索、画面描述、安全确认 |

## 3. 关键设计

- **本地地图模块 + AI 只发命令**：云端只看当前帧与按字节预算（≤1 KB）限流的已知旧摘要——同标签+方位聚合成 `count`、危险与导航关键目标优先、各方位保留配额；只约束上下文窗口，不限制本帧识别数量与本地地图容量。回传 `UPSERT` / `REPORT_DYNAMIC` 短命令；坐标换算、去重、稳定性多帧自适应、危险标记全在手机本地完成。渐进建图半径由近到远，避免突发大数据传输带来的卡顿。主动危险告警只来自本帧视觉结果，缓存蓝图仅用于问答；真实模式 API 失败不写地图、不发假告警。
- **稳定性分级与自适应**：稳定性不由单帧视觉猜测决定，以本地跨帧观测历史为准——地图坐标位移 >0.35m 或预期位置缺失 → 快速降为 `semi_static`；连续 ≥5 次位置一致且可通行 → 缓慢升为 `static`。最近 5 次坐标中位融合抑制单次误识别。不训练模型。
- **端云可复用契约**：请求统一由 `cloud_client.py` 构造与校验（`SCHEMA_VERSION="v1"`），Python 原型与 Android/Kotlin 端共用同一份字段定义与 prompt 版本；图片缩略与上下文字节上限集中守卫，换模型只改配置项。
- **空间尺度与单位换算**：单目本身无绝对尺度，故把「像素/计步 ⇄ 米」抽象为 `ScaleModel`：默认 `OdometryScale` 用 `near/mid/far → 0.8/2.5/5.5 m` 与步长 0.65 m 做辅助级粗定位，可用已知距离步行标定步长、用门/地砖等已知高度按 `d = H·f / h_px` 标定焦距；真机可注入 `ArCoreScale` 直接消费 ARCore 的米制位姿，上层导航与云端请求不变。不做厘米级 SLAM。
- **位姿与坐标换算**：观测时按当时位姿把"相对方位 + 粗略距离"反算成地图坐标；问答/导航时按用户此刻位姿换算回自我中心方位，所以转身或行走后"前方/左侧"依然正确。
- **导航闭环**：到达新语义区自动学习区域连通边；目标导航 = 语义区连通图 A* → 地图坐标路点 → 按当前朝向生成转向语音（按步长换算成步数）→ 行走中逐步提示"继续向××走约 X 步"。
- **错误与降级**：动态目标（行人/临时障碍）只存当前帧状态；危险标记只增不减；未走过区域间的连通只用 ≤20m 距离粗略推测并在播报中注明"按粗略推测路线"；冷启动目标未入图时进入保守探索引导，绝不编造路线，发现目标后自动切换地图导航。
- **告警去重**：同一危险对象按 ID + 6 帧冷却播报，避免连续帧刷屏；不同危险可并发、高优先级抢占。
- **安全边界**：单目距离仅输出 `near/mid/far` 粗略等级与相对方位，不承诺厘米级测距、不能替代盲杖；面向视障用户只输出语义化语音（复杂距离用"约"）。

## 4. 运行方式

```powershell
cd 'f:\毕设'
py -3.14 -m unittest discover -s tests -v
py -3.14 examples\demo.py
py -3.14 examples\walkthrough.py
py -3.14 examples\navigation_demo.py
py -3.14 tools\evaluate.py          # 离线评测：精确率/召回率/缓存命中/导航成功率
```

设置环境变量 `VISION_API_KEY`（可选 `VISION_BASE_URL`）后，`VisionAnalyzer` 会自动调用多模态模型分析 `data/frames/*.jpg`；未配置时自动进入离线标注模式跑通完整流程。真实模式下若 API 失败，不会回退到离线假场景，而是保留空观测并记录 `last_error`（`strict=True` 时直接抛异常）。

## 5. 后续扩展

1. Android/Kotlin 端：后置摄像头取帧与缩略图差分、系统 ASR/TTS、IMU 计步与航向（或 ARCore 米制位姿，注入 `ArCoreScale`）、按 `SCHEMA_VERSION=v1` 复用端云请求契约；
2. 端侧轻量检测模型（YOLO / MobileNet）做低延迟动态危险预筛，复杂语义分析走多模态 API；
3. 真实室内图片集（≥100 张）与危险场景集（≥20 条语音指令）评测准确率、告警召回率、缓存命中率与响应时间。

# PCWEngine 3D 界面与交互设计规范（UI Design Language & Architecture）

> 状态：v1.1（2026-12-28，已实现并验收）· 负责人：UI / 3D 表现与交互 · 范围：`pcw_ui/**`、`docs/UI_DESIGN.md`、`reports/ui_redesign/**`
>
> 本文档是 `pcw_ui` 的设计依据；v1.0 的设计语言与 tokens 保持不变。运行时 3D 几何、后处理与尾焰/烟尘的最终实现形态见 **§9 实现落地与设计对照**（凡与 §4 描述有差异处以 §9 为准）。验收证据：`reports/ui_redesign/**`。

---

## 1. 设计目标与原则

**一句话定位**：白天的混凝土地面发射场，一枚可信材质的运载火箭，被一层洁净、克制、会呼吸的玻璃仪表层托住——这是 PCWEngine 自己的产品视觉，而不是任何现成游戏或调试工具的影子。

设计原则：

1. **产品感优先于“信息堆叠”**：主界面只回答三个问题——我在看什么（载具/零件）、现在发生了什么（飞行状态/遥测）、下一步能做什么（点火/节流/重置）。其余信息收进 Tab、帮助弹层与事件时间线。
2. **数据只说真话**：模型层只消费 `pcw.craft/1` 原生包与核心协议（`hello / part_catalog / craft_analysis / state / derived / events`）；3D 位置、尺寸、朝向来自 manifest，质量/推进剂/推力/推重比/高度来自核心快照；UI 不解析 XML、不算物理、不伪造遥测。
3. **身份是 `uid`**：一切选择、悬停、高亮、列表项、信息卡、3D 节点都用零件实例 `uid`（= `scenario.entities[0].parts` 下标 = `craft.parts[].uid`），同 `def` 多实例天然可区分。
4. **可替换的 UI 层**：`model/`（纯 Python，无 Qt）→ `render/SceneView` 抽象 → `ui/`（Qt 控制器 / 视图模型）→ `qml/`（QtQuick3D + QtQuick 表现层）。任何一层都可被整体替换，边界见第 8 节。
5. **白天、通透、可信材质**：天空/雾/AO/色调管理齐备；模型运行时由参数化图元形状表（`render/primitives.py`）数据驱动生成 PBR 分层（漆面、金属、隔热玻璃、铜质管路、耐热合金喷管）；尾焰为三层无光锥叠加的白热羽流，地烟为确定性程序化烟团，均严格随核心 `state / derived`（`engine_active / thrust_n / clearance_m`）变化，熄火即灭。构建期程序化 GLB 资产仍保留在 `assets/meshes/**` 作为资产身份与可替换后端资源。
6. **克制的动效**：180–240 ms ease-out 的面板/Tab/按钮过渡；数字变化短暂提亮；事件滑入；无跳变、无过度弹跳。

### 1.1 旧版问题 → 新版对策（任务书第 2 节逐条）

| # | 旧版问题 | 新版对策 | 验证 |
|---|---|---|---|
| 1 | 近黑底 + 细蓝描边 + 等宽字体 + 中英堆叠标题（遥测 TELEMETRY…） | 统一 `Theme` tokens：玻璃面板 `rgba(10,18,30,0.72)` + 顶部高光描边、`Microsoft YaHei UI` 中文主标签（14/12px）、大号数字 30–34px、英文仅作小号次级标签或技术参数名（如 `def`、`Isp`） | `01_prelaunch.png` `05_flight_hud.png` |
| 2 | 左侧下半空、右侧大半空、底部长条一半空；火箭偏小被 HUD 挤压 | 两侧 300px 卡片贴边、内容自适应无大块死白：待发态左=摘要+零件列表、飞行态左=遥测大数字；右侧 Tab（部件/事件/提示）；底部紧凑悬浮坞 620×84；摄像机按“两侧面板之间可见区”计算距离，火箭占视口高 55–65% | 全部截图 + `07/08` 布局 |
| 3 | 红锥+灰筒积木、直径断层、无倒角/贴花/粗糙度变化、发射台灰板黑棍 | 程序化 GLB 网格工厂（lathe/倒角/平滑法线），原生 `capsule_mk2 / fuel_tank_medium / engine_chem_m2 / parachute_canister` PBR 分层；相邻直径差生成过渡环；混凝土八边形发射台 + 黄黑警示边 + 导流槽 + 4 压紧夹具 + 格构塔架/平台/勤务臂/线缆 + 草地噪声贴图 + 远山/海面轮廓 | `01_prelaunch.png` |
| 4 | 光照材质平、无 AO/阴影/Bloom/色调管理 | `ExtendedSceneEnvironment`：AO(SSAO)、Bloom/Glow、Tonemap(Filmic ACES)、FXAA、Vignette、ColorAdjustments；程序化白天 HDR 全景作为 `skyBox + lightProbe`（IBL 反射）；暖白太阳 DirectionalLight 软阴影 + 冷色天光补光 | `01/03/04` |
| 5 | 尾焰是单个橙色圆锥，无粒子/烟/点光 | 分层尾焰：白热内核 + 琥珀外焰 + 青蓝马赫环（加法混合、噪声滚动）；Particles3D 地面烟尘/升空尾烟/离台扬尘环；发动机 PointLight；短促相机震动（可关）；均随 `flameLevel/thrust_n` 缩放、`engine_active=false` 即灭 | `03_ignition.png` `04_liftoff.png` + 测量 |
| 6 | 以 `def_id` 为身份，无法区分同 def 多实例 | 全链路 `uid`：`CraftPart.uid → ScenePart.uid → PickPart.uid → RenderFrame.selected_uid/hovered_uid → bridge.selectedUid → QML 高亮/信息卡/列表` | `test_uid_identity.py` 合成双实例测试 |
| 7 | 待发/飞行无模式区分；无 hover/pressed/disabled；快捷键长文案堆底部 | 五态状态机（待发/点火/升空/关机/复位）；所有控件自定义 hover/pressed/focus/disabled；快捷键收进 “?” 帮助弹层，主界面仅一次性提示 | `05_flight_hud.png` `06_help.png` |
| 8 | 只加载内置旧场景 | 默认加载 `fixtures/crafts/new.pcwcraft.json`（缺失时回退旧场景）；`打开载具` 原生包优先；`导入外部存档（临时桥接）` 走 `tools/pcwformats.load_craft`；支持拖入 `.pcwcraft.json/.xml`；中文错误 toast | `--ui-smoke`、CLI 测试、导入摘要 |

---

## 2. 设计 Tokens（`pcw_ui/qml/Theme.qml` 单例）

QML 中禁止散落魔法颜色/尺寸；所有颜色、字号、圆角、间距、时长、缓动一律引用 `Theme.*`。

### 2.1 颜色

| Token | 值 | 用途 |
|---|---|---|
| `glass` | `rgba(10, 18, 30, 0.72)` | 主玻璃面板底 |
| `glassElevated` | `rgba(9, 16, 27, 0.86)` | 弹层/帮助/Toast 悬浮底 |
| `glassSunken` | `rgba(6, 12, 21, 0.55)` | 面板内嵌槽（滑杆轨道、列表项 hover） |
| `stroke` | `rgba(255, 255, 255, 0.08)` | 1px 细描边 |
| `strokeStrong` | `rgba(255, 255, 255, 0.16)` | hover / 弹层描边 |
| `highlight` | `rgba(255, 255, 255, 0.14)` | 顶部内高光渐变起点 |
| `accent` | `#4DA3FF` | 数据/选中/聚焦 |
| `accentSoft` | `rgba(77, 163, 255, 0.16)` | 选中底、Tab 指示底 |
| `accentBright` | `#7CC0FF` | 选中描边/图表亮部 |
| `prop` | `#FF9A3D` | 推进/主操作（点火、节流填充） |
| `propDeep` | `#FF7A2F` | 主操作渐变末端 |
| `propSoft` | `rgba(255, 154, 61, 0.16)` | 推进态底 |
| `success` | `#41D19A` | 在线、着陆、正常 |
| `warning` | `#FFB547` | warnings、谨慎提示 |
| `danger` | `#FF6B5E` | 错误、关机强调、警告边 |
| `text` | `#F2F7FF` | 主文字 |
| `textSecondary` | `#9FB3CC` | 次文字/标签 |
| `textTertiary` | `#6F86A3` | 辅助说明/单位 |
| `textDisabled` | `#54657C` | 禁用 |
| `onProp` | `#FFF8F0` | 琥珀主按钮文字 |
| `shadow` | `rgba(0, 0, 0, 0.38)` | 外层阴影 |
| `scrim` | `rgba(4, 9, 16, 0.46)` | 帮助弹层背景遮罩 |

角色色（零件圆点/图标/高亮分类）：`roleCommand #4DA3FF`、`roleTank #41D19A`、`roleEngine #FF9A3D`、`roleParachute #FFC65C`、`roleCrew #C792FF`、`roleStructure #9FB3CC`、`roleUnknown #7B8BA0`。

### 2.2 字体

| Token | 值 |
|---|---|
| `fontFamily` | `Microsoft YaHei UI`（回退 `Segoe UI`） |
| `fontNumeric` | `Segoe UI`（大数字/时间码；开启 `tnum` 特性保持等宽对齐） |
| `fsCaption` 12 / `fsLabel` 13 / `fsBody` 14 / `fsSubtitle` 16 / `fsTitle` 20 / `fsMetric` 30 / `fsHero` 34 | px |
| 字重 | Regular 400 / Medium 500 / DemiBold 600 / Bold 700 |

规则：中文为主；英文只出现在小号次级来源标签（`来源：外部导入 · JNO XML`）、技术参数名（`def`、`Isp`、`Δv`、`TWR`）与快捷键键帽中。

### 2.3 间距、圆角、阴影、层级

- 间距：`sp1 4` / `sp2 8` / `sp3 12` / `sp4 16` / `sp5 24` / `sp6 32`。
- 圆角：`rSm 8`（键帽/小元素）、`rMd 12`（列表项/按钮）、`rLg 16`（面板）、`rXl 22`（底部坞）、`rPill 999`。
- 阴影（双层）：外阴影 `rgba(0,0,0,0.38)`、y 偏移 10、模糊 28（QML `MultiEffect` 或淡出矩形近似）；内高光 = 顶部 1px `rgba(255,255,255,0.14)` → 透明 40px 渐变 + 1px `stroke` 描边。
- 面板内部分区用 `stroke` 细线或 12px 间距，不使用多种线框颜色。
- Z 层级：3D 场景 0 → 2D HUD 10 → 顶部栏/面板 20 → 底部坞 30 → Toast 60 → 帮助弹层 80 → 拖放遮罩 90 → 加载帘 95。

### 2.4 动效

| Token | 值 |
|---|---|
| `durFast` 140 ms / `durBase` 200 ms / `durSlow 260` ms | |
| `easeOut` | `Easing.OutCubic`（数值 `cubic-bezier(0.2, 0, 0, 1)`） |
| `easeInOut` | `Easing.InOutCubic` |
| 面板切换 | 透明度 + 12px 位移交叉淡入，200 ms |
| 按钮 hover/pressed | 背景/亮度 140 ms；按下缩放 0.97（140 ms） |
| 数字变化 | 值变化时数值颜色短暂变为 accentBright（260 ms 后回落） |
| 事件滑入 | 新事件透明度 0→1、x +10→0，200 ms；列表自动滚动到底 |
| 尾焰/烟雾 | 纯渲染层逐帧驱动，无 QML 绑定重排 |

---

## 3. 布局与线框

### 3.1 1600×1000 参考布局（待发态）

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ [◆ PCW] New  [原生载具]   [打开载具] [导入外部存档⌄]      ● 待命 · 待发   [1×|2×|5×|10×|50×] [⏸] [⟲] [?] │  ← 顶栏 y=14 h=56，玻璃胶囊
├───────────────────┬──────────────────────────────────────┬───────────────────┤
│ 载具概览           │                                      │ [部件] [事件]      │ ← 右卡 y=86 h=890
│  3,060 kg  1,140 kg  2.00 │         ☀ 白天天空 / 发射场 / 火箭          │  ① 选中详情 / 引导 │
│  总质量   推进剂   推重比  │        （低机位 3/4 英雄视角，占高 58%）     │  · 名称 + def 小字 │
│  推力·引擎·Δv              │                                      │  · 质量/推进剂条  │
│ ────────────────          │                                      │  · 推力/Isp       │
│ 零件 (5)                  │                                      │  · 来源小字        │
│ ● 伞舱            12 kg   │                                      │  Warnings 列表     │
│ ● 指令舱 Mk2   3,240 kg   │                                      │                   │
│ ● 储罐·中     1,980 kg    │                                      │                   │
│ ● 化学发动机 M2 420 kg    │                                      │                   │
│ ● 乘员           80 kg    │                                      │                   │
│                           │        ╭─────────────────────────╮    │                   │
│                           │        │ [🔥 点火发射] ━━━━━━ 0% │    │                   │
└───────────────────┴────────┴────────╰─────────────────────────╯────┴───────────────────┘
   左卡 x=24 y=86 w=300            悬浮坞居中 w=620 h=84 y=894       右卡 x=1276 y=86 w=300
```

### 3.2 1600×1000 飞行态

- 顶栏：时钟 `T+00:05.3` + 阶段胶囊（点火中/上升中/发动机关机/已着陆）；暂停按钮高亮为琥珀描边态。
- 左卡变形为 **飞行遥测**：主视觉大数字 `离地高度 42.8 m`、`垂直速度 +21.4 m/s`（30–34px，副标 `clearance_m` / 回退 `altitude_m`）；次要行：总速度、总质量、推进剂进度条（百分比 + kg）、推力、推重比、引擎状态胶囊（工作中=琥珀 / 关机=灰 / 推进剂耗尽=红）、着陆状态。无滚动。
- 右卡：事件 Tab 可在飞行中保持；选中零件仍显示部件详情；未选中显示提示 + warnings。
- 底坞：节流滑杆（渐变填充 + 大滑块 + 百分比）+ 主操作按钮（飞行中引擎工作→“关机”；已关机→“重新点火”，推进剂耗尽时禁用）。
- 一次性提示（“点击「点火发射」开始任务”）在点火后淡出消失。

### 3.3 自适应规则

| 断点 | 边距 | 顶栏高 | 卡片宽 | 坞 | 说明 |
|---|---|---|---|---|---|
| ≥1800（1920×1080） | 24 | 56 | 300 | 620×84 | 与参考一致，上下留白增大，火箭距离按高度比例自适应 |
| 1400–1799（1600×1000） | 24 | 56 | 300 | 620×84 | 参考布局 |
| <1400（1280×720） | 16 | 52 | 280 | 560×76 | 间距降一档；字号大数字 28–30；顶栏按钮图标+短标签；无重叠/裁切 |
| 高度 <800 | 16 | 52 | 280 | 560×76 | 面板 y=78、底边距 16；坞 y=h-16-76 |

垂直方向：卡片 `y = topBarBottom + 12`，`height = root.height - y - bottomMargin`，仅零件列表/事件时间线/详情允许 `Flickable` 滚动。布局由锚点与 `Math.min/max` 计算，无固定硬编码高度。

### 3.4 组件树（`pcw_ui/qml/`）

```
qmldir                 # Theme 单例注册
Theme.qml              # 设计 tokens + 通用格式化/辅助函数 + 角色色
Main.qml               # 根窗口：Scene3D + HUD 层 + 拖放 + 帮助/Toast/提示/加载帘 + 键鼠入口
Scene3D.qml            # View3D、天空/IBL、灯光、ExtendedSceneEnvironment、发射场、火箭、尾焰、粒子、高亮壳、点光
components/
  GlassPanel.qml       # 玻璃面板容器（圆角/描边/内高光/阴影）
  Icon.qml             # 24px 线性矢量图标（Canvas 程序化绘制，无 emoji/字体依赖）
  PillButton.qml       # 通用按钮（primary/prop/ghost/subtle/danger 变体 + hover/pressed/focus/disabled）
  IconButton.qml       # 36px 圆/方图标按钮（顶栏）
  SegmentedControl.qml # 分段控件（时间倍率）与下划线 Tab 复用
  TabBar.qml           # 下划线 Tab（部件/事件）
  ThrottleSlider.qml   # 节流滑杆（渐变填充、大滑块、预设刻度、拖动/滚轮/键盘）
  PrimaryButton.qml    # 琥珀渐变主操作按钮（点火/关机/重新点火）
  PartRow.qml          # 零件列表项
  TelemetryStat.qml    # 遥测次要行（标签 + 值 + 可选进度条）
  EventRow.qml         # 事件时间线项
  ToastStack.qml       # Toast 容器
  TopBar.qml
  VehiclePanel.qml     # 待发：载具摘要 + 零件列表
  TelemetryPanel.qml   # 飞行：遥测
  LeftPanel.qml        # 左卡容器：在待发/飞行面板间 200ms 交叉淡入变形
  InspectorPanel.qml   # 右卡：Tab + 部件详情/引导 + warnings
  EventFeed.qml        # 事件时间线
  FlightDock.qml       # 底部悬浮坞
  HelpPopover.qml      # 帮助弹层（操作指南 + 镜头/特效设置开关）
  DropOverlay.qml      # 拖入文件遮罩
  LoadingVeil.qml      # 重置/导入加载帘
```

---

## 4. 3D 场景设计

### 4.1 坐标系与摆放

- 物理→渲染：沿用 `render/coordinates.py`（render = X 东、Y 上、Z 南；原点为发射点参考球面，火箭原点 = 质心）。
- 火箭局部 Y-up：`local = (body.x, -body.z, body.y)`；零件 `pos_local = (part.pos - com)` 再映射；零件朝向 `R_local = C · R_body(rot) · Cᵀ`（`rot=[w,x,y,z]`，基准为单位四元数，为 0 时按单位处理）。
- 零件视觉包围盒 `size=[dx,dy,dz]`：渲染轴向 `(dx, dz, dy)`（`dz` 轴向长度 → 本地 Y）。
- 旧场景适配：`pos` 取 placement，`com` 由 `PartCatalog` 湿质量加权；`size/name/category` 取 catalog；`role` 由 category 推导。
- 发射台台面高度由数据推导：`padTopY = 初始火箭原点 Y + min(零件中心Y − 高度/2 … 视觉适配器)`，使发动机喷口底缘恰好落在台面（原生约 0.05 m 余隙；旧三件为 −1.26 m）。地面=台面−1.4 m。
- `render=false` 的零件（乘员）不生成 3D 节点、不参与拾取，但保留在列表/信息卡中。

### 4.2 相机（`render/camera.py`）

- 轨道相机：`yaw / pitch / distance / target offset` 目标值 + 当前值，指数阻尼（rate 10–12/s）。
- 默认英雄机位：`yaw ≈ 32°`、`pitch ≈ 8.5°`、FOV 42°；目标 = 火箭几何中心；距离按 `rocketHeight / 0.58 / (2·tan(fov/2))` 计算（受视口宽高比修正：两侧面板占宽 > 38% 时按可见中心宽度再放大距离）。保证火箭占视口高 55–65%，低机位 3/4 视角，位于两侧面板之间。
- 俯仰限制 `[-4°, 82°]`，且相机相机高度不低于 `地面 + 0.45 m`，避免穿地。
- 交互：右键拖拽环绕；中键拖拽平移（沿相机 right/up）；滚轮朝光标焦点缩放（指数）；`F` 聚焦当前选中零件（distance 适配零件尺寸 ×5，最小 3.2 m）/ 无选中聚焦整箭；`H` / 双击 / 顶栏按钮重置英雄机位；`V` 或按钮切换跟随视角（弹簧阻尼延迟，关跟随即锁定世界坐标目标）。
- 点火/飞行震动：`flameLevel` 与推力驱动位移抖动（幅度 ≤ 0.035 m 位置 + 0.25° 俯仰），可设置关闭；截图/证据模式确定性关闭随机（或固定种子）。
- 确定性：`snap()` 令当前值=目标值；截图前强制 `reset_view(snap=True)`。

### 4.3 模型资产（程序化生成 → GLB，入库可重复生成）

生成器：`pcw_ui/assets/generate_assets.py`（numpy + Pillow，自带轻量 GLB 写出器；`python -m pcw_ui.assets.generate_assets` 可重跑，输出 `pcw_ui/assets/meshes/*.glb` 与 `pcw_ui/assets/textures/*.png|hdr`，并写 `manifest.json` 记录尺寸/哈希）。网格特征：旋转体（lathe）细分 48–64 段、法线平滑、边缘倒角/卷边、独立材质分组（glTF primitive/material 分层）。

| 资产 | 对应 def | 尺寸（data-driven，单位 m） | 几何与材质要点 |
|---|---|---|---|
| `capsule_mk2.glb` | `capsule_mk2` | 2.0 × 2.0 × 2.9 | 银白金属返回舱：大底热盾（深灰烧蚀 + 环向防热纹）、锥台舱体（缎面银白，metallic 0.75 / roughness 0.32）、肩部圆顶过渡、3 扇深蓝玻璃侧窗（低粗糙度反光）、舱门凹槽轮廓、4 组 RCS 喷口、桁条/接缝带、顶部对接口环 |
| `fuel_tank_medium.glb` | `fuel_tank_medium` | 2.0 × 2.0 × 3.0–3.6 | 白/银涂装直筒 + 上下椭球穹顶、3 道环向加强环/焊缝、纵向电缆槽与外部管路、橙色识别带 + 青蓝细带、简洁序号标识 `PCW·01`、底部裙/顶部适配环 |
| `engine_chem_m2.glb` | `engine_chem_m2` | ~1.8 × 1.8 × 2.9+ | 上部推力架（深灰结构件 + 螺栓环）、万向节、涡轮泵组（金属亮件 + 管路弯头）、环形歧管、下部大钟形喷管（再生冷却夹层线条、喉部铜色热色 + 收束段、出口卷边、内壁深色耐热合金），emissive 由 QML 点火光叠加 |
| `parachute_canister.glb` | `parachute_canister` | ~0.7 × 0.7 × 0.35 | 小型伞舱：圆柱罐体 + 顶盖 + 两道加强箍 + 分离火工环（橙红细环）+ 提环 |
| `crew_member` | `crew_member` | ~0.4 × 0.4 × 0.9 | 不渲染（`render=false`）；资产工厂返回 None；UI 信息卡展示乘员信息 |
| `capsule_mk1.glb` | `capsule_mk1` | 2.5 × 2.5 × 3.0 | 升级旧件：银白舱体 + 深色热盾 + 橙色识别环 + 小窗（保留原色语义，去掉玩具红锥） |
| `fuel_tank_small.glb` | `fuel_tank_small` | 1.2 × 1.2 × 1.6 | 升级旧件：浅金属筒体 + 橙色识别带 + 穹顶 + 管线 |
| `engine_chem_m.glb` | `engine_chem_m` | 1.0 × 1.0 × 1.4 | 升级旧件：紧凑钟形喷管 + 泵组 + 歧管 |
| `generic_<role>_<size>.glb` | 未知 def / category 兜底 | 按 `size` 动态 | 按 role/category 选择圆柱/盒体/球罐基础形 + 角色色环 + 倒角；永不崩溃、不留空 |
| `adapter_ring.glb` | 视觉过渡件 | 运行时按父/子直径与间隙缩放 | 相邻零件视觉包围盒间隙 > 0.02 m 或直径突变 > 15% 时，在接触面生成深色结构转接环/锥形裙（非拾取） |
| 发射场 | — | 台面 14×14 m、塔高 ~22 m | 八边形混凝土台（倒角边、黄黑警示环、中央导流槽、4 个压紧夹具 + 支撑臂、台面吊环）、左后侧格构塔（4 立柱 + 斜撑 + 3 层平台 + 2 条勤务臂 + 线缆/避雷针）、圆形草地/砂地（噪声贴图 400 m）、远处低山环 1.8 km + 海面平面、天空由 HDR 提供；地面/台面使用 `PrincipledMaterial` 程序化贴图 |

### 4.4 光照、环境与后处理

- `ExtendedSceneEnvironment`：
  - `backgroundMode: SceneEnvironment.SkyBox`，`skyBox: assets/textures/day_sky.hdr`，`lightProbe` 同一 HDR（1k×512 equirect RGBE，程序化：天顶 `#2E6FB7` → 地平 `#C9E2F7`、太阳盘/光晕、暖色地面反射）。
  - `tonemapMode: Filmic`（ACES），`exposure 1.0–1.1`。
  - `glowEnabled`（Bloom）：strength 0.55、intensity 0.55、bloom 0.25、HDR min 0.9 / max 4.0、level Three–Four、quality high。
  - AO(SSAO)：`aoEnabled`，`aoStrength 55`、`aoDistance 1.6`、`aoSoftness 0.6`、`aoDither`。
  - `fxaaEnabled` / MSAA（性能优先选择 FXAA + 适度 AA）；`vignetteEnabled` strength 0.22、radius 0.75；`colorAdjustmentsEnabled`：contrast 1.04、saturation 1.08、brightness 1.0。
  - `fog`：颜色 `#C9E2F7`、密度按深度（near 60 m → far 2500 m），保证近景清晰、远山融进天色。
- 灯光：
  - 太阳 `DirectionalLight`：暖白 `#FFF4E0`，亮度 2.1，俯仰 −42°、方位 −35°，`castsShadow=true`，`shadowFactor 0.55`，`shadowMapQuality High`，`softShadowQuality High`，`shadowMapFar 60 m`。
  - 天光补光 `DirectionalLight`：冷色 `#BDD9FF`，亮度 0.55，无阴影，反向低角度。
  - 发动机 `PointLight`：颜色 `#FF9A3D`，位于喷口下方，`brightness ∝ flameLevel`（0–14），`quadraticFade 1.2`，`linearFade 0.2`，范围 ~14 m；点火瞬间照亮箭体底部与台面。
  - IBL（`lightProbe`）提供金属/玻璃环境反射（冷色天光 + 暖色地面）。

### 4.5 尾焰、粒子与点光参数（`Scene3D.qml`，全部由 `bridge.flameLevel / engineOn / throttle` 驱动）

`flameLevel = clamp(thrust_n / 额定总推力, 0, 1)`（核心事实；关机为 0）。

| 元素 | 参数 |
|---|---|
| 白热内核 | 加法混合 lathe 锥体（内芯半径 0.16·L，长 2.6·L），色 `#FFF7E0 → #FFD27A`，顶点色/贴图渐隐；`opacity = flameLevel` |
| 琥珀外焰 | 外层 lathe 钟形（半径 0.42·L，长 3.6·L），色 `#FFB04A → #FF6A1A`，噪声贴图向下滚动（UV 偏移速度 2.6/s），opacity 0.55·L |
| 青蓝马赫环 | 沿轴向 4–6 个扁椭球/菱形片（间距 0.42·L），加法混合色 `#8FE3FF → #4DA3FF`，随推力脉动（相位交错） |
| 喷口辉光 | 喷口处加法 Sprite（径向渐变贴图），半径 0.55·L，色 `#FFD9A0` |
| 尾迹烟柱 | `Particles3D` SpriteParticle（烟团贴图），从喷口下方持续发射，向下速度 8–14 m/s + 随箭体上升相对拖尾，生命周期 1.6–2.6 s，颜色 `#E8EDF2 → #B9C4CF`，大小 0.5→2.6 m 膨胀，opacity 0.5，仅在 `engineOn && flameLevel>0.02` 时 emitting |
| 地面烟尘 | 台面四周 4 向发射器，`engineOn && 离台高度 < 22 m` 时 emitting，rate ∝ flameLevel，水平速度 2.5–6 m/s，1.2–2.2 s 寿命，灰白到暖灰 |
| 离台扬尘环 | 上升穿过 3–14 m 时短促爆发（`EmitBurst3D` 或 rate 提升），径向贴地扩散环 |
| 点光 / 震动 | 见 4.4；震动幅度 `0.3 + 0.7·flameLevel`，可设置关闭 |
| 冷凝泄压白雾 | 待发态极低概率/低开销（可选，默认关闭以保帧率） |

### 4.6 性能预算（1600×1000，RTX 3050 Laptop）

- 飞行态平均 FPS ≥ 50（目标 58–60），待发态 ≥ 55；UI 逻辑线程（16 ms 定时器）与 3D 渲染解耦。
- 预算拆分：后处理（Glow+AO+FXAA）≤ 5 ms；阴影 2048² ≤ 2 ms；粒子 ≤ 400 活跃；每帧 Python→QML 属性更新仅：相机 8 个 float、火箭位姿 7 个 float、火焰 2 个、高亮 2 个 int + 少量遥测字符串（限频 30 Hz 刷新文本）。
- 冷启动到可交互 ≤ 6 s（子进程握手 + 首帧 + 首次场景构建）；网格资产生成在开发期完成并入库，运行期仅加载 GLB（未知 def 兜底才即时生成并写入 `pcw_ui/assets/cache/`）。

---

## 5. 导入 / 打开流程

```
py -m pcw_ui [path]
   ├─ 无参数 → fixtures/crafts/new.pcwcraft.json 存在? → 原生包（默认“New”）
   │                              └ 不存在 → scenarios/rocket_first_flight.json（旧场景兜底）
   ├─ *.pcwcraft.json / 含 craft+format 的 JSON → CraftPackage.from_dict → 原生载具
   ├─ 旧场景 *.json → CraftPackage.from_scenario_dict（catalog 适配）→ 兼容载具（source.kind="scenario"）
   └─ *.xml → tools/pcwformats.load_craft(path)（只读）→ CraftPackage.from_dict（source.kind="jno-xml"）
                └ pcwformats 缺失 / PcwFormatError → 中文 Toast/模态错误，不崩溃、不自行解析 XML
```

- 顶栏主按钮 **打开载具**：`QFileDialog` 过滤 `载具包 (*.pcwcraft.json)` + `所有支持的载具 (*.json *.xml)`，起始目录 = 上次目录（首次=仓库根或 fixtures/crafts）。
- 次级入口 **导入外部存档（临时桥接）**：菜单/小按钮收纳在“打开载具”右侧的 `…` 弹出菜单（“导入外部存档（临时桥接）…”、“重新载入当前载具”），仅筛选 `.xml`，起始目录 `…/Jundroo/SimpleRockets 2/UserData/CraftDesigns`（存在时），只读；不写回、不保存到该目录。文案中永远把“外部导入 · 临时桥接”作为小标签，不占主视觉。
- 拖放：主窗口 `DropArea` 接受 `file:` URL（`.pcwcraft.json/.json/.xml`），拖入时显示遮罩“释放以打开载具”。
- 打开流程：`controller.open_path(path)` → 解析包（不启动新引擎前先校验）→ 温和停止旧驱动 → 用包内 `scenario` 启动新的 `EngineDriver(document=…)`（generation+1）→ `hello + part_catalog` → 重新加载 `CraftDocument/SceneDescription` → 查询 `craft_analysis` → Toast 摘要：「已打开“New” · 5 个零件 · 3 条提示（可展开）」；`warnings` 在右卡引导区/事件 Tab 顶部可展开查看。
- `Reset`（重置任务）：保持当前载具，`request_reset()` 重启引擎会话，回到待发态，清空事件与选择，可重复飞行。

### 5.1 状态机

```
            ┌──────────── reset / open ────────────┐
            ▼                                       │
        [STANDBY 待发] ──点火(throttle>0 且 engine_active)──▶ [IGNITION 点火]
            ▲                                                   │ 离地且 t_since>1.2s 或 clearance>1.5m
            │                                                   ▼
            │                                              [ASCENT 升空]
            │                                                   │ engine_active=false（节流 0/耗尽）
            │                                                   ▼
            └── reset ──────────────────────────────────── [CUTOFF 关机/滑行] ── landed & 静止 ─▶ [LANDED 已着陆（仍属关机态徽标）]
```

- 阶段由核心事实推导（`engine_active / thrust_n / throttle / clearance_m / landed / tick`），控制器仅做展示状态枚举。
- 切换：TopBar 阶段胶囊、时钟（待命 ↔ `T+mm:ss.s`）、左卡（概览 ↔ 遥测，200 ms 交叉淡入）、底坞主按钮文案/配色（点火发射 ↔ 关机 ↔ 重新点火）、提示条消失、Toast 事件确认。
- 错误：引擎握手失败 → 加载帘错误态 + 重试按钮；运行中通信异常 → 顶栏状态点变红 + Toast，可“重置任务”恢复；导入错误 → 红色 Toast（中文原因）。

---

## 6. 数据展示规则（只读事实）

- **载具摘要**（待发）：来源 `craft_analysis`（`entity, part_count, wet_mass_kg, dry_mass_kg, propellant_kg, propellant_capacity_kg, engine_count, total_thrust_vac_n, isp_vac_s, twr_sea_level, delta_v_vac_m_s`），启动/重置/导入后查询一次并缓存。旧核心不支持时降级：总质量/推进剂取首帧 `derived.mass_kg / resources.propellant`，发动机数取 manifest/catalog，推重比/Δv 显示 `—` 并标注“核心未提供”。
- **飞行遥测**（每帧）：`clearance_m` 优先，缺失回退 `altitude_m`（标签仍为“离地高度”，副注实际来源不影响阅读）；`vertical_speed_m_s / speed_m_s / mass_kg / thrust_n / thrust_to_weight / engine_active / mass_flow_kg_s / landed / resources.propellant`。
- **零件详情**：名称/def/类别/角色来自 `CraftDocument.parts[uid]`；干质量、资源容量来自 catalog；当前质量/推进剂余量按 `state.entities[].assembly.parts[uid]`（同 uid）映射，缺失时回退 catalog × fill（待发初始值）；发动机推力/Isp 来自 catalog engine spec；乘员显示 `crew` 人数与“不渲染外部模型”的说明。
- **事件**：`events` 的 `kind/tick/message/data` 映射中文摘要 + 时间戳（`tick·dt_core`）+ 类别图标色；最多保留 200 条，自动滚到最新。

---

## 7. 验收对照（摘要，详见 `reports/ui_redesign/CHECKLIST.md`）

| 验收项 | 设计保障 |
|---|---|
| 默认启动展示原生 “New” 4 可见件 + 乘员不渲染但可选 | 默认路径 + `CraftPackage` + `render=false` 处理 + 结构断言 |
| 外部桥接入口经 `pcwformats.load_craft` 只读导入 | `CraftPackage.from_file(.xml)` + 导入菜单/拖放 + 中文错误 |
| 首飞基准（点火/节流/离台/高度速度变化/质量推进剂下降/关机归零/重置） | 核心事实驱动 HUD 与特效；证据采集脚本全流程 |
| 视觉达标 | 第 2、4 节；截图 + 像素级观感复核 |
| 交互达标 | uid 全链路、相机、快捷键、Tab、弹层、拖放 |
| 性能 | 后处理预算 + FPS 采样写入 `measurements.json` |
| 测试与回归 | `pcw_ui/tests/**`、`--ui-smoke`、`--evidence-dir`、`legacy_*.png` |
| 文档 | 本文档 + `CHECKLIST.md` + `measurements.*` |

---

## 8. 架构说明与“可替换 UI 层”边界

```
┌────────────────────────────── pcw_ui ──────────────────────────────┐
│ engine/   （协议层，纯 Python，无 Qt）                               │
│   client.py  EngineConnection：pcw/1 JSON-Lines、hello/catalog/query  │
│   driver.py  EngineDriver：实时时钟线程、命令合并、帧回调、craft_analysis│
│   types.py   EngineFrame（与旧版语义一致）                            │
├────────────────────────────────────────────────────────────────────┤
│ model/    （纯 Python，无 Qt；可被任意 UI 技术复用）                    │
│   catalog.py   PartDef / EngineSpec / PartCatalog（核心只读事实）       │
│   package.py   CraftPackage.from_file/from_dict；CraftDocument；       │
│                原生包 / 旧场景适配器；不依赖 Qt、不解析 XML             │
│   visual.py    视觉角色：role、中文名、颜色、形状族（独立于物理目录）      │
│   assembly.py  旧版 placement 文档（仅兼容保留）                        │
├────────────────────────────────────────────────────────────────────┤
│ render/   （3D 后端抽象 + QtQuick3D 实现）                            │
│   scene.py     SceneView 抽象 + ScenePart/SceneDescription/RenderFrame │
│                （全部以 uid 为身份；不出现 Qt 类型）                     │
│   coordinates.py / camera.py / picking.py   纯 Python 数学               │
│   qt_scene.py  QtQuick3D 实现（QQuickView + 桥接属性）                   │
│   assets/      程序化网格/贴图生成器 + 生成产物（GLB/PNG/HDR）            │
├────────────────────────────────────────────────────────────────────┤
│ ui/        Qt 视图模型 / 控制器（唯一把 engine+model+render+QML 接线处）  │
│ qml/       表现层（可整体替换，只通过 bridge / backend / viewport 交互）  │
└────────────────────────────────────────────────────────────────────┘
```

- **替换 UI 技术**（如未来换 Web 渲染 HUD）：只需重写 `ui/` + `qml/`，实现同一 `SceneView` 抽象并消费 `CraftDocument`；`engine/model/render(math)` 不动。
- **替换 3D 后端**（如路径追踪/Unreal）：实现 `SceneView` 同一接口（`load_scene/apply_frame/tick/focus_*/reset_view/toggle_follow/show/close/grab/set_selection`），`ui/` 无感知。
- **未来自研编辑器**：`CraftDocument` 的 `parts[uid]`、`stages`、`bounds/com` 已是编辑态数据模型；编辑器只需在 `model/` 增加写操作与序列化为 `pcw.craft/1`，不触碰核心物理。
- **禁止事项（已守卫）**：`engine/`、`model/` 不 import PySide6/Qt；`pcw_ui` 不出现 JNO XML 解析；3D/遥测不依赖 `source.kind` 或 `source_ref` 分支。

---

## 9. 实现落地与设计对照（v1.1）

### 9.1 运行时 3D 几何：参数化图元形状表（替代运行时加载 GLB）

- **原因**：实测本机 Qt 6.12 的 `QQuick3D` 运行时网格加载器只读取 Qt 自有 `.mesh`（QSSG）二进制，不读取 glTF/GLB（GLB 仅构建期导入工具使用）；`QQuick3DGeometry` 自定义缓冲在该构建下不参与渲染。为了让“任意新 def 都能立即渲染、零外部网格依赖”，3D 表现改为 **纯 Python 参数化形状表 + QML 内置图元**。
- **数据流**：`CraftDocument → scene_builder.SceneDescription（uid 身份，不变）→ render/primitives.py（ScenePart → shapes[]；site_payload → ground/pad/tower）→ RenderBridge.siteJson / partsJson[].shapes / adaptersJson[].shapes → Scene3D.qml Repeater3D + ShapeNode.qml（#Cube/#Cylinder/#Cone/#Sphere/#Rectangle + PrincipledMaterial）`。
- **形状短键**：`k`(box/cyl/cone/sphere/rect)、`p`[x,y,z] m、`r`[rx,ry,rz]°、`s`[sx,sy,sz] m（内置图元为 100 单位，QML `scale = s/100`）、`c` 颜色、`m` 金属度、`ro` 粗糙度、`e` 自发光、`t` 贴图文件名、`ts` 平铺。调色板：`PEARL #E9EEF5`、`STEEL #AEBACB`、`STEEL_DARK #566579`、`GRAPHITE #222C3A`、`COPPER #C07A45`、`BELL #6E5A4B`、`GLASS_DARK #102A40`、`HAZARD_YELLOW #FFB020`。
- **部件分支**（`part_shapes`）：`capsule`（上下球冠 + 筒体 + 舷窗 + 防热裙 + 黑胶带）、`tank`（筒体 + 椭球穹顶 + 黄黑警示带贴图 + 角色色环 + 深色级间套环 + 电缆整流槽 + 铭牌）、`engine`（推力架/级间环 + 泵组 + 铜色管路 + 万向节 + 铜质喉部环 + 钟形喷管 + 深色喉腔，无多余出口圆盘）、`parachute`（黄色伞舱 + 深色箍 + 双安装耳）、`generic`（role/category/size 兜底）。
- **发射场**（`site_payload`）：草地矩形 4200 m（`rect` 绕 X −90°）+ 10 座远山椭球 + 两层混凝土地坪（Ø44 / Ø40 m）；发射台（相对 `padTopY`）：甲板、黄黑警示环、顶面、导流槽与黄条、蓝色安装环与深井、4 个压紧夹具、4 根灯柱、两端挡焰墙；塔架（相对 `groundY`，方位 `towerYawRad`）：4 腿、5 层横梁与 X 斜撑、顶盖、电梯芯、3 层平台、橙色乘员通道臂、脐带臂、2 盏泛光灯、红色航标球、避雷针。
- **高亮壳**：选中/悬停部件以同形状第二份 Repeater 放大（1.02 / 1.008 / 1.02）叠加 `NoLighting + Screen + NoCulling + NeverDepthDraw` 材质：选中色 = 部件角色色、不透明度 0.38；悬停 = 白色、0.14。
- **资产边界**：`assets/meshes/*.glb`、`assets/manifest.json`、`assets/factory.py`、`visual.asset_key_for` 与 `ScenePart.asset_url` 保留（身份/测试/未来后端可替换使用），QML 不再引用它们；`assets/textures/*`（混凝土、警示条、草地、火焰、烟团、天空 HDR、glow）继续被 3D 使用。

### 9.2 环境与光照（实际参数，`Scene3D.qml`）

- `SceneEnvironment`（本 Qt 版本的后处理参数直接位于 SceneEnvironment 上，非 `ExtendedSceneEnvironment`）：`SkyBox + lightProbe = textures/day_sky.hdr`、`TonemapModeFilmic`、`probeExposure 1.12`、`MSAA High`、`aoEnabled`（`aoStrength 55 / aoDistance 1.6 / aoSoftness 0.75 / aoDither / aoSampleRate 2`）、`Fog`（`#C6D9EA`，`density 0.00034`，`depthNear 60 / depthFar 1500`）。**未实现**：Glow/Bloom、Vignette、FXAA、ColorAdjustments（该构建的 SceneEnvironment 未暴露；视觉上以玻璃 HUD 渐变与加法尾焰补偿，实测帧率充裕，见 §9.6）。
- 灯光：太阳 `DirectionalLight`（`#FFF1DC`，亮度 1.42，`euler (-40, 46, 0)`，`castsShadow`，`shadowFactor 48`，`shadowBias 0.03`，`shadowMapFar 110`，`ShadowMapQualityHigh`）+ 冷色天光补光（`#9FC7FF`，0.46）+ 地面暖反弹（`#FFE1BC`，0.24）+ 发动机 `PointLight`（`#FFB266`，`8.0 × flameLevel`，位于喷口下方 1.3 m）。

### 9.3 尾焰与地烟（实际实现，`Scene3D.qml`）

`flameLevel = clamp(thrust_n / 额定总推力, 0, 1)`（熄火为 0）；`flame` 节点随 `bridge.engineOn && flameLevel > 0.01` 显隐，位置 `exhaustX/Y/Z`、朝向随箭体四元数，长度 `plumeLen = (2.5 + 2.3·f) · pulse`，宽度 `w = 1.9 + 0.42·f`，`pulse` 在 0.94–1.06 间 200 ms 循环。

| 层 | 图元 | 颜色 | 不透明度 | 尺寸 |
|---|---|---|---|---|
| 外焰 | `#Cone`（顶点朝上贴喷口） | `#FF7A33` | 0.42·f | 宽 w，长 plumeLen |
| 中焰 | `#Cone` | `#FFB259` | 0.50·f | 宽 0.74w，长 0.82·plumeLen |
| 白热内芯 | `#Cone` | `#FFF2D8` | 0.85·f | 宽 0.40w，长 0.62·plumeLen |
| 喷口光团 | `#Sphere` | `#FFE4B0` | 0.55·f | 宽 0.34w，高 0.20w |

三层均为 `NoLighting + Screen + NeverDepthDraw`，默认背面剔除（避免双面叠加出的线框感）。

**地烟**（`groundSmoke`，替代 `ParticleSystem3D`）：22 个无光球体烟团，`ready` 常驻动画并按 `smokeActive = ready && engineOn && f > 0.02 && (rocketY − padTopY) < 26` 由材质不透明度门控；每个烟团 `SequentialAnimation(Infinite)` 周期 2700 ms、起始偏移 `index × 125 ms`，从半径 3.6–5.25 m、高度 1.5–3.6 m、Ø2.2 m 扩散到半径 8.2–11.8 m、高度 5.8–8.8 m、Ø5.2–7.0 m，同时 `fade` 0→0.85（160 ms）→0（2540 ms）；材质 `NoLighting`，双色 `#FFFFFF / #E8EFF8`，峰值不透明度约 0.8。该实现不依赖粒子子系统，帧率与截图完全确定。**未实现**：升空尾迹烟柱、离台扬尘环、马赫环。（`textures/smoke_puff.png` 与 `flame.png` 仍随资产生成，留作未来增强。）

### 9.4 相机与布局（实际参数）

- `OrbitCamera`：默认英雄机位 `yaw 32°`、`pitch 10.5°`、`FOV 42°`、距离 ≈ 21.7 m（原生 New 9.65 m 高）；`zoom(steps)` 正值拉近（`0.86^steps`）；`reset(snap)`、`focus`、`follow`、`shake` 均按设计实现。
- `layout_metrics(w,h)`（`qt_scene.py`，QML `metrics` 同源）：窄屏（宽<1400 或高<800）`edge16 / panelW280 / topbarH52 / dockH76 / dockBottom16 / dockW560`；否则 `edge24 / panelW300 / topbarH56 / dockH84 / dockBottom22 / dockW620`；`panelY = edge+topbarH+10`、`insetLeft = edge+panelW+12`、`insetTop = edge+topbarH+12`、`insetBottom = dockBottom+dockH+14`。
- `HelpPopover`：卡片 `min(600, h−56)` 高、两列 `ShortcutRow` 30 px、列间距 6 px、`KeyCap` 22 px，保证 1600×1000 与 1280×720 下不溢出、不遮挡底栏。
- `FlightDock`：仅保留主操作按钮 + 节流滑杆（移除了待发提示气泡，避免文字透过玻璃残影）；`TopBar` tooltip 标注快捷键 `0 / R / H`。

### 9.5 导入流程、状态机与数据展示（实现补记）

- `CraftPackage.from_file`：原生包 `source_kind = "native"`（来源标签「原生载具」）；旧场景 `source_kind = "scenario"`（「兼容场景」）；外部 `.xml` 仅经 `tools/pcwformats.load_craft` 只读桥接，`source_kind = "jno-xml"`（「外部导入 · 临时桥接」），载入 Toast 明确“只读载入，不会回写原文件”。
- 阶段机（`ui/controller.py`）：核心在台上待机也持续 tick，因此**不能以 `tick>0` 判断已点火**；控制器以 `_ignited`（遇到 `EngineIgnition / Ignition / EngineStart` 事件或遥测 `engine_on` 置真；重置 / 新 generation 首帧置假）区分“待机待发（standby）”与“关机滑行（cutoff）”；`engine_on` 时按 `landed → landed`、`_max_clearance_seen > 0.25 → ascent`、否则 `ignition`；落地且曾 > 0.5 m 记 `landed`。
- 顶栏规格行：`{format} · {N} 件[ · S 级] · 湿重 {massText} kg`；窗口标题 `PCWEngine — {label}`。
- 摘要 `craft_analysis` 优先；旧核心缺失时 `_refresh_summary` 走本地估算（标注“本地估算（核心未提供 craft_analysis）”，单测覆盖）。

### 9.6 测试、验收命令与实测结果

| 命令 | 作用 | 最近结果 |
|---|---|---|
| `py -m pcw_ui` | 交互模式（默认载具 `fixtures/crafts/new.pcwcraft.json`，缺失回退旧场景） | — |
| `py -m pcw_ui --ui-smoke --screenshot P` | 自动化冒烟（JSON 摘要，退出码 0/1） | `ok: true`；冷启动 0.93–1.0 s；0 条 Qt/QML 消息；待发 FPS 107–140（多次运行） |
| `py -m pcw_ui --evidence-dir reports/ui_redesign` | 脚本化首飞 + 截图 + `measurements.md/json` | `ok: true`（37/37 项检查 PASS） |
| `py -m pytest pcw_ui/tests -q` | 单测（模型 / 图元 / 相机拾取 / 布局 / 驱动 / UI 冒烟 / 外部桥接） | **18 passed** |
| `py -m pcw_ui.smoke` | 旧的无头场景验收工具（保留兼容） | 通过 |

- 自动化模式在创建任何 Qt 对象前设置 `QT_ENABLE_HIGHDPI_SCALING=0`，确保截图像素尺寸确定；`QApplication` 来自 `QtWidgets`（支持文件对话框与 QQuickView）。
- `--evidence-dir` 流程：`01_prelaunch` → 选中储罐 `02_part_selected` → 点火 `03_ignition` → 离台 `04_liftoff` → 飞行 HUD `05_flight_hud` → 帮助 `06_help` → `07_layout_1280x720` → `08_layout_1920x1080`（大于桌面工作区时临时 `FramelessWindowHint` 以取得真实 1920×1080 表面）→ 节流归零/关机检查（`09_after_cutoff.png`）→ 重置检查（`10_after_reset.png`）→ 旧场景回归（`legacy_first_flight.png`、`legacy_ignition.png`）。截图保存由 `QtSceneView.grab(path)` 完成（返回 QImage 并写盘）。
- 性能（1600×1000，DPR 1.0，本机）：飞行段逐 0.8 s 窗口采样均值 ≈ 105–120 FPS（目标 ≥ 50）；p95 帧时 ≈ 14 ms；冷启动（UiController 构造 → 首帧到达）≈ 1.0 s（目标 ≤ 6 s）。详细数值见 `reports/ui_redesign/measurements.md`。
- 测试文件：`pcw_ui/tests/conftest.py`、`test_model_and_render_math.py`（默认包选择、原生/旧场景加载、同 def 双实例 uid 区分、非法包拒绝、视觉层兜底、布局断点、场景构建、相机投影/拾取、图元形状表、无 craft_analysis 降级）、`test_engine.py`（旧场景驱动：暂停→节流→关机→重置；原生包驱动）、`test_ui_smoke.py`（`--ui-smoke` 全字段与截图尺寸断言）。

### 9.7 已知边界与后续演进

- 未实现 Glow/Vignette/FXAA（Qt 构建限制）与尾迹烟柱/马赫环；天空 HDR 较平淡；草地贴图在 100 m 以上高度可见拉伸。均不影响验收项。
- `SceneView` 抽象保持不变：若未来 Qt 构建支持 `.mesh`/glTF 运行时加载或改用其他 3D 后端，只需替换 `render/qt_scene.py` 与 `qml/Scene3D.qml` 的图元实例化方式，`primitives.py` 可继续作为生成“形状意图”的数据源，`ui/` 与 `model/` 无需改动。
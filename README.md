# CATS Blender 插件 · ChatGPT 维护版

这个分支维护 Blender 5.2 的兼容版本和 Blender 5.3 的传统插件安装。

- Blender 源码在 `cats/`。
- Unity 静态 Humanoid 导出的导入脚本在 `unity/Editor/`。复制到 Unity 工程的 `Assets/Editor/` 后，将 FBX 和同名 `.cats-humanoid.json` 一起导入。
- SAFE 保留原控制器。SIMPLE 精简辅助骨并融合对应权重。顶点和面数量变化类选项默认关闭。
- VRM 依赖独立的 VRM 扩展。MMD 导入依赖 MMD Tools。

### 按用途修复

在「修复范围」选择以下模式，再点击「修复模型」。

| 模式 | 工作流程 |
| --- | --- |
| VRChat 修复 | 修复材质与缺失的蒙皮绑定。使用「导出 VRChat FBX」导出当前角色的可见网格和静态 Humanoid 骨架。将 FBX 与同名映射文件一起导入 Unity，用 SDK 检查角色。 |
| VRM 修复 | 启用 VRM Add-on for Blender 后，补齐有依据的人形映射。保持原 VRM 版本、表情和现有物理，复核模型元数据后通过 VRM 扩展导出。 |
| 动画修复 | 根据已有权重补回缺失的 Armature 修改器。保留原骨名、骨骼层级、静置轴、控制器和动作数据。 |

三个模式保留现有骨骼与网格拓扑。需要主动精简骨骼时，可选择「简单骨架」。

### 权重、VRM 与 PMX 物理

- SIMPLE 将辅助骨的权重转移到保留骨。目标骨的权重超出 Blender 可存储范围时，按同一比例缩放该顶点的变形组，保留各骨骼的相对占比。
- 先启用 VRM Add-on for Blender，再选中骨架，点击 CATS 的「配置 VRM 人形」。核对人形映射与模型元数据后，使用 VRM 扩展导出。导出 VRM 1.0 时，可在高级选项里选择保留每个顶点超过四个骨骼影响。
- CATS 默认导入 PMX 的网格、骨架和形态键。需要刚体和关节时，可从 MMD Tools 导入并启用 Physics。SAFE、SIMPLE、启用保骨的 FULL、ARMATURE、WEIGHTS、MATERIALS 会保留场景里这个模型已有的 MMD 物理。未启用保骨的 FULL、CLEANUP，以及开启「删除刚体和关节」的 CUSTOM 会清理当前模型的刚体和关节。VRM 扩展可从已导入并保留的 MMD 物理推导 VRM 1.0 Spring Bones，导出前可在 VRM 面板核对。

# CATS Blender 插件 · ChatGPT 维护版

这个分支维护 Blender 5.2 的兼容版本和 Blender 5.3 的传统插件安装。

- Blender 源码在 `cats/`。
- Unity 静态 Humanoid 导出的导入脚本在 `unity/Editor/`。复制到 Unity 工程的 `Assets/Editor/` 后，将 FBX 和同名 `.cats-humanoid.json` 一起导入。
- SAFE 保留原控制器。SIMPLE 精简辅助骨并融合对应权重。顶点和面数量变化类选项默认关闭。
- VRM 依赖独立的 VRM 扩展。MMD 导入依赖 MMD Tools。

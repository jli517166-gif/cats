# 与上游 CATS 的关系

本仓库是 [CATS Blender Plugin](https://github.com/GiveMeAllYourCats/cats-blender-plugin)（MIT）的
**Blender 5.2 LTS 分支**。上游多年未针对 Blender 4.x/5.x 更新，本分支的目标是让整套"导入 → 修复 →
优化 → 导出 VRChat 模型"的流程在 5.2 上继续可用。

## 许可与署名

* CATS 本体：MIT，`LICENSE` 原样保留，作者署名保留在 `__init__.py` 与 `NOTICE`。
* 内置 `extern_tools/mmd_tools_local`：来自 blender_mmd_tools，**GPL-3.0-or-later**（见 `NOTICE`）。
  分发时必须一并提供其源码（本仓库即是源码分发）。
* 内置 `extern_tools/google_trans_new` 1.1.9：MIT（见 `NOTICE`）。
* `blender_manifest.toml` 的 `license` 字段同时列出 MIT 与 GPL-3.0-or-later。

## 相对上游的改动（需要长期维护的部分）

| 领域 | 改动 | 位置 |
|---|---|---|
| Blender 5.x 兼容 | `blend_method` 已只读 → 用 `surface_render_method`；着色枚举探测；`PoseBone.drivers` 访问方式；形态键排序性能 | `tools/compat.py` |
| 结构分层 | `common.py` 按域拆分为命名/材质/权重/骨骼/贴图 五个模块 | `tools/common_*.py` |
| 骨骼层级 | 腰部中间骨（MMD 上半身1）保留在链条中且首尾相接；孪生骨重挂；辅助骨按权重重心/主轴定向 | `tools/armature.py`、`tools/common_bones.py` |
| 材质 | 重建为"导出安全图"（单一 Principled → 唯一输出）；透明 vs 高光判据 | `tools/common_materials.py` |
| 几何 | 叠加面/阴影面清理**默认关闭**（`scene.repair_mmd_geometry_cleanup = True` 开启） | `tools/common.py` |
| 打包 | `pack_release.py` 统一产出传统包与扩展包；扩展包必须"manifest + 载荷在 zip 根" | `pack_release.py`、`build.ps1` |

## 如何吸收上游修复

```bash
git remote add upstream https://github.com/GiveMeAllYourCats/cats-blender-plugin.git
git fetch upstream
git cherry-pick <commit>      # 逐个挑，不要整分支合并
```
挑选后必须跑回归（见 `CONTRIBUTING.md`）；与上表冲突的文件以本分支的结构为准。

# 贡献指南

## 构建

```powershell
& .\build.ps1 -Version 5.0.0            # 产出两个包 + SHA256SUMS，并同步到交付目录
& .\build.ps1 -Version 5.0.0 -NoDelivery # 只产出到 dist\
```
`build.ps1` 只做校验，真正的打包在 `pack_release.py`（唯一实现，避免两条打包路径走偏）。

**两条布局铁律**（踩过坑）：

* 传统包：所有文件必须在 `cats/` 目录内（"Install from File" 依赖它）；
* 扩展包：`blender_manifest.toml` **与模块文件都在 zip 根目录** —— Blender 会自己创建
  `<manifest id>/` 目录，若你自己套一层同名目录，安装后报
  `module loaded with no associated file, __path__=NamespacePath(...)` 而无法加载。

## 测试

```powershell
# 无私有模型的完整回归：语法、兼容层、70 格合成矩阵、导出往返
& .\tests\run_all.ps1

# 加一组真实模型批次
& .\tests\run_all.ps1 -RealModelList .\tests\models_pmx.txt

# 96 个算子扫描（需要可用的真实模型测试环境）
& .\tests\drive_fulltest.ps1 -Model mmd -MaxRuns 40
```
改动必须提供：矩阵 70/70、批次 0 PROBLEM、扫描 0 EXCEPTION。

报告缺陷时请使用 Issue 模板，必须附 Blender 完整版本、模型格式、最小复现步骤和系统控制台完整日志。

## 代码约定

* 新函数写 docstring 说明**为什么**这样做；启发式规则集中在一处，别散落。
* 禁止用裸 `except:`；禁止用放宽审计判据的方式让测试通过（审计是裁判，只能修误判并写明理由）。
* **任何改变几何的功能默认关闭**（现有开关：`scene.repair_mmd_geometry_cleanup`）。
* 涉及 Blender API 版本差异时改 `tools/compat.py`，不要散落在业务代码里。
* 一次提交只做一件事：重构与功能修改不要混在一起。
* 版本号遵循 `VERSIONING.md`；不要在普通功能提交中提前创建发布标签。

## 新增骨骼命名支持

向 `tools/armature_bones.py` 的 `bone_rename['<标准名>']` 列表加条目即可，侧向占位符用
`\Left`（Left/Right）与 `\L`（L/R）。加完请跑一个含该骨架的模型验证命名与权重都跟着走。

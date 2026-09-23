# 版本策略

本分支采用语义化版本 `MAJOR.MINOR.PATCH`，发布标签为 `vMAJOR.MINOR.PATCH-blender52`，安装包名保持
`cats-blender-plugin-MAJOR.MINOR-blender52.zip` 与 `cats-blender-plugin-MAJOR.MINOR-extension.zip`。

* **MAJOR**：移除或改变现有工作流、文件格式或 Python API，导致用户必须迁移；支持的 Blender LTS
  主版本发生不兼容切换时也递增。
* **MINOR**：向后兼容的新功能、新导入/导出能力或可选优化。涉及几何变化的功能必须默认关闭。
* **PATCH**：向后兼容的缺陷、性能、兼容层、文档和打包修复，不改变已有默认行为。

预发布版本使用 `-alpha.N`、`-beta.N`、`-rc.N`；正式包不得带预发布标识。每次发布必须同步更新
`build_gpt/cats/__init__.py`、`build_gpt/cats/blender_manifest.toml`、`CHANGELOG.md`，运行
`tests/run_all.ps1`，并核对两个 zip 与 `SHA256SUMS.txt`。只有正式发布提交才创建带注释标签。

上游 cherry-pick 的版本号按它对本分支公开行为的影响决定，而不是照搬上游版本号。


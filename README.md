# CATS 5.0.0 — Blender 5.2 LTS 分支

这是本仓库当前主要维护版本：**Fork of CATS for Blender 5.2 LTS**。仅支持并验证 Blender 5.2 LTS。

> 旧的 Blender 4.1 / CATS 4.0.0 包已归档到
> [`legacy-blender4`](https://github.com/jli517166-gif/cats/tree/legacy-blender4) 分支，不再作为默认下载。

## 下载

请从 [v5.0.0-blender52 Release](https://github.com/jli517166-gif/cats/releases/tag/v5.0.0-blender52) 下载：

| 安装方式 | 文件 | SHA256 |
|---|---|---|
| 传统 Add-on | `cats-blender-plugin-5.0-blender52.zip` | `2b2fa65851f0f34c077b770317a9e77d8bc6e72463f25b841f9bf7169ea594ef` |
| Blender Extension | `cats-blender-plugin-5.0-extension.zip` | `06ab31448e1a243f9cebcc3d1d78dfc29356d3c1441a908b046a06ff195130db` |

Release 同时提供 `SHA256SUMS.txt`。不要下载仓库自动生成的 “Source code” 压缩包来代替安装包。

## 安装

### 传统 Add-on

将传统包内的 `cats` 目录复制到：

```text
%APPDATA%\Blender Foundation\Blender\5.2\scripts\addons\cats
```

然后在 Blender 5.2 LTS 的“编辑 → 偏好设置 → 插件”中启用 CATS。

### Blender Extension

在“编辑 → 偏好设置 → 获取扩展”右上角菜单选择“从磁盘安装”，选择
`cats-blender-plugin-5.0-extension.zip`。

## 快速流程

**导入 → 修复 → 减面 → 烘焙 → 导出**

完整安装与使用说明见 [插件 README](build_gpt/cats/README.md)，版本改动见
[CHANGELOG](build_gpt/cats/CHANGELOG.md)，限制与注意事项见
[KNOWN_ISSUES](build_gpt/cats/KNOWN_ISSUES.md)。

## 验证状态

- 合成修复矩阵：70/70 OK
- 真实 PMX 批次：25/25，0 PROBLEM，0 Traceback
- 算子扫描：0 EXCEPTION
- 传统包与扩展包：各 148 个唯一文件条目，0 `__pycache__`
- Plum 922 形态键模型：首修 10.197s，复修 5.196s

测试入口和可复制命令见 [tests/README.md](tests/README.md)。

## 许可与上游

保留 CATS 的 MIT 许可证与原作者署名；内置第三方组件的来源和许可见
[`build_gpt/cats/NOTICE`](build_gpt/cats/NOTICE)。与上游的维护策略见 [UPSTREAM.md](UPSTREAM.md)。

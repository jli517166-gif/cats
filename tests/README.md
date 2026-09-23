# CATS Blender 5.2 回归测试

本目录保存 CATS Blender 5.2 LTS 分支的可维护回归入口。插件唯一真源为
`build_gpt/cats`；执行 Blender 测试前，应将它复制到
`work/harness/addons/cats`，并把 `BLENDER_USER_SCRIPTS` 指向 `work/harness`。
测试输出统一写入被 `.gitignore` 排除的 `work/out`。

## 脚本用途

| 脚本 | 用途 | 样本要求 | 可仅用合成模型 |
| --- | --- | --- | --- |
| `drive_matrix.ps1` | 按修复范围、保留开关和模型类型驱动 `matrix_fix.py`，每格输出结构审计结果。 | `synthetic` 模式需要预先生成的 `work/out/fulltest_synthetic.blend`；真实模型模式接受一个本地模型路径。 | 是 |
| `drive_batch.ps1` | 从 `模式|路径` 清单逐个运行完整修复审计，记录耗时、缺失样本和结果。 | PMX/FBX/BLEND 等真实样本清单；私有模型不入仓。 | 否 |
| `drive_fulltest.ps1` | 分段驱动算子扫描并从进度文件续跑。当前仍调用历史审计依赖 `work/tests/fulltest.py`。 | `synthetic` 可用生成模型；`mmd` 等模式需要相应本地样本/场景。 | 部分 |
| `matrix_fix.py` | 修复模型并审计根骨、腰部链、手指、悬空骨、姿态、权重、死组和标准骨。它是裁判，不得为通过测试而放宽。 | 接受 `open` 场景或插件可导入的真实模型。 | 是 |
| `code_quality.py` | 对 `build_gpt/cats` 做语法、AST、重复定义、未使用导入和基础卫生扫描。 | 无模型。 | 是 |
| `toggle_matrix.py` | 对合并、减面、清理、眼球、口型等开关逐项运行并打印前后指标。 | 需要含骨架、网格和相关形态键的真实模型。 | 否 |
| `stress_test.py` | 对大型模型连续执行导入、首修、复修和姿态往返，记录耗时及规模。 | 需要压力模型；922 形态键 FBX 为主要样本。 | 否 |
| `export_roundtrip.py` | 修复后导出 GLB，并解析 GLB JSON，核对贴图、材质、透明和网格是否进入外部格式。 | 需要带贴图材质的真实模型。 | 否 |
| `create_synthetic_fixture.py` | 生成确定性的骨架、网格、材质与形态键场景，供矩阵和 CI 使用。 | 无外部样本。 | 是 |
| `run_all.ps1` | 一条命令执行语法检查、70 格合成矩阵、可选真实模型批次和 GLB 导出往返，并给出 PASS/FAIL 汇总。 | 默认不需要私有模型；可传 `-RealModelList` 和 `-ExportModel`。 | 是 |
| `compat_smoke.py` | 在 Blender 内验证材质透明 API、Principled 插槽别名、形态键移动和 PoseBone 驱动访问。 | 无外部样本。 | 是 |
| `model_signature.py` | 在修复前后记录对象、骨骼、顶点、材质槽和形态键数量，用于纯重构前后一致性比较。 | 合成场景或真实模型。 | 是 |
| `performance_probe.py` | 记录导入、首修、同场景复修耗时，并单独计时每个网格的形态键排序。 | 大型真实模型。 | 否 |

## 样本与可复现性

仓库不提交用户模型。真实模型清单通过参数传入，缺失路径必须报告为
`MISSING`，不能视为通过。CI 只运行无需私有模型的语法/代码质量检查与合成模型矩阵；
真实模型批次、压力和导出往返由维护者在本机运行。

合成模型可以覆盖修复范围、骨骼层级、权重和大部分算子返回值，但不能代替真实模型的
材质观感、透明贴图、外部查看器显示或 922 形态键性能测试。

本机或 CI 的无私有模型入口：

```powershell
.\tests\run_all.ps1
```

加入真实模型批次与真实材质导出：

```powershell
.\tests\run_all.ps1 -RealModelList .\work\tests\models_pmx.txt -ExportModel 'D:\path\avatar.fbx'
```

复制真源到隔离测试目录后，对单个大型模型测量导入、首修和同场景复修：

```powershell
$env:BLENDER_USER_SCRIPTS = "$PWD\work\harness"
$env:PYTHONUNBUFFERED = '1'
New-Item -ItemType Directory -Force .\work\harness\addons, .\work\out | Out-Null
Remove-Item -Recurse -Force .\work\harness\addons\cats -ErrorAction SilentlyContinue
Copy-Item -Recurse -Force .\build_gpt\cats .\work\harness\addons\cats
& 'D:\blender\5.2\blender.exe' -b --factory-startup `
  --python .\tests\performance_probe.py -- `
  'D:\path\model.fbx' '.\work\out\performance.json'
Get-Content .\work\out\performance.json -Raw
```

输出 JSON 同时包含导入/修复前后骨骼、顶点、材质、形态键数量，以及每次形态键排序的
`already_ordered`、`needed_steps` 和耗时。运行前必须确保 `work\harness\addons\cats` 是本次待测真源。

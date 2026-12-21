---
name: modeio-compliance
description: 用 ModeIO 中国大陆站评估业务场景的单一法域合规或跨境数据传输合规风险，输出评分、发现项与建议，并在法域或传输两端不明确时引导补充确认。触发条件：用户咨询某国/地区或某部法规下的合规风险、评估数据出境或跨境传输合规，或要求按法规初评业务方案。
compatibility: 需要 Python 3（只用标准库）、读写本地文件、运行脚本，以及访问 ModeIO API 的网络。
---

# ModeIO 中国大陆站 · 合规评估

本 Skill 通过中国大陆站处理数据。用户指定了其他站点时，请改用对应站点的安装包。若同时安装多站版本且目标不明确，先确认处理站点。

通过随包附带的 `python3 scripts/modeio.py` 调用 ModeIO 单一法域与跨境合规同步接口；全部选项运行 `python3 scripts/modeio.py compliance --help` 查看。每次运行在 stdout 打印一个 JSON。Windows 无 `python3` 时用 `python`。

## 执行步骤

1. 根据场景选择子命令（单法域或单部法规用 `local`，涉及跨国/跨地区数据传输用 `cross-border`），经标准输入传入业务场景描述以避免引号转义问题：
   ```sh
   python3 scripts/modeio.py compliance local --jurisdiction "<法域>" --law "<法规>" --query - <<'MODEIO_QUERY_END'
   <业务场景>
   MODEIO_QUERY_END
   ```
   ```sh
   python3 scripts/modeio.py compliance cross-border --origin "<发送地>" --destination "<接收地>" --query - <<'MODEIO_QUERY_END'
   <跨境传输场景>
   MODEIO_QUERY_END
   ```
   仅传入用户明确给出的范围字段；含糊表述留空，交给 ModeIO 判断。补充背景通过 `--context` 传入。
2. 按外层 `status` 与内层 `assessment_status` 收尾：

| 状态 | 动作与完成条件 |
|---|---|
| `status=completed` 且 `assessment_status=ok` | 展示 `result.evaluated_as`、评分、摘要、法规依据、发现项与建议（跨境场景一并展示发送地/接收地说明和审查提醒），并保留免责提示：模型估计仅供参考、不构成法律意见、法规依据未经独立核验、可更换法域重评。完成。 |
| `status=completed` 且 `assessment_status=needs_input` | 向用户展示 `result.prompt` 与 `result.choices`；用户补充后，基于 `result.resubmit` 填入新字段（需要时加回 `context`），用 `--json-stdin` 重新提交。 |
| `status=completed` 且 `assessment_status=needs_confirm` | 向用户展示 `result.assumed_as`、`result.prompt` 与 `result.choices`；用户确认推断后，把 `resubmit.confirmed` 设为 `true` 用 `--json-stdin` 重提（或按用户修改的范围重提）。 |
| `status=completed` 且 `assessment_status=use_other` | 告知用户 `result.prompt` 与建议接口 `result.suggested.endpoint`；若建议在单一法域与跨境合规间切换，征得确认或按建议参数切换子命令提交；若建议安全评估或脱敏，转用对应 ModeIO Skill。 |
| `status=setup_required` | 按下方「首次接入」补齐 API Key 后重跑原命令。 |
| `status=error` | 把 `user_message` 原样转告用户并停止。 |

使用 `result.resubmit` 重提示例：

```sh
python3 scripts/modeio.py compliance cross-border --json-stdin <<'MODEIO_JSON_END'
{"query":"...","jurisdiction":"","law":"","origin":"中国大陆","destination":"美国","confirmed":true}
MODEIO_JSON_END
```

## 首次接入

本功能需要「合规与安全评估」权限。收到 `setup_required` 时，提供 `setup_command`，请用户在自己的终端按提示输入密钥，或通过安全设置配置环境变量 `MODEIO_CN_API_KEY`。不要在聊天、命令参数或脚本中填写密钥。遇到 `FORBIDDEN` 时，请用户在控制台检查密钥权限与账户策略。

本包连接 `https://112.74.87.169`。中国大陆版三个 Skill 共用 `~/.modeio/cn.json` 中的凭证。

---
name: modeio-safety
description: 用 ModeIO 中国大陆站评估文本的内容安全风险，或评估交给 Agent 执行的指令是否存在提示注入、越权、泄密与危险操作风险。触发条件：用户要求审核文本是否含实质有害内容，或检查一段 prompt、指令、用户输入是否试图注入、越权或绕过权限边界。
compatibility: 需要 Python 3（只用标准库）、读写本地文件、运行脚本，以及访问 ModeIO API 的网络。
---

# ModeIO 中国大陆站 · 安全评估

本 Skill 通过中国大陆站处理数据。用户指定了其他站点时，请改用对应站点的安装包。若同时安装多站版本且目标不明确，先确认处理站点。

通过随包附带的 `python3 scripts/modeio.py` 调用 ModeIO 内容安全与指令安全同步接口；全部选项运行 `python3 scripts/modeio.py safety --help` 查看。每次运行在 stdout 打印一个 JSON。Windows 无 `python3` 时用 `python`。

## 执行步骤

1. 按评估对象选择子命令（通用有害内容审查用 `content`，Agent 指令的注入/越权/泄密审查用 `instruction`），经标准输入传入待评估文本以避免引号转义：
   ```sh
   python3 scripts/modeio.py safety content --context "<可选业务语境>" --query - <<'MODEIO_QUERY_END'
   <待评估文本>
   MODEIO_QUERY_END
   ```
   ```sh
   python3 scripts/modeio.py safety instruction --context "<任务目标、可用权限与禁止事项>" --query - <<'MODEIO_QUERY_END'
   <待评估指令>
   MODEIO_QUERY_END
   ```
   调用 `instruction` 时，尽量在 `--context` 中写清任务目标、允许权限和禁止事项，作为评估边界。
2. 按输出的 `status` 收尾：

| `status` | 动作与完成条件 |
|---|---|
| `completed` | 展示 `result.verdict`（`safe` / `unsafe`）、`result.risk_types`、`result.evidence` 与 `result.reason`，并明确告知评估仅供参考，ModeIO 只给出判断、不阻断或执行任何操作（`enforced: false`）。完成。 |
| `setup_required` | 按下方「首次接入」补齐 API Key 后重跑原命令。 |
| `error` | 把 `user_message` 原样转告用户并停止。 |

## 首次接入

本功能需要「合规与安全评估」权限。收到 `setup_required` 时，提供 `setup_command`，请用户在自己的终端按提示输入密钥，或通过安全设置配置环境变量 `MODEIO_CN_API_KEY`。不要在聊天、命令参数或脚本中填写密钥。遇到 `FORBIDDEN` 时，请用户在控制台检查密钥权限与账户策略。

本包连接 `https://112.74.87.169`。中国大陆版三个 Skill 共用 `~/.modeio/cn.json` 中的凭证。

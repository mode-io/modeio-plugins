---
name: modeio-redaction
description: 用 ModeIO 不可逆脱敏本地文件（.txt、.md、.docx、.pptx、.pdf、图片、.csv、.xlsx）或粘贴文字中的个人与敏感信息，生成可外发副本。触发条件：用户要求脱敏、去标识化、遮盖敏感信息，或外发共享前清理文档中的个人数据。
compatibility: 需要 Python 3（只用标准库）、读写本地文件、运行脚本，以及访问 ModeIO API 的网络。
---

# ModeIO 脱敏

通过随包附带的 `python3 scripts/modeio.py` 完成提交、等待、保存副本和首次凭证配置；全部选项运行 `python3 scripts/modeio.py redact --help` 查看。每次运行在 stdout 打印一个 JSON：`status` 决定下一步，`user_message` 转告用户。Windows 无 `python3` 时用 `python`。

## 执行步骤

1. 按输入形态运行脚本（命令超时至少给 120 秒）：
   - 本地文件：`python3 scripts/modeio.py redact <文件路径>`。省略 `--output-format` 时按文件类型使用默认输出（Word/PPT/PDF/Excel 为 Markdown，图片为涂黑图片，CSV 为 CSV，`.txt`/`.md` 为同类型文字）；需要指定时可加 `--output-format pdf|markdown|image|csv|xlsx`。
   - 粘贴文字（经标准输入传入，原文不落盘）：
     ```sh
     python3 scripts/modeio.py redact - <<'MODEIO_TEXT_END'
     <文字>
     MODEIO_TEXT_END
     ```
2. 按输出的 `status` 收尾：

| `status` | 动作与完成条件 |
|---|---|
| `completed` | 把 `user_message` 转告用户；存在 `redacted_text` 时原样交付，否则交付 `output_path`。完成。 |
| `pending` | 运行输出里的 `resume_command` 续取同一任务，不重新提交。连续三次仍为 `pending` 时，向用户回报 `job_id` 并询问是否继续等待。 |
| `setup_required` | 按下方「首次接入」补齐 API Key，随后运行 `resume_command`（若存在）或重新运行原命令。 |
| `error` | 把 `user_message` 原样转告用户并停止，由用户决定下一步；若带 `resume_command`，提醒用户续取而非重提。 |

## 首次接入

API Key 默认不经过对话。收到 `setup_required` 时，把 `user_message` 连同 `setup_command` 原样交给用户在其终端运行（或设置环境变量 `MODEIO_API_KEY`）。

只有用户没有终端或明确选择在对话里提供 Key 时，先用一句话告知该 Key 会留在本次对话记录中、之后可在控制台「API Keys」页面换新，再经标准输入保存，并在回复中只确认已保存、不复述 Key：

```sh
printf '%s' '<API Key>' | python3 scripts/modeio.py setup --key-stdin
```

凭证保存在 `~/.modeio/credentials.json`，与 ModeIO 其他 Skill 共用。

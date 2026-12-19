---
name: modeio-redaction
description: 用 ModeIO 检测或脱敏本地文件（.txt、.md、.docx、.pptx、.pdf、图片、.csv、.xlsx）或粘贴文字中的个人与敏感信息，返回检测位置或脱敏副本。触发条件：用户要求定位敏感信息、脱敏、去标识化、遮盖敏感信息，或外发共享前清理文档中的个人数据。
compatibility: 需要 Python 3（只用标准库）、读写本地文件、运行脚本，以及访问 ModeIO API 的网络。
---

# ModeIO 脱敏

通过随包附带的 `python3 scripts/modeio.py` 完成提交、等待、保存副本和首次凭证配置；全部选项运行 `python3 scripts/modeio.py redact --help` 查看。每次运行在 stdout 打印一个 JSON：`status` 决定下一步，`user_message` 转告用户。Windows 无 `python3` 时用 `python`。

## 执行步骤

1. 按输入形态运行脚本（命令超时至少给 120 秒）：
   - 本地文件：`python3 scripts/modeio.py redact <文件路径>`。省略 `--output-format` 时按文件类型使用默认输出（Word/PPT/PDF/Excel 为 Markdown，图片为涂黑图片，CSV 为 CSV，`.txt`/`.md` 为同类型文字）；需要指定时可加 `--output-format pdf|pptx|markdown|image|csv|xlsx`。Word、PPT、PDF 和图片都只识别可见页面，所有输出按输入页数计费。Markdown 按 OCR 阅读顺序输出。PDF 和 PPTX 每页一张涂黑后的图片。
   - 只检测时，粘贴文字用 `python3 scripts/modeio.py redact - --detect`，标准输入最多 15,000 个 Unicode 码点。TXT、MD、Word、PPT、PDF 或图片文件用 `python3 scripts/modeio.py redact <文件路径> --output-format json`。不传样式。检测不修改原文。
   - 省略类别参数使用默认范围。用 `--categories mobile,email` 等清单只处理指定类别。选择 `street_address` 时可加 `--include-linked-regions` 处理同址地区。
   - 粘贴文字（经标准输入传入，原文不落盘）：
     ```sh
     python3 scripts/modeio.py redact - <<'MODEIO_TEXT_END'
     <文字>
     MODEIO_TEXT_END
     ```
2. 按输出的 `status` 收尾：

| `status` | 动作与完成条件 |
|---|---|
| `completed` | 把 `user_message` 转告用户；有 `findings` 时交付类别和位置（按原文 Unicode 码点从 0 计，含起点、不含终点），有 `redacted_text` 时交付脱敏文字，其余交付 `output_path`。检测报告不含原文，原文件仍含敏感信息。 |
| `pending` | 运行输出里的 `resume_command` 续取同一任务，不重新提交。连续三次仍为 `pending` 时，向用户回报 `job_id` 并询问是否继续等待。 |
| `setup_required` | 按下方「首次接入」补齐 API Key，随后运行 `resume_command`（若存在）或重新运行原命令。 |
| `error` | 把 `user_message` 原样转告用户并停止，由用户决定下一步；若带 `resume_command`，提醒用户续取而非重提。 |

## 首次接入

API Key 默认不经过对话。收到 `setup_required` 时，把 `user_message` 连同 `setup_command` 原样交给用户在其终端运行（或设置环境变量 `MODEIO_CN_API_KEY`）。

只有用户没有终端或明确选择在对话里提供 Key 时，先用一句话告知该 Key 会留在本次对话记录中、之后可在控制台「API Keys」页面换新，再经标准输入保存，并在回复中只确认已保存、不复述 Key：

```sh
printf '%s' '<API Key>' | python3 scripts/modeio.py setup --key-stdin
```

本包连接 `https://112.74.87.169`。中国大陆版三个 Skill 共用 `~/.modeio/cn.json` 中的凭证。

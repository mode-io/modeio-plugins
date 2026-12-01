---
name: modeio-document-redaction
description: 用 ModeIO 对 .txt、Markdown、Word（.docx）、PowerPoint（.pptx）、PDF 文件或粘贴的文字做不可逆脱敏（redact / anonymize），遮盖人名、电话、邮箱、证件号、银行卡号、地址、机构名称和密钥，也可以只遮其中几类或额外遮盖指定的词，生成可外发的副本；Word、PPT 和 PDF 的副本是 Markdown 或逐页涂黑的 PDF。用户要求给文件或文字脱敏、去标识化、隐去个人信息，或外发、共享前清理敏感信息时使用。用户只要摘要、翻译、格式转换或找出有哪些敏感信息而不要改动内容时不使用；Excel 等表格和图片文件不在支持范围内。
compatibility: 需要 Python 3（只用标准库）、读写本地文件、运行脚本，以及访问 ModeIO API 的网络。
---

# ModeIO 文档脱敏

`scripts/modeio.py` 完成全部工作：提交、等待、下载、保存副本，以及第一次使用时的接入。直接运行它，不需要阅读源码；选项见 `--help`。每次运行打印一个 JSON：`status` 是下一步，`user_message` 是要转告用户的话。

## 脱敏

文件：

```sh
python3 scripts/modeio.py redact <文件路径>
```

`.txt` 和 `.md` 的副本与原文件同类型。`.docx`、`.pptx` 和 `.pdf` 的副本默认是 Markdown（`<原名>.redacted.md`），保留文字、标题、列表和表格；用户要 PDF、要保留原来的版面，或要外发的是 PDF 时，加 `--output-format pdf`，得到每页涂黑的 `<原名>.redacted.pdf`。

粘贴的文字经标准输入传入，不另存成文件：

```sh
python3 scripts/modeio.py redact - <<'MODEIO_TEXT_END'
<文字>
MODEIO_TEXT_END
```

用户要只遮某几类信息、额外遮盖某些词（比如项目代号）、用 `[REDACTED:类别]` 标签代替黑块或指定保存位置时，先看 `python3 scripts/modeio.py redact --help`。标签样式不能与 PDF 副本一起用。一次运行最长约 100 秒，宿主的命令超时要给到 120 秒以上。Windows 上没有 `python3` 时用 `python`。

## 按 status 走下一步

| `status` | 下一步 |
|---|---|
| `completed` | 把 `user_message` 转告用户；文字输入时把 `redacted_text` 原样交给用户，没有这个字段时告诉用户 `output_path`。完成。 |
| `pending` | 文件或很长的文字还在处理。运行输出里的 `resume_command`（原命令加 `--resume <job_id>`），不重新提交。连续三次仍是 `pending`，把 `job_id` 告诉用户，问是否继续等。 |
| `setup_required` | 按「首次接入」补齐。输出带 `resume_command` 时任务已经创建，补齐后运行它；否则再运行同一条命令。 |
| `error` | 把 `user_message` 转告用户。完成。输出带 `resume_command` 时任务已经创建，用户要再试就运行它，不重新提交。 |

这个脚本是唯一的脱敏方式：脚本说不支持或失败时，到此为止，把原因和建议转告用户，由用户决定下一步。

## 首次接入

API Key 默认不经过对话。`setup_required` 时把 `user_message` 转告用户：其中有 Key 在 ModeIO 控制台的位置，以及用户在自己终端运行的 `setup_command`（命令原样给出）和环境变量的做法。用户说完成后，运行输出里的 `resume_command`；没有这个字段时，重新运行原来的脱敏命令。

只有用户没有终端，或明确表示要在对话里提供时，才接收对话里的 Key。用户在对话里给出 Key 时（包括没问就发来），用一句话告诉用户：这个 Key 会留在本次对话的记录里，之后可以在 ModeIO 控制台的「API Keys」页面换一个新 Key。然后经标准输入保存；之后回复用户时只说“已保存”，不复述 Key：

```sh
printf '%s' '<API Key>' | python3 scripts/modeio.py setup --key-stdin
```

输出 `saved` 表示 ModeIO 已验证并保存在用户本机，以后不再询问；然后同样运行 `resume_command`，没有时重新运行原来的脱敏命令。

## 其他问题

脱敏范围、计费和各格式的处理细节以 ModeIO 控制台里的文档为准。

# ModeIO Codex 插件

本仓库是 ModeIO 的 Codex 插件市场。插件 `modeio-redact`（ModeIO 文档脱敏）让 Codex 用 ModeIO 给 Word、PPT、PDF、文本文件或粘贴的文字脱敏，脱敏副本保存在原文件旁边。使用需要 ModeIO 账户和 API Key。

## 安装

```bash
codex plugin marketplace add mode-io/modeio-plugins
codex plugin add modeio-redact@modeio
```

装好后开一个新的 Codex 会话，直接提出要求，例如“把 ~/Documents/合同.docx 脱敏”。

## 第一次使用

还没有保存 API Key 时，Codex 会请你在 ModeIO 控制台的「API Keys」页面创建一个，并给出一条 `setup` 命令，请你在自己的终端里运行。命令会提示输入 Key，输入时不显示；验证通过后保存到本机的 `~/.modeio/credentials.json`，以后不再询问。插件更新或重装不影响已保存的 Key。

Codex 的沙箱默认断网。脚本第一次连接 ModeIO 时，请允许这条命令联网，或在 Codex 配置里打开 `sandbox_workspace_write.network_access`。

## 更新

```bash
codex plugin marketplace upgrade modeio
```

这条命令拉取本仓库的最新内容，并同时更新已安装的插件，不需要重新安装。更新后开一个新会话。

## 卸载

```bash
codex plugin remove modeio-redact@modeio
codex plugin marketplace remove modeio
```

已保存的 Key 留在 `~/.modeio/credentials.json`，不再需要时删除这个文件。

## English

ModeIO document redaction for Codex: redacts Word, PowerPoint, PDF and text files, or pasted text, through ModeIO. Requires a ModeIO account and API key.

```bash
codex plugin marketplace add mode-io/modeio-plugins
codex plugin add modeio-redact@modeio
```

Start a new Codex session after installing. On first use, Codex gives you a `setup` command to run in your own terminal; it saves your API key to `~/.modeio/credentials.json`. The Codex sandbox has no network by default, so allow the command to use the network when asked. Update with `codex plugin marketplace upgrade modeio`, which also updates the installed plugin, then start a new session. Uninstall with `codex plugin remove modeio-redact@modeio` and `codex plugin marketplace remove modeio`.

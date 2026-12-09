# ModeIO Codex 插件

本仓库是 ModeIO 的 Codex 插件市场。插件 `modeio`（ModeIO）内置三个 Skill，安装一次并配置一把 API Key 即可使用全部能力：

- **ModeIO 脱敏（`modeio-redaction`）**：不可逆脱敏 Word、PPT、PDF、静态图片（PNG/JPEG/WEBP）、CSV、Excel、文本文件或粘贴的文字，副本保存在原文件旁边。
- **ModeIO 合规评估（`modeio-compliance`）**：评估业务场景的本地合规与跨境数据传输合规风险。
- **ModeIO 安全评估（`modeio-safety`）**：评估文本内容安全与 Agent 指令安全（提示注入、越权、泄密）。

使用需要 ModeIO 账户和 API Key。

## 安装

```bash
codex plugin marketplace add mode-io/modeio-plugins
codex plugin add modeio@modeio
```

装好后开一个新的 Codex 会话，直接提出要求，例如“把 ~/Documents/合同.docx 脱敏”或“评估把中国大陆订单数据传到美国服务器的跨境合规风险”。

## 第一次使用

还没有保存 API Key 时，Codex 会请你在 ModeIO 控制台的「API Keys」页面创建一个，并给出一条 `setup` 命令，请你在自己的终端里运行。命令会提示输入 Key，输入时不显示；验证通过后保存到本机的 `~/.modeio/credentials.json`，三个 Skill 共用这份凭证，以后不再询问。插件更新或重装不影响已保存的 Key。

Codex 的沙箱默认断网。脚本第一次连接 ModeIO 时，请允许这条命令联网，或在 Codex 配置里打开 `sandbox_workspace_write.network_access`。

## 更新

```bash
codex plugin marketplace upgrade modeio
```

这条命令拉取本仓库的最新内容，并同时更新已安装的插件，不需要重新安装。更新后开一个新会话。

## 卸载

```bash
codex plugin remove modeio@modeio
codex plugin marketplace remove modeio
```

已保存的 Key 留在 `~/.modeio/credentials.json`，不再需要时删除这个文件。

## English

ModeIO for Codex: one plugin containing three Skills — `modeio-redaction` (document, image, spreadsheet, and text redaction), `modeio-compliance` (local and cross-border compliance assessment), and `modeio-safety` (content and agent-instruction safety assessment). Requires a ModeIO account and API key.

```bash
codex plugin marketplace add mode-io/modeio-plugins
codex plugin add modeio@modeio
```

Start a new Codex session after installing. On first use, Codex gives you a `setup` command to run in your own terminal; it saves your API key to `~/.modeio/credentials.json` for all three Skills. The Codex sandbox has no network by default, so allow the command to use the network when asked. Update with `codex plugin marketplace upgrade modeio`, then start a new session. Uninstall with `codex plugin remove modeio@modeio` and `codex plugin marketplace remove modeio`.

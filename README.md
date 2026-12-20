# ModeIO 中国大陆版 Codex 插件

这个本地插件包含三个 Skill，分别处理文字与文件检测和脱敏、合规评估、内容与指令安全评估。它们调用 `https://112.74.87.169`，共用一个中国大陆 API Key。

## 安装

请将各站安装包解压到不同目录，保留各自的市场目录。安装后可用 `codex plugin list` 核对版本及站点。

解压后进入包含此说明和 `.agents/` 子目录的文件夹，保留此目录。安装完成后启动新会话。

```sh
codex plugin marketplace add "$PWD"
codex plugin add modeio@modeio
```

在 [中国大陆控制台](https://120.76.178.63/console/api-keys) 创建 API Key。新建密钥默认只允许检测与脱敏。如需评估，请勾选「合规与安全评估」。仅有余额查询权限的密钥不能运行这三个 Skill。在本机终端运行下方命令，按提示输入。脚本验证后将密钥保存在 `~/.modeio/cn.json`，仅限本人读取。也可在启动应用前设置环境变量 `MODEIO_CN_API_KEY`。

```sh
python3 plugins/modeio/skills/modeio-redaction/scripts/modeio.py setup
```

## 卸载

```sh
codex plugin remove modeio@modeio
codex plugin marketplace remove modeio
```

如需更新，卸载后从新版下载包重新安装。以上命令保留原有密钥。

## English

This local plugin contains all three ModeIO Skills. Use a separate folder for each site. New keys default to detection and redaction. Enable compliance and safety assessment permissions to use the assessment tools. A balance-only key cannot run any of the three Skills. Extract the archive, keep its folder and run the installation commands from the folder containing this file. Start a new session and run the setup command in your terminal with a Mainland China API key. The three Skills share `~/.modeio/cn.json`. The `MODEIO_CN_API_KEY` environment variable takes precedence. To update, remove the plugin and its local marketplace, then install the new download.

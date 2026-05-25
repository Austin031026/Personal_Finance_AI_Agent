# 大学生资产管理助手

本项目当前保留 **OpenClaw + QQ Bot + 本地工具** 的真实运行方案。

真实接入分两层：

1. **OpenClaw 接 QQ Bot**：负责从 QQ 收消息。
2. **本项目工具链**：OpenClaw 收到消息后按 `AGENTS.md` / `TOOLS.md` 调用 `tools/*.py`，写入或读取 `shared_data/*.json`。

不要把真实 `AppSecret`、API Key、个人账单或付款截图提交到仓库，也不要发到公开聊天里。

## 1. 设置 OpenClaw 工作区

让 OpenClaw 的 agent workspace 指向这个项目目录：

```sh
openclaw setup --workspace /Users/austin/Desktop/招商银行_agent
```

或在 `~/.openclaw/openclaw.json` 里设置：

```json
{
  "agents": {
    "defaults": {
      "workspace": "/Users/austin/Desktop/招商银行_agent"
    }
  }
}
```

OpenClaw 会加载 `AGENTS.md`、`TOOLS.md`、`USER.md` 等文件作为 agent 上下文。

## 2. 添加 QQ Bot 渠道

推荐用 secret 文件，避免 shell history 里留下密钥：

```sh
mkdir -p ~/.openclaw/secrets
printf '%s' 'yyyy' > ~/.openclaw/secrets/qqbot-secret.txt
chmod 600 ~/.openclaw/secrets/qqbot-secret.txt

export QQBOT_APP_ID='xxxx'

openclaw channels add \
  --channel qqbot \
  --token-file ~/.openclaw/secrets/qqbot-secret.txt
```

也可以直接：

```sh
openclaw channels add --channel qqbot --token "xxxx:yyyy"
```

但不推荐，容易进 shell history。`--token-file` 只提供 AppSecret，AppID 需要通过配置或 `QQBOT_APP_ID` 提供。

## 3. 重启 OpenClaw Gateway

```sh
openclaw gateway restart --safe
```

如果还没跑 Gateway：

```sh
openclaw gateway run
```

OpenClaw 的 QQ Bot 是内置插件，走官方 QQ Bot WebSocket Gateway，支持私聊、群聊 @ 和频道消息。

## 4. 在 QQ 里测试

给你的 QQ Bot 发：

```text
今天早上我吃了4¥的豆沙包
```

期望链路是：

```text
QQ 消息
-> OpenClaw agent 读取本项目 AGENTS.md
-> 调用 python3 tools/finance_memory.py add ...
-> 写入 shared_data/ledger.json
-> 后续分析工具从 shared_data 读取
```

如果 QQ 里只回复了文字但没有写入数据，优先查三件事：

- OpenClaw workspace 是否指向本项目。
- Gateway 是否重启。
- OpenClaw agent 是否允许执行本地 shell/python 工具。

参考：OpenClaw QQ Bot 官方文档 https://docs.openclaw.ai/zh-CN/channels/qqbot ，workspace 文档 https://docs.openclaw.ai/concepts/agent-workspace 。

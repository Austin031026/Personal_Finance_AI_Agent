# Shared Finance JSON Database

这个目录是 QQ OpenClaw 工具链使用的本地 JSON 数据库。

- `ledger.json`：逐笔消费流水，QQ Bot 通过 OpenClaw 工具读写这份文件。
- `ledger_daily/YYYY-MM-DD.json`：按天拆分的逐笔流水镜像，由 QQ 工具自动同步或用 `sync-daily` 重建。
- `income.json`：逐笔收入/报销总账，例如生活费到账、父母报销、退款、兼职收入。
- `income_monthly/YYYY-MM.json`：按月拆分的收入/报销镜像，由收入工具自动同步或用 `sync-monthly` 重建。
- `demo_previous_week.json`：用于测试周报对比的模拟上周数据，不属于真实账本。
- `goals.json`：攒钱目标和待确认目标，例如 Mac、旅游、相机等。
- `profile.json`：用户预算、基金代码、兴趣关键词等设置；QQ Day Brief 会读取其中的 `interestKeywords` 和 `fundCodes`。
- `memory.json`：由流水和 profile 自动汇总出的本地记忆。
- `pending_confirmations.json`：QQ 付款截图等“金额已识别但用途不明确”的待确认队列。
- `uploads/`：QQ 票据图片、付款截图等本地文件。
- `cache/funds/`：基金行情缓存。
- `cache/news/`：近期新闻 RSS 缓存。
- `.finance.lock`：跨进程写入锁，由程序自动创建。

默认路径规则：

- QQ 工具：从仓库根目录运行 `tools/finance_memory.py` 时默认写入 `shared_data`。
- 两边都可以用环境变量 `SHARED_DATA_DIR` 或 `FINANCE_DATA_DIR` 指定其他共享目录。
- 分类和商户关键词不放在数据库里，统一放在 `../shared_finance/rules.json`，QQ/OpenClaw 工具会读取它。

QQ 消息写入示例：

```sh
python tools/finance_memory.py add --text "今天早上我吃了4¥的豆沙包" --qq-user 12345 --nickname Austin
```

如果配置了 OpenAI-compatible LLM 环境变量，QQ 工具会优先用 LLM 抽取消费流水，失败后回退本地规则：

```sh
export LLM_BASE_URL=https://api.deepseek.com
export LLM_MODEL=deepseek-chat
export LLM_API_KEY=你的_key
python tools/finance_memory.py add --text "我吃了一碗面，是10+2" --qq-user 12345 --nickname Austin
```

强制只用本地规则：

```sh
python tools/finance_memory.py add --parser rules --text "今天坐地铁花了2元"
```

付款截图待确认流程：

```sh
python tools/finance_memory.py stage-payment --amount "27.56" --raw-text "支付成功 -27.56" --qq-user 12345 --nickname Austin
python tools/finance_memory.py confirm-payment --text "打车回学校" --qq-user 12345 --nickname Austin
```

从 `ledger.json` 重建每日独立文件：

```sh
python tools/finance_memory.py sync-daily
```

收入/报销流程：

```sh
python tools/income_memory.py add --text "爸妈报销了我买手机的3000元" --qq-user 12345 --nickname Austin --format qq
python tools/income_memory.py add-pair --text "买手机花了3299，我爸给我报销了3500" --qq-user 12345 --nickname Austin --format qq
python tools/income_memory.py summary --month 2026-05 --format qq
python tools/income_memory.py sync-monthly
```

报销和退款不会删除原来的消费流水；周报会继续指出原消费是大额支出，同时显示已报销金额和净影响。
如果报销大于原消费，多出来的钱会作为当月收入计入余额，并在分析里提示“覆盖原支出后多 X 元”。

周度消费分析：

```sh
python tools/spending_analysis.py compare --format qq
python tools/spending_analysis.py weekly --period previous --format qq
```

攒钱目标和购买建议：

```sh
python tools/saving_goals.py balance --format qq
python tools/saving_goals.py propose --text "月底想买一台 Mac，预算 12000" --qq-user 12345 --nickname Austin
python tools/saving_goals.py confirm --text "同意，已经攒了 3000，截止月底" --qq-user 12345 --nickname Austin
python tools/saving_goals.py advise --text "我想吃一个150的自助，推荐吗"
```

基金涨幅查询：

```sh
python tools/fund_quotes.py --format qq
python tools/fund_quotes.py 501019 110022 --format qq
python tools/fund_quotes.py 501019 --period previous-week --format qq
```

近期新闻查询：

```sh
python tools/news_briefing.py --query "近期新闻" --format qq
python tools/news_briefing.py --query "最近有哪些新闻" --format qq
python tools/news_briefing.py --query "最近有什么实时政治新闻" --format qq
python tools/news_briefing.py --query "AI 大模型融资和 Kimi 相关新闻" --format qq
```

新闻缓存默认写到 `cache/news/qq-recent-YYYY-MM-DD.json`。工具只使用在线 RSS 或本地缓存，不用 demo 新闻代替真实新闻。默认输出最多 5 条新闻 + 1 个 tips，tips 置顶；兴趣领域优先，时政只占 1-2 条。QQ 文本只展示新闻标题和一句核心摘要，不展示来源网站和发布时间。

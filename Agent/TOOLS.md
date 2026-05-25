# TOOLS.md - 工具与接口备忘

## QQ Bot 配置

- Channel: qqbot
- AppID: 1904017920
- 状态: installed, configured, enabled

## 当前可用 memory 文件

- `AGENTS.md`：助手总规则
- `SOUL.md`：沟通风格
- `USER.md`：用户基础财务档案
- `MEMORY.md`：长期记忆与行为规则
- `memory/`：每日交互摘要目录
- `shared_data/ledger.json`：逐笔消费 JSON 数据库
- `shared_data/income.json`：逐笔收入/报销 JSON 总账
- `shared_data/income_monthly/YYYY-MM.json`：收入/报销按月镜像
- `shared_data/profile.json`：预算和关注项配置
- `shared_data/memory.json`：自动汇总记忆
- `skills/`：后续独立技能目录

## 已启用工具

- `tools/finance_memory.py`：解析 QQ 用户消息并写入共享 JSON 流水；默认 `--parser auto`，配置 LLM 时优先用 OpenAI-compatible API，失败或未配置时回退本地规则。
- `tools/income_memory.py`：解析收入、报销、退款等入账消息，写入 `income.json` 并同步到 `income_monthly/`；报销可关联原消费，分析时显示已报销和净影响。
- `shared_finance/rules.json`：QQ/OpenClaw 工具使用的分类、商户关键词规则。
- `shared_finance/category_groups.json`：周报/月报使用的分析分组，把原始分类归并成饮食、通勤出行、购物等口径。
- `shared_finance/parser_fixtures.json`：跨 Python/Go 的规则解析一致性测试样例。
- `shared_data/ledger_daily/YYYY-MM-DD.json`：由 QQ 工具从 `ledger.json` 自动同步出的按日流水文件。
- `tools/spending_analysis.py`：按周生成消费结构、环比对比、大额支出和未分类提醒。
- `tools/saving_goals.py`：计算本月余额、管理攒钱目标、对大额消费或购买想法给建议。
- `tools/fund_quotes.py`：读取 `profile.json` 的基金代码，获取当日估算涨跌幅或最近净值日涨幅，供 QQ/OpenClaw 简洁回复。
- `tools/news_briefing.py`：读取 `profile.json` 的兴趣词和基金代码，抓取真实 RSS 新闻，生成 QQ 里的 Day Brief；默认以 AI 科技投资等用户兴趣为主，附带少量时政和 1 个理财/反诈 tips。

写入示例：

```sh
python tools/finance_memory.py add --text "今天早上我吃了4¥的豆沙包" --qq-user "12345" --nickname "Austin"
```

付款截图用途不明确时，先暂存待确认，不直接写入流水：

```sh
python tools/finance_memory.py stage-payment \
  --amount "27.56" \
  --raw-text "支付成功 -27.56" \
  --image-path "/uploads/payment.png" \
  --qq-user "12345" \
  --nickname "Austin"
```

用户补充用途后再确认入账：

```sh
python tools/finance_memory.py confirm-payment --text "打车回学校" --qq-user "12345" --nickname "Austin"
```

用户说不用记时取消：

```sh
python tools/finance_memory.py cancel-payment --qq-user "12345"
```

待确认状态保存在 `shared_data/pending_confirmations.json`，只有 `confirm-payment` 会把这笔付款截图写入 `shared_data/ledger.json`。
写入时也会同步到当天的 `shared_data/ledger_daily/YYYY-MM-DD.json`。

强制只用本地规则：

```sh
python tools/finance_memory.py add --parser rules --text "今天坐地铁花了2元"
```

查询共享记忆摘要：

```sh
python tools/finance_memory.py summary
```

从现有总账本重建按日流水文件：

```sh
python tools/finance_memory.py sync-daily
```

记录一笔收入/报销：

```sh
python tools/income_memory.py add --text "爸妈报销了我买手机的3000元" --qq-user "12345" --nickname "Austin" --format qq
```

一句话同时记录消费和报销：

```sh
python tools/income_memory.py add-pair --text "买手机花了3299，我爸给我报销了3500" --qq-user "12345" --nickname "Austin" --format qq
```

如果已经知道要关联哪笔消费，可以显式传原消费 id：

```sh
python tools/income_memory.py add --text "爸妈报销买手机3000元" --related-expense-id "demo-prevweek-20260505-phone" --format qq
```

查询本月收入/报销：

```sh
python tools/income_memory.py summary --month 2026-05 --format qq
```

从收入总账重建按月文件：

```sh
python tools/income_memory.py sync-monthly
```

本周 vs 上周消费对比：

```sh
python tools/spending_analysis.py compare --format qq
```

查询上周单周分析：

```sh
python tools/spending_analysis.py weekly --period previous --format qq
```

使用模拟上周数据做测试：

```sh
python tools/spending_analysis.py compare --as-of 2026-05-16 --use-demo-previous --format qq
```

保存周报 JSON：

```sh
python tools/spending_analysis.py compare --format qq --save
```

查看当前余额和攒钱目标压力：

```sh
python tools/saving_goals.py balance --format qq
```

从日常聊天里暂存一个攒钱目标，并询问是否保存：

```sh
python tools/saving_goals.py propose --text "我的 Mac 内存不够用了，想换一个新的，帮我看看手上有多少钱" --qq-user "12345" --nickname "Austin"
```

用户确认后保存为 active 目标：

```sh
python tools/saving_goals.py confirm --text "同意，预算 12000 元，截止月底，已经攒了 3000" --qq-user "12345" --nickname "Austin"
```

询问一笔消费是否推荐：

```sh
python tools/saving_goals.py advise --text "我想吃一个150的自助，推荐吗"
```

记录大额消费后复核影响：

```sh
python tools/saving_goals.py advise --text "吃了150元自助" --amount "150" --recorded
```

查询当前关注基金涨幅：

```sh
python tools/fund_quotes.py --format qq
python tools/fund_quotes.py 501019 110022 --format qq
python tools/fund_quotes.py 501019 --period previous-week --format qq
```

查询近期新闻：

```sh
python tools/news_briefing.py --query "近期新闻" --format qq
python tools/news_briefing.py --query "最近有哪些新闻" --format qq
python tools/news_briefing.py --query "最近有什么实时政治新闻" --format qq
python tools/news_briefing.py --query "AI 大模型融资和 Kimi 相关新闻" --format qq
```

新闻工具只使用在线 RSS 或本地缓存，不使用 demo 新闻兜底；如果都不可用，会直接提示暂时获取不到。默认最多 5 条新闻 + 1 个 tips，tips 置顶；普通新闻里时政只保留 1 条，明确问时政时最多 2 条。QQ 文本只展示新闻标题和一句核心摘要，不展示来源网站和发布时间。

可选环境变量：

- `SHARED_DATA_DIR`：覆盖共享 JSON 数据库目录。
- `FINANCE_DATA_DIR`：同上，兼容更通用的命名。
- `FINANCE_RULES_PATH`：覆盖共享解析规则文件路径。
- `FUND_CACHE_DIR`：覆盖基金行情缓存目录，默认 `shared_data/cache/funds`。
- `NEWS_CACHE_DIR`：覆盖近期新闻 RSS 缓存目录，默认 `shared_data/cache/news`。
- `LLM_BASE_URL` / `OPENAI_BASE_URL`：OpenAI-compatible Chat Completions 地址。
- `LLM_MODEL` / `OPENAI_MODEL`：文本抽取消费流水的模型名。
- `LLM_API_KEY` / `OPENAI_API_KEY` / `DEEPSEEK_API_KEY`：LLM API key；只设置 `DEEPSEEK_API_KEY` 时默认使用 `https://api.deepseek.com` 和 `deepseek-chat`。

测试：

```sh
env PYTHONPYCACHEPREFIX=/private/tmp/student_assistant_agent_pycache python3 -m unittest tools.finance_memory_test
env PYTHONPYCACHEPREFIX=/private/tmp/student_assistant_agent_pycache python3 -m unittest tools.income_memory_test
env PYTHONPYCACHEPREFIX=/private/tmp/student_assistant_agent_pycache python3 -m unittest tools.spending_analysis_test
env PYTHONPYCACHEPREFIX=/private/tmp/student_assistant_agent_pycache python3 -m unittest tools.saving_goals_test
env PYTHONPYCACHEPREFIX=/private/tmp/student_assistant_agent_pycache python3 -m unittest tools.fund_quotes_test
env PYTHONPYCACHEPREFIX=/private/tmp/student_assistant_agent_pycache python3 -m unittest tools.news_briefing_test
```

## 后续工具接口位

- `skills/daily_briefing/`：后续用于个性化理财知识和校园金融风险定时推送；当前已支持 QQ 按需查询近期新闻。
- `skills/fund_analysis/`：后续用于基金持仓收益、仓位和风险归因分析；当前已支持基础基金涨幅查询。

当前阶段已启用 JSON 逐笔消费流水、收入/报销流水、基金涨幅查询和 QQ 近期新闻查询；基础生活费信息仍以 `USER.md` 为准，结构化消费记录以 `shared_data/ledger.json` 为准，收入/报销记录以 `shared_data/income.json` 为准。

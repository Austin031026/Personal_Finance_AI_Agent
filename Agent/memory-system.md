# Memory 机制设计文档

## 当前目标

先实现一个最小可用的大学生资产管理 memory：

1. 用户可以通过 QQ 对话设置基础财务信息。
2. 助手可以通过 QQ 对话读取这些信息。
3. 金额、日期、预算状态都来自 workspace memory，不靠模型猜。

当前重点不是完整记账数据库，而是让“我这个月生活费多少”这种问题先跑通。

## 文件分工

```text
招商银行_agent/
├── AGENTS.md        # 助手行为准则，告诉 agent 如何读写财务 memory
├── SOUL.md          # 沟通风格
├── MEMORY.md        # 长期规则和稳定记忆
├── USER.md          # 用户基础财务档案，当前 MVP 的核心事实来源
├── TOOLS.md         # QQ Bot 和后续工具接口备忘
├── HEARTBEAT.md     # 后续定时任务占位
├── IDENTITY.md      # 助手身份
├── memory/          # 每日交互摘要
└── skills/          # 后续 Daily Briefing / fund_analysis 等独立 skill
```

## 当前 MVP 读取链路

用户问：

```text
我这个月生活费多少？
```

助手应执行：

```text
1. 读取 USER.md
2. 找到“本月生活费”
3. 如果已设置，直接回答
4. 如果未设置，提示用户先设置
```

推荐回复：

```text
我这里还没记录你的本月生活费。你可以直接说：“我这个月生活费是 1800 元”，我就会记到本地档案里。
```

## 当前 MVP 写入链路

用户说：

```text
我这个月生活费是 1800
```

助手应更新 `USER.md`：

```text
- 本月生活费：1800
- 本月可支配预算：1800
- last_updated：当前日期
```

如果用户同时提供发放日：

```text
我每月 1 号发生活费，这个月生活费是 1800
```

助手应更新：

```text
- 本月生活费：1800
- 生活费发放日：每月 1 号
- 本月可支配预算：1800
- last_updated：当前日期
```

## 基础字段

当前 `USER.md` 中优先维护这些字段：

- 当前月份
- 本月生活费
- 生活费发放日
- 预算周期
- 月初结转余额
- 本月额外收入
- 本月固定预留
- 本月可支配预算
- 当前已知剩余生活费
- 分类预算
- 风险偏好
- 攒钱目标

## 设计边界

当前 MVP 不负责：

- 自动计算逐笔消费后的剩余生活费
- 复杂消费结构分析
- 自动异常消费观察
- 基金持仓分析
- 定时 Daily Briefing

这些能力后续应通过 `data/finance.sqlite`、`tools/finance_memory.py` 和 `skills/` 扩展，而不是把所有流水塞进 `USER.md`。

## 后续扩展方向

下一阶段建议加入结构化账本：

```text
data/finance.sqlite
```

核心表：

- expenses
- incomes
- budgets
- saving_goals
- observations

届时 `USER.md` 只保留稳定画像和基础配置，余额与消费统计由数据库计算。

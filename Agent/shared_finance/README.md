# Shared Finance Rules

这个目录放“代码规则”，不是运行数据。

- `rules.json`：QQ/OpenClaw 写入工具使用的分类、商户关键词。
- `category_groups.json`：周报/月报分析分组，把原始分类归并为饮食、通勤出行、购物、学习成长、社交娱乐等口径。
- `parser_fixtures.json`：Python 工具的解析一致性样例。

运行数据仍在 `../shared_data/`：

- `ledger.json`：唯一逐笔流水事实源。
- `profile.json`：QQ/OpenClaw 工具使用的结构化设置。
- `memory.json`：由流水和设置重建的汇总记忆。

规则文件路径可用 `FINANCE_RULES_PATH` 覆盖。共享数据目录可用 `SHARED_DATA_DIR` 或 `FINANCE_DATA_DIR` 覆盖。

# HEARTBEAT.md - 定时任务备忘

## 每周消费对比

建议每周日 21:30（Asia/Hong_Kong）由 OpenClaw 触发一次周报，对比本周和上周消费结构。

任务内容：

```sh
python tools/spending_analysis.py compare --format qq --save
```

推荐 OpenClaw cron 配置：

```sh
openclaw cron add \
  --name weekly-spending-review \
  --cron "30 21 * * 0" \
  --tz Asia/Hong_Kong \
  --message "请在当前资产管理助手工作区运行 python3 tools/spending_analysis.py compare --format qq --save，然后把输出原样简洁发给 Austin。不要编造数据；如有未分类或大额支出，需要提醒。" \
  --announce \
  --channel last \
  --timeout-seconds 120
```

测试模拟数据时可以临时把命令改成：

```sh
python tools/spending_analysis.py compare --format qq --use-demo-previous
```

真实自动周报不要使用 `--use-demo-previous`。

如果执行 `openclaw cron add` 时出现 `scope upgrade pending approval`，需要先在 OpenClaw/Gateway 侧批准本机设备的新增 scope，然后重新运行上面的 cron 命令。

## 后续可加

- 每月消费结构报告
- 每周预算风险检查
- 攒钱目标进度提醒
- Daily Briefing 推送

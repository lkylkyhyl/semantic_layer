# WitnessGraph v1.5 远端续查

运行宿主为 aizoo@10.102.37.115。远端工作目录前缀 /data/workspace/yanmy。

- 开发分支 codex/v15-joint，工作区 wg_v15_joint，起点 873c7c1。有效的全量验收工作区为 wg_v15_full_d3fb9b9f79，用户服务 wg-v15-d3fb-validation。
- 运行目录 wg_v15_run/joint，进度在 status.json 和 queue.log。lead.exit 为主力 Codex 退出码。周用量初始 58%，预停 66%，额度日志在 wg_v15_joint/.tmp/lead_watchdog.log。CPU 验收不调用 Codex。
- 测试和汇总在运行目录下 d3fb9b9f79-full 子目录。原始实验结果在验收检出目录的 wg_experiments/results/T0 至 T3 下面。保留日志和快照，续查时先看进度，避免重复提交。
- 首次调度因脚本与 Python queue 标准库同名，造成递归启动和主机内存耗尽。该会话已停止，旧目录 d3fb9b9f79 的运行无效。实际验收改为独立目录、脚本更名、主入口保护、单实例锁、systemd 资源限额。不要运行旧版调度器。

T0 旧选择，T1 旧选择加 A2，T2 联合选择，T3 联合选择加 A2。E 和 A1 始终开启，B、神经重排、Decision-2 和 27B 关闭。四组均保留旧投影。每组运行完整 OB-99、Burr-58，不使用前轮分数替代。

根据远端主力复议，追加 T4 验证。提交 f422f79 从 d3fb9b9 直接派生，独立目录 wg_v15_full_f422f79988，服务 wg-v15-fixed-validation，状态 wg_v15_run/joint/status4.json，汇总 wg_v15_run/joint/f422f79988-full。T4 以 T1 的角色作为既定条件，只在归属选择时使用 T3 的目标函数。T4 额外开启 A2、JOINT、FIXED_ROLES。最后一次 Codex 开发于 02:32:03 完成，复议于 02:42:55 完成，周用量读数 59%。本机休眠不影响服务器上的验证服务。

五组结果的核验脚本为远端 wg_v15_run/joint/isolated/collect4.py，逐库身份与归属核对脚本为 wg_v15_run/joint/contrast_audit.py。本目录仅备份脚本，脚本依赖远端实验文件的目录层级。Git 增量归档 joint-f422f79.bundle 已在远端验证，依赖 f255344。开发分支未推送。

PowerShell 只读检查命令

```powershell
ssh aizoo@10.102.37.115 'cd /data/workspace/yanmy/wg_v15_run/joint && cat status.json status4.json && tail -2 ../../wg_v15_joint/.tmp/verdict_watchdog.log'
```

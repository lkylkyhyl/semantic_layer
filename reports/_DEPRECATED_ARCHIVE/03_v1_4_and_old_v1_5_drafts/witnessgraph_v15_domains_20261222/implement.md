已完成 C/P/L/S/N 五阶段实现，基于 `466fb48`，当前分支 `codex/v15-mechanism`，HEAD 为 `3f5ffa3`。工作树干净，未推送。

### 本地提交

| Commit | 内容 |
|---|---|
| `90889da` | P 透传 enum/compare，区分声明与观察，仅核验通过的规范声明进入硬约束 |
| `c7b4857` | L 开放式局部值域、分块预测、条件属性投影 |
| `b50e1ad` | S 跨独立来源共享定义，N 保持边际的置乱负控 |
| `6a37d30` | 加强作用域检查、类型化 guard、负控隔离及回归测试 |
| `3f5ffa3` | 更新 `V1_5.md`，记录成本模型、审计方法和限制 |

### 验证结果

指定合成测试 **67 passed，11.76 秒**，其中新增 13 项。`git diff --check` 通过。

默认配置、物理搜索、A1/A2、模型及评分器均保持不变。未运行任何 benchmark，未访问外部数据、网络或服务。

### 审计入口

- `rel.diagnostics["domains"]` 包含 proposals、trials、local、shared、selected、gain_bits、would_project、projected。
- `ProgramIndex(graph).predict_presence(...)` 可查询作用域内的经验预测，未知代码返回 `None`。
- OB 对完全覆盖的确定性模式增加条件属性映射。Burr 保留无条件属性。
- N 重跑相同选择流程，合成证据独立标记，禁止发布真实条件视图。

### 主要限制

当前采用单解释变量预测联合字段存在模式。H2 要求兼容布局及可直接迁移的类型化代码，尚未学习跨来源重编码。分块预测用于模型选择，未设置独立的选择后检验。实际收益仍需你独立评测。

已复核设计提案和 `.tmp/feedback.md` 四轮反馈，审计说明也已补入 `.tmp/plan.md`。
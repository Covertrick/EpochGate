# EpochGate

EpochGate 为工具调用型 Agent 提供单机可靠执行和证据感知决策。Worker 中断后，新 Worker 可以接管任务，查询目标端回执，再决定继续、重试或保留 `UNKNOWN`。工作台展示执行资格、状态变更和决策依据。

[快速开始](#快速开始) · [核心机制](#核心机制) · [实验证据](#实验证据) · [能力边界](#能力边界)

## 快速开始

需要 Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)。离线演示无需 Docker 或模型密钥。

```sh
uv run --locked --package epochgate-runtime egctl serve --demo-mode --port 8766
```

常规服务默认使用 `8765`。如果已经启动常规服务，可直接打开 [Research Lab](http://127.0.0.1:8765/#/research)。上面的命令将独立演示实例绑定到 `8766`，方便与常规服务同时运行。若启动时指定了其他端口，以终端 `serving` 后显示的地址为准。

打开 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)，在总览运行过期 Token 拒绝、幂等重放或崩溃恢复。运行详情可查看 Attempt、Effect、回执和恢复事件，实验分析可独立重算冻结归档。 [工作台截图](docs/observatory.md#验收截图) · [七分钟演示](docs/product/DEMO.md)

### 提交持久 Agent 任务

在两个终端分别启动控制面和独立 Worker，共用同一个数据目录。

```sh
uv run --locked --package epochgate-runtime egctl serve --port 8767 --data-dir .epochgate/decision-demo
uv run --locked --package epochgate-runtime python -m epochgate_runtime.durable_worker --data-dir .epochgate/decision-demo --receiver-url http://127.0.0.1:8767
```

打开 [http://127.0.0.1:8767/](http://127.0.0.1:8767/)，在「运行工作台 → 提交 Agent 计划」提交以下 JSON。Worker 会写入受控键值接收端，运行详情会显示决策轨迹与回执。

```json
{"plan":[{"step_id":"publish","effect":{"release-note":"candidate"}}],"budget":{"tools":5,"replans":2}}
```

配置 DeepSeek 后也可通过 `prompt` 和 `resources` 请求生成结构化计划。通用 DSH 编码工作台需要 DSH、模型凭据及 Runtime 可访问的 Docker Linux 引擎。 [API](docs/product/API.md) · [部署与 Windows Docker 排障](docs/product/DEPLOYMENT.md)

## 核心机制

| 模块 | 实现 |
| --- | --- |
| 持久执行 | SQLite WAL 保存任务、租约和决策轨迹。Worker 接管时递增 epoch；受控 HTTP 接收端在同一 SQLite 事务里校验租约、已登记提案、资源版本和业务前置条件，再写入效果与回执。 |
| 局部计划修复 | 用带读写集和业务前置条件的 DAG 表示计划。状态变化后沿依赖传播失效，采用受影响节点预先声明的替换，保留有效节点及已提交效果。 |
| 证据感知恢复与预算 | 先按授权、业务状态和接收端能力过滤动作，再比较工具、Token、重规划和延迟成本。接管后核对任务、步骤、载荷和回执摘要，证据不足时保留 `UNKNOWN`。 |

[决策策略](packages/runtime/src/epochgate_runtime/agent_decision.py) · [持久队列与接收端](packages/runtime/src/epochgate_runtime/durable.py) · [独立 Worker](packages/runtime/src/epochgate_runtime/durable_worker.py) · [架构说明](docs/product/Architecture.md)

## 实验证据

| 验证范围 | 结果 |
| --- | --- |
| 40 个冻结离线任务，5 种策略 | 局部修复与强语义基线均完成 **16/40**，重规划和工具请求数相同，局部修复保留了 **8/28** 个可保留节点。加入证据恢复后完成 **32/40**，未知结果从 20 降为 4，工具请求从 96 增至 136。离线评测没有模型调用。 [协议与逐任务报告](docs/agent/EVALUATION.md) |
| 一次真实 Coding Agent 任务 | DeepSeek Flash 实际改写临时仓库中的代码，在外部配置变化后修复计划并重跑 Docker 测试。最终 **4 项测试通过**，记录 **21,257 Token** 和 **14 次工具请求**。 [事件、补丁与独立验收](docs/agent/coding/report.json) |
| 27 格效果历史实验 | **27/27** 终态正确，**4 格**曾落地业务无效效果。提交时业务检查发现了这 4 格，配对调度与强对照的检出数相同。 [协议与冻结归档](experiments/effect_history/README.md) |

这批实验尚未证明跨任务族的泛化、Token 节省或延迟优势。 [完整评测与复现](docs/agent/EVALUATION.md) · [历史提交开销测量](docs/现行/基准/在线对照.md)

## 能力边界

- 事务保证覆盖使用共享 SQLite 的受控接收端。第三方 HTTP 的恢复取决于其幂等和查询契约，独立数据库通过可核验回执对账。
- 取消可记录进程退出和本地槽位释放。GPU 显存和 KV 缓存回收目前未采集。
- 持久 Agent Worker、通用 DSH 工作台和受控 Coding Agent 评测是不同的执行入口。 [架构与接入说明](docs/product/Architecture.md) · [可靠性核查](docs/agent/HARDENING.md)

```sh
uv run --locked pytest packages/runtime/tests -q
```

[CI 配置](.github/workflows/ci.yml) · [实验索引](experiments/README.md)

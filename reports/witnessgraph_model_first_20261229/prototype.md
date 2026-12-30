# WitnessGraph 模型主导建图原型 0.1

**模型决定提出哪条新关系，程序独立找反例，并核实最终图保留了哪条关系。** 第一版打通单列、跨表、无条件、全覆盖的一对一或多对一引用。模型可一次提出多条关系，原有语义底图和关联提名器均不参与首稿。只给错边时，验证器即使找到了正确目标也不会替模型写入。

独立分支 `codex/model-first`，基于 `v1.6-rc1`（`9b3f75b`）。入口是 `witnessgraph.model_first.run(registry, model=None, *, limits=Limits(), counts=False)`。默认的纯算法建图（L0）和 27B 自动增强入口保持原样。模型主导范围目前限于关联发现。实体身份仍由程序生成，业务角色文字只留作待验证提案。

## 一条命令看结果

在独立解压目录运行。使用 Python 3.12，需安装 duckdb、jsonschema、numpy、openpyxl、pyarrow、PyYAML，测试另需 pytest。压缩包带有运行所需的项目源码和新增测试，无需连接远端或提供密钥。建议用可写目录，程序在当前目录下使用 `.tmp` 暂存回读文件。

```powershell
python -B -m witnessgraph.model_first --demo
```

演示由固定模拟回复驱动。两个目标列都能查到全部 7 条记录。

| 模型提案 | 站点名称核对 | 实际导出 |
|---|---|---|
| 只提正确列 | 正确列 7/7，干扰列 0/7 | 1 条关系，6 个目标的计数合计 7 |
| 只提错误列 | 正确列 7/7，干扰列 0/7 | 0 条，找出的对手没有被模型提名 |
| 两列同样吻合时仍指定一列 | 两边都是 7/7 | 0 条，证据不足 |

复跑原型测试可用下面的命令。

```powershell
python -B -m pytest -q tests/test_model_first.py tests/test_model_first_chat.py
```

Windows 和远端 Linux 各通过 115 项离线测试。远端再设 `WG_V16_MODULES=none`，同一批 115 项加 10 项既有兼容检查共 125 项通过。兼容检查包括冻结原图、本体导出、损失记录和映射导出的四个摘要。没有运行真实基准、调用建图模型或传输业务数据。

## 设计与证据

| 阶段 | 程序文件 | 约束 |
|---|---|---|
| 物理输入和调用前检查 | `witnessgraph/model_first/__init__.py` | 还原数据，先检查表结构声明、范围和最低预算。先于语义候选生成调用模型 |
| 提案 | `protocol.py`、`chat.py` | 只提供字段和原始统计。未提名的字段组合也能提出。返回值只能含请求标识、源列、目标列和可选角色 |
| 主动反证 | `verify.py` | 对被提名的每个源列复测范围内其他表的所有列。寻找同号异义、漏行、重复和竞争证据。超出限制则暂缓 |
| 求解与交付 | `__init__.py`、`delivery.py` | 通过独立检查并由模型提名的关联进入联合求解，核对原生图、序列化回读、可读视图和计数。DAB 指供 DABstep 数据分析任务使用的导出格式 |
| 独立演示 | `__main__.py` | 新造数据与固定回复。可在没有模型服务的机器上复核 |

把旧的 `_full` 和 `discover_joins` 置为一调用就报错后，测试仍能交付一条旧程序从未提名的关系。另一组测试把正确列放到旧键搜索之外，程序检查 27 个列对后仍能交付。调换描述再打乱目标行顺序，结果随证据改变。以上只证明了代码允许新发现通过，尚未证明真实模型发现率或建图净收益。

## DeepSeek V4.1-1214 和 Qwen4-Max 怎么接入

两个候选模型共用 `ChatProposer`。它接受同步聊天补全函数，把表和字段缩写成 `t0`、`f0` 等请求内编号。严格检查原始回复，再恢复物理标识供原生验证与离线回放。未预设任何服务地址、密钥、价格和部署名。两个模拟部署对照验证了模型收到的消息逐字相同。真实接口、部署版本及参数兼容性尚未验证。

以下是接入函数的定义。真正调用它会把文件名、字段名、基础统计和可选样例交给传入的客户端。使用前需确认数据许可、部署名、推理设置和费用上限。调用方应关闭客户端自动重试。两个模型分别传入各自的同步 `create` 函数和实际部署名，复用同一个注册表及预算。若网关参数不同，在调用方转换。

```python
from witnessgraph.model_first import Limits, run
from witnessgraph.model_first.chat import ChatProposer

def propose_once(registry, create, deployment, timeout_s, max_tokens):
    limits = Limits(samples=0)
    turn = ChatProposer(create, model=deployment, timeout=timeout_s,
                        max_tokens=max_tokens, limits=limits)
    result = run(registry, turn, limits=limits)
    return result, turn.metadata, turn.reply
```

* 传入的函数须接受 `model`、`messages`、`timeout`、`max_tokens`。只接收单个正常结束的文本回答，截断、工具调用、拒答及非法结构均不交付关系。每个适配器实例最多发起一次调用。
* `metadata` 保留请求部署名、服务端报告的模型、结束原因和能拿到的词元用量。未返回的统计留空。检查失败要同时查看 `result.audit["issues"]` 与 `metadata`。字节和词元限制均不能代替费用控制。
* 若 `reply` 有值，在相同输入及相同限制下用 `run(registry, reply, limits=Limits(samples=0))` 重放，无新增模型调用。回放的是恢复完整字段标识后的结构化答复。不要把两个模型的答案互相传递。
* 真实试验先固定一个模型比较原流程、开放现有答案、模型先建图和独立智能体。另做同测量预算的纯规则扩展对照，以区分主动发现与多检查了几列的收益。之后在另一个模型上重复。记录模型独有正确项、交付损失、误报、失败和总费用。

## 三表离线回放与文件导出

在独立包的根目录用 Python 3.12 运行下段代码。它在 `.tmp` 下新建唯一目录，写出合成输入、一次消息请求、固定 JSON 回复、原生图、DAB 回读、审计和计数。第二次 `run` 会从同一注册表重新取物理清单，验证回复与请求相符。

```python
import json
from pathlib import Path
from tempfile import mkdtemp

from witnessgraph.canonical import canonical_json
from witnessgraph.model_first import run
from witnessgraph.registry import SourceRegistry

Path(".tmp").mkdir(exist_ok=True)
out = Path(mkdtemp(dir=".tmp", prefix="model-first-"))
data = out / "input"
data.mkdir()
keys = "P7 Q2 R4 S6 T3".split()
zones = "ember moss ember ocean moss".split()
for name, head, values, repeats in [
    ("trips", "ticket,mark,zone_label", zones, 2),
    ("ports", "glyph,zone_name", zones, 1),
    ("permits", "dial,zone_title", zones[1:] + zones[:1], 1),
]:
    rows = [(f"V{i}," if repeats == 2 else "") + f"{k},{values[i % 5]}"
            for i, k in enumerate(keys * repeats)]
    (data / f"{name}.csv").write_text("\n".join([head, *rows, ""]))

def save(name, obj):
    pretty = json.dumps(json.loads(canonical_json(obj)), indent=2, ensure_ascii=False)
    (out / name).write_text(pretty + "\n", encoding="utf-8")

registry = SourceRegistry(data).scan()
request = run(registry).messages
save("request.json", request)
inventory = json.loads(request[1]["content"])
fields = {(t["name"], f["name"]): f["id"] for t in inventory["tables"] for f in t["fields"]}
proposal = dict(source=fields["trips.csv", "mark"], target=fields["ports.csv", "glyph"], role="目的港提议")
save("reply.json", dict(request_id=inventory["request_id"], proposals=[proposal]))
result = run(registry, (out / "reply.json").read_text(encoding="utf-8"), counts=True)
assert result.audit["delivered"] == 1 and not result.audit["issues"]
for name, obj in [("native", result.graph), ("contract", result.contract),
                  ("audit", result.audit), ("counts", result.counts)]:
    save(name + ".json", obj)
print(out, result.audit["proposals"][0]["summary"]["expression"], result.counts)
```

旧发现器在这组三表上提名 0 条边。新路径只提 `trips.mark → ports.glyph`，实测全部四个跨表目标列。`permits.dial` 和 `ports.glyph` 都满足严格引用。按码取回描述，前者匹配 0/10，后者 10/10。五个码共享三种描述，排除了描述本身就是另一个唯一键。结果为一条 `NU`（源列允许重复、目标列唯一）的有条件发布关系。每个目标两行，共十行。把回复的目标改为 `permits.dial` 将得到 `WINNER_NOT_PROPOSED`，不会自动改交真边。

## 接口与审计

- 在线对接点是调用方注入的 `model(messages) -> str`，每轮至多调用一次。消息为两个包含 `role` 和 `content` 的对象。首稿只看物理标识、原始名称、序号、物理类型、行数、空值数及去重数。CSV 空串是实际字符串，核验时另行拒绝空白和缺失标记。`Limits(samples=2)` 可选每列前两行，最多三行，跳过空值和超过 64 字符的值，标记省略数。
- 固定回复使用同一 JSON（结构化文本）协议。顶层必须且只能有 `request_id` 和 `proposals`。提案只能有 `source`、`target` 和可选 `role`。两个端点使用清单中的完整 FieldRef ID，方向有意义。角色限短标签，留在审计中。重复键、未知字段、同表、重复提案、越界或畸形回复整批拒绝。请求标识绑定物理作用域和实际消息，允许相同输入重放。它不证明回复来自哪个模型。
- `audit.issues` 记录整轮错误。`audit.proposals` 保留合法提案的原顺序，标为 `REJECTED`、`PENDING` 或 `DELIVERED`。按源字段标识 查 `audit.searches`，再按目标字段标识 查 `probes`。其中包含覆盖与扇出计数，失败提案还可见首个反例位置，按去表头后的数据行从零计。`comparisons` 给出描述字段 ID、匹配数及首个差异。`winner` 仅表示复测支持的端点。
- `result.graph` 为原生 NativeGraph，`result.contract` 为已序列化并回读的 DAB。交付记录中的 `native` 和 `dab` 标识对应关系根，`summary` 来自 DAB 可读视图，包含表达式、列、粒度与策略。无合格提案时保留物理图。输入已变化或物理图无法交付时两个字段均为空。
- 开启 `counts=True` 只对实际交付边按目标列回读计数，包含未被引用的零组。该列可为唯一备用键，不要求等同于实体身份槽的选值。读数会输出目标键值，仅作本次快照核对，不发布业务指标。
- 默认预算为 65,536 字节请求、16,384 字节回复、16 条提案、256 个跨表列对、256 个描述比较、总计 100,000 个数据行。用 `Limits` 调整。超预算停止整批交付，不截前几项选优。行数上限在物理恢复后检查。字节限制不估算厂商分词或费用。

## 判定边界

1. 在 `build(mode="l0_dm")` 的真实物理绑定上工作。仅支持完整、非空、单表头、单块、单成员的 CSV/TSV，任何未覆盖的表、抽样、部分恢复、被抑制的布局都阻断整个范围。完整性依赖注册者的声明和恢复记账，无法从文件内容证明上游没有抽样。
2. 对每个被提名的源列扫描其他表的每一列，直接调用 `measure` 并复核目标列全域唯一性、两侧无缺失、全行与全键覆盖、恰好一对一行匹配。右侧允许有未引用的唯一键。既有的键搜索只服务原生身份与声明处理，不限定探测范围。未被模型提名的候选只作反证。
3. 来源依据可为随包提供的建表文件中已绑定、经物理映射核实的单列外键。建表文件可登记为 `SCHEMA_ONLY`（仅结构）或 `COMPLETE`（完整），业务表必须完整。否则要求同一源描述属性对所有严格候选可比，唯一胜者全等，其余逐行全异。沿用 rc1 的英文描述后缀，再要求相同前缀，完整文本、无数字、至少三种值且跨不同键重复。排除键名、声明键和与引用码重合的值。任何打平、部分相符、描述缺失或冲突均保留未决。该保守规则会漏掉唯一的人名等真描述。同步复制、相同分类或未登记的目标仍可能造成误判。
4. 仅将通过的提名交给 `generate → WitnessCEGIS → deterministic_review → finish_review → synthesize`。有复核变化时重解。没有模型加分、钉死主解或补造身份。检查最优验证解、关系与基数骨干，再走 G0–G8（原生图及导出回读检查）。核对原生视图、内连接、相等比较两端、槽、DAB 回读及关系根的可执行闭包。缺边、替换、多出的表连接 或回读异常会阻止整批关系交付。求解器的确定性只针对入池域，业务区分依据应同时查阅上一步审计。
5. 不覆盖复合键、自连接、条件、通用子图、跨文件折叠、外部适配器和 G9 快照提交。无真实模型评测。依赖 rc1 的私有物理绑定及描述匹配函数，接入其他版本需重新验证。

## 验证环境

| 环境 | Python | DuckDB | PyArrow | NumPy | jsonschema | openpyxl | PyYAML | pytest |
|---|---|---|---|---|---|---|---|---|
| Windows | 3.12.3 | 1.5.4 | 16.1.0 | 1.26.4 | 4.23.0 | 3.1.5 | 6.0.1 | 7.4.4 |
| Linux | 3.12.13 | 2.0.1 | 26.0.1 | 2.5.5 | 4.26.0 | 3.1.5 | 6.0.4 | 9.2.0 |

# WitnessGraph 第二轮设计独立评审

2026-12-15　｜　评审对象为 [第二轮设计 WG-SPEC-1.0](codex_63astramax_round2_core_algorithm_20261215.md)，即本次讨论的 v2。

**建议开始写代码，先验证一条从原始输入到可回读结果的完整路径。** 研究问题和求解语义已经足够清晰。证据如何计分、哪些候选相互竞争、如何在预算内完成反向求解，还需要用实验决定。建议暂缓铺开全部算子、三端完整适配和 27B 调用。

## 1. 可以直接保留的设计

- **身份与粒度分开。** 一个业务实体可以有多条来源记录。保留每条记录的定位符，才能发现零匹配与多匹配相互抵消的情况。[历史完整费用重构](codex_63astramax_design_critique_20261215.md#43-dabstep-提供了最直接的反例)中，138,236 笔交易形成 137,433 个匹配对，同时有 56,464 笔零匹配和 42,061 笔多匹配。
- **反例必须限定作用域。** 完整目标表缺失必需引用可以构成反例。目标表只给了样本时，同样的现象可能只能记为未知。Burr 的 [打包器](../baselines_eval/converters.py#L246) 默认每表最多 5,000 行，RBA 在当前协议下只有 schema。
- **反向查询也要验证。** 在固定候选、固定证据分数、证明有效的冲突子句、完整验证和搜索完成的条件下，首个通过硬验证的松弛最优解满足规格的最优性定义。反向查询不能跳过物理验证，也不能把超时记成无解。
- **保留 E0、L0-DM 和 L0-Full 的分工。** E0 只处理原始可恢复信息。分片归并、补建复合键、改变业务公式会改变语义，不能计入格式修复收益。

本地用 Python 3.12.3 重跑了 [check.py](phase0_reference_20261215/check.py) 和 [oracle_checks.py](phase0_reference_20261215/oracle_checks.py)。六类任务检查、128 组小域求解、128 组掩码对照通过，29 组在反向查询时产生额外反例。小域测试使用 6 个槽位、96 个原始赋值及合成因子。以下额外探针也不计入规格要求的 120 项独立行为测试。未重跑依赖远端目录的三端冒烟检查。

## 2. 首要缺口在证据定义

[§2.3](codex_63astramax_round2_core_algorithm_20261215.md#L466) 给出了 D、I、S 的求和、去重和优先顺序。还缺逐类证据到具体因子的映射。例如，同一来源列命中两个等值域目标，观测是否说明有业务关系，两个目标是否竞争同一个角色，关闭关系是否损失证据，均影响最终图。

我用 [参考求解器](phase0_reference_20261215/reference.py#L84) 做了一个敏感性检查。a、b 为两条可选边，四种组合都可行。每条边的结构成本取 1，只有 S 的计分方式发生变化。

| S 的定义 | 代表解 | 两条边在 Tier-1 最优集合中是否固定 |
|---|---|---|
| 只记录观测，S = 0 | 都关闭 | 均未固定 |
| 一个共享角色只记一次，S = 1[a 或 b] | 仅 b 激活 | 均未固定 |
| 两条候选各记一次，S = a + b | 都激活 | 均固定 |

这是三种假设计分方式的对照。最后一行展示了错误登记证据机会的后果，规格已经明确反对按候选重复领奖。现有参考包把因子作为外部输入，无法保证生成器真的遵守这条要求。

**建议第一批代码先写证据登记和因子生成。** 从业务角色或独立义务出发，记录来源、适用域、备选目标、允许并存与否、满足条件、OFF 与 UNRESOLVED 的得分、未知如何处理、完整性要求及反例作用域。先做复合引用、可选关系、同表角色三类。重复候选、复制同一条手册证据或重排 ID 后，语义分数与按语义归并的判定应保持不变。若物理执行会改变 Tier-1 分数，必须预计算或给出可证上界并重求解，不能只验证硬约束就发最优证书。

**区分两种“确定”。** [首轮 §2.5](codex_63astramax_design_critique_20261215.md#L549) 讨论所有硬可行解释。[本轮 §3.6](codex_63astramax_round2_core_algorithm_20261215.md#L1103) 讨论所有 Tier-1 最优解释。上表最后一行在后者下固定，在前者下没有固定。建议保留现有 Backbone，同时给关键契约记录 `hard_forced` 与 `evidence_optimal_fixed`，附候选裁剪信息。只有一个候选入围也可能造成后者成立。不得仅据此升级为直接发布。

## 3. 搜索能否完成高度依赖表示

我构造了 10 组互斥选择，每组最多选一条边，每条被选边贡献 1 分。共 3¹⁰ 个合法组合，最优值为 10。加入覆盖所有决策的冗余检查“总数不超过 10”，模拟登记范围过宽造成的耦合。这个检查不改变可行集。按参考实现默认 20 万节点和 30 秒预算，计时包括主解及反向查询。

| 表示 | 主解节点 | 总节点 | 本机一次观察 |
|---|---:|---:|---|
| 20 个开关，分量独立 | 71 | 1,411 | 0.047 秒，20/20 查询完成 |
| 20 个开关，统一检查范围 | 68,505 | 183,766 | 30 秒超时，完成 3/20 次反向查询 |
| 10 个三值槽位，同一统一检查范围 | 351 | 3,861 | 0.234 秒，10/10 查询完成 |

两种表示的反向查询数量不同，单看主解节点也有显著差异。结果只描述这个合成问题和未优化的参考实现。不能外推某个真实湖的耗时。

建议把确实互斥的备选项放进同一个有限域。不能证明独立的依赖必须保留。反向查询找到达到 Tier-1 门槛且通过全部硬验证的替代解即可停止，证明不存在替代解才需穷尽。保留已验证的主解，超时槽位单独标 UNKNOWN。记录每个真实分量的域大小、检查作用域、搜索节点、反向耗时和可完成比例。

## 4. 真实数据上的局部执行试验

仅使用公开的 payments.csv、merchant_data.json、fees.json。商户维表 30 个商户各一行，全部交易都可关联。固定卡组织、ACI、信用卡标志、境内外、账户类型、商户类别六个匹配属性，共 138,236 条来源记录、413 个不同签名、1,000 条目标规则。六个事实属性在此输入均非空。手工指定两种空数组解释，分别比较四条 SQL 路径。

| 空数组解释 | 直接逐笔连接 | 按事实签名匹配后回连 | 展开规则再逐笔等值连接 | 展开规则并按键预聚合后回连 |
|---|---:|---:|---:|---:|
| 空集 | 999.2 ms | 55.7 ms | 70.8 ms | 61.9 ms |
| 通配 | 1,784.4 ms | 66.7 ms | 115.3 ms | 78.7 ms |

- DuckDB 1.5.4，单线程，640 MB 内存限制。基础输入驻内存。每种解释轮换四条路径的顺序，首轮预热，取后三轮中位数。计入签名分组或规则展开、回连与目标 ID 列表物化，不计输入加载和事后差分校验。
- 对每种解释，四条路径逐笔排序后的目标 occurrence ID 多重集合完全相同。空集与通配两种解释分别产生 338 和 271,130 个匹配对。这个差异只测敏感性。手册 [第 95 行](../data/dabstep/context/manual.md#L95) 明确规定 null 通配，未明确规定空数组通配。
- 签名方案相对直接逐笔连接快约 **17.9 倍和 26.8 倍**，相对规则展开加预聚合只快 **1.11 倍和 1.18 倍**。后者利用各字段实际值域较小的特点，大值域下可能很昂贵。只有三次计时样本，不能宣称小差距稳定。
- 未计算延迟、月交易额、月欺诈率、实际金额归约，也没有自动提取条款。这里测的是单程序的局部执行计划，未测跨程序共享、完整费用规则、端到端建图、题目正确率或 H2 的总体增益。

因此 H2 的主要实验应保留较强 SQL 对照。用真实求解轨迹统计每轮可共享的候选数 q、签名数与原始行数之比、索引成本、缓存命中率和目标 ID 恢复成本。若大部分轮次 q=1，优先做跨轮缓存和精确回放，延后 Dense Zeta。签名安全性和经济性分别判断。

## 5. 两个可以立即落成回归测试的细节

1. [§8.4](codex_63astramax_round2_core_algorithm_20261215.md#L2408) 的 CSV 排序先比较主体行数，再比较类型、表头证据。对 `id,amount` 后接 `1,10` 和 `2,20`，若两种解释均进入排序，无表头得分前三项为 (1,1,3)，正确表头为 (1,1,2)。建议在共享的主体区间比较结构，再用首行类型突变和表头证据选择布局。另测纯数字、全字符串和年份列。
2. [bind.py](phase0_reference_20261215/bind.py#L42) 在本地接受了 JOIN 节点 n5 把自己的 n5 作为 multi_match_reducer 的输入。它检查了 ID 是否存在。生产门还需检查 reducer 的聚合类型、引用方向及策略求值依赖，拒绝语义自引用。合法的下游聚合可显式引用上游匹配结果，需区分元数据标注与真正的执行依赖。

## 6. 第一个里程碑与扩展条件

| 验证目标 | 首批材料 | 判断依据 |
|---|---|---|
| H1 质量 | 合成复合键、相同值域的错误目标、可合法不匹配、同表角色，再接一个公开结构湖 | 同候选、证据、预算和编译器下，比较局部选择、联合求解仅排除当前完整赋值、联合求解传播精简冲突。报告候选召回、入围后选择正确率、错误承诺、弃权、覆盖率 |
| H1 正确性与成本 | 可穷举小样本、缺数据、冲突、超时、过宽 scope | 完整赋值排除与精简冲突在求完时最优目标及 Backbone 一致。不得误删合法解、虚报确定或静默遗失已有快照。报告被排除赋值、重求次数和时间 |
| H2 执行 | 真实六属性探针、含重复 ID 和空值的合成数据、高基数反例、实际候选轨迹 | 逐笔多重集合精确一致。把执行计划选择与跨候选复用分别计时。用相同计划但禁用共享的对照隔离复用收益 |
| 交付 | 一个最小可回读目标、一个失败回滚案例，E0 单列 | 建图、验证、目标回读能定位到同一份证据。格式修复与语义增加分账 |

**建议调整 §21 的实现先后顺序。** 先完成输入边界、最小 IR、证据因子、直接验证器、联合求解与反向检查、单端回读。若正确候选很少入围，先修候选生成。若入围充足、联合求解主要靠弃权减少错误，检查覆盖率和证据定义。若完整赋值排除和精简冲突都求完，两者应同解，精简的价值主要看成本与限时完成率。验证这条路径后再扩大格式覆盖、落地三端和完整 Phase 1 验收。RBA 用于检查缺实例时的证据边界，DABstep 的 57/57 仍为事后解释的可达性参照。

本次没有接入远端、调用建图模型、读取封存任务或运行官方评分。下附可复验的独立探针，未改动工程代码。

## 附录　复验

在项目根目录，以独立 Python 进程分别运行以下片段。建议使用 Python 3.12、NetworkX 3.3、DuckDB 1.5.4，并加 `-B`。处于相同资源约束下，墙钟和超时前完成的节点数仍会随机器负载变化。

- 评审正文 SHA-256 前缀为 `b770c167536a5b99`，参考求解器为 `bb448b0453384618`。
- 三个公开输入的 SHA-256 前缀分别为 payments.csv `5fbb26210a45427d`、merchant_data.json `f158e834de27ee84`、fees.json `9a833666ae9be5a8`。

<details>
<summary>证据登记敏感性，True 表示该槽位在 Tier-1 最优解中固定</summary>

```python
import sys
from itertools import product
sys.path.insert(0, "reports/phase0_reference_20261215")
import reference as r

domains = {"a": (0, 1), "b": (0, 1)}
for name, units in [
    ("observations", lambda a,b: 0),
    ("shared_role", lambda a,b: int(a or b)),
    ("per_edge", lambda a,b: a+b),
]:
    rows = {(a,b): (0,0,units(a,b),0,0,-a-b)
            for a,b in product(*domains.values())}
    score,h,alts,_ = r.witness_cegis(
        domains, [r.Factor(("a","b"), rows)], lambda h: None)
    print(name, h, {i: v is None for i,v in alts.items()})
```

</details>

<details>
<summary>二元选择与检查范围</summary>

```python
import sys,time
sys.path.insert(0,'reports/phase0_reference_20261215')
import reference as r
from itertools import product
def case(n,global_scope):
    ds={i:(0,1) for i in range(n*2)}
    fs=[r.Factor((i,),{(x,):(0,0,x,0,0,-x) for x in (0,1)}) for i in ds]
    for i in range(n):
        fs.append(r.Factor((2*i,2*i+1),{ab:r.ZERO for ab in [(0,0),(0,1),(1,0)]}))
    scopes=[tuple(ds)] if global_scope else []
    def sep(h):
        if global_scope and sum(h.values())>n:
            return tuple(h.items())
        return None
    base=r.maximize
    nodes=[0];iters=[]
    def metered(d,f,c,tick,*args):
        def count():
            tick()
            nodes[0]+=1
        res=base(d,f,c,count,*args)
        iters.append(nodes[0])
        return res
    r.maximize=metered
    t=time.monotonic()
    try:
        score,h,alts,cuts=r.witness_cegis(ds,fs,sep,scopes=scopes)
        assert score[2]==n and all(v is not None for v in alts.values())
        status="OK"
    except TimeoutError:
        status="budget"
    finally:
        r.maximize=base
    print('pairs',n,'single scope' if global_scope else 'split','main_nodes',iters[:1],'probes_done',max(0,len(iters)-1),'total_nodes',nodes[0],status,'elapsed',round(time.monotonic()-t,3),flush=True)
for n in [6,8,10]:
    case(n,False)
    case(n,True)
```

</details>

<details>
<summary>合并互斥选择</summary>

```python
import sys,time
sys.path.insert(0,'reports/phase0_reference_20261215')
import reference as r
base=r.maximize
n=10
ds={i:('00','01','10') for i in range(n)}
fs=[r.Factor((i,),{(x,):(0,0,int(x!='00'),0,0,-int(x!='00')) for x in ds[i]}) for i in ds]
def sep(h):
    if sum(v!='00' for v in h.values())>n:
        return tuple(h.items())
    return None
nodes=[0]
iters=[]
def metered(d,f,c,tick,*args):
    def count():
        tick()
        nodes[0]+=1
    res=base(d,f,c,count,*args)
    iters.append(nodes[0])
    return res
r.maximize=metered
t=time.monotonic()
try:
    score,h,alts,cuts=r.witness_cegis(ds,fs,sep,scopes=[tuple(ds)])
    assert score[2]==n and all(v is not None for v in alts.values())
    print(score,h,"total_nodes",nodes[0],"main_nodes",iters[0],round(time.monotonic()-t,4))
finally:
    r.maximize=base
```

</details>

<details>
<summary>六属性 SQL 差分，fast 为展开后预聚合，fast2 为展开后逐笔连接</summary>

```python
import duckdb as duck, time, statistics as st
db=duck.connect(':memory:',config={"threads":1,"memory_limit":"640MB","temp_directory":""})
q=db.execute
print('duckdb',duck.__version__)
q("""create temp table tx as
select row_number() over() as rid, p.card_scheme, p.aci, p.is_credit::boolean is_credit,
(p.issuing_country=p.acquirer_country) intracountry,m.account_type,m.merchant_category_code
from read_csv_auto('data/dabstep/context/payments.csv') p
join read_json_auto('data/dabstep/context/merchant_data.json') m using(merchant)""")
q("""create temp table rules as select row_number() over() as tid,* from read_json_auto('data/dabstep/context/fees.json')""")
print(q("select count(*),count(distinct columns(*)) from tx").fetchall())
print(q('select count(*),count(distinct ID),count(*) filter(where card_scheme is null),count(*) filter(where is_credit is null),count(*) filter(where intracountry is null),count(*) filter(where len(aci)=0 or len(account_type)=0 or len(merchant_category_code)=0) from rules').fetchall())
keys="card_scheme,aci,is_credit,intracountry,account_type,merchant_category_code"
print("G",q(f"select count(*) from (select distinct {keys} from tx)").fetchone())
assert q("select count(*) from tx where "+" or ".join(s+" is null" for s in keys.split(','))).fetchone()[0]==0
for allow_empty in (False,True):
    cond='x.card_scheme=r.card_scheme AND (r.is_credit IS NULL OR x.is_credit=r.is_credit) AND (r.intracountry IS NULL OR x.intracountry=r.intracountry)'
    for col in ['aci','account_type','merchant_category_code']:
        cond+=f" AND (r.{col} IS NULL OR list_contains(r.{col},x.{col})"+(f" OR len(r.{col})=0" if allow_empty else "")+")"
    sigkeys=','.join('x.'+s for s in keys.split(','))
    bag='list_sort(list(r.tid::integer) filter(where r.tid is not null))'
    direct=f"select x.rid, {bag} as ids from tx x left join rules r on {cond} group by x.rid"
    compressed=f"""with sig as (select distinct {keys} from tx),
    mapped as (select {sigkeys},{bag} as ids from sig x left join rules r on {cond} group by {sigkeys})
    select tx.rid,mapped.ids from tx join mapped using({keys})"""
    dims=" cross join ".join([f"(select distinct {c} from tx) d{i}" for i,c in enumerate(keys.split(',')) if c!='card_scheme'])
    dimq="select * from "+dims
    right=f"""select r.card_scheme, x.*, r.tid from rules r cross join ({dimq}) x where {cond.split(' AND ',1)[1]}"""
    fast=f"""with expanded as ({right}),
    matched as (select {keys}, list_sort(list(tid::integer)) ids from expanded group by {keys})
    select tx.rid, matched.ids from tx left join matched using({keys})"""
    fast2=f"""with expanded as ({right})
    select tx.rid,{bag} as ids from tx left join expanded r using({keys}) group by tx.rid"""
    cases=[('direct',direct), ('signature',compressed),('fast',fast),('fast2',fast2)]
    stats={nm:[] for nm,query in cases}
    print('wildcard',allow_empty,'expanded N',q('select count(*) from ('+right+')').fetchone(),flush=True)
    for it in range(4):
        for nm,query in (cases[it:]+cases[:it]):
            start=time.perf_counter()
            q("create or replace temp table "+nm+" as "+query)
            stats[nm].append(round(time.perf_counter()-start,4))
        for nm,_ in cases[1:]:
            assert q(f"select count(*) from direct full join {nm} using(rid) where direct.rid is null or {nm}.rid is null or direct.ids is distinct from {nm}.ids").fetchone()==(0,)
    print('wildcard',allow_empty,q('select count(*),count(distinct rid),sum(len(ids)),count(*) filter(where ids is null) from direct').fetchone(),stats, {k:st.median(v[1:]) for k,v in stats.items()},flush=True)
```

</details>

# WitnessGraph v1 最小复现记录

审查时间为 2026 年 12 月 16 日。以下为审查时在项目根目录内存执行的片段，使用 Python 3.12.3、DuckDB 1.5.4、PyArrow 16.1.0。前三类复现使用合成常量和表，最后一类只读已归档契约。没有建图、发起模型请求或运行基准评分。

示例记录的是修复前的现象。编写回归测试时，断言应使用业务期望值。内部函数演示用于定位具体分支，不等同于触发了全部端到端调用路径。

## 1. 按不同范围计算比率

应得到单独计数 2、比率 2/3。实际为 COUNT_ROWS 2、RATIO 1.0，两个状态均为 OBSERVED。

```python
from hashlib import sha256
from types import SimpleNamespace
from witnessgraph.ir import make, SourceRef, FieldRef, Completeness as C
from witnessgraph.induction.reconcile import slice_clauses
from witnessgraph.induction.symbols import LocalSymbolRegistry
from witnessgraph.induction.lowering import lower_doc
from witnessgraph.induction.replay import replay
import pyarrow as pa
text="Calculate the ratio of records with x greater than 1 to all records.\n"
source=make(SourceRef,kind='csv',path='a.csv',sha256=sha256(b'x\n1\n2\n3\n').hexdigest(),locator='{}',completeness=C.COMPLETE)
doc=make(SourceRef,kind='md',path='d.md',sha256=sha256(text.encode()).hexdigest(),locator='{}',completeness=C.COMPLETE)
field=make(FieldRef,owner=source.id,ordinal=0,raw='x',name='x',dtype='INT64',unit=None,nullable=False,lineage=(source.id,))
reg=LocalSymbolRegistry('DocClauseToAST',[doc,source,field])
ev=next(iter(slice_clauses(doc,text))).evidence(doc,'scope')
e=reg.add_evidence(ev,'DOC',text)
s=reg.add_symbol(source,e);f=reg.add_symbol(field,e)
k=reg.literal(1,'INT64',e,'DOC_LITERAL')
def expression(*ops):
 return dict(nodes=[[list(node),['e0']] for node in ops],root=f'n{len(ops)-1}',key=[],grain=[],policies=[],guard=None)
r=SimpleNamespace(members=[SimpleNamespace(scan=lambda cols:pa.table({'x':[1,2,3]}).select(cols))])
ops=[('SCAN',s),('COL','n0',f),('LIT',k),('GT','n1','n2'),('FILTER','n0','n3'),('COUNT_ROWS','n4')]
for expr in (ops,ops+[('COUNT_ROWS','n0'),('RATIO','n5','n6')]):
 p=lower_doc(reg,expression(*expr))
 obs=replay(p,{source.id:r},reg.objects)
 print(p.result.op,p.result.dtype,obs.status,obs.values.to_pylist(),obs.values.type)
```

## 2. 含 NULL 的签名压缩聚合

混合缺失时逐行为 23，压缩为 26。无缺失时均为 66。全缺失时两者均为 NULL。

```python
import duckdb,pyarrow as pa
from witnessgraph.verify.indexes import ColumnarIndex
from witnessgraph.verify.signatures import SignatureSpec,group_facts
from witnessgraph.verify.replay import Replay
from decimal import Decimal
db=duckdb.connect(':memory:',config={'threads':1,'enable_external_access':False})
print('duckdb',duckdb.__version__, 'pyarrow',pa.__version__)
for nums in [[10,None],[10,20],[None,None]]:
 tbl=pa.table({'k':[1,1],'amt':pa.array(nums,type=pa.int64())})
 targets=pa.table(dict(k=[1],a=[2],b=[3]))
 with ColumnarIndex(tbl,con=db) as idx:
  spec=SignatureSpec(('k',),measures=('amt',))
  g=group_facts(idx,spec)
  with Replay(db,g,targets) as replay:
   hit=replay.match('x.k=y.k')
   val=g.linear_sum(db,hit,targets,'amt','a','b')
   sql=db.sql(f'SELECT sum(2*amt+3) FROM {idx.table}').fetchone()[0]
   print(nums,'row',sql,'compressed',val,'weight',g.table['__weight'].to_pylist(),'nonnull',g.table['__count_amt'].to_pylist())
db.close()
```

## 3. 除法精度与 NULL 策略

分子为 9007199254740993.00，除以 1 后得到 double 类型的 9007199254740992.0。EQ 的 SQL3VL、WILDCARD、ERROR 分别得到 NULL、true、NULL。

```python
from decimal import Decimal
import duckdb,pyarrow as pa
from types import SimpleNamespace as T
from witnessgraph.induction.replay import _scalar
from witnessgraph.induction.lowering import control
from witnessgraph.induction.schemas import CAPS
obj={'a':T(id='a',op='LIT',args=['num']), 'b':T(id='b',op='LIT',args=['den']), 'num':T(value_json='{"$decimal":"9007199254740993.00"}'), 'den':T(value_json='{"$decimal":"1.00"}')}
q=T(id='d',op='DIV',args=['a','b'])
s=_scalar(q,obj,{})
db=duckdb.connect(':memory:',config={'threads':1,'enable_external_access':False})
r=db.sql(f'SELECT {s}').to_arrow_table()
print(s,str(r[0].type),r.column(0)[0].as_py(),str(Decimal('9007199254740993.00')/Decimal('1.00')))
print(control('empty_collection_policy').domain,control('null_policy').domain)
obj['den'].value_json='null'
y=T(id='d',op='EQ',args=['a','b'])
exprs=[_scalar(y,obj,{('d','null_policy'):m}) for m in ('SQL3VL','WILDCARD','ERROR')]
print(exprs,db.sql('SELECT '+','.join(exprs)).fetchone())
db.close()
```

## 4. 空集合策略

EMPTY_SET、WILDCARD、ERROR 依次得到 false、true、false。第三项没有报错。

```python
from types import SimpleNamespace as T
import duckdb,pyarrow as pa
from witnessgraph.induction.replay import _scalar
from witnessgraph.induction.lowering import control
a=T(id='one',op='LIT',args=['value'])
b=T(id='lst',op='COL',args=['source','items'])
index={'value':T(value_json='1'),'one':a,'lst':b,'items':T(id='items',dtype='list<item: int64>')}
test=T(id='m',op='MEMBER_OF',args=['one','lst'])
sql=[_scalar(test,index,{('m','empty_collection_policy'):m}) for m in ('EMPTY_SET','WILDCARD','ERROR')]
db=duckdb.connect(':memory:',config={'threads':1,'enable_external_access':False})
print('Empty list',sql,db.sql('SELECT '+','.join(sql)+' FROM (SELECT []::BIGINT[] AS items)').fetchone())
print('Scope',control('empty_collection_policy').domain)
db.close()
```

## 5. 多根解析和类型校验

长度 3 的有序请求中 36/60 返回不完整，长度 4 和 5 均有 120/120 不完整。外层截断标记均为零。给 n343 提供非法数值后 executable 为 true。给 n566 提供合法金额 77 后，仍被 UNOBSERVABLE 检查阻止执行。

```python
import json
from pathlib import Path
from itertools import permutations
from witnessgraph.runtime.catalog import WitnessGraphLayer
file = Path('reports/witnessgraph_v1_attribution_20261216/evidence.json')
graph = json.loads(file.read_text(encoding='utf-8-sig'))['open200_graph']
layer = WitnessGraphLayer(graph)
keys = ['n479','n486','n490','n566','n527']
for n in range(1, 6):
    rows = [layer.resolve(list(t)) for t in permutations(keys, n)]
    print(n, len(rows), sum(not r['complete'] for r in rows), sum(bool(r.get('truncated')) for r in rows))
case = layer.resolve(keys[:3])
print(case['roots'], case['missing'], case['complete'], case.get('truncated'))
for key, params in [('n343',{'n338':'bad','n340':'bad','pn120':'CC'}),('n566',{'n556':77})]:
    case = layer.resolve([key], {'params':params})
    print(key, case['complete'], case['executable'], [r['status'] for r in case['checks']])
```


"""Apply ordered ALTER TABLE operations to the physical declaration registry."""
from dataclasses import replace

from .sql_tokens import _balanced, _columns, _format, _id, _tokens


def _references(schema, table):
    for t in schema.tables.values():
        for i,fk in enumerate(t.foreign_keys):
            try:
                if fk.target == table.name or schema.resolve(fk.target,t.name) is table:
                    yield t,i,fk
            except KeyError:
                continue


def _rename_column(schema, t, old, name, token):
    def renamed(cols):
        return tuple(name if c==old else c for c in cols)
    def sql(text):
        return _format([token if _id(x)==old else x for x in _tokens(text)])

    if old not in t.columns or name in t.columns:
        raise ValueError("invalid column rename")
    t.columns = dict(zip(renamed(t.columns),t.columns.values()))
    t.primary_key = renamed(t.primary_key)
    t.not_null = set(renamed(t.not_null))
    t.generated_ids = set(renamed(t.generated_ids))
    t.unique = [renamed(cols) for cols in t.unique]
    t.unique_nulls_equal = {renamed(cols) for cols in t.unique_nulls_equal}
    if old in t.enums:
        t.enums[name] = t.enums.pop(old)
    t.checks = [sql(s) for s in t.checks]
    t.constraints = {k:sql(s) for k,s in t.constraints.items()}
    t.constraint_columns = {k:renamed(v) for k,v in t.constraint_columns.items()}
    t.foreign_keys = [replace(fk,columns=renamed(fk.columns)) for fk in t.foreign_keys]
    for owner,i,fk in _references(schema,t):
        owner.foreign_keys[i] = replace(fk,referenced=renamed(fk.referenced))


def _drop_constraint(t, name, optional):
    sql = t.constraints.pop(name,None)
    if sql is None:
        if optional:
            return
        raise ValueError(f"unknown constraint {name}")
    local = t.constraint_columns.pop(name,())
    words = _tokens(sql)
    op = words[0].upper()
    if op == "PRIMARY":
        t.primary_key = ()
    elif op == "UNIQUE":
        cols = local or _columns(words,words.index("("))[0]
        t.unique.remove(cols)
        t.unique_nulls_equal.discard(cols)
    elif op in ("FOREIGN","REFERENCES"):
        t.foreign_keys = [fk for fk in t.foreign_keys if fk.name != name]
    elif op == "CHECK":
        t.checks.remove(_format(_balanced(words,1)[0]))
    elif op == "NOT":
        t.not_null.difference_update(local)


def alter_table(schema, table, action, declare):
    op = [x.upper() for x in action]
    if op[0] == "ADD":
        j = 2 if op[1] == "COLUMN" else 1
        if op[j:j+3] == ["IF","NOT","EXISTS"]:
            j += 3
            if _id(action[j]) in table.columns:
                return
        pos = j+2 if op[j] == "CONSTRAINT" else j
        if op[pos] in ("EXCLUDE","LIKE"):
            schema.unsupported.append(_format(action))
        else:
            declare(table,action[j:])
    elif op[0] == "ALTER":
        j = 2 if op[1] == "COLUMN" else 1
        col = _id(action[j])
        if col not in table.columns:
            raise ValueError(f"missing column {col}")
        if op[-3:] == ["SET","NOT","NULL"]:
            table.not_null.add(col)
        elif op[-3:] == ["DROP","NOT","NULL"]:
            table.not_null.discard(col)
        elif "IDENTITY" in op[j+1:] or "NEXTVAL" in op[j+1:]:
            if "DROP" in op[j+1:]:
                table.generated_ids.discard(col)
            else:
                table.generated_ids.add(col)
        elif "TYPE" in op[j+1:]:
            end = op.index("USING") if "USING" in op else len(op)
            table.columns[col] = _format(action[op.index("TYPE",j+1)+1:end])
            table.enums.pop(col,None)
        elif "DEFAULT" not in op:
            schema.unsupported.append(_format(action))
    elif op[:2] == ["DROP","CONSTRAINT"]:
        optional = op[2:4] == ["IF","EXISTS"]
        _drop_constraint(table,_id(action[4 if optional else 2]),optional)
    elif op[:2] == ["RENAME","CONSTRAINT"]:
        old, name = _id(action[2]), _id(action[4])
        table.constraints[name] = table.constraints.pop(old)
        table.constraint_columns[name] = table.constraint_columns.pop(old,())
        table.foreign_keys = [replace(fk,name=name) if fk.name==old else fk for fk in table.foreign_keys]
    elif op[:2] == ["RENAME","TO"]:
        prefix,sep,_ = table.name.rpartition(".")
        name = prefix+sep+_id(action[2])
        if name in schema.tables:
            raise ValueError("duplicate renamed table")
        for owner,i,fk in _references(schema,table):
            owner.foreign_keys[i] = replace(fk,target=name)
        schema.tables[name] = schema.tables.pop(table.name)
        table.name = name
    elif op[0] == "RENAME":
        j = 2 if op[1]=="COLUMN" else 1
        _rename_column(schema,table,_id(action[j]),_id(action[j+2]),action[j+2])
    elif op[0] == "DROP":
        start = 2 if op[1]=="COLUMN" else 1
        optional = op[start:start+2]==["IF","EXISTS"]
        col = _id(action[start+2 if optional else start])
        if optional and col not in table.columns:
            return
        del table.columns[col]
        table.not_null.discard(col)
        table.generated_ids.discard(col)
        table.enums.pop(col,None)
        if col in table.primary_key:
            table.primary_key = ()
        table.unique = [k for k in table.unique if col not in k]
        table.unique_nulls_equal.intersection_update(table.unique)
        table.foreign_keys = [fk for fk in table.foreign_keys if col not in fk.columns]
        table.checks = [test for test in table.checks if col not in map(_id,_tokens(test))]
    elif op[0] not in ("OWNER","VALIDATE"):
        schema.unsupported.append(_format(action))

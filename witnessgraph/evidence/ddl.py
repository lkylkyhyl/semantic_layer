"""Non-executing DDL reader. Token boundaries and nested parentheses survive quoted punctuation."""
from dataclasses import dataclass, field, replace

from .sql_tokens import (_COL_CONSTRAINTS, _TABLE_CONSTRAINTS, _balanced, _columns, _format, _id,
                         _name, _split, _tokens)
from .alter import alter_table


@dataclass(frozen=True, slots=True)
class ForeignKey:
    columns: tuple
    target: str
    referenced: tuple
    match: str = "SIMPLE"
    name: str | None = None
    actions: str = ""

    @property
    def pairs(self):
        return tuple(zip(self.columns, self.referenced, strict=True))


@dataclass(slots=True)
class TableDDL:
    name: str
    columns: dict = field(default_factory=dict)
    primary_key: tuple = ()
    unique: list = field(default_factory=list)
    unique_nulls_equal: set = field(default_factory=set)
    not_null: set = field(default_factory=set)
    checks: list = field(default_factory=list)
    foreign_keys: list = field(default_factory=list)
    enums: dict = field(default_factory=dict)
    exported_columns: tuple = ()
    constraints: dict = field(default_factory=dict)
    constraint_columns: dict = field(default_factory=dict)
    bindings: dict = field(default_factory=dict)
    generated_ids: set = field(default_factory=set)

    @property
    def ddl_columns(self):
        return tuple(self.columns)

    @property
    def bindable_columns(self):
        return tuple(c for c in self.columns if c in self.bindings or c in self.exported_columns)

    @property
    def unavailable_columns(self):
        return tuple(c for c in self.columns if c not in self.bindable_columns)

    def declaration(self):
        return dict(columns=self.columns, primary_key=self.primary_key, unique=self.unique,
                    unique_nulls_equal=sorted(self.unique_nulls_equal),constraints=self.constraints,
                    not_null=sorted(self.not_null), checks=self.checks, enums=self.enums,
                    foreign_keys=self.foreign_keys, exported_columns=self.exported_columns,
                    bindable_columns=self.bindable_columns, unavailable_columns=self.unavailable_columns,
                    **({"generated_ids":sorted(self.generated_ids)} if self.generated_ids else {}))

    def bind(self, exported):
        self.exported_columns = tuple(exported)
        self.bindings.clear()
        for name in self.columns:
            if name in self.exported_columns:
                self.bindings[name] = name
                continue
            matches = [x for x in self.exported_columns if x.casefold()==name.casefold()]
            if len(matches)==1 and sum(k.casefold()==name.casefold() for k in self.columns)==1:
                self.bindings[name] = matches[0]
        return self


@dataclass(slots=True)
class Schema:
    tables: dict = field(default_factory=dict)
    enums: dict = field(default_factory=dict)
    unsupported: list = field(default_factory=list)

    def resolve(self, name, owner=""):
        if name in self.tables:
            return self.tables[name]
        qualified = owner.rpartition(".")[0] + "." + name
        if qualified in self.tables:
            return self.tables[qualified]
        found = [t for key, t in self.tables.items() if key.rsplit(".", 1)[-1] == name]
        if not found:
            found = [t for k,t in self.tables.items() if k.casefold()==qualified.casefold()]
        if not found:
            found = [t for k,t in self.tables.items() if name.casefold() in
                     (k.casefold(),k.rsplit(".",1)[-1].casefold())]
        if len(found) != 1:
            raise KeyError(f"unresolved or ambiguous table {name}")
        return found[0]

    def bind(self, exported):
        for key, columns in exported.items():
            self.resolve(key).bind(columns)
        return self


def _declaration(table, tokens):
    words = [t.upper() for t in tokens]
    i = 0
    local = ()
    if words[0] not in _TABLE_CONSTRAINTS:
        col = _id(tokens[0])
        if col in table.columns:
            raise ValueError(f"duplicate column {col}")
        i = 1
        while i < len(tokens) and words[i] not in _COL_CONSTRAINTS:
            if tokens[i] == "(":
                _, i = _balanced(tokens, i)
            else:
                i += 1
        if i == 1:
            raise ValueError(f"missing datatype of {col}")
        table.columns[col] = _format(tokens[1:i])
        if words[1] in ("SERIAL","BIGSERIAL","SMALLSERIAL") or "NEXTVAL" in words[i:]:
            table.generated_ids.add(col)
        if words[1] == "ENUM":
            body, _ = _balanced(tokens, 2)
            table.enums[col] = tuple(t[0][1:-1].replace("''", "'") for t in _split(body))
        local = (col,)
    name = None
    while i < len(tokens):
        kw = words[i]
        i += 1
        if kw == "CONSTRAINT":
            name = _id(tokens[i])
            table.constraints[name] = _format(tokens[i+1:])
            table.constraint_columns[name] = local
            i += 1
        elif kw in ("PRIMARY", "UNIQUE", "FOREIGN"):
            if words[i:i+1] == ["KEY"]:
                i += 1
            same_nulls = words[i:i+3] == ["NULLS", "NOT", "DISTINCT"]
            if same_nulls:
                i += 3
            elif words[i:i+2] == ["NULLS", "DISTINCT"]:
                i += 2
            cols = local
            if tokens[i:i+1] == ["("]:
                cols, i = _columns(tokens, i)
            if not cols:
                raise ValueError(f"missing {kw} columns")
            if kw == "PRIMARY":
                if table.primary_key and table.primary_key != cols:
                    raise ValueError("conflicting primary keys")
                table.primary_key = cols
                table.not_null.update(cols)
            elif kw == "UNIQUE":
                table.unique.append(cols)
                if same_nulls:
                    table.unique_nulls_equal.add(cols)
            else:
                local = cols
            if kw != "FOREIGN":
                name = None
        elif kw == "REFERENCES":
            target, i = _name(tokens, i)
            remote = ()
            if tokens[i:i+1] == ["("]:
                remote, i = _columns(tokens, i)
            match = "SIMPLE"
            if words[i:i+1] == ["MATCH"]:
                match, i = words[i+1], i+2
            actions = []
            while words[i:i+1] == ["ON"]:
                start = i
                i += 4 if words[i+2] in ("SET", "NO") else 3
                actions.extend(tokens[start:i])
            table.foreign_keys.append(ForeignKey(local, target, remote, match, name, _format(actions)))
            name = None
        elif kw in ("IDENTITY","AUTO_INCREMENT","AUTOINCREMENT") and local:
            table.generated_ids.update(local)
        elif kw == "NOT" and words[i:i+1] == ["NULL"]:
            table.not_null.update(local)
            i += 1
        elif kw == "CHECK":
            body, i = _balanced(tokens, i)
            table.checks.append(_format(body))
            name = None
        elif kw == "(":
            _, i = _balanced(tokens, i-1)


def parse_ddl(text: str) -> Schema:
    schema = Schema()
    for stmt in _split(_tokens(text), ";"):
        w = [x.upper() for x in stmt]
        if len(w)<2:
            schema.unsupported.append(_format(stmt))
            continue
        if w[0] == "CREATE" and w[1] in ("TEMP", "TEMPORARY", "UNLOGGED"):
            del stmt[1], w[1]
        if w[:2] == ["CREATE", "TYPE"]:
            name, i = _name(stmt, 2)
            if w[i:i+2] == ["AS", "ENUM"]:
                body, _ = _balanced(stmt, i+2)
                schema.enums[name] = tuple(x[0][1:-1].replace("''", "'") for x in _split(body))
            else:
                schema.unsupported.append(_format(stmt))
        elif w[:2] == ["CREATE", "TABLE"]:
            name, i = _name(stmt, 5 if w[2:5] == ["IF", "NOT", "EXISTS"] else 2)
            if name in schema.tables and w[2] == "IF":
                continue
            if name in schema.tables:
                raise ValueError(f"duplicate table {name}")
            if w[i:i+1] != ["("]:
                schema.unsupported.append(_format(stmt))
                continue
            body, end = _balanced(stmt,i)
            if w[end:end+1] == ["AS"]:
                schema.unsupported.append(_format(stmt))
                continue
            schema.tables[name] = table = TableDDL(name)
            for declaration in _split(body):
                words = [k.upper() for k in declaration]
                op = 2 if words[0]=="CONSTRAINT" else 0
                if words[op] in ("LIKE","EXCLUDE"):
                    schema.unsupported.append(_format(declaration))
                else:
                    _declaration(table,declaration)
        elif w[:2] == ["ALTER", "TABLE"]:
            i = 4 if w[2:4] == ["IF", "EXISTS"] else 2
            name, i = _name(stmt, i + int(w[i] == "ONLY"))
            if name not in schema.tables and w[2:4] == ["IF","EXISTS"]:
                try:
                    schema.resolve(name)
                except KeyError:
                    continue
            table = schema.resolve(name)
            for action in _split(stmt[i:]):
                alter_table(schema,table,action,_declaration)
        elif w[:3] == ["CREATE", "UNIQUE", "INDEX"]:
            start = w.index("ON")+1
            name, i = _name(stmt, start + int(w[start]=="ONLY"))
            if w[i:i+1] == ["USING"]:
                i += 2
            body, end = _balanced(stmt, i)
            if "WHERE" not in w and "(" not in body:
                table = schema.resolve(name)
                cols = _columns(stmt,i)[0]
                table.unique.append(cols)
                if w[end:end+3]==["NULLS","NOT","DISTINCT"]:
                    table.unique_nulls_equal.add(cols)
            else:
                schema.unsupported.append(_format(stmt))
        elif w[:2] == ["ALTER","TYPE"]:
            name, i = _name(stmt,2)
            if name in schema.enums and w[i:i+2] == ["ADD","VALUE"]:
                i += 5 if w[i+2:i+5]==["IF","NOT","EXISTS"] else 2
                value = stmt[i][1:-1].replace("''","'")
                values = list(schema.enums[name])
                if value not in values:
                    at = len(values)
                    if w[i+1:i+2] in (["BEFORE"],["AFTER"]):
                        at = values.index(stmt[i+2][1:-1].replace("''","'")) + (w[i+1]=="AFTER")
                    values.insert(at,value)
                schema.enums[name] = tuple(values)
            else:
                schema.unsupported.append(_format(stmt))
        elif w[0] in ("CREATE", "ALTER") and w[1] not in ("SEQUENCE", "INDEX", "SCHEMA"):
            schema.unsupported.append(_format(stmt))
    for t in schema.tables.values():
        for col, typename in t.columns.items():
            name = ".".join(_id(x) for x in _tokens(typename) if x != ".")
            qualified = t.name.rpartition(".")[0]+"."+name
            if name in schema.enums or qualified in schema.enums:
                t.enums[col] = schema.enums.get(name,schema.enums.get(qualified))
        resolved = []
        for fk in t.foreign_keys:
            try:
                dest = schema.resolve(fk.target, t.name)
            except KeyError:
                schema.unsupported.append(f"external FK {t.name}->{fk.target}")
                continue
            remote = fk.referenced or dest.primary_key
            if len(remote) != len(fk.columns) or not set(remote) <= dest.columns.keys():
                raise ValueError(f"invalid FK {t.name} -> {dest.name}")
            resolved.append(replace(fk,target=dest.name,referenced=remote))
        t.foreign_keys = resolved
        local = [t.primary_key, t.not_null, *t.unique, *(f.columns for f in t.foreign_keys)]
        if not all(set(cols) <= t.columns.keys() for cols in local):
            raise ValueError(f"unknown constraint column in {t.name}")
    return schema

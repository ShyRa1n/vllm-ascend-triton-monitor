"""Static test-to-launch paths. Never imports upstream code."""
import ast
from collections import defaultdict, deque
from pathlib import Path

def module(path):
    return path.removesuffix('.py').replace('/', '.').removesuffix('.__init__')

def analyze(repo, rows, errors):
    kernels = {module(r['path'])+'.'+r['name']:r for r in rows}
    graph, starts, sites = defaultdict(set), {}, defaultdict(set)
    helper_calls=set()
    definitions={}
    for base in ('vllm_ascend','tests/ut','tests/e2e'):
        for f in sorted((repo/base).rglob('*.py')):
            rel=f.relative_to(repo).as_posix()
            mod=module(rel)
            try: tree=ast.parse(f.read_bytes())
            except (SyntaxError,OSError,ValueError) as e:
                errors.append(f'{rel}: {e}')
                continue
            def imports(nodes):
                ns={}
                for n in nodes:
                    if isinstance(n,ast.ImportFrom):
                        pkg=mod.split('.') if f.name=='__init__.py' else mod.split('.')[:-1]
                        prefix='.'.join(pkg[:len(pkg)-n.level+1]) if n.level else ''
                        source='.'.join(filter(None,(prefix,n.module)))
                        for a in n.names: ns[a.asname or a.name]=source+'.'+a.name
                    elif isinstance(n,ast.Import):
                        for a in n.names: ns[a.asname or a.name.split('.')[0]]=a.name if a.asname else a.name.split('.')[0]
                return ns
            def walk(body):
                stack=list(body)
                while stack:
                    n=stack.pop()
                    yield n
                    if not isinstance(n,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
                        stack.extend(ast.iter_child_nodes(n))
            global_ns=imports(walk(tree.body))
            def inspect(body, owner, ns, cls=''):
                nodes=list(walk(body))
                ns={**ns,**imports(nodes)}
                def resolve(n):
                    if isinstance(n,ast.Name): return ns.get(n.id,mod+'.'+n.id)
                    if isinstance(n,ast.Attribute): return resolve(n.value)+'.'+n.attr
                    return '?'
                choices=defaultdict(set)
                def options(n):
                    if isinstance(n,ast.IfExp): return options(n.body)|options(n.orelse)
                    return {resolve(n)}|choices.get(resolve(n),set())
                for n in nodes:
                    if isinstance(n,ast.Assign):
                        for t in n.targets:
                            if isinstance(t,ast.Name): choices[resolve(t)].update(options(n.value)&kernels.keys())
                for n in nodes:
                    if isinstance(n,ast.Assign) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id[:1].isupper():
                        for t in n.targets:
                            if isinstance(t,ast.Name): ns[t.id]=resolve(n.value.func)+'.__call__'
                for n in nodes:
                    if isinstance(n,ast.ClassDef):
                        inspect(n.body,mod+'.'+n.name,ns,n.name)
                    elif isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                        key=owner+'.'+n.name
                        if base=='vllm_ascend':
                            definitions[key]=(rel,n.lineno)
                        if base.startswith('tests') and (f.name.startswith('test_') or f.name.endswith('_test.py')) and n.name.startswith('test_'):
                            starts[key]=(base.split('/')[-1],rel,n.lineno)
                        inspect(n.body,key,{**ns,'self':mod+'.'+cls},cls)
                    elif isinstance(n,ast.Assign) and cls and owner==mod+'.'+cls and any(isinstance(t,ast.Name) and t.id=='kernel' for t in n.targets):
                        target=resolve(n.value)
                        if target in kernels:
                            sites[target].add((rel,n.lineno))
                            graph[owner+'.__call__'].add(target)
                    elif isinstance(n,ast.Call):
                        sub=isinstance(n.func,ast.Subscript)
                        target=resolve(n.func.value if sub else n.func)
                        operand=n.func.value if sub else None
                        if target.rsplit('.',1)[-1] in ('launch','_launch_kernel','StateCopyJitKernel') and n.args:
                            operand=n.args[0]
                        if operand is not None and base=='vllm_ascend':
                            for dest in options(operand)&kernels.keys():
                                sites[dest].add((rel,n.lineno));graph[owner].add(dest)
                        if isinstance(n.func,ast.Attribute) and n.func.attr=='run':
                            for dest in options(n.func.value)&kernels.keys():
                                if base=='vllm_ascend': sites[dest].add((rel,n.lineno));graph[owner].add(dest)
                        if not sub and target.endswith('.run'): target=target[:-4]; sub=True
                        if sub and target in kernels and base=='vllm_ascend': sites[target].add((rel,n.lineno))
                        if owner in kernels and target in kernels and not sub: helper_calls.add(target)
                        if target not in kernels or sub: graph[owner].add(target)
                        if target.endswith('.direct_register_custom_op') or target.endswith('.register_custom_op'):
                            kw={k.arg:k.value for k in n.keywords}
                            if isinstance(kw.get('op_name'),ast.Constant) and 'op_func' in kw:
                                graph['torch.ops.vllm.'+str(kw['op_name'].value)].add(resolve(kw['op_func']))
                                graph['torch.ops.vllm_ascend.'+str(kw['op_name'].value)].add(resolve(kw['op_func']))
            inspect(tree.body,mod,global_ns)
            if base=='vllm_ascend':
                # Exported replacements can be launched by upstream vLLM; distinguish
                # device helpers by requiring a program_id in the replacement body.
                for n in ast.walk(tree):
                    pairs=[]
                    if isinstance(n,ast.Dict):
                        pairs=[(k.value,v) for k,v in zip(n.keys,n.values) if isinstance(k,ast.Constant) and isinstance(k.value,str) and k.value.startswith('vllm.')]
                    if isinstance(n,ast.Assign) and isinstance(n.value,ast.Name):
                        pairs += [(ast.unparse(t),n.value) for t in n.targets if isinstance(t,ast.Attribute) and 'patch/' in rel]
                    for external,v in pairs:
                        dest=global_ns.get(getattr(v,'id',None))
                        if dest in kernels:
                            r=kernels[dest]
                            ft=ast.parse((repo/r['path']).read_bytes())
                            fn=next(x for x in ast.walk(ft) if isinstance(x,ast.FunctionDef) and x.name==r['name'])
                            if any(isinstance(x,ast.Attribute) and x.attr=='program_id' for x in ast.walk(fn)):
                                sites[dest].add((rel,n.lineno));graph[external].add(dest)
    for key in sites:
        r=kernels[key]
        r.update(launch=sorted(sites[key]),ut=[],e2e=[])
    # Walk only paths that lead to a kernel, keeping one shortest witness per test.
    rev=defaultdict(set)
    for src,targets in graph.items():
        for dst in targets: rev[dst].add(src)
    for k in sites:
        todo=deque([(k,[k])]); visited={k}; paths=[]
        while todo:
            node,path=todo.popleft()
            parents=sorted(x for x in rev[node] if x.startswith(('vllm_ascend.','vllm.','torch.ops.')) and x not in path)
            if not parents or len(path)>=10:
                if len(path)>1: paths.append(path)
            for parent in parents:
                if len(path)<10 and parent not in visited:
                    visited.add(parent);todo.append((parent,[parent]+path))
        kernels[k]['callers']=paths or [[p,k] for p in sorted(rev[k]) if p.startswith(('vllm','torch.ops.'))]
        todo=deque([(k,[k])]); seen={k}
        while todo:
            node,path=todo.popleft()
            if node in starts:
                suite,rel,line=starts[node]
                kernels[k][suite].append(dict(file=rel,line=line,case=node,chain=path))
                continue
            for parent in sorted(rev[node]-seen):
                seen.add(parent);todo.append((parent,[parent]+path))
    used={node for k in sites for path in kernels[k]['callers'] for node in path}
    return [r for k,r in kernels.items() if k in sites], {'definitions':{n:definitions[n] for n in sorted(used & definitions.keys())},'helpers':sorted(helper_calls-sites.keys()),'unresolved':sorted(kernels.keys()-sites.keys()-helper_calls),'tests':{s:sum(a[0]==s for a in starts.values()) for s in ('ut','e2e')}}

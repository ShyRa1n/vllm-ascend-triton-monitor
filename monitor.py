"""Build an offline inventory from a local vllm-ascend checkout."""
import argparse
import ast
import collections
import datetime
import hashlib
import json
import re
import subprocess
import shutil
import time
from test_links import analyze
from production_usage import annotate
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = [
    ("采样与解码", r"sampl|logprob|penalt|gumbel|bad_words|min_p|grammar|speculat|ngram|dflash|thinking_budget|decoder_replay"),
    ("专家路由与 LoRA", r"moe|eplb|lora|expert"),
    ("线性注意力与状态更新", r"/fla/|kda|gdn|recurrent|delta_h|lightning_attn|conv_state"),
    ("量化与反量化", r"quant|mxfp|dequant"),
    ("归一化、位置编码与激活", r"norm|rope|swiglu|activation"),
    ("通信与并行", r"dcp|pcp|a2a|all_to_all|allreduce|c2_ring|dsa_cp"),
    ("缓存与内存搬运", r"cache|memcpy|precopy|slot_mapping|writeback"),
    ("注意力与索引", r"attn|attention|indexer|indices|keypool|kpool|msa_m3|sparse|engram"),
    ("矩阵与基础运算", r"matmul|cumsum|bincount|mul_add|muls_add|/mean|solve_tril"),
]

def build(repo, out):
    pkg = repo / 'vllm_ascend'
    if not pkg.is_dir():
        raise ValueError(f'缺少源码目录 {pkg}')
    rows, errors = [], []
    files = sorted(pkg.rglob('*.py'))
    for file in files:
        rel = file.relative_to(repo).as_posix()
        try:
            tree = ast.parse(file.read_bytes())
        except (SyntaxError, OSError, ValueError) as exc:
            errors.append(f'{rel} · {exc}')
            continue
        aliases = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                aliases.update({a.asname or a.name:a.name for a in n.names})
            if isinstance(n, ast.ImportFrom):
                aliases.update({a.asname or a.name:f'{n.module}.{a.name}' for a in n.names})
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for dec in fn.decorator_list:
                name = ast.unparse(dec.func if isinstance(dec, ast.Call) else dec)
                head, dot, tail = name.partition('.')
                if not re.search(r'(?:^|\.)triton(?:\.runtime(?:\.jit)?)?\.jit$', aliases.get(head, head)+dot+tail):
                    continue
                cat = next((k for k,p in RULES if re.search(p,rel.lower()+' '+fn.name.lower())), '其他与辅助函数')
                rows.append(dict(id=rel+'::'+fn.name, path=rel, name=fn.name, line=fn.lineno, cat=cat,
                                 hash=hashlib.sha256(ast.dump(fn).encode()).hexdigest()))
                break
    rows, audit = analyze(repo,rows,errors)
    annotate(repo, rows, audit['definitions'])
    for r in rows:
        if r['cat']=='其他与辅助函数': r['cat']='其他计算'
    out.mkdir(exist_ok=True, parents=True)
    shutil.copytree(HERE/'fonts',out/'fonts',dirs_exist_ok=True)
    shutil.copy2(HERE/'evidence.js',out/'evidence.js')
    shutil.copy2(HERE/'pr_view.js',out/'pr_view.js')
    state = out/'inventory.json'
    old = json.loads(state.read_text('utf-8')) if state.exists() else {}
    prior = {r['id']:r for r in old.get('rows',[]) } if old.get('repo')==str(repo) and 'audit' in old else {}
    def git(*args):
        p=subprocess.run(['git','-C',str(repo),*args],capture_output=True,text=True)
        return p.stdout.strip() or '未知'
    for r in rows:
        before=prior.get(r['id'])
        r['status']=('首次收录' if not prior else '新增') if not before else ('实现变化' if before['hash']!=r['hash'] else '未变化')
    data=dict(rows=rows,removed=sorted(prior.keys()-{r['id'] for r in rows}),errors=errors,files=len(files),
              audit=audit,repo=str(repo),branch=git('rev-parse','--abbrev-ref','HEAD'),commit=git('rev-parse','HEAD'),
              time=datetime.datetime.now().astimezone().isoformat(timespec='seconds'))
    payload=json.dumps(data,ensure_ascii=False)
    for dest, content in [(out/'index.html',(HERE/'view.html').read_text('utf-8').replace('__DATA__',payload.replace('<',r'\u003c'))),(state,payload)]:
        tmp=dest.with_suffix('.tmp')
        tmp.write_text(content,encoding='utf-8')
        tmp.replace(dest)
    print(f"{len(rows)} JIT functions / {len(files)} files / {len(errors)} errors -> {out}",flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--repo',type=Path,default=HERE.parents[1]/'outputs'/'triton-monitor'/'upstream')
    p.add_argument('--out',type=Path,default=HERE.parents[1]/'outputs'/'triton-monitor')
    p.add_argument('--watch',action='store_true')
    a=p.parse_args()
    while True:
        if a.watch:
            if subprocess.check_output(['git','-C',str(a.repo),'branch','--show-current'],text=True).strip()!='main':
                raise ValueError('监控需使用专用 main 工作树')
            subprocess.run(['git','-C',str(a.repo),'pull','--ff-only','origin','main'],check=True)
        build(a.repo.resolve(),a.out)
        if not a.watch: break
        time.sleep(60)

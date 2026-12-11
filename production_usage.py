"""Classify static production evidence and retain reproducible manual reviews."""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREFIX = "vllm_ascend/ops/triton/"

def fingerprints(repo, cases):
    # Include references in production and tests, including imports, aliases and strings.
    watches = {}
    for key, case in cases.items():
        for symbol in case["watch"]:
            watches.setdefault(symbol, set()).add(key)
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, watches)) + r")\b")
    records = {key: [] for key in cases}
    for folder in ("vllm_ascend", "tests"):
        for file in sorted((repo / folder).rglob("*.py"), key=lambda p: p.as_posix()):
            path = file.relative_to(repo).as_posix()
            for line in file.read_text(encoding="utf-8-sig").splitlines():
                keys = {key for symbol in pattern.findall(line) for key in watches[symbol]}
                for key in keys:
                    records[key].append((path, line.strip()))
    return {k: hashlib.sha256(json.dumps(sorted(v)).encode()).hexdigest() for k,v in records.items()}

def annotate(repo, rows, definitions):
    review = json.loads((HERE / "production_reviews.json").read_text("utf8"))
    cases = review["cases"]
    fingerprints_now = fingerprints(repo, cases)
    for row in rows:
        key = row["id"]
        case = cases.get(key)
        if case:
            current = case["fingerprint"] == fingerprints_now[key] and case["kernelHash"] == row["hash"]
            row["usage"] = dict(status=case["status"] if current else "待核实",
                                reason=case["reason"] if current else "上游实现或相关符号引用已变化，请复核历史结论。",
                                revision=review["revision"], evidence=case["evidence"])
            continue
        for chain in row["callers"]:
            witness = next((definitions[n] for n in chain[:-1] if n in definitions
                            and definitions[n][0] != row["path"] and not definitions[n][0].startswith(PREFIX)), None)
            if witness:
                row["usage"] = dict(status="有生产调用线索", reason="静态调用链连接到算子实现文件之外的业务代码。", evidence=[witness])
                break
        else:
            binding = next((site for site in row["launch"] if site[0]=="vllm_ascend/triton_kernel_overrides.py" or site[0].startswith("vllm_ascend/patch/")), None)
            row["usage"] = (dict(status="有生产调用线索",reason="发现生产注册或 patch 绑定。", evidence=[binding]) if binding else
                            dict(status="待核实",reason="现有静态证据不足以判断上层业务是否调用。",evidence=[]))

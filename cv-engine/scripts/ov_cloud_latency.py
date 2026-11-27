"""Latency benchmark for the OpenViking cloud knowledge retrieval.

Runs the question list against /api/v1/search/search with the ask-dr-minna
space key, appends one JSONL line per query to the latency log, and prints a
P50/P90 summary. Usage:
    python3 ov_cloud_latency.py [N repetitions]
"""
import json
import pathlib
import statistics
import sys
import time

import requests

# Project root (Ask-Dr-Minna-Agent/) is three levels up from github-repo/cv-engine/scripts.
ROOT = pathlib.Path(__file__).resolve().parents[3]
ENV_PATH = ROOT / "private-workspace" / "openviking-cloud.env"
QLIST = ROOT / "github-repo" / "docs" / "eval" / "ov_knowledge_question_list.md"
LATENCY_LOG = ROOT / "private_runtime" / "logs" / "ov_cloud_retrieval_latency.log"

QUESTIONS = [
    "孩子不肯写作业，怎么说他才愿意听？",
    "孩子哭闹的时候，我应该先讲道理还是先安抚？",
    "怎么让孩子觉得我真的理解他的感受？",
    "想让孩子配合，除了命令还有什么办法？",
    "孩子发脾气摔东西，我第一步该做什么？",
    "怎么教孩子认识和管理自己的情绪？",
    "孩子生气的时候打人咬人，怎么处理？",
    "为什么孩子一哭就什么话都听不进去？",
    "惩罚和管教有什么区别？",
    "Time-out（限时隔离）怎么做才有效？做错了会怎样？",
    "怎么给孩子设规矩，孩子才不会反感？",
    "自然后果和逻辑后果有什么区别？",
    "孩子无理取闹吸引注意，要不要理他？",
    "用小红花、贴纸这类奖励好不好？怎么用才不翻车？",
    "两岁孩子在超市躺地上耍赖，我该怎么办？",
    "孩子写作业拖拉磨蹭怎么办？",
    "兄弟姐妹老是打架，我要不要当裁判？",
    "怎么帮内向的孩子学会交朋友？",
    "青春期孩子晚归、玩手机不睡觉，界限怎么定？",
    "孩子冲我喊我恨你，我应该怎么回应？",
    "孩子一点小事就爆发，是性格问题还是能力问题？",
    "为什么传统奖惩对爆脾气孩子没用？",
]

env = {}
for line in ENV_PATH.read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k] = v
base = env["OPENVIKING_CLOUD_API_BASE"].rstrip("/")
key = env["OPENVIKING_CLOUD_SPACE_API_KEY"]
sess = requests.Session()
sess.trust_env = False
headers = {"Authorization": f"Bearer {key}"}

reps = int(sys.argv[1]) if len(sys.argv) > 1 else 1
LATENCY_LOG.parent.mkdir(parents=True, exist_ok=True)
results = []
for rep in range(reps):
    for q in QUESTIONS:
        t0 = time.time()
        status = "ok"
        used = 0
        try:
            r = sess.post(
                f"{base}/api/v1/search/search",
                headers={**headers, "Content-Type": "application/json"},
                json={"query": q, "limit": 6},
                timeout=15,
            )
            r.raise_for_status()
            hits = (r.json().get("result") or {}).get("resources", []) or []
            used = len([h for h in hits
                        if not str(h.get("uri", "")).endswith((".abstract.md", ".overview.md"))
                        and len(str(h.get("abstract", "") or "")) >= 40])
        except Exception as e:
            status = f"error:{type(e).__name__}"
        ms = int((time.time() - t0) * 1000)
        results.append(ms)
        line = json.dumps({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "rep": rep + 1,
            "query": q,
            "latency_ms": ms,
            "used_hits": used,
            "status": status,
        }, ensure_ascii=False)
        print(line, flush=True)
        with open(LATENCY_LOG, "a") as f:
            f.write(line + "\n")
        time.sleep(0.2)

ok = [m for m in results if m > 0]
if ok:
    ok_sorted = sorted(ok)
    def pct(p):
        return ok_sorted[min(len(ok_sorted) - 1, int(len(ok_sorted) * p))]
    print(f"\n=== 汇总 ({len(ok)}/{len(results)} 成功) ===")
    print(f"min={min(ok)}ms  P50={pct(0.5)}ms  P90={pct(0.9)}ms  P99={pct(0.99)}ms  max={max(ok)}ms  avg={statistics.mean(ok):.0f}ms")

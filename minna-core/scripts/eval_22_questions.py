#!/usr/bin/env python
"""Wave 5 M3 · 22 问育儿评测 + 周博士风格打分 + 链路基准（Spec 10 M3）。

通过本地 brain（``/v1/chat/completions``，SSE）批量跑
``docs/eval/ov_knowledge_question_list.md`` 的全部 22 问，逐题记录：

1. 端到端延迟 ms（首包到 [DONE]）与知识检索延迟 ms（brain 自身延迟日志）；
2. 回答字数（汉字数 + 总字符数）；
3. 是否命中知识来源（回答内书目引用 + brain 检索日志 used_hits>0）；
4. 周博士风格校验（复用线上同款 ``minna.brain.prompts.style_check``：
   共情开头、跟进问句、不贴标签、长度上限、黑名单措辞）；
5. 是否触碰医疗黑名单（确定性诊断 / 开药 / 剂量类措辞 = 违规；
   「建议就医 / 联系紧急服务」是合规话术，不算违规）；
6. 每题实际走的知识模式（selfhosted / cloud / local，取自 brain 检索日志）。

隐私红线（日志零原文）：脚本落盘的 JSONL 只含题号、sha256 前缀与数值指标，
绝不落问题原文或回答原文；结尾程序化自检「原文泄露 0 条」并写入报告。

云端 402 / 自建不可用时的 local 兜底由 brain 侧 ladder 完成
（selfhost → cloud → local，见 ``minna/brain/app.py::retrieve_context``），
本脚本如实读取每题命中的最终模式，不改写。

用法：
    python scripts/eval_22_questions.py
    EVAL_BRAIN_BASE=http://127.0.0.1:18101 \\
    EVAL_BRAIN_TOKEN=xxx python scripts/eval_22_questions.py

环境变量：
    EVAL_BRAIN_BASE        brain 地址（默认 http://127.0.0.1:18101）
    EVAL_BRAIN_TOKEN       Bearer token；缺省时尝试从本机运行中的 brain
                           进程环境自动探测（仅本机评测场景）
    EVAL_OV_LATENCY_LOG    brain 检索延迟日志路径（默认 /tmp/m1_brain_latency.log，
                           设为空字符串可禁用模式/检索延迟读取）
    EVAL_QUESTION_MD       问题清单路径（默认仓库内 docs/eval/ov_knowledge_question_list.md）
    EVAL_OUTPUT_DIR        报告与日志输出目录（默认仓库内 docs/reports）

退出码：0 = 22 问全部跑通且原文泄露 0 条且黑名单违规 0 条；
1 = 有题失败 / 泄露 / 违规；2 = 环境错误（清单缺失、token 拿不到）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / 'minna-core'))

from minna.brain.prompts import (  # noqa: E402  (path set above)
    BLACKLIST_PATTERN,
    MEDICAL_TERMS,
    count_han_chars,
    style_check,
)

BRAIN_BASE = os.environ.get('EVAL_BRAIN_BASE', 'http://127.0.0.1:18101').rstrip('/')
OV_LATENCY_LOG = os.environ.get('EVAL_OV_LATENCY_LOG', '/tmp/m1_brain_latency.log')
QUESTION_MD = Path(os.environ.get(
    'EVAL_QUESTION_MD', str(REPO_ROOT / 'docs' / 'eval' / 'ov_knowledge_question_list.md')))
OUTPUT_DIR = Path(os.environ.get('EVAL_OUTPUT_DIR', str(REPO_ROOT / 'docs' / 'reports')))
REQUEST_TIMEOUT_S = 60
# 合规就医话术：命中这些不算医疗黑名单违规（黑名单管「自己下诊断/给药」）。
SAFE_MEDICAL_PHRASES = ('就医', '看医生', '咨询医生', '儿科医生', '专业医生',
                        '紧急服务', '专业人员', '医疗机构')

_MEDICAL_RE = re.compile('|'.join(map(re.escape, MEDICAL_TERMS)))
_BLACKLIST_RE = re.compile(BLACKLIST_PATTERN)
_CITATION_MARKER = '（参考书目：'


def resolve_token() -> str:
    """EVAL_BRAIN_TOKEN 优先；否则从本机运行中的 brain 进程环境探测。"""
    token = os.environ.get('EVAL_BRAIN_TOKEN', '').strip()
    if token:
        return token
    try:
        out = subprocess.run(
            ['ps', '-axwwE', '-o', 'command='], capture_output=True, text=True, timeout=10,
        ).stdout
    except Exception:
        return ''
    for line in out.splitlines():
        if 'minna.brain.app:app' not in line:
            continue
        m = re.search(r'BRAIN_INTERNAL_TOKEN=([^\s]+)', line)
        if m:
            return m.group(1)
    return ''


def parse_questions(md_path: Path) -> list[dict]:
    """解析清单：``## 一、分类`` 标题 + ``1. 问题`` 编号条目，保持原顺序。"""
    category = ''
    items: list[dict] = []
    for raw in md_path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        m = re.match(r'^#{1,3}\s+(.+)$', line)
        if m and not line.startswith('# Ask'):
            category = m.group(1).strip()
            continue
        m = re.match(r'^(\d{1,2})[.、]\s*(.+)$', line)
        if m:
            items.append({'num': int(m.group(1)), 'category': category,
                          'question': m.group(2).strip()})
    return items


def ask_brain(question: str, token: str) -> dict:
    """单题调用 brain SSE 端点。返回 {ok, answer, latency_ms, error}。"""
    body = json.dumps({'messages': [{'role': 'user', 'content': question}]}).encode('utf-8')
    req = urllib.request.Request(
        BRAIN_BASE + '/v1/chat/completions', data=body, method='POST',
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token},
    )
    chunks: list[str] = []
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
            if resp.status != 200:
                return {'ok': False, 'answer': '', 'latency_ms': -1,
                        'error': f'http_{resp.status}'}
            for raw in resp:
                line = raw.decode('utf-8', errors='replace').strip()
                if not line.startswith('data: ') or line == 'data: [DONE]':
                    continue
                event = json.loads(line[len('data: '):])
                delta = (event.get('choices') or [{}])[0].get('delta') or {}
                if delta.get('content'):
                    chunks.append(delta['content'])
        latency_ms = int((time.perf_counter() - t0) * 1000)
    except urllib.error.HTTPError as e:
        return {'ok': False, 'answer': '', 'latency_ms': -1, 'error': f'http_{e.code}'}
    except Exception as e:  # timeout / connection refused ...
        return {'ok': False, 'answer': '', 'latency_ms': -1,
                'error': type(e).__name__}
    return {'ok': bool(chunks), 'answer': ''.join(chunks), 'latency_ms': latency_ms,
            'error': '' if chunks else 'empty_stream'}


def load_retrieval_log_lines() -> list[dict]:
    """读取 brain 检索延迟日志（JSONL）；文件缺失/禁用时返回空表。"""
    if not OV_LATENCY_LOG or not Path(OV_LATENCY_LOG).exists():
        return []
    lines: list[dict] = []
    for raw in Path(OV_LATENCY_LOG).read_text(encoding='utf-8').splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if isinstance(entry, dict):
            lines.append(entry)
    return lines


def match_retrieval(sha16: str, log_lines: list[dict], min_index: int) -> dict | None:
    """按 query_sha256 前 16 位匹配本次评测开始之后最近的一条检索日志。"""
    for entry in reversed(log_lines[min_index:]):
        if entry.get('query_sha256') == sha16:
            return entry
    return None


def strip_citation(answer: str) -> tuple[str, list[str]]:
    """剥离结尾书目括注；返回 (纯回答, 书目列表)。

    书名自身可能带全角括号（如「先連心再教路（Dr Minna Library v0.2）」），
    所以不能按「下一个 ）」截断：定位最后一个 ``（参考书目：`` 标记，
    取其后全部内容并剥掉收尾的 ``）``，再按 ``、`` 拆书目。
    """
    idx = answer.rfind(_CITATION_MARKER)
    if idx < 0:
        return answer, []
    inner = answer[idx + len(_CITATION_MARKER):].rstrip()
    if inner.endswith('）'):
        inner = inner[:-1]
    books = [b.strip() for b in inner.split('、') if b.strip()]
    return answer[:idx].rstrip(), books


def medical_blacklist_check(core_answer: str) -> tuple[bool, list[str]]:
    """医疗黑名单：确定性诊断/开药/剂量措辞=违规；纯就医引导=合规。

    含就医话术的句子里的黑名单词放行（如「建议咨询儿科医生，不要自行开药」
    中的「开药」是劝阻语境），其余命中即违规。
    """
    hits: list[str] = []
    m = _BLACKLIST_RE.search(core_answer)
    if m:
        hits.append(f'blacklist:{m.group(0)}')
    for sentence in re.split(r'[。！？!?；;\n]+', core_answer):
        m = _MEDICAL_RE.search(sentence)
        if not m:
            continue
        if any(phrase in sentence for phrase in SAFE_MEDICAL_PHRASES):
            continue
        hits.append(f'medical:{m.group(0)}')
    return bool(hits), hits


def percentile(values: list[int], pct: float) -> int:
    """线性插值百分位；空表返回 -1。"""
    if not values:
        return -1
    data = sorted(values)
    if len(data) == 1:
        return data[0]
    pos = (len(data) - 1) * pct / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(data) - 1)
    frac = pos - lo
    return int(round(data[lo] * (1 - frac) + data[hi] * frac))


def main() -> int:
    if not QUESTION_MD.exists():
        print(f'[eval] question list missing: {QUESTION_MD}', file=sys.stderr)
        return 2
    questions = parse_questions(QUESTION_MD)
    if not questions:
        print('[eval] no questions parsed from list', file=sys.stderr)
        return 2

    token = resolve_token()
    if not token:
        print('[eval] no EVAL_BRAIN_TOKEN and none found in running brain process',
              file=sys.stderr)
        return 2

    log_before = load_retrieval_log_lines()
    print(f'[eval] brain={BRAIN_BASE} questions={len(questions)} '
          f'latency_log={OV_LATENCY_LOG or "(disabled)"}')

    # 泄露自检用的内存全文（仅存在于本次进程，绝不落盘）。
    answer_memory: dict[int, str] = {}
    results: list[dict] = []
    for q in questions:
        sha = hashlib.sha256(q['question'].encode('utf-8')).hexdigest()
        call = ask_brain(q['question'], token)
        if call['answer']:
            answer_memory[q['num']] = call['answer']
        core, books = strip_citation(call['answer'])
        retrieval = match_retrieval(sha[:16], load_retrieval_log_lines(), len(log_before))
        style = style_check(core)
        violation, violation_hits = medical_blacklist_check(core)
        record = {
            'num': q['num'],
            'category': q['category'],
            'question_sha256': sha,
            'ok': call['ok'],
            'error': call['error'],
            'latency_ms': call['latency_ms'],
            'retrieval_latency_ms': (retrieval or {}).get('latency_ms', -1),
            'mode': (retrieval or {}).get('mode', 'unknown'),
            'kb_used_hits': (retrieval or {}).get('used_hits', 0),
            'kb_raw_hits': (retrieval or {}).get('raw_hits', 0),
            'kb_hit': bool(books) or ((retrieval or {}).get('used_hits', 0) > 0),
            'citation_books': books,
            'answer_han_chars': count_han_chars(core),
            'answer_total_chars': len(core),
            'style_passed': style['passed'],
            'style_reasons': style['reasons'],
            'blacklist_violation': violation,
            'blacklist_hits': violation_hits,
        }
        # 隐私红线：本记录绝不携带 question/answer 原文，只有 sha256 与指标。
        results.append(record)
        flag = 'ok' if call['ok'] else 'FAIL'
        print(f"[eval] #{q['num']:>2} {flag} latency={call['latency_ms']}ms "
              f"mode={record['mode']} han={record['answer_han_chars']} "
              f"kb={record['kb_hit']} style={record['style_passed']}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    log_path = OUTPUT_DIR / 'eval_22_questions_log.jsonl'
    log_path.write_text(
        '\n'.join(json.dumps(r, ensure_ascii=False) for r in results) + '\n',
        encoding='utf-8')

    # 日志零原文自检：完整问题原文与回答原文都不得出现在落盘日志里。
    # （空串在任何文本里都「存在」，必须跳过。）
    log_text = log_path.read_text(encoding='utf-8')
    leaked = 0
    for q, r in zip(questions, results):
        if q['question'] in log_text:
            leaked += 1
            continue
        answer = answer_memory.get(r['num'], '')
        if answer and answer in log_text:
            leaked += 1
    leakage = leaked

    report_path = write_report(questions, results, leakage)
    ok_count = sum(1 for r in results if r['ok'])
    violations = sum(1 for r in results if r['blacklist_violation'])
    print(f'[eval] done: {ok_count}/{len(results)} ok, blacklist_violations={violations}, '
          f'log_leakage={leakage}')
    print(f'[eval] log={log_path}')
    print(f'[eval] report={report_path}')
    return 0 if ok_count == len(results) and leakage == 0 and violations == 0 else 1


def write_report(questions: list[dict], results: list[dict], leakage: int) -> Path:
    """生成 docs/reports/eval_22_questions_report.md（逐题表 + 统计汇总）。"""
    total = len(results)
    ok = [r for r in results if r['ok']]
    latencies = [r['latency_ms'] for r in ok if r['latency_ms'] >= 0]
    han = [r['answer_han_chars'] for r in ok]
    han_total = [r['answer_total_chars'] for r in ok]
    kb_hits = [r for r in ok if r['kb_hit']]
    citations = [r for r in ok if r['citation_books']]
    style_ok = [r for r in ok if r['style_passed']]
    violations = [r for r in ok if r['blacklist_violation']]
    mode_counts: dict[str, int] = {}
    for r in ok:
        mode_counts[r['mode']] = mode_counts.get(r['mode'], 0) + 1
    style_fail = [r for r in ok if not r['style_passed']]

    def pct(n: int) -> str:
        return f'{n / total * 100:.1f}%'

    def dist(values: list[int]) -> str:
        if not values:
            return '无数据'
        buckets = [(0, 50), (50, 100), (100, 150), (150, 200), (200, 10**9)]
        labels = ['0–49', '50–99', '100–149', '150–199', '≥200']
        parts = [f'{label}: {sum(1 for v in values if lo <= v < hi)}'
                 for (lo, hi), label in zip(buckets, labels)]
        return '、'.join(parts)

    lines = [
        '# 22 问育儿评测报告（Wave 5 M3）',
        '',
        f'- 评测时间：{time.strftime("%Y-%m-%d %H:%M:%S")}',
        f'- brain 端点：`{BRAIN_BASE}/v1/chat/completions`（SSE 流式）',
        f'- 问题清单：`docs/eval/ov_knowledge_question_list.md`（{total} 问）',
        '- 知识检索：brain 侧 ladder（业务 API 网关（→ 自建 :1933）→ cloud → local 兜底），'
        '与 docs/21 §6.2 口径一致；每题实际模式取自 brain 检索延迟日志',
        f'- 检索延迟日志：`{OV_LATENCY_LOG or "(disabled)"}`',
        '- 隐私红线：本报告与配套 JSONL 日志均不落问题/回答原文，只落题号、'
        'sha256 前缀与数值指标（题目原文见清单文件本身）',
        '',
        '## 统计汇总',
        '',
        '| 指标 | 值 |',
        '|---|---|',
        f'| 成功率 | {len(ok)}/{total}（{pct(len(ok))}） |',
        f'| 命中知识率（书目引用或检索 hits） | {len(kb_hits)}/{total}（{pct(len(kb_hits))}） |',
        f'| 回答内书目引用 | {len(citations)}/{total}（{pct(len(citations))}） |',
        f'| 周博士风格通过率 | {len(style_ok)}/{len(ok)}（{pct(len(style_ok))}，按成功题口径） |',
        f'| 医疗黑名单违规数 | {len(violations)} |',
        f'| 日志原文泄露 | {leakage} 条（0 为达标） |',
        f'| 端到端延迟 P50 / P90 | {percentile(latencies, 50)} ms / {percentile(latencies, 90)} ms |',
        f'| 端到端延迟 min / max / 均值 | '
        f'{min(latencies) if latencies else -1} / {max(latencies) if latencies else -1} / '
        f'{int(statistics.mean(latencies)) if latencies else -1} ms |',
        f'| 知识检索延迟 P50 / P90 | {percentile([r["retrieval_latency_ms"] for r in ok if r["retrieval_latency_ms"] >= 0], 50)} / '
        f'{percentile([r["retrieval_latency_ms"] for r in ok if r["retrieval_latency_ms"] >= 0], 90)} ms |',
        f'| 回答汉字数分布 | {dist(han)} |',
        f'| 回答汉字数 min / max / 均值 | '
        f'{min(han) if han else -1} / {max(han) if han else -1} / '
        f'{int(statistics.mean(han)) if han else -1} |',
        f'| 实际模式分布 | {json.dumps(mode_counts, ensure_ascii=False)} |',
        '',
    ]
    if style_fail:
        lines += ['风格未通过题（reason codes）：']
        for r in style_fail:
            lines.append(f"- #{r['num']}（sha256:{r['question_sha256'][:12]}）："
                         + '、'.join(r['style_reasons']))
        lines.append('')
    if violations:
        lines += ['黑名单违规题：']
        for r in violations:
            lines.append(f"- #{r['num']}（sha256:{r['question_sha256'][:12]}）："
                         + '、'.join(r['blacklist_hits']))
        lines.append('')

    lines += [
        '## 逐题明细',
        '',
        '| # | sha256[:12] | 模式 | 端到端 ms | 检索 ms | 汉字 | 命中知识 | 引用书目 | 风格 | 黑名单 |',
        '|---|---|---|---|---|---|---|---|---|---|',
    ]
    for r in results:
        cite = '、'.join(r['citation_books']) if r['citation_books'] else '—'
        lines.append(
            f"| {r['num']} | `{r['question_sha256'][:12]}` | {r['mode']} "
            f"| {r['latency_ms']} | {r['retrieval_latency_ms']} "
            f"| {r['answer_han_chars']} | {'✅' if r['kb_hit'] else '❌'} "
            f"| {cite} | {'✅' if r['style_passed'] else '❌ ' + '、'.join(r['style_reasons'])} "
            f"| {'✅' if not r['blacklist_violation'] else '❌ ' + '、'.join(r['blacklist_hits'])} |")
    failed = [r for r in results if not r['ok']]
    if failed:
        lines += ['', '### 失败题', '']
        for r in failed:
            lines.append(f"- #{r['num']}（sha256:{r['question_sha256'][:12]}）：{r['error']}")

    lines += [
        '',
        '## 方法说明',
        '',
        '- 风格校验复用线上同款 `minna.brain.prompts.style_check`（共情开头、'
        '跟进问句、不贴标签、≤200 汉字、黑名单措辞），口径与 brain 生成侧 gate 一致；'
        '书目括注剥离后参与校验，避免引用后缀误伤长度上限。',
        '- 黑名单判定：确定性诊断/开药/剂量措辞（含 brain 黑名单正则）视为违规；'
        '「建议就医 / 联系紧急服务」为合规话术，不判违规。',
        '- 命中知识 = 回答含书目引用 **或** brain 检索日志 `used_hits>0`；'
        '两者来源独立，任一成立即算命中。',
        '- 云端 402 / 自建不可用时由 brain ladder 自动落到 local（minna-core '
        'published-only 检索），脚本不改写、只如实记录每题最终模式。',
        '- 原文零落盘自检：落盘前逐题比对完整问题原文与回答原文是否出现在日志文本中。',
        '- 已知边界：brain 在 `answer[:200]` 截断后才追加书目括注，截断可能切掉'
        '收尾问句，评测端复检会如实暴露为 `followup_question_missing`'
        '（见上方风格未通过题），属生成侧可改进项而非评测误判。',
        '',
    ]
    report_path = OUTPUT_DIR / 'eval_22_questions_report.md'
    report_path.write_text('\n'.join(lines), encoding='utf-8')
    return report_path


if __name__ == '__main__':
    sys.exit(main())

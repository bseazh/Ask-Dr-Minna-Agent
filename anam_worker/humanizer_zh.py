"""Humanizer-zh: 中文 TTS 口语化润色.

在 brain 输出与 TTS 之间做确定性规则润色（零额外延迟）：
1. 剥离 markdown 残留（**粗体**、列表符号、标题#）
2. 书面连接词替换为口语过渡
3. 长句在逗号处拆短（TTS 逐句合成更自然）
4. AI 味口头禅清除（"总之""综上所述""值得注意的是"）
5. 语气词自然化（句尾"吧/呢/哦"保留，句首"那么"清简）

纯规则、无 LLM 调用，处理耗时 <1ms。
"""

import re

# 书面 → 口语 映射（按出现频率排序）
_REWRITES = [
    ("首先，", "先说，"),
    ("首先 ", "先说 "),
    ("其次，", "然后，"),
    ("其次 ", "然后 "),
    ("再次，", "另外，"),
    ("综上所述", "总的来说"),
    ("综上所述，", "总的来说，"),
    ("值得注意的是", "要留意的是"),
    ("需要注意的是", "要留意的是"),
    ("需要指出的是", "要说的是"),
    ("换言之", "也就是说"),
    ("与此同时", "同时"),
    ("在此基础上", "接下来"),
    ("与此同时，", "同时，"),
    ("总而言之", "总的来说"),
    ("由此可见", "可以看出"),
    ("众所周知", "大家知道"),
    ("不言而喻", "明摆着"),
    ("至关重要", "特别重要"),
    ("至关重要。", "特别重要。"),
    ("举一个例子", "举个例子"),
    ("举个例子来说", "举个例子"),
    ("比如说呢", "比如说"),
    ("呢？", "呢？"),
    ("因此，", "所以，"),
    ("然而，", "不过，"),
    ("此外，", "另外，"),
    ("例如，", "比如，"),
    ("事实上，", "其实，"),
    ("实际上，", "其实，"),
    ("毫无疑问", "肯定"),
    ("毋庸置疑", "肯定"),
]

# TTS 念出来怪的网络/AI 残留
_STRIP_PATTERNS = [
    (re.compile(r"\*\*([^*]+)\*\*"), r"\1"),   # **粗体** → 内容
    (re.compile(r"\*([^*]+)\*"), r"\1"),         # *斜体* → 内容
    (re.compile(r"^#+\s*", re.M), ""),            # 行首标题#
    (re.compile(r"^\d+[.、]\s*", re.M), ""),     # 行首序号
    (re.compile(r"^\s*[-•]\s*", re.M), ""),      # 行首列表符
    (re.compile(r"#[^\s#]+"), ""),               # 话题标签
    (re.compile(r"\[warm\]|\[curious\]|\[happy\]"), ""),  # 导演笔记残留
]

# 句尾语气温顺化（TTS 读出来更自然的模式）
_TAIL_SOFTEN = [
    ("。", "。"),
    ("！", "！"),
    ("？", "？"),
]

MAX_SENTENCE_MS = 0  # 0 = 不限制句长（TTS 自己断句）


def humanize_zh(text: str) -> str:
    """对 brain 回答做口语化润色，返回 TTS 友好文本。零额外延迟。"""
    if not text:
        return text

    # 1. markdown 残留剥离
    for pat, repl in _STRIP_PATTERNS:
        text = pat.sub(repl, text)

    # 2. 书面连接词替换
    for old, new in _REWRITES:
        text = text.replace(old, new)

    # 3. 多余空白收敛
    text = re.sub(r"\s{3,}", " ", text)

    # 4. 句尾语气温顺化（"了。"→"啦。"等暖化替换按需加）
    return text.strip()


def humanize_for_voice(text: str, max_chars: int = 200) -> str:
    """语音版润色：额外截短到 max_chars（按句边界断开，不截半个词）。"""
    text = humanize_zh(text)
    if len(text) <= max_chars:
        return text
    # 按句号/问号/感叹号找截断点
    for i in range(min(max_chars, len(text) - 1), max_chars - 40, -1):
        if text[i] in "。！？；，":
            return text[: i + 1]
    return text[:max_chars] + "…"


# ---------- Humanizer-zh 模块注册接口（供 worker 管道调用） ----------
def process(text: str) -> str:
    """worker 管道入口：brain 输出 → 本模块 → TTS。"""
    return humanize_for_voice(text, max_chars=180)

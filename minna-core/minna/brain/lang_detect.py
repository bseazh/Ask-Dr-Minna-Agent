"""OV-P4 (Spec M7/T-7, plan 设计 7.1): deterministic four-way language detection.

``detect_language(text, fallback_pin=...)`` classifies a parent's TEXT-channel
line into one of ``zh-CN`` | ``yue`` | ``en`` | ``zh-Hant``, deciding strictly
in the M7 order::

    yue -> zh-Hant -> en -> fallback_pin -> zh-CN

Properties pinned by the plan:

- zero external libraries (no opencc / langdetect / fasttext) and no I/O — a
  pure function over the input string, sub-millisecond, deterministic, fully
  covered by unit tests (``tests/domains/test_brain_lang_and_degrade.py``);
- preprocessing strips URLs, whitespace, punctuation and digits first; a line
  with no decodable signal left (e.g. pure emoji) returns
  ``normalize_language(fallback_pin)``;
- Cantonese is decided on a STRONG word/character table so a traditional
  Mandarin line like「怎麼辦」「這裏」can never be misread as yue; the
  handful of strong-table characters that MANDARIN prose also uses (係/傾)
  are a separate ambiguous tier — one of them alone never decides yue, it
  needs a Cantonese-exclusive function character alongside it (P4 独立
  Review: 「沒關係」「我想傾訴一下」 were misread yue under the old
  single-character short-line rule);
- zh-Hant is decided on an unambiguous simplified/traditional pair table
  (traditional count >= 1 AND strictly greater than the simplified count) —
  ambiguous one-simplified-many-traditional characters (发/干/面/台/后-empress
  only…) are deliberately excluded;
- ``en`` requires a real English presence (>= 4 letters in 2+ letter words AND
  more letters than twice the han count), so a Chinese line that sprinkles an
  English word in (「孩子不听话怎么办 how to do」) stays zh-CN;
- no decodable script evidence at all (pure shared-form han like「你好」)
  falls back to the request pin instead of guessing.

``detect_reply_language(text)`` is the OUTPUT-side helper the evaluation
replays use to verify a reply's language purity (AC-T5 / T-8: a simplified
question answered from a traditional book must come back pure simplified).

Channel isolation (设计 7.2) lives in ``brain.app``: ONLY ``channel == 'text'``
calls the detector; the voice/summary channels keep the request pin regime
(AC-T9 — the MiniMax voice ``minna_cn_clone03`` has no zh-Hant voice, so a
detected zh-Hant must never reach it).
"""
from __future__ import annotations

import re

from minna.brain.prompts import normalize_language

__all__ = [
    "detect_language",
    "detect_reply_language",
    "ZH_CN", "YUE", "EN", "ZH_HANT",
]

ZH_CN = "zh-CN"
YUE = "yue"
EN = "en"
ZH_HANT = "zh-Hant"

# Values detect_language can ever return — the same four the whole reply path
# already has dictionaries for (设计 7.3: zero-KeyError contract).
DETECTED_LANGUAGES: tuple[str, ...] = (ZH_CN, YUE, EN, ZH_HANT)

_URL_RE = re.compile(r"https?://\S+|www\.[^\s]+", re.IGNORECASE)
# Everything that is not a han character or an ASCII letter is dropped
# (whitespace, punctuation, digits — per 设计 7.1 step 1).
_KEEP_RE = re.compile(r"[^0-9A-Za-z一-鿿]+")
_HAN_RE = re.compile(r"[一-鿿]")
_EN_WORD_RE = re.compile(r"[A-Za-z]+")

# 强粤语单字表 (设计 7.1 step 2) — characters that essentially never occur in
# Mandarin prose (simplified OR traditional).
_YUE_SINGLE = "嘅佢咗唔啲喺嗰嚟睇畀咩乜啱咁哋嘢仲冇噏嬲唞"
# 歧义单字表 (P4 独立 Review 修订) — strong-table characters that MANDARIN
# prose also uses (係 = formal/traditional 是; 傾 = 倾 的繁体, as in 傾訴).
# One of these alone NEVER decides yue (the old short-line rule misread
# 「沒關係」「我想傾訴一下」): it only counts alongside a Cantonese-exclusive
# function character from _YUE_SINGLE.
_YUE_AMBIGUOUS_SINGLE = "係傾"
# 强粤语双字词表 — any hit decides yue on its own. 係呀/係咯 are high-frequency
# short Cantonese acknowledgements: 係 is an AMBIGUOUS single (P4 review
# nit-1), so without these bigrams 「係呀」「係咯」 would drop from yue to the
# zh-CN pin under the conjunction rule — the word path (checked first)
# restores them.
_YUE_WORDS: tuple[str, ...] = (
    "點解", "點樣", "點算", "邊個", "屋企", "返學", "唔使", "唔好", "唔係",
    "係咪", "係呀", "係咯", "聽唔清", "冇用", "試下",
)

# Unambiguous simplified/traditional everyday pairs (设计 7.1 step 3: ~350
# pairs, one-simplified-many-traditional characters excluded). Written as
# adjacent two-character groups so the table reads and diffs as data.
_PAIRS_TEXT = """
爱愛 碍礙 罢罷 备備 宝寶 报報 币幣 毕畢 边邊 变變 标標 别別 宾賓 补補 参參
惨慘 灿燦 苍蒼 沧滄 层層 缠纏 尝嘗 偿償 厂廠 长長 肠腸 尘塵 陈陳 称稱 惩懲
迟遲 齿齒 炽熾 础礎 处處 触觸 传傳 疮瘡 闯闖 创創 纯純 词詞 辞辭 从從 丛叢
窜竄 错錯 达達 带帶 贷貸 单單 担擔 胆膽 弹彈 当當 党黨 岛島 祷禱 灯燈 邓鄧
敌敵 涤滌 递遞 点點 电電 冻凍 栋棟 动動 独獨 读讀 断斷 队隊 对對 吨噸 顿頓
夺奪 堕墮 鹅鵝 额額 儿兒 尔爾 饿餓 罚罰 贩販 饭飯 访訪 纺紡 飞飛 废廢 费費
坟墳 纷紛 奋奮 粪糞 丰豐 风風 冯馮 凤鳳 妇婦 该該 盖蓋 赶趕 钢鋼 岗崗 纲綱
个個 给給 龚龔 宫宮 贡貢 沟溝 构構 购購 够夠 蛊蠱 顾顧 关關 观觀 馆館 惯慣
广廣 归歸 龟龜 规規 贵貴 国國 过過 骇駭 汉漢 号號 鹤鶴 贺賀 横橫 轰轟 红紅
壶壺 护護 沪滬 华華 画畫 话話 怀懷 坏壞 欢歡 环環 还還 缓緩 换換 唤喚 谎謊
挥揮 辉輝 会會 讳諱 贿賄 秽穢 浑渾 伙夥 机機 鸡雞 积積 极極 击擊 讥譏 级級
挤擠 计計 记記 际際 剂劑 济濟 价價 驾駕 歼殲 艰艱 监監 检檢 见見 舰艦 剑劍
键鍵 讲講 奖獎 浆漿 将將 浇澆 娇嬌 骄驕 绞絞 饺餃 觉覺 阶階 节節 洁潔 结結

诫誡 届屆 紧緊 谨謹 进進 尽盡 劲勁 惊驚 经經 竞競 净淨 径徑 旧舊 剧劇 惧懼
绢絹 绝絕 军軍 骏駿 开開 凯凱 颗顆 壳殼 课課 恳懇 抠摳 库庫 裤褲 夸誇 块塊
亏虧 扩擴 阔闊 蜡蠟 腊臘 来來 兰蘭 拦攔 栏欄 烂爛 劳勞 捞撈 乐樂 类類 泪淚
篱籬 离離 里裏 里裡 礼禮 丽麗 励勵 厉厲 隶隸 联聯 怜憐 帘簾 莲蓮 连連 练練
炼煉 粮糧 两兩 辆輛 谅諒 疗療 辽遼 猎獵 临臨 邻鄰 灵靈 岭嶺 领領 刘劉 浏瀏
龙龍 楼樓 娄婁 芦蘆 卢盧 炉爐 陆陸 虏虜 录錄 虑慮 轮輪 论論 罗羅 锣鑼 箩籮
骡騾 络絡 妈媽 马馬 骂罵 吗嗎 买買 卖賣 迈邁 麦麥 脉脈 瞒瞞 满滿 谩謾 猫貓
么麼 门門 闪閃 闷悶 们們 梦夢 谜謎 觅覓 绵綿 缅緬 庙廟 灭滅 悯憫 鸣鳴 谋謀
亩畝 难難 恼惱 脑腦 闹鬧 内內 拟擬 腻膩 酿釀 鸟鳥 宁寧 拧擰 农農 浓濃 诺諾
盘盤 赔賠 喷噴 鹏鵬 骗騙 飘飄 频頻 贫貧 苹蘋 凭憑 评評 泼潑 铺鋪 朴樸 谱譜
齐齊 骑騎 岂豈 启啟 弃棄 气氣 迁遷 签簽 谦謙 钱錢 潜潛 浅淺 谴譴 抢搶 枪槍
墙牆 桥橋 侨僑 窍竅 窃竊 亲親 轻輕 倾傾 庆慶 琼瓊 穷窮 区區 驱驅 趋趨 龋齲
权權 劝勸 却卻 确確 让讓 扰擾 绕繞 热熱 认認 韧韌 荣榮 绒絨 软軟 锐銳 润潤
洒灑 萨薩 赛賽 伞傘 丧喪 骚騷 涩澀 杀殺 纱紗 筛篩 晒曬 删刪 陕陝 赡贍 缮繕
伤傷 赏賞 烧燒 绍紹 设設 绅紳 审審 肾腎 声聲 胜勝 绳繩 圣聖 师師 湿濕 诗詩
时時 识識 实實 蚀蝕 势勢 视視 适適 释釋 饰飾 寿壽 兽獸 书書 属屬 术術 树樹
帅帥 双雙 谁誰 税稅 顺順 说說 硕碩 丝絲 讼訟 颂頌 苏蘇 诉訴 虽雖 随隨 岁歲
孙孫 损損 缩縮 琐瑣 态態 摊攤 谈談 坛壇 叹嘆 汤湯 烫燙 涛濤 讨討 腾騰 题題
体體 条條 铁鐵 厅廳 听聽 统統 头頭 图圖 团團 颓頹 脱脫 驮馱 洼窪 袜襪 弯彎
万萬 网網 韦韋 违違 围圍 为為 维維 伟偉 纬緯 卫衛 谓謂 温溫 闻聞 问問 稳穩
务務 雾霧 误誤 牺犧 习習 戏戲 细細 虾蝦 辖轄 峡峽 侠俠 狭狹 吓嚇 纤纖 鲜鮮
贤賢 显顯 险險 现現 献獻 县縣 线線 宪憲 乡鄉 详詳 响響 项項 萧蕭 销銷 晓曉
啸嘯 协協 胁脅 谐諧 写寫 泻瀉 谢謝 兴興 须須 许許 绪緒 续續 悬懸 选選 学學
询詢 训訓 讯訊 逊遜 压壓 厌厭 哑啞 亚亞 严嚴 盐鹽 颜顏 阎閻 艳豔 验驗 阳陽
养養 样樣 痒癢 谣謠 摇搖 尧堯 药藥 爷爺 业業 叶葉 页頁 医醫 仪儀 义義 亿億
忆憶 议議 异異 译譯 阴陰 银銀 隐隱 应應 婴嬰 樱櫻 鹰鷹 营營 蝇蠅 赢贏 拥擁
踊踴 优優 忧憂 邮郵 犹猶 诱誘 屿嶼 语語 誉譽 郁鬱 预預 驭馭 鸳鴛 渊淵 园園
员員 圆圓 缘緣 远遠 愿願 约約 跃躍 钥鑰 云雲 运運 韵韻 杂雜 灾災 载載 赞贊
凿鑿 责責 择擇 则則 泽澤 贼賊 赠贈 铡鍘 闸閘 诈詐 斋齋 债債 战戰 张張 涨漲
帐帳 账賬 这這 针針 侦偵 诊診 阵陣 挣掙 争爭 郑鄭 证證 织織 职職 执執 纸紙
挚摯 掷擲 帜幟 质質 终終 种種 众眾 皱皺 昼晝 骤驟 猪豬 诸諸 烛燭 嘱囑 筑築
铸鑄 专專 转轉 赚賺 庄莊 装裝 壮壯 状狀 锥錐 谆諄 浊濁 兹茲 资資 渍漬 踪蹤
综綜 总總 纵縱 邹鄒 诅詛 组組 钻鑽 编編 贬貶 辩辯 辫辮 滨濱 殡殯 缤繽 鬓鬢
驳駁 钵缽 铂鉑 财財 侧側 测測 场場 畅暢 钞鈔 车車 彻徹 衬襯 撑撐 绸綢 凑湊
挡擋 荡蕩 捣搗 导導 垫墊 钓釣 调調 叠疊 钉釘 顶頂 订訂 赌賭 镀鍍 恶惡 讹訛
缔締 颠顛 阅閱 悦悅 妆妝 谤謗 镑鎊 剥剝 贝貝 败敗 货貨 贯貫 顽頑 间間 闲閒
试試 绿綠 谊誼 诀訣 遗遺 铃鈴 锁鎖 镜鏡 饮飲 饼餅 鸽鴿 轨軌 后後
"""
# Traditional-script markers with no simplified pair of their own (Taiwan
# usage): 妳 is the traditional female 「你」, absent from simplified prose.
_TRAD_EXTRA = "妳"


def _build_script_tables() -> tuple[frozenset[str], frozenset[str]]:
    """Parse the pair table into (simplified-only, traditional-only) char sets.

    Malformed entries fail loudly at import: a pair whose two halves are the
    same character, or a traditional half already taken by another pair, would
    silently skew every later count.
    """
    simp: set[str] = set()
    trad: set[str] = set()
    for token in _PAIRS_TEXT.split():
        if "?" in token or len(token) != 2:
            raise ValueError(f"malformed simp/trad pair token: {token!r}")
        s, t = token[0], token[1]
        if s == t:
            raise ValueError(f"non-converting pair: {token!r}")
        if t in trad and s not in simp:
            raise ValueError(f"traditional char claimed twice: {t!r}")
        simp.add(s)
        trad.add(t)
    for ch in _TRAD_EXTRA:
        if ch in simp:
            raise ValueError(f"traditional alias collides with simplified set: {ch!r}")
        trad.add(ch)
    overlap = simp & trad
    if overlap:
        raise ValueError(f"chars counted as both simplified and traditional: {sorted(overlap)}")
    return frozenset(simp), frozenset(trad)


_SIMP_CHARS, _TRAD_CHARS = _build_script_tables()


def _clean(text: str) -> str:
    """Strip URLs, then whitespace/punctuation/digits (设计 7.1 step 1)."""
    return _KEEP_RE.sub("", _URL_RE.sub(" ", text or ""))


def detect_language(text: str, *, fallback_pin: str = "zh-CN") -> str:
    """One parent line -> ``zh-CN`` | ``yue`` | ``en`` | ``zh-Hant``.

    Decision order is the M7 contract (yue -> zh-Hant -> en ->
    ``normalize_language(fallback_pin)`` -> zh-CN). Never raises, never returns
    anything outside :data:`DETECTED_LANGUAGES`.
    """
    pin = normalize_language(fallback_pin)
    cleaned = _clean(text)
    if not cleaned:
        return pin
    han = [ch for ch in cleaned if _HAN_RE.match(ch)]
    han_chars = len(han)
    joined = "".join(han)

    # 1) Cantonese: any strong bigram, or enough strong singles (a short
    # shared-form line with ONE EXCLUSIVE Cantonese character is enough —
    # 「嘅」/「唔該」). P4 独立 Review 修订：the ambiguous tier (係/傾, which
    # traditional-Mandarin prose also uses) is a multi-feature CONJUNCTION —
    # 「沒關係」「我想傾訴一下」must stay out of yue, so an ambiguous single
    # only counts when a Cantonese-exclusive function character co-occurs
    # (「佢係邊個」: 佢 + 係 -> yue; 「沒關係」: 係 alone -> not yue).
    if any(word in joined for word in _YUE_WORDS):
        return YUE
    yue_singles = sum(1 for ch in han if ch in _YUE_SINGLE)
    yue_ambiguous = sum(1 for ch in han if ch in _YUE_AMBIGUOUS_SINGLE)
    if (yue_singles >= 2
            or (0 < han_chars <= 6 and yue_singles >= 1)
            or (yue_singles >= 1 and yue_ambiguous >= 1)):
        return YUE

    # 2) Traditional Chinese: strictly more unambiguous traditional markers
    # than simplified ones (a lone traditional char inside a simplified line
    # — e.g. one pasted book title — must not flip the whole turn).
    trad = sum(1 for ch in han if ch in _TRAD_CHARS)
    simp = sum(1 for ch in han if ch in _SIMP_CHARS)
    if trad >= 1 and trad > simp:
        return ZH_HANT

    # 3) English: a real English presence, not a sprinkled English word.
    en_letters = sum(len(word) for word in _EN_WORD_RE.findall(cleaned)
                     if len(word) >= 2)
    if en_letters >= 4 and en_letters > han_chars * 2:
        return EN

    # 4/5) Simplified evidence, or han-dominant mixed script -> zh-CN; a line
    # with no decodable script evidence at all (pure shared-form han like
    # 「你好」, or bare short English like 「hi」) falls back to the pin.
    if simp >= 1:
        return ZH_CN
    if han_chars and en_letters:
        return ZH_CN
    return pin


def detect_reply_language(text: str) -> str:
    """Classify a REPLY from its own text (pin zh-CN).

    The evaluation replay uses this to verify language purity (AC-T5/T-8): a
    simplified question whose answer is written from traditional book material
    must come back ``zh-CN``, a traditional question's answer ``zh-Hant``, a
    Cantonese question's answer ``yue`` and an English question's answer
    ``en``.
    """
    return detect_language(text, fallback_pin="zh-CN")

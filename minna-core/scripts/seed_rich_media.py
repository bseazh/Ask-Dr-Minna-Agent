#!/usr/bin/env python
"""Seed the rich-media catalog with real micro-lesson MP4s (Spec 16 M-C1).

Wave 10 reshaping: the 4-second colour-bar placeholder videos are gone. Every
video entry now is a real parenting micro-lesson assembled from three real
assets:

1. **Cover PNG (1280x720, Pillow)** — creamy-green gradient background, elegant
   CJK title, category tag, three takeaway cards and a ``Dr Minna 育儿微课``
   corner badge. Never a plain colour block.
2. **Voiceover MP3** — the Zhou-Doctor cloned voice via MiniMax ``t2a_v2``
   (``minna_cn_clone03``, ``speed=1.0``) narrating the lesson script. Generated
   files are idempotently cached: an existing non-empty MP3 is never re-billed.
   Without ``MINIMAX_API_KEY`` a warm soft-tone audio bed is synthesised locally
   instead (honest fallback, clearly counted in the seed stats).
3. **Lesson MP4 (ffmpeg)** — cover still + real voice, H.264 + AAC with
   ``-movflags +faststart`` so parents get instant start and smooth seeking.

Each of the 8 parenting categories carries 2 demo lessons (16 total). Every
lesson has a 120-180 char spoken script (empathy + one core method + one
sentence of usable talk-track) and a ~30-char ``summary_zh`` stored on the
catalog row next to the new ``cover_key``.

Idempotency: catalog rows are keyed by ``(section, title_zh)`` -- a rerun never
duplicates a row; media files are keyed by their storage key -- an existing
non-empty file is reused, a missing file is regenerated (self-healing after a
storage wipe), so MiniMax is never charged twice for the same lesson.

Usage:
    python scripts/seed_rich_media.py                 # seed + summary
    python scripts/seed_rich_media.py --verify        # seed + HTTP + ffprobe check
    MINNA_STORE_BACKEND=postgres MINIMAX_API_KEY=... python scripts/seed_rich_media.py

PDF Chinese typography and the PNG covers need one CJK font: set ``MINNA_CJK_FONT``
to a TTF/TTC path or rely on the built-in probe list (Linux Noto CJK / WQY, macOS
Hiragino / STHeiti / Songti / Arial Unicode). The script refuses to emit a PDF
or cover with missing glyphs -- it exits with an explicit error instead.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Shared explicit-account provisioning (WP2 step 11 / G-11): no seeded
# default accounts, no hardcoded password anywhere in this script.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from minna.domains.catalog import service as catalog  # noqa: E402
from minna.domains.catalog.signing import resolve_local_media_path  # noqa: E402
from _dev_provisioning import provision_parents  # noqa: E402

AUDIO_SECONDS = 20
MIN_VALID_FILE_BYTES = 1024
COVER_W, COVER_H = 1280, 720

# Warm cream-green design language (Spec 16 redline #2 palette).
_BG_TOP = (247, 245, 236)  # #f7f5ec cream white
_BG_BOTTOM = (233, 239, 226)  # #e9efe2 soft green wash
_DEEP_GREEN = (27, 67, 50)  # #1b4332 headline
_MID_GREEN = (41, 77, 57)  # #294d39 badge / body text
_SOFT_GREEN = (63, 122, 94)  # #3f7a5e category tag
_GOLD_SOFT = (232, 196, 117)  # #e8c475 decorative dot

VIDEO_TAIL_LABEL = "Ask Dr Minna · 家长支持中心"

# ---------------------------------------------------------------------------
# 16 demo micro-lessons (8 categories x 2, Spec 16 M-C1 #1)
# (category_code, title_zh, title_en, summary_zh, points, script)
# ---------------------------------------------------------------------------

MICRO_LESSONS: tuple[tuple[str, str, str, str, tuple[str, str, str], str], ...] = (
    (
        "emotion_behavior",
        "孩子在超市躺地大哭：当下的第一步怎么做",
        "Tantrum in public: the very first step",
        "孩子当众崩溃不可耻，先接住情绪再讲规则，一步步来。",
        ("先蹲下与孩子平视", "替他说出此刻感受", "平静后再给两个选项"),
        "孩子在超市躺地大哭，围观的目光常让家长又急又羞。其实这不是孩子不听话，"
        "而是他的情绪脑还没发育到能当场自控。当下的第一步，是蹲下来，用平静的语气替他说出感受："
        "你很想要那个玩具，妈妈不买，你特别失望。被说中的情绪会明显降温。"
        "等哭声小了，再给出两个可选项：你可以牵着我的手走，或者坐在推车里，你来选。"
        "这一句把主动权还给孩子，冲突往往就此化解。",
    ),
    (
        "emotion_behavior",
        "早上叫了三遍还不动，一催就发脾气怎么办",
        "Morning nagging turns into a meltdown",
        "催促是失灵的开关，把叫三遍换成提前预告和有限选择。",
        ("提前十分钟预告", "给两个有限选项", "让闹钟替你催"),
        "早上叫三遍不动、一催就炸，多数时候不是对抗，而是孩子还沉浸在自己的节奏里，"
        "被打断的瞬间只剩下烦躁。试着把催促换成提前预告：出门前十分钟说一次，"
        "再玩十分钟我们就要穿鞋了，让他心里先有个收尾。到点后给有限选择："
        "你想自己走出门，还是让爸爸抱出去？并可以把闹钟交给孩子按——由闹钟宣布时间，"
        "家长就从坏人的位置上退了下来。坚持一两周，早晨的火药味会明显变淡。",
    ),
    (
        "adhd_attention",
        "写作业坐不住，五分钟喝一次水怎么破",
        "Homework wiggles: the five-minute water run",
        "坐不住不是态度差，把长任务切片，用计时器给专注一个形状。",
        ("任务切成十五分钟块", "桌面只留必需品", "休息由孩子自己赚"),
        "写作业五分钟喝一次水、削一次铅笔，看起来是分心，其实是孩子的大脑在给太长的任务找出口。"
        "与其反复提醒坐好，不如把作业切成十五分钟一小段：先和孩子一起列出今天的任务，"
        "挑最简单的一段开始；桌面上只留当前这一科的东西，其他全部收走。"
        "每完成一段，让他自己休息五分钟——休息是赚来的，专注就有了形状。"
        "孩子跑偏时别讲道理，只需要指指任务卡，问一句：我们现在在哪一段？",
    ),
    (
        "adhd_attention",
        "把专注开关找回来：三个在家能玩的小游戏",
        "Three at-home focus games",
        "专注力是练出来的肌肉，三个每日十分钟小游戏轻松上手。",
        ("舒尔特方格找数字", "听指令做动作", "每日固定十分钟"),
        "很多家长问：专注力能练吗？能，它像肌肉，靠小游戏日复一日地锻炼。"
        "第一个是舒尔特方格：把一到九打乱写在格子里，让孩子按顺序指认，记录每次用时。"
        "第二个是听指令做动作：摸头，再拍手两下，指令越长越有趣。"
        "第三个是木头人升级版：音乐一停就定住，坚持十秒。"
        "每天固定十分钟，放在晚饭前最清醒的时段。练完记得夸具体："
        "今天你找得比昨天快了十秒。被看见的进步，下次会更愿意出现。",
    ),
    (
        "autism_spectrum",
        "谱系孩子换活动就崩溃：视觉过渡卡这样用",
        "Transition cards for autistic routines",
        "突然切换是崩溃开关，视觉过渡卡让接下来变得看得见。",
        ("一张卡一个环节", "提前出示下一张", "完成后翻卡收尾"),
        "谱系孩子换活动就崩溃，往往不是任性，而是突然二字——他不知道接下来会发生什么。"
        "视觉过渡卡就是把时间变得看得见：把一天的环节做成图卡，洗澡是洗澡卡，吃饭是吃饭卡。"
        "当前活动还在进行时，就提前把下一张卡放到孩子面前：积木收好以后，我们吃水果。"
        "结束后请孩子亲手把这张卡翻面或收进完成袋。翻卡这个动作给了结束一个明确的仪式感，"
        "崩溃的次数通常会一段一段地降下来。",
    ),
    (
        "autism_spectrum",
        "提前预告与计时器：让日常过渡不再失控",
        "Timers and previews for smoother transitions",
        "预告加计时器双保险，把突发切换变成可预期的日常。",
        ("口头预告要具体", "计时器可视化", "预告后留缓冲"),
        "对谱系孩子来说，再玩五分钟就走如果只停在嘴上，等于没有说。提前预告要具体到画面："
        "分钟走到红色，我们就把车车放回盒子，然后上车。再配一个可视化的计时器——"
        "沙漏或者只剩圆图的倒计时软件，让时间流逝看得见。预告之后留两分钟缓冲，别说到就到。"
        "刚开始孩子仍可能抗拒，这很正常；同一套流程坚持用，孩子对接下来有了把握，"
        "过渡时刻的眼泪会明显减少。",
    ),
    (
        "learning_difficulty",
        "作业拖到半夜：把大任务切成小块",
        "Slice big homework into small wins",
        "拖延常因任务太大太模糊，切小块、写下来、先做三分钟。",
        ("拆成可勾选小步", "每步只写一件事", "三分钟规则启动"),
        "作业拖到半夜，孩子不是懒，而是望着一大坨任务不知道从哪儿下口。帮他做一次任务解剖："
        "把写作文切成列三个开头、挑一个写五句、读给爸妈听，每一小步写在一行，做完勾掉一格。"
        "启动难就用三分钟规则：只要求先做三分钟，做不下去可以停——多数孩子一旦开始，就会继续下去。"
        "深夜陪写最伤关系，宁可当晚只完成一半，也把睡觉时间守住：睡眠不足，"
        "第二天的专注只会更差。",
    ),
    (
        "learning_difficulty",
        "陪写作业不吼叫：先练启动，再谈坚持",
        "Start first, sustain later: no-yelling homework",
        "吼叫救不了拖延，家长退半步管启动，孩子自己练坚持。",
        ("固定时间固定位置", "启动只陪三分钟", "坚持交给孩子记录"),
        "陪写作业最常见的循环是：孩子磨蹭，家长催，越催越慢，最后吼收场。"
        "破局的关键是把管全程改成管启动：固定时间、固定位置，开始的前三分钟坐在旁边帮他进入状态，"
        "三分钟后起身离开，把书桌还给他。他走神时，不吼不催，走回来轻轻指一下题目就好。"
        "坚持本身交给孩子：让他自己记录每天坚持了几个十五分钟，攒够十次换一个小心愿。"
        "启动是你的，坚持是他的，界限清楚，火气自然小。",
    ),
    (
        "screens_games",
        "约定时间到了收平板就大哭，怎么温和而坚定",
        "Holding the screen rule with warmth",
        "规则温和而坚定：提前提醒、共情不妥协、结束后拥抱。",
        ("结束前五分钟提醒", "共情但不加时", "哭完平静再复盘"),
        "到了约定时间收平板，孩子大哭，考验的是家长能不能温和而坚定。温和，是先共情："
        "时间到了，你还想玩，停下来真的很难受。坚定，是不因为哭声加时——加一次时，"
        "规则就变成了讨价还价。可以给一个过渡仪式：最后五分钟提醒一次，让孩子亲手按暂停，"
        "把平板放到约定的睡觉盒里。哭就陪着他哭完，不羞辱不冷战。等平静下来再复盘一句："
        "明天你想先玩还是后玩？规则还在，联结也在。",
    ),
    (
        "screens_games",
        "和孩子一起定「屏幕公约」：参与才有执行",
        "Co-sign the family screen pact",
        "公约孩子参与定才愿意守：时间、地点、结束方式写清楚。",
        ("孩子先提愿望", "用集数代替分钟", "全家签名贴客厅"),
        "屏幕公约要孩子参与定，才会被孩子执行。起草时让孩子先说我想要的，你再补我担心的，"
        "两边一起写成三句话：什么时间可以玩、一次玩多久、设备在哪充电过夜。"
        "时间单位用两集、两局代替三十分钟，孩子自己看得到结束点。"
        "结束前五分钟给一次提醒，到点请孩子自己按下暂停——自己按下去的暂停，"
        "比被抢走设备平静得多。全家签名贴在客厅，每两周家庭会议回顾一次，孩子永远有提案权。",
    ),
    (
        "family_relation",
        "老大觉得我们偏心弟弟妹妹，怎么跟老大连心",
        "Reaching the jealous older child",
        "老大要的不是公平分物，是确定自己仍被特别地爱着。",
        ("每周专属十五分钟", "不说你是老大要让", "把偏爱说出口"),
        "老大抱怨你们都偏爱弟弟，最忌讳的回应是哪有，我们最公平——他的感受被否定，只会更委屈。"
        "老大要的其实不是分物绝对平均，而是确认自己仍被特别地爱着。每周给他十五分钟专属时间："
        "不看手机、不带弟弟，由他决定一起做什么，并告诉全家这是哥哥的特别时光。"
        "平时少说你是老大要让着妹妹，多说你是哥哥，妹妹最听你的话了。"
        "被偏爱说出口的孩子，才不需要用捣乱来确认爱。",
    ),
    (
        "family_relation",
        "二胎争抢玩具：不当法官，当翻译",
        "Sibling fights: translate, don't judge",
        "争抢别急着判谁对，当翻译帮他们说出需求与感受。",
        ("先描述再询问", "替双方翻译感受", "方案还给孩子"),
        "两个孩子争玩具，家长一当法官，就永远有输家和不服。换一个角色：当翻译。"
        "先按住物品不下结论，替两边把话说出来：你想玩，你也想玩，玩具只有一个。"
        "再各自翻译感受：妹妹拿走时你吓了一跳；姐姐还没玩完，被打断很着急。"
        "被听懂之后，火气就小了一半，这时把方案还给他们：轮流玩？一起玩？换一个？你们商量。"
        "哪怕商量得笨拙也没关系——谈判的能力，就是在一次次争抢里长出来的。",
    ),
    (
        "school_issues",
        "孩子说在学校没朋友、被抢东西也不敢说",
        "When school feels friendless",
        "先接住孤单的感受，再用角色扮演练出敢开口的那句话。",
        ("别急着给建议", "在家演一遍", "练一句求助话术"),
        "孩子说在学校没朋友，先忍住讲道理的冲动，把感受接住：一个人玩的时候，"
        "心里有点空空的，对吗？被理解的孤单才愿意继续开口。然后在家里练：和他玩角色扮演，"
        "你演抢东西的同学，让他练那句最重要的话——还给我，这是我的。声音要稳，眼睛要看着对方。"
        "再演一次求助：老师，我需要帮忙。社交的勇气不是天生的，是把困难场景预演过很多遍的孩子，"
        "才敢在真实世界里开口。",
    ),
    (
        "school_issues",
        "帮害羞的孩子迈出社交第一步：角色扮演练习",
        "Role-play the first social step",
        "害羞不是缺点，用低压力的小练习把第一步拆到最小。",
        ("社交拆成小步", "先练微笑打招呼", "夸具体的勇敢瞬间"),
        "害羞的孩子不是不想交朋友，是那扇门对他来说太重了。帮他把它拆小：第一步只练对同学微笑，"
        "第二步练说早，第三步才是问能不能一起玩。每一步都在家里先演：毛绒玩具当同学，"
        "你示范一遍，他练一遍，练到脱口而出。放学后别问今天交到朋友了吗，"
        "改问今天有没有哪个瞬间，你对自己挺满意？他会记得那个主动微笑的瞬间。"
        "被具体夸过的勇气，下一次会更愿意出现。",
    ),
    (
        "adolescence",
        "青春期一回家就锁门，说两句就嫌烦顶嘴",
        "The locked bedroom years",
        "锁门是青春期的距离宣言，先敲门再说话，关系先于管教。",
        ("进门先敲门", "闲聊不带目的", "规则一起商量改"),
        "青春期孩子一回家就锁门，说两句就嫌烦——这不是叛逆爆发，而是他在练习我和你是两个独立的人。"
        "硬闯只会把门锁得更紧。先从物理尊重开始：进他房间前敲门，等他说进。"
        "对话改成不带目的的闲聊：饭后递个水果，聊聊他正在追的球队或游戏，不评价不追问成绩。"
        "确实要谈的规则，用商量的句子开头：我们重新定个方案，你的想法是？"
        "关系通了，管教才进得去。",
    ),
    (
        "adolescence",
        "打开话匣子：先接情绪，再谈事情",
        "Feelings first, facts later with teens",
        "顶嘴背后是情绪，接住情绪、放下说教，孩子才肯开口。",
        ("先复述他的情绪", "少问多听", "分享你的糗事"),
        "和青春期孩子聊不下去，常常因为我们一开口就是事：作业、成绩、手机。孩子听到的却是你不行。"
        "换个顺序：先接情绪，再谈事情。他说烦死了别管我，先复述：听起来你今天憋了不少火。"
        "复述得准，他的肩膀就松一半。想多听就少问，把你怎么又换成然后呢？"
        "周末可以分享一件你当年的糗事——父母先暴露不完美，孩子才相信说真话是安全的。"
        "话匣子不是被问开的，是被接住之后自己打开的。",
    ),
)

# Fallback scripts for the Wave-0 legacy rows (vid_01..08 demos, toolbox demo
# clips): one per category plus the toolbox pattern. Same Zhou-Doctor tone.
CATEGORY_FALLBACK: dict[str, tuple[str, tuple[str, str, str], str]] = {
    "emotion_behavior": (
        "孩子发脾气，先接住情绪再立规则",
        ("蹲下来说感受", "共情不是纵容", "平静后再讲规则"),
        "孩子发脾气，多数时候不是故意作对，而是情绪涌上来时找不到出口。"
        "他最需要的不是道理，而是先被接住：蹲下来，替他说出此刻的感受，"
        "等声音小了，再一起想下一步。你可以试试这句：你很生气，我在这里陪你，"
        "等你好一点我们再想办法。共情不等于纵容，规则可以在风平浪静之后慢慢立起来。",
    ),
    "adhd_attention": (
        "坐不住不是态度差，给专注一个形状",
        ("任务切成小段", "计时器划边界", "把掌控还给孩子"),
        "孩子坐不住、丢三落四，常常不是态度问题，而是大脑的刹车还在发育。"
        "与其反复提醒，不如帮他把任务切小、把时间看得见：一段只做一件事，"
        "用计时器划出专注的边界。你可以试试这句：我们先专注十五分钟，"
        "完成了你说了算，休息五分钟。把掌控感一点点交还给孩子，专注才会慢慢长出来。",
    ),
    "autism_spectrum": (
        "让接下来看得见，过渡就不失控",
        ("预告要具体", "视觉卡提示", "留出缓冲时间"),
        "谱系孩子对突然特别敏感，换活动、换路线都可能引发崩溃。提前预告加视觉提示，"
        "是最好的减震器：把接下来发生的事变成看得见的图卡和具体的画面。"
        "你可以试试这句：这张卡做完以后，下一张是吃饭，我们先收玩具。"
        "当接下来可以预期，孩子的安全感会明显回升，眼泪和僵持都会减少。",
    ),
    "learning_difficulty": (
        "大任务切成小块，拖延自然松动",
        ("切成一口小块", "完成就勾一格", "守住睡眠时间"),
        "作业拖到半夜，往往不是懒，而是任务太大、不知从何下手。帮孩子把大任务切成"
        "一口一口的小块，每完成一格就勾掉一格，让进度看得见。你可以试试这句："
        "我们不写作文，先只列三个开头，选一个你最满意的。启动之后多数孩子能继续；"
        "若实在卡住，守住睡眠，明天再战，比深夜吼完两败俱伤划算得多。",
    ),
    "screens_games": (
        "屏幕规则温和而坚定，孩子更安心",
        ("提前五分钟提醒", "孩子自己按暂停", "共情但不加时"),
        "收平板就大哭，说明屏幕对孩子的吸引力远超他的自控力，这正是规则要上场的地方。"
        "规则要温和而坚定：提前五分钟提醒，到点由孩子自己按下暂停，哭可以陪，加时不行。"
        "你可以试试这句：我知道停下来很难，明天这个时间还可以玩，现在平板要去它的睡觉盒了。"
        "规则稳定，孩子反而更有安全感。",
    ),
    "family_relation": (
        "孩子争抢时，不当法官当翻译",
        ("先描述再询问", "翻译双方感受", "方案交还孩子"),
        "两个孩子之间的冲突，最忌讳家长当法官——判了这一个，就输了另一个。"
        "更好的角色是翻译：把两个人的感受和需求各自说出来，再让他们自己商量方案。"
        "你可以试试这句：你们都想要它，一个玩具两个人玩，可以怎么办？你们商量，我等着。"
        "被听见的孩子才放得下委屈，协商的能力也在一次次磨合里长出来。",
    ),
    "school_issues": (
        "接住孤单，把勇气一句一句练出来",
        ("先接住感受", "在家角色扮演", "练求助那句话"),
        "孩子在学校受了委屈回家不敢说，先别急着教他要勇敢。孤单和害怕需要先被接住："
        "被抢的时候，你心里又急又不敢出声，对吗？等他点头，再在家里用角色扮演，"
        "把他最需要的那句话练熟：请还给我，这是我的。勇气是被预演出来的。"
        "练习足够多次，他在真实操场上开口的概率会大很多。",
    ),
    "adolescence": (
        "先敲开门，再走进青春期的心",
        ("进门先敲门", "闲聊不问成绩", "规则用商量句"),
        "青春期孩子把你拒之门外，其实是在练习独立，而不是在拒绝你这个人。"
        "先尊重物理边界：进门先敲门，等他说进。再把聊天换成不带目的的闲聊，"
        "聊他在乎的球队、游戏和同学，少问成绩。你可以试试这句：我不催你写作业，"
        "就想听听你们队昨天那场。门会先开一条缝，关系就是从这条缝里回来的。",
    ),
    "toolbox": (
        "一张卡片练一周，方法才生根",
        ("挑最容易的一条", "一周只练一件事", "周五一起回顾"),
        "工具不是拿来一次性使用的。挑一张卡片，和孩子一起读一遍，然后从最容易的一条开始练习。"
        "一周只练一件事，周五晚饭后一起回顾：哪一刻最顺利？哪里卡住了？"
        "你可以试试这句：我们试试第一张卡，你先选，妈妈跟着你的节奏来。"
        "坚持两周再调整，方法才会有时间生根。",
    ),
}

# Spec 14 T1.4 exact audio titles.
AUDIO_LIBRARY: tuple[tuple[str, str, int, float, int], ...] = (
    ("睡前三分钟：放下今天的自责", "Three minutes tonight: put down the self-blame", 174, 0.25, 180),
    ("不小心朝孩子发火后，如何温和修复", "How to repair gently after losing your temper", 196, 0.35, 150),
    ("早高峰出门前的一分钟深呼吸", "One mindful minute before the morning rush", 220, 0.5, 60),
    ("给疲惫家长的肯定练习：你已经做得够好了", "Affirmation practice: you are doing enough", 164, 0.2, 240),
)

# Spec 14 T1.4 exact toolbox titles; bullets become the real printable PDF body.
TOOLBOX_LIBRARY: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "早晚日常视觉时间表（可打印贴墙版）",
        "Morning & Evening Visual Schedule (print-and-stick)",
        (
            "把一天分成「早上」「放学后」「睡前」三段，每段只贴 4-6 张图卡，宁少勿多。",
            "图卡顺序和孩子一起排：他参与排的顺序，他更愿意跟着走。",
            "完成一张翻一张或贴一张贴纸，让进展看得见，不用催。",
            "早上段建议只保留：起床、上厕所、穿衣、吃早餐、背包、出门。",
            "孩子卡住时，指图卡说话（「下一张是什么？」），不重复口头催促。",
            "坚持同一张表至少两周再调整；调整时和孩子说明改了什么、为什么。",
        ),
    ),
    (
        "家庭情绪温度计与冷静角指南",
        "Family Emotion Thermometer & Calm Corner Guide",
        (
            "温度计分 5 格：蓝色平静、绿色有点烦、黄色生气、橙色很生气、红色爆发。",
            "全家每人一个夹子，一天中随时移动自己的夹子，让孩子看到大人也会生气。",
            "冷静角不是罚站角：放软垫、抱枕、绘本和情绪瓶，孩子可以自己选择去。",
            "约定「红色之前可以先去冷静角」，在黄色阶段就练习离开现场。",
            "孩子平静后复盘：刚才是什么把你推高的？下次哪一格就可以开始求助？",
            "大人发火后要用行动修复：道歉、说明、拥抱，示范「情绪可以恢复」。",
        ),
    ),
    (
        "电子屏幕温和约定卡（亲子共签版）",
        "Family Screen-Time Pact (parent-child co-signed)",
        (
            "约定由亲子共同起草：孩子先说「我想要的」，家长再说「我担心的」。",
            "写清三件事：什么时候可以玩、一次玩多久、在哪里存放设备。",
            "时间用「集数/局数」代替「分钟」，孩子自己看得到结束点。",
            "结束前 5 分钟给一次提醒，结束时由孩子自己按下暂停，而不是大人抢夺。",
            "违规后果提前写好并与屏幕无关：不翻倍没收、不当众羞辱、不连坐。",
            "全家签名贴在客厅；每两周家庭会议回顾一次，孩子可以提案修改。",
        ),
    ),
    (
        "具体夸奖（Praise）每日练习速查卡",
        "Daily Specific-Praise Quick Reference Card",
        (
            "夸具体行为，不夸聪明：「你把积木按颜色分类了」优于「你真棒」。",
            "夸过程和策略：「你试了三种方法才拼好」，不夸结果。",
            "夸可见的细节：说出你看到的那一瞬间，孩子才知道你真的在注意他。",
            "每天至少 3 次具体夸奖，错开时间点：早餐后、放学后、睡前。",
            "孩子失败时夸尝试：「这次没成，但你没有扔积木，还检查了每一层。」",
            "避免比较式夸奖（「比弟弟强」）；只和孩子自己的过去比。",
        ),
    ),
)

PDF_FOOTNOTE = "Dr Minna 家庭支持中心 · 本卡片可自由打印、贴墙使用 · 配合视频演示效果更佳"

# Shared body for the fixed-key legacy sample printables (tool_01..03); honest
# generic guidance instead of pretending they match a specific tool's theme.
_LEGACY_TOOL_BULLETS: tuple[str, ...] = (
    "打印本页并贴在家庭常用区域，和孩子一起逐条阅读。",
    "先选一条最容易的开始，坚持一周后再增加下一条。",
    "配套演示视频在 Dr Minna 首页工具箱中可以随时观看。",
    "每周家庭会议回顾：哪一条最有效？哪一条需要调整？",
    "遇到困难时，可以在对话页把具体情况告诉 Dr Minna。",
)


# ---------------------------------------------------------------------------
# CJK font resolution (PDF covers and PNG covers must never miss glyphs)
# ---------------------------------------------------------------------------

_FONT_CANDIDATES: tuple[str, ...] = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    # Modern Debian/Ubuntu layout for fonts-wqy-zenhei (the old
    # /usr/share/fonts/wqy-zenhei/ path was pre-2010 packaging).
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
)

_GLYPH_PROBE = "育儿情绪工具箱早上起床温和坚定约定卡微课话术要点"


def find_cjk_font() -> tuple[str, int]:
    """Return ``(path, subfont_index)`` for one CJK-capable font covering the probe."""
    from reportlab.pdfbase.ttfonts import TTFontFile

    candidates = []
    env_font = os.environ.get("MINNA_CJK_FONT", "").strip()
    if env_font:
        candidates.append(env_font)
    candidates.extend(_FONT_CANDIDATES)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            indices = range(0, 6) if candidate.lower().endswith(".ttc") else [0]
            for idx in indices:
                try:
                    face = TTFontFile(candidate, subfontIndex=idx)
                    if all(ord(ch) in face.charToGlyph for ch in _GLYPH_PROBE):
                        return candidate, idx
                except Exception:
                    continue
    raise SystemExit(
        "seed_rich_media: no CJK-capable font found. Install fonts-noto-cjk "
        "(Debian/Ubuntu: `sudo apt-get install -y fonts-noto-cjk`) or set "
        "MINNA_CJK_FONT=/path/to/a/Chinese.ttf. Refusing to emit a PDF or cover "
        "with missing Chinese glyphs."
    )


def register_cjk_font() -> str:
    """Register and return one CJK-capable TTF for PDF embedding."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    path, idx = find_cjk_font()
    name = f"MinnaCJK-{abs(hash(path)) % 10000}{idx}"
    pdfmetrics.registerFont(TTFont(name, path, subfontIndex=idx))
    return name


# ---------------------------------------------------------------------------
# Cover art (Pillow, 1280x720) — creamy green, never a colour bar
# ---------------------------------------------------------------------------

def _pillow_font(size: int):
    """One truetype face for the cover; TTC subfont index honoured."""
    from PIL import ImageFont

    path, idx = find_cjk_font()
    try:
        return ImageFont.truetype(path, size, index=idx)
    except TypeError:  # very old Pillow without the index kwarg
        return ImageFont.truetype(path, size)


def _wrap_by_width(draw, text: str, font, max_width: float) -> list[str]:
    """Greedy character wrap measured by real pixel width (CJK friendly)."""
    lines: list[str] = []
    current = ""
    for ch in text:
        trial = current + ch
        if current and draw.textlength(trial, font=font) > max_width:
            lines.append(current)
            current = ch
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or [""]


def build_cover_png(
    path: Path,
    *,
    title: str,
    category_label: str,
    points: tuple[str, str, str],
    lesson_no: int,
) -> None:
    """Render the 1280x720 lesson cover (Spec 16 M-C1 #2).

    Layout: cream-green gradient + soft decorative dots, a deep-green
    ``Dr Minna 育儿微课`` badge, a category tag, the elegant two-line headline,
    three numbered takeaway cards and the bottom support-centre footer.
    """
    from PIL import Image, ImageDraw

    title_font = _pillow_font(58)
    badge_font = _pillow_font(30)
    tag_font = _pillow_font(26)
    point_font = _pillow_font(30)
    footer_font = _pillow_font(22)

    image = Image.new("RGB", (COVER_W, COVER_H), _BG_TOP)
    draw = ImageDraw.Draw(image)
    # Vertical cream -> soft-green gradient, painted row by row.
    for y in range(COVER_H):
        blend = y / (COVER_H - 1)
        row = tuple(int(a + (b - a) * blend) for a, b in zip(_BG_TOP, _BG_BOTTOM))
        draw.line([(0, y), (COVER_W, y)], fill=row)

    overlay = Image.new("RGBA", (COVER_W, COVER_H), (0, 0, 0, 0))
    ov = ImageDraw.Draw(overlay)
    # Soft decorative washes: top-right deep-green disc, bottom-left gold disc.
    ov.ellipse([COVER_W - 300, -160, COVER_W + 120, 260], fill=(63, 122, 94, 46))
    ov.ellipse([-140, COVER_H - 220, 180, COVER_H + 140], fill=(232, 196, 117, 60))
    image.paste(overlay, (0, 0), overlay)
    draw = ImageDraw.Draw(image)

    # Corner badge + category tag.
    badge_text = "Dr Minna 育儿微课"
    badge_w = draw.textlength(badge_text, font=badge_font)
    draw.rounded_rectangle([72, 56, 72 + badge_w + 56, 118], radius=31, fill=_DEEP_GREEN)
    draw.text((100, 66), badge_text, font=badge_font, fill=(255, 255, 255))
    tag_w = draw.textlength(category_label, font=tag_font)
    draw.rounded_rectangle(
        [72 + badge_w + 80, 58, 72 + badge_w + 104 + tag_w, 116], radius=29, fill=_SOFT_GREEN
    )
    draw.text((72 + badge_w + 92, 66), category_label, font=tag_font, fill=(255, 255, 255))
    draw.text((COVER_W - 150, 62), f"No.{lesson_no:02d}", font=badge_font, fill=_SOFT_GREEN)

    # Headline (two lines max).
    x_margin, title_top = 72, 170
    for line in _wrap_by_width(draw, title, title_font, COVER_W - x_margin * 2)[:2]:
        draw.text((x_margin, title_top), line, font=title_font, fill=_DEEP_GREEN)
        title_top += 84

    # Three takeaway cards.
    card_top = 390
    card_h, card_gap, card_inset = 76, 18, 30
    for i, point in enumerate(points):
        top = card_top + i * (card_h + card_gap)
        overlay = Image.new("RGBA", (COVER_W, COVER_H), (0, 0, 0, 0))
        ov = ImageDraw.Draw(overlay)
        ov.rounded_rectangle(
            [x_margin, top, COVER_W - x_margin, top + card_h],
            radius=22,
            fill=(255, 255, 255, 216),
        )
        image.paste(overlay, (0, 0), overlay)
        draw = ImageDraw.Draw(image)
        cx, cy = x_margin + card_inset, top + card_h // 2
        draw.ellipse([cx - 17, cy - 17, cx + 17, cy + 17], fill=_MID_GREEN)
        draw.text((cx - 9, cy - 15), str(i + 1), font=point_font, fill=(255, 255, 255))
        draw.text((cx + 40, cy - 19), point, font=point_font, fill=_MID_GREEN)

    # Footer rule + label.
    draw.line([(x_margin, COVER_H - 64), (COVER_W - x_margin, COVER_H - 64)], fill=_SOFT_GREEN, width=2)
    draw.text((x_margin, COVER_H - 52), VIDEO_TAIL_LABEL, font=footer_font, fill=_MID_GREEN)

    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")


# ---------------------------------------------------------------------------
# Voiceover: MiniMax cloned voice, warm local bed as the honest fallback
# ---------------------------------------------------------------------------

CLONE_VOICE_ID = "minna_cn_clone03"  # Zhou-Doctor cloned voice, Spec 17 re-clone
VOICE_SPEED = 1.0  # locked, same contract as deploy/tencent-voice.yaml
CHARS_PER_SECOND = 4.3  # zh narration @ speed 1.0 incl. punctuation pauses


def _probe_audio_seconds(path: Path) -> float:
    """Real container duration via ffprobe; 0.0 when unreadable."""
    if not shutil.which("ffprobe"):
        return 0.0
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if completed.returncode != 0:
        return 0.0
    try:
        return float(completed.stdout.decode("ascii", errors="replace").strip() or 0)
    except ValueError:
        return 0.0


def synthesize_voiceover(path: Path, text: str) -> None:
    """MiniMax ``t2a_v2`` cloned-voice MP3; raises on any failure so the caller
    can fall back (never writes a fake or empty file)."""
    api_key = os.environ.get("MINIMAX_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("MINIMAX_API_KEY not configured")
    import httpx

    base = os.environ.get("MINIMAX_TTS_BASE_URL", "https://api.minimax.chat/v1").rstrip("/")
    group = os.environ.get("MINIMAX_GROUP_ID", "").strip()
    payload = {
        "model": os.environ.get("MINIMAX_TTS_MODEL", "speech-01-turbo"),
        "text": text,
        "voice_setting": {
            "voice_id": os.environ.get("MINIMAX_TTS_VOICE_ID", CLONE_VOICE_ID),
            "speed": VOICE_SPEED,
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3"},
    }
    with httpx.Client(trust_env=False, timeout=90.0) as client:
        response = client.post(
            f"{base}/t2a_v2" + (f"?GroupId={group}" if group else ""),
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"minimax tts failed: status={response.status_code}")
        audio_hex = str(response.json().get("data", {}).get("audio") or "")
    audio = bytes.fromhex(re.sub(r"\s", "", audio_hex))
    if len(audio) < 2000:
        raise RuntimeError("minimax tts returned no usable audio")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(audio)


def build_warm_fallback_audio(path: Path, seconds: int) -> None:
    """Key-less fallback: a soft two-tone hum bed (never silent, never fake
    speech) used only when MiniMax credentials are absent or the call fails."""
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", f"sine=frequency=174:duration={seconds}:sample_rate=44100",
            "-f", "lavfi", "-i", f"sine=frequency=262:duration={seconds}:sample_rate=44100",
            "-filter_complex",
            "[0][1]amix=inputs=2:duration=longest,tremolo=f=0.3:d=0.5,lowpass=f=800,volume=0.4",
            "-c:a", "libmp3lame", "-q:a", "6",
            str(path),
        ]
    )


def _voiceover_seconds_hint(script: str) -> int:
    """Design target 15-25s (Spec 16 redline #3) for the fallback bed."""
    estimated = len(script) / CHARS_PER_SECOND
    return int(max(15, min(25, estimated)))


# ---------------------------------------------------------------------------
# Media synthesis (ffmpeg) with atomic self-healing writes
# ---------------------------------------------------------------------------

def _ensure_file(storage_key: str, build) -> Path:
    """Reuse the existing non-empty file, otherwise build it atomically.

    The in-flight name keeps the real suffix (``x.mp4.partial.mp4``) because
    ffmpeg infers the muxer from the output extension -- a bare ``.tmp`` would
    fail with "Unable to choose an output format".
    """
    path = resolve_local_media_path(storage_key)
    if path.is_file() and path.stat().st_size >= MIN_VALID_FILE_BYTES:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.partial{path.suffix}")
    try:
        build(tmp)
        if not tmp.is_file() or tmp.stat().st_size < MIN_VALID_FILE_BYTES:
            raise RuntimeError(f"media synthesis produced nothing usable for {storage_key}")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("seed_rich_media: ffmpeg binary not found on PATH.")
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def build_lesson_mp4(path: Path, *, cover_png: Path, voice_mp3: Path) -> None:
    """H.264 + AAC lesson: cover still + real narration, faststart for instant
    playback and smooth seeking (Spec 16 M-C1 #4)."""
    _run_ffmpeg(
        [
            "-loop", "1", "-i", str(cover_png),
            "-i", str(voice_mp3),
            "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
            "-preset", "veryfast", "-r", "30",
            "-c:a", "aac", "-b:a", "128k",
            "-shortest",
            "-movflags", "+faststart",
            str(path),
        ]
    )


def build_audio(path: Path, *, tone_hz: int, tremolo_hz: float, seconds: int) -> None:
    """Calm MP3: slow-breathing sine with a gentle tremolo, playable anywhere."""
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", f"sine=frequency={tone_hz}:duration={seconds}:sample_rate=44100",
            "-af", f"tremolo=f={tremolo_hz}:d=0.7,volume=0.5",
            "-c:a", "libmp3lame", "-q:a", "9",
            str(path),
        ]
    )


def build_tool_pdf(path: Path, *, title: str, bullets: tuple[str, ...]) -> None:
    """Real Chinese A4 printable: title, ruled sections and wrapped body text."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    font = register_cjk_font()
    width, height = A4
    margin = 54
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(title)

    # Header band + title.
    c.setFillColorRGB(0.29, 0.44, 0.65)
    c.rect(0, height - 110, width, 110, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont(font, 22)
    c.drawString(margin, height - 64, title)
    c.setFont(font, 11)
    c.drawString(margin, height - 88, "Dr Minna 家长实用工具 · 可打印 A4")

    # Body: numbered, width-wrapped bullets.
    y = height - 150
    c.setFillColorRGB(0.12, 0.12, 0.14)
    max_chars = 34  # conservative wrap for 12pt CJK across the A4 text column
    for i, bullet in enumerate(bullets, start=1):
        c.setFont(font, 12)
        c.setFillColorRGB(0.29, 0.44, 0.65)
        c.drawString(margin, y, f"{i}.")
        c.setFillColorRGB(0.12, 0.12, 0.14)
        line_x = margin + 22
        for chunk in _wrap_cjk(bullet, max_chars):
            c.drawString(line_x, y, chunk)
            y -= 20
        y -= 14
        if y < 120:
            c.showPage()
            y = height - 90

    # Footer.
    c.setFillColorRGB(0.45, 0.45, 0.5)
    c.setFont(font, 9)
    c.drawString(margin, 46, PDF_FOOTNOTE)
    c.showPage()
    c.save()


def _wrap_cjk(text: str, max_chars: int) -> list[str]:
    """Character-level wrap that never splits a sentence mid-punctuation badly."""
    lines: list[str] = []
    current = ""
    for ch in text:
        current += ch
        if len(current) >= max_chars and ch in "，。；：、）」！？ ":
            lines.append(current)
            current = ""
    if current:
        lines.append(current)
    return lines or [""]


# ---------------------------------------------------------------------------
# Lesson assembly helpers (cover -> voice -> mp4, each idempotently cached)
# ---------------------------------------------------------------------------

def _lesson_voiceover(storage_key: str, script: str) -> tuple[str, float]:
    """Ensure the narration MP3 exists; returns ``(backend, duration_seconds)``.

    MiniMax is only called when the cached file is missing — a rerun or a
    self-heal elsewhere never re-bills the same lesson (Spec 16 M-C1 #3).
    """
    backend = "warm_fallback"

    def _build(tmp: Path) -> None:
        nonlocal backend
        try:
            synthesize_voiceover(tmp, script)
            backend = "minimax_clone02"
        except Exception as exc:  # noqa: BLE001 - key-less or provider hiccup
            print(f"  [voice] minimax unavailable ({str(exc)[:80]}), using warm bed")
            build_warm_fallback_audio(tmp, _voiceover_seconds_hint(script))

    path = _ensure_file(storage_key, _build)
    return backend, _probe_audio_seconds(path)


def _lesson_video(
    video_key: str,
    *,
    cover_key: str,
    voice_key: str,
) -> None:
    _ensure_file(video_key, lambda tmp: build_lesson_mp4(tmp, cover_png=resolve_local_media_path(cover_key), voice_mp3=resolve_local_media_path(voice_key)))


def _build_cover(storage_key: str, *, title: str, category_label: str, points, lesson_no: int) -> None:
    _ensure_file(storage_key, lambda tmp: build_cover_png(tmp, title=title, category_label=category_label, points=points, lesson_no=lesson_no))


def _category_label(code: str) -> str:
    return catalog._CATEGORY_LABELS_ZH.get(code, "育儿微课")


# ---------------------------------------------------------------------------
# Catalog registration (idempotent by section + title)
# ---------------------------------------------------------------------------

def _existing_titles() -> set[tuple[str, str]]:
    return {(item.get("section") or "", item.get("title_zh") or "") for item in catalog.list_published_items()}


def _materialise_legacy_samples() -> int:
    """Give the fixed-key Wave-0 sample rows real files (home shelf never 404s).

    Spec 16 redline #3: the old 4-second colour bars are retired here too —
    every legacy demo video is rebuilt as a proper cover + narration lesson
    using the category fallback script.
    """
    built = 0
    lesson_no = 90
    for row in catalog.seed_items(catalog.DEFAULT_SCHOOL_ID):
        media_key = row.get("cos_key")
        if media_key and media_key.lower().endswith(".mp4"):
            category = row.get("category_code") or "toolbox"
            fallback = CATEGORY_FALLBACK.get(category, CATEGORY_FALLBACK["toolbox"])
            cover_key = f"catalog/covers/legacy_{row['id']}.png"
            voice_key = f"catalog/audio/lessons/legacy_{row['id']}.mp3"
            before = resolve_local_media_path(media_key)
            _build_cover(
                cover_key,
                title=row["title_zh"],
                category_label=_category_label(category),
                points=fallback[1],
                lesson_no=lesson_no,
            )
            _lesson_voiceover(voice_key, fallback[2])
            _lesson_video(media_key, cover_key=cover_key, voice_key=voice_key)
            lesson_no += 1
            if not before.is_file():
                built += 1
        elif media_key:  # legacy calm audio keeps its soft-tone bed
            before = resolve_local_media_path(media_key)
            _ensure_file(
                media_key,
                lambda p, i=row.get("sort_order", 0): build_audio(
                    p, tone_hz=174 + i * 14, tremolo_hz=0.3, seconds=AUDIO_SECONDS
                ),
            )
            if not before.is_file():
                built += 1
        printable_key = row.get("printable_cos_key")
        if printable_key:
            before = resolve_local_media_path(printable_key)
            _ensure_file(
                printable_key,
                lambda p, r=row: build_tool_pdf(
                    p,
                    title=f"{r['title_zh']}（可打印版）",
                    bullets=_LEGACY_TOOL_BULLETS,
                ),
            )
            if not before.is_file():
                built += 1
    return built


def seed_rich_media(school_id: str = catalog.DEFAULT_SCHOOL_ID) -> dict[str, int]:
    """Seed everything; returns counters of what was actually created."""
    stats = {"video": 0, "audio": 0, "toolbox": 0, "legacy_files": 0, "voice_tts": 0, "voice_fallback": 0}
    stats["legacy_files"] = _materialise_legacy_samples()
    known = _existing_titles()

    for index, (code, title_zh, title_en, summary_zh, points, script) in enumerate(MICRO_LESSONS):
        cover_key = f"catalog/covers/micro_lesson_{index:02d}.png"
        voice_key = f"catalog/audio/lessons/micro_lesson_{index:02d}.mp3"
        video_key = f"catalog/videos/micro_lesson_{index:02d}.mp4"
        # Media self-heals even when the row already exists; the MiniMax call
        # only fires when the cached narration file is genuinely missing.
        _build_cover(
            cover_key,
            title=title_zh,
            category_label=_category_label(code),
            points=points,
            lesson_no=index + 1,
        )
        backend, voice_seconds = _lesson_voiceover(voice_key, script)
        if backend == "minimax_clone02":
            stats["voice_tts"] += 1
        else:
            stats["voice_fallback"] += 1
        _lesson_video(video_key, cover_key=cover_key, voice_key=voice_key)

        if (catalog.SECTION_VIDEO, title_zh) in known:
            continue
        duration = int(max(1, round(voice_seconds)) or 20)
        catalog.create_video_item(
            category_code=code,
            title_zh=title_zh,
            title_en=title_en,
            duration_sec=duration,
            cos_key=video_key,
            school_id=school_id,
            cover_key=cover_key,
            summary_zh=summary_zh,
            review_status=catalog.REVIEW_APPROVED,  # 示范内容随门禁上线保持发布
        )
        stats["video"] += 1

    for index, (title_zh, title_en, tone, tremolo, seconds) in enumerate(AUDIO_LIBRARY):
        if (catalog.SECTION_AUDIO, title_zh) in known:
            continue
        key = f"catalog/audio/seed_w8b_{index:02d}.mp3"
        _ensure_file(key, lambda p, t=tone, tr=tremolo, s=seconds: build_audio(p, tone_hz=t, tremolo_hz=tr, seconds=s))
        catalog.create_audio_item(
            title_zh=title_zh,
            title_en=title_en,
            duration_sec=seconds,
            cos_key=key,
            school_id=school_id,
            review_status=catalog.REVIEW_APPROVED,  # 示范内容随门禁上线保持发布
        )
        stats["audio"] += 1

    for index, (title_zh, title_en, bullets) in enumerate(TOOLBOX_LIBRARY):
        if (catalog.SECTION_TOOLBOX, title_zh) in known:
            continue
        pdf_key = f"catalog/tools/seed_w8b_{index:02d}.pdf"
        demo_key = f"catalog/tools/demo/micro_lesson_{index:02d}.mp4"
        cover_key = f"catalog/covers/micro_lesson_tool_{index:02d}.png"
        voice_key = f"catalog/audio/lessons/micro_lesson_tool_{index:02d}.mp3"
        _ensure_file(pdf_key, lambda p, t=title_zh, b=bullets: build_tool_pdf(p, title=t, bullets=b))
        fallback = CATEGORY_FALLBACK["toolbox"]
        _build_cover(
            cover_key,
            title=title_zh,
            category_label="家长工具箱",
            points=fallback[1],
            lesson_no=71 + index,
        )
        backend, voice_seconds = _lesson_voiceover(voice_key, fallback[2])
        if backend == "minimax_clone02":
            stats["voice_tts"] += 1
        else:
            stats["voice_fallback"] += 1
        _lesson_video(demo_key, cover_key=cover_key, voice_key=voice_key)
        catalog.create_toolbox_item(
            title_zh=title_zh,
            title_en=title_en,
            duration_sec=int(max(1, round(voice_seconds)) or 20),
            cos_key=demo_key,
            printable_cos_key=pdf_key,
            school_id=school_id,
            cover_key=cover_key,
            summary_zh=fallback[0],
            review_status=catalog.REVIEW_APPROVED,  # 示范内容随门禁上线保持发布
        )
        stats["toolbox"] += 1
    return stats


# ---------------------------------------------------------------------------
# --verify: real HTTP pass over a throwaway uvicorn port, then cleanup
# ---------------------------------------------------------------------------

def _verify(school_id: str) -> None:
    """Seed into a scratch storage dir, then exercise the real endpoints.

    Isolation contract: forced to the memory backend (never a production
    database) and a scratch MINNA_STORAGE_LOCAL_DIR that is removed afterwards;
    a real uvicorn instance on a pre-bound loopback port exercises the same
    streaming path a browser uses. Nothing outside the scratch dir is touched.

    Spec 16 additions: every video item is fully downloaded and ffprobe-checked
    for a real audio stream and >= 10s duration (the Zero-Mock colour-bar kill
    switch), and every video row must expose a signed ``cover_url``.
    """
    import socket
    import threading
    import time
    import tempfile

    import httpx
    import uvicorn

    os.environ["MINNA_STORE_BACKEND"] = "memory"
    scratch = Path(tempfile.mkdtemp(prefix="minna_seed_verify_"))
    os.environ["MINNA_STORAGE_LOCAL_DIR"] = str(scratch)

    from fastapi.testclient import TestClient

    from minna.api.app import create_app

    # In-process pass (memory backend shares default_store with this process).
    with TestClient(create_app()) as client:
        seed_rich_media(school_id)
        session = provision_parents("http://testserver", client, school_id=school_id, count=1)[0]
        _assert_catalog_over_http(client, label="in-process", headers=session["headers"])

    # Real-port pass: same app on a pre-bound ephemeral loopback port.
    with socket.socket() as binder:
        binder.bind(("127.0.0.1", 0))
        port = binder.getsockname()[1]
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + 15
        while True:
            try:
                if httpx.get(f"{base}/api/v1/health", timeout=2, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.time() > deadline:
                raise RuntimeError("verify server did not come up on its port")
            time.sleep(0.1)
        with httpx.Client(base_url=base, timeout=60, trust_env=False) as http:
            # WP2 step 11 (G-11): explicitly provision a throwaway parent
            # (invite -> register -> password login) instead of logging in a
            # seeded default account with a repo-hardcoded password.
            session = provision_parents(base, http, school_id=school_id, count=1)[0]
            headers = session["headers"]
            home = http.get("/api/v1/catalog/home", headers=headers)
            home.raise_for_status()
            sections = home.json()
            streamed = 0
            checked_videos = 0
            for label, items in (
                ("video_library", sections["video_library"]),
                ("audio_calm", sections["audio_calm"]),
                ("toolbox", sections["toolbox"]),
            ):
                assert items, f"{label} empty"
                for item in items:
                    url = http.get(f"/api/v1/catalog/items/{item['id']}/play-url", headers=headers).json()
                    links = [url.get("play_url"), url.get("printable_url")]
                    for link in links:
                        if not link:
                            continue
                        resp = http.get(link, headers={"Range": "bytes=0-2047"})
                        assert resp.status_code in (200, 206), f"{item['title_zh']} -> {resp.status_code}"
                        streamed += 1
                    # Zero-Mock check: real audio stream, real duration, real cover.
                    if url.get("play_url") and item.get("cover_url"):
                        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as sink:
                            with http.stream("GET", url["play_url"]) as media:
                                for chunk in media.iter_bytes(65536):
                                    sink.write(chunk)
                            media_path = sink.name
                        seconds = _probe_audio_seconds(Path(media_path))
                        has_audio = _has_audio_stream(Path(media_path))
                        os.unlink(media_path)
                        assert has_audio, f"{item['title_zh']} has no audio stream"
                        assert seconds >= 10, f"{item['title_zh']} only {seconds:.1f}s"
                        checked_videos += 1
            print(f"[verify:port {port}] {streamed} signed media streams OK (200/206)")
            print(f"[verify:port {port}] {checked_videos} lesson MP4s pass ffprobe (audio + >=10s)")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    shutil.rmtree(scratch, ignore_errors=True)
    print(f"[verify] scratch storage cleaned: {scratch} removed={not scratch.exists()}")


def _has_audio_stream(path: Path) -> bool:
    completed = subprocess.run(  # noqa: S603 - argv list, no shell
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    return completed.returncode == 0 and bool(completed.stdout.strip())


def _assert_catalog_over_http(client, label: str, headers: dict) -> None:
    """Catalog assertions with the explicitly provisioned parent's Bearer token."""
    home = client.get("/api/v1/catalog/home", headers=headers)
    assert home.status_code == 200, home.text
    sections = home.json()
    assert len(sections["video_library"]) >= 16, sections["video_library"]
    assert len(sections["audio_calm"]) >= 4, sections["audio_calm"]
    assert len(sections["toolbox"]) >= 4, sections["toolbox"]
    for item in sections["toolbox"]:
        assert item["has_printable"], item
    # Spec 16 M-C1: seeded micro-lessons carry a signed cover and a blurb.
    with_cover = [i for i in sections["video_library"] if i.get("cover_url")]
    with_summary = [i for i in sections["video_library"] if i.get("summary_zh")]
    print(f"[verify:{label}] home shelf = {len(sections['video_library'])} videos / "
          f"{len(sections['audio_calm'])} audios / {len(sections['toolbox'])} tools / "
          f"{len(with_cover)} covers / {len(with_summary)} summaries")
    assert len(with_cover) >= 16, "micro-lesson covers missing from home shelf"
    assert len(with_summary) >= 16, "micro-lesson summaries missing from home shelf"


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed rich media catalog (Spec 16 M-C1)")
    parser.add_argument("--school-id", default=catalog.DEFAULT_SCHOOL_ID)
    parser.add_argument("--verify", action="store_true", help="seed + full HTTP streaming verification")
    args = parser.parse_args()

    if args.verify:
        _verify(args.school_id)
        return 0

    stats = seed_rich_media(args.school_id)
    items = catalog.list_published_items(args.school_id)
    print(
        "seed_rich_media: "
        + " ".join(f"{k}={v}" for k, v in stats.items())
        + f" | catalog total={len(items)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

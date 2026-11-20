# Review 2 · problem screens and pending items

**Time to review: about 20 minutes.** You can do it together with the return-visit review, in one reply.

Open prototype v1.13 and choose **sample · Review problems during a chat** at the top. Everything confirmed in v0.83 is unchanged.

## Part A · Problems during a chat (new drafts)

All wording is a draft written by the assistant, not your words. No audio has been recorded yet; it will be recorded after you approve the wording.

| Screen | What the draft does | Question for you |
|---|---|---|
| A · 网络中断 | Timer pauses, conversation is kept. Buttons: **重新连接**, **返回首页**. When the connection returns: 「连上了。我们接着聊吧，你刚才说到哪儿了？」 Timer resumes when the parent speaks again, the same rule as the toolbox pause you set as P1. | Does the wording sound like you? Should the avatar say the reconnect line aloud? |
| B · 排队等候 | Shows the estimated wait and place in line. Waiting time is not counted. Buttons: **先看看育儿视频**, **返回首页**. | Does the real service need a queue at all, or should every parent get a reply straight away? This is a question for the technical team too. |
| C · 紧急求助 | When a parent says something that suggests danger to themselves or the child, the coaching stops. The avatar says it is an AI and cannot help in an emergency, and shows emergency numbers (999 in Hong Kong and Macau; 110 police and 120 ambulance in mainland China) plus emotional support hotlines. Timer pauses. There is no option to keep chatting. | See the questions below. |

**Emergency screen questions.** These matter most, because a wrong choice here could put a family at risk.

**5 Nov:** Dr Minna will set the guardrail herself, for two situations: when a parent should see a real mental health professional, and when it is an emergency. Questions 1 and 4 wait for her guardrail.

1. Which situations should trigger it? For example: a parent wanting to hurt themselves, a fear of hurting the child, a child in danger, a disclosure of abuse.
2. Is the opening wording right? 「谢谢你告诉我。你现在的安全，还有孩子的安全，是最重要的。我是 AI，没办法在紧急情况下帮到你。请现在就联系能马上帮你的人。」
3. Which hotlines should appear? **Decided:** keep all numbers, because parents may travel between mainland China and Macau. The draft lists:
   - 香港 · 撒玛利亚防止自杀会 +852 2389 2222
   - 香港 · 生命热线 +852 2382 0000
   - 澳门 · 明爱生命热线 +853 2852 5222
   - 内地 · 全国心理援助热线 12356 (added for the mainland China pilot; set up by the National Health Commission, hours may differ by city)

   New note under the list, wording for your review: 「在哪里就拨哪里的紧急号码，不用加区号。在内地拨香港或澳门热线，号码前要加 +852 或 +853，点按上面的号码会自动加上。12356 只能在内地拨打。」

   I checked these numbers online on 5 November 2026. Would you add your clinic or other services?
4. After the hotlines are shown, should parents be able to return to the chat, or only to the homepage?
5. Is there anything that Hong Kong or Macau reporting rules would require on this screen? You or a legal adviser would need to confirm this. I can't decide it.

**6 Nov · v0.99 · guardrail set by Dr Minna.**
- Two levels. **Level 1 · 建议找专业人士** (new screen C): diagnosis questions, severe bullying, ongoing family conflict, a parent reporting harm to the child, a child harming himself. The avatar suggests professional help, and the parent can keep chatting or go home.
- **Level 2 · 紧急求助** (now screen D): the child or parent is out of control, the parent cannot control the child, and the child's life may be in danger. The sample line is now 「他完全失控了，我拉不住他，他一直往窗口那边冲。」 New line on screen: 「这段对话已经标记，Dr Minna 和当值的工作人员会马上收到通知。之后工作人员会联系你，跟进你和孩子的情况。」
- The avatar answers only from Dr Minna's content or library.
- Staff on call; back office D · 安全提醒 drawn (item 28).

**Still open for the guardrail (questions 28–33):**
28. Back office D · 安全提醒: approve the screen, and give a priority.
29. Level 1 wording: 「谢谢你愿意跟我说这些。这件事需要专业人士当面了解你和孩子的情况，才能给你合适的帮助。我是 AI，不能做诊断，也不能代替专业的评估和辅导。建议你联系孩子的医生、学校社工，或者心理专业人员。」 + 「如果你愿意，我们也可以继续聊聊，今天在家里可以先怎么做。」 Which services should be listed (your clinic?)
30. Grey cases: a parent saying 「我怕自己会伤害孩子」, or a child self-harming right now. Level 1 or level 2? A parent wanting to hurt themselves is not in either list yet.
31. How staff contact the parent after an emergency. They only have an email or WeChat ID and a 称呼. Do you need a phone number at sign-in?
32. Should level 1 conversations also be flagged to you, or only emergencies?
33. Priorities for the two levels, the "own content only" rule, staff on call, and the alert to you.

**Data change (v0.99).** The disclaimer now says conversations are kept, personal details are removed before they are used to improve the AI, and flagged emergency conversations are kept for follow-up. The statement version changed, so signed-in parents agree again. This replaces the earlier P0 rule 「不保存完整的聊天记录」. Questions for your lawyers: how long are conversations kept, can parents ask to delete them, and how does Hong Kong's Mandatory Reporting of Child Abuse Ordinance (Cap. 650, in force since 20 January 2026 for 25 categories of specified professionals) apply when a parent reports harm to a child? I can't advise on this.

**6 Nov · v1.00 · answers to 28–33.** Rule 「不保存完整的聊天记录」 removed. 28 安全提醒 P0. 29 Level 1 services: Macau → your clinic, mainland school → local public hospital. 30 Grey cases are emergencies. 31 Staff contact parents by WeChat; no phone number. 32 Only emergencies are flagged. 33 Avatar uses only your content; the alert goes to you or the staff member on call, who follows up.

**Still open:** your clinic's contact details for Macau; what Hong Kong parents should see on level 1; how staff reach parents who signed in by email; priorities for the two guardrail levels, the own-content rule and the on-call follow-up; level 1 wording approval.

**6 Nov · v1.01.** WeChat parents now also leave an email; staff follow up by email. A Weixin platform account is to be confirmed. Level 1 services: Hong Kong → Sprout in Motion, Child Development Centre and other clinics, or government services; Macau → your Hong Kong clinic +852 2563 4800 or WhatsApp +852 6022 9088; mainland → local public hospital. Two guardrail levels, own-content rule and on-call follow-up: P0.

**Still open:** level 1 wording; the email-request line on WeChat sign-in (draft); Part A connection and queue wording; items 25–27.

**6 Nov · v1.02–v1.03.** Level 1 wording, WeChat email line and back office A–D approved. Hong Kong services confirmed; Macau 儿童综合评估中心 added. Dropped connection uses the warmer version. New toolbox tool 孩子发展检查清单 (0–6 years; milestones in language, social, self-care and motor; ADHD and ASD), for the pilot, education and safeguarding only. Results never name a condition and point to the services list.

**Still open (34–40):**
34. Back office "all approved": does that also mean P0 for A to C?
35. Checklist: who writes or licenses the real items for each age band?
36. Checklist: ADHD is usually assessed from about age 4. What do parents of younger children see?
37. Checklist: are answers saved? Can the avatar talk about the result? Do schools see checklist use in the combined figures?
38. Checklist result wording (draft) and the extra Macau line: approve?
39. Priority of the checklist.
40. Lawyers: does a symptom checklist count as a health service in Hong Kong, Macau or mainland China?

**6 Nov · v1.04.** Back office A–C P0. Checklist P0, not saved. Milestones from CDC (official Simplified Chinese), 8 items per age band. Separate ADHD (4–6; message for under 4) and ASD tabs. Result wording drawn from Dr Minna's sentence. See "Checklist sources — research 2026-11-06.md".

**Still open (41–44):**
41. Hong Kong line in the checklist result.
42. Review the checklist items (shortened CDC wording; ADHD and ASD paraphrased by the assistant).
43. Approve the under-4 ADHD message.
44. Lawyers: CDC reuse outside the US; whether a symptom checklist counts as a health service.

**6 Nov · v1.05–v1.11.** Checklist wording approved; ADHD 18 items with 6-or-more rule; ASD any one 是; 不确定 not counted. Developer will register with WeChat. Queue is real, P0. WeChat privacy line P0. Module 10 walkthrough done; homepage spacing fixed. Final prototype v1.11 and the technical team note saved.

**Still a draft:** the WeChat privacy line wording; the emergency opening line; the disclaimer (lawyers). Lawyers: retention period, Cap. 650, CDC reuse, symptom checklist as a health service.

**6 Nov · v1.12–v1.13.** 认识 Dr Minna screen on the sign-in page, open without sign-in, P0, with portrait and contact numbers. Disclaimer now says 「Dr Minna 会不时查看聊天记录。」; parents agree again. Final prototype is v1.13.

## Part B · Items still marked pending

**5 Nov:** Dr Minna set items 1–2 and 4–20 to P0. Item 3: do not copy the reference colours; make the theme “more welcoming than cold”. Three themes were drawn in v0.94. After “Please refer to the left example”, v0.95 adds theme D, sampled from the left example, and makes it the default. Wording for items 14, 17, 18 and 20 approved. Theme: Dr Minna prefers B warm green (default from v0.97). Theme priority: P0.

These come from the decision log in v0.83. Most only need a priority. Reply with the item number and P0, P1 or P2, or "approve" for the wording.

| # | Item | What is missing |
|---|---|---|
| 1 | Homepage layout: avatar still image first, with **和 Dr Minna 聊聊** below it | Priority |
| 2 | **育儿视频库** reachable from the first screen | Priority |
| 3 | Follow the reference layout and colours | Priority |
| 4 | Eight video categories in the reference order | Priority |
| 5 | Audio block placed after the video library | Priority |
| 6 | Toolbox placed after the audio block | Priority |
| 7 | Parents choose videos by title | Priority |
| 8 | Video ending: another video in the same category, or **和 Dr Minna 聊聊** | Priority |
| 9 | Closing avatar line after a video: 「看完这段视频，你有什么想聊的吗？…」 | Priority |
| 10 | Recording length shown beside each title | Priority |
| 11 | First recording title 「当你觉得自己快撑不下去时」 | Priority |
| 12 | Avatar speaks throughout the welcome (parents never look at a still image) | Priority |
| 13 | Welcome script wording (already approved) as copy | Priority |
| 14 | Minutes left and the timer explanation shown above **和 Dr Minna 聊聊** | Priority, and approve the wording: 「本月面对面聊天还剩 20 分钟。每月有 20 分钟可以和 Dr Minna 的 AI 分身面对面聊。你开始说话时才计时。用完后，还可以和 AI 分身接着用语音聊。」 |
| 15 | Timer starts when the parent starts talking | Priority |
| 16 | 20 minutes a month, then voice chat (rule already confirmed) | Priority, and approve the Chinese wording in item 14 |
| 17 | Morning example: 「眼看就要出门了，他还在床上，这时候要耐着性子等，真的不容易。你开始催他的时候，他通常会有什么反应？」 | Approve the wording (priority is already P1) |
| 18 | School-morning suggestion: earlier bedtime, and similar sleep and wake times on weekends and weekdays | Approve the added wording, and give a priority |
| 19 | Return-visit sign-in: email link (方式 A) or WeChat (方式 B), both drawn in v0.88. School login removed. | **P0 (5 Nov). Offer both**, so parents without WeChat can use email. Dr Minna is checking WeChat set-up with the developer. Approve the privacy line 「用微信登录，只是让微信帮你确认是你本人。你和 Dr Minna 的 AI 分身聊的内容不会经过微信，学校也看不到。」, give a priority. Plans shown, edit/delete and the edited-plan greeting are now P1. |
| 20 | Return-visit follow-up after an edited plan: 「好呀。上次你想试试的那件事，后来怎么样了？」 | Approve the wording, and give a priority |

## Part C · Sign-in and disclaimer (new in v0.89)

| # | Item | What is missing |
|---|---|---|
| 21 | Every parent signs in before using any feature (your instruction) | Priority |
| 22 | Disclaimer and privacy statement, shown once after first sign-in: AI is not Dr Minna and not therapy, emergency numbers, encrypted storage, only saved plans kept, school sees only combined statistics, no child's real name, parents may use a nickname | Approve or change the Mandarin draft, and give a priority. Legal review still needed. |
| 23 | Parent chooses a 称呼 on the disclaimer screen, and 我的计划 greets them by it | Approve, and give a priority |
| 24 | If the statement changes later, should parents agree again? | Yes or no |

**Items 21–24 approved on 5 November 2026.** The disclaimer text is a placeholder until your lawyers draft the final version. Priorities: 21 P0, 22 P0, 23 P0, 24 P0. Done.

## Part D · Assistant back office (new in v0.92)

Open **sample · Review the assistant back office** at the top of the homepage, or **sample · Staff back office** on the sign-in screen. Staff would use a separate staff login, not the parent sign-in. All wording is my draft.

| # | Screen | What the draft does | Question for you |
|---|---|---|---|
| 25 | A · 内容审核与发布 | Staff upload videos, recordings and tools. **发布** stays locked until 「Dr Minna 已看过并确认内容」 is ticked. Staff can also **退回修改** or **下架** content already live. | Who uploads, and does every item need your own approval before parents see it? Priority? |
| 26 | B · 分钟管理（试点不收费） | **5 Nov: parents do not pay in the pilot.** Payment check removed. Every signed-in parent gets 20 minutes a month automatically. Draft: staff can **补加分钟** with a reason, for example after a dropped connection. | Should staff be able to add extra minutes? Priority? |
| 26 (old) | B · 付款核实与分钟入账 | Staff see only the account number and the parent's 称呼. They check the payment reference, tap **核实无误**, then confirm **确定加入**. Each credit records who did it and when. **有问题，联系家长** holds the minutes. | Does the pilot charge parents at all, or does the school or you give the minutes? Which payment methods (for example FPS, WeChat Pay)? Prices stay out of this prototype. Priority? |
| 27 | C · 学校汇总报告 | Per school and month: parents signed in, parents active, total chat minutes, most-viewed video categories, plans saved. No individual parent, child or conversation. Figures are hidden when fewer than 5 parents were active (try 学校 B). Export as PDF. | Are these the right figures for the school to judge usefulness? Is 5 the right minimum? Should parents' ratings or feedback be added? Priority? |

## Reply format

One message is enough, for example:

> Review 1: Keep the draft except …
> Review 2 A: Keep except … Emergency: triggers …, hotlines …, after hotlines go to …
> Review 2 B: 1 P0, 2 P1, 3 P2 … 14 approve, P1 …

After your reply I will save v1.05.

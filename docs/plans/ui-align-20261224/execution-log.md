# SDD ledger — plan: docs/plans/ui-align-20261224/plan.md

Branch: feat/ui-align-20261224 (from main 8f35df8) · base for Task A1 recorded at dispatch.
Env facts: vite 5299 (MINNA_CORE_PROXY_TARGET=18118) + replica vite 5173 + e2e stack api 18118/brain 18100 all running at setup. Playwright chromium installed. Ref site: /Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/User_requirements/07_WEBSITE (READ-ONLY — implementers never modify it).

## Pre-flight scan (run 2026-12-24)

| Pair | Shares | Finding | Ruling |
|---|---|---|---|
| A1→all | tokens.css, fonts, assets/ref/ | A1 renames nothing (var names kept) — later tasks consume tokens by existing names + 3 new | OK, A1 must land first |
| A2↔B-tasks | ParentHeader/SiteFooter/Drawer, ParentBottomNav deletion | B tasks assume new shell exists | Order enforced: A2 before any B |
| A3↔B1–B12 | e2e/11-mobile-overflow fixme list | A3 creates gate with fixme per route; each B task removes its own | OK by plan text |
| B1↔C3/C4 | home teaser links → /parent/checklist, /parent/manual-schedule | B1 uses 占位 routes before C3/C4 exist | Ruling: B1 adds placeholder routes (empty shell pages) so links don't 404; C3/C4 replace shells |
| B2↔C1/C2 | login → /disclaimer, /parent/about | C pages don't exist when B2 lands | Same ruling: B2 adds /disclaimer+/parent/about placeholder shells; C1/C2 replace |
| B3↔backend | consent/accept nickname field | backend (minna-core) may reject unknown field | Plan B3 already covers: on 422 retry {} (frontend-only); backend field addition deferred, ledger KI |
| B7↔C4 | toolbox hub links → manual routes | manual pages land in C4 | Same placeholder ruling |
| B8↔B3 | nickname read on myplan | nickname set in B3 consent | B8 renders fallback 你好。 when absent — plan states it |
| B13↔B12 | i18n keys / dead link / 404 | B13 fixes stragglers after pages restyled | Order fine |
| C1↔guards | /disclaimer in protected set + login flow redirect | B2 may already mention flow | Ruling: actual flow redirect (login→disclaimer→consent) implemented in C1, not B2; B2 only restyles |
| C4↔plan text | texts JSON desktop vs mobile drift | plan says desktop wins, list diffs in PR | OK |

Self-consistency per task: checked while writing the plan (each task's Files/Test/Steps align). One noted: A3 spec says "13 条家长路由" while OUR_PARENT capture list has 15 + login; gate covers the 15 parent routes + login. Ruling: gate = all routes in A3's table (login + 15 parent), plan text "13" is a typo.

## Task log

Ruling (user, 2026-12-24): 全程硬性要求前后对照证据 — per-task evidence/task-<ID>/{before-*.png,after-*.png,notes.md}（双端 1440+390）+ 终局 evidence/leader-report.html 单文件汇总。已写入 plan Global Constraint 11 + DoD 6；审查者按三样齐全把关。baseline 82 张已归档 evidence/before-baseline/。A1 已在要求下达前派出，其 evidence/notes.md 由 controller 在审查时补写（A1 的视觉全量对照由 A3 首跑覆盖）。

Task A1 report: DONE_WITH_CONCERNS (commit c2c84c7, 97/97 unit, ci.sh all green incl. ratchet gate).
Ruling 1: hex gate = ratchet（基线 1205，只许降不许升）— 30 个文件既有 1205 处字面量，字面闸第一天就红；随 B 任务迁移逐步降基线。Cost if wrong: 某任务不降反升时闸不报错→靠审查抓。
Ruling 2: 无 @ 别名，后续任务用相对路径引 pins.json（真实形状 {name:{src,size:[w,h]}}）— 不加别名（YAGNI）。计划 A1 接口描述已修正。
Task A1: complete (commit c2c84c7, review clean/Approved, 0C/0I/4M) — docs commits 772e375/f09acf5 are controller evidence work, not A1 product.
Parked minors: M1 ratchet misses .css/.json under pages/components (latent) → fold into B13; M2 --shadow-card retint provenance (m08 sample, unverified) → B11 screenshot compare must confirm; M3 e2e not run (A1 renders no page) → B1 e2e is first real pass; M4 HEX_BASELINE inline magic number → make variable in B13.
Ruling R3 (A2 scope): 参考稿 header 无账号功能区，但我们的功能必须保留——桌面 header 右侧保留账号胶囊（含语言切换，有意差异记 evidence notes）；移动端 header=字标+叶+汉堡三件套 100% 贴参考，账号/语言条目全部并入抽屉底部。R4: 分钟 chip 从 header 移除，分钟只在首页卡/通话页胶囊/我的计划渲染（各页已有）。
Task A2: complete (commit 50db9b9, review Approved 0C/0I/7M). Unit 112/112 + e2e new spec 4/4; 3 pre-existing e2e failures proven at BASE (wave7 fixture mp4 ×2, wave10 chatExpanded) + wave11 env (psql role) — not A2 findings; recorded for final review honesty.
Parked minors: AM1 drawer focus trap → C-series polish; AM2 drawer open on browser back/forward → noted; AM3 footer phone split('\n') fragility → noted (zh pinned); AM4 footer nav aria-label semantics → noted; AM5 dead i18n key parent.home.navAllVideos → B13 cleanup; AM6 double Esc handler → noted; AM7 /disclaimer placeholder header unauth fetch → C1 replaces page.
Deviation accepted: unit tests assert nav via navItems.ts source (no @vue/test-utils in repo), mount behavior covered by e2e.
Task A3: implemented (commit af0d71d, DONE). Unit 112/112, ci.sh green, overflow gate 16/16 REAL assertions 0 fixme — the predicted "8 overflow pages" actually fit 390 (root cause is a 375px fixed column at ALL widths = desktop narrowness, not mobile overflow). Gate stays as regression protection; plan Review Focus #1 premise corrected by evidence. A3 review deferred until A2 fix round 1 lands + task-A3 evidence re-captured (script now exists). Concern (3) scripts path deviation accepted. Concern (2) cv-engine :18080 down → /api/v1/* error states on some evidence shots = current truth, B12 handles.
Task A2: fix round 1/5 dispatched — finding: 1440 desktop header, 6th nav item 我的计划 collides with locale pills (caught in A3 evidence). Fix: layout fit 1440+1280 + e2e bounding-box assertions + refresh task-A3 evidence after.
Task A2: fix round 1/5 (1 addressed, 0 open; commits 50db9b9..44824fc) — re-review: ADDRESSED, fix accepted. Breakpoint 899→1279 ruled acceptable (900–1279 band previously unspecified; nav+capsule+langs can't fit <~1280). Deferred minor AM8: pages with own max-width:899px queries pair hamburger header w/ desktop body at 900–1279 → sweep in B1/B4/B12 dispatches. Task-A3 evidence refreshed post-fix (32 shots, controller-run ui_capture).
Task A3: complete (commit af0d71d, review Approved 0C/0I/5M).
Parked minors: A3M1 capture init-script stacking per-route → polish; A3M2 provisioning failure raw stack → polish; A3M3 workers>1 splits summary table → caveat; A3M4 dead null branch spec:113 → B13 sweep; A3M5 --help slices own source → polish.
=== Wave A complete (A1 c2c84c7 / A2 50db9b9+44824fc / A3 af0d71d) ===
Ruling R5 (user-directed speedup, 2026-12-24): C2/C3/C4 run in ISOLATED WORKTREES (.worktrees/ui-c2|ui-c3|ui-c4-manuals, branches feat/ui-c2-about|feat/ui-c3-checklist|feat/ui-c4-manuals, based on 44824fc) in parallel with main-tree B series. Worktree agents: unit+type-check+build only, NO playwright (port 5199 collision + shared e2e DB); router/i18n APPEND-ONLY to minimize merge conflicts; after-shots deferred to controller post-merge. Controller merges sequentially into feat/ui-align-20261224, then runs capture + new specs + evidence completion. Pipeline rule active: task-N review ∥ task-N+1 implementer. Batches: (B6+B8), (B9+B10).
Task C4 (worktree feat/ui-c4-manuals): implemented (9032b08, DONE). 119 unit/16-files, tsc+build green, hex 1201≤1205, 65/65 verbatim strings, d↔m drift zero.
Ruling R6: plan C4 text said 桌面两栏+侧栏导航 — reference truth is single-column 900px document; implementer followed reference (spec authority). Plan text defect, ruling for reference.
Ruling R7: manual 正文 zh-only（参考稿自带「草稿·待 Dr Minna 审核」，约束 1 禁自造译文）；界面壳三语齐全。审核定稿后补繁/EN——挂为显式待办进终审+leader report 说明。
C4 e2e spec written-not-run: controller runs post-merge. Merge deferred until B1 commits (shared-file overlap router/messages/tokens with B1's uncommitted work).
Task C4: complete — merged de07211 (dedupe: B1 placeholder manual-schedule removed, C4 real routes kept; i18nKeys 1097 verified), review Approved (0C/0I/3M), post-merge e2e 16-manual 1/1 PASS, after-shots 10 committed. Parked: C4M2 back-row alignment check in after-shots (visual); C4M3 unknown-id unauth fallback (accepted); gate rows for 5 manual routes → B13; B7 MUST wire toolbox hub links to /parent/manual-<id> (now exists).
Task C3: complete — merged f1a835f (dedupe checklist placeholder; i18nKeys 1119 verified), review pending → dispatched; post-merge e2e 15-checklist 4/4 PASS, after-shots 2. (Review dispatch follows with B1 review wave.)
Task C2: implemented (worktree 4680a6c) → merged 4dfbf0f (i18nKeys 1136 verified, unit 140/140, e2e 14-about 5/5, after-shots committed). Review dispatched.
Task C3: implemented (worktree 2152f63) → merged f1a835f (dedupe checklist placeholder; i18nKeys 1119→1136 after C2), e2e 15-checklist 4/4, after-shots committed. Review dispatched.
Task B1: implemented (ee2a740; hex ratchet 1205→1200; 04-home rewritten TDD; 24/24 e2e). Deviations accepted: ?category= param correction; B1 created checklist+manual-schedule placeholders (brief premise wrong — later superseded by C3/C4 merges cleanly). Review dispatched.
B2 dispatched (BASE a1d6570): D2 摆位 + real /parent/about target now exists; C1 still owns flow wiring.
Merge hot-spot note for every future key-adding task: i18nKeys pinned counts conflict textually — additive resolution pattern (base + Σ) proven 3× (1097/1119→1136).
Task C2: complete (merged 4dfbf0f; review Approved 0C/0I/3M).
Parked minors: C2M1 dual-portrait download (display:none img both load; convention-consistent; <picture media> would save ~116KB mobile) → polish pool for final review; C2M2 approved-string literals duplicated in unit test (only in-repo option) → note; C2M3 micro-shade→token mapping sanctioned → record only.
Task B1: complete (ee2a740, review Approved 0C/0I/5M).
Parked minors: B1M1 before-shots re-captured (not literal copies; disclosed, state identical) → note; B1M2 dead keys parent.home.quickAsk* → B13 removal; B1M3 rgba() duplication of blob/shadow colors → polish pool; B1M4 CTA click-through untested in e2e (talk/听一听) → polish pool; B1M5 sub-1% sample→token absorptions (secondary #75736f→#6b6f68 etc.) → pixel-polish pass.
Task C3: review verdict Needs fixes (1 Important: mobile active-tab cream-on-cream overflow) + 3 Minor (token count claim 15≠14; desktop content 1286px vs ref 1365px; age row looks interactive). Fix round 1/5 dispatched to original implementer (worktree branch; controller merges + runs spec after).
Parked minors (pending fix round): C3M2/M3/M4 above — M3 re-check against d15 in after-shot comparison.
Task C3: fix round 1/5 (1 addressed pending re-review verdict; commit 0b90856 → merged mainline, e2e 15-checklist 4/4 incl. new per-tab overflow assertions, after-shots recaptured). Scoped re-review dispatched.
Task C3: complete (2152f63 + fix round 1 0b90856 merged; re-review ADDRESSED/fix accepted; e2e 4/4; evidence complete incl. recaptured mobile shot).
Parked minors (final review pool): C3M2 token-count claim 15≠14 (cosmetic report slip); C3M3 desktop content 1286px vs ref 1365px (check in leader-report visual pass); C3M4 age row reads interactive (cursor default suggestion).
Task B2: implemented (e7a8305; hex 1200≤1205; i18nKeys 1141 = 1136+6-1; RED7→GREEN 147/147; wave8b 6/6; overflow 17/17). Review dispatched.
Ruling R8 (B3 scope): B3 includes the BACKEND nickname field per plan D4 — minna-core consent accept accepts optional nickname (validated ≤12 chars), /consent/latest returns it; FE sends it and falls back to {} on 422. Implementer runs backend domain tests via the repo's run_domain_tests.sh (NEVER bare pytest / verify_stage.sh — minna_dev wipe risk), restarts ONLY the api :18118 process afterwards (same cmdline; brain/18100 untouched), then runs the e2e specs. Coordinate: no other agent runs e2e during B3's backend restart window.
Lane 5 opened: C5 admin reskin in .worktrees/ui-c5 (branch feat/ui-c5-admin, BASE e7a8305) — unit+tsc+build only, e2e deferred to controller post-merge. AdminLayout.vue disjoint from all in-flight files.
Task B2: review Approved-with-findings — 2 Important (26px method buttons vs 22px; missing lead \n+pre-line) + 4 Minor. Fix round 1/5 dispatched to original implementer (includes Minors 1+3 one-liners). Minors 2 (toast layout shift) + 4 (micro-shade tokens) parked.
Task B3: NEEDS_CONTEXT → Ruling R9 (controller): Option A approved — users.nickname VARCHAR(40) NULL + alembic 0015, applied to minna_test + minna_e2e ONLY (never minna_dev/prod from this task); prod deploy MUST run the migration (goes in deploy note + leader report); FE {}-retry kept as safety net (Pydantic 2.14 extra=ignore finding accepted). B3 resumed with guardrails.
Task C5: implemented (worktree 88ee2ce; hex 1199; review dispatched). Merge deferred — B3 holds uncommitted messages.ts (i18nKeys bump in progress); merge immediately after B3 lands.
Task B2: fix round 1/5 complete (83d2dfc) — 2 Important + 2 Minor addressed; new 1280-1439 lead tier (24px, orphan-天。-fix, disclosed). 2 ci.sh reds proven foreign (B3 uncommitted minna-core WIP) via throwaway worktree at HEAD. Scoped re-review next.
Task C5: review Approved-with-findings — 1 Important (minnaConfirmed/comment leak across openPreview) → fix round 1/5 dispatched. Minors parked: C5M1 rgba duplicates nav-text token triple (color-mix suggestion, pre-existing pattern); C5M2 sage token comment oversells (trim or cover d19 SAGE buttons later); C5M3 draft-token provenance citation loose; C5M4 amber badge covers 3 statuses (reference defines 2 pills) → revisit if d19 adds states.
Task B2: complete (e7a8305 + fix round 1 83d2dfc; re-review 4/4 ADDRESSED, fix accepted, 24px tier addition sanctioned). Minor 2 (toast layout shift) + 4 (micro-shade) parked to polish pool.
Task C5: fix round 1 accepted (3e90128; re-review ADDRESSED). Merge still deferred — B3 holds uncommitted i18nKeys.test.ts/messages.ts. Merge immediately after B3 lands. Note for final review: first component-test assertion for KnowledgeReviewPage should be "openPreview clears minnaConfirmed/comment".
Task B3: implemented (ddeefa7, R9 executed: migration 0015 test-DBs-only + psql verified, api 18118 restarted, BE 35/35, FE 152/152, i18nKeys 1150, e2e 02+03 6/6 incl. nickname roundtrip + accepted-card pin).
New deferred minor B3N1: pre-existing `chaos_and_i18n m5 en-US` — /parent home 382px overflow at en-US — verified unrelated via stash → route to B13/final review.
C5 merged (this commit). Deploy note: prod/minna_dev needs `alembic upgrade head` (0015) before this branch runs — carried to leader report + deploy docs.
Task B3: review Approved-with-findings — 1 Important (H1 locale regression post-policy-load) → fix round 1/5 dispatched. Minors parked: B3M2 dead keys parent.consent.versionLabel/withdrawNote → B13; B3M3 router docstring overpromise (pre-fill never happens) → polish pool; B3M4 hard sleep 3s in pin test → polish pool; B3M5 NICKNAME_TOO_LONG generic message (unreachable via UI) → note; B3M6 get_optional_actor duplication (documented, small) → note. C5 after-shot committed; C5 CLOSED (merged 8eedd15 + fix 3e90128).
Task B3: fix round 1/5 complete (6eb7673 — H1 always t(), drift-guard unit test, e2e EN pin; 154/154 + 7/7 + ci.sh green). Scoped re-review dispatched (range contaminated by parallel B4 commits — reviewer scoped to 6eb7673 only).
Task B3: complete (ddeefa7 + fix round 1 6eb7673 accepted; re-review ADDRESSED with drift-guard verified non-vacuous). Cosmetic notes to final-review pool: drift-guard hard-codes backend file path (fails loudly if moved); e2e pins en-US only (zh-TW covered by unit pin).
=== Milestone: nickname 全链路（FE 输入→BE 落库→latest 返回→B8 将消费）落地；deploy 前置=alembic upgrade head（0015）===
Task B4: implemented (ce93ba9; hex 1197, page 2→0; wave10/wave16 avatar specs were already red at base (Wave-13 drift) — rewritten to immersive reality, now green).
Ruling R10: captions default-ON (显示字幕/隐藏字幕 toggle) supersedes WP5 default-OFF — reference stage shows the bubble visible in approved comps; reversible, note in evidence + leader report.
Task B4: complete (ce93ba9, review Approved 0C/0I/4M).
Parked minors: B4M1 undisclosed dead key parent.avatarCall.minutesLeft → B13 sweep; B4M2 captions preference not persisted (sessionStorage idea) → polish pool; B4M3 token absorptions #4c5a4f/#fbf8f0 disclosed → record; B4M4 in-flow caption bubble vs reference overlay — THE known 1:1 divergence spot (multi-line rationale) → leader report visual-fidelity note.
Process note: B4 was dispatched with inline task text (no task-brief file) — reviewer worked from plan §B4; future dispatches must always generate briefs first.
Task B5: implemented (1df3ff0; hex ratchet 1205→1166 — page was a hardcoded-file; i18nKeys 1157; new spec 12-call-summary-plan 4/4).
New finding B5N2: 04-home.spec.ts:85 fails at BASE (stale C4-era 建设中 assertion on mainline) — verified pre-existing via stash → B13 must fix (it's a mainline test bug, not baseline noise).
Task B5: review Approved-with-findings — 1 Important (opt-in body unasserted though spec comment claims it) + minors. Fix round 1/5 dispatched (Important + fallback-no-fabrication + hex bookkeeping correction).
Parked: B5M4 branch-level sign-off needed on nav-less call-flow pages (chat/voice/avatar-call/call-summary exempt from header AND footer) → final review agenda.
Note: B4 review could not find task-B4-brief.md — confirmed controller dispatch deviation (inline text); briefs mandatory going forward.
=== Full-parallel wave opened (user-directed) ===
Lanes now live: B6+B8 (main tree) · B5-fix re-review · B7 (.worktrees/ui-b7) · B9+B10 (ui-b910) · B11 (ui-b11) · B12 (ui-b12) · C1 (ui-c1) — all worktrees BASE ee37130, unit+tsc+build only, after-shots deferred to controller, APPEND-ONLY i18n discipline. Merge order: completion order, sequential, additive i18nKeys arithmetic. B13 stays LAST (cleanup depends on all pages landed). Mainline pin when lanes opened: 1157.
Task B5: complete (1df3ff0 + fix ee37130 accepted; re-review 3/3 ADDRESSED). Parked: B5M4 nav-less call-flow sign-off → final review agenda.
Task B9+B10: implemented (worktree 22170e5 + b16539d; hex→1109; batch review dispatched with per-task verdicts).
CONTROLLER MERGE-DEFECT (caught by B7 review): '/parent/manual-schedule' missing from PARENT_CATALOG_ROUTES — my C4-merge dedupe removed BOTH the B1 placeholder line AND C4's real line (identical text). Unauthenticated /parent/manual-schedule skips login redirect. Fix routed to B13 (router owner, main tree busy with B6+B8): restore allowlist line + pin e2e (unauth → /login redirect). B7 minors → B13 pool: B7M1 hardcoded zh alt text (decorative img → alt="" or i18n); B7M2 wave11 new-test comment says 1440 but runs default 1280 (comment fix).
Task B7: complete pending merge — review Approved (0C/0I; the Important was the controller defect above, not B7's). Merge after B6+B8 frees main tree.
Task C1: implemented (worktree ui-c1 efbe4d7 on feat/ui-c1, BASE ee37130; hex unchanged 1166; i18nKeys 1157→1160, append-only; unit 161/161 + tsc + build green, e2e written not run per lane rules). Four checkboxes mapped per d20 screen source (c1→s1, c2→s2, c3 guardian/no-section, c4→s4 — NOT the 2/3/4/6 guess in the task line); funnel now 登录→disclaimer→consent→home, accepted parents skip to target (consent/latest accepted), redirect hint wins; /disclaimer protected in both guard groups; no ParentHeader on page (AM7 closed). Updated 20-register-login-journey + wave8b register steps + 11-mobile-overflow row to the new funnel. After-shots deferred to controller (no Playwright in worktree).
Task C1: implemented (worktree efbe4d7; 161/161; pin 1160; checkbox mapping per d20 SOURCE not plan guess — reviewer verifying). Review dispatched.
Task B9: complete pending merge (22170e5, review Approved 0C/0I). Parked: dead prefers-reduced-motion blocks (B9+ B10 same) → B13; dropped keys emergency.title/kicker/reportTitle → B13; number-regex hotline split (pre-existing) → note.
Task B10: complete pending merge (b16539d, review Approved 0C/0I). Parked: hex-in-comment count nit → note; offline polling churn → acceptable; d17 approved r-msg paragraph no longer rendered anywhere (brief's composite waitLine won) → LEADER REPORT note (product-level copy call).
B9 deviation accepted: 继续聊 → /parent/chat (no recent-session route exists; m13's own link = chat). B9 desktop referral intro = backend EMERGENCY_COPY not d18.l-msg approved paragraph → LEADER REPORT note.
Merge queue (main tree busy with B6+B8): B7 → B9+B10 → B11 → B12 → C1, sequential, then e2e+captures per page.
Task B12: implemented (worktree 12ffbb7 + 772fb4b; hex 1166→1059, five pages now 0-hex; TextChat 640px→1280 AM8; articles ≥1280 2-col; VoiceSessionPage retains 158 hex out of scope — final-review note). Review dispatched.
Task B11: implemented (worktree e1fdfe4; A1M2 shadow-card parked item CLOSED — retint verified vs m08/d11; hex→1095). Review dispatched.
Task B12: complete pending merge (12ffbb7+772fb4b, review Approved 0C/0I; Important=after-shots which controller captures at merge — closes then). Parked: B12M1 chat-lang-pill static text uses --color-primary-active (semantics nit); B12M2 VoiceSessionPage 158-hex debt → biggest remaining hex source, explicit follow-up candidate for final review to schedule; B12M3 articles ≥1280 2-col (rollback offered if Leader objects) → leader report note.
Task B11: review Needs fixes — 1 Important (desktop container 1344+48px double-inset → cards 606.5 vs 654) + minors. Fix round 1/5 dispatched (Important + M1 back-color + M4 ellipsis + M5 wrapper + M8 caption centering; M2/M3/M6/M7 stay documented). A1M2 shadow closure VERIFIED by reviewer (byte-exact vs m08/d11).
Task C1: review Approved-with-findings — 1 Important (403 funnel loses redirect hint; comment overclaims) → fix round 1/5 dispatched (option b: /disclaimer?redirect passthrough chain + comment truth-up + e2e pin). Minors parked: C1M1 green-sampling rigor (bespoke CTA token vs --color-primary reuse for SAGE h2 — most visible; --color-disclaimer-sage would close) → polish pool; C1M2 readonly cursor pointer → cosmetic.
Task C1: fix round 1 complete (4606bbf — review Important: redirect hint now carried through the funnel per reviewer option (b); enterApp decides consent first, un-consented get /disclaimer?redirect, agree() passthrough now reachable, comment truth-up, e2e redirect-chain pin written-not-run; 161/161 + tsc + build green).
Task B11: fix round 1/5 complete (f80a219 — container 1440, measurements corrected 654.5/654; M1/M4/M5/M8 done, M2/M3/M6/M7 documented-stayed). Scoped re-review dispatched.
Task C1: fix round 1/5 complete (4606bbf — option-b redirect chain + comment truth-up + e2e pin). Scoped re-review dispatched.
Task B11: complete (e1fdfe4 + fix f80a219 accepted; re-review 5/5 ADDRESSED, geometry math verified). Parked to final pool: M2 dual heading sampling, M3 dead progress tokens (B13), M6 openTalk change, M7 mobile heart asset.
Task C1: complete (efbe4d7 + fix 4606bbf accepted; re-review ADDRESSED — round-0 raw-jump deletion called out as the real loss path; chain e2e pinned both hops). Residual to final pool: logged-in un-consented deep-link still loses hint via query-less 403 funnel (different entry path, optional follow-up). C1 re-review also flagged: post-accept /disclaimer direct visit shows readonly once (cosmetic).
=== ALL review lanes closed except B6+B8 (main tree, long pole) ===
Merge queue on B6+B8 landing: B7 → B9+B10 → B11 → B12 → C1; then per-page e2e+captures; then B13; then final review.
=== MERGE WAVE COMPLETE (32fba9b) ===
B7(b781daa)/B9+B10(a6d63fc)/B11(eb5864c)/B12(f85efce)/C1(32fba9b) merged; i18nKeys 1188; unit 166/166; e2e batch 43/44 → 44/44 after fixing environment.
OPS LESSON (ledger for deploy doc): api 18118 restart needs FULL env — MINNA_ENV/STORE_BACKEND/PERSISTENCE_DISABLED/DATABASE_URL/E2E_DATABASE_URL/**MINNA_MAX_CONCURRENT_AVATAR=1**(spec precondition, lost in restart → 05-queue fail) + cwd=minna-core + cv-engine/.venv python. Canonical restart cmd recorded in /tmp/api18118_cmd.txt + this ledger. Also: chat_sessions residue (status ready/active/queued) must be cleared before queue specs; api holds NO queue in memory (MINNA_PERSISTENCE_DISABLED=true, DB-driven chat_sessions).
B6+B8 review pending (package review-ee37130..6dcd2f6.diff ready, reviewer not yet dispatched — dispatch NOW).
Dirty m1_*.png in docs/reports/screenshots = B6+B8 capture tool side-effects — leave for B13/final to adjudicate.
Task B6: complete (d2fb4bb, review Approved 0C/0I). Parked: B6M1 hex-ratchet attribution slip in report (1134@B6 / 1090@B8, direction fine); B6M2 desktop quota card 1320 vs comp 1332 (12px nit) → polish pool.
Task B8: complete (6dcd2f6, review Approved 0C/0I). Parked: B8M1 edit/delete state shared between last-plan card and archive fold (dual render, benign) → polish pool; B8M2 plan CTA reuses parent.audio.guideTalk (cross-layer key) → B13 optional sweep or polish pool.
=== ALL 21 page/foundation tasks: implemented + reviewed + merged ===
Remaining: B13 (running) → final whole-branch review → leader-report.html → handoff.
Task B13: implemented (8d76d62 + fd0606e; 11/11 items + bonus 404-hijack fix; hex→825; guard pin RED→GREEN via stash; en-US 382 closed as no-longer-reproduces). Review dispatched.
Task B13: review Needs fixes — 1 Important (poll conversion gutted the 3s bounce detector → tautology) + catch-all placement minor. Fix round 1/5 dispatched.
Task B13: fix round 1/5 complete (09f14e7 — bounded 12×250ms real bounce detector with injected-bounce red-proof; catch-all moved to array end). Scoped re-review dispatched.
Task B13: complete (8d76d62+fd0606e+fix 09f14e7 accepted; re-review 2/2 ADDRESSED).
=== ALL 22 TASKS COMPLETE === branch feat/ui-align-20261224 @ 09f14e7 — entering FINAL whole-branch review phase.
=== FULL SUITE RESULT (152 cases): 139 passed / 7 failed / 6 skipped; standalone re-classification ===
- 05-queue + capture_gallery(fail at admit): single-seat (cap=1) contention between specs in one run — passed standalone twice after api restart with correct env + residue cleanup. ENV/ISOLATION artifact (pre-branch pattern), not a regression. Final-review note: queue-consuming specs need per-spec cleanup discipline (cleanupParent) or a suite-level reset.
- wave11 covers zero-404: fails in its own seed step `psql -U postgres` (role missing on brew PG) — ENVIRONMENTAL, documented since A3.
- wave6 admin knowledge: PASSED in re-run batch (was contention in full run) — flaky, env.
- wave7 ×2: REAL repo gap — missing fixture file e2e/fixtures/w7_tiny_video.mp4 (predates branch, ledgered since A2 era). → include in final fix wave (generate tiny mp4).

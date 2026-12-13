# WP4.5 通话前页删话题快捷选择 · 记录

## 一句话效果

视频通话前页（`/parent/call-prep`）删掉「今天最想聊哪件事？」话题快捷选择块（8 个 chip），页面收敛为「说明三条规则 → 开始通话」两步；被选话题本来就没有任何下游消费（G-17「选了没用」），删后家长少看一个无效控件。

## 改前

> 本目录 `before/callprep-375-before.png`（375 视口实拍：规则卡下有话题块）。

1. 页面在三条规则卡和「开始通话」按钮之间插入「今天最想聊哪件事？可不选，接通后自由开口」+ 8 个常见困扰 chip（Wave 8-B 加的）。点了只写 `sessionStorage`（键 `minna_prep_topic`），而**全仓没有任何读取方**——`loadPrepTopic` 自落地起就是死代码，通话页和会话页都不看它。
2. 该模块的写入函数 `savePrepTopic` 只有 CallPrepPage 一个调用方。

## 改后

- `CallPrepPage.vue`：删 `.prep-topics` 区块（模板）、`selectedTopic`/`toggleTopic` 与 `parentPromptPresets` import（脚本）、`.prep-topics`/`.topics-*`/`.topic-chip*` 6 条样式；其余（规则卡、降级回落、错误提示、开始流程）零改动。
- `parentPromptPresets.ts`：删 `PREP_TOPIC_STORAGE_KEY`/`savePrepTopic`/`loadPrepTopic`（旧入口全清，仓库「替换旧路径删旧入口」红线）并同步文件头注释；`PARENT_PROMPT_PRESETS`/`presetTitle` 保留——`/parent/chat` 卡片与 `/parent/voice` chip 轨还在用。
- `messages.ts`：删 `prepTopicTitle`/`prepTopicOptional` 三语键（zh-CN/en-US/zh-TW 各 2 处）；`sessionTopicNotice` 三语键一并删——它就是「从通话前页带着选中的话题进会话页」的打招呼文案，grep 证实删话题后全仓已无消费方。

## 怎么验证的

| 验证 | 结果 |
|---|---|
| 旧入口清零 | 全仓 grep `prep-topics`/`topic-chip`/`savePrepTopic`/`loadPrepTopic`/`PREP_TOPIC_STORAGE_KEY`/`prepTopicTitle`/`prepTopicOptional`/`sessionTopicNotice` = 0 处 |
| 类型检查 | `vue-tsc -b` 0 错误 |
| E2E | 全量既有用例零改动通过——grep 确认没有任何 spec 断言过 `.prep-topics`/`.topic-chip` |
| 全量 | minna-core 四步 + 浏览器 E2E 全量（数字见总表当次记录） |
| 改前改后截图 | 375 视口一对：话题块消失，规则卡/开始按钮/顶栏余额完全一致（同状态同数据实拍） |

## 提交号

- `03c14cf`（feat(m1-wp4.5)）

## 没做的、已知问题

- 无新知问题；`PARENT_PROMPT_PRESETS`/`presetTitle`/`presetQuestion` 保留（`/parent/chat` 与 `/parent/voice` 的预设入口在用，与本删除无关）。

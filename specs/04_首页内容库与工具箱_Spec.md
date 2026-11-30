# Spec 04：家长首页内容库与工具箱（M3）

> 归属赛道：**Track C（内容库）** ｜ 对应波次：**Wave 2** ｜ 前置依赖：**Spec 01、Spec 02**

---

## 一、定位与修改边界

- **做什么**：实现家长免费内容区（首页、视频八分类、音频列表含时长、盒式工具箱展开→演示视频→可打印 PDF 下载）以及短期签名直传播放接口。
- **不做什么**：视频与音频流不经过 LLM 或数字人转发；浏览内容库**绝不扣减**面对面分钟数。
- **独占修改目录**：`minna-core/minna/domains/catalog/`、`minna-core/tests/domains/test_catalog.py`、`cv-engine/frontend/src/pages/parent/{HomePage,LibraryPage,AudioPage,ToolboxPage}.vue`。

---

## 二、业务规则与不可违背红线

1. **严格对齐原型 v1.13 布局与顺序**：
   - 首屏可见静态数字人形象 +「和 Dr Minna 聊聊」按钮（按钮上方显示剩余分钟数与「首次开口才计时」简短说明）；
   - 紧接「育儿视频库」（固定八分类顺序，点击标题立即播放，标题旁显示时长如 `3:20`）；
   - 接着「给疲惫的你」音频列表（点击「听一听」展开列表，标题旁标时长，播完可切下一首或点「和 Dr Minna 聊聊」）；
   - 最后是盒式「工具箱」（点开显示工具列表，如「视觉时间表」，先看演示视频再下载可打印 PDF）。
2. **视觉与文案红线**：375px 移动优先、温和绿/奶油白配色、**严禁使用 emoji**、定稿中文文案逐字照抄。
3. **媒体直传安全**：所有视频/音频/PDF 原件存私有存储，通过 `/play-url` 签发 15 分钟短期地址直传浏览器 `<video>` / `<audio>`。

---

## 三、核心接口契约

| 方法与路径 | 门禁 | 说明 |
| --- | --- | --- |
| `GET /api/v1/catalog/home` | 需登录 + 已同意 (403) | 返回剩余分钟、计时规则文案、已发布的视频八分类、音频列表、工具箱列表 |
| `GET /api/v1/catalog/items/{id}/play-url` | 需登录 + 已同意 (403) | 返回 15 分钟短期签名 `play_url` 与可选 `printable_url`（工具箱 PDF） |

---

## 四、按部就班执行步骤

- [x] **Step 1（Wave 0）**：完成 `domains/catalog/router.py` 与原型样本数据单测。
- [ ] **Step 2（Wave 2）**：接入 PostgreSQL `media_catalog_items` 表与双模 `STORAGE_BACKEND=local|cos` 签名地址生成。
- [ ] **Step 3（Wave 2）**：新建 `HomePage.vue`、`LibraryPage.vue`、`AudioPage.vue`、`ToolboxPage.vue`，补齐加载/空态/断网重试状态。
- [ ] **Step 4（Wave 2）**：联调从通话页跳转看工具箱时触发暂停计时，返回后不自动开麦由家长手动恢复。

---

## 五、强制自检测试（Test Plan）

| 用例编号 | 测试场景 | 输入与操作 | 预期结果 |
| --- | --- | --- | --- |
| `T-04-01` | 首页三区块与余额返回 | 已同意家长调用 `GET /api/v1/catalog/home` | 返回 `video_library`、`audio_calm`、`toolbox` 三组数据及正确 `remaining_seconds` |
| `T-04-02` | 工具箱双地址签发 | 请求 `GET /api/v1/catalog/items/tool_01/play-url` | 同时返回有效 `play_url`（演示视频）与 `printable_url`（PDF），过期时间 900s |
| `T-04-03` | 浏览免费不扣时 | 连续播放视频与下载工具 PDF 后查 `/api/v1/ledger/me` | 剩余分钟数完全不变 |
| `T-04-04` | 前端 375px 视觉走查（Wave 2） | Playwright 在 375px 视口打开 `/` | 无横向滚动条、无 emoji、视频/音频标题均带时长显示 |

**执行命令**：
```bash
cd github-repo/minna-core && ./scripts/run_domain_tests.sh catalog
```

---

## 六、阶段验收标准（Stage Gate）

- `./scripts/run_domain_tests.sh catalog` **全部通过**；
- `npm run build` **0 报错**，Playwright 375px 移动端视口首页渲染与视频/PDF 地址校验通过。

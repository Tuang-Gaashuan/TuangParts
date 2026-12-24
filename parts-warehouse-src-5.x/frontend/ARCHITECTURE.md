# TuangParts 前端维护指南

桌面主程序把 Vue 应用编译成单个 `web/index.html`，通过 WebView2 与本机桥接接口通信。浏览器调试使用同一份页面和 HTTP 路由。移动分享门户单独构建。

## 页面与状态

| 修改目标 | 入口 | 负责的内容 |
| --- | --- | --- |
| 应用外壳 | `src/App.vue`、`src/shell/` | 页面注册、仓库初始化、恢复登录、快捷键、滚动和切页过场 |
| 共享状态 | `src/state/stores.js` | 设备、仓库版本、账号、分享、采购草稿、领券、界面状态和导航参数 |
| 切页 | `src/state/navigation.js`、`src/shell/pages.js` | 允许的页面与跨页参数、组件映射 |
| 弹窗与反馈 | `src/state/ui.js` | 确认、提示与本机界面偏好 |
| 跨页业务 | `src/services/` | 采购清单读写与冲突、PartsStudio 连接、项目打开、好友共享 |
| 通信 | `src/api.js` | 统一请求、上传、异常提示，拒绝旧仓库回包 |

当前页面均在一个桌面窗口内切换，没有分享页面地址或浏览器历史栈的需求。导航使用受限的内存参数表。各业务对象使用 Vue 响应式状态，切换仓库时集中重置。这样保留既有 WebView2 入口，也无需新增 Pinia 或 Vue Router 依赖。若以后引入跨窗口地址、嵌套路由或独立注册的业务模块，再评估引入对应库。

`state.js` 和 `flows.js` 是兼容既有调用的公共入口。新增状态先确定归属。仅供单页使用的筛选、光标、弹窗、草稿、错误与加载状态放在页面组件或所属组合式函数中。跨仓库切换通过 `setProfile` 重置状态和页面缓存。

## 业务模块

| 页面 | 目录 | 主要职责 |
| --- | --- | --- |
| 立创领券 | `src/features/market/` | 活动列表、筛选、持券核对、用券试算、后台检查和进度 |
| 采购与收货 | `src/features/purchase/` | 采购编辑、查询、配单、提交复核、工作台预览、两种收货来源 |
| 采购表复核 | `src/features/purchase/review/` | 工作表选择、调整用券、批次、明细和差额 |
| 核料出库 | `src/features/outbound/` | 需求编辑、候选分配、项目草稿、好友覆盖和出库动作 |
| 好友共享 | `src/features/friends/` | 联系人、分享箱、借还记录、发布与操作反馈 |

配单数据约定见 [工作流接口](../docs/workflow-interface.md)。报价、替代料与已领券确认分别有自己的有效范围。换文件、套数、工作台、清单版本或持券状态后应重新计算。只在使用者确认后提交替代方案。工作台暂存不产生收货记录。

用券编辑保留两份状态。金额、购量和确认框取自上次成功响应，勾选项取自本地草稿。`useBomWorkflow` 管理本次输入的开关和排除加量的券号，`useReviewWorkbook` 按工作表暂存拟用券。`CouponDraftActions` 只发出撤销和应用事件。逐项切换和批量快捷操作都不触发核价。只有显式应用才提交完整选择，成功后替换结果。失败时可沿用选择重试。切换文件或仓库时丢弃旧草稿和迟到响应。

## 缓存页的读取和写入

1. `App.vue` 按仓库版本重建页面树。搜索页单独退出缓存，其他页面可保留筛选、单号和编辑位置。
2. 读取列表时使用 `useActiveLoad`，输入传稳定的 ref 或 getter。仅依赖当前查询实际需要的参数。与库存无关的操作避免触发全仓刷新。
3. 每次等待异步读取后先检查 `current()`，再更新视图。读取失败返回 `false`，允许下一次进入重试。页面失活后停止防抖、轮询和对业务数据的监听。已发出的请求可能仍会结束，过期结果不得写回。
4. 同一仓库内，切回时只比较最后一次成功加载的参数。库存多次变化只补读当前版本。品牌详情、货架和表格在所属页面可见时按需加载。
5. 写入由对应业务管理。采购离页时提交本地变更。实收草稿按单号和明细编号保留。响应丢失时只查询原请求凭证，禁止自动重发入库。
6. `usePageView` 按页保存滚动位置，切仓清空。切页动画持续 170 毫秒，快速切换会取消上一段动画，系统减少动态效果时直接切换。
7. 设置与采购页共用 `services/studio.js` 的连接结果。对同一仓库、同一目录进行中的探测只发一次。测试连接成功就更新采购页。切换目录失败时继续使用原连接，成功时直接采用返回的项目列表，忽略旧目录的迟到响应。

## 样式

`src/styles/style.css` 是全局样式导入入口。颜色和字号在 `tokens.css`，按钮、输入和分段控件在 `controls.css`，表格、弹窗、外壳、过场分别在 `tables.css`、`dialogs.css`、`shell.css`、`app-motion.css`。各页面文件承载页面范围内共享的规则，只有一个组件使用的规则写在组件的 scoped 样式中。修改原有选择器时同时检查窄屏分支和焦点态。

## 回归检查

以下命令从仓库根目录运行。Python 环境需具备项目依赖。浏览器用例还需要 Node、Playwright 和 Chrome，可通过 `PLAYWRIGHT_MODULE` 与 `CHROME_BIN` 指定本机路径。

```powershell
npm --prefix frontend run build:all
python tests/run_all.py
node tests/state_navigation.mjs
python tests/keepalive_ui.py
python tests/market_lifecycle_ui.py
python tests/coupon_wallet_ui.py
python tests/purchase_lifecycle_ui.py
python tests/purchase_review_ui.py
python tests/purchase_review_cache_ui.py
python tests/workflow_ui.py
python tests/workflow_quotes_ui.py
python tests/outbound_friends_ui.py
python tests/portal_ui.py
```

设置 `TP_SCREENSHOTS` 为已存在的目录可保留界面截图。Windows 下 `python tests/mall_window_windows.py` 使用离线券面。运行 `node tests/cart_extension.cjs` 时，测试需要加载临时扩展。可留空 `TP_CHROMIUM` 让 Playwright 使用随附的 Chromium，或指定支持加载本地扩展的独立 Chromium。把系统 Chrome 路径同时填入这两个变量可能导致扩展未加载，测试停在等待弹窗地址。

普通测试通过 `TempData` 将 `PARTS_STUDIO_HOME` 设为空字符串以关闭系统安装探测。仅隔离库存路径仍可能通过注册表启动本机工作台。需要真实程序时运行 `python tests/studio_desktop_smoke.py <PartsStudio安装目录> --browser`。工作台使用临时用户目录、独立端口和项目库，退出前调用工作台自带的停止脚本。浏览器子进程保留原有系统环境，由 Playwright 单独创建临时浏览器配置，避免模拟用户目录干扰 Chrome 启动。

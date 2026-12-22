# TuangParts 5.0

本地电子元器件库存工具：分类库存、入库（文本 / Excel / 淘宝已买订单，规则或 AI 解析）、BOM 匹配出库、
出入账本（整笔 / 部分撤回）、品牌库、低库存、淘宝采购。数据全部存在 `data/` 下的 Excel 里。

5.0 是按需求重写的版本：账本是唯一历史，所有写操作按元件身份（名称, 品牌, 封装, 规格）定位，不用行号；
前端换成 Vue 3 + Vite；删掉了 Git/Gitee 同步和 OCR。

```
tuangparts/
├── app.py            启动器：桌面窗口（默认，不开端口）/ --no-window 起 HTTP（调试、冒烟）
├── bridge.py         进程内桥：web/index.html 内联进 WebView2，前端经 js_api 调同一张路由表
├── server.py         create_app：单一写锁、异常统一转 {ok:false}、/ 与 /data/<rel>、注册蓝图
├── api/              路由蓝图：browse items intake outbound ledger purchase system
├── warehouse/        领域模块
│   ├── util.py tables.py      单元格规整/数量/身份；表读写（原子写、空表删文件、统计缓存）
│   ├── inventory.py           Op 事务：add/adjust/update/remove/move，失败整体回滚、成功记一条账本
│   ├── ledger.py undo.py      只追加账本；按明细反向撤回（不冲掉之后的操作）
│   ├── parse.py rules.py llm.py order_ai.py ai_fill.py   解析（规则/AI/Excel/订单）
│   └── withdraw_match.py bom_lists.py brands.py taobao.py packfile.py settings.py updater.py migrate.py
├── frontend/         Vue 源码（npm run build → ../web/index.html 单文件，已提交，运行/打包不需要 Node）
├── web/index.html    构建产物
├── tests/            python tests/run_all.py（全部用临时数据目录）
├── smoke_test.py     HTTP 冒烟（对 --no-window + 临时数据目录）
├── tuangparts.spec / tuangparts-one.spec   PyInstaller（onedir / onefile）
└── installer/        Inno Setup 6 脚本与 build.py
```

## 外观：12 套组合 · 10 套字体 · 任意主体色

设置 → 界面设置：

| 控件 | 说明 |
|---|---|
| **外观组合**（12 套） | 每张卡 = 底色系 × 主体色，一键成套。深色 5 套（仪器台·深 / 极夜·青 / 蓝图·蓝 / 暗夜·紫 / 琥珀·夜）、浅色 7 套（纸白·松绿 / 纸白·石墨 / 浅灰·靛 / 浅暖·珊瑚 / 墨绿·深松 / 暖橙·琥珀 / 柔紫·玫红） |
| **明暗模式** | 浅色 / 深色 一键切换，主体色保持不变；从深色切回浅色会回到上次用的浅色底色系 |
| **主体色（微调）** | 10 个预设 + 任意自定义色（取色器）。按亮度自动决定色块上的字是黑还是白，并派生 hover / 淡底 / 描边 |
| **界面字体（正文，15 套）** | 系统默认 / 微软雅黑 / 雅黑 Light / 等线 / 黑体 / 宋体 / 楷体 / 仿宋 / 华文细黑 / 华文宋体 / 幼圆 / Segoe UI / Bahnschrift / Cascadia Code / Consolas |
| **标题字体（12 套，独立于正文）** | 跟随主题 / **华文中宋** / 华文宋体 / 宋体 / 华文细黑 / 华文楷体 / 黑体 / 幼圆 / 隶书 / 华文琥珀 / Bahnschrift / 等宽 |
| **线框粗细（3 档）** | 细 1px / **标准 1.5px（默认）** / 粗 2px。全站发丝线、卡片、表格、徽标统一走 `--hair` 变量 |

标题字体只覆盖 `--font-display`（h1/h2/h3、读数、品牌名），不动正文——「华文中宋做大标题 + 雅黑做正文」可以同时成立。
深色主题的文字与发丝线整体提亮了一档（`--text-2` 从 #98a3a8 到 #bcc6ca，`--line` 从 #242b30 到 #3a444b），
暗色下不再发灰。

## 分类（39 个）

元件类 36 个 + **紧固件**（螺丝/螺母/垫片/铜柱…）、**焊接工具·耗材**（烙铁/焊锡/助焊剂/洗板水…）、
**电机·驱动**（直流/步进/无刷/舵机/驱动板/编码器…）。三个新分类是按实际订单补的，图标与规则关键词一起加了。

## 淘宝订单 → 库存（AI 判断 + 人工确认）

淘宝没有开放「读订单」的独立接口，但桌面版 CLI 的 `navigate(page="order")` + `read_page_content`
能拿到「已买到的宝贝」整页文本，按订单号切段即可还原：日期 / 订单号 / 店铺 / 标题 / 实付 / 数量 / 物流状态。

**入口**：「入库」页 → 「淘宝已买订单」→ 读取 → 勾选 → 识别。流程刻意做成两步：

1. **AI 先判**（`warehouse/order_ai.py`）：把标题+店铺+价格喂给已配置的模型，逐条返回
   `{stock, cat_key, subcat, name, package, spec, qty, reason}` —— 该不该进仓库、归到哪个子分类、
   型号怎么归一化。**生活用品（袜子、零食、枕头、非技术书）判为不入库。**
   没配 AI 时退回规则预判（`rules.RuleParser` + 元件关键词），并在界面标注「规则预判」。
2. **人工确认**：每行显示 AI 结论（入库/不入库 + 原因 + 归一化型号 + **落到哪个分类**），
   勾选状态默认跟 AI 走，可逐个改；底部按钮显示拆分「入库 12 条（8 到分类 / 4 到未分类）」。
   非有效订单（**交易关闭 / 已退款 / 未付款**）自动排到末尾、压暗划线、不可勾选，也不送 AI 判定。

3. **直接落位**：AI 给出 `cat_key + subcat` 且都在分类表里的，直接写进
   `<分类>/<子分类>.xlsx`；有分类没子分类、或子分类对不上的，进「未分类」等人工归类
   （不往错误的子分类里塞）。整批一条账本，可在「最近操作」撤回。店铺 / 日期 / 订单号写进备注（不当品牌）。

**数量识别**：只认价格块 `￥单价[￥原价]x数量` 里的 x（标题里的 X28S、M3x8 不再被当数量）；数字和下一件标题粘连时（`x328步进电机…`）用「实付款」反推切分；标题写明每件数量（`(5条)`、`【250颗】`、`10支装`）时入库数量 = 件数 × 每件数量，列表里显示「3件×5」。一笔订单多件宝贝各出一条。

实测 30 笔订单：规则预判 12 条建议入库（助焊剂/洗板水/端子被识别，袜子/午睡枕/吉他线/书判为不入库），
导入 3 条后 `未分类/未分类.xlsx` 正常生成。

## 更新与安装目录记忆

**安装目录记忆**：安装器启动时读 `HKCU\...\Uninstall\TuangParts\InstallLocation`
（安静安装也会写这条），有就预填那个目录并提示「将就地升级，data 保留」；没有才落到默认的
`%LOCALAPPDATA%\Programs\TuangParts`。

**原地更新**（设置 → 关于 → 软件更新 → 「选择新版本文件…」）：

| 形态 | 你选的文件 | 行为 |
|---|---|---|
| 便携版 | 新版 `TuangParts.exe` | 等本进程退出 → 覆盖自身（旧文件留 `.old` 备份）→ 写入 `.updated` 标记 → 程序退出 |
| 安装版 | 新版 `TuangParts-*-Setup.exe` | 等本进程退出 → 静默 `setup /S /D=<当前目录>` 覆盖 → 程序退出 |

替换完成后**手动重新打开**即可（不做自动重启：从无控制台的助手进程拉起 WebView 窗口会卡住，
两种方式都实测过；宁可让你点一下，也不留半死进程）。源码运行模式不支持自更新。

## 淘宝采购（接 taobao-native）

侧栏「淘宝采购」页。低库存页「全部加入采购」、出库页「缺料加入采购」会把元件加进这里，也可以手动「加一项」。

流程：

1. 页面列出要买的元件（型号 / 封装或子分类 / 数量）；
2. 点某一行的「搜索」→ 应用调用本机 `taobao-native` CLI，在**淘宝桌面版**里打开同款搜索，并读回标题 / 价格 / 销量；
3. 核对规格后在客户端里下单（应用不代付、不自动加购）；
4. 「导出采购清单」写出 `data/采购清单/采购清单-<时间>.txt`（每项附淘宝搜索链接）+ 同名 `.json`。

实现：`warehouse/taobao.py` 用 `--request req.json -o result.json` 调 CLI（绕开 Windows `.cmd` 对中文/JSON 引号的破坏），
`navigate_to_url` 打开搜索页、`read_page_content` 读回文本、再按行结构抽成候选。
**需要**：淘宝桌面版 + `taobao-native`（装好后 `%APPDATA%\taobao\install-location.txt` 里有路径）。
没有也能用——只导出清单，搜索按钮会提示未连接。

实现要点：主体色不写死在 CSS 里，而是 `applyAccent()` 按 hex 计算
`--accent / --accent-2 / --accent-soft / --accent-line / --on-accent` 五个变量，内联写到 `<body>`，
优先级高于任何主题块，所以**任意主题 + 任意颜色**都能正确组合；旧设置里的 `microsoft`/`mono` 字体会自动映射到新值。

持久化字段：`theme`（底色系）、`accent`（主体色 hex，空 = 跟随主题）、`font_family`（字体 id）。

## 跑起来

```powershell
# 首次：建虚拟环境装依赖（Python 3.12）；改前端还需 Node：cd frontend; npm ci; npm run build
py -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt

# 开发运行（窗口；不监听任何端口）
.\.venv\Scripts\python.exe app.py

# 只起服务（调试网页；--data-dir 指向临时目录，别拿真实数据试）
.\.venv\Scripts\python.exe app.py --no-window --port 5099 --data-dir $env:TEMP\tp-dev

# 测试（不用起服务）与冒烟（服务需已启动）
.\.venv\Scripts\python.exe tests\run_all.py
.\.venv\Scripts\python.exe smoke_test.py http://127.0.0.1:5099

# 改前端：
cd frontend; npm ci; npm run dev     # 开发服务器，/api 代理到 127.0.0.1:5000
npm run build                        # 产出 ../web/index.html（提交它）

# 真实窗口验收（临时数据；确认 0 个监听端口 + 页面经桥读到数据）
.\.venv\Scripts\python.exe ..\_workshop\tools\desktop_check.py
```

## 打包：两种形式

```powershell
# A) 便携单文件（推荐日常用）：一个 exe，双击即跑，不落地 _internal
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --distpath dist-one --workpath build-one tuangparts-one.spec
#    产物：dist-one/TuangParts.exe（约 15 MB）

# B) 安装包（要开始菜单/桌面快捷方式/卸载项时用）
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm tuangparts.spec   # onedir，约 28 MB
.\.venv\Scripts\python.exe installer\build.py                            # 需本机装 Inno Setup 6；约 14 MB 的 setup.exe
#    回归（只装到 %TEMP%，会备份/还原旧登记与快捷方式）：powershell -File ..\_workshop\tools\test_inno.ps1
```

| | 便携单文件 | 安装包 |
|---|---|---|
| 形态 | **一个 `TuangParts.exe`** | `TuangParts-5.0.0-Setup.exe` |
| 安装 | 不用装，双击就跑 | 向导安装到 `%LOCALAPPDATA%\Programs\TuangParts` |
| 数据 | 就在 exe **旁边**的 `data\`（拷走文件夹即搬家） | 装到同目录的 `data\` |
| 体积 | 15 MB | 安装包 14.8 MB → 展开 28 MB |
| 启动 | 冷启动约 **1.7–2.2 秒**（每次解包到 `%TEMP%\_MEIxxxx`） | 约 1 秒（不需要解包） |
| 快捷方式/卸载 | 无（自己拖个快捷方式） | 开始菜单 + 桌面 + 卸载项 |

> 本质仍是 Python（PyInstaller 引导器 + 内嵌解释器），只是把 `_internal` 从目录换成了"运行时解包"。
> 想彻底摆脱 Python 只能重写成别的语言，代价是重做 Excel/BOM/账本那套逻辑。

安装包结构：`setup.exe = 安装器 + payload.zip + 16 字节尾标`；
运行时从自身尾部取出 zip 解包，**不依赖 7-Zip / NSIS / 联网**。

## 安装 / 卸载行为

| 项 | 行为 |
|---|---|
| 安装位置 | 默认 `%LOCALAPPDATA%\Programs\TuangParts`（**不需要管理员**，因为程序要往自己目录写 data） |
| 快捷方式 | 开始菜单 + 可选桌面（指向 `TuangParts.exe`，工作目录即安装目录） |
| 升级 | 覆盖程序文件；`data\` 里已存在的文件**不覆盖**，`settings.json` 先备份后还原 |
| 卸载登记 | `HKCU\...\Uninstall\TuangParts`（名称/版本/图标/卸载串/大小），Windows「应用」里可见 |
| 卸载 | 可选保留 `data`（库存与账本）；保留时只删程序文件 |
| 静默 | `setup.exe /S /D=D:\path` 只解包（不建快捷方式、不写注册表），用于自动化 |

## 与 4.x 的差异

| | 4.x | 5.0 |
|---|---|---|
| 历史 / 撤回 | 快照、undo_log、账本三套并存，互相冲突 | 只有账本；撤回按明细反向做，撤回本身也记一条 |
| 定位 | 按行号，表一变就可能改错行 | 按身份 (名称, 品牌, 封装, 规格) |
| 写入 | 多表写到一半出错会留半截 | Op：任一张表写失败就把已写的表回滚，不记账本 |
| 入库 | 文本 / Excel / OCR / 订单 各一个入口 | 一个「入库」页：文本 / Excel / 淘宝订单 × 规则 / AI，一次提交一条账本 |
| 前端 | 3852 行 app.js | Vue 3 + Vite，组件化，构建成单文件 |
| 去掉 | — | Git/Gitee 同步、OCR/摄像头 |

旧账本记录照常显示但不能撤回；旧的撤回日志第一次打开时打包到 `data/backups/legacy-*.zip` 后删除。

## 接口一览（子分类名一律放 query/body，名字里可能有 "/"）

```
浏览     GET /api/categories · /api/table?sub= · /api/search?q= · /api/lowstock · /api/dashboard
元件     POST /api/items/add|update|delete|move · /api/stock {direction, lines:[{sub,key,qty}]} · /api/table/merge-duplicates|delete
入库     POST /api/intake/parse（JSON 文本/订单，multipart Excel）· /api/intake/commit · /api/ai/fill
出库     POST /api/outbound/match · GET /api/boms · /api/boms/get · POST /api/boms/save|delete|prepare
账本     GET /api/ledger?undoable=1&limit= · POST /api/ledger/undo {id, idx?} · /api/ledger/clear
采购     GET /api/taobao/status · POST /api/taobao/open|search|orders · /api/purchase/export
品牌     GET /api/brands · /api/brands/detail · POST /api/brands/catalog|export
数据     GET /api/data/stat · POST /api/data/export|import|clear · /api/open
系统     GET/POST /api/settings · /api/settings/background · /api/settings/ai/test · /api/settings/ai/ollama-models
         GET /api/update · /api/update/latest · POST /api/update/apply · GET /api/health · /data/<rel>
```

失败一律返回 `200 + {ok:false, error}`。

## 已知限制

1. **不含 OCR / 同步**：图片里的文字先复制成文本再入库。
2. **整表重写会丢 Excel 手工格式**：每次写入都用 openpyxl 重写整张表。文件被 Excel 打开时写入会失败并整体回滚，界面会提示。
3. **合并重复后撤回只还原数量**，不会拆回两行。
4. **数据包导入按快照合并**：同身份以包内那一行为准（重复导入无变化），整包一条账本，可撤回。
5. **单实例未做**：重复双击会开多个窗口，写操作只有进程内锁。

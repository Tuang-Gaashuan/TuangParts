# TuangParts 5.2.5

Windows 版元件仓库和项目备料工具。基于用户提供的 5.0.0 源码，保留原有 Excel 仓库、Flask 接口、Vue 页面和 WebView2 入口，接入 4.0.2 的离线标签识别及旧包迁移能力。Windows 安装版沿用 5.0 安装标识和原目录。使用前请先关闭程序、备份原数据和设置。

[使用说明与操作示例](使用说明.html) · [好友服务部署与回退](deploy/README.md)

## 5.2.5 备料与桌面操作

- 从工作台、核料、备料助手和只读接口查看项目时，优先使用本次预留套数和待补领批次。显式改套数试算会单独标明。补领允许重新选库位或确认合规替代，保留原行关联。
- 从缺料行发起直接领用时，可选择将已收到的匹配物料抵扣本批缺口。待审批、借用、未指定项目的领用均不抵扣。撤回项目出库只恢复本地用途，已发生的好友交接仍然有效。
- 同批同一行再次加入采购会更新该来源数量。不同批次可合并同规格物料，仍能展开核对来源。已列采购不当作实物，需求变动后应重新加入并核对旧清单。工作台读取与收货校验期间本机可继续查料。
- 图片文字按位置还原行。数量不确定的行需复核。移动常备料时可选择是否带走阈值。外部改动项目 Excel 导致字段冲突时，先处理冲突再出库。
- 个人空仓库可从游客仓库复制，在线共享站个人账号还可验证旧本机账号后复制。先看来源、目标与行数，再确认。复制范围仅含库存、未分类与 BOM，原仓库保留。
- Ctrl+K 搜索，Ctrl+逗号打开设置，物料文本框内 Ctrl+Enter 解析。弹窗支持 Tab 与 Esc，关闭后焦点回到原入口。窄屏导航、表格与收货表单已调整，过渡响应系统减少动态效果设置。
- 版本号仅指桌面客户端。独立好友服务沿用 5.2.4 的数据协议，项目需求和领用用途都留在本机。

## 5.2.4 联合查料

双方用原来的共享站账号登录。可看数量并允许直接领用的好友，普通库存按分类合并在「元件库存」、工作台全部库存和全库搜索中。可按来源筛选，点击带好友名的行查看领用确认。共享箱和其他权限保持原有入口。自己的库存总数、预留、原表和出库仍独立。BOM 和补货建议在本机计算，好友数量只作提示。

后台同步复用本次登录的连接。未变化的好友清单由服务端重新确认权限后复用，联网读取和仓库读写分开。允许离线的内容可在授权账号下只读查看 24 小时，撤权在重新联网刷新时生效。5.2.2 及更早清单没有分类，先按明确特征推断，无法确定的行留在「好友待分类」。双方都升级并联网刷新后采用原仓库分类。

「设置 → 外观」可选择 Noto Sans SC、Noto Serif SC 等本机字体，未安装时使用其他系统中文字体。客户端无需在线下载字体。

## 主要流程

- **按项目取料**。单板用量与计划套数分开保存。先试算完整套数，再分配余量。库位独立、同规格可跨库位分配，允许项目预留、整单和部分领料、后续补领。冲突料阻止选用，替代须核对。
- **收发库存**。支持文本、表格、自定义表头、图片、剪贴板和主动拍照。常备料领空仍能提醒。追加账本、关联操作、事务恢复和本机还原点覆盖库存、项目与收货状态。
- **采购**。将缺料或补货条目加入当前仓库的采购清单。可逐行或批量匹配 PartsStudio 编码，检查起购量、倍数和参数，再生成工作台待确认方案。读取已保存的工作台清单后按实收分批入库。没有商城下单能力。
- **好友共享**。新好友默认仅能看共享箱。可按人设置仅联系、仅共享箱、可查有无或可看数量，另可开通离线只读查看或直接领用。物料默认直接共享，如需归还再选「用完归还」。

- **智能归类**。嘉立创表格、文本及工作台实收综合 C 编码、历史库存、商城别名和型号特征自动选类。证据冲突或数量异常保留待核。既有库存的批量归类支持整笔撤回。
- **优惠与核价**。只读取公开品牌券。对已领且有效的券按分核算，每品牌一张，每单最多五张。提交前和收货批次均可检查降价风险。详见下文。
- **只读助手**。Windows 版可以从「备料助手」连接本机 Codex，检测库存摘要并管理查询权限。独立服务部署见 [服务说明](deploy/README.md)。

## 用源码运行

本次验证环境为 Windows x64、Python 3.12、Node.js 24 和 WebView2。Windows PowerShell 可在源码根目录依次运行下列命令。前端已编译到 web/index.html，直接使用时无需 Node.js。

~~~powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe app.py
~~~

桌面程序默认在自身目录的 data 下读写。也可传入 --data-dir 指定独立仓库根目录。--no-window 为回环地址下的 HTTP 调试模式，仅供本机，默认尝试 5000。常规桌面模式使用进程内桥接。

源码包未重复包含 OCR 的 ONNX 模型。可以从便携包 _internal/rapidocr/models 将三个 .onnx 文件复制到 .venv/Lib/site-packages/rapidocr/models，或在允许联网的构建环境执行模型初始化。Windows 便携及安装版已带三个文件。

~~~powershell
.venv/Scripts/python.exe -c "from rapidocr import RapidOCR; RapidOCR()"
~~~

## 好友服务

好友版首次打开「登录 / 注册」时预填共享站地址。在服务地址或邀请码输入框粘贴完整邀请链接，设置账号和密码，点「注册并登录」。站主收到自动好友申请，点「通过」即可。在网页注册过的账号直接登录，已在同一站点注册且没有待处理申请的两人也可互换 12 位好友码。

旧版「仅本机」账号可打开「好友共享 → 用邀请连接共享站」。新账号验证成功后才会切换。登录失败、取消或者切换前断网时仍可使用本机账号。两个仓库独立，退出后在「仅本机」登录原账号可以继续使用原库存。

好友版可选配置为程序根目录的 friends-site.txt，文件中只允许一个 HTTPS 根地址，不含邀请、口令、凭据或业务数据。目录版执行 installer/prepare.py 后、installer/build.py 前写入该文件，安装器会校验并收录。它只是登录表单的候选地址，用户上次连接的地址和本机正式配对均有优先权。跨设备注册须使用共享站邀请。通用源码包不带地址。

~~~powershell
.venv/Scripts/python.exe app.py --friends-window
~~~

命令行模式也可独立运行。下面依次为本机 HTTPS 测试和指定私网网卡的示例。第二条命令中的地址要改为主机实际拥有的地址。

~~~powershell
.venv/Scripts/python.exe app.py --hub --tls-local --directory friends-data
.venv/Scripts/python.exe app.py --hub --lan --address 192.168.1.25 --port 17870 --directory friends-data
~~~

常开主机单独运行好友服务时，服务端只依赖 community 包、Flask、cryptography、uvicorn 与 waitress 及其依赖。可在仓库根目录执行 python -m community.service 并传入相同参数。命令行无 TLS 选项时仅监听本机。图形面板退出后服务停止。不要把端口映射到公网。

- 账号密码用 Werkzeug 的 scrypt 保存散列。普通会话有效期 12 小时。共享站登录和注册默认勾选保持登录 30 天，站主与好友均可取消。Windows 使用当前用户的 DPAPI 保护登录记录，绑定程序目录、数据目录、站点和账号。手机网页使用 Secure、HttpOnly、SameSite=Strict 的主机专属 Cookie，未勾选时刷新即需重新登录。主动退出会移除相应登录，软件不保存账号密码。本机离线口令与账号密码分别设置。
- 私网服务使用本机证书，邀请带证书指纹。把完整邀请只交给认识的人。证书有变化时需核实后重新取得邀请。服务端数据库及私钥必须由服务管理者妥善保管。
- 普通库存需要明确授权。只提供已归类、扣除项目预留后有余量的物料，按型号、品牌、封装和规格跨库位合并。不提供库位、备注、采购价、账本、BOM 及个人 Excel。字段长度上限依次为 150、80、80、200 字符，超长行跳过并提示。服务端最多接收 3 万种，且请求不超过 24 MiB。
- 开启私有同步时，云端保存合并后的可用数量，只按授权范围提供查询。已配对的电脑可在开户前同步，开通后由站主接管。未启用私有同步且只授权查有无时，服务器仅保留有货信息。关闭私有同步后仍有普通库存授权的，会按现有权限继续同步。若想撤下清单，还需撤销全部普通库存授权。
- 直接领用默认关闭。只开放共享箱时，允许免审批取箱内物料。普通库存免审批还须「可看数量」。服务在线时，好友领用立即扣减云端可用量并产生提醒，原仓库重连后按回执只扣一次。遇到预留或实际库存冲突，相关型号暂停共享，核对后刷新。未授予直接领用时，普通库存申请仍需本人确认。
- 离线查看为每位好友独立的额外授权。Windows 使用系统用户级 DPAPI 保护本机副本，非 Windows 开发环境仅做受限权限文件存储。有效期从最近成功刷新起算。撤权即时影响服务端的新访问，已离线的副本在再次连上服务刷新或到期后停止显示。已复制出的内容无法远程删除。
- 密码不加密原始库存表，具备相应 Windows 文件权限的人仍能读取 Excel。个人账号仓库保存在 data/.accounts 下。本地好友数据库在 data/.friends，独立服务在 friends-data。仓库根目录可自定义。账号不是跨设备库存同步。

## PartsStudio

已对接随包工作台接口，验证版本为 2.7.0-beta.1。打开采购页，选择含 launcher.mjs、runtime/node.exe 以及 skills/parts-workbench-shopping/scripts/call.mjs 的可信本机安装目录。优先使用设置中的 studio_dir，其次是环境变量 PARTS_STUDIO_HOME，再其次是主程序同目录的 parts-studio.txt（UTF-8，单行安装目录）。通用包不包含个人路径与访问凭据。

查询只读取本机工作台。提交时先校验编码、需求与预审摘要，建立新项目，按工作台任务协议预览并提出待确认方案。正式应用由用户在工作台完成。收货按项目、明细编号、工作台版本、收货表、已收数及本次请求号核对。重复或过期的表单要重新读取。不要在多台独立仓库中重复登记同一批实物。

## 降价和用券

单批试算按商品编码合并需求，检查最低量、倍数、历史库存和报价日期。每档采用工作台已经折算的单价，计算行小计后按分四舍五入。输入手填金额时使用实际行小计。默认按 1%、3%、5%、10% 及自定义降幅，对未填行重新计价、判定品牌与类目、选券和核算邮费金额条件。按同一品牌降价可能失券，也可能改用优惠较少的已领券。跟踪失券差额、实付变化和补量代价。

首次使用，在 Chrome 或 Edge 的扩展管理页开启开发者模式，加载已解压的 `cart-extension`，刷新立创购物车。打开「核对商城折后价」，在商城只勾选同批商品并点击一次扩展，切回桌面核价窗口后自动试算。旧版浏览器页面或自定义下载目录可手动选择 `TuangParts/cart-v1.json`。文件仅含商品编码、实购量、行价和整批校验信息，十分钟内有效。使用后可删除。

扩展不读取账号凭据，不代领券、改量或下单。每行核对折后券前小计，已用券、缺行、数量不符或总额对不上时停止。手填、CSV、TSV、XLSX 导入仍可用，自动读取不会覆盖手动编辑。补量建议基于实际小计与历史阶梯预估，按新数量复核需在商城自行调整，再点击扩展。按实际收银台确认优惠、运费和应付金额。

活动来源是立创商城公开领券中心，不会发送库存、料号、账号或采购单。可选按需求提醒或增加低门槛券汇总，开启后在桌面应用运行期间约 6 小时刷新一次，过期或超过 24 小时的快照不抵扣。未接入账户级实时结算、自动领券或下单。

## Codex 与本机查询

标准输入输出通过 TuangParts-MCP.exe --mcp 运行，使用 JSON-RPC。使用源码时为 python app.py --mcp。首次连接只添加独立的 mcp_servers.tuangparts 条目。权限绑定当前系统用户、安装目录和原仓库。每次查询重新检查授权，关闭接口后不可继续读取。查询库位和在线查看好友是单独选项。其他独立账号不会切换本机接口的查询仓库。

| 工具 | 用途 |
| --- | --- |
| inventory_summary、search_inventory | 总量、预留、可用、按词和参数查询 |
| list_boms、check_bom、check_requirements | 项目和临时用料核对、缺口与替代候选 |
| purchase_needs、procurement_brief | 按来源盘点采购和补货，不合并重复需求 |
| coupon_opportunities、find_components | 公开券、持券标记与本机工作台商品 |
| estimate_order、check_checkout | 单批估算、券前实价核对及失券情景分析 |
| search_friends | 站主保持登录并另行授权后，在线检索当前可见的好友物料 |

check_checkout 的 items 为单批 code、qty 需求行，省略时读取本机采购清单。observed 为可选的 code、qty、amountCents 和 excluded，qty 此处是实际配单件数，amountCents 是折后用券前整行小计，单位分。dropPercent 为 1 到 90 的整数，仅影响没有提供实测价格的行。所有查询只读，不代替本人确认。库存查询结果会提供给调用它的 AI 对话。

## 数据持久化

- warehouse/tables.py 使用每子分类一张 Excel。物料身份由名称、品牌、封装、规格和具体库位组成。正式表中零库存行移除，常备料阈值单独存储。
- warehouse/transaction.py 对同一仓库使用 SQLite 文件锁。在事务中先写恢复 ZIP，再提交 Excel、工作状态和账本。异常退出后，下次访问该仓库时检查恢复标记。Excel 被外部软件锁定时，关闭占用窗口后再试。
- warehouse/workspace.py 保存项目预留、待补领、采购清单、实收数量和共享箱待同步状态。重试使用原始编号以避免重复扣减。清理业务数据会保留必要的共享版本和回执，跨越好友交接的旧还原点禁止直接覆盖当前库存。
- warehouse/packfile.py 的 ZIP 包只用于库存、未分类及 BOM 迁移。导入按预览摘要校验，同库位同身份覆盖，清单 ID 去重。包不含账号、借还、收货和账本。
- warehouse/restore.py 在 backups/还原点 下存放当前仓库的业务文件，验证摘要、文件范围和预留约束。还原前另存当前状态，写回失败时回滚。还原不会同步回滚远端借还和外部采购项目。
- 完整备份要关闭软件后另存 data、自定义仓库根和服务端 friends-data，保留隐藏文件。不要分发已运行的个人程序目录。旧版 Git 事件同步未移植。

## 构建与验证

修改 Vue 页面后重新执行前端构建。打包前完成上面的 OCR 模型准备。构建使用干净的虚拟环境，避免将个人配置混入发布目录。

~~~powershell
Set-Location frontend
npm ci
npm run build:all
Set-Location ..
.venv/Scripts/python.exe tests/run_all.py
.venv/Scripts/python.exe tests/http_smoke.py
.venv/Scripts/python.exe tests/two_clients.py
.venv/Scripts/python.exe app.py --self-test
.venv/Scripts/python.exe -m PyInstaller --noconfirm tuangparts.spec
.venv/Scripts/python.exe installer/prepare.py
.venv/Scripts/python.exe installer/build.py
~~~

tests/run_all.py 与 tests/http_smoke.py 使用独立临时仓库。tests/two_clients.py 启动回环 HTTPS 和两个临时客户端进程，也可在命令末尾传入已构建的 TuangParts.exe 绝对路径。--self-test 会创建两个隐藏桌面窗口并验证注册和服务启停。测试不需要个人采购项目。

目录版在 dist/TuangParts，含主程序、TuangParts-MCP.exe、「启动好友服务.exe」和 cart-extension。要附带帮助、示例和许可，可在运行 installer/build.py 前执行 `.venv/Scripts/python.exe installer/prepare.py`。安装器使用 Inno Setup 6，仅收录程序、运行库、扩展和列出的文档样例。请在干净的目录操作。安装器不注册常驻 Windows 服务。

浏览器回归包含 tests 下的 inventory_ui、workspace_ui、navigation_ui、combined_ui、purchase_ui、join_ui、login_ui、portal_ui 和 cart_focus，分别运行对应的 .py 脚本。另运行 `node tests/cart_sources.mjs` 和 `node tests/cart_extension.cjs`。使用本机独立的 Playwright 安装，可用 PLAYWRIGHT_MODULE 指定模块路径、CHROME_BIN 指定桌面测试浏览器、TP_CHROMIUM 指定支持扩展的 Chromium。扩展测试使用临时配置与合成页面。

## 版本和许可

此版本基于 5.0 改造，安装器沿用原标识。独立的 5.1 测试版保持分离。保留 4.0.2 的 MIT 许可及作者署名，见 LICENSE-4.0.2。各依赖、原始代码和模型遵循对应许可，随包可用许可材料位于 _internal/licenses 及各组件目录。

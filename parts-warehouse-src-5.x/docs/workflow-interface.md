# BOM 智能配单工作流接口契约（`workflow.v1`）

BOMWorkflow 是 TuangParts 内置的独立配单引擎，通过同一组本地 HTTP 和桌面桥接接口运行。无需另开端口。默认目录来自 PartsStudio。没有命中本地目录时，用户仍可调用工作台提供的立创商城查询能力。配单分析本身不会提交项目、修改库存或在商城加购。

## 0. 功能边界与四段闭环

| 阶段 | 入口 | 消耗 Token | 职责边界 |
| :--- | :--- | :---: | :--- |
| 1. 初算寻优 | 采购清单 →「智能配单」 | 0 | 本地确定性引擎：核价排雷、阻容/分立安全平替、多品牌算券、防囤货凑单（单行 ≤2000 件）、标注 `9折易掉券`、导出 5 券分批表 |
| 2. 实价反馈 | 采购与收货 →「采购表复核」 | 0 | 导入立创导出的带真实折后价报价表，按实价二轮核对掉券风险与精准补差（无需连接 PartsStudio） |
| 3. 高阶决策 | 备料助手 → MCP (`procurement_brief` / `workflow_plan`) | 按需 | 让 Codex 读取本地库存 + `BOMWorkflow` 24h 缓存结果，专门解决整盘/缺货/缺码难件、降额取舍与囤货判断 |
| 4. 实收入库 | 采购与收货 →「收货入库」 | 0 | 按实际到货量分批入库，支持撤回，独立存在 `.market/workflow_orders.json` |

## 1. 三层边界

| 模块 | 文件 | 职责与边界 |
| :--- | :--- | :--- |
| 端口与适配器 | [workflow_ports.py](../warehouse/workflow_ports.py) | 定义 `CatalogProvider` 协议、`PartsStudioProvider` 实现与 `TuangPartsHost` 宿主桥 |
| 核心引擎 | [bom_workflow.py](../warehouse/bom_workflow.py) | 核对用量和可购性、筛选替代料、缓存阶梯价、试算优惠、按批导出，支持 CLI |
| 商城核价 | [workflow_quotes.py](../warehouse/workflow_quotes.py) | 分批查询、按仓库和安装来源复用缓存、复核起购量和当前阶梯价 |
| 型号与补码 | [workflow_catalog.py](../warehouse/workflow_catalog.py)、[workflow_matching.py](../warehouse/workflow_matching.py) | 调用随包 CLI 检索完整型号，按编码复核，绑定用户确认和原始行 |
| 候选参数 | [workflow_specs.py](../warehouse/workflow_specs.py) | 在目录检索后复核数值、精度、功率及器件类别 |
| 独立蓝图 | [api/workflow.py](../api/workflow.py) | 统一注册工作流 HTTP 与桌面桥接路由。仓库锁策略见 [server.py](../server.py) |

## 2. `CatalogProvider` 接口（7 个方法）

任何替代 PartsStudio 的目录源只需实现以下方法：

- `identity() -> str`：数据源指纹，用于缓存隔离与导出摘要校验
- `capabilities() -> dict`：`{provider, connected, identity, liveQuote, multiBatchStage}`
- `details(codes: list[str]) -> dict[str, dict]`：离线库物料详情
- `bom_prices(rows: list[dict], parts: dict[str, dict]) -> dict[str, dict]`：离线阶梯报价补全
- `search(query: str, filters: dict, limit: int = 20) -> list[dict]`：离线检索候选平替
- `live_quotes(items: list[dict]) -> tuple[dict[str, dict], str]`：实时阶梯报价拉取
- `stage_batches(payload: dict) -> dict`：多批待确认方案暂存

## 3. 路由表（`schema: "workflow.v1"`）

- `GET /api/workflow/capabilities`（无锁）：探测目录源与多批暂存能力
- `POST /api/market/workflow` 与 `/api/market/workflow/export` 读取当前采购清单，核对清单版本后分析或导出。
- `POST /api/market/workflow/file` 与 `/api/market/workflow/file/export` 接收一份 CSV、TSV、XLSX 或 XLSM 文件，最多 10 MB，套数为 1 至 1000。试算无需写入采购清单。两类导出都会复核摘要，并在写入前重新确认目录源。
- `POST /api/market/workflow/quotes` 接受分析结果中的 `quoteSource` 与最多 10 个不同的 `items`，每项仅需 `code` 和 `qty`。默认先查缓存，`force: true` 主动更新。返回 `queried`、`cached`、`returned`、`stop` 和 `warning`。遇到停止标识就结束本轮，重新分析后只补查剩余项。
- `POST /api/market/workflow/lookup` 接受 `quoteSource`、单个完整 `model` 和 `qty`。可附加 `code` 手动核实。返回完全同型号的 `suggestions` 和 `warning`。同型号多个品牌分别显示，选择前需核对封装与厂商。
- `POST /api/studio/match` 接受 `q` 和当前采购行 `need`。逐行匹配、批量匹配共用本机目录和同来源报价缓存。仅完整型号或编码精确相同且实购量可核实时，才显示目录外的缓存候选。缓存候选不预选。
- `POST /api/studio/stage-batches`（无锁）：多批次提交至工作台（待人工确认）
- `GET /api/purchase/orders` 与 `POST /api/purchase/orders/{save,receive,delete}` 读写待收货单，均通过仓库锁。保存计划、暂存到工作台都不会入库。
- `GET /api/purchase/orders?request_id=...` 额外返回布尔值 `recorded`，表示原收货请求是否登记过。若收货响应丢失，客户端只查询原凭证，不自动重发。凭证保留在撤回后，剩余数量以当前单据为准。

### 文件分析结果

配单和核料出库共用 [bom_import.py](../warehouse/bom_import.py)。文件分析返回的 `workflow` 包含以下字段。

| 字段 | 含义 |
| --- | --- |
| `bomSheet`、`fromQuote` | 选中的工作表名、是否从采购方案还原原板需求 |
| `sourceLines`、`sourceQuantity` | 合并后的需求行数和按套数折算的元件总数，均在起购量取整和凑单前计算 |
| `dropped`、`mergedBoardRows` | 跳过的不贴装行数、依据明确板序和相同原件位号合并的跨板行数 |
| `partialRefs` | 普通核价清单中明确数量大于所列位号数的行数。保留数量并提示核对。采购方案还原原板时必须能核实位号 |
| `matchedCount`、`lookupCount`、`catalogCount` | 已识别的组数、有效编码合并后含待补码行的总组数和本机目录命中数。已识别项仍可能缺货或无法计价 |
| `quoteSource`、`quoteRequests`、`refreshRequests` | 仓库与安装来源的联合标识、待查项、可主动刷新的已查项。切换仓库或目录后必须重新分析 |
| `cachedCount`、`quotedAt` | 本次计价复用的商城报价条数和最早查询时间，时间为 Unix 秒 |
| `external`、`alerts` | 待补采项与提醒。低库存提醒可与已核价项重叠，未核价项目不计入小计 |
| `plans` | `conservative` 原始料号、`balanced` 同封装候选、`aggressive` 扩展候选。覆盖范围变化时 `comparable=false` 且 `netSaveCents=null` |

### 分批核价和选择

1. 采购清单分析传当前 `version`。文件传 `file` 和 `sets`。默认不联网。浏览器按顺序从 `quoteRequests` 分批调用 `/quotes`，每次只向商城查询编码和数量。关闭或切换来源会停止发起后续批次。已完成的批次可在重新分析时复用。旧调用方式 `fetchLive=true` 仍支持。
2. 对缺码行单独调用 `/lookup`。按型号检索会发送当前型号，复核时仅使用候选编码和数量。确认后重新分析，传 `codeChoices` 数组，每项为 `{"line":6,"model":"示例原型号","code":"C123456"}`。`line` 是解析后需求列表从 1 开始的序号。已存在有效编码、原型号变更或重复提交同一行都会被拒绝。撤销时移除该项。
3. 用 `excludeSubstitutions` 传需要保留的原始编码数组。默认按原料号、已领券、不凑单计算。独立开关 `includePublic`、`includeStudent`、`includeNewcomer`、`allowTopup` 控制试算。用 `excludeTopupCoupons` 传不允许加量的券号数组，原量自然达标时该券仍可参与。文件表单中数组传 JSON 字符串，开关传 `1` 或 `0`。
4. 批次行 `requested` 为原需求，`actual` 为实购，`extraQty` 仅含主动凑单。取整增加量等于 `actual - extraQty - requested`。每组 `plan.topups` 含券号、品牌、加购成本 `extraCostCents`、与同品牌原量可用券组合相比的净省 `netSaveCents`，以及每项加量前后的数量。金额均以分计。估算不含运费。
5. 前端逐次确认替代和凑单后才允许保存、提交、导出或采纳。导出请求带上分析时的相同输入和选项，另传 `plan`、`digest`。采购表只包含已核项，未解决的项目另附补采表。仅 `catalogLines` 可交给工作台暂存。

默认只计算已标记持有且满足资格的券。用户启用 `includePublic` 后可以试算公开券，不会改变持券记录。每批单独判断门槛，同一券号整组只使用一次。前端按方案确认替代料。

客户端本地暂存四个用券开关和 `excludeTopupCoupons`。点击「应用并计算」才发送一次清单或文件分析请求，携带完整条件、已确认补码和替换偏好，`fetchLive=false`。不额外调用 `/quotes` 或 `/lookup`。可同时调整同一份文件的套数。请求完成前保留上次方案，禁止对尚未应用的方案进行采纳、导出、存单或提交。复算失败可重试，撤销或将所有选项改回原状不发请求。详见[前端维护指南](../frontend/ARCHITECTURE.md)。

## 4. 数据隔离

- **待收货单**保存在 `.market/workflow_orders.json`，包含 `schema`、`orders` 与防重复收货的 `received_requests`。仅在该文件不存在时读取旧 `workspace.json` 的 `workflow_orders` 和 `workflow_received_requests`，首次写入时迁移。独立文件中单据为空时也以它为准。损坏或不支持的文件保留原样并提示恢复。满 50 张时要求手动移除已完成的单据。
- **实收**提交 `order_id`、唯一的 `request_id` 和 `items`。每行传明细 `id`、本次实收 `qty` 和打开草稿时的累计实收 `received`。允许分批或超计划收货。累计实收已变化时会拒绝过期草稿，需重新核对。库存表、账本、累计数量和凭证共用[事务恢复日志](../warehouse/transaction.py)。撤回和取消撤回会同步更新仍在的单据。
- **实时阶梯价缓存**：`.market/live_quotes_cache.json`（CLI 默认在系统临时目录 `tuangparts_live_quotes_cache.json`），按 `(identity, code)` 存储 24 小时
- **导出结果**：`<仓库>/采购清单/BOM寻优-<时间戳>-<随机>/`

## 5. 独立升级指南

- **PartsStudio 升大版本或换数据源**：只需改 `PartsStudioProvider`（或新增另一个 `CatalogProvider` 实现）
- **上游 TuangParts 更新**时保留 `workflow.bp` 注册和锁策略，核对 `TuangPartsHost`、BOM 解析、事务、账本撤回和还原点。
- **调整替代或用券规则**时同步检查配单、导出、工作台暂存与前端确认是否一致。

可从项目根目录运行以下回归。桌面和浏览器环境要求见[前端维护指南](../frontend/ARCHITECTURE.md#回归检查)。

```powershell
python tests/run_all.py
python tests/workflow_ui.py
python tests/workflow_quotes_ui.py
python tests/purchase_lifecycle_ui.py
python tests/purchase_review_cache_ui.py
```

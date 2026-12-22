# TuangParts 5.2.4 独立好友服务

该目录用于运行好友服务。桌面端、PartsStudio、MCP 和个人 Excel 仓库保留在电脑本机。公网只代理好友网页及其 /v1 接口。

5.2.4 沿用原站数据库和配对记录。新桌面端可携带子分类和清单版本，服务器每次检查当前好友关系与授权后才允许复用。旧版请求仍返回完整的可见清单。只有可看数量且获准直接领用的好友会收到普通库存的分类。

## 运行环境

验证环境为 Debian 13、Python 3、systemd、Waitress 和一个仅转发到本机回环端口的 HTTPS 反向代理。服务进程使用独立系统用户 tuangfriends。默认监听 127.0.0.1 的 17542 端口。系统服务限制对外联网，对整个主机的代理和证书不做修改。

## 发布与升级

1. 在对应 Python 版本的构建环境从 deploy/requirements.txt 准备 wheels 目录。运行前端的 npm run build:all 生成 community/portal，或直接核对源码包中的构建产物。
2. 仅将 community 中的 __init__.py、hub.py、grants.py、live.py、public.py、enrollment.py、portal 目录以及 deploy、wheels 发到服务主机的独立版本目录。随附服务包面向 Linux x86_64 与 CPython 3.13，含 8 个固定版本依赖。核对 SHA-256 后再解包，不要上传应用的 data、桌面设置、商店缓存或个人安装目录。
3. 先备份原站。进入解压后的包根目录，以 root 运行 `RELEASE=r523-唯一编号 bash deploy/install.sh`。每次使用新编号。脚本在 /opt/tuangparts-friends/releases 建立虚拟环境，运行临时库自检，成功才切换 current 并保留上次发布路径。若只演练可加环境变量 `STAGE_ONLY=1`，演练后另用新编号正式安装。脚本不启动新实例，不配置域名。
4. 首次部署需要单独初始化站主配对。为服务建立权限受限的 /var/lib/tuangparts-friends/main，确保 tuangfriends 能读写。在此目录的 enrollment.sha256 保存一次性高熵开户凭证的十六进制 SHA-256 摘要。原始凭证仅在授权的 Windows 设备上通过 warehouse.device.device_path 和 warehouse.sharing._protect 保护，配对记录包含 url、instance、root 对应的路径标识及 key。服务标识从本机 HTTPS 代理的 /v1/service 确认。已完成配对的实例升级时沿用原记录，切勿再次初始化。
5. 由管理员在 /etc/tuangparts-friends/service.conf 设置 FRIENDS_DIRECTORY、FRIENDS_ORIGIN、FRIENDS_PORT。示例值分别为 /var/lib/tuangparts-friends/main、https://parts.example.org 和 17542。Origin 只含协议、主机和可选端口，不能带尾斜线。反向代理保留 Host，代理设置与该 Origin 一致。仅信任本机回环上的代理。
6. 核对目录所有者和运行账户后首次使用 systemctl enable --now tuangparts-friends.service。升级用 systemctl restart tuangparts-friends.service。核对状态、HTTPS 首页、静态资源、/v1/service 和已配对桌面端。登记站主后，由站主生成 24 小时单次邀请。正式库不要写入测试账号。

## 备份和恢复

服务每天有业务请求时首次保留 SQLite 一致性副本，按 UTC 日界线轮换，保留最近七天。恢复副本不保留登录会话、访问限流和待使用邀请。它与主库在同一台服务器，仍应另存受保护的异机备份和配对所需的实例标识。

回退程序时先保留当前服务数据、配置、服务单元及链接，确认旧版使用的数据库结构兼容，再将 current 指回已验证的版本并重启本服务。回退业务数据需要额外核对已交接的实物、共享记录、待同步事件和各电脑的库存。停止服务并完整保存当前目录，包括 SQLite 旁的 WAL 文件，先在隔离目录验证备份。不要把旧快照直接覆盖到运行中的数据库。

## 权限

站主开户前，已配对电脑可向原站同步私有清单。开通时由站主接管，好友权限仍需逐人设置。私有同步保留合并后的精确可用量。对方只能查询授权范围内的字段，普通库存只允许在「可看数量」且开启「允许直接领用」后免审批。共享箱也可单独开放直接领用。未获该权限的好友仍需申请。

服务在线时，领用在同一事务内扣减云端可用量，提供方电脑重连后核对实际库位、预留和去重回执。若本机在断网期间改过库存，冲突型号会暂停对外供料，按实物核对后刷新。共享默认不归还，「用完归还」才走归还流程。

同步排除未分类、项目预留、库位和私人备注。请勿把敏感内容写入型号、品牌、封装或规格。24 小时离线只读副本属于额外权限，断网中的副本最迟在原有效期结束后停止显示。撤权不能收回对方保存的文字或截图。

### 保持登录

站主和受邀好友通过共享站登录，可主动选择保持 30 天。未选择的会话最长 12 小时。网页使用同源 JSON 请求及安全的 HttpOnly Cookie。已安装的桌面端继续使用独立接口，兼容旧版客户端。本次更新不改表结构，升级服务需沿用原站点域名、实例标识和 SQLite 目录。代理需原样传递 Origin、Cookie、Set-Cookie、X-TP-Portal 和 X-TP-View，避免记录请求凭据。

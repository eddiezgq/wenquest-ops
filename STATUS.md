# STATUS — wenquest-ops

> 窗口协议：开工先读本文件；收工更新本文件（30 行以内）。规则见 eddiezgq/wenquest-hq/RULES.md。

最后更新：2026-12-21（总控 12-21 周巡检两件收尾办完）

## 总控指令
- [x] 2026-12-21 周巡检（12-21 办完，见“下一步”和“跨仓库需求”）：下次开窗先办两件收尾：① WenQuest 12-15 已接好课程完成回写，请在测试服务器建一个 training:send 测试令牌对一次（令牌不进仓库），结果写在“跨仓库需求”那条后面；② 质量 + CAM：freecad-ai-parts 四步 12-17 已全部合并，12-18 本机端到端走通，请把“等 freecad-ai-parts”改成现状，并定下还差哪些验收。
- [x] 2026-12-11 Eddie：“你来打包那几个规划的软件，质量最好有流程管理和 OA 的功能，也有和其他所有软件的接口。”总控已写 ADR-0039 打包清单、0040 流程与 OA、0041 接口中心、0042 车间闭环（12:58“好”）、0043 质量 + CAM（12:58“好”），0038 写细（PR #144）——**12-11 13:01 Eddie“好”，全部接受**。下一步：本仓库窗口按 plan.md 顺序开工。第 1 项安装包已由总控拆成 issue #145（34a Linux 一键安装、质量可单独运行）→ #146（34b Windows）→ #147（34c 备份、恢复、升级）→ #148（34d 组合包发布），按顺序做，**先做 #145**。
- [x] 2026-12-10 Eddie：产品组合定为“质量 + ERP”“质量 + CAD”、各模块可单独用（ADR-0033 已接受）；补差距 5 项 ADR-0034–0038 为提议，先做 0034 安装包。下次开窗把 0034 细化成可施工的方案给 Eddie 审。

## 当前在做
组合软件施工（Eddie 12-12 09:57“这些都批准了。你来做”，由问渠 CAD 窗口做；0035–0037 一并接受）。第 1 项打包完成：#151 选模块、质量单独运行（自带主数据）；#152 Windows 检查与引导；#153 每晚备份、按日期恢复、升级失败自动回滚；#154 组合包清单与手动发布工作流。12-16 出包（Eddie 12-15“软件都先打包上线美国服务器”）：问渠 CAD 改 0.20.0-beta；同一包版本的四个包算一批（ADR-0039 补记）；合并后依次跑 release.yml。第 2 项 38a：特性清单格式与 QIF 对应表（`docs/characteristics.md`）、Excel / QIF 导入、检验规程签字发布、“特性清单”页；38b 首件检验报告三张表、代码判定、签字冻结、PDF / Excel 导出。开发阶段：试点企业暂停。

## 下一步
第 2 期九项本仓库部分全部合并（#151–#182）。12-14：38c 问渠 CAD 收发特性清单 #182（CAD 一侧 wenquest-cad #8 已合并）；43a 程序受控、批次记程序、上机核对 #183（手改一个 F 核对不过）；43b 特性对工序与刀、SPC 指向刀具 #184（机壳上件 9 项对上、4 项未对上，与手数一致）；43c 刀补提议人批才生效、换刀 / 换程序 / 换夹具触发首件，43d 在机测量结果代码判定、人确认后计入 SPC，43e 控制计划从 CAM 工序表起底、8D 回写链到程序新版、首件报告带程序证据，合为 #185。ADR-0043 本仓库部分全部合并；freecad-ai-parts 四步（ADR-0265 65a–65d）12-17 全部合并，12-18 本机端到端走通（推送程序与工序表 → 首件 → 测头结果进 SPC → 刀补提议批准与回报），12-20 #1312 / #1326 补刀补寄存器与车床 X 向，WenQuest 第 31 课已录成课。质量 + CAM 还差的验收：本仓库装到一台服务器（演示公司）后，用问渠 CAM 从外面连上走一遍同样的四步；真机床读写不在范围（问渠 CAM 不碰机床，ADR-0043）。QuickBooks 真实沙箱联调要企业的 Intuit 应用密钥。

## 卡点
- 无。（12-14 Eddie 定 NCR、CAPA 不迁到通用表单引擎，乙案，已记入 ADR-0040）

## 跨仓库需求
- → freecad-ai-parts：放行程序按 `wqo-cam-program/1` 推 `POST /api/integration/v1/programs`；工序—刀具—面对应表按 `wqo-cam-operations/1` 推 `POST /api/integration/v1/operations`；刀补提议 `wqo-cam-offset/1`、换刀等事件 `first-piece`、在机测量 `wqo-probe-results/1`（令牌范围 cam:send，docs/integration-api.md 第 4 章，12-14 已就绪）；加工记录、工序—刀具—面对应表、收实测出补偿提议、测头测量程序（43a–43d）；外购件可推 `POST /api/integration/v1/parts`（原样发零件记录，令牌范围 parts:send，docs/integration-api.md 第 4 章）
- → WenQuest：学习平台课程完成后调 `POST /api/integration/v1/training`（令牌范围 training:send，同上第 4 章）（← WenQuest 12-15 第 191 轮已接，提交 8a77f0eb：美国学习平台管理页“质量 ERP 对接”填地址、令牌、学员邮箱域名；发 person=登录邮箱、name、course、course_id、completed_on、grade（百分比，有才发），valid_until、certificate 暂不发；失败 1/5/30 分钟重试，400/401/403/413/422 不重试；本机假 ERP 端到端已验。请在你们的测试服务器建一个 training:send 测试令牌对一次，由人确认那一步照旧）（12-21 已对：本机 WenQuest Ops 演示公司建 training:send 令牌，用 WenQuest 网关 `training_sync.payload` 原样发 → 202 待确认，错令牌 401，Dana 输密码接受 → 培训记录 1；测试令牌已作废，不进仓库）
- → wenquest-cad：38c 已完成（wenquest-cad #8、本仓库 #182，12-14）
- ← WenQuest：《问渠智能企业总体架构》（`docs/方案/问渠智能企业总体架构.md`，11-25 草案）要各职能智能体通过工具接口（MCP）操作 ERP；Z1–Z6 已定（Eddie 12-04“按建议”，见 WenQuest docs/方案/问渠智能企业总体架构.md）；MCP 服务器已落地（41b，#174）

## 本会话模型
Claude Opus 5.5

## 规则反馈
## 待议

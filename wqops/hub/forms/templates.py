"""Ready-made form types (ADR-0040 §2, step 40c). Each is an ordinary form-type configuration the company starts
from: adding one makes a draft that the company can change, and someone who did not edit it enables it, as for any
form type. Labels come in English and Chinese; the company's language picks one when the draft is made.

Approvers are generic (department head, manager chain, roles), so a template routes in any company whose file says
who heads each department and who reports to whom. Amount thresholds are examples for the company to set; they are
not rules of any standard. ``after`` names what can be done with an approved form (``forms/service.py``):
``material_request`` drafts an ERPNext material request from the rows (a person confirms it in Drafts), ``tasks``
starts one task form per action row.
"""

from __future__ import annotations

import copy


def _l(en: str, zh: str) -> dict:
    return {"en": en, "zh": zh}


def _f(key, en, zh, type_="text", **more):
    return {"key": key, "label": _l(en, zh), "type": type_, **more}


HEAD = {"id": "head", "label": _l("Department head", "部门负责人"), "approvers": [{"dept_head": True}]}
MANAGER = {"id": "manager", "label": _l("Manager", "直属上级"), "approvers": [{"chain": 1}]}
OWNER_SIGN = {"id": "gm", "label": _l("General manager", "总经理"), "approvers": [{"role": "owner"}], "sign": True}


def _step(id_, en, zh, approvers, **more):
    return {"id": id_, "label": _l(en, zh), "approvers": approvers, **more}


TEMPLATES: list[dict] = [
    # ---------------------------------------------------------------- purchasing
    {"code": "purchase_request", "category": "purchasing", "label": _l("Purchase request", "采购申请"),
     "numbering": "PR", "relates": _l("ISO 9001 8.4: the supplier is on the approved list",
                                      "ISO 9001 8.4：供应商须在合格名录"),
     "fields": [_f("reason", "Why it is needed", "用途", "long_text", required=True),
                _f("supplier", "Supplier", "供应商", "supplier"),
                _f("lines", "Items", "明细", "table", required=True,
                   columns=[{"key": "item", "label": _l("Item", "物料"), "type": "item"},
                            {"key": "qty", "label": _l("Quantity", "数量"), "type": "number"},
                            {"key": "needed_by", "label": _l("Needed by", "需要日期"), "type": "date"}]),
                _f("amount", "Estimated amount", "预计金额", "money", required=True, min=0)],
     "steps": [HEAD, _step("buyer", "Purchasing", "采购", [{"role": "purchasing"}]),
               {**OWNER_SIGN, "when": {"field": "amount", "op": ">", "value": 5000}}],
     "after": ["material_request"]},
    {"code": "new_supplier", "category": "purchasing", "label": _l("New supplier", "新供应商引入"), "numbering": "NS",
     "relates": _l("ISO 9001 8.4: evaluated before it is approved", "ISO 9001 8.4：评价后才能进合格名录"),
     "fields": [_f("name", "Supplier name", "供应商名称", required=True), _f("supplies", "What they supply", "供应内容",
                                                                        "long_text", required=True),
                _f("risk", "Risk", "风险", "choice", required=True, options=["low", "medium", "high"]),
                _f("evidence", "Evidence (certificates, audit, samples)", "依据（证书、审核、样品）", "attachment")],
     "steps": [_step("buyer", "Purchasing", "采购", [{"role": "purchasing"}]),
               _step("qa", "Quality", "质量", [{"role": "quality"}], sign=True)]},
    # ---------------------------------------------------------------- sales
    {"code": "contract_review", "category": "sales", "label": _l("Contract / order review", "合同 / 订单评审"),
     "numbering": "CR", "relates": _l("ISO 9001 8.2.3: review of the customer's requirements",
                                      "ISO 9001 8.2.3：顾客要求评审"),
     "fields": [_f("customer", "Customer", "客户", "customer", required=True),
                _f("order", "Order or contract number", "订单或合同号", required=True),
                _f("requirements", "Requirements, delivery and special terms", "要求、交期和特殊条款", "long_text",
                   required=True), _f("amount", "Amount", "金额", "money", min=0)],
     "steps": [{"parallel": [[_step("ops", "Operations", "生产运营", [{"role": "ops_manager"}])],
                             [_step("qa", "Quality", "质量", [{"role": "quality"}])]]},
               _step("sales", "Sales", "销售", [{"role": "sales"}])]},
    {"code": "quote_approval", "category": "sales", "label": _l("Quote approval", "报价审批"), "numbering": "QT",
     "fields": [_f("customer", "Customer", "客户", "customer", required=True),
                _f("amount", "Quoted amount", "报价金额", "money", required=True, min=0),
                _f("margin", "Margin %", "毛利率 %", "number", required=True),
                _f("notes", "Notes", "说明", "long_text")],
     "steps": [MANAGER, {**OWNER_SIGN, "when": {"field": "margin", "op": "<", "value": 15}}]},
    {"code": "sample_request", "category": "sales", "label": _l("Sample request", "样品申请"), "numbering": "SR",
     "fields": [_f("customer", "Customer", "客户", "customer", required=True),
                _f("lines", "Samples", "样品", "table", required=True,
                   columns=[{"key": "item", "label": _l("Item", "物料"), "type": "item"},
                            {"key": "qty", "label": _l("Quantity", "数量"), "type": "number"}]),
                _f("needed_by", "Needed by", "需要日期", "date")],
     "steps": [MANAGER, _step("ops", "Operations", "生产运营", [{"role": "ops_manager"}])]},
    # ---------------------------------------------------------------- finance (amounts recorded and approved only)
    {"code": "expense_claim", "category": "finance", "label": _l("Expense claim", "费用报销"), "numbering": "EX",
     "relates": _l("Recorded and approved here; booked in the accounting system", "这里只记录与审批，记账在财务系统"),
     "fields": [_f("lines", "Expenses", "费用明细", "table", required=True,
                   columns=[{"key": "date", "label": _l("Date", "日期"), "type": "date"},
                            {"key": "what", "label": _l("What", "内容"), "type": "text"},
                            {"key": "amount", "label": _l("Amount", "金额"), "type": "money"}]),
                _f("amount", "Total", "合计", "money", required=True, min=0),
                _f("receipts", "Receipts", "票据", "attachment")],
     "steps": [MANAGER, {**OWNER_SIGN, "when": {"field": "amount", "op": ">", "value": 1000}}]},
    {"code": "payment_request", "category": "finance", "label": _l("Payment request", "付款申请"), "numbering": "PY",
     "fields": [_f("payee", "Pay to", "收款方", required=True),
                _f("amount", "Amount", "金额", "money", required=True, min=0),
                _f("reason", "For", "用途", "long_text", required=True),
                _f("invoice", "Invoice", "发票", "attachment")],
     "steps": [HEAD, OWNER_SIGN]},
    {"code": "cash_advance", "category": "finance", "label": _l("Cash advance", "借款"), "numbering": "AD",
     "fields": [_f("amount", "Amount", "金额", "money", required=True, min=0),
                _f("reason", "For", "用途", "long_text", required=True),
                _f("repay_by", "Repay or account by", "还款或报销日期", "date", required=True)],
     "steps": [MANAGER, OWNER_SIGN]},
    # ---------------------------------------------------------------- people
    {"code": "leave", "category": "people", "label": _l("Leave request", "请假"), "numbering": "LV",
     "fields": [_f("kind", "Kind", "类别", "choice", required=True, options=["annual", "sick", "personal", "other"]),
                _f("from", "From", "开始", "date", required=True), _f("to", "To", "结束", "date", required=True),
                _f("days", "Days", "天数", "number", required=True, min=0.5), _f("why", "Reason", "事由", "long_text")],
     "steps": [MANAGER, {**HEAD, "when": {"field": "days", "op": ">", "value": 3}}]},
    {"code": "overtime", "category": "people", "label": _l("Overtime", "加班"), "numbering": "OT",
     "fields": [_f("date", "Date", "日期", "date", required=True), _f("hours", "Hours", "小时", "number", required=True,
                                                                  min=0.5),
                _f("why", "Reason", "事由", "long_text", required=True)],
     "steps": [MANAGER]},
    {"code": "business_trip", "category": "people", "label": _l("Business trip", "出差"), "numbering": "BT",
     "fields": [_f("where", "Where", "地点", required=True), _f("from", "From", "开始", "date", required=True),
                _f("to", "To", "结束", "date", required=True), _f("why", "Purpose", "目的", "long_text", required=True),
                _f("budget", "Budget", "预算", "money", min=0)],
     "steps": [MANAGER, {**OWNER_SIGN, "when": {"field": "budget", "op": ">", "value": 3000}}]},
    {"code": "onboarding", "category": "people", "label": _l("New starter", "入职"), "numbering": "ON",
     "relates": _l("Training on the documents of their role follows (17d)", "入职后按岗位生成文件培训（17d）"),
     "fields": [_f("name", "Name", "姓名", required=True), _f("email", "Work email", "工作邮箱", required=True),
                _f("department", "Department", "部门", "department", required=True),
                _f("start", "Start date", "入职日期", "date", required=True),
                _f("role", "Job", "岗位", required=True)],
     "steps": [HEAD, _step("owner", "Owner", "Owner", [{"role": "owner"}])]},
    {"code": "offboarding", "category": "people", "label": _l("Leaver handover", "离职交接"), "numbering": "OF",
     "fields": [_f("leaver", "Who leaves", "离职人", "person", required=True),
                _f("last_day", "Last day", "最后工作日", "date", required=True),
                _f("handover_to", "Hands over to", "交接给", "person", required=True),
                _f("items", "What is handed over", "交接内容", "table", required=True,
                   columns=[{"key": "what", "label": _l("What", "内容"), "type": "text"},
                            {"key": "status", "label": _l("Status", "状态"), "type": "text"}])],
     "steps": [_step("taker", "Takes over", "接手人", [{"field": "handover_to"}]), HEAD]},
    # ---------------------------------------------------------------- office
    {"code": "seal_use", "category": "office", "label": _l("Use of the company seal", "用印"), "numbering": "SE",
     "fields": [_f("document", "Document", "文件", required=True), _f("copies", "Copies", "份数", "number",
                                                                  required=True, min=1),
                _f("why", "Purpose", "用途", "long_text", required=True), _f("file", "File", "附件", "attachment")],
     "steps": [HEAD, OWNER_SIGN]},
    {"code": "document_borrow", "category": "office", "label": _l("Borrow a controlled document", "受控文件借阅"),
     "numbering": "DB", "relates": _l("Controlled documents: who had which copy (14)", "受控文件借阅留痕（14）"),
     "fields": [_f("document", "Document number and revision", "文件编号和版次", required=True),
                _f("why", "Purpose", "用途", "long_text", required=True),
                _f("return_by", "Return by", "归还日期", "date", required=True)],
     "steps": [_step("qa", "Document control", "文控", [{"role": "quality"}])]},
    {"code": "visitor", "category": "office", "label": _l("Visitor", "来访登记"), "numbering": "VI",
     "fields": [_f("visitor", "Visitor and company", "来访人和单位", required=True),
                _f("date", "Date", "日期", "date", required=True), _f("host", "Host", "接待人", "person",
                                                                    required=True),
                _f("areas", "Areas visited", "参观区域", "long_text")],
     "steps": [_step("host", "Host", "接待人", [{"field": "host"}])]},
    {"code": "booking", "category": "office", "label": _l("Room or vehicle booking", "会议室与车辆预约"),
     "numbering": "BK",
     "fields": [_f("what", "Room or vehicle", "会议室或车辆", required=True),
                _f("date", "Date", "日期", "date", required=True), _f("time", "Time", "时间", required=True),
                _f("why", "Purpose", "用途")],
     "steps": [MANAGER]},
    # ---------------------------------------------------------------- equipment
    {"code": "repair_request", "category": "equipment", "label": _l("Repair request", "维修申请"), "numbering": "RR",
     "fields": [_f("equipment", "Equipment", "设备", required=True),
                _f("fault", "Fault", "故障", "long_text", required=True),
                _f("stopped", "Production stopped", "是否停产", "choice", required=True, options=["no", "yes"])],
     "steps": [_step("ops", "Operations", "生产运营", [{"role": "ops_manager"}])],
     "cc": [{"role": "engineering"}]},
    {"code": "maintenance_plan", "category": "equipment", "label": _l("Maintenance plan", "保养计划"),
     "numbering": "MP", "relates": _l("Gauges go to calibration (17f)", "量具送校与校准（17f）"),
     "fields": [_f("period", "Period", "期间", required=True),
                _f("lines", "Equipment and work", "设备与保养内容", "table", required=True,
                   columns=[{"key": "equipment", "label": _l("Equipment", "设备"), "type": "text"},
                            {"key": "work", "label": _l("Work", "内容"), "type": "text"},
                            {"key": "due", "label": _l("Due", "日期"), "type": "date"}])],
     "steps": [_step("ops", "Operations", "生产运营", [{"role": "ops_manager"}])]},
    {"code": "downtime_report", "category": "equipment", "label": _l("Downtime report", "停机报告"), "numbering": "DT",
     "fields": [_f("equipment", "Equipment", "设备", required=True),
                _f("start", "Stopped", "停机时间", required=True), _f("end", "Restarted", "恢复时间"),
                _f("minutes", "Minutes down", "停机分钟", "number", min=0),
                _f("cause", "Cause", "原因", "long_text", required=True)],
     "steps": [_step("ops", "Operations", "生产运营", [{"role": "ops_manager"}])], "cc": [{"role": "quality"}]},
    # ---------------------------------------------------------------- working together
    {"code": "announcement", "category": "together", "label": _l("Announcement", "通知公告"), "numbering": "AN",
     "relates": _l("Everyone gets a copy and confirms they read it", "全员抄送并确认已读"),
     "fields": [_f("title", "Title", "标题", required=True), _f("text", "Text", "正文", "long_text", required=True),
                _f("file", "Attachment", "附件", "attachment")],
     "steps": [HEAD], "cc": [{"everyone": True}]},
    {"code": "meeting_minutes", "category": "together", "label": _l("Meeting minutes", "会议纪要"), "numbering": "MM",
     "relates": _l("Each action can become a tracked task", "行动项可转为督办任务"),
     "fields": [_f("meeting", "Meeting", "会议", required=True), _f("date", "Date", "日期", "date", required=True),
                _f("present", "Present", "参加人", "long_text"),
                _f("notes", "Decisions and notes", "决议与记录", "long_text", required=True),
                _f("actions", "Actions", "行动项", "table",
                   columns=[{"key": "task", "label": _l("Action", "行动项"), "type": "text"},
                            {"key": "owner", "label": _l("Owner (email)", "负责人（邮箱）"), "type": "text"},
                            {"key": "due", "label": _l("Due", "完成日期"), "type": "date"}])],
     "steps": [MANAGER], "after": ["tasks"]},
    {"code": "task", "category": "together", "label": _l("Task", "督办任务"), "numbering": "TK",
     "fields": [_f("task", "Task", "任务", "long_text", required=True),
                _f("owner", "Owner", "负责人", "person", required=True), _f("due", "Due", "完成日期", "date"),
                _f("source", "From", "来源")],
     "steps": [_step("done", "Done", "完成", [{"field": "owner"}], due_field="due")]},
]

CATEGORIES = {"purchasing": _l("Purchasing", "采购"), "sales": _l("Sales", "销售"), "finance": _l("Finance", "财务"),
              "people": _l("People", "人事"), "office": _l("Office", "行政"), "equipment": _l("Equipment", "设备"),
              "together": _l("Working together", "协同")}
_NOT_CONFIG = ("category", "relates")


def localize(v, lang: str):
    """Pick the company's language from every {"en": ..., "zh": ...} in a template."""
    if isinstance(v, dict):
        if set(v) == {"en", "zh"}:
            return v.get(lang) or v["en"]
        return {k: localize(x, lang) for k, x in v.items()}
    if isinstance(v, list):
        return [localize(x, lang) for x in v]
    return v


def listing(lang: str) -> list[dict]:
    return [{"code": t["code"], "label": localize(t["label"], lang), "category": t["category"],
             "category_label": localize(CATEGORIES[t["category"]], lang),
             "relates": localize(t.get("relates"), lang) if t.get("relates") else ""} for t in TEMPLATES]


def config(code: str, lang: str) -> dict:
    t = next((x for x in TEMPLATES if x["code"] == code), None)
    if t is None:
        raise KeyError(code)
    return localize({k: copy.deepcopy(v) for k, v in t.items() if k not in _NOT_CONFIG}, lang)

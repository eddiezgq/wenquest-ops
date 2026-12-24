"""Judgement and record code must not use AI or the network (ADR-0010, after dee-qms gate-isolation).

Module-level check of direct imports: quality records, automatic NCRs, supplier facts, SPC, metrics, anomaly rules,
root causes, incoming inspection and sampling (17b), and the document library's records, quote check, text extraction
and file store decide or record things; the AI layer and network libraries stay out of them.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "wqops"
DECISION = ["hub/quality/records.py", "hub/quality/auto.py", "hub/quality/incoming.py", "hub/quality/spc.py",
            "hub/ont/metrics.py", "hub/ont/anomaly.py", "hub/ont/chain.py",
            "hub/docs/library.py", "hub/docs/classify.py", "hub/docs/extract.py", "hub/docs/store.py",
            "hub/docs/checks.py", "hub/docs/formats.py", "hub/docs/training.py", "hub/docs/sets.py",
            "hub/docs/access.py", "hub/docs/lists.py",
            "hub/docs/ledger.py", "hub/docs/ledgers.py",
            "hub/docs/erp_rows.py",
            "hub/udi_rules.py", "hub/udi.py",
            "hub/quality/workflow.py",
            "hub/quality/workflow_admin.py", "hub/quality/workflow_proposals.py",
            "hub/system/rules.py", "hub/system/qms.py", "hub/system/registers.py", "hub/system/gaps.py",
            "hub/system/from_manual.py",
            "hub/system/setup.py", "hub/quality/sampling.py", "hub/quality/iqc.py", "hub/quality/layers.py",
            "hub/quality/layer_rules.py", "hub/quality/ncr_lines.py", "hub/quality/iqc_spec.py", "hub/quality/logs.py",
            "hub/quality/env_rules.py", "hub/quality/environment.py", "hub/quality/env_mail.py",
            "hub/quality/approval.py", "hub/quality/asl.py", "hub/docs/control.py", "hub/docs/adoption.py",
            "hub/docs/approvals.py", "hub/docs/requests.py", "hub/docs/folders.py",
            "hub/quality/complaint_rules.py", "hub/quality/complaints.py",
            "hub/quality/capa_plan.py", "hub/quality/scar_rules.py", "hub/quality/scars.py",
            "hub/quality/sample_rules.py", "hub/quality/samples.py", "hub/quality/first_lot.py",
            "hub/quality/cal_rules.py", "hub/quality/calibration.py",
            "hub/quality/change_rules.py", "hub/quality/change_control.py",
            "hub/quality/risk_rules.py", "hub/quality/risk.py",
            "hub/quality/prod_rules.py", "hub/quality/production.py",
            "hub/quality/trace_rules.py", "hub/quality/lots_bought.py",
            "hub/ont/quality_home.py", "hub/quality/trace.py", "hub/quality/recall.py",
            "hub/ont/overview_rules.py", "hub/ont/overview.py",
            "hub/quality/review_rules.py", "hub/quality/review.py",
            "hub/quality/meas_rules.py", "hub/quality/measurements.py", "hub/integration.py",
            "hub/quality/tools_rules.py", "hub/quality/tools.py",
            "hub/quality/causes_rules.py", "hub/quality/causes.py",
            "hub/quality/fmea_rules.py", "hub/quality/fmea.py",
            "hub/quality/flow_rules.py", "hub/quality/flow.py",
            "hub/quality/char_rules.py", "hub/quality/char_lists.py", "hub/quality/fai.py",
            "hub/quality/revision_gate.py", "hub/quality/genealogy.py", "hub/quality/containment.py",
            "hub/quality/work_reports.py", "hub/quality/control_plan_rules.py", "hub/quality/control_plans.py",
            "hub/quality/writeback.py", "hub/mcp.py", "hub/quality/qif.py",
            "hub/quality/curve_rules.py", "hub/quality/process_data.py",
            "hub/forms/engine.py", "hub/forms/service.py", "hub/forms/center.py", "hub/forms/setup.py",
            "hub/notices.py",
            "hub/quality/skiplot.py", "hub/quality/coa.py",
            "hub/quote_rules.py", "hub/quotes.py",
            "hub/schedule_rules.py", "hub/schedule.py",
            "hub/quality/cam_rules.py", "hub/quality/cam_programs.py", "hub/quality/cam_ops.py",
            "hub/quality/cam_offsets.py", "hub/quality/first_piece.py",
            "hub/quality/probe.py"]
FORBIDDEN = {"openai", "anthropic", "requests", "httpx", "urllib", "urllib3", "aiohttp", "socket", "http",
             "langchain", "litellm", "boto3"}


def imports(path: Path) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out += [(node.lineno, f"{node.module}.{a.name}") for a in node.names]
    return out


def test_decision_modules_use_no_ai_or_network():
    bad = []
    for rel in DECISION:
        for line, name in imports(ROOT / rel):
            if name.startswith("wqops.hub.ai") or name.split(".")[0] in FORBIDDEN or name.startswith("wqops.erp."):
                bad.append(f"{rel}:{line} imports {name}")
    assert bad == []


def test_the_check_catches_offenders(tmp_path):
    p = tmp_path / "x.py"
    p.write_text("import httpx\nfrom wqops.hub.ai import agent\nfrom wqops.hub.ont import metrics\n")
    names = [n for _, n in imports(p)]
    assert names == ["httpx", "wqops.hub.ai.agent", "wqops.hub.ont.metrics"]

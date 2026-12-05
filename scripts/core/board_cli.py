"""Unified command-line transport for host reviewers and reusable batch planning."""
from pathlib import Path
from gaokao import read_json, require
from forecast_store import write_new
from subjects import SUBJECTS
from core import batch_planner, review_board


def arguments(sub):
    from core.expert_audit import DEFAULT_DPI

    for command in ("export","record","adjudicate"):
        p=sub.add_parser("expert-audit-"+command)
        p.add_argument("folder",type=Path)
        p.add_argument("target",type=Path)
        if command!="adjudicate":
            p.add_argument("--round",type=int,choices=(1,2),required=True)
        if command=="export":
            p.add_argument("--dpi", type=int, choices=range(150,301), default=DEFAULT_DPI,
                           metavar="150–300", help=f"各页图像的 DPI（默认 {DEFAULT_DPI}）")
        if command=="record":
            p.add_argument("--report",type=Path)
    p=sub.add_parser("batch-plan")
    p.add_argument("subject",choices=SUBJECTS); p.add_argument("output",type=Path)
    p.add_argument("--count",type=int,required=True); p.add_argument("--pool",type=Path)
    p.add_argument("--region",default="河南"); p.add_argument("--series")
    p=sub.add_parser("batch-run")
    p.add_argument("plan",type=Path); p.add_argument("year",type=int); p.add_argument("context",type=Path); p.add_argument("job",type=Path)
    p=sub.add_parser("batch-check")
    p.add_argument("plan",type=Path); p.add_argument("candidates",type=Path,nargs="+")
    p.add_argument("--output",type=Path,required=True)
    p=sub.add_parser("export-external-review",help="离线导出版本绑定的学生卷和外部盲审模板")
    p.add_argument("folder",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--year",type=int,help="仅供未登记年份的历史试卷")
    p=sub.add_parser("import-external-review",help="登记外审缺陷并指派下一轮返工题位")
    p.add_argument("folder",type=Path)
    p.add_argument("reply",type=Path)
    p=sub.add_parser("run-external-review",help="调用 xAI Grok 或 OpenAI Responses API 执行版本绑定的外部盲审（支持 --dry-run）")
    p.add_argument("packet",type=Path,help="export-external-review 导出的盲审目录")
    p.add_argument("output",type=Path,help="外审回执 JSON 输出路径")
    p.add_argument("--provider",choices=("xai","openai"),default="xai")
    p.add_argument("--model",help="外部盲审模型（xai 默认 grok-4.7）")
    p.add_argument("--base-url",help="可选，覆盖默认 https API 地址（如 https://us.api.x.ai/v1）")
    p.add_argument("--import-to",type=Path,help="可选，回执校验通过后自动导入目标试卷目录")
    p.add_argument("--timeout",type=int,default=120)
    p.add_argument("--max-output-tokens",type=int,default=12000)
    p.add_argument("--dry-run",action="store_true",help="仅校验盲审包隔离性与请求载荷，不发起网络调用")
    for name in ("exam-qa","board-packet","board-score","board-cycle"):
        p=sub.add_parser(name)
        p.add_argument("folder",type=Path)
        if name=="board-packet":
            p.add_argument("role",choices=review_board.ROLES); p.add_argument("output",type=Path)
        elif name=="board-cycle":
            p.add_argument("inbox",type=Path); p.add_argument("--previous",type=Path)
            p.add_argument("--repair-slot",type=int,action="append",default=[])
        elif name=="board-score":
            p.add_argument("reports",type=Path,nargs="*"); p.add_argument("--previous",type=Path)
            p.add_argument("--repair-slot",type=int,action="append",default=[])
        else:
            p.add_argument("--output",type=Path)


def run(root,a):
    if a.command.startswith("expert-audit-"):
        from core import expert_audit
        if a.command=="expert-audit-export":
            return expert_audit.export(root,a.folder,a.target,a.round,dpi=a.dpi)
        if a.command=="expert-audit-record":
            return expert_audit.record(root,a.folder,a.round,read_json(a.target),a.report)
        return expert_audit.adjudicate(root,a.folder,read_json(a.target))
    if a.command=="batch-plan":
        result=batch_planner.plan(a.subject,a.count,read_json(a.pool) if a.pool else None)
        if a.region and a.region != "河南":
            result["region"] = a.region
        if a.series:
            result["series"] = a.series
        write_new(a.output,result)
    elif a.command=="batch-run":
        from core.batch_runner import run as produce
        from gaokao_platform import main
        result=produce(root,a.plan,a.year,a.context,a.job,main)
    elif a.command=="batch-check":
        result=batch_planner.check(read_json(a.plan),[read_json(p) for p in a.candidates])
        write_new(a.output,result)
    elif a.command=="board-packet":
        result=review_board.export_blind(root,a.folder,a.role,a.output)
    elif a.command=="board-cycle":
        from core.board_cycle import cycle
        result=cycle(root,a.folder,a.inbox,a.previous,a.repair_slot)
    elif a.command=="board-score":
        result=review_board.record(root,a.folder,[read_json(p) for p in a.reports],a.previous,a.repair_slot)
        if result["protocol"] == review_board.VERSION:
            result=review_board.decision_view(result)
    elif a.command=="export-external-review":
        from core.external_review import export

        result=export(root,a.folder,a.output,year=a.year)
    elif a.command=="import-external-review":
        from core.external_review import import_reply

        result=import_reply(root,a.folder,read_json(a.reply))
    elif a.command=="run-external-review":
        from core.external_review_api import run_review

        result=run_review(
            root,
            a.packet,
            a.output,
            provider=a.provider,
            model=a.model,
            base_url=a.base_url,
            dry_run=a.dry_run,
            import_to=a.import_to,
            timeout=a.timeout,
            max_output_tokens=a.max_output_tokens,
        )
    else:
        result=review_board.evidence(root,a.folder,recheck_legacy_policy=True,enforce_release=True)["preflight"]
        if a.output:write_new(a.output,result)
    return result


def batch_binding(subject, candidate_path, plan_path, paths, slot):
    from analysis_db import fingerprint
    plan=read_json(plan_path)
    require(plan["subject"]==subject and slot is not None and 1<=slot<=len(paths)
            and paths[slot-1].resolve()==candidate_path.resolve(),"批次、题本及卷序不匹配")
    require(subject != "physics" or plan.get("physics_corridor"),
            "物理批次须重新规划各卷独立的分值走廊")
    result=batch_planner.check(plan,[read_json(p) for p in paths])
    require(result["passed"],"跨卷碰撞，退回重配："+str(result["issues"]))
    return {"batch_check":result,"slot":slot,"plan_sha256":fingerprint(plan)}

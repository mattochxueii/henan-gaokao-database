"""Unified Gaokao entry point. Math keeps its existing production workflow."""

import argparse
import os
from pathlib import Path
import sys

import bootstrap  # noqa: F401
from core.catalog import import_selective, query, rebuild, science_evidence, use
from core.science_forecast import forecast, score
from core.science_workflow import adjudicate, plan, prepare, publish
from core import board_cli, exam_policy, language_workflow, national_ops, paper_intake
from forecast_store import write_new
from gaokao import ROOT, dumps, read_json
from subjects import HUMANITIES, SCIENCES, SELECTIVES, SUBJECT_GROUPS, SUBJECTS


def main(argv=None):
    host_session=(os.environ.get("GAOKAO_SESSION_ID") or os.environ.get("CODEX_THREAD_ID") or os.environ.get("GROK_SESSION_ID") or os.environ.get("GROK_THREAD_ID")) if argv is None else None
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=ROOT)
    sub = parser.add_subparsers(dest="command",required=True)
    board_cli.arguments(sub)
    sub.add_parser("subjects")
    dna_cmd = sub.add_parser("dna")
    dna_cmd.add_argument("subject", choices=paper_intake.PAPER_SUBJECTS)
    dna_cmd.add_argument("--region")
    dna_cmd.add_argument("--series")
    context = sub.add_parser("authoring-context", help="读取命题画像和目标卷系近年真题")
    context.add_argument("subject",choices=paper_intake.PAPER_SUBJECTS)
    context.add_argument("--region",default="河南")
    context.add_argument("--series")
    context.add_argument("--topic")
    context.add_argument("--source-id")
    context.add_argument("--limit",type=int,default=12)
    context.add_argument("--output",type=Path,required=True)
    for action in ("assemble","train","topic-paper"):
        worksheet=sub.add_parser(action)
        worksheet.add_argument("subject",choices=paper_intake.PAPER_SUBJECTS)
        worksheet.add_argument("output",type=Path)
        worksheet.add_argument("--year",type=int)
        worksheet.add_argument("--year-from", type=int)
        worksheet.add_argument("--year-to", type=int)
        worksheet.add_argument("--include-out-of-syllabus", action="store_true")
        worksheet.add_argument("--deduplicate", action=argparse.BooleanOptionalAction, default=True)
        worksheet.add_argument("--index", type=Path, help="从已重建的 SQLite 快照选题")
        worksheet.add_argument("--mix")
        worksheet.add_argument("--preset", choices=("standard-topic",))
        worksheet.add_argument("--sort", choices=("difficulty","year_desc","year_asc"), default="difficulty")
        worksheet.add_argument("--layout-mode", choices=("practice","exam"), default="practice")
        worksheet.add_argument("--region")
        worksheet.add_argument("--series")
        worksheet.add_argument("--kind")
        worksheet.add_argument("--topic",required=action!="assemble")
        worksheet.add_argument("--question-id",action="append",default=[])
        worksheet.add_argument("--paper-id",help="只从这份真题抽题")
        worksheet.add_argument("--limit",type=int,default=6)
        worksheet.add_argument("--adaptation",action="store_true")
        worksheet.add_argument("--title")
        worksheet.add_argument("--minutes",type=int,default=None if action == "topic-paper" else 30)
    adapt=sub.add_parser("adapt")
    adapt.add_argument("subject",choices=paper_intake.PAPER_SUBJECTS)
    adapt.add_argument("candidate",type=Path)
    adapt.add_argument("output",type=Path)
    simulate=sub.add_parser("simulate",help="使用绑定近期真题和DNA的原创候选生成整卷")
    simulate.add_argument("subject",choices=paper_intake.PAPER_SUBJECTS)
    simulate.add_argument("year",type=int)
    simulate.add_argument("candidate",type=Path)
    simulate.add_argument("output",type=Path)
    simulate.add_argument("--context",required=True,type=Path)
    simulate.add_argument("--region")
    simulate.add_argument("--series")
    simulate.add_argument("--layout-mode", choices=("practice","exam"), default="practice")
    simulate.add_argument("--session",type=Path,help="持久化本轮唯一学科与试卷 ID；修订沿用同一文件")
    simulate.add_argument("--batch-plan",type=Path)
    simulate.add_argument("--batch-candidates",type=Path,nargs="+")
    simulate.add_argument("--slot",type=int)
    trend = sub.add_parser("trend-pack", help="按冻结研判制作独立的数学专题审阅稿")
    trend.add_argument("candidate", type=Path)
    trend.add_argument("output", type=Path)
    trend.add_argument("--context", required=True, type=Path)
    trend.add_argument("--layout-mode", choices=("practice","exam"), default="practice")
    audit=sub.add_parser("quality-audit", help="审查当前学生 PDF 的逐题命题质量")
    audit.add_argument("input",type=Path)
    audit.add_argument("evidence",type=Path)
    audit.add_argument("--blind-review",type=Path)
    audit.add_argument("--previous-rejection",type=Path)
    listen=sub.add_parser("attach-listening")
    listen.add_argument("paper_id")
    listen.add_argument("packet",type=Path)
    policy = sub.add_parser("exam-policy", help="查看地区、年份、卷系对应的政策与来源")
    policy.add_argument("subject",choices=SUBJECTS)
    policy.add_argument("year",type=int)
    policy.add_argument("--region",default="河南")
    policy.add_argument("--series")
    merge = sub.add_parser("merge-sections",help="校验并合并语文或英语的三个创作片段")
    merge.add_argument("subject",choices=language_workflow.LANGUAGES)
    merge.add_argument("year",type=int)
    merge.add_argument("output",type=Path)
    merge.add_argument("parts",type=Path,nargs=3)
    merge.add_argument("--context",type=Path,required=True)
    merge.add_argument("--region",default="河南")
    merge.add_argument("--series")
    check=sub.add_parser("workbook-review")
    check.add_argument("output",type=Path)
    check.add_argument("review",type=Path)
    docx = sub.add_parser("docx")
    docx.add_argument("markdown", type=Path)
    docx.add_argument("output", type=Path)
    english_score = sub.add_parser("english-score")
    english_score.add_argument("written", type=float)
    english_score.add_argument("--year",type=int,default=2026)
    english_score.add_argument("--listening",type=float)
    sub.add_parser("math").add_argument("args",nargs=argparse.REMAINDER)
    index = sub.add_parser("index")
    index.add_argument("--include-archive", action=argparse.BooleanOptionalAction, default=True)
    index.add_argument("output",type=Path)
    sub.add_parser("import").add_argument("bundle",type=Path)
    electronic = sub.add_parser("import-electronic", help="从 JSON 或 Markdown 批量导入电子版试卷")
    electronic.add_argument("input", type=Path, help="含卷型和题目元数据的 JSON")
    electronic.add_argument("--markdown", type=Path, help="可选，含逐题题干与答案的 Markdown")
    electronic.add_argument("--images", type=Path, help="实质题图和可选官方原页的本地目录")
    electronic.add_argument("--archive", action="store_true")
    electronic.add_argument("--allow-pre-cutoff", action="store_true")
    electronic.add_argument("--track", action="store_true", help="写入 Git 跟踪的私有教研目录")
    batch_imp = sub.add_parser("import-batch", help="按清单批量校验并导入多份电子版真题")
    batch_imp.add_argument("manifest", type=Path, help="含待导入试卷清单的 JSON")
    batch_imp.add_argument("--track", action="store_true", help="写入 Git 跟踪的私有教研目录")
    batch_imp.add_argument("--dry-run", action="store_true", help="隔离干跑，仅输出逐卷校验报表，不写入目标库")
    cov = sub.add_parser("coverage", help="输出全国 31 省 × 9 科入库覆盖率与登记缺口审计报表")
    cov.add_argument("--include-archive", action="store_true")
    cov.add_argument("--subject", choices=SUBJECTS)
    cov.add_argument("--region")
    cov.add_argument("--year", type=int)
    cov.add_argument("--series")
    research = sub.add_parser("research")
    research.add_argument("subject",choices=SUBJECTS)
    research.add_argument("--include-archive", action="store_true")
    research.add_argument("--year",type=int)
    research.add_argument("--adaptation",action="store_true",help="仅查适应性演练")
    research.add_argument("--region")
    research.add_argument("--series")
    research.add_argument("--topic")
    research.add_argument("--limit",type=int,default=10)
    research.add_argument("--verified-only",action="store_true")
    research.add_argument("--official-only",action="store_true",help="只返回已绑定官方原页图像的版本")
    research.add_argument("--strict",action="store_true",help="化学题的跨来源与解答双复核子集")
    research.add_argument("--include-incomplete",action="store_true",help="显示明文档案中的缺图、缺答及隔离题")
    for subject in ("physics", "chemistry"):
        evidence = sub.add_parser(f"{subject}-index", help=f"{SUBJECTS[subject]}逐题证据")
        evidence.add_argument("year",type=int)
        evidence.add_argument("--number",type=int)
        evidence.add_argument("--region",default="河南")
    mapping = sub.add_parser("exam")
    mapping.add_argument("subject",choices=SUBJECTS)
    mapping.add_argument("year",type=int)
    mapping.add_argument("--region",default="河南")
    mapping.add_argument("--series")
    for command in ("plan","generate","forecast"):
        p = sub.add_parser(command)
        choices = (*SELECTIVES, *language_workflow.LANGUAGES) if command != "forecast" else SELECTIVES
        p.add_argument("subject", choices=(*choices, "math") if command == "plan" else choices)
        p.add_argument("year",type=int)
        p.add_argument("--region",default="河南")
        if command=="forecast":
            p.add_argument("--cutoff",required=True)
            p.add_argument("--evidence",type=Path)
            p.add_argument("--freeze",type=Path)
        else:
            p.add_argument("--series")
            p.add_argument("--mode",choices=("standard","targeted"),default="targeted")
            p.add_argument("--topic",action="append",default=[])
            if command=="generate":
                p.add_argument("candidates",type=Path)
                p.add_argument("output",type=Path)
                p.add_argument("--context",type=Path)
                p.add_argument("--layout-mode", choices=("practice","exam"), default="practice")
    for command in ("review","publish","score"):
        p = sub.add_parser(command)
        p.add_argument("input",type=Path)
        p.add_argument("evidence",type=Path)
        if command=="review":
            p.add_argument("--revise",action="store_true")
            p.add_argument("--decisions",type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    command = args.command
    try:
        if command.startswith("expert-audit-") or command in ("batch-plan","batch-run","batch-check","exam-qa","board-packet","board-score","board-cycle",
                       "export-external-review","import-external-review","run-external-review"):
            result=board_cli.run(root,args)
            print(dumps(result))
            return int(result.get("passed") is False or result.get("status",result.get("state")) in ("returned","rejected"))
        if command=="math":
            from subjects.math import run
            return run(root,args.args)
        if command=="subjects":
            result = [
                {"id": k, "label": SUBJECTS[k], "group": group, "status": "active"}
                for group, members in SUBJECT_GROUPS.items()
                for k in members
            ]
        elif command=="coverage":
            result = national_ops.coverage(root, subject=args.subject, region=args.region,
                                           year=args.year, series=args.series, include_archive=args.include_archive)
        elif command=="import-batch":
            result = national_ops.import_batch(root, args.manifest, track=args.track, dry_run=args.dry_run)
            print(dumps(result))
            return int(result["failed"] > 0)
        elif command in ("authoring-context","assemble","train","topic-paper","adapt","workbook-review"):
            from core import practice_workbook
            from storage import atomic_json
            if command=="authoring-context":
                result=practice_workbook.authoring_context(root,args.subject,topic=args.topic,
                                                          source_id=args.source_id,limit=args.limit,
                                                          region=args.region,series=args.series)
                atomic_json(args.output,result)
                result={"output":str(args.output),"reference_count":len(result["references"]),"dna_sha256":result["dna_sha256"]}
            elif command=="adapt":
                result=practice_workbook.adaptive_workbook(root,args.subject,read_json(args.candidate),args.output,
                                                           args.candidate.parent)
            elif command=="workbook-review":
                result=practice_workbook.review_workbook(args.output,read_json(args.review))
            else:
                from core.topic_assembly import select
                chosen, audit=select(root,args.subject,year=args.year,region=args.region,series=args.series,
                                                  kind=args.kind,topic=args.topic,
                                                  question_ids=args.question_id,limit=args.limit,adaptation=args.adaptation,
                                                  paper_id=args.paper_id, index=args.index, mix=args.mix, preset=args.preset,
                                                  year_from=args.year_from, year_to=args.year_to, sort=args.sort,
                                                  deduplicate=args.deduplicate, include_out_of_syllabus=args.include_out_of_syllabus)
                result=practice_workbook.render_archive(root,args.subject,chosen,args.output,
                    title=args.title or SUBJECTS[args.subject]+(f" · {args.topic}专项" if args.topic else " · 历年真题练习"),
                    minutes=args.minutes,layout_mode=args.layout_mode,selection_audit=audit)
        elif command=="attach-listening":
            from core.paper_listening import attach
            result=attach(root,args.paper_id,read_json(args.packet))
        elif command=="exam-policy":
            series = args.series or exam_policy.default_series(root, args.subject, args.region)
            result=exam_policy.resolve(root,args.subject,args.year,args.region,series)
        elif command=="merge-sections":
            from core.language_sections import merge

            result=merge(root,args.subject,args.year,args.parts,args.context,args.output,
                         region=args.region,series=args.series)
        elif command=="quality-audit":
            from core.quality_audit import submit

            result=submit(args.input,read_json(args.evidence),
                          review=read_json(args.blind_review) if args.blind_review else None,
                          prior=read_json(args.previous_rejection) if args.previous_rejection else None)
            print(dumps(result))
            return 1 if result["status"] == "returned" else 0
        elif command=="trend-pack":
            from core.practice_workbook import validate_authoring_context
            from math_trends import bind_pack_positions
            from mathgen.exam_workflow import prepare as prepare_math

            candidate = read_json(args.candidate)
            reference = validate_authoring_context(root, "math", args.context, candidate)
            candidate["quality_benchmarks"] = bind_pack_positions(reference, candidate)
            result = prepare_math(root, candidate, args.output, layout_mode=args.layout_mode)
        elif command=="simulate":
            from core.practice_workbook import validate_authoring_context

            candidate=read_json(args.candidate)
            context_doc=read_json(args.context)
            target_region=args.region or context_doc.get("region") or "河南"
            quality_reference=validate_authoring_context(root,args.subject,args.context,candidate,
                                                         region=target_region,series=args.series)
            from core.review_board import VERSION as board_version
            from core.release_checks import VERSION as release_version
            target_series=args.series or quality_reference["series"]
            snapshot=exam_policy.resolve(root,args.subject,args.year,target_region,target_series)
            quality_reference={**quality_reference,"review_board":board_version,"release_rules":release_version,
                               "qa_policy":context_doc["anti_patterns"],"exam_policy":snapshot}
            from core.expert_audit import author_binding
            quality_reference.update(author_binding(candidate,host_session))
            if any((args.batch_plan,args.batch_candidates,args.slot)):
                if not all((args.batch_plan,args.batch_candidates,args.slot)):
                    raise ValueError("批量模拟须同时提供计划、整批候选和卷序")
                quality_reference["batch"]=board_cli.batch_binding(args.subject,args.candidate,args.batch_plan,args.batch_candidates,args.slot)
            else:
                from core.publication_ledger import claim

                if host_session:
                    from analysis_db import fingerprint

                    receipt=root/"work/authoring-sessions"/(fingerprint(host_session)+".json")
                else:
                    receipt=args.session or args.context.with_suffix(".session.json")
                quality_reference["session"]=claim(receipt,args.subject,candidate)
            if candidate.get("constant_observations"):
                quality_reference["constant_observations"]=candidate["constant_observations"]
            candidate={**candidate,"quality_benchmarks":quality_reference}
            if args.subject=="math":
                from math_skill import main as math_main
                return math_main(["--root",str(root),"generate","--engine","ai","--study-mode","standard",
                                  "--mode","full","--skip-pilot","--candidates",str(args.candidate),
                                  "--output",str(args.output),"--layout-mode",args.layout_mode],
                                 quality_reference=quality_reference)
            if args.subject in SELECTIVES:
                blueprint=plan(root,args.subject,target_region,args.year,"standard",series=target_series)
                result=prepare(root,blueprint,candidate,args.output,args.candidate.parent,layout_mode=args.layout_mode)
            else:
                from core.quality_audit import language_edition

                blueprint=language_workflow.plan(root,args.subject,target_region,args.year,series=target_series)
                candidate["quality_benchmarks"] = language_edition(quality_reference, blueprint["basis_year"])
                result=language_workflow.prepare(root,blueprint,candidate,args.output,layout_mode=args.layout_mode)
        elif command=="dna":
            result=paper_intake.dna(root,args.subject)
            target_series=args.series or (exam_policy.default_series(root,args.subject,args.region) if args.region else None)
            if target_series:
                result={**result,"selected_series":target_series,
                        "selected_profile":(result.get("profiles_by_series") or {}).get(target_series)}
        elif command=="docx":
            from core.language_render import export_docx
            export_docx(args.markdown,args.output)
            result={"output":str(args.output)}
        elif command=="english-score":
            result={"written":args.written,"listening":args.listening,"year":args.year,
                    "henan_score":language_workflow.henan_english_score(args.written,year=args.year,
                                                                     listening=args.listening,root=root)}
        elif command=="research" and (args.subject in language_workflow.LANGUAGES or args.subject in HUMANITIES
                                      or args.include_archive or args.series or args.adaptation or args.include_incomplete):
            if args.official_only or args.strict:
                raise ValueError("此查询通道不支持官方原页或历史理科摘要过滤")
            result=paper_intake.research(root,args.subject,year=args.year,region=args.region,series=args.series,
                                         topic=args.topic,limit=args.limit,verified_only=args.verified_only,
                                         exam_kind="adaptation_exam" if args.adaptation else "official_exam",
                                         include_incomplete=args.include_incomplete, include_archive=args.include_archive)
        elif command=="research":
            result = query(root,args.subject,year=args.year,region=args.region,topic=args.topic,
                           limit=args.limit,verified_only=args.verified_only,strict=args.strict,official_only=args.official_only)
            if args.subject=="math":
                extra=paper_intake.research(root,"math",year=args.year,region=args.region,topic=args.topic,
                                            limit=args.limit,verified_only=args.verified_only,exclude_compatible_math=True)
                by_slot={(q["paper_id"],q["number"]):q for q in [*result,*extra]}
                result=list(by_slot.values())[:args.limit]
        elif command in ("physics-index", "chemistry-index"):
            result = science_evidence(root,command.removesuffix("-index"),args.year,args.number,region=args.region)
        elif command=="exam":
            if args.subject in language_workflow.LANGUAGES:
                result = language_workflow.plan(root,args.subject,args.region,args.year,series=args.series)
            else:
                result = use(root,args.subject,args.region,args.year)
                if args.series:
                    result = [row for row in result if row["series_id"] == args.series]
        elif command=="index":
            result = rebuild(root,args.output,include_archive=args.include_archive)
        elif command=="import":
            result = import_selective(root,args.bundle)
        elif command=="import-electronic":
            from core.science_intake import import_electronic, import_plain
            doc=read_json(args.input)
            if args.archive or doc["subject"] in paper_intake.CORE:
                result = paper_intake.ingest(root,doc,args.markdown,args.images,track=args.track,
                                             archive=args.archive,allow_pre_cutoff=args.allow_pre_cutoff)
            elif args.track or doc.get("id"):
                result = import_plain(root,doc,args.markdown,args.images,track=args.track)
            else:
                result = import_electronic(root,args.input,args.markdown,args.images)
        elif command in ("plan","generate"):
            if command=="generate" and (args.subject in language_workflow.LANGUAGES or args.mode=="standard"):
                if args.context is None:
                    raise ValueError("标准卷须先读取 authoring-context，使用 simulate --context")
                invocation=["--root",str(root),"simulate",args.subject,str(args.year),
                             str(args.candidates),str(args.output),"--context",str(args.context),
                             "--region",args.region,"--layout-mode",args.layout_mode]
                if args.series:
                    invocation.extend(["--series",args.series])
                if host_session:
                    from analysis_db import fingerprint

                    invocation.extend(["--session",str(root/"work/authoring-sessions"/(fingerprint(host_session)+".json"))])
                return main(invocation)
            if args.subject == "math":
                from core.national_ops import math_plan
                result = math_plan(root, args.region, args.year, args.series, args.mode, args.topic)
            elif args.subject in language_workflow.LANGUAGES:
                result=language_workflow.plan(root,args.subject,args.region,args.year,series=args.series)
            else:
                result = plan(root,args.subject,args.region,args.year,args.mode,args.topic,series=args.series)
                if command=="generate":
                    result = prepare(root,result,read_json(args.candidates),args.output,args.candidates.parent,
                                     layout_mode=args.layout_mode)
            if command=="plan":
                from core.publication_ledger import history

                result["publication_history"]=history(root,args.subject)
        elif command=="forecast":
            result = forecast(root,args.subject,args.region,args.year,args.cutoff,
                              read_json(args.evidence) if args.evidence else None)
            if args.freeze:
                write_new(args.freeze,result)
        elif command=="score":
            result = score(read_json(args.input),read_json(args.evidence))
        else:
            packet=read_json(args.input/"blind-packet.json")
            language=packet["paper"].get("subject") in language_workflow.LANGUAGES
            handler=(language_workflow.review if language else adjudicate) if command=="review" else (
                language_workflow.publish if language else publish)
            if command=="publish":
                result=handler(args.input,read_json(args.evidence),root=root)
            else:
                result=handler(args.input,read_json(args.evidence),root=root,revise=args.revise,
                               decisions=read_json(args.decisions) if args.decisions else None)
        print(dumps(result))
        if command == "exam-qa" and not result["passed"]:
            return 1
        return 0
    except (KeyError, OSError, ValueError, TypeError) as exc:
        print("ERROR",exc,file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())

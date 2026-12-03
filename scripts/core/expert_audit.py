"""Two isolated expert readings, followed by one bound editorial revision."""
from contextlib import contextmanager
import errno
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory

from analysis_db import fingerprint
from core import review_board as board
from core.quality_audit import _paper_inputs
from forecast_store import write_new
from gaokao import ROOT, digest, read_json, require

PROMPTS = ROOT / "data/qa/expert-review-prompts"
ROUND1 = "round1-receipt.json"
ROUND2 = "round2-receipt.json"
FINAL = "adjudication.json"
SEVERITIES = ("P0","P1","P2","P3")
DEFAULT_DPI = 200


def nonempty(value):
    return isinstance(value,str) and bool(value.strip())


def _link_or_create_exclusive(src, dest):
    """Publish a staged file without replacing an existing destination."""
    try:
        os.link(src, dest)
        return
    except FileExistsError:
        raise
    except OSError as error:
        unsupported = (errno.EACCES, errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP,
                       errno.EXDEV, errno.ENOSYS)
        if (not isinstance(error, PermissionError) and error.errno not in unsupported
                and getattr(error, "winerror", None) not in (1, 50)):  # Invalid function / not supported
            raise

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with src.open("rb") as source:
        mode = stat.S_IMODE(os.fstat(source.fileno()).st_mode)
        fd = os.open(dest, flags, mode)
        try:
            with os.fdopen(fd, "wb") as target:
                shutil.copyfileobj(source, target)
        except BaseException:
            dest.unlink()
            raise


def signing_key():
    # Keep the authentication key outside papers and blind-review packets.
    path = Path(os.environ.get("GAOKAO_AUDIT_KEY", Path.home()/".gaokao/expert-audit.key"))
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        value = path.read_bytes()
    except FileNotFoundError:
        value = None
    if value is not None and len(value) == 32:
        return value

    # Different papers can initialize the same host key. The copy fallback exposes
    # its destination before all 32 bytes have been written.
    with _file_lock(path.with_name(path.name + ".lock"), blocking=True):
        if not path.exists():
            with TemporaryDirectory(dir=path.parent) as tmp:
                key = Path(tmp)/"key"
                key.write_bytes(secrets.token_bytes(32))
                key.chmod(0o600)
                try:
                    _link_or_create_exclusive(key, path)
                except FileExistsError:
                    pass
        value = path.read_bytes()
        require(len(value)==32,"本机终审签名密钥无效")
        return value


def signature(doc):
    return hmac.new(signing_key(),fingerprint(doc).encode(),sha256).hexdigest()


def seal(folder, name, doc):
    require("signature" not in doc,"回执不得自行提供签名")
    dest = folder/"expert-audit"/name
    dest.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp)/"signed.json"
        write_new(staged,{**doc,"signature":signature(doc)})
        _link_or_create_exclusive(staged, dest)
    return digest(dest)


def verified(folder, name):
    path = folder/"expert-audit"/name
    require(path.is_file(),f"缺已锁定的 {name}")
    doc = read_json(path)
    mac = doc.pop("signature",None)
    require(isinstance(mac,str) and hmac.compare_digest(signature(doc),mac),f"{name} 验签失败")
    if name in (ROUND1,ROUND2):
        which = 1 if name==ROUND1 else 2
        sent = f"round{which}-export.json"
        verified(folder,sent)
        require(doc["export_sha256"]==digest(folder/"expert-audit"/sent),"送审包签名链已变更")
        if "report_sha256" in doc:
            require(doc["report_sha256"]==digest(folder/"expert-audit"/f"round{which}-report.md"),"完整报告已变更")
    return doc


def exclusive(folder):
    audit = folder/"expert-audit"
    audit.mkdir(exist_ok=True)
    return _file_lock(audit/".write-lock", blocking=False)


@contextmanager
def _file_lock(path, *, blocking):
    # OS releases the lock on process exit. Never unlink an active lock inode.
    with path.open("a+b") as lock:
        lock.seek(0)
        if os.name=="nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def revision_source(folder):
    history = folder/"board"
    for path in history.glob("round*.json"):
        if link := read_json(path)["state"].get("expert_revision"):
            return Path(link["source"])
    return None


def paper_info(folder):
    ref,paper,version,pdf = _paper_inputs(folder)
    require(digest(board.packet_path(folder))==pdf,"当前学生卷 PDF 哈希不符")
    return {"subject":"math",**paper},{"paper_version":version,"paper_pdf_sha256":pdf}


def local_pass(root,folder):
    require(not revision_source(folder),"终审修订限一轮，修订目录不得再次发起外审")
    require(not (folder/"publication.json").exists(),"已发布版本不能发起终审")
    result = board.replay(folder/"board")
    require(result and result["status"]==board.LOCAL_QA_PASSED,"须先通过 board-cycle 本地盲审")
    require(read_json(folder/"board/decision.json")==board.decision_view(result),"board-cycle 回执不符")
    current = board.evidence(root,folder,enforce_release=True)
    require(current["preflight"]["passed"],"exam-qa 未通过")
    require(current["pdf_sha256"]==result["pdf_sha256"] and current["version"]==result["paper_version"]
            and current["item_versions"]==result["item_versions"],"本地盲审的题面或答案键已变更")
    return result


def draft_hashes(folder, subject):
    if subject == "math":
        file = "solutions-draft-binding.json"
        binding = read_json(folder/file)
        expected = binding["solutions_sha256"]
        require(binding["paper_pdf_sha256"]==digest(board.packet_path(folder)) and
                binding["solutions_md_sha256"]==digest(folder/"solutions.md"),"数学初版文件已改变")
        require(binding["review_sha256"]==fingerprint(read_json(folder/"student-review.json"))
                and binding["comparison_sha256"]==fingerprint(read_json(folder/"mathematical-comparison.json")),
                "数学答案草稿与核对文件不符")
    elif subject in ("english","chinese"):
        binding = read_json(folder/"review-binding.json")
        expected = binding["pdf"]["solutions"]
    else:
        binding = read_json(folder/"visual-pending.json")
        expected = binding["solutions_sha256"]
    if subject!="math":
        require(binding["review_sha256"]==fingerprint(read_json(folder/"independent-review.json")),
                "初版答案的独立核对记录已改变")
    actual = digest(folder/"solutions.pdf")
    require(actual==expected,"初版答案 PDF 与复核记录不符")
    values = {"solutions_pdf_sha256":actual, "solutions_md_sha256":digest(folder/"solutions.md")}
    if subject=="english":
        values["listening_pdf_sha256"]=digest(folder/"listening-script.pdf")
        require(values["listening_pdf_sha256"]==binding["pdf"]["listening-script"],"听力稿与复核记录不符")
    return values


def solution_items(folder):
    from core.release_checks import numbered_sections
    parts = numbered_sections((folder/"solutions.md").read_text(encoding="utf-8"))
    review = folder/"independent-review.json"
    images = {n:item.get("solution_figures",[]) for n,item in
              enumerate(read_json(review)["items"],1)} if review.exists() else {}
    return {str(n):fingerprint([text.strip(),images.get(n,[])]) for n,text in parts.items()}


def objective_keys(folder,paper):
    """Compare canonical option keys only. Free-text solutions require expert adjudication."""
    if (folder/"verification.json").exists():
        spec = read_json(folder/"verification.json")
        answers = spec.get("answers",spec.get("expected"))
    else:
        answers = [row.get("answer_key") for row in read_json(folder/"student-review.json")["questions"]]
    return {n:value for n,(q,value) in enumerate(zip(paper["questions"],answers,strict=True),1)
            if q["kind"] in ("single_choice","multiple_choice","gap_match") and value and
            not (paper["subject"]=="english" and q.get("section")=="listening")}


def key_letters(value):
    letters = "".join(value) if isinstance(value,list) and all(isinstance(v,str) for v in value) else str(value)
    return sorted(letters.strip().upper())


def slot_key_hashes(folder):
    if (folder/"verification.json").exists():
        spec = read_json(folder/"verification.json")
        answers = spec.get("answers",spec.get("expected"))
        variants = spec.get("exact_key_variants",{})
        rows = [[value,variants.get(str(n),[])] for n,value in enumerate(answers,1)]
    else:
        rows = [[q.get("answer_key"),q["math_spec_sha256"],q["tasks"]]
                for q in read_json(folder/"math-verification.json")]
    return {str(n):fingerprint(value) for n,value in enumerate(rows,1)}


def answer_key_hash(folder):
    if (folder/"verification.json").exists():
        return fingerprint(read_json(folder/"verification.json"))
    return fingerprint([read_json(folder/"math-verification.json"),
                        [row.get("answer_key") for row in read_json(folder/"student-review.json")["questions"]]])


def locked_first(folder, binding):
    first = verified(folder,ROUND1)
    require(all(first.get(k)==v for k,v in binding.items()),"第一轮锁定的学生卷已改变")
    return first


def locked_rounds(folder):
    paper,binding = paper_info(folder)
    first = locked_first(folder,binding)
    second = verified(folder,ROUND2)
    require(all(second.get(k)==v for k,v in binding.items()) and
            second["round1_sha256"]==digest(folder/"expert-audit"/ROUND1)
            and second["answer_key_sha256"]==answer_key_hash(folder),"终审版本、答案键或第一轮回执已变更")
    return first,second


def blind_numbers(paper):
    subject = paper["subject"]
    rows = paper["questions"]
    count = len(rows)
    mandatory_map = {
        "math": {18, 19},
        "physics": {11, 12, 13, 14, 15},
        "chinese": {13, 17, 22},
        "english": {66, 67},
        "biology": set(range(17, 22)),
        "chemistry": set(range(15, 19)),
    }
    mandatory = {n for n in mandatory_map.get(subject, set()) if n <= count}
    is_humanities = subject in ("politics", "history", "geography")
    return {
        i for i, q in enumerate(rows, 1)
        if i in mandatory or q.get("options")
        or q["kind"] in ("recitation", "gap_match", "grammar_gap", "fill_in")
        or (is_humanities and q["kind"] == "constructed_response")
        or q.get("high_risk")
        or i == count
    }


def issue_template(scope):
    return {"id":"","number":None,"scope":scope,"severity":"","evidence":"","minimal_fix":""}


def template(folder, paper, binding, which, asset):
    common = {**binding,"isolated_session":True,"reviewer_identity":""}
    if which==1:
        return {**common,"blind_answers":[{"number":n,"answer":""} for n in sorted(blind_numbers(paper))],
                "issues":[],"scores":[{"dimension":d,"score":None,"evidence":""}
                                      for d in asset["scoring_dimensions"][:5]],
                "top3_round1":[issue_template("paper") for _ in range(3)]}
    first = locked_first(folder,binding)
    return {**common,"reviewer_identity":first["reviewer_identity"],
            "round1_sha256":digest(folder/"expert-audit"/ROUND1),
            **draft_hashes(folder,paper["subject"]),"discrepancies":[],"solution_issues":[],
            "dimension6_score":{"dimension":asset["scoring_dimensions"][5],"score":None,"evidence":""},
            "top3_upgrades":[issue_template("solution_only") for _ in range(3)]}


def region_calibration_block(paper):
    """Build a target-region/series baseline calibration block from the paper's bound metadata."""
    policy = paper.get("exam_policy") or {}
    region = policy.get("region") or "河南"
    series = policy.get("series") or "未指定卷系"
    year = policy.get("year")
    points = paper.get("total_points", paper.get("points"))
    minutes = paper.get("minutes")
    count = len(paper.get("questions", []))
    raw_rules = policy.get("rules")
    if isinstance(raw_rules, dict):
        rule_items = [
            (k, r if isinstance(r, dict) else {"kind": k, "id": str(r)})
            for k, r in raw_rules.items()
        ]
    elif isinstance(raw_rules, (list, tuple)):
        rule_items = [(r.get("kind", "rule"), r) for r in raw_rules if isinstance(r, dict)]
    else:
        rule_items = []
    rule_summary = "；".join(
        f"{r.get('kind', kind)}:{r.get('id', '')}" for kind, r in rule_items
    ) or "无附加特殊考制规则"
    year_text = f"{year} 年" if year else "未绑定年份"
    lines = [
        "================ 【目标考区口径校准】 ================",
        f"- 目标考区：{region} ｜ 绑定卷系：{series} ｜ 目标年份：{year_text}",
        f"- 卷面基线：满分 {points} 分 ｜ 考试时长 {minutes} 分钟 ｜ 全卷共 {count} 题",
        f"- 绑定考制规则：{rule_summary}",
    ]
    if region == "河南":
        lines.append("- 校准说明：本卷为河南考区口径，审卷基线与下方河南标准口径保持一致。")
    else:
        lines.append(
            f"- 校准说明：本卷目标考区为【{region}】（卷系 `{series}`），并非河南卷。"
            f"请严格以本卷绑定的【{region} / {series} / {year_text} / 满分 {points} 分 / {minutes} 分钟 / 共 {count} 题】"
            "政策与题型结构覆盖下方提示词中的默认考区及题量基线，严禁误套河南题数或河南专有考制评判本卷。"
        )
    return "\n".join(lines)


def prompt(asset, mode, which, *, paper=None):
    form = "题卡合一版（含卷面答题空间）" if mode=="practice" else "题卡分离版（配独立答题卡）"
    contract = ("填写模板的独立盲解、逐项事实、前五维评分依据与 Top 3。听力无音频时逐题记录可见选项核查。"
                if which==1 else
                "逐题对照锁定盲解，差异填 number、blind、official、verdict、evidence。第六维附评分依据。"
                "本系统不以自评高分免改；即使 0 P0，也必须按投入产出比给出 3 条具体、绑定题号与最小改法的终版 Top 3 必改项。")
    calibration = (region_calibration_block(paper) + "\n\n") if paper is not None else ""
    return (f"当前上传的是：{form}\n\n" + calibration + asset[f"round{which}_body"] + "\n\n回执契约与独立性声明\n"+
            contract+" 对每条问题填写唯一 id、number、severity（P0–P3）、evidence、minimal_fix。"
            "scope 用 paper 或 solution_only。保留模板的版本和哈希。只提交 JSON 回执，可另附完整报告。"
            "不得迎合命题人，须以卷面事实和独立推导为据。\n")


def rasterize(pdf,target,dpi=DEFAULT_DPI):
    require(type(dpi) is int and 150 <= dpi <= 300, "图页分辨率须为 150–300 DPI 的整数")
    target.mkdir()
    subprocess.run(["pdftoppm","-r",str(dpi),"-png",str(pdf),str(target/"page")],check=True)
    from pypdf import PdfReader
    require(len(list(target.glob("page-*.png")))==len(PdfReader(pdf).pages),"高清图页缺失")


def export(root,folder,target,which,*,dpi=DEFAULT_DPI):
    require(which in (1,2) and not target.exists(),"须选择轮次并指定新的导出目录")
    local = local_pass(root,folder)
    completed = ROUND1 if which==1 else ROUND2
    if (folder/"expert-audit"/completed).exists():
        if which==2:
            locked_rounds(folder)
        else:
            verified(folder,completed)
        raise ValueError("本轮回执已封存，不能重复派审")
    identities = sorted(local_identities(folder))
    paper,binding = paper_info(folder)
    asset = read_json(PROMPTS/(paper["subject"]+".json"))
    receipt = template(folder,paper,binding,which,asset)
    files = [(board.packet_path(folder),"student.pdf","pages")] if which==1 else [
        (folder/"solutions.pdf","solutions.pdf","solution-pages")]
    if which==2 and paper["subject"]=="english":
        files.append((folder/"listening-script.pdf","listening-script.pdf","listening-pages"))
    target.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        out = Path(temp)/"packet"
        out.mkdir()
        for source,name,pages in files:
            shutil.copyfile(source,out/name)
            rasterize(out/name,out/pages,dpi)
        body = prompt(asset,paper.get("layout_mode","exam"),which,paper=paper)
        if which==2:
            from gaokao import dumps
            body += "\n第一轮已封存的独立盲解\n\n"+dumps(verified(folder,ROUND1)["blind_answers"])+"\n"
        (out/f"prompt-round{which}.md").write_text(body,encoding="utf-8")
        media = {"page_sha256":{p.relative_to(out).as_posix():digest(p) for p in sorted(out.glob("*/page-*.png"))},
                 "prompt_sha256":digest(out/f"prompt-round{which}.md")}
        write_new(out/f"round{which}-receipt-template.json",{**receipt,**media})
        # Seal the actual files handed to the reviewer, outside the allowlisted packet.
        exported = {"identity_sha256":fingerprint(identities),"template_sha256":fingerprint(receipt),"board_sha256":fingerprint(local),
                    **media,
                    "files":{name:digest(out/name) for _,name,_ in files}}
        with exclusive(folder):
            name = f"round{which}-export.json"
            if (folder/"expert-audit"/name).exists():
                require(verified(folder,name)==exported,"此轮已锁定其他送审版本")
            else:
                seal(folder,name,exported)
            out.rename(target)
    return {"round":which,"packet":str(target),**binding}


def validate_score(row):
    require(isinstance(row,dict) and type(row.get("score")) in (int,float)
            and 0<=row["score"]<=10 and nonempty(row.get("evidence")),"维度须有 0–10 分及依据")


def author_binding(candidate,session=None):
    import getpass
    host = session or os.environ.get("GAOKAO_SESSION_ID") or os.environ.get("CODEX_THREAD_ID")
    author = candidate.get("author_identity") or candidate.get("proposer_identity") or host or getpass.getuser()
    return {"author_identity":author, **({"author_session":host} if host else {})}


def local_identities(folder):
    rows = []
    for path in (folder/"board").glob("round*.json"):
        rows.extend(read_json(path)["reports"])
    for name in ("student-review.json","quality-audit.json","independent-review.json",
                 "creation-record.json","raw-ai-candidate.json","source/candidate.json","verification.json"):
        if (folder/name).is_file():
            doc = read_json(folder/name)
            rows.extend((doc,doc.get("paper",{}),doc.get("provenance",{}),doc.get("quality_benchmarks",{}) or {}))
    authors = {value.strip().casefold() for row in rows for k in
               ("author","authored_by","author_identity","author_session","proposer","proposer_identity")
               if nonempty(value:=row.get(k))}
    require(authors,"终审须有命题身份；旧卷可在 creation-record.json 登记 authored_by")
    return authors | {value.strip().casefold() for row in rows for k in ("identity","reviewer","reviewer_identity")
                      if nonempty(value:=row.get(k))}


def validate_issues(rows, prefix, default_scope, count, *, top=False):
    require(isinstance(rows,list) and (not top or len(rows)==3),"Top 3 须恰有三项，问题清单须为数组")
    result = []
    for i,row in enumerate(rows,1):
        require(isinstance(row,dict) and type(row.get("number")) is int and 1<=row["number"]<=count
                and row.get("severity") in SEVERITIES and nonempty(row.get("evidence"))
                and nonempty(row.get("minimal_fix")),"问题须有题号、严重度、证据和最小改法")
        item = {"scope":default_scope,"id":f"{prefix}-{i}",**row}
        require(nonempty(item["id"]) and item["scope"] in ("paper","solution_only"),"问题 ID 或修改范围无效")
        result.append(item)
    require(len({x["id"] for x in result})==len(result),"问题 ID 重复")
    if top:
        require(len({(x["number"],x["minimal_fix"].strip()) for x in result})==3,"Top 3 改法重复")
    return result


def record(root,folder,which,reply,report=None):
    with exclusive(folder):
        local = local_pass(root,folder)
        paper,binding = paper_info(folder)
        require(which in (1,2) and all(reply.get(k)==v for k,v in binding.items()),"学生卷版本不符")
        identity = reply.get("reviewer_identity")
        require(reply.get("isolated_session") is True and nonempty(identity) and
                identity.strip().casefold() not in local_identities(folder),"须使用独立于命题和本地审稿的身份")
        doc = dict(reply)
        count = len(paper["questions"])
        asset = read_json(PROMPTS/(paper["subject"]+".json"))
        sent = verified(folder,f"round{which}-export.json")
        expected_template = template(folder,paper,binding,which,asset)
        require(all(reply.get(k)==sent[k] for k in ("page_sha256","prompt_sha256")),"图页或提示词与实际送审包不一致")
        require(sent["template_sha256"]==fingerprint(expected_template)
                and sent["board_sha256"]==fingerprint(local) and sent["identity_sha256"]==fingerprint(sorted(local_identities(folder))),"当前文件与实际送审包不一致")
        doc["export_sha256"] = digest(folder/"expert-audit"/f"round{which}-export.json")
        if which==1:
            answers = doc["blind_answers"]
            require(isinstance(answers,list) and all(type(x.get("number")) is int and 1<=x["number"]<=count
                    and (nonempty(x.get("answer")) or isinstance(x.get("answer"),list)
                         and x["answer"] and all(nonempty(v) for v in x["answer"])) for x in answers)
                    and len({x["number"] for x in answers})==len(answers)
                    and blind_numbers(paper)<={x["number"] for x in answers},"盲解须覆盖客观题和高风险题位")
            require([r["dimension"] for r in doc["scores"]]==asset["scoring_dimensions"][:5],"前五维评分缺失")
            for row in doc["scores"]:
                validate_score(row)
            doc["issues"] = validate_issues(doc["issues"],"r1","paper",count)
            doc["top3_round1"] = validate_issues(doc["top3_round1"],"suggestion","paper",count,top=True)
        else:
            first = locked_first(folder,binding)
            expected = template(folder,paper,binding,2,asset)
            for key in ("reviewer_identity","round1_sha256","solutions_pdf_sha256","listening_pdf_sha256"):
                if key in expected:
                    require(doc.get(key)==expected[key],f"第二轮 {key} 与锁定送审稿不符")
            doc.update(draft_hashes(folder,paper["subject"]))
            doc["answer_key_sha256"] = answer_key_hash(folder)
            doc["solution_items"] = solution_items(folder)
            doc["slot_keys"] = slot_key_hashes(folder)
            validate_score(doc["dimension6_score"])
            require(doc["dimension6_score"].get("dimension")==asset["scoring_dimensions"][5],"第六维评分项错误")
            issues = validate_issues(doc["solution_issues"],"r2","solution_only",count)
            top = validate_issues(doc["top3_upgrades"],"upgrade","solution_only",count,top=True)
            require(all(nonempty(x.get("id")) and "scope" in x for x in reply["top3_upgrades"]),"终版 Top 3 缺 ID 或 scope")
            doc.update(solution_issues=issues,top3_upgrades=top)
            all_items = first["issues"]+issues+top
            require(all(not x["id"].startswith("discrepancy-") for x in all_items) and len({x["id"] for x in all_items})==len(all_items),"跨轮问题 ID 须唯一")
            numbers = {x["number"] for x in all_items if x["scope"]=="paper"}
            blind = {x["number"]:x["answer"] for x in first["blind_answers"]}
            require(isinstance(doc["discrepancies"],list),"差异对照须为数组")
            keys = objective_keys(folder,paper)
            mismatch = {n for n,key in keys.items() if key_letters(blind.get(n))!=key_letters(key)}
            require(mismatch<={d["number"] for d in doc["discrepancies"]},"客观题盲解与答案键不同，须逐题登记差异")
            for diff in doc["discrepancies"]:
                n = diff["number"]
                require(type(n) is int and n in blind and diff["blind"]==blind[n] and
                        diff.get("official") and nonempty(diff.get("evidence")) and diff["verdict"] in
                        ("official_wrong","question_ambiguous","blind_oversight"),"差异须对应封存盲解并附裁定")
                if n in keys:
                    require(key_letters(diff["official"])==key_letters(keys[n]),"差异对照中的官方选项与标准键不符")
                if diff["verdict"]!="blind_oversight":
                    numbers.add(n)
            doc.update(action_route="paper_revision" if numbers else "solution_only",rewrite_numbers=sorted(numbers))
        name = ROUND1 if which==1 else ROUND2
        if report:
            with TemporaryDirectory(dir=folder/"expert-audit") as tmp:
                copy = Path(tmp)/"report.md"
                shutil.copyfile(report,copy)
                doc["report_sha256"] = digest(copy)
                dest = folder/"expert-audit"/f"round{which}-report.md"
                _link_or_create_exclusive(copy, dest)
                try:
                    value = seal(folder,name,doc)
                except BaseException:
                    dest.unlink()
                    raise
        else:
            value = seal(folder,name,doc)
    if which==1:
        mandatory = [x for x in doc["issues"] if x["severity"]=="P0"]
    else:
        mandatory = [x for x in adjudication_items(first,doc) if x["severity"]=="P0"]
    return {"round":which,"sha256":value,"p0_items":mandatory,**{k:doc[k] for k in
            ("top3_round1","top3_upgrades","action_route","rewrite_numbers") if k in doc}}


def validate_dispute(item,row,folder):
    """Verify bounded arithmetic or locate the visual evidence without executing receipt code."""
    kind = row.get("domain")
    facts = " ".join(str(item.get(k,"")) for k in ("evidence","minimal_fix","domain"))
    if item.get("domain"):
        require(kind==item["domain"],"驳回证据与专家所报争议类别不符")
    if row["status"]=="disputed_with_code":
        require(re.search(r"数学|计算|数值|比例|代数|守恒|方程|公式|电荷|算式|概率|函数|量纲|numeric|formula|math|conservation",facts,re.I),
                "该项缺少可用代码裁定的争议")
    else:
        require(re.search(r"图|画|刻度|结构式|版式|排版|页|横线|空白|字形|figure|scale|layout|structure",facts,re.I),
                "该项缺少图件或版式争议")
    if row["status"]=="disputed_with_code":
        from core.expert_evidence import evaluate
        require(kind in ("math","numeric","formula","conservation"),"代码驳回仅限数值、公式或守恒分歧")
        require(nonempty(row.get("expression")) and nonempty(row.get("output"))
                and evaluate(row["expression"])==row["output"].strip(),"须提交可复算的 Python/SymPy 表达式和实际输出")
    else:
        require(kind in ("figure","scale","structure","layout"),"视觉驳回仅限图件或版式")
        source = row.get("artifact")
        require(source in ("paper.pdf","solutions.pdf","listening-script.pdf"),"视觉证据须绑定送审 PDF")
        path = board.packet_path(folder) if source=="paper.pdf" else folder/source
        if source!="paper.pdf" and (folder/"expert-audit/draft-archive"/source).exists():
            path = folder/"expert-audit/draft-archive"/source
        from pypdf import PdfReader
        require(digest(path)==row.get("sha256") and type(row.get("page")) is int and
                1<=row["page"]<=len(PdfReader(path).pages),"视觉证据的页码或哈希无效")
        box = row.get("bbox")
        bounds = PdfReader(path).pages[row["page"]-1].mediabox
        require(isinstance(box,list) and len(box)==4 and all(type(v) in (int,float) for v in box)
                and 0<=box[0]<box[2]<=float(bounds.width) and 0<=box[1]<box[3]<=float(bounds.height)
                and nonempty(row.get("observation")),"须提供高清局部坐标与实际观察")


def adjudication_items(first,second):
    items = first["issues"]+second["solution_issues"]+second["top3_upgrades"]
    for index,diff in enumerate(second["discrepancies"],1):
        if diff["verdict"]!="blind_oversight":
            items.append({"id":f"discrepancy-{index}","number":diff["number"],"severity":"P0","scope":"paper","evidence":diff["evidence"]})
    return items


def disposition(folder, first, second, doc):
    require(type(doc.get("revision_round")) is int and doc["revision_round"]==1,"终审仅允许一轮修订")
    require(doc.get("round2_sha256")==digest(folder/"expert-audit"/ROUND2),"仲裁须绑定第二轮回执")
    by_id = {item["id"]:item for item in adjudication_items(first,second)}
    top = {item["id"] for item in second["top3_upgrades"]}
    required = top | {i for i,v in by_id.items() if v["severity"]=="P0"}
    rows = doc["decisions"]
    require(isinstance(rows,list) and len({r["id"] for r in rows})==len(rows)
            and required<={r["id"] for r in rows}<=by_id.keys(),"仲裁须逐项覆盖全部 P0 和 Top 3")
    accepted,disputed = set(),set()
    for row in rows:
        i = row["id"]
        item = by_id[i]
        require(nonempty(row.get("evidence")),"仲裁缺逐项证据")
        status = row.get("status")
        if status=="accepted":
            require(nonempty(row.get("location")) and nonempty(row.get("result")),"采纳项须给出修改位置和结果")
            accepted.add(i)
        elif status=="deferred_low_priority":
            require(item["severity"] in ("P2","P3"),"P0/P1 不得延期")
        elif status in ("disputed_with_code","disputed_with_visual"):
            validate_dispute(item,row,folder)
            disputed.add(i)
        else:
            raise ValueError("仲裁状态无效")
    require(len(accepted & top)>=min(2,len(top-disputed)),"Top 3 采纳数不足")
    if second["action_route"]=="paper_revision" and not any(by_id[i]["scope"]=="paper" for i in accepted):
        decided = {row["id"] for row in rows}
        require(all(item["id"] in decided for item in by_id.values() if item["scope"]=="paper"),
                "改走纯答案路径须裁定全部题面问题")
    return [by_id[i] for i in sorted(accepted)]


def revision_link(previous, revised=None):
    _,second = locked_rounds(previous)
    require(second["action_route"]=="paper_revision" and not (previous/"expert-audit"/FINAL).exists(),
            "当前版本没有待执行的题面修订")
    require(not revision_source(previous),"终审修订限一轮")
    changed_keys = []
    if revised:
        keys = slot_key_hashes(revised)
        require(keys.keys()==second["slot_keys"].keys(),"修订卷题位数量改变")
        changed_keys = [int(n) for n in keys if keys[n]!=second["slot_keys"][n]]
        require(set(changed_keys)<=set(second["rewrite_numbers"]),"修订触及锁定题位的标准答案键")
    return {"source":str(previous.resolve()),"changed_keys":changed_keys,
            "round2_sha256":digest(previous/"expert-audit"/ROUND2),
            "numbers":second["rewrite_numbers"]}


def publication_binding(folder):
    source = revision_source(folder) or folder
    audit = source/"expert-audit"
    if source==folder and not any((audit/name).exists() for name in (ROUND1,ROUND2,FINAL)):
        return {}
    locked_rounds(source)
    doc = verified(source,FINAL)
    paper,binding = paper_info(folder)
    require(doc["final_directory"]==str(folder.resolve()) and doc["final_paper"]==binding and doc["final_key_sha256"]==answer_key_hash(folder) and
            doc["round2_sha256"]==digest(audit/ROUND2) and doc["final_answers"]==draft_hashes(folder,paper["subject"]),
            "终版 PDF、解析、仲裁或修订目录不符")
    if source!=folder:
        require(digest(folder/"expert-audit"/FINAL)==digest(audit/FINAL),"修订目录缺少同一份仲裁")
    return {"expert_audit_sha256":digest(audit/FINAL)}


def adjudicate(root,folder,doc):
    with exclusive(folder):
        first,second = locked_rounds(folder)
        accepted = disposition(folder,first,second,doc)
        paper_items = {v["number"] for v in accepted if v["scope"]=="paper"}
        final = Path(doc.get("revised_folder",folder)).resolve()
        original,binding = paper_info(folder)
        paper,target = paper_info(final)
        if paper_items:
            require(final!=folder.resolve() and revision_source(final)==folder.resolve(),
                    "采纳题面修改须另存并用 board-cycle --previous 锁定题位")
            previous = board.replay(folder/"board")
            current = board.replay(final/"board")
            require(current and current["status"]==board.LOCAL_QA_PASSED and
                    current["prior_sha256"]==fingerprint(previous) and
                    current["paper_version"]==target["paper_version"] and current["pdf_sha256"]==target["paper_pdf_sha256"],
                    "修订卷未通过对应的本地题位核查")
            board.authorize(root,final)
            changed = {int(k) for k in previous["item_versions"] if
                       previous["item_versions"][k]!=current["item_versions"][k]}
            board.check_locked_slots(previous,current,changed,paper_items)
            changed_keys = {int(k) for k,v in slot_key_hashes(final).items() if v!=second["slot_keys"][k]}
            require(changed_keys<=paper_items and (target!=binding or changed_keys),"采纳题位之外的答案键变更或没有实际修订")
        else:
            require(final==folder.resolve(),"纯答案修改须沿用原卷")
        artifacts = draft_hashes(final,paper["subject"])
        solution_numbers = {str(item["number"]) for item in accepted if item["scope"]=="solution_only"}
        if solution_numbers:
            new_items = solution_items(final)
            require(all(n in new_items and new_items[n]!=second["solution_items"].get(n) for n in solution_numbers),
                    "相应题号的解析或答案配图尚未修改")
            if final==folder.resolve():
                revision = verified(folder,"solution-revision.json")
                require(revision["final_answers"]==artifacts and
                        revision["round2_sha256"]==doc["round2_sha256"],"须用 --revise 重新核对答案")
                if revision.get("decisions_sha256"):
                    require(revision["decisions_sha256"]==fingerprint(doc["decisions"]),"改后仲裁与快车道分流依据不同")
        require(not (final/"publication.json").exists(),"终审不能登记到已发布版本")
        result = {**doc,"original_directory":str(folder.resolve()),"final_directory":str(final),
                  "original_paper":binding,"final_paper":target,"final_answers":artifacts,"final_key_sha256":answer_key_hash(final),
                  "action_route":"paper_revision" if paper_items else "solution_only"}
        summary = ["# 专家终审摘要","",f"学科 {paper['subject']} · 修订 1 轮 · {result['action_route']}","",
                   f"学生卷 SHA-256 {target['paper_pdf_sha256']}",f"答案卷 SHA-256 {artifacts['solutions_pdf_sha256']}",""]
        for row in doc["decisions"]:
            summary.append(f"- {row['id']} · {row['status']} · {row.get('result') or row['evidence']}")
        written = []
        try:
            for out in ([final,folder] if final!=folder.resolve() else [folder]):
                dest = out/"expert-audit"
                dest.mkdir(exist_ok=True)
                with TemporaryDirectory(dir=dest) as tmp:
                    note = Path(tmp)/"summary"
                    note.write_text("\n".join(summary)+"\n",encoding="utf-8")
                    _link_or_create_exclusive(note, dest/"audit-summary.md")
                written.append(dest/"audit-summary.md")
                value = seal(out,FINAL,result)
                written.append(dest/FINAL)
        except BaseException:
            for path in reversed(written):
                path.unlink()
            raise
    return {"expert_audit_sha256":value,"final_directory":str(final)}


def revise_solutions(root,folder,build,decisions=None):
    """Build and validate in a private staging directory; install only bound answer artifacts."""
    from core import quality_audit, release_checks
    from storage import atomic_json
    with exclusive(folder):
        audit = folder/"expert-audit"
        require(not (folder/"publication.json").exists() and not (audit/FINAL).exists()
                and not (audit/"solution-revision.json").exists(),"该卷已完成修订或发布")
        first,second = locked_rounds(folder)
        if decisions:
            accepted = disposition(folder,first,second,decisions)
            require(not any(x["scope"]=="paper" for x in accepted),"采纳的题面修改须走 paper_revision")
        else:
            require(second["action_route"]=="solution_only","题面修改须另存修订目录")
        paper,binding = paper_info(folder)
        old = draft_hashes(folder,paper["subject"])
        require(all(second[k]==v for k,v in old.items()),"初版答案已变更")
        names = ["solutions.pdf","solutions.md","independent-review.json","review-binding.json",
                 "visual-pending.json","student-review.json","mathematical-comparison.json",
                 "solutions-draft-binding.json","position-review.json","quality-result.json"]
        with TemporaryDirectory(dir=folder.parent) as tmp:
            staged = Path(tmp)/"paper"
            shutil.copytree(folder,staged,ignore=shutil.ignore_patterns("expert-audit"))
            for name in ("independent-review.json","review-binding.json","visual-pending.json",
                         "solutions-draft-binding.json","solutions.pdf","solutions.md"):
                (staged/name).unlink(missing_ok=True)
            result = build(staged)
            if paper["subject"]=="english":
                # The listening text and its already-reviewed print edition remain bound to round two.
                shutil.copyfile(folder/"listening-script.pdf",staged/"listening-script.pdf")
                receipt = read_json(staged/"review-binding.json")
                receipt["pdf"]["listening-script"]=old["listening_pdf_sha256"]
                atomic_json(staged/"review-binding.json",receipt)
            require(paper_info(staged)[1]==binding and answer_key_hash(staged)==second["answer_key_sha256"],
                    "快车道禁止改题或改答案键")
            if (staged/"quality-audit.json").exists():
                review = read_json(staged/("student-review.json" if paper["subject"]=="math" else "independent-review.json"))
                prior = staged/"draft-quality-rejection.json"
                check = quality_audit.evaluate(*_paper_inputs(staged),read_json(staged/"quality-audit.json"),
                            review=review,prior=read_json(prior) if prior.exists() else None)
                require(check["status"]=="accepted","修订解析未通过质量核查")
                atomic_json(staged/"quality-result.json",check)
            if paper.get("release_rules"):
                release_checks.require_release(root,staged)
            final = draft_hashes(staged,paper["subject"])
            items = solution_items(staged)
            require(items!=second["solution_items"],"修订未改变逐题解析或答案配图")
            if decisions:
                require(all(str(x["number"]) in items and items[str(x["number"])]!=second["solution_items"].get(str(x["number"]))
                            for x in accepted),"仲裁采纳的题位尚未完成解析修改")
            names = [n for n in names if (staged/n).exists()]
            for fig in (staged/"figures").glob("*"):
                if fig.is_file() and not (folder/"figures"/fig.name).exists():
                    (folder/"figures").mkdir(exist_ok=True)
                    shutil.copyfile(fig,folder/"figures"/fig.name)
            archive = audit/"draft-archive"
            if not archive.exists():
                backup = Path(tmp)/"archive"
                backup.mkdir()
                for name in [*names,"listening-script.pdf","listening-script.md"]:
                    if (folder/name).exists():
                        shutil.copyfile(folder/name,backup/name)
                backup.rename(archive)
            try:
                for name in names:
                    os.replace(staged/name,folder/name)
                seal(folder,"solution-revision.json",{"round2_sha256":digest(audit/ROUND2),
                     "original_answers":old,"final_answers":final,"paper":binding,
                     "decisions_sha256":fingerprint(decisions["decisions"]) if decisions else None})
            except BaseException:
                for name in names:
                    if (archive/name).exists():
                        shutil.copyfile(archive/name,folder/name)
                    else:
                        (folder/name).unlink(missing_ok=True)
                raise
        return result

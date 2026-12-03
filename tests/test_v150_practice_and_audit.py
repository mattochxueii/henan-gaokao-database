"""Practice PDFs, blind packet boundaries and one-revision publication receipts."""
import copy
import errno
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import bootstrap
from pypdf import PdfReader
from reportlab.lib.units import cm
from analysis_db import fingerprint
from gaokao import digest, read_json
from storage import atomic_json
from core import expert_audit as audit, language_render, practice_measurements as measure
from core import language_workflow, science_workflow, review_board as board
from core.release_checks import CARD, layout_evidence
from core.editorial_rules import practice_header
from mathgen import student_pdf

SUBJECTS = ("math","physics","chemistry","biology","chinese","english")
FIXTURES = ROOT/"tests/fixtures"


def render_sample(subject, target, *, contingency_table=False):
    """Read the frozen input, render a new paper, and exercise the regressions in memory."""
    source = FIXTURES/"redteam-legacy"/subject
    paper = (read_json(source/"student-text.json") if subject=="math" else read_json(source/"blind-packet.json")["paper"])
    paper["layout_mode"] = "practice"
    qs = paper["questions"]
    target.mkdir()
    pdf = target/"paper.pdf"
    if subject in ("english","chinese"):
        if subject=="english":
            qs[-2]["stem"] = "Write an announcement for your classmates."
            qs[-1]["stem"] = '续写两段。\nParagraph 1: “Can we help?” she asked.\nPara. 2:\n"It worked!" he cried.'
        language_render.render(paper,pdf.with_suffix(""))
    else:
        if subject=="math":
            qs[11]["stem"] = "所得的值为___。"
            qs[12]["stem"] = "写出最后的结果。"
            if contingency_table:
                qs[16].update(stem="两组农田的灌溉方式和产量见列联表。",
                              table={"headers":["灌溉方式","高产","非高产"],
                                     "rows":[["智能滴灌","80","20"],["传统漫灌","60","40"]]},
                              parts=[{"label":"（1）","text":"估计智能滴灌组的高产概率。"},
                                     {"label":"（2）","text":"计算独立性检验统计量。"},
                                     {"label":"（3）","text":"从非高产组随机抽取两块田，求两块灌溉方式不同的概率。"}])
        else:
            shutil.copytree(source/"figures",target/"figures")
            for q in qs:
                if fig := q.get("figure"):
                    q["figure"] = str(target/fig["path"])
            if subject in ("biology","chemistry"):
                qs[-1].pop("response_area",None)
                qs[-1]["parts"] = [{"label":"（1）","text":"说明理由___。"},
                                    {"label":"（2）","text":"请写出实验思路与预期结果___。"},
                                    {"label":"（3）","text":"写出有机合成路线___。" if subject=="chemistry" else "绘制遗传图解___。"}]
        student_pdf.render(paper,pdf)
    return paper,pdf


class PracticeTests(TestCase):
    def test_generate_defaults_to_printable_practice_and_accepts_exam(self):
        from gaokao_platform import main
        from contextlib import redirect_stdout
        from io import StringIO
        source = FIXTURES/"phase13/physics/candidates.json"
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            for mode,args in (("practice",[]),("exam",["--layout-mode","exam"])):
                out = Path(tmp)/mode
                self.assertEqual(main(["generate","physics","2026",str(source),str(out),*args]),0)
                self.assertEqual(read_json(out/"paper.layout.json")["mode"],mode)
                first = PdfReader(out/"paper.pdf").pages[0].extract_text()
                self.assertIn("题卡合一版" if mode=="practice" else "在试题卷上作答无效",first)

    def test_six_complete_pdfs_and_physical_spaces(self):
        with TemporaryDirectory() as tmp:
            for case in (*SUBJECTS, "math-table"):
                subject = "math" if case == "math-table" else case
                with self.subTest(sample=case):
                    paper,pdf = render_sample(subject,Path(tmp)/case,contingency_table=case=="math-table")
                    pages = PdfReader(pdf).pages
                    text = "".join("".join((p.extract_text() or "").split()) for p in pages)
                    self.assertIn(practice_header(len(paper["questions"])),text)
                    self.assertIsNone(CARD.search(text))
                    self.assertEqual(list(measure.findings(subject,paper,pdf)),[])
                    md = pdf.with_suffix(".md").read_text(encoding="utf-8")
                    self.assertIn("()" if subject=="english" else "（）",text)
                    areas = read_json(pdf.with_suffix(".layout.json"))["answer_areas"]
                    if subject in ("math", "physics"):
                        page_text = ["".join(page.extract_text().split()) for page in pages]
                        start = 15 if subject == "math" else 13
                        for q in paper["questions"][start-1:]:
                            n = q["order"]
                            prefix = f"{n}.（{q['points']}分）"
                            area, = [a for a in areas if a["number"] == n]
                            self.assertEqual(area["kind"], "blank")
                            sheet = page_text[area["page"]-1]
                            self.assertIn(prefix, sheet, (subject,n))
                            body = re.split(r"\d+\.（\d+分）", sheet.split(prefix)[1], maxsplit=1)[0]
                            for part in q["parts"]:
                                self.assertIn(part["label"], body, (subject,n))
                            if q.get("table"):
                                for cell in q["table"]["headers"]:
                                    self.assertIn(cell, body)
                        self.assertEqual(area["page"], len(pages))
                        self.assertAlmostEqual(area["y"], 1.8*cm, places=2)
                    if subject=="chinese":
                        self.assertEqual(layout_evidence(pdf),{"essay_grid_cells":1000,
                                         "essay_columns_and_rows":{20:50},"essay_800_mark":True})
                        self.assertIn("_"*24,text)
                    elif subject=="english":
                        self.assertEqual([a["lines"] for a in areas if a["number"]==67],[12,12])
                        self.assertIn("41. (  )",md)
                        self.assertIn("36. ________",md)
                        self.assertIn("56. ____________________",md)
                    else:
                        size = 5 if subject=="math" else 3.5
                        lengths = [b-a for page in pages for a,b,y in measure.horizontal_segments(page)]
                        self.assertTrue(any(size*cm-.2<=w<=size*cm+7 for w in lengths))
                        if subject=="math":
                            self.assertIn("答：____________________。",md)
                        if subject in ("biology","chemistry"):
                            self.assertEqual([(x["kind"],x["lines"]) for x in areas if
                                              x["number"]==len(paper["questions"])],[("lined",3),("lined",5),("blank",0)])

    def test_choice_width_and_independent_pdf_checks(self):
        from core.editorial_rules import choice_prompt
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        self.assertEqual(choice_prompt("选择正确的一项（　　）。"),"选择正确的一项（　　）。")
        self.assertEqual(choice_prompt("Which one? ( )",True),"Which one? (    )")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/"paper"
            make_language(folder)
            paper = read_json(folder/"blind-packet.json")["paper"]
            text = PdfReader(folder/"paper.pdf").pages[0].extract_text()
            choice_space = r"（[ \xa0]{4}）"
            self.assertRegex(text, choice_space)
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
            with mock.patch("mathgen.export.chinese_font", return_value="STSong-Light"):
                language_render.render(paper, folder/"cid")
            cid_text = PdfReader(folder/"cid.pdf").pages[0].extract_text()
            self.assertIn("（" + "\xa0" * 4 + "）", cid_text)
            self.assertRegex(cid_text, choice_space)
            q = {**paper["questions"][0],"number":4,"kind":"response","options":{},"stem":"结合材料分析。"}
            paper["questions"]=[q]
            language_render.render(paper,folder/"long")
            path = folder/"long.layout.json"
            meta = read_json(path)
            meta["answer_areas"][0]["y"] += 12
            atomic_json(path,meta)
            rules = {rule for _,rule,_ in measure.findings("chinese",paper,folder/"long.pdf")}
            self.assertIn("practice_vectors",rules)

    def test_assets_and_mode_injection(self):
        from subjects import SUBJECTS as ALL_SUBJECTS
        self.assertEqual({p.stem for p in audit.PROMPTS.glob("*.json")},set(ALL_SUBJECTS))
        from hashlib import sha256
        # Digests of both original rounds after removing only the manual form selector.
        complete = {
            "biology": "dbd8b803d6833bec2079d6feb854070846b4165c2f991a745caa905d8bb57960",
            "physics": "eb47f64ef92f4655e0f8d7c85614f110049cfa4e727a0a3ad85200169fba7649",
            "math": "2ee49723441c87be677bfcce5218603f2486701d4d17d8c6ce9d56889e3dcf32",
            "chinese": "56878ebd171ee44b2e965ea6d8603101a28fac20de39f95a7661dddaa998fbc7",
            "english": "bef78b5b6ce4824f681cdf64038eaeb183e8eb6f6ea41d92ae5f58f9cb5a1a4d",
            "chemistry": "933c2bfe4fc32f63cc64cf6c0382592557c1dbe2f93c4cfa7aecc42f7d08ed00"
        }
        for subject in ALL_SUBJECTS:
            asset = read_json(audit.PROMPTS/(subject+".json"))
            if subject in complete:
                self.assertEqual(sha256((asset["round1_body"]+"\n"+asset["round2_body"]).encode()).hexdigest(),complete[subject])
            self.assertEqual(len(asset["scoring_dimensions"]),6)
            self.assertGreater(len(asset["round1_body"]),3500)
            self.assertGreater(len(asset["round2_body"]),500)
            for mode in ("practice","exam"):
                for which in (1,2):
                    prompt = audit.prompt(asset,mode,which)
                    self.assertNotIn("发送前勾选",prompt)
                    self.assertIn("题卡合一版" if mode=="practice" else "题卡分离版",prompt.splitlines()[0])
                    if which==2:
                        self.assertIn("即使 0 P0",prompt)


def small_board(root,folder,*args,**kwargs):
    # The fixture is a short exercise. Isolate full-paper curriculum checks, but replay
    # the real three-reader scoring history, PDF/version bindings and per-item locks.
    paper,binding = audit.paper_info(folder)
    return {"subject":paper["subject"],"version":binding["paper_version"],"pdf_sha256":binding["paper_pdf_sha256"],
            "ids":[q.get("id",i) for i,q in enumerate(paper["questions"],1)],
            "item_versions":{str(i):fingerprint(q) for i,q in enumerate(paper["questions"],1)},
            "preflight":{"passed":True,"issues":[],"coverage":{}},"choice_keys":{},"rules":[],
            "protocol":board.VERSION,"pages":len(PdfReader(board.packet_path(folder)).pages)}


def local_cycle(folder,previous=None,*,state=None):
    from core.board_cycle import cycle
    state = state or small_board(ROOT,folder)
    atomic_json(folder/"creation-record.json",{"authored_by":"fixture-author"})
    inbox = folder/"inbox"
    for role in board.ROLES:
        assignment = inbox/role
        assignment.mkdir(parents=True)
        shutil.copyfile(board.packet_path(folder),assignment/"student.pdf")
        items = [{"number":i,"reasoning":"已核对题干与本题条件","answer":state["choice_keys"].get(str(i),"A"),
                  "steps":["读取条件","核对结果"],"comparison":"与同题位对照","concepts":["材料"]}
                 for i in range(1,len(state["ids"])+1)]
        atomic_json(assignment/"reply.json",{"role":role,"identity":"local-"+role,"findings":[],
                    "pdf_sha256":state["pdf_sha256"],"items":items,"pages":[{"number":p,"note":"页面可读"}
                    for p in range(1,state["pages"]+1)]})
    return cycle(ROOT,folder,inbox,previous)


def make_language(folder,subject="chinese",stem="选择正确的选项。"):
    folder.mkdir()
    rows = [{"number":n,"id":f"orig:{subject}:audit:{n}","kind":"single_choice","points":3,"section":"reading",
             "stem":stem if n==1 else f"根据材料选择第{n}处的答案。","options":dict(zip("ABC","甲乙丙"))}
            for n in range(1,4)]
    paper = {"questions":rows,"subject":subject,"layout_mode":"practice","title":"读审验收",
             "sections":[{"id":"reading","title":"阅读"}],"materials":{},"minutes":10,"points":9}
    listening = {}
    if subject=="english":
        paper["materials"]={"track":{"title":"Text 1","text":"听材料。"}}
        listening={"track":"W: Welcome to the school."}
    version = fingerprint(paper)
    language_render.render(paper,folder/"paper")
    atomic_json(folder/"blind-packet.json",{"paper":paper,"paper_version":version})
    atomic_json(folder/"listening-review.json",listening)
    atomic_json(folder/"verification.json",{"expected":["A"]*3,"paper_version":version,
                "paper_sha256":digest(folder/"paper.pdf"),"listening_sha256":fingerprint(listening),
                "reference_scope":"test"})
    doc = {"paper_version":version,"reviewer":"local-reader","input_scope":"student_materials_and_listening_only",
           "items":[{"number":n,"answer":"A","reasoning":"材料首句提供依据。","ambiguity":False} for n in range(1,4)]}
    language_workflow.review(folder,doc)
    return doc


def prepare_draft(folder,subject):
    if subject in ("chinese","english"):
        return make_language(folder,subject)
    if subject=="math":
        from mathgen.exam_workflow import draft_solutions
        source = FIXTURES/"phase4/pilot-v2"
        folder.mkdir()
        for name in ("review-only","raw-ai-candidate.json","review-manifest.json","student-text.json",
                     "math-verification.json","student-review.json","mathematical-comparison.json"):
            src = source/name
            if src.is_dir():
                shutil.copytree(src,folder/name)
            else:
                shutil.copyfile(src,folder/name)
        draft_solutions(folder,folder/"student-review.json",folder/"mathematical-comparison.json")
        return read_json(folder/"mathematical-comparison.json")
    source = FIXTURES/"phase13"/subject
    result = science_workflow.prepare(ROOT,science_workflow.plan(ROOT,subject,"河南",2026),
                                      read_json(source/"candidates.json"),folder)
    doc = {**read_json(source/"review.json"),"paper_version":result["paper_version"]}
    science_workflow.adjudicate(folder,doc)
    return doc


def replies(folder, paper_scope=False, p0=False):
    paper,binding = audit.paper_info(folder)
    def form(which):
        target = folder.parent/f"{folder.name}-packet-{which}"
        audit.export(ROOT,folder,target,which)
        from PIL import Image
        for image in target.glob("*/*.png"):
            with Image.open(image) as im:
                assert 1600 <= im.width <= 1700 and 2250 <= im.height <= 2400
        expected = ({"student.pdf","pages","prompt-round1.md","round1-receipt-template.json"} if which==1
                    else {"solutions.pdf","solution-pages","prompt-round2.md","round2-receipt-template.json"})
        if which==2 and paper["subject"]=="english":
            expected.update(("listening-script.pdf","listening-pages"))
        assert {p.name for p in target.iterdir()}==expected
        return read_json(target/f"round{which}-receipt-template.json")
    first = form(1)
    first["reviewer_identity"]="isolated-expert"
    for answer in first["blind_answers"]:
        answer["answer"]=audit.objective_keys(folder,paper).get(answer["number"],"独立推导所得答案")
    for row in first["scores"]:
        row.update(score=10,evidence="逐题核对")
    def item(i,scope):
        return {"id":f"u{i}","number":1,"scope":scope,"severity":"P2","minimal_fix":f"增加第{i}个分步依据",
                "evidence":f"第1题第{i}处缺说明"}
    first["top3_round1"]=[item(i,"paper") for i in range(1,4)]
    if p0:
        first["issues"]=[{**item(1,"paper"),"id":"critical","severity":"P0","evidence":"第1题数值推导与所列算式不符"}]
    audit.record(ROOT,folder,1,first)
    second = form(2)
    second["dimension6_score"].update(score=10,evidence="已对照解析和评分")
    second["top3_upgrades"]=[item(i,"paper" if paper_scope else "solution_only") for i in range(1,4)]
    result=audit.record(ROOT,folder,2,second)
    return {"round2_sha256":result["sha256"],"revision_round":1,
            "decisions":[{"id":x["id"],"status":"accepted","evidence":x["evidence"],
                          "location":"第1题","result":x["minimal_fix"]} for x in second["top3_upgrades"]]}


def visual_record(folder,subject):
    _,binding = audit.paper_info(folder)
    if subject in ("english","chinese","math"):
        names = ["paper","solutions"]+(["listening-script"] if subject=="english" else [])
        return {"paper_version":binding["paper_version"],"reviewer":"visual-final","artifacts":{
            n:{"sha256":digest(folder/(n+".pdf")),"pages":["逐页核对"]*len(PdfReader(folder/(n+".pdf")).pages)}
            for n in names}}
    record = {"paper_version":binding["paper_version"],"reviewer":"visual-final","passed":True}
    for name in ("paper","solutions"):
        path = folder/(name+".pdf")
        record.update({name+"_sha256":digest(path),name+"_pages":len(PdfReader(path).pages),name+"_note":"逐页核对"})
    return record


class ExpertTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        for patcher in (mock.patch.dict(os.environ,{"GAOKAO_AUDIT_KEY":str(self.base/"signing")}),
                        mock.patch.object(board,"evidence",side_effect=small_board)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_sandbox_key_and_receipt_are_write_once(self):
        with mock.patch.object(os, "link", side_effect=PermissionError):
            key = audit.signing_key()
            self.assertEqual(len(key), 32)
            self.assertEqual(audit.signing_key(), key)
            if os.name == "posix":
                self.assertEqual((self.base/"signing").stat().st_mode & 0o077, 0)
            name = "round1-export.json"
            doc = {"reviewer": "独立审稿人"}
            checksum = audit.seal(self.base, name, doc)
            with self.assertRaises(FileExistsError):
                audit.seal(self.base, name, {"reviewer": "replacement"})
            self.assertEqual(digest(self.base/"expert-audit"/name), checksum)
            self.assertEqual(audit.verified(self.base, name), doc)

    def test_export_cli_accepts_300_dpi_and_rejects_out_of_range(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from gaokao_platform import main
        from PIL import Image

        folder, target = self.base/"paper", self.base/"packet"
        make_language(folder)
        local_cycle(folder)
        args = ["expert-audit-export", str(folder), str(target), "--round", "1", "--dpi"]
        for bad in ("149", "301"):
            with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                main([*args, bad])
            self.assertFalse(target.exists())
        with redirect_stdout(StringIO()):
            self.assertEqual(main([*args, "300"]), 0)
        with Image.open(next((target/"pages").glob("*.png"))) as image:
            self.assertEqual(image.size, (2481, 3508))

    def test_failed_exclusive_copy_can_be_retried(self):
        src, dest = self.base/"staged", self.base/"sealed"
        src.write_bytes(b"original\r\nbytes\x00\n")

        def fail_after_writing(source, target):
            target.write(source.read(1))
            raise OSError(errno.ENOSPC, "disk full")

        with mock.patch.object(os, "link", side_effect=OSError(errno.EXDEV, "cross-device link")):
            with mock.patch.object(shutil, "copyfileobj", side_effect=fail_after_writing):
                with self.assertRaises(OSError) as failure:
                    audit._link_or_create_exclusive(src, dest)
            self.assertEqual(failure.exception.errno, errno.ENOSPC)
            self.assertFalse(dest.exists())
            audit._link_or_create_exclusive(src, dest)
            self.assertEqual(dest.read_bytes(), src.read_bytes())

    def test_concurrent_key_read_waits_for_sandbox_copy(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        created, reader_waiting = Event(), Event()
        copy_bytes, file_lock = shutil.copyfileobj, audit._file_lock

        def pause_copy(source, target):
            created.set()
            self.assertTrue(reader_waiting.wait(5))
            copy_bytes(source, target)

        def observe_lock(path, *, blocking):
            if created.is_set():
                reader_waiting.set()
            return file_lock(path, blocking=blocking)

        with (mock.patch.object(os, "link", side_effect=PermissionError),
              mock.patch.object(shutil, "copyfileobj", side_effect=pause_copy),
              mock.patch.object(audit, "_file_lock", side_effect=observe_lock),
              ThreadPoolExecutor(max_workers=2) as pool):
            writer = pool.submit(audit.signing_key)
            self.assertTrue(created.wait(5))
            reader = pool.submit(audit.signing_key)
            self.assertEqual(writer.result(timeout=10), reader.result(timeout=10))

    def test_blind_boundary_and_immutable_signature(self):
        folder=self.base/"paper"
        prepare_draft(folder,"english")
        with self.assertRaisesRegex(ValueError,"board-cycle"):
            audit.export(ROOT,folder,self.base/"premature",1)
        local_cycle(folder)
        with self.assertRaisesRegex(ValueError,"round1"):
            audit.export(ROOT,folder,self.base/"premature",2)
        self.assertFalse((self.base/"premature").exists())
        replies(folder)
        first=audit.verified(folder,audit.ROUND1)
        with self.assertRaisesRegex(ValueError,"身份"):
            audit.record(ROOT,folder,1,{**first,"reviewer_identity":"local-solver"})
        with self.assertRaises(FileExistsError):
            audit.record(ROOT,folder,1,first)
        path=folder/"expert-audit"/audit.ROUND1
        altered=read_json(path)
        altered["blind_answers"][0]["answer"]="看答案后改口"
        atomic_json(path,altered)
        with self.assertRaisesRegex(ValueError,"验签"):
            audit.export(ROOT,folder,self.base/"leak",2)

    def test_evidence_and_acceptance_floor(self):
        folder=self.base/"paper"
        prepare_draft(folder,"chinese")
        local_cycle(folder)
        doc=replies(folder,p0=True)
        first,second=audit.locked_rounds(folder)
        critical={"id":"critical","status":"deferred_low_priority","evidence":"自评很高"}
        with self.assertRaisesRegex(ValueError,"P0"):
            audit.disposition(folder,first,second,{**doc,"decisions":[*doc["decisions"],critical]})
        for status,domain in (("disputed_with_code","numeric"),("disputed_with_visual","layout")):
            with self.assertRaises(ValueError):
                audit.disposition(folder,first,second,{**doc,"decisions":[*doc["decisions"],
                                  {**critical,"status":status,"domain":domain}]})
        proof={**critical,"status":"disputed_with_code","domain":"numeric","expression":"Rational(3,4)*8","output":"6"}
        doc["decisions"].append(proof)
        self.assertEqual(len(audit.disposition(folder,first,second,doc)),3)
        proof["output"]="5"
        with self.assertRaisesRegex(ValueError,"复算"):
            audit.disposition(folder,first,second,doc)
        proof["output"]="6"
        doc["revision_round"]=2
        with self.assertRaisesRegex(ValueError,"一轮"):
            audit.adjudicate(ROOT,folder,doc)
        doc["revision_round"]=1
        doc["decisions"][0]["status"]=doc["decisions"][1]["status"]="deferred_low_priority"
        with self.assertRaisesRegex(ValueError,"Top 3"):
            audit.adjudicate(ROOT,folder,doc)

    def test_solution_only_revision_and_publication_all_subjects(self):
        from gaokao_platform import main
        from contextlib import redirect_stdout
        from io import StringIO
        for subject in SUBJECTS:
            with self.subTest(subject=subject), redirect_stdout(StringIO()):
                folder=self.base/subject
                doc=prepare_draft(folder,subject)
                self.assertFalse((folder/"publication.json").exists())
                local_cycle(folder)
                decisions=replies(folder)
                self.assertEqual(audit.verified(folder,audit.ROUND2)["action_route"],"solution_only")
                pdf_hash=digest(folder/"paper.pdf")
                old=digest(folder/"solutions.pdf")
                if subject=="math":
                    comparison=folder.parent/"comparison.json"
                    raw=read_json(folder/"raw-ai-candidate.json")
                    doc.setdefault("solution_revisions",{})["1"]={"paragraphs":[
                        *raw["questions"][0]["solution"]["paragraphs"],"本步允许等价的代数推导。"]}
                    atomic_json(comparison,doc)
                    args=[str(folder),"--student-review",str(folder/"student-review.json"),"--math-comparison",str(comparison)]
                    revise=["math","draft-solutions",*args,"--revise"]
                    publish=["math","publish",*args]
                else:
                    review=folder.parent/f"revised-{subject}.json"
                    doc["items"][0]["reasoning"]+="本步允许等价的表述，结论与依据分别评分。"
                    atomic_json(review,doc)
                    revise=["review",str(folder),str(review),"--revise"]
                    publish=["publish",str(folder),str(folder/"visual-check.json")]
                self.assertEqual(main(revise),0)
                self.assertEqual(digest(folder/"expert-audit/draft-archive/solutions.pdf"),old)
                self.assertEqual(digest(folder/"paper.pdf"),pdf_hash)
                self.assertNotEqual(digest(folder/"solutions.pdf"),old)
                atomic_json(folder/"visual-check.json",visual_record(folder,subject))
                self.assertFalse((folder/"publication.json").exists())
                with self.assertRaisesRegex(ValueError,"adjudication"):
                    audit.publication_binding(folder)
                sealed=audit.adjudicate(ROOT,folder,decisions)
                self.assertEqual(main(publish),0)
                self.assertEqual(read_json(folder/"publication.json")["expert_audit_sha256"],sealed["expert_audit_sha256"])
                self.assertEqual(digest(folder/"paper.pdf"),pdf_hash)
                with (folder/"solutions.pdf").open("ab") as handle:
                    handle.write(b"tamper")
                with self.assertRaises(ValueError):
                    audit.publication_binding(folder)

    def test_revision_rejects_unchanged_and_wrong_key_without_altering_live_draft(self):
        folder=self.base/"paper"
        doc=make_language(folder)
        local_cycle(folder)
        decisions=replies(folder)
        original={name:digest(folder/name) for name in ("paper.pdf","solutions.pdf","review-binding.json")}
        with self.assertRaisesRegex(ValueError,"未改变"):
            language_workflow.review(folder,doc,revise=True)
        doc["items"][0]["answer"]="C"
        with self.assertRaisesRegex(ValueError,"答案复核不一致"):
            language_workflow.review(folder,doc,revise=True)
        self.assertEqual(original,{name:digest(folder/name) for name in original})
        self.assertFalse((folder/"expert-audit/solution-revision.json").exists())
        with self.assertRaisesRegex(ValueError,"尚未修改"):
            audit.adjudicate(ROOT,folder,decisions)

    def test_targeted_previous_lock_and_one_revision(self):
        original=self.base/"original"
        make_language(original)
        local_cycle(original)
        doc=replies(original,paper_scope=True)
        self.assertEqual(audit.revision_link(original)["numbers"],[1])
        revised=self.base/"revised"
        make_language(revised,stem="选择最符合材料原意的一项。")
        local_cycle(revised,original)
        with self.assertRaisesRegex(ValueError,"一轮"):
            audit.export(ROOT,revised,self.base/"repeat",1)
        with self.assertRaisesRegex(ValueError,"adjudication"):
            audit.publication_binding(revised)
        with self.assertRaisesRegex(ValueError,"锁定"):
            wrong = small_board(ROOT,revised)
            wrong["item_versions"]["2"]="changed"
            round2=read_json(revised/"board/round2.json")
            board.score_exam({**round2["state"],"item_versions":wrong["item_versions"]},round2["reports"],
                             board.replay(original/"board"))
        value=audit.adjudicate(ROOT,original,{**doc,"revised_folder":str(revised)})
        cert=language_workflow.publish(revised,visual_record(revised,"chinese"))
        self.assertEqual(cert["expert_audit_sha256"],value["expert_audit_sha256"])
        with self.assertRaisesRegex(ValueError,"终版"):
            audit.publication_binding(original)


class PublicationIntegrationTests(TestCase):
    def test_real_local_checks_and_quality_rebinding(self):
        from core import quality_audit
        source = FIXTURES/"redteam-legacy/chinese"
        original=read_json(source/"blind-packet.json")["paper"]
        verification=read_json(source/"verification.json")
        reviewed=read_json(source/"independent-review.json")
        audit_doc=read_json(source/"quality-audit.json")
        slots=(1,6,11)

        def selected(rows):
            return [{**rows[old-1],"number":n} for n,old in enumerate(slots,1)]

        ref=verification["quality_benchmarks"]
        ref={**ref,"slots":{str(n):ref["slots"][str(old)] for n,old in enumerate(slots,1)}}
        paper={**original,"questions":selected(original["questions"]),"quality_reference_sha256":fingerprint(ref),
               "layout_mode":"practice"}
        version=fingerprint(paper)
        with TemporaryDirectory() as tmp, mock.patch.dict(os.environ,{"GAOKAO_AUDIT_KEY":str(Path(tmp)/"key")}):
            folder=Path(tmp)/"paper"
            folder.mkdir()
            language_render.render(paper,folder/"paper")
            sha=digest(folder/"paper.pdf")
            atomic_json(folder/"blind-packet.json",{"paper":paper,"paper_version":version})
            atomic_json(folder/"verification.json",{**verification,"paper_version":version,"paper_sha256":sha,
                        "expected":[verification["expected"][n-1] for n in slots],"quality_benchmarks":ref})
            atomic_json(folder/"listening-review.json",{})
            local_review={**reviewed,"paper_version":version,"paper_pdf_sha256":sha,"items":selected(reviewed["items"])}
            state=board.evidence(ROOT,folder,enforce_release=True)
            self.assertTrue(state["preflight"]["passed"],state["preflight"]["issues"])
            self.assertEqual(local_cycle(folder,state=state)["state"],board.LOCAL_QA_PASSED)
            language_workflow.review(folder,local_review)
            audit_doc={**audit_doc,"paper_version":version,"paper_pdf_sha256":sha,"reference_sha256":fingerprint(ref),
                       "items":selected(audit_doc["items"])}
            result=quality_audit.submit(folder,audit_doc)
            self.assertEqual(result["status"],"accepted",result["failures"])
            decisions=replies(folder)
            too_few=copy.deepcopy(decisions)
            for row in too_few["decisions"][:2]:
                row["status"]="deferred_low_priority"
            with self.assertRaisesRegex(ValueError,"Top 3"):
                audit.adjudicate(ROOT,folder,too_few)
            local_review["items"][0]["reasoning"]+="参考答案补充原句的定位和干扰项排除步骤。"
            language_workflow.review(folder,local_review,revise=True)
            self.assertEqual(read_json(folder/"quality-result.json")["independent_review_sha256"],fingerprint(local_review))
            sealed=audit.adjudicate(ROOT,folder,decisions)
            result=language_workflow.publish(folder,visual_record(folder,"chinese"))
            self.assertEqual(result["expert_audit_sha256"],sealed["expert_audit_sha256"])

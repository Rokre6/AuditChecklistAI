# -*- coding: utf-8 -*-
"""一键运行实例（无需浏览器）：完整跑通三步流程并产出全部结果文件。

    python run_demo.py                                  # 用第一个模板跑一遍
    python run_demo.py --all                            # 两个模板各跑一遍，验证「适用于任一管理体系审核」
    python run_demo.py --model deepseek-v4.1-flash      # 指定第三步使用的模型
    python run_demo.py --folder "D:/某公司的体系文件夹"  # 指定第二步导入的体系文件夹
    python run_demo.py --standard-pdf "D:/标准.pdf"       # 第一步改用 PDF 管理体系标准（零依赖解析）
产出：output/<项目ID>/{filled_checklist.docx, results.json, results.html, validation_report.md}
"""

import argparse
import os
import sys

from auditcheck.accounts import DEMO_EMAIL, DEMO_PASSWORD
from auditcheck.blank_generator import BlankChecklistGenerator
from auditcheck.readers import DataReader
from auditcheck.workflow import AuditSystem

ROOT = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = [
    "templates/ITSS检查表(能力、质量、应急、交付、技术）.docx",
    "templates/ITSS检查表(人员、过程、资源).docx",
]


def run_one(system, tpl_rel, label, model=None, folder=None, standard_path=None):
    tpl_path = os.path.join(ROOT, tpl_rel)
    standard = DataReader.read_text(standard_path or os.path.join(ROOT, "examples/standard.md"))
    payloads, entries = [], []
    folder = folder or os.path.join(ROOT, "examples/docs")
    for fn in sorted(os.listdir(folder)):
        path = os.path.join(folder, fn)
        if os.path.isfile(path) and os.path.splitext(fn)[1].lower() in DataReader.SUPPORTED:
            payloads.append({"name": fn, "text": DataReader.read_text(path)})
            entries.append((fn, path))

    # 只有一个审核员账号：邮箱 + 密码登录（内置演示账号，也可在 Web 端邮箱注册）
    actor = system.login(DEMO_EMAIL, DEMO_PASSWORD)["token"]
    p = system.create_project(actor, label)
    # ① 标准与模板进暂存区（与 Web 端共用同一套 StagingStore）
    system.staging_add(actor, p.id, 1, os.path.basename(tpl_path),
                       src_path=tpl_path, binding="template")
    system.staging_add(actor, p.id, 1, os.path.basename(standard_path or "examples/standard.md"),
                       data=standard.encode("utf-8"), binding="standard")
    system.step1_upload(actor, p.id, standard, tpl_path)
    blank = system.step1_generate_blank(actor, p.id)
    # 审核员手动调整示例：补充最后一条条款的要求说明，再确认（停用能力在 Web 界面与单测中覆盖）
    adjustments = [{"code": blank["rows"][-1]["code"], "enabled": True,
                     "requirement": blank["rows"][-1]["requirement"] + "（审核员确认补充：需保留评审记录）"}]
    system.step1_confirm(actor, p.id, adjustments)
    system.step2_add_evidence(actor, p.id, payloads)
    for (fn, path), d in zip(entries, p.evidence[-len(payloads):] if payloads else []):
        system.staging_add(actor, p.id, 2, fn, src_path=path, binding="evidence:" + d.name)
    system.step2_submit(actor, p.id)
    result = system.step3_generate(actor, p.id, model)
    # ③ 导出产物登记为外部暂存文件（删除即真删产物，可重新生成）
    for kind, v in result["exports"].items():
        out = v.get("path") if isinstance(v, dict) else v
        if out and os.path.isfile(out):
            system.staging_add(actor, p.id, 3, os.path.basename(out),
                               src_path=out, binding="result:" + kind, external=True)
    return blank, result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="两个模板各跑一遍")
    ap.add_argument("--model", default=None, help="第三步使用的模型 ID，见 /api/models")
    ap.add_argument("--folder", default=None, help="第二步导入的体系文件夹路径（默认 examples/docs）")
    ap.add_argument("--standard-pdf", default=None,
                    help="第一步改用 PDF 管理体系标准（文本型 PDF，零依赖解析；加密/扫描件会明确报错）")
    args = ap.parse_args()
    system = AuditSystem(storage_dir=os.path.join(ROOT, "output/projects"),
                         output_dir=os.path.join(ROOT, "output"))
    tpls = TEMPLATES if args.all else TEMPLATES[:1]
    for i, tpl in enumerate(tpls, 1):
        label = f"演示项目{i}-{os.path.basename(tpl)[:12]}"
        blank, r = run_one(system, tpl, label, args.model, args.folder, args.standard_pdf)
        v = r["validation"]
        print(f"\n=== {label} ===")
        print(f"模板条款：{blank['total']} 条，确认后启用：{len(r['project'].template.enabled_clauses)} 条")
        print(f"第二步体系文件夹材料：{len(r['project'].evidence)} 份（指纹 {r['materials']['fingerprint']}）")
        print(f"所选模型：{r['model']} ｜ 实际提供方：{r['provider']}")
        print(f"生成结果：{r['stats']['total']} 条（离线 {r['stats']['offline']} / 降级 {r['stats']['fallback']}）")
        print(f"说明与材料原文平均重合度：{v['stats']['material_grounding'] * 100:.0f}%")
        print(f"校验：{'通过' if v['passed'] else '未通过'}，硬错误 {len(v['hard'])}，提示 {len(v['warn'])}")
        for x in v["hard"][:5]:
            print("  硬错误：", x)
        sf = system.staging.list(r["project"].id)
        print("暂存文件：%d 个（第一步 %d / 第二步 %d / 第三步 %d）" % (
            len(sf), *[sum(1 for x in sf if x["step"] == i) for i in (1, 2, 3)]))
        print("产出目录：", r["outdir"])
        for k, v2 in r["exports"].items():
            print(f"  {k}: {v2 if isinstance(v2, str) else v2.get('path', '')}")
    print("\n完成。可用 python app.py 启动 Web 界面查看同样的三步流程。")


if __name__ == "__main__":
    sys.exit(main())

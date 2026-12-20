# -*- coding: utf-8 -*-
"""第一步：由模板生成「空白检查表页面」，支持审核员手动调整并确认。

输出同时提供两种形态：
  * 结构化 dict（便于 API / 单元测试断言）；
  * 可交互 HTML 页面（每行可停用、可改条款要求，点击「确认」回传 adjustments）。
"""

import html

from .models import ChecklistTemplate, Clause


class BlankChecklistGenerator:
    def __init__(self, template: ChecklistTemplate):
        self.template = template

    def generate(self):
        rows = [{
            "code": c.code, "title": c.title, "domain": c.domain,
            "requirement": c.requirement, "sub_items": list(c.sub_items),
            "enabled": c.enabled,
        } for c in self.template.clauses]
        return {
            "template": self.template.name,
            "total": len(rows),
            "enabled": sum(1 for r in rows if r["enabled"]),
            "rows": rows,
        }

    def to_html(self, blank=None, project_id=""):
        blank = blank or self.generate()
        trs = []
        for r in blank["rows"]:
            checked = "checked" if r["enabled"] else ""
            trs.append(
                "<tr data-code='{code}'>"
                "<td><input type='checkbox' class='en' {checked}></td>"
                "<td class='code'>{code}</td><td>{domain}</td><td>{title}</td>"
                "<td><textarea class='req' rows='2'>{req}</textarea></td>"
                "<td>{n}</td></tr>".format(
                    code=html.escape(r["code"]), checked=checked,
                    domain=html.escape(r["domain"]), title=html.escape(r["title"]),
                    req=html.escape(r["requirement"]), n=len(r["sub_items"]),
                )
            )
        return (
            "<div class='card'><h2>空白检查表（审核员确认页）</h2>"
            "<p>模板：{tpl} ｜ 共 {total} 条条款，已启用 {enabled} 条。"
            "可取消勾选停用某条，或直接修改条款要求文字，确认后生效。</p>"
            "<table class='grid'><thead><tr><th>启用</th><th>条款号</th><th>领域</th>"
            "<th>条款名称</th><th>条款要求（可编辑）</th><th>子项数</th></tr></thead>"
            "<tbody>{rows}</tbody></table>"
            "<button id='confirmBtn' onclick='confirmBlank(\"{pid}\")'>确认空白检查表</button>"
            "<span id='confirmMsg'></span></div>".format(
                tpl=html.escape(blank["template"]), total=blank["total"],
                enabled=blank["enabled"], rows="".join(trs), pid=html.escape(project_id),
            )
        )

    @staticmethod
    def apply_adjustments(template: ChecklistTemplate, adjustments):
        """审核员手动调整：按条款号更新要求文字与启用状态，返回新的模板对象。"""
        by_code = {a["code"]: a for a in adjustments if a.get("code")}
        clauses = []
        for c in template.clauses:
            a = by_code.get(c.code)
            requirement = a.get("requirement", c.requirement) if a else c.requirement
            enabled = bool(a.get("enabled", c.enabled)) if a else c.enabled
            clauses.append(Clause(
                code=c.code, title=c.title, requirement=requirement,
                sub_items=list(c.sub_items), domain=c.domain, enabled=enabled,
            ))
        return ChecklistTemplate(
            name=template.name, source_path=template.source_path,
            clauses=clauses, tables=list(template.tables),
        )

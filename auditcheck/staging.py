# -*- coding: utf-8 -*-
"""三步流程的暂存文件区：每一步上传/产出的文件都落盘登记，可列表、单删、清空。

设计要点（对应实验目的「数据结构应用能力」与「安全边界」）：
  * 目录：output/staging/<项目ID>/{step1,step2,step3}/，元数据 index.json 用 list[dict] 保序；
  * 每个文件一条记录：id（安全随机短 id）/ step / name / path（相对 output 根）/ size /
    binding（业务绑定）/ created_at / external（是否为「登记已有产物」而非复制）；
  * binding 供 AuditSystem 在删除时同步业务数据：
      template / standard / evidence:<EvidenceDoc.name> / result:<kind>；
  * 安全：项目 ID 白名单、文件名 basename、uuid 前缀防重名、realpath 前缀校验防穿越；
  * 删除幂等：磁盘文件不存在也移除登记，避免「文件已手工删掉就再也清不掉」。
"""

import json
import os
import re
import shutil
import uuid
from datetime import datetime

PID_RE = re.compile(r"^P\d{10}_[\w\u4e00-\u9fff-]+$")
STEP_DIRS = {1: "step1", 2: "step2", 3: "step3"}


class StagingError(ValueError):
    """暂存区非法操作（非法 ID / 步骤 / 路径 / 记录不存在）。"""


def _valid_pid(pid):
    return bool(pid and PID_RE.match(pid))


class StagingStore:
    """项目级暂存文件仓库（门面类，供 AuditSystem 组合使用）。"""

    def __init__(self, output_dir):
        self.output_dir = os.path.realpath(output_dir)
        self.root = os.path.join(self.output_dir, "staging")
        os.makedirs(self.root, exist_ok=True)

    # ------------------------------------------------------------ 内部
    def _pid_dir(self, pid, create=False):
        if not _valid_pid(pid):
            raise StagingError(f"非法项目 ID：{pid}")
        d = os.path.join(self.root, pid)
        if create:
            os.makedirs(d, exist_ok=True)
        return d

    def _index_path(self, pid):
        return os.path.join(self._pid_dir(pid), "index.json")

    def _load(self, pid):
        path = self._index_path(pid)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, pid, items):
        d = self._pid_dir(pid, create=True)
        with open(os.path.join(d, "index.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)

    def _safe_abs(self, rel):
        """把相对 output 根的路径解析成绝对路径，并确保不越出 output 根。"""
        abs_path = os.path.realpath(os.path.join(self.output_dir, rel))
        if not abs_path.startswith(self.output_dir + os.sep):
            raise StagingError(f"非法暂存路径：{rel}")
        return abs_path

    @staticmethod
    def _check_step(step):
        if step not in STEP_DIRS:
            raise StagingError(f"非法步骤：{step}（仅 1/2/3）")

    def _record(self, pid, step, name, rel, binding, external=False):
        abs_path = self._safe_abs(rel)
        size = os.path.getsize(abs_path) if os.path.exists(abs_path) else 0
        rec = {"id": uuid.uuid4().hex[:12], "step": int(step),
               "name": os.path.basename(name) or os.path.basename(rel),
               "path": os.path.relpath(abs_path, self.output_dir).replace("\\", "/"),
               "size": size, "binding": binding or "",
               "created_at": datetime.now().isoformat(timespec="seconds"),
               "external": bool(external)}
        items = self._load(pid)
        items.append(rec)
        self._save(pid, items)
        return rec

    # ------------------------------------------------------------ 登记
    def add_bytes(self, pid, step, name, data, binding=""):
        """把上传字节写入 step 目录并登记（第一步标准/模板、第二步上传材料）。"""
        self._check_step(step)
        safe = os.path.basename(name) or "unnamed.bin"
        d = os.path.join(self._pid_dir(pid, create=True), STEP_DIRS[step])
        os.makedirs(d, exist_ok=True)
        stored = f"{uuid.uuid4().hex[:8]}_{safe}"
        abs_path = os.path.join(d, stored)
        with open(abs_path, "wb") as f:
            f.write(data or b"")
        rel = os.path.relpath(abs_path, self.output_dir)
        return self._record(pid, step, safe, rel, binding)

    def add_copy(self, pid, step, src_path, binding="", name=None):
        """复制本机文件到 step 目录并登记（第二步「选择体系文件夹」模式）。"""
        self._check_step(step)
        src = os.path.realpath(src_path)
        if not os.path.isfile(src):
            raise StagingError(f"源文件不存在：{src_path}")
        safe = os.path.basename(name or src) or "unnamed.bin"
        d = os.path.join(self._pid_dir(pid, create=True), STEP_DIRS[step])
        os.makedirs(d, exist_ok=True)
        stored = f"{uuid.uuid4().hex[:8]}_{safe}"
        abs_path = os.path.join(d, stored)
        shutil.copyfile(src, abs_path)
        rel = os.path.relpath(abs_path, self.output_dir)
        return self._record(pid, step, safe, rel, binding)

    def add_external(self, pid, step, path, binding="", name=None):
        """登记 output 根下已存在的文件（第三步导出产物），不复制、删除时删真文件。"""
        self._check_step(step)
        abs_path = self._safe_abs(os.path.relpath(os.path.realpath(path), self.output_dir))
        if not os.path.isfile(abs_path):
            raise StagingError(f"待登记文件不存在：{path}")
        rel = os.path.relpath(abs_path, self.output_dir)
        return self._record(pid, step, name or os.path.basename(abs_path), rel,
                            binding, external=True)

    # ------------------------------------------------------------ 查询 / 删除
    def abs_path(self, rec):
        """对外提供校验后的绝对路径（Web 层拿模板路径去解析 docx）。"""
        return self._safe_abs(rec["path"])

    def remove_binding(self, pid, binding):
        """移除同一 binding 的旧登记（不删文件）：重复生成结果文件时去重。"""
        items = self._load(pid)
        removed = [x for x in items if x["binding"] == binding]
        self._save(pid, [x for x in items if x["binding"] != binding])
        return removed

    def list(self, pid, step=None):
        items = self._load(pid)
        if step is not None:
            self._check_step(step)
            items = [x for x in items if x["step"] == int(step)]
        out = []
        for x in items:
            rec = dict(x)
            rec["exists"] = os.path.isfile(self._safe_abs(x["path"]))
            out.append(rec)
        return out

    def get(self, pid, file_id):
        for x in self._load(pid):
            if x["id"] == file_id:
                return x
        return None

    def delete(self, pid, file_id):
        items = self._load(pid)
        rec = next((x for x in items if x["id"] == file_id), None)
        if not rec:
            raise StagingError(f"暂存文件不存在：{file_id}")
        abs_path = self._safe_abs(rec["path"])
        if os.path.isfile(abs_path):
            os.remove(abs_path)
        self._save(pid, [x for x in items if x["id"] != file_id])
        return rec

    def clear(self, pid, step):
        self._check_step(step)
        removed = []
        for rec in list(self._load(pid)):
            if rec["step"] == int(step):
                removed.append(self.delete(pid, rec["id"]))
        return removed

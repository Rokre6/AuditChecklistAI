# -*- coding: utf-8 -*-
"""Web 应用入口：VSCode / TRAE 中直接 Run 本文件即可启动。

    python app.py                 # http://127.0.0.1:8765
    python app.py --port 9000
启动后在浏览器打开提示地址，按 ①登录 -> ②上传标准与模板 -> ③确认空白表
-> ④企业上传材料并提交 -> ⑤LLM 生成 的顺序操作。
"""

import argparse

from auditcheck.web import create_server
from auditcheck.workflow import AuditSystem


def main():
    ap = argparse.ArgumentParser(description="管理体系审核检查表辅助生成系统")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--output", default="output")
    args = ap.parse_args()
    system = AuditSystem(storage_dir=f"{args.output}/projects", output_dir=args.output)
    server, _ = create_server(args.host, args.port, system)
    print("=" * 66)
    print("管理体系审核检查表辅助生成系统（AuditChecklist AI）")
    print(f"访问地址：http://{args.host}:{args.port}")
    print(f"LLM 提供方：{system.analyzer.provider.name}")
    print("提示：无密钥时自动使用离线规则引擎，全流程可复现；Ctrl+C 停止服务")
    print("=" * 66)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")


if __name__ == "__main__":
    main()

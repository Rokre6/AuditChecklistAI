# -*- coding: utf-8 -*-
"""三步暂存文件区（StagingStore）单元测试：登记、清单、删除、清空与安全边界。"""

import os
import tempfile
import unittest

from auditcheck.staging import StagingError, StagingStore

PID = "P1220123456_测试项目_abcdef"


class TestStagingStore(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "output")
        os.makedirs(self.out)
        self.store = StagingStore(self.out)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_bytes_and_list(self):
        rec = self.store.add_bytes(PID, 1, "标准.md", b"hello", "standard")
        self.assertEqual(rec["step"], 1)
        self.assertEqual(rec["name"], "标准.md")
        self.assertEqual(rec["size"], 5)
        self.assertEqual(rec["binding"], "standard")
        self.assertFalse(rec["external"])
        files = self.store.list(PID, 1)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0]["exists"])
        self.assertTrue(os.path.isfile(self.store.abs_path(rec)))
        self.assertEqual(self.store.list(PID, 2), [])

    def test_duplicate_name_no_overwrite(self):
        a = self.store.add_bytes(PID, 2, "巡检记录.md", b"A", "evidence:巡检记录")
        b = self.store.add_bytes(PID, 2, "巡检记录.md", b"B", "evidence:巡检记录")
        self.assertNotEqual(a["path"], b["path"])
        self.assertEqual(len(self.store.list(PID, 2)), 2)
        with open(self.store.abs_path(a), "rb") as f:
            self.assertEqual(f.read(), b"A")

    def test_delete_and_idempotent(self):
        rec = self.store.add_bytes(PID, 1, "x.txt", b"x", "standard")
        path = self.store.abs_path(rec)
        self.assertTrue(os.path.exists(path))
        got = self.store.delete(PID, rec["id"])
        self.assertEqual(got["id"], rec["id"])
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.store.list(PID), [])
        with self.assertRaises(StagingError):
            self.store.delete(PID, rec["id"])
        # 文件被外部手工删掉后仍可清掉登记
        rec2 = self.store.add_bytes(PID, 1, "y.txt", b"y", "standard")
        os.remove(self.store.abs_path(rec2))
        self.store.delete(PID, rec2["id"])
        self.assertEqual(self.store.list(PID), [])

    def test_clear_step(self):
        self.store.add_bytes(PID, 1, "a.txt", b"a", "standard")
        self.store.add_bytes(PID, 2, "b.txt", b"b", "evidence:b")
        self.store.add_bytes(PID, 2, "c.txt", b"c", "evidence:c")
        removed = self.store.clear(PID, 2)
        self.assertEqual(len(removed), 2)
        self.assertEqual(len(self.store.list(PID)), 1)
        self.assertEqual(len(self.store.list(PID, 2)), 0)

    def test_add_copy(self):
        src = os.path.join(self.tmp.name, "outside.md")
        with open(src, "wb") as f:
            f.write(b"from local folder")
        rec = self.store.add_copy(PID, 2, src, "evidence:outside", "副本.md")
        self.assertEqual(rec["name"], "副本.md")
        self.assertEqual(rec["size"], 17)
        with open(self.store.abs_path(rec), "rb") as f:
            self.assertEqual(f.read(), b"from local folder")

    def test_add_external(self):
        path = os.path.join(self.out, "results", "results.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write(b"{}")
        rec = self.store.add_external(PID, 3, path, "result:json")
        self.assertTrue(rec["external"])
        self.assertEqual(rec["path"], "results/results.json")
        self.store.delete(PID, rec["id"])
        self.assertFalse(os.path.exists(path))

    def test_invalid_pid_and_step(self):
        with self.assertRaises(StagingError):
            self.store.add_bytes("../evil", 1, "x", b"x")
        with self.assertRaises(StagingError):
            self.store.add_bytes(PID, 9, "x", b"x")
        with self.assertRaises(StagingError):
            self.store.list(PID, 9)

    def test_path_traversal_rejected(self):
        outside = os.path.join(self.tmp.name, "secret.txt")
        with open(outside, "wb") as f:
            f.write(b"secret")
        with self.assertRaises(StagingError):
            self.store.add_external(PID, 3, outside, "result:evil")
        with self.assertRaises(StagingError):
            self.store._safe_abs("../../secret.txt")

    def test_remove_binding(self):
        self.store.add_bytes(PID, 3, "a.json", b"a", "result:json")
        self.store.add_bytes(PID, 3, "b.json", b"b", "result:html")
        removed = self.store.remove_binding(PID, "result:json")
        self.assertEqual(len(removed), 1)
        self.assertEqual([x["binding"] for x in self.store.list(PID)], ["result:html"])

    def test_index_persists(self):
        rec = self.store.add_bytes(PID, 1, "a.txt", b"a", "standard")
        again = StagingStore(self.out)
        self.assertEqual(again.get(PID, rec["id"])["name"], "a.txt")


if __name__ == "__main__":
    unittest.main()

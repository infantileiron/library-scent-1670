"""端到端集成测试：真实 Postgres + Redis，走完整 HTTP/worker 流程。

覆盖：
- 出题卡 → 计算 run 成功 → 请求判卷单 → worker 出单 → 查看/签审/导出；
- 甲唯一答案木香02（1e-9 近似瓶被排除）；乙列全同分瓶且不计分；
- 同场重复请求不重复出单；worker 中断后接班重试，同场仍只有一单；
- 签字后快照冻结，迟到记录改不了已签答案，导出照签字版本；
- 960 瓶参考 + 40 瓶考样整场出单不超过 2 秒。

用法：先在本机起好 Postgres/Redis 并导出 DATABASE_URL、REDIS_URL、JWT_SECRET。
"""
import csv
import io
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("JWT_ISSUER", "yangfan-49-library-scent-test")
os.environ.setdefault("JWT_SECRET", "integration-test-secret-key-0123456789abcdef")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://studio@/workbench?host=/tmp&port=18999")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:18998/0")

from fastapi.testclient import TestClient

from src.business.exam_demo import exam_rows
from src.business.notation import DIMENSIONS
from src.csv_input import canonicalize
from src import worker
from src.main import app
from src.security import hash_password
from src.storage import engine, initialize
from src.accounts import ensure_account
from src.grading_sheets import grading_sheets
from sqlalchemy import func, select

PASSWORD = "test-pass-2026"


def _csv_text(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


class ExamWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        initialize()
        with engine.begin() as conn:
            for role in ("analyst", "reviewer", "viewer"):
                ensure_account(conn, f"{role}@demo.local", role, hash_password(PASSWORD))
        cls.client = TestClient(app)
        cls._tokens = {}
        from src.settings import redis as redis_client
        for key in redis_client.scan_iter("login-attempt:*"):
            redis_client.delete(key)

    def _token(self, role):
        if role not in self._tokens:
            response = self.client.post("/api/auth/login",
                                        json={"email": f"{role}@demo.local", "password": PASSWORD})
            self.assertEqual(response.status_code, 200, response.text)
            self._tokens[role] = response.json()["token"]
        return self._tokens[role]

    def _auth(self, role):
        return {"Authorization": f"Bearer {self._token(role)}"}

    def _upload_and_run(self, rows):
        headers = {**self._auth("analyst"), "Content-Type": "text/csv",
                   "X-Dataset-Name": f"exam-{uuid4().hex[:8]}"}
        response = self.client.post("/api/datasets", content=_csv_text(rows), headers=headers)
        self.assertIn(response.status_code, (200, 201), response.text)
        dataset_id = response.json()["dataset"]["id"]
        response = self.client.post("/api/runs", json={"dataset_id": dataset_id, "options": {}},
                                    headers=self._auth("analyst"))
        self.assertEqual(response.status_code, 202, response.text)
        run_id = response.json()["id"]
        for _ in range(50):
            self.assertTrue(worker.process_once())
            status = self.client.get(f"/api/runs/{run_id}", headers=self._auth("viewer")).json()
            if status["status"] in ("succeeded", "failed"):
                break
        self.assertEqual(status["status"], "succeeded", status)
        return run_id, dataset_id

    def _produce_sheet(self, run_id):
        response = self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        self.assertEqual(response.status_code, 202, response.text)
        self.assertTrue(response.json()["created"])
        for _ in range(50):
            self.assertTrue(worker.process_once())
            sheet = self.client.get(f"/api/plans/{run_id}/grading",
                                    headers=self._auth("viewer")).json()
            if sheet["status"] in ("succeeded", "failed"):
                break
        self.assertEqual(sheet["status"], "succeeded", sheet)
        return sheet["sheet"]["result"]

    def test_full_workflow_grading_and_export(self):
        run_id, _ = self._upload_and_run(canonicalize(exam_rows()))
        result = self._produce_sheet(run_id)
        items = {item["case_id"]: item for item in result["items"]}

        self.assertEqual(items["考瓶甲"]["matched_bottles"], ["木香02"])
        self.assertEqual(items["考瓶甲"]["unique_answer"], "木香02")
        self.assertTrue(items["考瓶甲"]["scored"])
        self.assertEqual(items["考瓶乙"]["matched_bottles"], ["木香03", "木香04"])
        self.assertFalse(items["考瓶乙"]["scored"])
        self.assertIn("任一同分瓶号", items["考瓶乙"]["grading_rule"])

        # 未签字不能导出。
        response = self.client.get(f"/api/plans/{run_id}/export", headers=self._auth("viewer"))
        self.assertEqual(response.status_code, 409)

        # reviewer 签审通过即冻结快照。
        response = self.client.post(f"/api/plans/{run_id}/review",
                                    json={"decision": "approved", "note": "判卷规则与瓶号已核对"},
                                    headers=self._auth("reviewer"))
        self.assertEqual(response.status_code, 201, response.text)

        plan = self.client.get(f"/api/plans/{run_id}", headers=self._auth("viewer")).json()
        self.assertIsNotNone(plan["grading_sheet"]["signed_at"])
        self.assertEqual(plan["grading_sheet"]["result"]["items"][0]["case_id"],
                         result["items"][0]["case_id"])

        response = self.client.get(f"/api/plans/{run_id}/export", headers=self._auth("viewer"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers["content-disposition"].endswith(".csv\""))
        export_text = response.content.decode("utf-8-sig")
        self.assertIn("期末盲考判卷单", export_text)
        self.assertIn("木香02", export_text)
        self.assertIn("木香03|木香04", export_text)
        self.assertIn("不计分", export_text)
        self.assertIn("计分", export_text)

    def test_duplicate_request_does_not_reissue(self):
        run_id, _ = self._upload_and_run(canonicalize(exam_rows()))
        first = self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        second = self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        self.assertTrue(first.json()["created"])
        self.assertFalse(second.json()["created"])
        self.assertEqual(first.json()["sheet"]["run_id"], second.json()["sheet"]["run_id"])
        with engine.connect() as conn:
            count = conn.execute(
                select(func.count()).select_from(grading_sheets)
                .where(grading_sheets.c.run_id == run_id)
            ).scalar_one()
        self.assertEqual(count, 1)

    def test_concurrent_requests_create_one_sheet(self):
        from concurrent.futures import ThreadPoolExecutor

        run_id, _ = self._upload_and_run(canonicalize(exam_rows()))
        headers = self._auth("analyst")
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(
                lambda _: self.client.post(f"/api/plans/{run_id}/grading", headers=headers),
                range(8),
            ))
        self.assertEqual({r.status_code for r in responses}, {202})
        self.assertEqual(sum(1 for r in responses if r.json()["created"]), 1)
        with engine.connect() as conn:
            count = conn.execute(
                select(func.count()).select_from(grading_sheets)
                .where(grading_sheets.c.run_id == run_id)
            ).scalar_one()
        self.assertEqual(count, 1)

    def test_interrupted_sheet_is_retaken_without_duplicate(self):
        run_id, _ = self._upload_and_run(canonicalize(exam_rows()))
        self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        # 第一个 worker 认领后“崩溃”：行停在 running，租约人为过期。
        with engine.begin() as conn:
            self.assertTrue(worker.process_once())
            conn.execute(grading_sheets.update().where(
                grading_sheets.c.run_id == run_id
            ).values(lease_until=datetime.now(timezone.utc) - timedelta(minutes=5)))
        # 接班 worker 接管同一行并完成，不产生第二张单。
        sheet = None
        for _ in range(50):
            worker.process_once()
            sheet = self.client.get(f"/api/plans/{run_id}/grading",
                                    headers=self._auth("viewer")).json()
            if sheet["status"] == "succeeded":
                break
        self.assertEqual(sheet["status"], "succeeded", sheet)
        with engine.connect() as conn:
            rows_found = conn.execute(
                select(grading_sheets).where(grading_sheets.c.run_id == run_id)
            ).mappings().all()
        self.assertEqual(len(rows_found), 1)
        self.assertEqual(rows_found[0]["status"], "succeeded")

    def test_failed_sheet_is_a_terminal_state(self):
        run_id, _ = self._upload_and_run(canonicalize(exam_rows()))
        self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        # 首单认领后以失败收尾；与计算 run 一致，failed 是终态，需修正题卡后重提 run。
        from src.grading_sheets import claim_sheet

        with engine.begin() as conn:
            job = claim_sheet(conn)
            self.assertIsNotNone(job)
            ok = worker.finish_sheet(conn, job, "failed", error="判卷单至少需要一瓶考样")
            self.assertTrue(ok)
        sheet = self.client.get(f"/api/plans/{run_id}/grading",
                                headers=self._auth("viewer")).json()
        self.assertEqual(sheet["status"], "failed")
        self.assertIn("考样", sheet["sheet"]["error"])

        # 失败单不会被 worker 再认领；重复请求出单仍只返回同一张单。
        self.assertFalse(worker.process_once())
        again = self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        self.assertEqual(again.status_code, 202)
        self.assertFalse(again.json()["created"])
        with engine.connect() as conn:
            count = conn.execute(
                select(func.count()).select_from(grading_sheets)
                .where(grading_sheets.c.run_id == run_id)
            ).scalar_one()
        self.assertEqual(count, 1)

    def test_signed_snapshot_is_immutable(self):
        run_id, _ = self._upload_and_run(canonicalize(exam_rows()))
        self._produce_sheet(run_id)
        self.client.post(f"/api/plans/{run_id}/review",
                         json={"decision": "approved", "note": "签字冻结"},
                         headers=self._auth("reviewer"))
        with engine.connect() as conn:
            before = conn.execute(select(grading_sheets).where(
                grading_sheets.c.run_id == run_id)).mappings().one()
        self.assertIsNotNone(before["signed_snapshot"])

        # 迟到的判卷记录：模拟接班 worker 拿到新 attempt 后写回，
        # 已签字守卫必须拒绝覆盖（finish_sheet 返回 False，快照原样）。
        tampered = {"kind": "tampered", "items": []}
        with engine.begin() as conn:
            conn.execute(grading_sheets.update().where(
                grading_sheets.c.run_id == run_id
            ).values(status="running", attempt="late-attempt", lease_until=None))
            written = worker.finish_sheet(
                conn, {"run_id": run_id, "attempt": "late-attempt"},
                "succeeded", result=tampered,
            )
        self.assertFalse(written)

        with engine.connect() as conn:
            after = conn.execute(select(grading_sheets).where(
                grading_sheets.c.run_id == run_id)).mappings().one()
        self.assertEqual(after["signed_snapshot"]["kind"], "blind_exam_grading_sheet")
        self.assertNotEqual(after["result"], tampered)
        # 迟到尝试被拒后，行恢复为签字完成态，不再占用 running 租约。
        self.assertEqual(after["status"], "succeeded")
        self.assertIsNone(after["attempt"])
        self.assertIsNone(after["lease_until"])
        self.assertEqual(after["signed_by"], "reviewer@demo.local")

        # 导出内容仍照签字版本。
        export = self.client.get(f"/api/plans/{run_id}/export",
                                 headers=self._auth("viewer")).content.decode("utf-8-sig")
        self.assertIn("木香02", export)
        self.assertNotIn("tampered", export)

    def test_large_session_under_two_seconds(self):
        # 960 瓶参考（三香型各 320 瓶，满足模型香型规模）+ 40 瓶考样；
        # 含唯一、同分并列、无匹配三种题。
        rows = []
        accords = ("木香", "柑橘", "花香")
        # 用确定性扰动让参考瓶在六维上充分变化，MDS 才能建立二维地图。
        def ref_values(index):
            return tuple(round(0.5 + ((index * 37 + dim * 101) % 900) / 100.0, 6)
                         for dim in range(6))

        reference_values = {}
        for index in range(960):
            accord = accords[index % 3]
            values = ref_values(index)
            reference_values[index] = values
            rows.append({"case_id": f"REF-{index:04d}", "cohort": "history", "accord": accord,
                         **dict(zip(DIMENSIONS, values))})
        duplicate_refs = 0
        for index in range(40):
            accord = accords[index % 3]
            if index % 3 == 0:
                # 与某瓶参考六项全等且同香型：唯一可辨 → 计分。
                values = reference_values[index]
            elif index % 3 == 1:
                # 两瓶参考同分：考样同分瓶不唯一 → 不计分。
                values = reference_values[900 + index]
                rows.append({"case_id": f"REF-DUP-{index:02d}", "cohort": "history",
                             "accord": accord, **dict(zip(DIMENSIONS, values))})
                duplicate_refs += 1
            else:
                # 无同读数参考 → 不计分。
                values = (9.0 + index * 0.01,) * 6
            rows.append({"case_id": f"EXAM-{index:02d}", "cohort": "candidate",
                         "accord": accord, **dict(zip(DIMENSIONS, values))})
        run_id, _ = self._upload_and_run(canonicalize(rows))
        self.client.post(f"/api/plans/{run_id}/grading", headers=self._auth("analyst"))
        started = time.perf_counter()
        for _ in range(50):
            worker.process_once()
            sheet = self.client.get(f"/api/plans/{run_id}/grading",
                                    headers=self._auth("viewer")).json()
            if sheet["status"] in ("succeeded", "failed"):
                break
        elapsed = time.perf_counter() - started
        self.assertEqual(sheet["status"], "succeeded", sheet)
        self.assertLess(elapsed, 2.0, f"整场出单耗时 {elapsed:.3f}s 超过 2 秒预算")
        self.assertEqual(sheet["sheet"]["result"]["reference_bottles"], 960 + duplicate_refs)
        self.assertEqual(sheet["sheet"]["result"]["examinee_bottles"], 40)


if __name__ == "__main__":
    unittest.main(verbosity=2)

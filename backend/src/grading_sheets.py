"""判卷单的出单队列与签字快照。

一场判卷单在 grading_sheets 中只有一行（run_id 主键 + 部分唯一索引兜底，
重复提交不会重复出单）。worker 用租约接管中断的出单任务，重试时复用同一行，
因此“同一场不重复出单”。

判卷结果在两个时刻固化：
- worker 完成时写入 result（可被同场后续重试覆盖，直到有人签字）；
- reviewer 签审通过时冻结成 signed_snapshot。快照一旦写入即不可变，
  迟到的判卷记录、接班重试都改不了已签答案，导出与查看均照签字版本。
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, String, Table, Text, and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from src.audit import record
from src.runs import runs
from src.storage import metadata

grading_sheets = Table(
    "grading_sheets", metadata,
    Column("run_id", ForeignKey(runs.c.id), primary_key=True),
    Column("status", String(20), index=True, nullable=False),
    Column("result", JSON),
    Column("error", Text),
    Column("attempt", String(32)),
    Column("lease_until", DateTime(timezone=True)),
    Column("signed_snapshot", JSON),
    Column("signed_by", String(150)),
    Column("signed_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)
# 同一场只允许一张未签字的判卷单在途；签字后快照冻结，禁止再开新单。
Index(
    "ix_grading_sheets_one_open_per_run",
    grading_sheets.c.run_id,
    unique=True,
    postgresql_where=grading_sheets.c.signed_at.is_(None),
)

PUBLIC = ("run_id", "status", "result", "error", "signed_snapshot", "signed_by", "signed_at",
          "created_at", "updated_at")


def request_sheet(conn, run_id, actor):
    """请求出单：已存在则原样返回（幂等），否则排队，绝不重复出单。

    并发首单竞争由 ON CONFLICT DO NOTHING 在数据库侧原子仲裁，
    只有一个事务能插入，其余事务直接回读同一行，不依赖异常回读。
    """
    existing = read_sheet(conn, run_id)
    if existing is not None:
        return existing, False
    inserted = conn.execute(
        insert(grading_sheets).values(run_id=run_id, status="queued")
        .on_conflict_do_nothing(index_elements=[grading_sheets.c.run_id])
        .returning(grading_sheets.c.run_id)
    ).one_or_none()
    if inserted is not None:
        record(conn, actor, "grading_queued", run_id)
        return read_sheet(conn, run_id), True
    return read_sheet(conn, run_id), False


def read_sheet(conn, run_id):
    row = conn.execute(
        select(*(grading_sheets.c[key] for key in PUBLIC)).where(grading_sheets.c.run_id == run_id)
    ).mappings().one_or_none()
    return dict(row) if row is not None else None


def claim_sheet(conn):
    """认领一张待出单的判卷单；租约过期的 running 单可被接班 worker 接管。"""
    now = datetime.now(timezone.utc)
    available = or_(
        grading_sheets.c.status == "queued",
        and_(grading_sheets.c.status == "running", grading_sheets.c.lease_until < now),
    )
    statement = (
        select(grading_sheets.c.run_id).where(available)
        .order_by(grading_sheets.c.created_at, grading_sheets.c.run_id)
        .limit(1).with_for_update(skip_locked=True)
    )
    row = conn.execute(statement).mappings().one_or_none()
    if row is None:
        return None
    attempt = uuid4().hex
    conn.execute(grading_sheets.update().where(
        and_(grading_sheets.c.run_id == row["run_id"], grading_sheets.c.signed_at.is_(None))
    ).values(status="running", attempt=attempt, lease_until=now + timedelta(minutes=2),
             updated_at=now))
    return {"run_id": row["run_id"], "attempt": attempt}


def finish_sheet(conn, job, status, result=None, error=None):
    """写回出单结果。已签字的单拒绝覆盖，保证签字版本不可变。"""
    now = datetime.now(timezone.utc)
    guard = and_(
        grading_sheets.c.run_id == job["run_id"],
        grading_sheets.c.attempt == job["attempt"],
        grading_sheets.c.status == "running",
        grading_sheets.c.signed_at.is_(None),
    )
    update = conn.execute(grading_sheets.update().where(guard).values(
        status=status, result=result, error=error,
        attempt=None, lease_until=None, updated_at=now,
    ))
    if update.rowcount:
        record(conn, "worker", f"grading_{status}", job["run_id"])
        return True
    # 守卫未命中：若该场已签字，迟到的接班尝试不得再占着 running/租约，
    # 把行恢复为签字完成态，快照与签字内容保持不动。
    signed = conn.execute(
        grading_sheets.update().where(and_(
            grading_sheets.c.run_id == job["run_id"],
            grading_sheets.c.signed_at.is_not(None),
            grading_sheets.c.attempt == job["attempt"],
        )).values(status="succeeded", attempt=None, lease_until=None, updated_at=now)
    )
    if signed.rowcount:
        record(conn, "worker", "grading_late_write_rejected", job["run_id"])
    return False


def freeze_snapshot(conn, run_id, reviewer):
    """签审通过时冻结判卷单快照；迟到记录之后无法再改动已签答案。"""
    now = datetime.now(timezone.utc)
    sheet = read_sheet(conn, run_id)
    if sheet is None or sheet["status"] != "succeeded" or sheet["result"] is None:
        return None
    if sheet["signed_snapshot"] is not None:
        return sheet
    conn.execute(grading_sheets.update().where(
        and_(grading_sheets.c.run_id == run_id, grading_sheets.c.signed_at.is_(None))
    ).values(signed_snapshot=sheet["result"], signed_by=reviewer, signed_at=now, updated_at=now))
    record(conn, reviewer, "grading_signed", run_id)
    return read_sheet(conn, run_id)

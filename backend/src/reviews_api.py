from fastapi import APIRouter, Depends, HTTPException

from src.business.profile import PROFILE
from src.contracts import ReviewInput
from src.exports import grading_csv
from src.grading_sheets import read_sheet
from src.reviews import decide, read_review
from src.runs_api import require_run
from src.security import identity, require_role
from src.settings import JWT_ISSUER
from src.storage import engine

router = APIRouter(prefix="/api/plans")


def _grading_view(sheet):
    if sheet is None:
        return None
    # 接班老师签过字后，查看与导出都照签字时的快照；迟到记录改不了已签答案。
    return {
        "status": sheet["status"],
        "signed_by": sheet["signed_by"],
        "signed_at": sheet["signed_at"],
        "error": sheet["error"],
        "result": sheet["signed_snapshot"] or sheet["result"],
    }


@router.get("/{run_id}")
def plan(run_id: str, actor=Depends(identity)):
    with engine.connect() as conn:
        run = require_run(conn, run_id, succeeded=True)
        review = read_review(conn, run_id)
        sheet = read_sheet(conn, run_id)
    return {"run_id": run_id, "project": PROFILE["title"], "review": review,
            "items": run["result"]["items"], "grading_sheet": _grading_view(sheet)}


@router.post("/{run_id}/review", status_code=201)
def review_plan(run_id: str, payload: ReviewInput, actor=Depends(require_role("reviewer"))):
    with engine.begin() as conn:
        require_run(conn, run_id, succeeded=True)
        review = decide(conn, run_id, actor["email"], payload.decision, payload.note)
        if review is None:
            raise HTTPException(409, "The plan already has a recorded decision; submit a new run")
    return review


@router.get("/{run_id}/export")
def export_plan(run_id: str, actor=Depends(identity)):
    with engine.connect() as conn:
        run = require_run(conn, run_id, succeeded=True)
        review = read_review(conn, run_id)
        sheet = read_sheet(conn, run_id)
    if review is None or review["decision"] != "approved":
        raise HTTPException(409, "Approval is required before handoff")
    if sheet is None or sheet["signed_snapshot"] is None:
        raise HTTPException(409, "A signed grading sheet is required before handoff")
    # 导出的瓶号与计分决定一律取自签字快照，文件名带 run 标识。
    return grading_csv(run["result"]["items"], sheet["signed_snapshot"],
                       f"{JWT_ISSUER}-{run_id[:8]}.csv")

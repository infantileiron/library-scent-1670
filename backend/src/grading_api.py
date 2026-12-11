from fastapi import APIRouter, Depends

from src.grading_sheets import read_sheet, request_sheet
from src.queue import notify_worker
from src.runs_api import require_run
from src.security import identity, require_role
from src.storage import engine

router = APIRouter(prefix="/api/plans")


@router.post("/{run_id}/grading", status_code=202)
def produce_grading_sheet(run_id: str, actor=Depends(require_role("analyst"))):
    """接手整场题卡后请求判卷单。同一场重复提交只返回同一单，不重复出单。"""
    with engine.begin() as conn:
        require_run(conn, run_id, succeeded=True)
        sheet, created = request_sheet(conn, run_id, actor["email"])
    notify_worker()
    return {"created": created, "sheet": _public(sheet)}


@router.get("/{run_id}/grading")
def grading_sheet(run_id: str, actor=Depends(identity)):
    with engine.connect() as conn:
        require_run(conn, run_id, succeeded=True)
        sheet = read_sheet(conn, run_id)
    if sheet is None:
        return {"run_id": run_id, "status": "not_requested", "sheet": None}
    return {"run_id": run_id, "status": sheet["status"], "sheet": _public(sheet)}


def _public(sheet):
    if sheet is None:
        return None
    return {
        "run_id": sheet["run_id"],
        "status": sheet["status"],
        "error": sheet["error"],
        "signed_by": sheet["signed_by"],
        "signed_at": sheet["signed_at"],
        # 已签字一律照签字快照；未签字才给当前结果。
        "result": sheet["signed_snapshot"] or sheet["result"],
    }

import json
import logging
from time import sleep

from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from src.business.grading import grade_exam
from src.business.model import calculate
from src.datasets import read_dataset
from src.grading_sheets import claim_sheet, finish_sheet
from src.queue import wait_for_work
from src.runs import claim_run, finish_run, runs
from src.settings import HEARTBEAT
from src.storage import engine

LOG = logging.getLogger(__name__)


def evaluate(rows, options):
    result = calculate(rows, options)
    items = result["items"]
    case_ids = {row["case_id"] for row in rows}
    item_ids = {item["case_id"] for item in items}
    if not items or len(items) != len(item_ids) or not item_ids <= case_ids:
        raise ValueError("Calculation produced missing, duplicate, or unknown case IDs")
    if not isinstance(result["metrics"], dict) or any(
        not isinstance(item["action"], str) or not item["action"].strip() for item in items
    ):
        raise ValueError("Calculation produced invalid metrics or disposition")
    json.dumps(result, allow_nan=False)
    return result


def grade(rows):
    result = grade_exam(rows)
    json.dumps(result, allow_nan=False)
    return result


def _dataset_id_of_run(conn, run_id):
    return conn.execute(select(runs.c.dataset_id).where(runs.c.id == run_id)).scalar_one()


def process_once():
    # 计算与判卷各认领一次；判卷单可被接班 worker 接管，同场只有一行，不会重复出单。
    with engine.begin() as conn:
        run_job = claim_run(conn)
        run_rows = read_dataset(conn, run_job["dataset_id"]) if run_job else None
        sheet_job = claim_sheet(conn)
        if sheet_job is not None:
            sheet_job["dataset_id"] = _dataset_id_of_run(conn, sheet_job["run_id"])

    if sheet_job is not None:
        with engine.begin() as conn:
            sheet_rows = read_dataset(conn, sheet_job["dataset_id"])
    else:
        sheet_rows = None

    busy = False
    if run_job is not None:
        busy = True
        result = None
        error_message = None
        try:
            result = evaluate(run_rows, run_job["options"])
        except ValueError as error:
            error_message = str(error)[:1000]
        except Exception:
            LOG.exception("Unexpected failure while calculating %s", run_job["id"])
            error_message = "Unexpected calculation error; see worker logs"
        with engine.begin() as conn:
            finish_run(conn, run_job, "succeeded" if result is not None else "failed",
                       result=result, error=error_message)

    if sheet_job is not None:
        busy = True
        result = None
        error_message = None
        try:
            result = grade(sheet_rows)
        except ValueError as error:
            error_message = str(error)[:1000]
        except Exception:
            LOG.exception("Unexpected failure while grading %s", sheet_job["run_id"])
            error_message = "Unexpected grading error; see worker logs"
        with engine.begin() as conn:
            finish_sheet(conn, sheet_job, "succeeded" if result is not None else "failed",
                         result=result, error=error_message)
    return busy


def main():
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            busy = process_once()
            HEARTBEAT.touch()
            if not busy:
                wait_for_work()
        except (RedisError, SQLAlchemyError):
            LOG.exception("Worker dependency unavailable")
            sleep(2)


if __name__ == "__main__":
    main()

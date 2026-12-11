import json

from sqlalchemy import func, select

from src import reviews
from src.accounts import accounts, ensure_account, get_account
from src.business.demo import rows
from src.business.exam_demo import exam_rows
from src.csv_input import canonicalize
from src.datasets import save_dataset
from src.security import ROLES, hash_password
from src.storage import engine, initialize

PASSWORD = "Yangfan-demo-2026"


def seed():
    demo = canonicalize(rows())
    exam = canonicalize(exam_rows())
    with engine.begin() as conn:
        for role in ROLES:
            email = f"{role}@demo.local"
            if get_account(conn, email) is None:
                ensure_account(conn, email, role, hash_password(PASSWORD))
        dataset, _ = save_dataset(conn, "demo.csv", demo, "seed")
        exam_dataset, _ = save_dataset(conn, "blind_exam_final.csv", exam, "seed")
        count = conn.execute(select(func.count()).select_from(accounts)).scalar_one()
    return {"accounts": count,
            "dataset_id": dataset["id"], "size": len(demo), "checksum": dataset["checksum"],
            "exam_dataset_id": exam_dataset["id"], "exam_size": len(exam),
            "exam_checksum": exam_dataset["checksum"]}


if __name__ == "__main__":
    initialize()
    print(json.dumps(seed(), ensure_ascii=False))

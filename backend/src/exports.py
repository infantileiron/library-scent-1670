import csv
import io
import json

from fastapi.responses import Response


def spreadsheet_value(value):
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def as_csv(rows, filename):
    keys = ["case_id", "action"]
    keys.extend(sorted({key for row in rows for key in row} - set(keys)))
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=keys)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: spreadsheet_value(value) for key, value in row.items()})
    return Response(stream.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def grading_csv(plan_items, signed_sheet, filename):
    """同一导出入口：先给原工作清单，再附签字版判卷单。

    瓶号与计分决定全部来自签字快照；同分瓶号全列，计分决定显式成列。
    """
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)

    plan_keys = ["case_id", "action"]
    plan_keys.extend(sorted({key for row in plan_items for key in row} - set(plan_keys)))
    writer.writerow(["# 配样工作清单（签字版）"])
    writer.writerow(plan_keys)
    for row in plan_items:
        writer.writerow([spreadsheet_value(row.get(key)) for key in plan_keys])

    writer.writerow([])
    writer.writerow(["# 期末盲考判卷单（签字版，照签字时快照导出）"])
    writer.writerow(["参考瓶数", signed_sheet["reference_bottles"]])
    writer.writerow(["考样瓶数", signed_sheet["examinee_bottles"]])
    writer.writerow(["计分题数", signed_sheet["scored_questions"]])
    writer.writerow(["不计分题数", signed_sheet["unscored_questions"]])
    writer.writerow(["共用判法", signed_sheet["shared_rule"]])
    writer.writerow([])

    dimensions = signed_sheet["dimensions"]
    header = ["考瓶瓶号", "香型", *[f"读数:{name}" for name in dimensions],
              "同分参考瓶号", "唯一答案", "是否计分", "判卷说明"]
    writer.writerow(header)
    for item in signed_sheet["items"]:
        writer.writerow([
            item["case_id"],
            item["accord"],
            *(item["readings"][name] for name in dimensions),
            "|".join(item["matched_bottles"]),
            item["unique_answer"] or "",
            item["score_decision"],
            item["grading_rule"],
        ])
    return Response(stream.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})

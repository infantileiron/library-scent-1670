"""期末盲考判卷：凭六项读数认出同香型参考瓶。

判法（基础班、进阶班共用同一种判法）：

1. 只在与考瓶同一香型（accord）的参考瓶里比对，跨香型不认。
2. 六个维度按题卡保留的原始小数逐位精确比对，六项全等才算同分瓶；
   不做欧氏距离、不设容差——哪怕只差十亿分之一分（1e-9）也是不同读数，
   因此“最近邻”式的近似判法不得用于判卷。
3. 同分瓶恰有一瓶时，该瓶是唯一答案，本题计分；
   同分瓶为零瓶（无参考可认）或多于一瓶（单瓶不可辨）时，本题不计分。
4. 不计分但存在同分瓶时，瓶号全部列在判卷单上；若本题计分，
   学员填任一同分瓶号都算答对。

参考瓶（history）与考样（candidate）来自同一场题卡数据集；
一场约 960 瓶参考、40 瓶考样，按 (香型, 六项读数) 建字典索引后
每瓶 O(1) 查表，整场判卷为线性耗时，预算两秒内。
"""
from collections import defaultdict

from .notation import DIMENSIONS

SCORED = "计分"
UNSCORED = "不计分"

RULE_UNIQUE = "唯一答案，填该瓶号才算答对"
RULE_TIED = "同分瓶不唯一，本题不计分；若计分，填任一同分瓶号均算答对"
RULE_EMPTY = "同香型无六项全同参考瓶，本题不计分"


def signature(row):
    """六项读数的精确签名。

    题卡保留原始小数，CSV 解析得到的 float 即题卡数值；
    这里不做任何舍入或容差，1e-9 的差异会产生不同签名。
    """
    return tuple(row[dimension] for dimension in DIMENSIONS)


def grade_exam(rows):
    references = [row for row in rows if row["cohort"] == "history"]
    examinees = [row for row in rows if row["cohort"] == "candidate"]
    if not examinees:
        raise ValueError("判卷单至少需要一瓶考样")

    # (香型, 六项签名) -> 同读数参考瓶号列表，瓶号排序保证出单稳定。
    index = defaultdict(list)
    for row in references:
        index[(row["accord"], signature(row))].append(row["case_id"])
    for case_ids in index.values():
        case_ids.sort()

    items = []
    for row in sorted(examinees, key=lambda item: item["case_id"]):
        tied = sorted(index.get((row["accord"], signature(row)), []))
        scored = len(tied) == 1
        items.append({
            "case_id": row["case_id"],
            "accord": row["accord"],
            "readings": {dimension: row[dimension] for dimension in DIMENSIONS},
            "matched_bottles": tied,
            "unique_answer": tied[0] if scored else None,
            "scored": scored,
            "score_decision": SCORED if scored else UNSCORED,
            "grading_rule": RULE_UNIQUE if scored else (RULE_TIED if tied else RULE_EMPTY),
        })

    scored_count = sum(1 for item in items if item["scored"])
    return {
        "kind": "blind_exam_grading_sheet",
        "dimensions": list(DIMENSIONS),
        "reference_bottles": len(references),
        "examinee_bottles": len(examinees),
        "scored_questions": scored_count,
        "unscored_questions": len(items) - scored_count,
        "shared_rule": "同香型内六项读数逐位精确比对；同分瓶唯一才计分，"
                       "同分瓶为零或多于一瓶均不计分，两班共用本判法",
        "items": items,
    }

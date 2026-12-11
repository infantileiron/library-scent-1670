"""期末盲考演示题卡。

复刻题面情形（同一香型内凭六项读数认瓶，原始小数全部保留）：
- 考瓶甲：六项与「木香02」全等；「木香01」仅清新度低 1e-9（十亿分之一分）。
  甲的唯一答案必须是木香02，近似/容差判法会误认成木香01。
- 考瓶乙：六项与「木香03」「木香04」全等，同分瓶不唯一，本题不计分，
  单上列全 03、04，并写明若计分则任填一瓶都算答对。
- 考瓶丙：同香型无六项全同参考瓶，本题不计分、无同分瓶号。
- 另放柑橘、花香各 10 瓶参考与一个同分考瓶，满足模型运行的香型规模要求，
  同时演示跨香型即使读数相同也不认瓶。
"""
from .notation import DIMENSIONS

WOODY_BASE = (3.1, 4.2, 2.8, 8.6, 5.4, 2.3)
CITRUS_BASE = (8.0, 6.5, 2.4, 1.8, 2.1, 3.0)
FLORAL_BASE = (3.2, 2.6, 8.4, 2.0, 1.7, 6.5)


def _bottle(case_id, cohort, accord, values):
    return {"case_id": case_id, "cohort": cohort, "accord": accord,
            **dict(zip(DIMENSIONS, values))}


def exam_rows():
    rows = []

    # 木香参考：01 与 02 仅清新度差 1e-9；03 与 04 六项全等。
    woody01 = (WOODY_BASE[0] - 0.000000001, *WOODY_BASE[1:])
    rows.append(_bottle("木香01", "history", "木香", woody01))
    rows.append(_bottle("木香02", "history", "木香", WOODY_BASE))
    rows.append(_bottle("木香03", "history", "木香", (5.5, 5.0, 3.3, 7.2, 4.4, 3.1)))
    rows.append(_bottle("木香04", "history", "木香", (5.5, 5.0, 3.3, 7.2, 4.4, 3.1)))
    for index in range(5, 13):
        values = tuple(round(base + index * 0.07, 3) for base in WOODY_BASE)
        rows.append(_bottle(f"木香{index:02d}", "history", "木香", values))

    # 考瓶甲/乙/丙。
    rows.append(_bottle("考瓶甲", "candidate", "木香", WOODY_BASE))
    rows.append(_bottle("考瓶乙", "candidate", "木香", (5.5, 5.0, 3.3, 7.2, 4.4, 3.1)))
    rows.append(_bottle("考瓶丙", "candidate", "木香", (9.9, 9.9, 9.9, 9.9, 9.9, 9.9)))

    # 柑橘：同读数的同分考瓶（同分不唯一→不计分）。
    rows.append(_bottle("柑橘01", "history", "柑橘", CITRUS_BASE))
    rows.append(_bottle("柑橘02", "history", "柑橘", CITRUS_BASE))
    for index in range(3, 13):
        values = tuple(round(base + index * 0.11, 3) for base in CITRUS_BASE)
        rows.append(_bottle(f"柑橘{index:02d}", "history", "柑橘", values))
    rows.append(_bottle("考瓶丁", "candidate", "柑橘", CITRUS_BASE))

    # 花香：唯一可辨的计分题。
    for index in range(10):
        values = tuple(round(base + index * 0.13, 3) for base in FLORAL_BASE)
        rows.append(_bottle(f"花香{index + 1:02d}", "history", "花香", values))
    rows.append(_bottle("考瓶戊", "candidate", "花香", FLORAL_BASE))

    return rows

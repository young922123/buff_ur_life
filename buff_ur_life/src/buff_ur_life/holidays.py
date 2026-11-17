"""台灣節日（顯示在月曆上）。

Solar holidays repeat every year. Lunar ones move, so they are listed per year —
add the next year's dates here when needed.
"""

from datetime import date

SOLAR = {
    (1, 1): "元旦",
    (2, 28): "和平紀念日",
    (4, 4): "兒童節",
    (5, 1): "勞動節",
    (9, 28): "教師節",
    (10, 10): "國慶日",
    (10, 25): "臺灣光復節",
    (12, 25): "行憲紀念日",
}

LUNAR = {
    "2026-02-16": "除夕", "2026-02-17": "春節", "2026-02-18": "春節",
    "2026-02-19": "春節", "2026-04-05": "清明節", "2026-06-19": "端午節",
    "2026-09-25": "中秋節", "2026-10-18": "重陽節",
    "2027-02-05": "除夕", "2027-02-06": "春節", "2027-02-07": "春節",
    "2027-02-08": "春節", "2027-04-05": "清明節", "2027-06-09": "端午節",
    "2027-09-15": "中秋節",
}


def holiday_on(d: date):
    return LUNAR.get(d.isoformat()) or SOLAR.get((d.month, d.day))

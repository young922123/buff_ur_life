"""外觀主題：顏色取自設計稿的每一頁。"""

_BASE = {
    "card_border": None,  # 卡片外框；None = 沒有框
    "check": "#FFFFFF",  # 卡片右邊的小圓圈
    "line": "#8A8178",  # 「今日任務」兩邊的線
    "input_bg": "#FFFFFF",
    "input_text": "#5C5C5C",
    "input_border": "#C9C2BC",
    "accent_text": "#FFFFFF",
    "nav_text": "#5C5C5C",
    "dots": ["#C58A6A", "#D99A9A", "#A8B590"],  # 重要 / 普通 / 較不緊急
}

THEMES = {
    "草木絮語": {
        "bg": "#FFFCF5", "pill": "#DCE4CF", "pill_text": "#555555",
        "card": "#FFFFFF", "card_border": "#C9C2BC", "check": "#E9E9E9",
        "title": "#111111", "sub": "#8A8178", "heading": "#8A8178",
        "accent": "#A8B795", "nav": "#E9E9E9",
        "seg_bg": "#DCE4CF", "seg_on": "#A8B795", "seg_text": "#111111", "seg_on_text": "#111111",
        "mood_bg": "#E0C2B2", "mood_on": "#C68A6A",
    },
    "雲海來信": {
        "bg": "#F2F6F9", "pill": "#D6E1E8", "pill_text": "#555555",
        "card": "#EBEBEB", "card_border": "#C9C9C9",
        "title": "#111111", "sub": "#8A8178", "heading": "#8A8178",
        "accent": "#7A9EB8", "nav": "#D6E1E8", "input_bg": "#EBEBEB", "input_border": None,
        "dots": ["#0E3F5E", "#7A9EB8", "#D9CFC4"],
        "seg_bg": "#DDEAF1", "seg_on": "#A9C8D8", "seg_text": "#111111", "seg_on_text": "#111111",
        "mood_bg": "#EBEBEB", "mood_on": "#C2C2C2",
    },
    "薰風拾夢": {
        "bg": "#F5F3F6", "pill": "#CBC2D4", "pill_text": "#555555",
        "card": "#FFFFFF", "card_border": "#C9C2BC", "check": "#E9E9E9",
        "title": "#111111", "sub": "#8A8178", "heading": "#8A8178",
        "accent": "#857598", "nav": "#CBC2D4",
        "dots": ["#A58BC0", "#CDB5E0", "#DDC8C9"],
        "seg_bg": "#CBC2D4", "seg_on": "#A58BC0", "seg_text": "#111111", "seg_on_text": "#111111",
        "mood_bg": "#DDC8C9", "mood_on": "#D9A19A",
    },
    "夜空晚安": {
        "dark": True,
        "bg": "#2E3250", "pill": "#6F78A0", "pill_text": "#DDE3F0",
        "card": "#42466A", "title": "#E3DBE3", "sub": "#DADCE8", "heading": "#E6E8F2",
        "line": "#DADCE8", "accent": "#F5AE78", "nav": "#6F78A0", "nav_text": "#FFFFFF",
        "input_bg": "#6F78A0", "input_text": "#E6E8F2", "input_border": None,
        "seg_bg": "#42466A", "seg_on": "#6F78A0", "seg_text": "#E6E8F2", "seg_on_text": "#FFFFFF",
        "mood_bg": "#42466A", "mood_on": "#F5AE78",
    },
    "紫夜微醺": {
        "dark": True,
        "bg": "#362E5E", "pill": "#857896", "pill_text": "#DDE3F0",
        "card": "#4F4A7C", "title": "#E6DCE6", "sub": "#E2E0EC", "heading": "#E6E8F2",
        "line": "#E2E0EC", "accent": "#D8B8C4", "nav": "#857896", "nav_text": "#FFFFFF",
        "input_bg": "#857896", "input_text": "#F0EAF2", "input_border": None,
        "seg_bg": "#4F4A7C", "seg_on": "#857896", "seg_text": "#E6E8F2", "seg_on_text": "#FFFFFF",
        "mood_bg": "#4F4A7C", "mood_on": "#D8B8C4",
    },
    "奶油草莓": {
        "bg": "#FFF7EA", "pill": "#FFE8C6", "pill_text": "#8E3B46",
        "card": "#FFDDDD", "title": "#8E3B46", "sub": "#E0858F", "heading": "#8E3B46",
        "line": "#8E3B46", "accent": "#FFC9D6", "nav": "#FFE8C6", "nav_text": "#8E3B46",
        "input_bg": "#FFE8C6", "input_text": "#C0606A", "input_border": None,
        "seg_bg": "#FFE8C6", "seg_on": "#FFC9D6", "seg_text": "#8E3B46", "seg_on_text": "#8E3B46",
        "mood_bg": "#FFE8C6", "mood_on": "#FFC9D6",
    },
    "抹茶薄荷": {
        "bg": "#EEF0DA", "pill": "#C6D8DC", "pill_text": "#3F6468",
        "card": "#D5E4D6", "title": "#3F6468", "sub": "#5F9298", "heading": "#3F6468",
        "line": "#3F6468", "accent": "#AFB3D6", "nav": "#C6D8DC", "nav_text": "#3F6468",
        "input_bg": "#C6D8DC", "input_text": "#5F9298", "input_border": None,
        "seg_bg": "#D5E4D6", "seg_on": "#AFB3D6", "seg_text": "#3F6468", "seg_on_text": "#3F6468",
        "mood_bg": "#D5E4D6", "mood_on": "#AFB3D6",
    },
    "霧灰日常": {
        "bg": "#F2EFE4", "pill": "#C8C9CD", "pill_text": "#5C5C5C",
        "card": "#E5E2DC", "title": "#5C5C5C", "sub": "#7A7A7A", "heading": "#5C5C5C",
        "line": "#3F6468", "accent": "#8A8A8A", "nav": "#C8C9CD",
        "input_bg": "#C8C9CD", "input_text": "#FFFFFF", "input_border": None,
        "seg_bg": "#E5E2DC", "seg_on": "#B4B3B6", "seg_text": "#5C5C5C", "seg_on_text": "#FFFFFF",
        "mood_bg": "#E5E2DC", "mood_on": "#8A8A8A",
    },
    "海鹽汽水": {
        "bg": "#FFFCF6", "pill": "#C8EAEC", "pill_text": "#42686E",
        "card": "#F8EEDF", "title": "#42686E", "sub": "#7A7A7A", "heading": "#42686E",
        "line": "#42686E", "accent": "#92C4CE", "nav": "#C8EAEC", "nav_text": "#42686E",
        "input_bg": "#C8EAEC", "input_text": "#FFFFFF", "input_border": None,
        "seg_bg": "#C8EAEC", "seg_on": "#92C4CE", "seg_text": "#42686E", "seg_on_text": "#FFFFFF",
        "mood_bg": "#C8EAEC", "mood_on": "#92C4CE",
    },
    "黑白極簡": {
        "bg": "#FFFFFF", "pill": "#FFFFFF", "pill_text": "#555555", "pill_border": "#333333",
        "card": "#FFFFFF", "card_border": "#333333", "check": "#E9E9E9",
        "title": "#111111", "sub": "#8A8178", "heading": "#111111", "line": "#AAAAAA",
        "accent": "#111111", "nav": "#FFFFFF", "nav_border": "#333333",
        "input_border": "#333333",
        "dots": ["#FF3333", "#0047AB", "#FFDD55"],
        "seg_bg": "#888888", "seg_on": "#000000", "seg_text": "#FFFFFF", "seg_on_text": "#FFFFFF",
        "mood_bg": "#888888", "mood_on": "#000000",
    },
}

DEFAULT_THEME = "草木絮語"


def get(name):
    theme = dict(_BASE)
    theme.update(THEMES.get(name) or THEMES[DEFAULT_THEME])
    theme.setdefault("pill_border", None)
    theme.setdefault("nav_border", None)
    return theme


def dot(theme, task):
    order = {"high": 0, "normal": 1, "low": 2}
    return theme["dots"][order.get(task.priority, 1)]

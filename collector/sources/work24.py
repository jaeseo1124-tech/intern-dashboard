"""청년일경험 포털(yw.work24.go.kr) 프로그램 목록 수집기."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..common import Posting, clean, http_get

LIST_URL = "https://yw.work24.go.kr/d/a/selectWkexPrgmList.do"
_PERIOD = re.compile(r"(\d{2})-(\d{2})-(\d{2})\s*~\s*(\d{2})-(\d{2})-(\d{2})")


def _field(card, label: str) -> str:
    """카드 안 '직무', '참여기업' 같은 이름표 다음 값을 꺼냄."""
    parts = [clean(t) for t in card.get_text("|").split("|")]
    parts = [p for p in parts if p]
    for i, p in enumerate(parts):
        if p == label and i + 1 < len(parts):
            return parts[i + 1]
    return ""


def work24(pages: int = 5) -> list[Posting]:
    out: list[Posting] = []
    for page in range(1, pages + 1):
        r = http_get(LIST_URL, params={"sortOption": "C", "recordCountPerPage": 48, "currentPageNo": page})
        soup = BeautifulSoup(r.text, "lxml")
        cards = soup.select("ul.card-list > li")
        if not cards:
            break
        for li in cards:
            a = li.select_one(".link a")
            if not a:
                continue
            title = clean(a.get("title") or a.get_text(" "))
            m = re.search(r"'(PG\w+)'", a.get("href", ""))
            pid = m.group(1) if m else title
            share = li.select_one("[data-shtn-url]")
            url = share["data-shtn-url"].replace(":443", "") if share else LIST_URL
            period = _PERIOD.search(_field(li, "모집기간"))
            posted = deadline = ""
            if period:
                y1, m1, d1, y2, m2, d2 = period.groups()
                posted = f"20{y1}-{m1}-{d1}"
                deadline = f"20{y2}-{m2}-{d2}"
            out.append(Posting(
                source="청년일경험포털", source_id=pid, title=title, url=url,
                company=_field(li, "참여기업"), posted_at=posted, deadline=deadline,
                extra={"job": _field(li, "직무"), "region": _field(li, "지역")},
            ))
    return out

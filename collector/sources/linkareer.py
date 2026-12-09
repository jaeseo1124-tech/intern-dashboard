"""링커리어 인턴 목록 수집기 (페이지 안의 __NEXT_DATA__ JSON을 읽음)."""
from __future__ import annotations

import json
import re
from datetime import datetime

from ..common import KST, Posting, clean, company_from_title, http_get

LIST_URL = "https://linkareer.com/list/intern"
_NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def linkareer(pages: int = 5) -> list[Posting]:
    out: list[Posting] = []
    for page in range(1, pages + 1):
        r = http_get(LIST_URL, params={"page": page})
        m = _NEXT.search(r.text)
        if not m:
            break
        state = json.loads(m.group(1))["props"]["pageProps"].get("__APOLLO_STATE__", {})
        found = 0
        for key, act in state.items():
            if not key.startswith("Activity:") or act.get("__typename") != "Activity":
                continue
            found += 1
            title = clean(act.get("title"))
            org = clean(act.get("organizationName"))
            deadline = ""
            if act.get("recruitCloseAt"):
                deadline = datetime.fromtimestamp(act["recruitCloseAt"] / 1000, KST).strftime("%Y-%m-%d")
            created = ""
            if act.get("createdAt"):
                created = datetime.fromtimestamp(act["createdAt"] / 1000, KST).isoformat(timespec="minutes")
            out.append(Posting(
                source="링커리어", source_id=str(act["id"]), title=title,
                url=f"https://linkareer.com/activity/{act['id']}",
                company=company_from_title(title) or org,
                posted_at=created, deadline=deadline,
                extra={"org": org, "recruitType": act.get("recruitType")},
            ))
        if found == 0:
            break
    return out

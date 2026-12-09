"""네이버카페 게시판 수집기.

카페 글 '목록'(제목·작성시각·글번호)은 로그인 없이도 공개 API로 읽을 수 있어서
비밀번호나 쿠키를 저장하지 않는다. 글 본문은 가져오지 않고 링크만 건다.
(멤버 전용 글이면 링크를 누른 사람이 카페 회원이어야 본문이 보임)
"""
from __future__ import annotations

from datetime import datetime

from ..common import KST, Posting, clean, company_from_first_word, company_from_title, deadline_from_title, http_get

GATE = "https://apis.naver.com/cafe-web/cafe2/CafeGateInfo.json"
ARTICLES = "https://apis.naver.com/cafe-web/cafe2/ArticleListV2dot1.json"
_HDR = {"Referer": "https://cafe.naver.com/"}
_club_cache: dict[str, int] = {}


def club_id(cafe_url: str) -> int:
    """'dokchi' 또는 'https://cafe.naver.com/dokchi' → 카페 번호."""
    name = cafe_url.rstrip("/").split("/")[-1]
    if name.isdigit():
        return int(name)
    if name not in _club_cache:
        r = http_get(GATE, params={"cluburl": name}, headers=_HDR)
        _club_cache[name] = int(r.json()["message"]["result"]["cafeInfoView"]["cafeId"])
    return _club_cache[name]


def cafe_board(label: str, cafe_url: str, menu_id: int, need_intern_word: bool,
               per_page: int = 50) -> list[Posting]:
    cid = club_id(cafe_url)
    r = http_get(ARTICLES, headers=_HDR, params={
        "search.clubid": cid, "search.menuid": menu_id,
        "search.queryType": "lastArticle", "search.page": 1, "search.perPage": per_page,
    })
    msg = r.json()["message"]
    if msg.get("status") != "200":
        raise RuntimeError(f"{label}: {msg.get('error')}")
    out: list[Posting] = []
    for a in msg["result"].get("articleList", []):
        title = clean(a.get("subject"))
        if a.get("isNotice") or a.get("noticeArticle"):
            continue
        ts = a.get("writeDateTimestamp")
        posted = datetime.fromtimestamp(ts / 1000, KST).isoformat(timespec="minutes") if ts else ""
        out.append(Posting(
            source=label, source_id=f"{cid}-{a['articleId']}", title=title,
            url=f"https://cafe.naver.com/ca-fe/cafes/{cid}/articles/{a['articleId']}",
            company=company_from_title(title) or company_from_first_word(title), posted_at=posted,
            deadline=deadline_from_title(title),
            extra={"board": clean(a.get("menuName")), "need_intern_word": need_intern_word},
        ))
    return out

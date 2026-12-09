"""협회 게시판 수집기: 금융투자협회(KOFIA), 한국벤처캐피탈협회(KVCA)."""
from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..common import Posting, clean, company_from_first_word, company_from_title, deadline_from_title, http_get

KOFIA_LIST = "https://www.kofia.or.kr/brd/m_96/list.do"
KVCA_LIST = "https://www.kvca.or.kr/Program/user_board/list.html"


def kofia(pages: int = 2, keyword: str = "인턴") -> list[Posting]:
    """금융투자협회 '회원사 채용안내' 게시판. 제목에 '인턴'이 든 글만 검색."""
    out: list[Posting] = []
    for page in range(1, pages + 1):
        r = http_get(KOFIA_LIST, params={"page": page, "srchTp": "0", "srchWord": keyword})
        soup = BeautifulSoup(r.text, "lxml")
        for tr in soup.select("table tbody tr"):
            tds = tr.find_all("td")
            a = tr.find("a", href=True)
            if len(tds) < 5 or not a:
                continue
            title = clean(tds[2].get_text(" "))
            href = urljoin(r.url, a["href"]).split("&srchFr")[0]
            seq = href.split("seq=")[-1].split("&")[0]
            company = company_from_title(title) or clean(tds[1].get_text(" "))
            out.append(Posting(
                source="금융투자협회", source_id=seq, title=title, url=href,
                company=company, posted_at=clean(tds[4].get_text()),
                deadline=deadline_from_title(title),
                extra={"hint": "금융"},
            ))
    return out


def kvca(pages: int = 2, keyword: str = "인턴") -> list[Posting]:
    """한국벤처캐피탈협회 '채용정보' 게시판. 제목에 '인턴'이 든 글만 검색."""
    out: list[Posting] = []
    base = {"a_gb": "board", "a_cd": 7, "a_item": 0, "sm": "3_2",
            "keyfield": "SUBJECT", "key": keyword}
    for page in range(1, pages + 1):
        r = http_get(KVCA_LIST, params={**base, "page": page})
        soup = BeautifulSoup(r.text, "lxml")
        for tr in soup.select("table tbody tr"):
            tds = tr.find_all("td")
            a = tr.find("a", href=True)
            if len(tds) < 5 or not a or "po_no=" not in a["href"]:
                continue
            title = clean(tds[2].get_text(" "))
            po_no = a["href"].split("po_no=")[-1].split("&")[0]
            url = ("https://www.kvca.or.kr/Program/user_board/listbody.html?"
                   f"a_gb=board&a_cd=7&a_item=0&sm=3_2&type=R&po_no={po_no}")
            out.append(Posting(
                source="한국벤처캐피탈협회", source_id=po_no, title=title, url=url,
                company=company_from_title(title) or company_from_first_word(title),
                posted_at=clean(tds[-1].get_text()),
                deadline=deadline_from_title(title),
                extra={"hint": "PE/VC"},
            ))
    return out

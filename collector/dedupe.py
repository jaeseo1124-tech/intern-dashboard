"""같은 공고인지 판단하는 규칙.

여러 사이트에 같은 공고가 올라오면 '먼저 발견된 것' 하나만 대시보드에 남긴다.
나중에 다른 사이트에서 같은 공고를 보면 새로 추가하지 않고, 원래 공고의
'다른 곳에도 올라옴' 목록에만 붙인다.

판단 방법
1) 회사명을 정리해서 비교 (예: '(주)한국투자증권' == '한국투자증권')
2) 제목에서 회사명·말머리·마감일·흔한 말(채용, 모집, 공고 등)을 빼고 남은 핵심 단어를 비교
3) 회사가 같고 핵심 단어가 충분히 겹치면 같은 공고로 본다
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_CORP = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\(재\)|재단법인|\(사\)|사단법인|co\.?,?\s*ltd\.?|inc\.?|corp\.?", re.I)
_NOISE = re.compile(
    r"채용\s*공고|채용|모집\s*공고|모집|공고|신규|직원|사원|안내|접수|마감|상시|"
    r"부문|분야|각|및|의|년|월|일|하반기|상반기|동계|하계|20\d\d|\d+기|\d+차", re.I)
_BRACKETS = re.compile(r"[\[\(【<{][^\]\)】>}]*[\]\)】>}]")
_NON_WORD = re.compile(r"[^0-9a-zA-Z가-힣]+")


def norm_company(name: str) -> str:
    name = _CORP.sub("", name or "")
    return _NON_WORD.sub("", name).lower()


def core_tokens(title: str, company: str = "") -> set[str]:
    t = title or ""
    t = _BRACKETS.sub(" ", t)
    if company:
        t = t.replace(company, " ")
        nc = _CORP.sub("", company).strip()
        if nc:
            t = t.replace(nc, " ")
    t = _NOISE.sub(" ", t)
    t = t.replace("인턴십", "인턴")
    words = [w.lower() for w in _NON_WORD.split(t) if len(w) >= 2]
    return set(words)


def _company_of(item: dict) -> str:
    return norm_company(item.get("company") or "")


def _raw(title: str) -> str:
    return _NON_WORD.sub("", title or "").lower()


def same_posting(a: dict, b: dict) -> bool:
    """서로 다른 사이트(또는 같은 카페의 다른 게시판)에 올라온 두 글이 같은 공고인가?"""
    # 제목이 사실상 똑같으면 같은 공고
    if SequenceMatcher(None, _raw(a["title"]), _raw(b["title"])).ratio() >= 0.92:
        return True

    ca, cb = _company_of(a), _company_of(b)
    if not (ca and cb and (ca == cb or ca in cb or cb in ca)):
        return False  # 회사가 다르거나 모르면 다른 공고

    da, db = a.get("deadline") or "", b.get("deadline") or ""
    if da and db and da != db:
        return False  # 마감일이 다르면 다른 차수/다른 직무 공고

    ta = core_tokens(a["title"], a.get("company", ""))
    tb = core_tokens(b["title"], b.get("company", ""))
    if not ta or not tb:
        # '[A증권] 인턴 채용' 처럼 핵심어가 없으면, 핵심어가 없는 쪽끼리만 같은 공고로 봄
        return not ta and not tb
    inter = len(ta & tb)
    # 한쪽 핵심어가 다른 쪽에 전부 들어 있으면 같은 공고 (사이트마다 덧붙인 말만 다른 경우)
    if inter == min(len(ta), len(tb)):
        return True
    # 아니면 대부분 겹쳐야 같은 공고 (예: '해외결제 마케팅' vs '브랜드 마케팅'은 다른 공고)
    return inter / len(ta | tb) >= 0.7


def find_duplicate(item: dict, existing: list[dict]) -> dict | None:
    for e in existing:
        if e["uid"] == item["uid"]:
            return e
    for e in existing:
        if e["source"] == item["source"] and e.get("board") == item.get("board"):
            continue  # 같은 게시판 안의 서로 다른 글은 별개 공고
        if same_posting(item, e):
            return e
    return None

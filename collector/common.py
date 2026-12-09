"""수집기 공통 도구: HTTP 요청, 공고 레코드, 텍스트 정리."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta

import requests

KST = timezone(timedelta(hours=9))

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)

_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})


def http_get(url: str, **kw) -> requests.Response:
    kw.setdefault("timeout", 20)
    r = _session.get(url, **kw)
    r.raise_for_status()
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = "utf-8"
    time.sleep(0.5)  # 사이트에 부담 주지 않도록 요청 사이 간격
    return r


def http_post(url: str, data=None, **kw) -> requests.Response:
    kw.setdefault("timeout", 20)
    r = _session.post(url, data=data, **kw)
    r.raise_for_status()
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = "utf-8"
    time.sleep(0.5)
    return r


def now_kst() -> datetime:
    return datetime.now(KST)


def clean(text: str | None) -> str:
    if not text:
        return ""
    text = text.replace("​", "").replace("&middot;", "·")
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Posting:
    source: str            # 수집처 이름 (예: "금융투자협회")
    source_id: str         # 수집처 안에서의 고유 번호
    title: str
    url: str
    company: str = ""
    posted_at: str = ""    # ISO 날짜/시간 (KST)
    deadline: str = ""     # YYYY-MM-DD, 모르면 빈 문자열
    extra: dict = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return f"{self.source}:{self.source_id}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["uid"] = self.uid
        return d


# ---------- 제목에서 정보 뽑기 ----------

_BRACKET = re.compile(r"^[\s★☆◆◇■□●○▶▷※*#\-]*(?:\[([^\]]{1,40})\]|【([^】]{1,40})】|<([^>]{1,40})>)")


_TAG_WORDS = re.compile(r"공고|채용|인턴|모집|마감|정규직|계약직|체험형|연계형|신입|경력|급구|긴급|추천|단독|공채|상시|진행중|D-?\d", re.I)


def company_from_title(title: str) -> str:
    """'[한국투자증권] 인턴 채용' → '한국투자증권'."""
    m = _BRACKET.match(title)
    if not m:
        return ""
    name = clean(next(g for g in m.groups() if g))
    name = clean(re.sub(r"\(주\)|㈜|주식회사|\(유\)|\(사\)|\(재\)", "", name))
    # '[공고]', '[인턴십]', '[체험형 인턴]' 같은 말머리는 회사명이 아님
    if _TAG_WORDS.search(name) or re.fullmatch(r"[\d\s~/.:-]+", name):
        return ""
    return name


_DEADLINE_PATTERNS = [
    # ~12/31, ~ 12.31, (~12/31 18시)
    re.compile(r"~\s*(\d{1,2})\s*[./월]\s*(\d{1,2})"),
    # 마감 12/31
    re.compile(r"마감\s*[:]?\s*(\d{1,2})\s*[./월]\s*(\d{1,2})"),
]


def deadline_from_title(title: str, ref: datetime | None = None) -> str:
    ref = ref or now_kst()
    for pat in _DEADLINE_PATTERNS:
        m = pat.search(title)
        if m:
            mon, day = int(m.group(1)), int(m.group(2))
            if not (1 <= mon <= 12 and 1 <= day <= 31):
                continue
            year = ref.year
            # 12월에 올라온 '~1/10' 공고는 다음 해 1월
            if mon < ref.month - 6:
                year += 1
            try:
                return datetime(year, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return ""


_CORP_WORD = re.compile(r"\(주\)|㈜|주식회사|\(유\)|\(사\)|\(재\)")


# 제목 첫 단어가 회사명이 아닌 흔한 낱말이면 회사로 보지 않음
_GENERIC_FIRST = re.compile(
    r"재무|회계|세무|법무|인사|총무|경영|기획|마케팅|영업|리서치|research|project|프로젝트|대학생|청년|서울|부산|글로벌|global|"
    r"ai|it|ra|sr|rm|ib|pe|vc|모집|채용|공고|안내|급구|긴급|신규|단기|장기|주니어|시니어|하반기|상반기|동계|하계",
    re.I)


def company_from_first_word(title: str) -> str:
    """'씨제이인베스트먼트 투자본부 인턴' → '씨제이인베스트먼트' (말머리 없는 제목용)."""
    t = _BRACKET.sub("", title).strip() if _BRACKET.match(title) else title.strip()
    first = t.split(" ")[0] if t else ""
    first = _CORP_WORD.sub("", first).strip("[]()<>【】_-·,")
    first = re.sub(r"(에서|에서는|에서도)$", "", first)
    if _GENERIC_FIRST.fullmatch(first):
        return ""
    if len(first) < 2 or _TAG_WORDS.search(first) or re.fullmatch(r"\d{2,4}년?|20\d\d", first):
        return ""
    return first


CLOSED_RE = re.compile(r"마감\)|\(마감|\[마감|채용\s*완료|모집\s*완료|조기\s*마감|접수\s*마감|종료\)")


def is_closed_title(title: str) -> bool:
    return bool(CLOSED_RE.search(title))


INTERN_RE = re.compile(r"인턴|intern|일경험|체험형|채용연계형", re.I)


def is_intern(text: str) -> bool:
    return bool(INTERN_RE.search(text))

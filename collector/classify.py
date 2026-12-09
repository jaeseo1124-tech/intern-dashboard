"""금융권(+컨설팅) 여부 판단 + 분야 분류 (은행 / 증권사 / 운용사 / PE·VC / 공기업 / 기타 금융사 / 컨설팅).

회사명과 제목의 키워드로 판단한다. 잘못 분류되는 회사가 있으면
config.json 의 "company_overrides" 에 '회사명: 분야'로 적으면 그게 우선한다.
"""
from __future__ import annotations

import re

CATEGORIES = ["은행", "증권사", "운용사", "PE/VC", "공기업", "기타 금융사", "컨설팅"]

# 금융 공기업·공공기관 (이름 일부만 맞아도 됨)
PUBLIC = [
    "한국은행", "금융감독원", "금감원", "산업은행", "KDB", "수출입은행", "기업은행", "IBK기업",
    "예금보험공사", "한국자산관리공사", "캠코", "KAMCO", "주택금융공사",
    "신용보증기금", "기술보증기금", "한국투자공사", "한국거래소", "KRX",
    "예탁결제원", "한국증권금융", "서민금융진흥원", "무역보험공사", "K-SURE",
    "주택도시보증공사", "국민연금", "공무원연금", "사학연금", "군인공제", "교직원공제",
    "한국벤처투자", "한국성장금융", "농업정책보험금융원", "한국조폐공사", "우체국금융",
    "금융위원회", "금융결제원", "코스콤", "한국재정정보원", "한국투자공사", "한국산업은행",
    "한국수출입은행", "중소벤처기업진흥공단", "중진공", "신용회복위원회", "보험개발원",
]
# 공공기관 모양 이름 + 금융 관련 말이 같이 있으면 금융 공기업으로 봄
PUBLIC_RE = re.compile(r"공사|공단|진흥원|공제회|보증기금")
PUBLIC_FIN = re.compile(r"금융|보증|보험|투자|연금|공제|자산|신용|예금|주택금융")

AMC = re.compile(r"자산운용|운용사|투자신탁운용|Asset\s*Management|AMC\b|에셋운용|투자자문|자산신탁", re.I)
SEC = re.compile(r"증권|투자증권|Securities|금융투자(?!협회)", re.I)
PEVC_STRONG = re.compile(
    r"벤처캐피탈|벤처투자|창업투자|인베스트먼트|Investment|벤처스\b|Ventures|프라이빗\s*에쿼티|"
    r"Private\s*Equity|Bain\s*Capital|베인\s*캐피탈|캐피탈\s*파트너스|에쿼티\s*파트너스|엔젤스|엔젤\s*투자|\bPE\b|\bVC\b|사모펀드|액셀러레이터|엑셀러레이터|Capital\s*Partners|"
    r"에쿼티|Equity\s*Partners|심사역|PEF", re.I)
PARTNERS = re.compile(r"파트너스|Partners", re.I)
INVEST_CTX = re.compile(r"투자|펀드|심사|VC|PE|딜|M&A|IB", re.I)
OTHER_FIN = re.compile(
    r"은행|뱅크|Bank|보험|생명(?!과학|공학|바이오)|화재|손해|손보|카드|캐피탈|Capital|저축은행|금융|핀테크|"
    r"신탁|리츠|REITs|자산관리|여신|상호금융|신협|새마을금고|농협|수협|회계법인|"
    r"Financial|Insurance|페이\b|Pay\b|토스|카카오뱅크|케이뱅크", re.I)
# 은행 (한국은행·산업은행·기업은행·수출입은행은 위의 공기업에서 먼저 걸러짐)
BANK = re.compile(
    r"은행|뱅크|(?<!Investment\s)\bBank\b|Banking|카카오뱅크|케이뱅크|토스뱅크|iM\s*뱅크|"
    r"\bSC\s*제일|씨티|Citi|HSBC|JP\s*Morgan\s*Chase|농협중앙회", re.I)

# 컨설팅 회사 이름 (이게 있으면 제목에 'PE', '금융'이 있어도 컨설팅으로 봄)
CONSULT_FIRM = re.compile(
    r"Kearney|커니|\bBCG\b|보스턴\s*컨설팅|McKinsey|맥킨지|Bain(?!\s*Capital)|베인(?!\s*캐피탈)|"
    r"Accenture|액센츄어|롤랜드\s*버거|Roland\s*Berger|\bL\.?E\.?K\b|아서\s*디\s*리틀|Arthur\s*D\.?\s*Little|"
    r"Oliver\s*Wyman|올리버\s*와이만|콘페리|Korn\s*Ferry|Altus|알투스|Parthenon|파르테논|"
    r"PwC\s*컨설팅|PwC\s*Consulting|Strategy\s*&|Strategy\s*Group|Deloitte\s*Consulting|딜로이트\s*컨설팅|"
    r"Monitor\s*Deloitte|Simon[\s-]*Kucher|지몬\s*쿠허|EY\s*컨설팅|KPMG\s*컨설팅|삼정\s*KPMG\s*Strategy", re.I)
# 회사 이름은 몰라도 컨설팅 공고로 보이는 말
CONSULT_WORD = re.compile(r"컨설팅|Consulting|컨설턴트|Consultant", re.I)

# 공고가 아닌 안내·팁 글
NOTICE = re.compile(r"^\s*[(\[]?\s*(TIP|팁|공지|안내|필독)\s*[)\]]", re.I)

# 금융 회사 이름 일부가 겹치지만 금융 공고가 아닌 경우를 거르는 말
NOT_FIN = re.compile(r"금융\s*IT\s*교육|교육생 모집|국비지원|부트캠프|서포터즈|대외활동|부업|월급\s*부족|수강생|강의\s*모집", re.I)


def classify(company: str, title: str, hint: str = "",
             overrides: dict[str, str] | None = None) -> str | None:
    """분야 이름을 돌려준다. 금융권·컨설팅이 아니면 None."""
    text = f"{company} {title}"
    if overrides:
        for name, cat in overrides.items():
            if name and name in text:
                return cat
    if NOT_FIN.search(text) or NOTICE.search(title):
        return None
    if any(k in text for k in PUBLIC) or (company and PUBLIC_RE.search(company) and PUBLIC_FIN.search(company)):
        return "공기업"
    if CONSULT_FIRM.search(text):
        return "컨설팅"
    if AMC.search(text):
        return "운용사"
    if SEC.search(text):
        return "증권사"
    if PEVC_STRONG.search(text):
        return "PE/VC"
    if PARTNERS.search(company or title) and (hint == "PE/VC" or INVEST_CTX.search(title)):
        return "PE/VC"
    if BANK.search(text):
        return "은행"
    if CONSULT_WORD.search(text):
        return "컨설팅"
    if OTHER_FIN.search(text):
        return "기타 금융사"
    if hint == "PE/VC":          # 벤처캐피탈협회 게시판 글은 기본적으로 PE/VC
        return "PE/VC"
    if hint == "금융":           # 금융 전용 게시판(금융투자협회, 카페 금융 게시판)
        return "기타 금융사"
    if hint == "컨설팅":         # 컨설팅 전용 게시판(아이컨 커리어)
        return "컨설팅"
    return None

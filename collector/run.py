"""모든 사이트를 한 번 돌며 공고를 모으고, 대시보드용 데이터 파일을 갱신한다.

실행:
    python -m collector.run            # 한 번만 수집
    python -m collector.run --loop 5   # 5분마다 계속 수집 (창을 켜 둬야 함)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from .classify import classify
from .common import KST, is_closed_title, is_intern, now_kst
from .dedupe import find_duplicate
from .sources.boards import kofia, kvca
from .sources.linkareer import linkareer
from .sources.naver_cafe import cafe_board
from .sources.work24 import work24

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config.json"
DATA_DIR = ROOT / "docs" / "data"
# 공고 데이터(누적 저장소): 공고가 바뀔 때만 내용이 바뀜 → 클라우드에서는 이것만 저장소에 커밋
STORE = DATA_DIR / "jobs.json"
STORE_JS = DATA_DIR / "jobs.js"      # index.html 을 더블클릭으로 열 때 쓰는 같은 데이터
# 수집 상태(마지막 수집 시각, 사이트별 결과): 매번 바뀜 → 커밋하지 않고 화면에만 씀
STATUS = DATA_DIR / "status.json"
STATUS_JS = DATA_DIR / "status.js"


def load_config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def load_store() -> dict:
    if STORE.exists():
        return json.loads(STORE.read_text(encoding="utf-8"))
    return {"jobs": [], "archived": {}}


def _write_if_changed(path: Path, text: str) -> None:
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def save_store(store: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    data = {"jobs": store["jobs"], "archived": store["archived"]}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    _write_if_changed(STORE, text)
    _write_if_changed(STORE_JS, "window.JOBS_DATA = " + text + ";\n")
    status = {"updated_at": store["updated_at"], "sources": store["sources"]}
    stext = json.dumps(status, ensure_ascii=False, indent=1)
    STATUS.write_text(stext, encoding="utf-8")
    STATUS_JS.write_text("window.JOBS_STATUS = " + stext + ";\n", encoding="utf-8")


def build_tasks(cfg: dict):
    """(수집처 이름, 수집 함수) 목록."""
    tasks = [
        ("금융투자협회", lambda: kofia()),
        ("한국벤처캐피탈협회", lambda: kvca()),
        ("링커리어", lambda: linkareer()),
        ("청년일경험포털", lambda: work24()),
    ]
    for cafe in cfg.get("cafes", []):
        if not cafe.get("url") or not cafe.get("boards"):
            continue
        for b in cafe["boards"]:
            name = f"{cafe['label']} · {b.get('name', b['menu_id'])}"

            def fn(cafe=cafe, b=b):
                items = cafe_board(cafe["label"], cafe["url"], int(b["menu_id"]),
                                   bool(b.get("need_intern_word")))
                if b.get("finance_board") or b.get("consulting_board"):
                    for p in items:
                        p.extra["hint"] = "금융" if b.get("finance_board") else "컨설팅"
                return items
            tasks.append((name, fn))
    return tasks


def accept(p, overrides) -> str | None:
    """인턴 + 금융권 공고면 분야 이름을, 아니면 None을 돌려준다."""
    need_word = p.extra.get("need_intern_word", True)
    if p.source in ("링커리어", "청년일경험포털"):
        need_word = False  # 원래 인턴/일경험 목록이라 제목 검사 불필요
    if need_word and not is_intern(p.title):
        return None
    hint = p.extra.get("hint", "")
    if p.source == "청년일경험포털" and p.extra.get("job") == "금융·회계":
        hint = hint or "금융"
    return classify(p.company, p.title, hint, overrides)


def _age_base(j: dict) -> datetime:
    """공고가 올라온 날짜(모르면 처음 발견한 날)."""
    for key in ("posted_at", "first_seen"):
        v = (j.get(key) or "")[:10]
        try:
            return datetime.fromisoformat(v).replace(tzinfo=KST)
        except ValueError:
            continue
    return now_kst()


def is_stale(j: dict, cfg: dict, now: datetime) -> bool:
    """마감이 한참 지났거나(마감일 있음), 너무 오래된(마감일 없음) 공고인가?"""
    after = timedelta(days=cfg.get("keep_days_after_deadline", 7))
    nodl = timedelta(days=cfg.get("keep_days_without_deadline", 45))
    if j.get("deadline"):
        try:
            dl = datetime.fromisoformat(j["deadline"]).replace(tzinfo=KST)
            return now - dl > after + timedelta(days=1)
        except ValueError:
            pass
    return now - _age_base(j) > nodl


def prune(jobs: list[dict], archived: dict, cfg: dict, now: datetime) -> list[dict]:
    """오래된 공고는 목록에서 빼고, 다시 새 공고로 잡히지 않도록 번호를 기억해 둔다."""
    kept = []
    for j in jobs:
        if is_stale(j, cfg, now):
            archived[j["uid"]] = now.strftime("%Y-%m-%d")
            for a in j.get("also", []):
                archived[a["uid"]] = now.strftime("%Y-%m-%d")
        else:
            kept.append(j)
    # 기억해 둔 번호도 120일 지나면 지움
    limit = (now - timedelta(days=120)).strftime("%Y-%m-%d")
    for uid in [u for u, d in archived.items() if d < limit]:
        del archived[uid]
    return kept


def run_once(verbose: bool = True) -> dict:
    cfg = load_config()
    overrides = {k: v for k, v in cfg.get("company_overrides", {}).items() if not k.startswith("_")}
    store = load_store()
    jobs: list[dict] = store["jobs"]
    archived: dict = store.get("archived", {})
    now = now_kst()
    stamp = now.isoformat(timespec="seconds")
    added = 0
    status = {}

    t_all = time.time()
    for name, fn in build_tasks(cfg):
        t0 = time.time()
        try:
            items = fn()
        except Exception as e:  # 한 사이트가 실패해도 나머지는 계속
            status[name] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300], "at": stamp}
            if verbose:
                print(f"  ✗ {name}: {e}")
                traceback.print_exc(limit=1)
            continue
        new_here = 0
        kept_here = 0
        for p in items:
            cat = accept(p, overrides)
            if not cat:
                continue
            kept_here += 1
            d = p.to_dict()
            if d["uid"] in archived:
                continue  # 예전에 정리한 공고
            d["category"] = cat
            d["board"] = p.extra.get("board", "")
            d["closed"] = is_closed_title(p.title)
            dup = find_duplicate(d, jobs)
            if dup:
                # 이미 있는 공고: 새로 추가하지 않고 '다른 곳에도 올라옴'에만 기록
                if dup["uid"] != d["uid"] and not any(a["uid"] == d["uid"] for a in dup.get("also", [])):
                    dup.setdefault("also", []).append(
                        {"uid": d["uid"], "source": d["source"], "board": d["board"],
                         "url": d["url"], "seen": stamp})
                if not dup.get("deadline") and d.get("deadline"):
                    dup["deadline"] = d["deadline"]
                if dup["uid"] == d["uid"]:
                    dup["closed"] = d["closed"]   # 같은 글이면 제목 변화(마감 표시)를 반영
                    dup["title"] = d["title"]
                continue
            d["first_seen"] = stamp
            d["also"] = []
            if is_stale(d, cfg, now):
                archived[d["uid"]] = now.strftime("%Y-%m-%d")
                continue
            jobs.append(d)
            new_here += 1
        added += new_here
        status[name] = {"ok": True, "fetched": len(items), "matched": kept_here,
                        "new": new_here, "at": stamp,
                        "sec": round(time.time() - t0, 1)}
        if verbose:
            print(f"  ✓ {name}: 가져옴 {len(items)} / 금융권 인턴 {kept_here} / 새 공고 {new_here}"
                  f" ({time.time() - t0:.1f}초)")

    jobs = prune(jobs, archived, cfg, now)
    jobs.sort(key=lambda j: j["first_seen"], reverse=True)
    store = {"updated_at": stamp, "sources": status, "jobs": jobs, "archived": archived}
    save_store(store)
    if verbose:
        print(f"[{stamp}] 새 공고 {added}건 추가, 전체 {len(jobs)}건 (총 {time.time() - t_all:.1f}초)")
    return store


LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "collector.log"
LOCK_FILE = LOG_DIR / "collector.lock"


def _open_log():
    """창 없이(작업 스케줄러로) 돌 때는 화면 대신 logs/collector.log 에 기록.
    로그가 1MB를 넘으면 예전 것은 collector.old.log 로 넘기고 새로 시작."""
    LOG_DIR.mkdir(exist_ok=True)
    if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
        LOG_FILE.replace(LOG_DIR / "collector.old.log")
    f = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f


def _acquire_lock() -> bool:
    """동시에 두 번 돌지 않도록 잠금. 10분 넘은 잠금은 비정상 종료로 보고 무시."""
    LOG_DIR.mkdir(exist_ok=True)
    if LOCK_FILE.exists() and time.time() - LOCK_FILE.stat().st_mtime > 600:
        LOCK_FILE.unlink(missing_ok=True)
    try:
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=0, help="N분마다 반복 수집")
    ap.add_argument("--log", action="store_true", help="화면 대신 logs/collector.log 에 기록")
    args = ap.parse_args(argv)
    if args.log or sys.stdout is None:   # pythonw(창 없음)로 실행되면 sys.stdout 이 없음
        _open_log()
    else:
        sys.stdout.reconfigure(encoding="utf-8")
    while True:
        start = time.time()
        if _acquire_lock():
            try:
                run_once()
            except Exception:  # 예상 못 한 오류가 나도 반복은 계속
                traceback.print_exc()
            finally:
                LOCK_FILE.unlink(missing_ok=True)
        else:
            print(f"[{now_kst().isoformat(timespec='seconds')}] 다른 수집이 진행 중이라 이번 차례는 건너뜀")
        if not args.loop:
            break
        time.sleep(max(0, args.loop * 60 - (time.time() - start)))


if __name__ == "__main__":
    main()

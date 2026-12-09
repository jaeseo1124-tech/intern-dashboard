"""모든 사이트를 한 번 돌며 공고를 모으고, 대시보드용 데이터 파일을 갱신한다.

실행:
    python -m collector.run            # 한 번만 수집
    python -m collector.run --loop 5   # 5분마다 계속 수집 (창을 켜 둬야 함)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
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


def local_source_names(cfg: dict) -> set[str]:
    """해외(GitHub) 서버에서 접속이 막혀 내 컴퓨터가 대신 수집하는 곳."""
    return set(cfg.get("local_sources", []))


def build_tasks(cfg: dict, mode: str = "all"):
    """(수집처 이름, 수집 함수) 목록.
    mode: all = 전부 / cloud = 내 컴퓨터 전용 수집처 빼고 / local = 내 컴퓨터 전용 수집처만"""
    tasks = _all_tasks(cfg)
    local = local_source_names(cfg)
    if mode == "cloud":
        tasks = [t for t in tasks if t[0] not in local]
    elif mode == "local":
        tasks = [t for t in tasks if t[0] in local]
    return tasks


def _all_tasks(cfg: dict):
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


def collect(name: str, fn, overrides: dict, stamp: str, verbose: bool):
    """한 수집처를 읽어 '인턴 + 금융권/컨설팅' 공고만 골라 돌려준다. (공고 목록, 상태)"""
    t0 = time.time()
    try:
        items = fn()
    except Exception as e:  # 한 사이트가 실패해도 나머지는 계속
        if verbose:
            print(f"  ✗ {name}: {e}")
            traceback.print_exc(limit=1)
        return [], {"ok": False, "error": f"{type(e).__name__}: {e}"[:300], "at": stamp}
    picked = []
    for p in items:
        cat = accept(p, overrides)
        if not cat:
            continue
        d = p.to_dict()
        d["category"] = cat
        d["board"] = p.extra.get("board", "")
        d["closed"] = is_closed_title(p.title)
        picked.append(d)
    st = {"ok": True, "fetched": len(items), "matched": len(picked), "at": stamp,
          "sec": round(time.time() - t0, 1)}
    return picked, st


def run_once(verbose: bool = True, mode: str = "all") -> dict:
    """mode: all = 모든 수집처 / cloud = GitHub 서버용 (내 컴퓨터가 올린 결과를 합침)
    / local = 내 컴퓨터 전용 수집처만 모아 GitHub 에 올림"""
    cfg = load_config()
    overrides = {k: v for k, v in cfg.get("company_overrides", {}).items() if not k.startswith("_")}
    now = now_kst()
    stamp = now.isoformat(timespec="seconds")
    t_all = time.time()

    if mode == "local":
        return run_local(cfg, overrides, stamp, verbose)

    store = load_store()
    jobs: list[dict] = store["jobs"]
    archived: dict = store.get("archived", {})
    added = 0
    status = {}

    def merge(d: dict) -> bool:
        """공고 하나를 저장소에 반영. 새 공고로 추가됐으면 True."""
        if d["uid"] in archived:
            return False  # 예전에 정리한 공고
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
            return False
        d = {**d, "first_seen": stamp, "also": []}
        d.pop("extra", None)
        if is_stale(d, cfg, now):
            archived[d["uid"]] = now.strftime("%Y-%m-%d")
            return False
        jobs.append(d)
        return True

    for name, fn in build_tasks(cfg, mode):
        picked, st = collect(name, fn, overrides, stamp, verbose)
        new_here = sum(merge(d) for d in picked)
        added += new_here
        st["new"] = new_here
        status[name] = st
        if verbose and st["ok"]:
            print(f"  ✓ {name}: 가져옴 {st['fetched']} / 금융권 인턴 {st['matched']} / 새 공고 {new_here}"
                  f" ({st['sec']}초)")

    if mode == "cloud":
        # 내 컴퓨터가 올려 둔 결과(해외 접속이 막힌 수집처)를 합침
        feed = load_feed()
        checked = feed.get("checked_at", "")
        stale = True
        if checked:
            stale = now - datetime.fromisoformat(checked) > timedelta(minutes=FEED_STALE_MIN)
        for name in sorted(local_source_names(cfg)):
            fst = feed.get("sources", {}).get(name)
            items = [d for d in feed.get("items", []) if d["source"] == name]
            new_here = sum(merge(d) for d in items)
            added += new_here
            if not fst:
                status[name] = {"ok": False, "via": "local", "at": stamp,
                                "error": "내 컴퓨터에서 아직 수집 결과를 올리지 않았어요"}
            elif stale:
                status[name] = {**fst, "ok": False, "via": "local", "new": new_here,
                                "error": f"내 컴퓨터가 꺼져 있어 잠시 멈춤 (마지막 수집 {checked[5:16].replace('T', ' ')})"}
            else:
                status[name] = {**fst, "via": "local", "new": new_here}
            if verbose:
                print(f"  ↳ {name} (내 컴퓨터 수집분 {len(items)}건): 새 공고 {new_here}")

    jobs = prune(jobs, archived, cfg, now)
    jobs.sort(key=lambda j: j["first_seen"], reverse=True)
    store = {"updated_at": stamp, "sources": status, "jobs": jobs, "archived": archived}
    save_store(store)
    if verbose:
        print(f"[{stamp}] 새 공고 {added}건 추가, 전체 {len(jobs)}건 (총 {time.time() - t_all:.1f}초)")
    return store


# ---------- 내 컴퓨터 → GitHub: 해외 접속이 막힌 수집처 결과 올리기 ----------

FEED = DATA_DIR / "local_feed.json"
FEED_HEARTBEAT_MIN = 30   # 공고 변화가 없어도 30분마다 한 번은 '살아 있음'을 올림
FEED_STALE_MIN = 45       # 이보다 오래 소식이 없으면 '내 컴퓨터 꺼짐'으로 표시


def load_feed() -> dict:
    if FEED.exists():
        return json.loads(FEED.read_text(encoding="utf-8"))
    return {}


def _git(*args, check=True) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    r = subprocess.run(["git", *args], cwd=ROOT, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 실패: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def run_local(cfg: dict, overrides: dict, stamp: str, verbose: bool) -> dict:
    # 1) GitHub 최신 상태 받기 (내 컴퓨터의 대시보드 데이터도 클라우드 것으로 맞춰짐)
    _git("checkout", "--", "docs/data/jobs.json", "docs/data/jobs.js", check=False)
    _git("pull", "--rebase", "--autostash", "-q", "origin", "main")

    # 2) 내 컴퓨터 전용 수집처 수집
    items, sources = [], {}
    for name, fn in build_tasks(cfg, "local"):
        picked, st = collect(name, fn, overrides, stamp, verbose)
        for d in picked:
            d.pop("extra", None)
        items += picked
        sources[name] = st
        if verbose:
            print(f"  {'✓' if st['ok'] else '✗'} {name}: 금융권 인턴 {st.get('matched', 0)}건")

    # 실패한 수집처는 지난번 결과를 유지 (일시 오류로 공고가 사라지지 않게)
    old = load_feed()
    for name, st in sources.items():
        if not st["ok"]:
            items += [d for d in old.get("items", []) if d["source"] == name]
    items.sort(key=lambda d: d["uid"])

    def sig(f):  # 공고 내용과 성공 여부만 비교 (시각은 제외)
        return json.dumps([f.get("items", []), {k: v.get("ok") for k, v in f.get("sources", {}).items()}],
                          ensure_ascii=False, sort_keys=True)

    feed = {"checked_at": stamp, "sources": sources, "items": items}
    last = old.get("checked_at", "")
    old_enough = not last or (datetime.fromisoformat(stamp) - datetime.fromisoformat(last)
                              > timedelta(minutes=FEED_HEARTBEAT_MIN))
    if sig(feed) == sig(old) and not old_enough:
        if verbose:
            print(f"[{stamp}] 내 컴퓨터 수집: 바뀐 것 없음 (올리지 않음)")
        return feed

    # 3) 바뀌었으면(또는 30분이 지났으면) GitHub 에 올림
    FEED.write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf-8")
    _git("add", "docs/data/local_feed.json")
    _git("commit", "-q", "-m", f"내 컴퓨터 수집분 갱신 {stamp[5:16].replace('T', ' ')}")
    if _git("push", "-q", "origin", "HEAD:main", check=False).returncode != 0:
        _git("pull", "--rebase", "--autostash", "-q", "origin", "main")
        _git("push", "-q", "origin", "HEAD:main")
    if verbose:
        print(f"[{stamp}] 내 컴퓨터 수집: GitHub 에 올림 ({len(items)}건)")
    return feed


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
    ap.add_argument("--mode", choices=["all", "cloud", "local"], default="all",
                    help="all: 전부 / cloud: GitHub 서버용 / local: 내 컴퓨터 전용 수집처만 모아 GitHub 에 올림")
    args = ap.parse_args(argv)
    if args.log or sys.stdout is None:   # pythonw(창 없음)로 실행되면 sys.stdout 이 없음
        _open_log()
    else:
        sys.stdout.reconfigure(encoding="utf-8")
    while True:
        start = time.time()
        if _acquire_lock():
            try:
                run_once(mode=args.mode)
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

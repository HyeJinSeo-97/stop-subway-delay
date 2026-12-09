"""공공 API 데이터 확인 스크립트.

설계서가 가정한 내용을 서울 열린데이터광장 API를 실제로 불러서 확인한다.

    uv run python scripts/check_api_data.py             # 1호선, 오늘 요일 시간표
    uv run python scripts/check_api_data.py --line 04호선 --day 2   # 4호선, 토요일 시간표

확인하는 것
  1. 위치 API: 한 번 호출로 노선 전체 열차가 오는지 (실시간 키 1회 사용)
  2. 역 목록: 노선의 역이 몇 개이고, 위치 API의 역 이름과 맞는지
  3. 시간표: 모든 역 × 상·하행이 오는지, 1,000건을 넘는 역이 있는지, 페이징이 되는지
  4. 시간 형식: 자정 넘는 열차가 00시로 오는지 24시로 오는지, 빈 시간 표기
  5. 열차번호 매칭: 위치 API 열차번호로 시간표 행을 찾을 수 있는지

원본 응답은 backend/data/api-check/<노선>/ 에 저장한다 (git 제외).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.config import settings

KST = ZoneInfo("Asia/Seoul")
REALTIME_BASE = "http://swopenAPI.seoul.go.kr/api/subway"
OPENAPI_BASE = "http://openAPI.seoul.go.kr:8088"
PAGE = 1000  # API 1회 최대 건수
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "api-check"
OUT_DIR = DATA_DIR  # main()에서 노선별 폴더로 바꾼다
WEEK_TAGS = {"1": "평일", "2": "토요일", "3": "휴일"}  # 시간표 API의 요일 구분(WEEK_TAG)
WEEK_FILE = {"1": "weekday", "2": "saturday", "3": "holiday"}
INOUT_TAGS = {"1": "상행", "2": "하행"}
SERVICE_DAY_CUTOFF = 3  # 03시 이전은 전날 운행으로 본다 (+24시간)
# 위치 API와 역 목록 API의 역 이름이 다른 경우
POSITION_NAME_ALIASES = {"서울": "서울역", "총신대입구(이수)": "총신대입구"}


def header(title: str) -> None:
    print(f"\n━━ {title} " + "━" * max(0, 60 - len(title)))


def save(name: str, data: object) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=1))


def realtime_line_name(line_num: str) -> str:
    """'01호선' -> '1호선' (위치 API는 앞의 0이 없는 이름을 쓴다)."""
    return line_num.lstrip("0")


def to_seconds(hms: str) -> int | None:
    """'HH:MM:SS' -> 초. '00:00:00'은 '시간 없음'으로 본다."""
    if not hms or hms == "00:00:00":
        return None
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def service_seconds(sec: int) -> int:
    """운행일 기준 시각: 03시 이전은 +24시간."""
    return sec + 86400 if sec < SERVICE_DAY_CUTOFF * 3600 else sec


def fmt(sec: int) -> str:
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}"


def station_name(position: dict) -> str:
    return POSITION_NAME_ALIASES.get(position["statnNm"], position["statnNm"])


def latest_per_train(rows: list[dict]) -> list[dict]:
    """같은 열차번호가 여러 번 오면 수신 시각이 가장 늦은 것만 남긴다."""
    best: dict[str, dict] = {}
    for r in rows:
        if r["trainNo"] not in best or r["recptnDt"] > best[r["trainNo"]]["recptnDt"]:
            best[r["trainNo"]] = r
    return list(best.values())


def digits(train_no: str) -> str:
    """'K1902' -> '1902', 'S902' -> '902'."""
    return re.sub(r"\D", "", train_no).lstrip("0")


async def openapi(client: httpx.AsyncClient, service: str, start: int, end: int, *args: str) -> dict:
    path = "/".join([settings.seoul_openapi_key, "json", service, str(start), str(end), *args])
    r = await client.get(f"{OPENAPI_BASE}/{path}")
    r.raise_for_status()
    body = r.json()
    return body.get(service, body.get("RESULT", body))


# ── 1. 위치 ────────────────────────────────────────────────


async def check_positions(client: httpx.AsyncClient, line_num: str) -> list[dict]:
    header("1. 위치 API (실시간 키 1회)")
    name = realtime_line_name(line_num)
    r = await client.get(f"{REALTIME_BASE}/{settings.seoul_realtime_api_key}/json/realtimePosition/0/{PAGE - 1}/{name}")
    body = r.json()
    err = body.get("errorMessage") or {}
    rows = body.get("realtimePositionList") or []
    save("positions.json", body)
    print(f"응답 코드: {err.get('code')} {err.get('message')}")
    print(f"total {err.get('total')} / 받은 행 {len(rows)} → {'한 번에 전체 수신' if err.get('total') == len(rows) else '나눠 받아야 함'}")
    if not rows:
        return rows

    updn = Counter(r["updnLine"] for r in rows)
    print(f"방향(updnLine): 0(상행·내선) {updn.get('0', 0)}대, 1(하행·외선) {updn.get('1', 0)}대")
    sttus = Counter(r["trainSttus"] for r in rows)
    print("상태(trainSttus): " + ", ".join(f"{k}={v}" for k, v in sorted(sttus.items())) + "  (0 진입 1 도착 2 출발 3 전역출발)")
    print(f"급행(directAt=1) {sum(r['directAt'] == '1' for r in rows)}대, 막차(lstcarAt=1) {sum(r['lstcarAt'] == '1' for r in rows)}대")
    dup = [k for k, v in Counter(r["trainNo"] for r in rows).items() if v > 1]
    same_station = all(len({r["statnNm"] for r in rows if r["trainNo"] == k}) == 1 for k in dup)
    print(f"같은 열차번호가 두 번 온 것: {len(dup)}대" + (f" ({'모두 같은 역, 수신 시각만 다름' if same_station else '같은 열차의 예전 기록이 함께 옴'})" if dup else ""))
    print(f"  예: {[(r['trainNo'], r['statnNm'], r['recptnDt'][11:]) for r in rows if dup and r['trainNo'] == dup[0]]}" if dup else "", end="\n" if dup else "")
    rows = latest_per_train(rows)
    print(f"중복 정리 후 {len(rows)}대 (수신 시각이 가장 늦은 것만 남김)")

    now = datetime.now(KST).replace(tzinfo=None)
    ages = sorted((now - datetime.strptime(r["recptnDt"], "%Y-%m-%d %H:%M:%S")).total_seconds() for r in rows)
    print(f"수신 시각 나이: 최소 {ages[0]:.0f}초, 중간 {ages[len(ages) // 2]:.0f}초, 최대 {ages[-1]:.0f}초")
    print(f"예: {rows[0]['trainNo']}번 {rows[0]['statnNm']} → {rows[0]['statnTnm']}행, recptnDt {rows[0]['recptnDt']}")
    return rows


# ── 2. 역 목록 ─────────────────────────────────────────────


async def check_stations(client: httpx.AsyncClient, line_num: str, positions: list[dict]) -> list[dict]:
    header("2. 역 목록 API")
    body = await openapi(client, "SearchSTNBySubwayLineInfo", 1, PAGE, " ", " ", " ", line_num)
    rows = [r for r in body.get("row", []) if r["LINE_NUM"] == line_num]
    rows.sort(key=lambda r: r["FR_CODE"])
    save("stations.json", rows)
    print(f"{line_num} 역 {len(rows)}개 (전체 응답 {body.get('list_total_count')}건 중)")
    names = {r["STATION_NM"] for r in rows}
    unknown = sorted({p["statnNm"] for p in positions} - names)
    print(f"위치 API 역 이름 중 역 목록에 없는 것: {unknown or '없음'}")
    print(f"  이름 바꿔 맞춘 것: {POSITION_NAME_ALIASES}")
    still = sorted({station_name(p) for p in positions} - names)
    if still:
        print(f"  ! 바꿔도 없는 것: {still}")
    return rows


# ── 3·4. 시간표 ────────────────────────────────────────────


async def fetch_timetable(client: httpx.AsyncClient, sem: asyncio.Semaphore, cd: str, week: str, inout: str) -> tuple[int, list[dict]]:
    """한 역·요일·방향의 시간표 전부. 1,000건이 넘으면 나눠 받는다."""
    async with sem:
        rows: list[dict] = []
        start, total = 1, None
        while total is None or start <= total:
            body = await openapi(client, "SearchSTNTimeTableByIDService", start, start + PAGE - 1, cd, week, inout)
            total = body.get("list_total_count", 0)
            rows += body.get("row", [])
            start += PAGE
        return total, rows


async def check_paging(client: httpx.AsyncClient, cd: str, nm: str, week: str) -> None:
    """작은 페이지로 나눠 받은 결과가 한 번에 받은 결과와 같은지."""
    whole = (await openapi(client, "SearchSTNTimeTableByIDService", 1, PAGE, cd, week, "1")).get("row", [])
    parts: list[dict] = []
    for s in range(1, len(whole) + 1, 100):
        parts += (await openapi(client, "SearchSTNTimeTableByIDService", s, s + 99, cd, week, "1")).get("row", [])
    key = lambda r: (r["TRAIN_NO"], r["ARRIVETIME"], r["LEFTTIME"])  # noqa: E731
    same = sorted(map(key, whole)) == sorted(map(key, parts))
    print(f"페이징 확인({nm} 상행 {len(whole)}건을 100건씩): {'한 번에 받은 것과 같음' if same else '다름!'}")


async def check_timetables(client: httpx.AsyncClient, stations: list[dict], week: str) -> dict[tuple[str, str], list[dict]]:
    header(f"3. 시간표 API ({WEEK_TAGS[week]}, 모든 역 × 상·하행)")
    sem = asyncio.Semaphore(8)
    jobs = [(s, io) for s in stations for io in ("1", "2")]
    results = await asyncio.gather(*(fetch_timetable(client, sem, s["STATION_CD"], week, io) for s, io in jobs))
    tt: dict[tuple[str, str], list[dict]] = {}
    totals: list[tuple[int, str, str]] = []
    for (s, io), (total, rows) in zip(jobs, results):
        tt[(s["STATION_NM"], io)] = rows
        totals.append((total, s["STATION_NM"], io))
        if total != len(rows):
            print(f"  ! {s['STATION_NM']} {INOUT_TAGS[io]}: total {total} / 받은 행 {len(rows)}")
    save(f"timetable_{WEEK_FILE[week]}.json", {f"{k[0]}|{k[1]}": v for k, v in tt.items()})

    print(f"호출 {len(jobs)}건, 행 {sum(t for t, *_ in totals)}건")
    empty = [f"{nm} {INOUT_TAGS[io]}" for t, nm, io in totals if t == 0]
    print(f"시간표가 비어 있는 역·방향: {empty or '없음'}")
    top = sorted(totals, reverse=True)[:3]
    print("가장 많은 역: " + ", ".join(f"{nm} {INOUT_TAGS[io]} {t}건" for t, nm, io in top))
    print(f"1,000건 넘는 역·방향: {[f'{nm} {INOUT_TAGS[io]}' for t, nm, io in totals if t > PAGE] or '없음'}")
    busiest = max(totals)
    cd = next(s["STATION_CD"] for s in stations if s["STATION_NM"] == busiest[1])
    await check_paging(client, cd, busiest[1], week)
    return tt


def check_time_format(tt: dict[tuple[str, str], list[dict]]) -> None:
    header("4. 시간 형식")
    rows = [r for v in tt.values() for r in v]
    no_arrive = [r for r in rows if r["ARRIVETIME"] == "00:00:00"]
    origin = sum(r["STATION_CD"] == r["ORIGINSTATION"] for r in no_arrive)
    print(f"ARRIVETIME=00:00:00 {len(no_arrive)}건: 출발역 {origin}건, 급행이 서지 않고 지나가는 역 {len(no_arrive) - origin}건 "
          f"(그중 급행 {sum(r['EXPRESS_YN'] == 'D' for r in no_arrive if r['STATION_CD'] != r['ORIGINSTATION'])}건)")
    print(f"LEFTTIME=00:00:00 {sum(r['LEFTTIME'] == '00:00:00' for r in rows)}건 (종착역)")
    hours = Counter(int(t[:2]) for r in rows for t in (r["ARRIVETIME"], r["LEFTTIME"]) if t != "00:00:00")
    print("시(hour) 분포: " + " ".join(f"{h:02d}:{hours[h]}" for h in sorted(hours)))
    print(f"24시 이상으로 적힌 시간: {sum(v for h, v in hours.items() if h >= 24)}건")
    late = [r for r in rows if (t := to_seconds(r["LEFTTIME"]) or to_seconds(r["ARRIVETIME"])) and t < SERVICE_DAY_CUTOFF * 3600]
    over24 = [r for r in rows if r["LEFTTIME"] >= "24" or r["ARRIVETIME"] >= "24"]
    if late:
        print(f"03시 이전(00~02시)으로 적힌 시각 {len(late)}건 → 시간표에 +24시간 규칙 필요")
    else:
        print("00~02시로 적힌 시각 없음 → 자정 넘는 열차는 시간표에 이미 24·25시로 적혀 옴")
        print("  → +24시간은 시간표가 아니라 '현재 시각'에만 적용 (00:10 → 24:10으로 비교)")
    for r in sorted(late or over24, key=lambda r: max(r["LEFTTIME"], r["ARRIVETIME"]))[-3:]:
        print(f"  예: {r['STATION_NM']} {r['TRAIN_NO']} 도착 {r['ARRIVETIME']} 출발 {r['LEFTTIME']} {r['SUBWAYSNAME']}→{r['SUBWAYENAME']}")
    trains = Counter(re.sub(r"\d", "", r["TRAIN_NO"]) or "(숫자만)" for r in rows)
    print("열차번호 앞글자: " + ", ".join(f"{k} {v}건" for k, v in trains.most_common()))
    print("EXPRESS_YN 값: " + ", ".join(f"{k or '(빈칸)'} {v}건" for k, v in Counter(r["EXPRESS_YN"] for r in rows).most_common()))


def first_last(rows: list[dict]) -> tuple[str, str, dict[str, str]]:
    """운행일 기준 첫차·막차, 그리고 종착역별 막차.

    이 역에서 운행이 끝나는 열차(LEFTTIME 00:00:00)와 서지 않고 지나가는 급행
    (출발역이 아닌데 ARRIVETIME 00:00:00, 출발 시각만 통과 시각으로 적힘)은 탈 수 없으니 뺀다.
    """
    times = []
    for r in rows:
        if r["ARRIVETIME"] == "00:00:00" and r["STATION_CD"] != r["ORIGINSTATION"]:
            continue
        t = to_seconds(r["LEFTTIME"])
        if t is not None:
            times.append((service_seconds(t), r["SUBWAYENAME"]))
    times.sort()
    by_dest: dict[str, int] = {}
    for t, dest in times:
        by_dest[dest] = t
    return fmt(times[0][0]), fmt(times[-1][0]), {d: fmt(t) for d, t in sorted(by_dest.items(), key=lambda x: -x[1])}


def show_first_last(tt: dict[tuple[str, str], list[dict]], names: list[str]) -> None:
    print("\n첫차·막차 (이 역에서 탈 수 있는 열차 기준, 24시 넘으면 다음 날 새벽):")
    for nm in names:
        for io in ("1", "2"):
            rows = tt.get((nm, io))
            if not rows:
                print(f"  {nm} {INOUT_TAGS[io]}: 시간표 없음 (역 이름 확인)")
                continue
            if all(r["LEFTTIME"] == "00:00:00" for r in rows):
                print(f"  {nm} {INOUT_TAGS[io]}: 이 방향은 모두 이 역에서 끝나는 열차 (종점)")
                continue
            first, last, by_dest = first_last(rows)
            dests = ", ".join(f"{d} {t}" for d, t in list(by_dest.items())[:4])
            print(f"  {nm} {INOUT_TAGS[io]}: 첫차 {first}, 막차 {last} | 종착역별 막차: {dests}")


# ── 5. 열차번호 매칭 ───────────────────────────────────────


def check_matching(positions: list[dict], tt: dict[tuple[str, str], list[dict]]) -> None:
    header("5. 위치 열차번호 ↔ 시간표 매칭")
    if not positions:
        print("위치 데이터가 없어 건너뜀")
        return
    for mapping, label in ((("0", "1"), ("1", "2")), "updnLine 0→INOUT 1, 1→2"), ((("0", "2"), ("1", "1")), "updnLine 0→INOUT 2, 1→1"):
        m = dict(mapping)
        hit = 0
        for p in positions:
            rows = tt.get((station_name(p), m[p["updnLine"]]), [])
            hit += any(digits(r["TRAIN_NO"]) == p["trainNo"].lstrip("0") for r in rows)
        print(f"{label}: {hit}/{len(positions)}대가 지금 역의 시간표에서 찾아짐")
    anywhere = {digits(r["TRAIN_NO"]) for v in tt.values() for r in v}
    missing = [p for p in positions if p["trainNo"].lstrip("0") not in anywhere]
    collide = sum(v > 1 for rows in tt.values() for v in Counter(digits(r["TRAIN_NO"]) for r in rows).values())
    print(f"한 역·방향 안에서 앞글자(K·S)만 빼면 번호가 겹치는 경우: {collide}건 → {'숫자만으로 매칭해도 안전' if not collide else '앞글자 구분 필요'}")
    print(f"어느 역 시간표에도 없는 열차번호: {len(missing)}대" + (f" 예: {[(p['trainNo'], p['statnNm'], p['statnTnm']) for p in missing[:5]]}" if missing else ""))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--line", default="01호선", help="역 목록 기준 노선 이름 (예: 01호선, 04호선)")
    ap.add_argument("--day", default=None, choices=list(WEEK_TAGS), help="1 평일, 2 토요일, 3 휴일 (기본: 오늘)")
    ap.add_argument("--sample", nargs="*", default=["금정", "병점", "서울역", "구로"], help="첫차·막차를 보여줄 역")
    args = ap.parse_args()
    global OUT_DIR
    OUT_DIR = DATA_DIR / args.line
    if not settings.seoul_realtime_api_key or not settings.seoul_openapi_key:
        raise SystemExit("backend/.env 에 SEOUL_REALTIME_API_KEY, SEOUL_OPENAPI_KEY 를 넣어 주세요.")
    week = args.day or {5: "2", 6: "3"}.get(datetime.now(KST).weekday(), "1")

    print(f"{args.line} · {WEEK_TAGS[week]} 시간표 · {datetime.now(KST):%Y-%m-%d %H:%M} KST")
    async with httpx.AsyncClient(timeout=30) as client:
        positions = await check_positions(client, args.line)
        stations = await check_stations(client, args.line, positions)
        tt = await check_timetables(client, stations, week)
    check_time_format(tt)
    show_first_last(tt, args.sample)
    check_matching(positions, tt)
    print(f"\n원본 응답: {OUT_DIR}")


if __name__ == "__main__":
    asyncio.run(main())

"""탈 열차 찾기를 실제 시간표로 확인해 보기.

    uv run python scripts/try_rides.py 금정 병점                       # 지금 시각
    uv run python scripts/try_rides.py 금정 병점 --at 08:46            # 8시 46분
    uv run python scripts/try_rides.py 병점 인천 --via 수원 --at 08:46  # 경유역
    uv run python scripts/try_rides.py 서울역 인천 --at 23:50 --day saturday

먼저 scripts/build_timetable.py 로 backend/data/timetable/01호선.json 을 만들어 두어야 한다.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.timetable.search import AHEAD_WINDOW, PAST_WINDOW, Journey, around, drop_overtaken, journeys, service_day

BACKEND = Path(__file__).resolve().parent.parent
LINE_JSON = BACKEND.parent / "shared" / "lines" / "line1.json"
TIMETABLE = BACKEND / "data" / "timetable" / "01호선.json"


def hm(secs: int) -> str:
    """초 -> '8시 52분'. 24시가 넘으면 다시 0시부터."""
    h, m = divmod(secs // 60, 60)
    return f"{h % 24}시 {m}분"


def show(j: Journey, now: int, names: dict[str, str]) -> str:
    when = f"{(j.depart - now) // 60}분 뒤" if j.depart >= now else f"{(now - j.depart) // 60}분 전"
    trains = " → ".join(f"{r.destination}행{' 급행' if r.express else ''} {r.train_no}" for r in j.legs)
    line = f"{hm(j.depart)} ({when}) → {hm(j.arrive)} 도착, {j.duration // 60}분 · {trains}"
    if j.transfer_at:
        line += f"\n      {names[j.transfer_at]}에서 {hm(j.legs[0].arrive)} 내려 {hm(j.legs[1].depart)}에 갈아탐"
    if j.via:
        how = "갈아타는 역" if j.via.transfer else ("섬" if j.via.stop else "서지 않고 지나감")
        line += f"\n      경유역 {hm(j.via.time)} ({how})"
    return line


def main() -> None:
    ap = argparse.ArgumentParser(description="탈 열차 찾기 확인")
    ap.add_argument("from_name")
    ap.add_argument("to_name")
    ap.add_argument("--via", help="경유역 이름")
    ap.add_argument("--at", help="HH:MM (없으면 지금)")
    ap.add_argument("--day", choices=["weekday", "saturday", "holiday"], help="없으면 오늘 요일")
    args = ap.parse_args()

    line = json.loads(LINE_JSON.read_text())
    codes = {s["name"]: s["id"] for s in line["stations"]}
    for alias, name in line["aliases"].items():  # '서울' → '서울역' 같은 다른 이름
        codes[alias] = codes[name]
    names = {s["id"]: s["name"] for s in line["stations"]}
    try:
        from_code, to_code = codes[args.from_name], codes[args.to_name]
        via_code = codes[args.via] if args.via else None
    except KeyError as e:
        raise SystemExit(f"1호선에 없는 역이에요: {e.args[0]}") from e

    now_dt = datetime.now(ZoneInfo("Asia/Seoul"))
    if args.at:
        h, m = (int(x) for x in args.at.split(":"))
        now_dt = now_dt.replace(hour=h, minute=m, second=0)
    day, now = service_day(now_dt)
    day = args.day or day

    trains = json.loads(TIMETABLE.read_text())["days"][day]
    found = journeys(trains, from_code, to_code, via_code, start=now - PAST_WINDOW, end=now + AHEAD_WINDOW)
    past, upcoming = around(drop_overtaken(found), now)

    via = f" (경유 {args.via})" if args.via else ""
    print(f"{args.from_name} → {args.to_name}{via}, {day} {hm(now)} 기준\n")
    print("이미 떠난 열차 (가까운 것부터)")
    for j in past[:2]:
        print("  " + show(j, now, names))
    print("앞으로 탈 열차")
    for j in upcoming[:5]:
        print("  " + show(j, now, names))
    if not upcoming:
        print("  (3시간 안에 가는 열차가 없어요)")


if __name__ == "__main__":
    main()

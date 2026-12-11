"""탈 열차 찾기를 실제 시간표로 확인해 보기.

    uv run python scripts/try_rides.py 금정 병점                 # 지금 시각
    uv run python scripts/try_rides.py 금정 병점 --at 08:46      # 8시 46분
    uv run python scripts/try_rides.py 서울역 인천 --at 23:50 --day saturday

먼저 scripts/build_timetable.py 로 backend/data/timetable/01호선.json 을 만들어 두어야 한다.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.timetable.search import Ride, around, direct_rides, drop_overtaken, service_day

BACKEND = Path(__file__).resolve().parent.parent
LINE_JSON = BACKEND.parent / "shared" / "lines" / "line1.json"
TIMETABLE = BACKEND / "data" / "timetable" / "01호선.json"


def hm(secs: int) -> str:
    """초 -> '8시 52분'. 24시가 넘으면 다시 0시부터."""
    h, m = divmod(secs // 60, 60)
    return f"{h % 24}시 {m}분"


def show(r: Ride, now: int) -> str:
    kind = "급행" if r.express else "일반"
    when = f"{(r.depart - now) // 60}분 뒤" if r.depart >= now else f"{(now - r.depart) // 60}분 전"
    return f"{hm(r.depart)} ({when}) → {hm(r.arrive)} 도착, {r.duration // 60}분 · {r.destination}행 {kind} {r.train_no}"


def main() -> None:
    ap = argparse.ArgumentParser(description="탈 열차 찾기 확인")
    ap.add_argument("from_name")
    ap.add_argument("to_name")
    ap.add_argument("--at", help="HH:MM (없으면 지금)")
    ap.add_argument("--day", choices=["weekday", "saturday", "holiday"], help="없으면 오늘 요일")
    args = ap.parse_args()

    line = json.loads(LINE_JSON.read_text())
    codes = {s["name"]: s["id"] for s in line["stations"]}
    for alias, name in line["aliases"].items():  # '서울' → '서울역' 같은 다른 이름
        codes[alias] = codes[name]
    try:
        from_code, to_code = codes[args.from_name], codes[args.to_name]
    except KeyError as e:
        raise SystemExit(f"1호선에 없는 역이에요: {e.args[0]}") from e

    now_dt = datetime.now(ZoneInfo("Asia/Seoul"))
    if args.at:
        h, m = (int(x) for x in args.at.split(":"))
        now_dt = now_dt.replace(hour=h, minute=m, second=0)
    day, now = service_day(now_dt)
    day = args.day or day

    trains = json.loads(TIMETABLE.read_text())["days"][day]
    past, upcoming = around(drop_overtaken(direct_rides(trains, from_code, to_code)), now)

    print(f"{args.from_name} → {args.to_name}, {day} {hm(now)} 기준\n")
    print("이미 떠난 열차 (가까운 것부터)")
    for r in past[:2]:
        print("  " + show(r, now))
    print("앞으로 탈 열차")
    for r in upcoming[:5]:
        print("  " + show(r, now))
    if not upcoming:
        print("  (3시간 안에 바로 가는 열차가 없어요)")


if __name__ == "__main__":
    main()

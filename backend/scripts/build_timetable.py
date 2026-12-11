"""시간표 파일 만들기.

한 노선의 모든 역 × 상·하행 × 평일·토요일·휴일 시간표를 공공 API에서 받아
열차별 정차 목록으로 묶어 backend/data/timetable/<노선>.json 에 저장한다(git 제외).

    uv run python scripts/build_timetable.py               # 1호선
    uv run python scripts/build_timetable.py --line 04호선

일반 인증키만 쓴다(시간표 API는 호출 횟수 제한 없음). 1호선은 102역 × 2방향 × 3요일 = 612회 호출.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.sources.seoul_openapi import WEEK_TAGS, fetch_all_stations, fetch_line_timetables
from app.timetable.build import TimetableBuildError, build_timetable

KST = ZoneInfo("Asia/Seoul")
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "timetable"


async def main() -> None:
    ap = argparse.ArgumentParser(description="시간표 파일 만들기")
    ap.add_argument("--line", default="01호선", help="역 목록 API의 노선 이름 (예: 01호선, 04호선)")
    args = ap.parse_args()
    if not settings.seoul_openapi_key:
        raise SystemExit("backend/.env 에 SEOUL_OPENAPI_KEY 를 넣어 주세요.")

    async with httpx.AsyncClient(timeout=30) as client:
        stations = [s for s in await fetch_all_stations(client) if s["LINE_NUM"] == args.line]
        if not stations:
            raise SystemExit(f"{args.line} 역을 찾지 못했어요. 노선 이름을 확인해 주세요.")
        codes = [s["STATION_CD"] for s in stations]
        rows_by_week: dict[str, list[dict]] = {}
        for week, name in WEEK_TAGS.items():
            print(f"{args.line} {name} 시간표 받는 중 (역 {len(codes)}개 × 상·하행 = {len(codes) * 2}회)")
            rows_by_week[week] = await fetch_line_timetables(client, codes, week=week)

    try:
        data = build_timetable(args.line, rows_by_week, datetime.now(KST).date().isoformat())
    except TimetableBuildError as e:
        raise SystemExit(f"만들 수 없어요: {e}") from e

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{args.line}.json"
    out.write_text(json.dumps(data, ensure_ascii=False))

    print(f"\n저장: {out} ({out.stat().st_size // 1024} KB)")
    for day, trains in data["days"].items():
        express = sum(t["express"] for t in trains)
        stops = sum(len(t["stops"]) for t in trains)
        print(f"  {day}: 열차 {len(trains)}대 (급행 {express}대), 정차·통과 {stops}곳")


if __name__ == "__main__":
    asyncio.run(main())

"""시간표 파일 만들기 (I/O 없는 계산).

입력: 시간표 API 행(역 × 방향 × 요일). 출력: 열차별 정차 목록을 담은 dict.

    {"version": 1, "line_num": "01호선", "generated": "2026-12-11",
     "days": {"weekday": [열차, ...], "saturday": [...], "holiday": [...]}}

    열차 = {"train_no": "K1907", "direction": "down", "express": true,
            "origin": "청량리", "destination": "천안",
            "stops": [{"station": "0158", "arrive": null, "depart": 28140, "stop": true}, ...]}

시각은 그날 0시부터 센 초. 자정 넘은 열차는 API가 24·25시로 주므로 86400보다 커진다.
"""

from __future__ import annotations

from collections import defaultdict

from app.lines.build import to_seconds

SCHEMA_VERSION = 1
DIRECTIONS = {"1": "up", "2": "down"}  # 시간표 API의 INOUT_TAG: 1 상행, 2 하행
DAYS = {"1": "weekday", "2": "saturday", "3": "holiday"}  # WEEK_TAG


class TimetableBuildError(ValueError):
    pass


def is_pass(row: dict) -> bool:
    """급행이 서지 않고 지나가는 역: 출발역이 아닌데 도착 시각이 비어 있다(LEFTTIME은 지나가는 시각)."""
    return row["ARRIVETIME"] == "00:00:00" and row["STATION_CD"] != row["ORIGINSTATION"]


def stop_time(stop: dict) -> int:
    """정렬용 시각: 출발 시각, 없으면(종착역) 도착 시각."""
    return stop["depart"] if stop["depart"] is not None else stop["arrive"]


def build_trains(rows: list[dict]) -> list[dict]:
    """시간표 행을 열차(열차번호 + 방향)별로 묶고, 정차 목록을 시각 순서로."""
    by_train: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        by_train[(r["TRAIN_NO"], r["INOUT_TAG"])].append(r)

    trains = []
    for (train_no, inout), group in by_train.items():
        stops = []
        for r in group:
            passing = is_pass(r)
            arrive = None if passing else to_seconds(r["ARRIVETIME"])
            depart = to_seconds(r["LEFTTIME"])
            if arrive is None and depart is None:
                raise TimetableBuildError(f"{train_no} {r['STATION_NM']}: 도착·출발 시각이 모두 비어 있어요")
            stops.append({"station": r["STATION_CD"], "arrive": arrive, "depart": depart, "stop": not passing})
        stops.sort(key=stop_time)

        first = group[0]
        trains.append(
            {
                "train_no": train_no,
                "direction": DIRECTIONS[inout],
                "express": first["EXPRESS_YN"] != "G",  # G 일반, D 급행
                "origin": first["SUBWAYSNAME"],
                "destination": first["SUBWAYENAME"],
                "stops": stops,
            }
        )
    trains.sort(key=lambda t: stop_time(t["stops"][0]))
    return trains


def build_timetable(line_num: str, rows_by_week: dict[str, list[dict]], generated_on: str) -> dict:
    """요일 구분('1','2','3')별 행 -> 저장할 dict."""
    return {
        "version": SCHEMA_VERSION,
        "line_num": line_num,
        "generated": generated_on,
        "days": {DAYS[week]: build_trains(rows) for week, rows in rows_by_week.items()},
    }

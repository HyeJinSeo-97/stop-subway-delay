"""노선 JSON 계산 테스트 (가상 노선).

    A ─ B ─ C ─ D        본선 A(위) → D(아래)
            └─ E ─ F     C에서 갈라지는 지선
"""

import pytest

from app.lines.build import LineBuildError, build_line, check_trips_follow_line, path_between, realtime_ids_from_positions

LINE_NUM = "99호선"
NAMES = ["A", "B", "C", "D", "E", "F"]


def station_rows() -> list[dict]:
    return [{"STATION_NM": n, "STATION_CD": f"9{i}", "FR_CODE": str(i), "LINE_NUM": LINE_NUM} for i, n in enumerate(NAMES)]


def trip(no: str, inout: str, stops: list[tuple[str, str, str]], express: str = "G") -> list[dict]:
    """stops: (역, 도착, 출발). 끝을 맞추려고 출발역 도착·종착역 출발은 00:00:00."""
    dest = stops[-1][0]
    return [
        {"TRAIN_NO": no, "INOUT_TAG": inout, "STATION_NM": n, "ARRIVETIME": a, "LEFTTIME": d, "EXPRESS_YN": express, "SUBWAYENAME": dest}
        for n, a, d in stops
    ]


def timetable() -> list[dict]:
    return [
        # 하행: A → D (본선), A → F (지선)
        *trip("K1", "2", [("A", "00:00:00", "06:00:00"), ("B", "06:02:00", "06:02:30"), ("C", "06:05:00", "06:05:30"), ("D", "06:08:00", "00:00:00")]),
        *trip("K3", "2", [("A", "00:00:00", "06:10:00"), ("B", "06:12:00", "06:12:30"), ("C", "06:15:00", "06:15:30"), ("E", "06:17:30", "06:18:00"), ("F", "06:21:00", "00:00:00")]),
        # 상행: D → A, 자정 넘는 막차
        *trip("S2", "1", [("D", "00:00:00", "24:10:00"), ("C", "24:12:30", "24:13:00"), ("B", "24:15:00", "24:15:30"), ("A", "24:17:30", "00:00:00")]),
        # 급행: B를 건너뜀 (이웃 관계 계산에서 빠져야 함)
        *trip("K5", "2", [("A", "00:00:00", "07:00:00"), ("C", "07:04:00", "07:04:30"), ("D", "07:07:00", "00:00:00")], express="D"),
    ]


def manual() -> dict:
    return {
        "line": {"id": "99", "name": "99호선", "line_num": LINE_NUM, "realtime_name": "99호선", "realtime_subway_id": "1099"},
        "main": {"top": "A", "bottom": "D"},
        "branches": {"F": {"id": "ef", "name": "EF 지선", "style": "stub"}},
        "operators": {"default": "korail", "names": {"korail": "코레일", "seoul_metro": "서울교통공사"}, "seoul_metro": ["B"]},
        "sections": [{"id": "n", "name": "북", "ranges": [["A", "B"]]}, {"id": "s", "name": "남", "ranges": [["C", "D"], ["E", "F"]]}],
        "aliases": {"에이": "A"},
    }


def build(**overrides) -> dict:
    args = dict(
        manual=manual(),
        line_stations=station_rows(),
        all_stations=[*station_rows(), {"STATION_NM": "C", "STATION_CD": "x", "FR_CODE": "x", "LINE_NUM": "02호선"}],
        timetable=timetable(),
        timetable_day="weekday",
        realtime_ids={"A": "1099000001"},
        generated_on="2026-12-08",
    )
    return build_line(**(args | overrides))


def names(line: dict, ids: list[str]) -> list[str]:
    by_id = {s["id"]: s["name"] for s in line["stations"]}
    return [by_id[i] for i in ids]


def test_main_line_and_branch() -> None:
    line = build()
    main, branch = line["branches"]
    assert names(line, main["stations"]) == ["A", "B", "C", "D"]
    assert names(line, branch["stations"]) == ["E", "F"]
    assert names(line, [branch["from"]]) == ["C"]
    assert branch["style"] == "stub"


def test_run_seconds_per_direction() -> None:
    line = build()
    seg = {tuple(names(line, [s["from"], s["to"]])): s for s in line["segments"]}
    # B 출발 06:02:30 → C 도착 06:05:00 = 150초 (하행), C 출발 24:13:00 → B 도착 24:15:00 = 120초 (상행, 자정 넘김)
    assert seg[("B", "C")]["run_seconds"] == {"down": 150, "up": 120}
    # 지선은 하행만 다님
    assert seg[("C", "E")]["run_seconds"] == {"down": 120, "up": None}
    # 급행 K5 의 A → C 는 이웃 관계도, 운행 시간도 만들지 않는다
    assert ("A", "C") not in seg


def test_station_fields() -> None:
    line = build()
    st = {s["name"]: s for s in line["stations"]}
    assert st["B"]["operator"] == "seoul_metro" and st["A"]["operator"] == "korail"
    assert st["C"]["transfers"] == ["02호선"] and st["C"]["junction"]
    assert st["D"]["terminal"] and st["F"]["terminal"] and not st["B"]["terminal"]
    assert st["A"]["realtime_id"] == "1099000001" and st["B"]["realtime_id"] is None


def test_sections_cover_every_station_once() -> None:
    line = build()
    assert [names(line, s["stations"]) for s in line["sections"]] == [["A", "B"], ["C", "D", "E", "F"]]


def test_section_gap_is_an_error() -> None:
    m = manual()
    m["sections"] = [{"id": "n", "name": "북", "ranges": [["A", "B"]]}]
    with pytest.raises(LineBuildError, match="빠진 역"):
        build(manual=m)


def test_unknown_branch_end_is_an_error() -> None:
    m = manual()
    m["branches"] = {}
    with pytest.raises(LineBuildError, match="지선 끝 역"):
        build(manual=m)


def test_station_missing_from_timetable_is_an_error() -> None:
    rows = [*station_rows(), {"STATION_NM": "Z", "STATION_CD": "9z", "FR_CODE": "z", "LINE_NUM": LINE_NUM}]
    with pytest.raises(LineBuildError, match="시간표에 없음"):
        build(line_stations=rows)


def test_trips_follow_line() -> None:
    line = build()
    assert check_trips_follow_line(line, timetable()) == []
    # D → E 로 바로 가는 열차는 C 에서 방향을 꺾는다 (본선 아래 → 지선 아래): 노선을 벗어난 경로
    bad = trip("X9", "2", [("D", "00:00:00", "08:00:00"), ("E", "08:03:00", "00:00:00")])
    assert check_trips_follow_line(line, bad) == ["D → E: 노선을 벗어난 경로"]


def test_path_between() -> None:
    parent = {"A": None, "B": "A", "C": "B", "D": "C", "E": "C", "F": "E"}
    assert path_between(parent, "D", "F") == ["D", "C", "E", "F"]
    assert path_between(parent, "A", "D") == ["A", "B", "C", "D"]


def test_realtime_ids_use_aliases() -> None:
    rows = [{"statnNm": "에이", "statnId": "1099000001", "statnTnm": "D", "statnTid": "1099000004"}]
    assert realtime_ids_from_positions(rows, {"에이": "A"}) == {"A": "1099000001", "D": "1099000004"}

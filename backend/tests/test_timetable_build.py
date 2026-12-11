"""시간표 파일 계산 테스트 (가상 노선 A ─ B ─ C).

일반 열차 T1: A → B → C (모든 역에 섬)
급행 열차 X1: A → C (B는 서지 않고 지나감)
"""

import pytest

from app.timetable.build import TimetableBuildError, build_timetable, build_trains


def row(no: str, station: str, arrive: str, depart: str, express: str = "G", inout: str = "2") -> dict:
    """시간표 API 한 행. 출발역(A)은 도착 시각, 종착역(C)은 출발 시각이 00:00:00."""
    return {
        "TRAIN_NO": no,
        "INOUT_TAG": inout,
        "STATION_CD": station,
        "STATION_NM": station,
        "ARRIVETIME": arrive,
        "LEFTTIME": depart,
        "ORIGINSTATION": "A",
        "EXPRESS_YN": express,
        "SUBWAYSNAME": "A역",
        "SUBWAYENAME": "C역",
    }


def rows() -> list[dict]:
    # 일부러 순서를 섞어 둔다: 계산이 시각 순서로 다시 정렬해야 한다
    return [
        row("T1", "C", "08:10:00", "00:00:00"),
        row("T1", "A", "00:00:00", "08:00:00"),
        row("T1", "B", "08:04:00", "08:04:30"),
        row("X1", "A", "00:00:00", "08:02:00", express="D"),
        row("X1", "B", "00:00:00", "08:05:00", express="D"),  # 지나가는 역
        row("X1", "C", "08:09:00", "00:00:00", express="D"),
    ]


def test_trains_are_grouped_and_sorted() -> None:
    trains = build_trains(rows())
    assert [t["train_no"] for t in trains] == ["T1", "X1"]  # 출발 시각 순서
    t1 = trains[0]
    assert [s["station"] for s in t1["stops"]] == ["A", "B", "C"]
    assert t1["stops"][0] == {"station": "A", "arrive": None, "depart": 8 * 3600, "stop": True}
    assert t1["stops"][-1]["depart"] is None


def test_train_details() -> None:
    t1, x1 = build_trains(rows())
    assert (t1["direction"], t1["express"], t1["origin"], t1["destination"]) == ("down", False, "A역", "C역")
    assert x1["express"] is True


def test_express_passes_without_stopping() -> None:
    x1 = build_trains(rows())[1]
    b = x1["stops"][1]
    assert b["station"] == "B"
    assert b["stop"] is False and b["arrive"] is None
    assert b["depart"] == 8 * 3600 + 5 * 60  # 지나가는 시각은 남겨 둔다(팝업 노선도의 '통과')


def test_after_midnight_keeps_order() -> None:
    late = [
        row("N1", "A", "00:00:00", "23:58:00"),
        row("N1", "B", "24:02:00", "24:02:30"),
        row("N1", "C", "24:06:00", "00:00:00"),
    ]
    stops = build_trains(late)[0]["stops"]
    assert [s["station"] for s in stops] == ["A", "B", "C"]
    assert stops[-1]["arrive"] == 24 * 3600 + 6 * 60


def test_missing_times_raise() -> None:
    broken = rows() + [row("T1", "D", "00:00:00", "00:00:00")]
    broken[-1]["ORIGINSTATION"] = "D"  # 출발역이라 '지나감'으로도 볼 수 없는 행
    with pytest.raises(TimetableBuildError):
        build_trains(broken)


def test_build_timetable_names_days() -> None:
    data = build_timetable("99호선", {"1": rows(), "3": rows()[:3]}, "2026-12-11")
    assert data["line_num"] == "99호선"
    assert set(data["days"]) == {"weekday", "holiday"}
    assert len(data["days"]["holiday"]) == 1

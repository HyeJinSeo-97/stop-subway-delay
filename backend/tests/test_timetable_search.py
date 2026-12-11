"""탈 열차 찾기 테스트 (가상 노선 A ─ B ─ C ─ D).

T1 일반 하행 8:00 A → D (모든 역에 섬)
X1 급행 하행 8:03 A → D (B는 지나감). C·D에서 T1을 앞지름
T2 일반 하행 8:20 A → D
U1 일반 상행 8:00 D → A (반대 방향)
"""

from datetime import date, datetime

from app.timetable.search import around, direct_rides, drop_overtaken, service_day


def hm(h: int, m: int) -> int:
    return h * 3600 + m * 60


def train(no: str, stops: list[tuple], express: bool = False, direction: str = "down") -> dict:
    """stops: (역, 도착, 출발, 서는지). 시각은 hm() 값이나 None."""
    return {
        "train_no": no,
        "direction": direction,
        "express": express,
        "origin": stops[0][0] + "역",
        "destination": stops[-1][0] + "역",
        "stops": [{"station": s, "arrive": a, "depart": d, "stop": k} for s, a, d, k in stops],
    }


TRAINS = [
    train("T1", [("A", None, hm(8, 0), True), ("B", hm(8, 5), hm(8, 5), True),
                 ("C", hm(8, 10), hm(8, 10), True), ("D", hm(8, 15), None, True)]),
    train("X1", [("A", None, hm(8, 3), True), ("B", None, hm(8, 6), False),
                 ("C", hm(8, 9), hm(8, 9), True), ("D", hm(8, 12), None, True)], express=True),
    train("T2", [("A", None, hm(8, 20), True), ("B", hm(8, 25), hm(8, 25), True),
                 ("C", hm(8, 30), hm(8, 30), True), ("D", hm(8, 35), None, True)]),
    train("U1", [("D", None, hm(8, 0), True), ("C", hm(8, 5), hm(8, 5), True),
                 ("B", hm(8, 10), hm(8, 10), True), ("A", hm(8, 15), None, True)], direction="up"),
]


def test_express_does_not_count_where_it_passes() -> None:
    rides = direct_rides(TRAINS, "A", "B")
    assert [r.train_no for r in rides] == ["T1", "T2"]  # X1은 B를 지나가기만 함


def test_ride_times_and_positions() -> None:
    x1 = [r for r in direct_rides(TRAINS, "A", "C") if r.train_no == "X1"][0]
    assert (x1.depart, x1.arrive, x1.duration) == (hm(8, 3), hm(8, 9), 6 * 60)
    assert (x1.board, x1.alight) == (0, 2)
    assert (x1.express, x1.destination) == (True, "D역")


def test_opposite_direction_is_ignored() -> None:
    assert [r.train_no for r in direct_rides(TRAINS, "D", "A")] == ["U1"]
    assert "U1" not in [r.train_no for r in direct_rides(TRAINS, "A", "D")]


def test_overtaken_train_is_dropped() -> None:
    rides = drop_overtaken(direct_rides(TRAINS, "A", "D"))
    assert [r.train_no for r in rides] == ["X1", "T2"]  # T1은 X1에 따라잡힘
    assert [r.train_no for r in drop_overtaken(direct_rides(TRAINS, "A", "B"))] == ["T1", "T2"]


def test_around_splits_past_and_upcoming() -> None:
    rides = drop_overtaken(direct_rides(TRAINS, "A", "D"))
    past, upcoming = around(rides, hm(8, 4))
    assert [r.train_no for r in past] == ["X1"]
    assert [r.train_no for r in upcoming] == ["T2"]
    past, upcoming = around(rides, hm(9, 30))  # 8:03 열차는 1시간보다 더 전
    assert past == [] and upcoming == []
    _, upcoming = around(rides, hm(8, 3))  # 딱 떠나는 시각이면 아직 탈 수 있는 열차
    assert [r.train_no for r in upcoming] == ["X1", "T2"]


def test_service_day() -> None:
    assert service_day(datetime(2026, 12, 10, 8, 46)) == ("weekday", hm(8, 46))  # 목요일
    assert service_day(datetime(2026, 12, 12, 0, 30)) == ("weekday", hm(24, 30))  # 토요일 새벽 = 금요일 운행
    assert service_day(datetime(2026, 12, 12, 9, 0)) == ("saturday", hm(9, 0))
    assert service_day(datetime(2026, 12, 13, 9, 0)) == ("holiday", hm(9, 0))  # 일요일
    christmas = date(2026, 12, 25)
    assert service_day(datetime(2026, 12, 25, 9, 0), frozenset({christmas})) == ("holiday", hm(9, 0))

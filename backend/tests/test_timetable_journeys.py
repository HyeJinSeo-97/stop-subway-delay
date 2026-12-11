"""경유역·갈아타기 테스트 (가상 노선 A ─ B ─ C ─ D, C에서 E로 갈래).

T1 일반 A 8:00 → B 8:05 → C 8:10 → D 8:20 (끝 구간이 느림)
X1 급행 B 8:09 → C 8:11(지나감) → D 8:14 (A에는 안 섬)
S1 셔틀 C 8:15 → E 8:20
S2 셔틀 C 8:11 → E 8:16 (T1에서 갈아타기엔 시간이 모자람: 8:10 도착 + 3분)
"""

from app.timetable.search import ViaPoint, around, drop_overtaken, journeys


def hm(h: int, m: int) -> int:
    return h * 3600 + m * 60


def train(no: str, stops: list[tuple], express: bool = False) -> dict:
    """stops: (역, 도착, 출발, 서는지). 모두 하행."""
    return {
        "train_no": no,
        "direction": "down",
        "express": express,
        "origin": stops[0][0] + "역",
        "destination": stops[-1][0] + "역",
        "stops": [{"station": s, "arrive": a, "depart": d, "stop": k} for s, a, d, k in stops],
    }


TRAINS = [
    train("T1", [("A", None, hm(8, 0), True), ("B", hm(8, 5), hm(8, 5), True),
                 ("C", hm(8, 10), hm(8, 10), True), ("D", hm(8, 20), None, True)]),
    train("X1", [("B", None, hm(8, 9), True), ("C", None, hm(8, 11), False),
                 ("D", hm(8, 14), None, True)], express=True),
    train("S1", [("C", None, hm(8, 15), True), ("E", hm(8, 20), None, True)]),
    train("S2", [("C", None, hm(8, 11), True), ("E", hm(8, 16), None, True)]),
]


def nos(journey) -> list[str]:
    return [leg.train_no for leg in journey.legs]


def test_direct_when_no_transfer_is_faster() -> None:
    (j,) = journeys(TRAINS, "A", "C")
    assert nos(j) == ["T1"]
    assert j.transfer_at is None and j.via is None
    assert (j.depart, j.arrive) == (hm(8, 0), hm(8, 10))


def test_transfer_to_branch_waits_for_walk_time() -> None:
    (j,) = journeys(TRAINS, "A", "E")
    assert nos(j) == ["T1", "S1"]  # S2(8:11)는 8:10 도착 + 3분보다 빨라서 못 탐
    assert j.transfer_at == "C"
    assert j.arrive == hm(8, 20)


def test_transfer_to_faster_express() -> None:
    (j,) = journeys(TRAINS, "A", "D")
    assert nos(j) == ["T1", "X1"]  # B에서 급행으로 갈아타면 8:14, 그냥 가면 8:20
    assert j.transfer_at == "B"
    assert j.arrive == hm(8, 14)


def test_via_passed_without_stopping() -> None:
    (j,) = journeys(TRAINS, "A", "D", via_code="C")
    assert nos(j) == ["T1", "X1"]
    assert j.via == ViaPoint(leg=1, time=hm(8, 11), stop=False, transfer=False)


def test_via_at_transfer_station() -> None:
    (j,) = journeys(TRAINS, "A", "E", via_code="C")
    assert j.via == ViaPoint(leg=0, time=hm(8, 10), stop=True, transfer=True)


def test_via_not_on_the_way() -> None:
    assert journeys(TRAINS, "A", "C", via_code="E") == []


def test_departure_window() -> None:
    assert journeys(TRAINS, "A", "D", start=hm(8, 1)) == []  # T1이 8:00에 떠나서 빠짐


def test_journeys_work_with_drop_and_around() -> None:
    past, upcoming = around(drop_overtaken(journeys(TRAINS, "A", "D")), hm(7, 55))
    assert past == []
    assert [nos(j) for j in upcoming] == [["T1", "X1"]]

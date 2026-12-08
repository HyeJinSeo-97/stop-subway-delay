"""서울 열린데이터광장 일반 오픈 API (일반 인증키).

역 목록(SearchSTNBySubwayLineInfo)과 역별 전체 시간표(SearchSTNTimeTableByIDService).
응답 행은 API가 준 그대로(dict) 돌려준다. 가공은 이 모듈 밖에서 한다.
"""

from __future__ import annotations

import asyncio

import httpx

from app.config import settings

BASE = "http://openAPI.seoul.go.kr:8088"
PAGE = 1000  # 1회 최대 건수

WEEK_TAGS = {"1": "평일", "2": "토요일", "3": "휴일"}
INOUT_TAGS = {"1": "상행", "2": "하행"}


class OpenApiError(RuntimeError):
    pass


async def _call(client: httpx.AsyncClient, service: str, start: int, end: int, *args: str) -> dict:
    path = "/".join([settings.seoul_openapi_key, "json", service, str(start), str(end), *args])
    r = await client.get(f"{BASE}/{path}")
    r.raise_for_status()
    try:
        body = r.json()
    except ValueError as e:  # 키가 틀리면 XML로 오류를 준다
        raise OpenApiError(r.text[:200]) from e
    data = body.get(service)
    if data is None:
        result = body.get("RESULT", body)
        if isinstance(result, dict) and result.get("CODE") == "INFO-200":  # 해당하는 데이터 없음
            return {"list_total_count": 0, "row": []}
        raise OpenApiError(str(result)[:200])
    return data


async def _all_pages(client: httpx.AsyncClient, service: str, *args: str) -> list[dict]:
    rows: list[dict] = []
    start, total = 1, None
    while total is None or start <= total:
        data = await _call(client, service, start, start + PAGE - 1, *args)
        total = data.get("list_total_count", 0)
        rows += data.get("row", [])
        start += PAGE
    return rows


async def fetch_all_stations(client: httpx.AsyncClient) -> list[dict]:
    """모든 호선의 역 목록 (환승 호선 계산용)."""
    return await _all_pages(client, "SearchSTNBySubwayLineInfo", " ", " ", " ", " ")


async def fetch_timetable(client: httpx.AsyncClient, station_cd: str, week: str, inout: str) -> list[dict]:
    """한 역·요일 구분·방향의 전체 시간표."""
    return await _all_pages(client, "SearchSTNTimeTableByIDService", station_cd, week, inout)


async def fetch_line_timetables(
    client: httpx.AsyncClient, station_cds: list[str], week: str, concurrency: int = 8
) -> list[dict]:
    """여러 역의 상·하행 시간표를 모두 받아 한 목록으로."""
    sem = asyncio.Semaphore(concurrency)

    async def one(cd: str, inout: str) -> list[dict]:
        async with sem:
            return await fetch_timetable(client, cd, week, inout)

    parts = await asyncio.gather(*(one(cd, io) for cd in station_cds for io in INOUT_TAGS))
    return [r for part in parts for r in part]

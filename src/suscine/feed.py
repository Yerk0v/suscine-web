"""Combine validated JSON exports and SQLite schedules."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, field_serializer

from suscine.captures import CinepolisCapture, Hour, Text
from suscine.repository import Repository, repository_for
from suscine.storage import schedule_record


class Schedule(BaseModel):
    chain: Literal["cinemark", "cinepolis"]
    cinema: Text
    date: date
    observed_at: AwareDatetime
    title: Text
    url: Text
    poster_url: str | None = None
    times: list[tuple[Hour, Text | None, Text]] | None

    @field_serializer("observed_at")
    def serialize_time(self, value: datetime) -> str:
        return value.astimezone(UTC).isoformat()


def read_feed(database: Path | Repository, exports: list[Path]) -> list[dict]:
    store = repository_for(database)
    records = store.read_schedules() if store.has_schedules() or not exports else []
    for path in exports:
        capture = CinepolisCapture.model_validate_json(path.read_bytes(), strict=True)
        cinema, day, observed, movies = capture.as_capture()
        for url, movie in movies.items():
            records.append(schedule_record(cinema, day, observed.isoformat(), url, movie))

    latest = {}
    for record in records:
        key = (
            record["chain"],
            record["date"],
            record.pop("cinema_id", record["cinema"]),
            record["url"],
        )
        schedule = Schedule(**record)
        if key not in latest or schedule.observed_at > latest[key].observed_at:
            latest[key] = schedule
    return [latest[key].model_dump(mode="json") for key in sorted(latest)]

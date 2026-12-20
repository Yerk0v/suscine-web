"""Per-chain worker traffic limits and local restart state."""

from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

DEFAULT_REQUESTS = 1000


class WorkerUnavailable(OSError):
    """Collection cannot continue without a valid worker lease."""


class AccessBlocked(ValueError):
    """Stop polling this chain."""

    response_summary: str = ""


class Forbidden(AccessBlocked):
    """HTTP 403."""


class RateLimited(AccessBlocked):
    """HTTP 429."""

    def __init__(self, message="HTTP 429", retry_after=None):
        super().__init__(message)
        self.retry_after_values = [retry_after] if retry_after else []


class AccessChallenge(AccessBlocked):
    """The public page displayed an access challenge."""


class BudgetExceeded(ValueError):
    """No more browser requests allowed this cycle."""


class RequestBudget:
    def __init__(self, limit: int):
        self.limit = limit
        self.used = 0
        self.error = None
        self.rate_limit: RateLimited | None = None

    def attach(self, page, domain: str) -> None:
        def route_request(route):
            if self.used >= self.limit and not self.error:
                self.error = BudgetExceeded()
            if self.error:
                route.abort()
            else:
                self.used += 1
                route.continue_()

        def observe(response):
            if response.status not in (403, 429):
                return
            host = urlsplit(response.url).hostname or ""
            if host != domain and not host.endswith("." + domain):
                return
            resource = response.request.resource_type
            summary = f"http={response.status} host={host} resource={resource}"
            # Requests already in flight can return both statuses in either order.
            # Keep the first denial and every rate-limit deadline for this cycle.
            if response.status == 403:
                if not isinstance(self.error, Forbidden):
                    hint = "present" if response.headers.get("retry-after") else "absent"
                    summary += f" retry_after={hint}"
                    self.error = Forbidden(summary)
                    self.error.response_summary = summary
                return

            if self.rate_limit is None:
                self.rate_limit = RateLimited(summary)
                self.rate_limit.response_summary = summary
            retry_after = response.headers.get("retry-after")
            if retry_after:
                self.rate_limit.retry_after_values.append(retry_after)
            if not isinstance(self.error, Forbidden):
                self.error = self.rate_limit

        page.context.on("response", observe)
        page.context.route("**/*", route_request)

    def check(self):
        if self.error:
            raise self.error


class ChainState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suspended: bool = False
    strikes: int = Field(default=0, ge=0, le=6)
    retry_at: AwareDatetime | None = None
    next_lookup: tuple[str, str, str] | None = None

    def restrict(self, error: AccessBlocked, now: datetime) -> None:
        if not isinstance(error, RateLimited):
            self.suspended = True
            return
        self.strikes = min(self.strikes + 1, 6)
        hours = min(2 ** (self.strikes - 1), 24)
        self.retry_at = now + timedelta(hours=hours)
        for value in error.retry_after_values:
            try:
                deadline = (
                    now + timedelta(seconds=int(value))
                    if value.isdigit()
                    else parsedate_to_datetime(value)
                )
                self.retry_at = max(self.retry_at, deadline)
            except (ValueError, TypeError, OverflowError):
                pass

    def reason(self, now: datetime) -> str:
        if self.suspended:
            return "suspended"
        if self.retry_at and self.retry_at > now:
            return f"retry_at={self.retry_at.isoformat()}"
        return ""


class WorkerState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cinemark: ChainState = Field(default_factory=ChainState)
    cinepolis: ChainState = Field(default_factory=ChainState)

    @classmethod
    def load(cls, database: Path):
        path = database.with_suffix(".worker.json")
        return cls.model_validate_json(path.read_bytes(), strict=True) if path.exists() else cls()

    def save(self, database: Path):
        path = database.with_suffix(".worker.json")
        temp = path.with_suffix(".json.tmp")
        temp.write_text(self.model_dump_json())
        temp.replace(path)

# Local load test

Run from the repository root. The small profile also runs in pytest.
The full profile is opt-in and can use several GiB of memory.

```bash
uv run python tests/test_load.py
uv run python tests/test_load.py --full --viewers 5
uv run python tests/test_load.py --full --viewers 50
```

Each run creates fresh temporary stores through the application APIs.
It uses fictional movies, a loopback viewer and a simulated inbox.
It does not use personal data, Gmail, Chrome or cloud credentials.
Registration advances a simulated clock three minutes per alert so the
normal confirmation limits remain active. The measured registration time
is wall time, not the simulated interval.

| Workload | Small | Full |
| --- | ---: | ---: |
| Recipients | 10 | 1,000 |
| Confirmed alerts | 100 | 10,000 |
| Venues | 2 | 60 |
| Movie IDs across both chains | 100 | 100 |
| Final screenings | 1,000 | 100,000 |
| Additions removed and restored | 100 | 10,000 |

Each alert covers one movie, venue and day. Each scope starts with nine
times and gains a tenth at 19:00. Check the worker plan without running
collectors. Deliver to the simulated inbox, remove the added times and
restore them to exercise event deduplication. Fail if the resulting
counts are wrong or any duplicate notifications appear.

One initial catalog request loads the data. The requested number of
clients then issue a synchronized burst of conditional GETs. Each must
return 304 with an empty body. Report nearest-rank p95 for that burst,
including connection setup. This measures HTTP refreshes without browser
rendering. Peak RSS includes the server, simulated clients and setup.
The two SQLite file sizes exclude temporary journals.

## Initial measurements

One run per profile on the development Mac against v0.1.0. Results vary
by machine and background load. Use these as a comparison point, not CI
thresholds.

| Full profile | 5 viewers | 50 viewers |
| --- | ---: | ---: |
| Cold catalog | 0.225 s | 0.234 s |
| Conditional refresh p95 | 1.881 s | 30.655 s |
| Peak process RSS | 324 MiB | 2,056 MiB |
| Total runtime | 24.1 s | 53.8 s |
| Duplicate messages | 0 | 0 |

Both runs planned 5,100 distinct checks, produced 10,000 simulated
notifications and returned a 4,639,001-byte initial catalog. At 50 viewers
the refresh latency exceeded the 15-second refresh interval. Repeat the
same workload after changing catalog caching or storage.

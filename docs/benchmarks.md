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

## Compare SQLite with the Firestore emulator

Use Docker and uv. Run one command at a time to avoid competition for CPU
and memory. The script starts a disposable loopback emulator with no host
mounts. The full Firestore run can take several minutes. CI uses the small
profile and checks correctness without imposing latency thresholds.

```bash
uv run python tests/test_load.py --viewers 5
scripts/test-firestore.sh benchmark --viewers 5
uv run python tests/test_load.py --full --viewers 50
scripts/test-firestore.sh benchmark --full --viewers 50
```

Both backends run the same Python workload. The 5,100 planned checks in the
full profile are logical date checks. To keep the exercise offline, the test
writes batches of 50 fictional movies through the storage API for both
chains. It does not time browser requests, worker leases or SMTP.

The Firestore results include per-stage counts from the Python SDK. The
top-level `lookups` field counts planned cinema checks. Within each
`*_operations` field, `lookups` counts individual document responses,
including missing documents, `query_documents` counts documents returned
by queries, and `writes` counts committed write results, including deletes.
Zero counts are omitted. These are application measurements. They exclude
index scans, storage, network charges and retries hidden by the SDK.
Peak process memory excludes the Docker emulator.

### Small run with five viewers

| Measurement | SQLite | Firestore emulator |
| --- | ---: | ---: |
| Registration and confirmation | 0.111 s | 2.079 s |
| Initial notification pass | 0.055 s | 1.975 s |
| Repeat notification pass | 0.007 s | 0.815 s |
| Conditional refresh p95 | 0.003 s | 0.008 s |
| Total runtime | 0.735 s | 6.065 s |

Both runs planned 51 checks, processed 1,000 screenings, simulated 100
notifications and sent zero duplicates on replay. The emulator recorded
1,813 document lookups, 800 query results and 1,408 writes across the run.

### Full run with 50 viewers

One run per backend on the development Mac after the Firestore worker
changes. The emulator runs in Docker and includes SDK instrumentation.
Use the numbers to locate expensive steps, without extrapolating cloud
latency or pricing from this machine.

| Measurement | SQLite | Firestore emulator |
| --- | ---: | ---: |
| Registration and confirmation | 12.959 s | 238.223 s |
| Build shared plan | 0.269 s | 1.880 s |
| Initial notification pass | 5.864 s | 174.521 s |
| Repeat notification pass | 0.739 s | 120.998 s |
| Cold catalog | 0.325 s | 4.381 s |
| Conditional refresh p95 | 0.626 s | 0.610 s |
| Peak Python process RSS | 139.6 MiB | 215.0 MiB |
| Total runtime | 24.020 s | 591.525 s |

Both runs planned 5,100 checks for 10,000 alerts, returned 100,000 screenings
and produced 10,000 simulated emails with zero duplicates on replay.

| Firestore stage | Document lookups | Query results | Writes |
| --- | ---: | ---: | ---: |
| Registration and confirmation | 30,000 | 0 | 60,000 |
| Planning | 0 | 10,000 | 0 |
| Four capture passes | 60,000 | 0 | 50,800 |
| Initial delivery | 50,002 | 30,000 | 30,000 |
| Repeat delivery | 40,002 | 30,000 | 0 |
| Catalog and refreshes | 54 | 10,000 | 0 |
| **Total** | **180,058** | **80,000** | **140,800** |

### Delivery optimization follow-up

The delivery pass now uses the active alert query for matching. It checks
receipts first in the claim transaction. When no screening needs delivery,
it can skip reading the alert and catalog revision again. Each eligible
send still requires the current versions to match.

| Firestore measurement | Original run | After the change |
| --- | ---: | ---: |
| Small replay lookups | 402 | 102 |
| Full initial delivery lookups | 50,002 | 40,002 |
| Full replay lookups | 40,002 | 10,002 |
| Full replay query results | 30,000 | 30,000 |
| Full replay writes | 0 | 0 |
| Full replay time | 120.998 s | 43.522 s |
| Full profile peak Python RSS | 215.0 MiB | 253.1 MiB |

The full replay read 40,002 documents including query results, down from
70,002 (about 43% fewer). Both delivery passes together saved 40,000
lookups. Total writes across all stages remained 140,800. The small CI
profile limits replay to one receipt lookup per event plus two catalog
lookups. The application retains alert snapshots until processed, which
can increase peak memory.

Both backends again produced 10,000 simulated emails and zero duplicates
with 50 viewers. The full emulator run took 315.585 s and SQLite took
53.309 s. Timings varied even for unchanged steps. Compare operation
counts first. The measurements do not predict production charges.

### Remaining read costs

- **Delivery replay** still queries all active alerts, schedules and events.
  Measure these scans with realistic retention and a small subscriber base
  before adding more complex query filters.
- **Catalog refresh** queried the 10,000 schedules once. The cold request
  made four revision lookups. Each of the 50 unchanged refreshes made one.
  With five continuously visible cloud tabs and an unchanged catalog,
  five-minute polling means about 60 revision lookups per hour, down
  from 1,200 at the previous 15-second interval. Check actual traffic
  before adding another cache.
- **Collection** needs its own small trial. The benchmark bypasses real
  browser sessions, retries, worker lease renewal and Gmail. Use the
  [worker example](architecture.md#what-happens-while-the-worker-sleeps)
  to distinguish a planned check from a browser request.

# Analytics performance report

Measured on PostgreSQL 18.3 with BugNova's actual schema in a disposable local database. The synthetic fixture contained projects with 100, 1,000 and 10,000 bugs, plus a separate 10,000-bug project. The three measured projects had 215, 2,150 and 21,500 audit events across approximately one year and 50 planned releases each. Five percent of bugs were awaiting QA and 25 percent had valid QA verification.

## Request measurements

These are local, in-process Django HTTP request times. The same routes handled Bearer authentication, membership checks, database queries and JSON rendering in both runs. Each time is the median of seven requests after two warm-ups. A separate instrumented request counted SQL statements. All before and after response bodies matched for every endpoint and project size.

| Endpoint | Reference approach | SQL statements before to after |
|---|---|---:|
| Summary | Separate total, closed and awaiting QA counts plus two distribution queries | 7 to 3 |
| Seven-day trends | One opening-balance query and one daily aggregation query | 4 to 3 |
| Release analytics | One release query and one scoped count query per release | 53 to 3 |

The optimized versions each use one analytics statement, plus the two authentication and membership statements. The combined trends query also keeps opening balance and daily counts in the same PostgreSQL snapshot.

| Bugs in project | Summary before to after (ms) | Trends before to after (ms) | Releases before to after (ms) |
|---:|---:|---:|---:|
| 100 | 27.506 to 16.389 | 18.773 to 12.111 | 312.895 to 17.170 |
| 1,000 | 20.756 to 16.997 | 16.752 to 13.589 | 276.848 to 20.349 |
| 10,000 | 46.877 to 31.805 | 37.744 to 40.803 | 294.371 to 41.735 |

The grouped release query gave the largest measured improvement. At 10,000 bugs the trends request used one fewer SQL statement and its median time increased from 37.744 to 40.803 ms. Deriving the opening balance still requires processing the project's earlier relevant events.

## Index evaluation

The starting schema had individual foreign-key indexes for both project columns. PostgreSQL ran `ANALYZE` on the synthetic tables before the comparisons. Each `EXPLAIN (ANALYZE, BUFFERS)` result below is from the median of five measured executions after one warm-up.

| Query, 10,000-bug project | Baseline plan | Plan with tested index | Execution (ms) | Shared buffer hits |
|---|---|---|---:|---:|
| Project + `READY_FOR_QA` bug rows | Project FK index scan, 9,500 rows filtered | Same scan with candidate `(project_id, status)` available | 3.492 to 3.371 | 218 to 218 |
| Audit rows from last seven days | Project FK index scan and date filter | Composite index scan on `(project_id, created_at)` | 6.083 to 0.294 | 329 to 303 |
| Twenty newest audit rows | Project FK index scan plus sort | Composite index scan on `(project_id, created_at DESC, id DESC)` | 13.281 to 0.091 | 329 to 22 |
| Audit rows from last seven days | Project FK index scan and date filter | Composite index scan on `(project_id, created_at DESC, id DESC)` | 6.083 to 0.400 | 329 to 305 |
| Opening balance and grouped historical days | Project FK index scan and aggregate | Same scan and aggregate with ordered audit index available | 16.412 to 16.188 | 329 to 329 |

The schema adds `audit_project_recent_idx` with the project, descending timestamp and descending ID. It supports date lookup and the feed's tie-breaking order with one index. The two-column audit candidate helped the date query and used an incremental sort for the feed. The tested `(project_id, status)` candidate left the actual bug plan and buffer work unchanged at all three sizes, so the existing bug indexes were sufficient for this fixture.

The feed measurement covers the twenty-row fetch. The paginated endpoint also executes a count to return pagination metadata. On the 100-bug fixture PostgreSQL used the existing audit project index and a sort for the same first page.

## Inspect the plans locally

Use the project ID and timestamp for your own test data. Run these read-only examples in pgAdmin's Query Tool.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, title, status
FROM tracking_bug
WHERE project_id = 3 AND status = 'READY_FOR_QA';

EXPLAIN (ANALYZE, BUFFERS)
SELECT id, action, created_at
FROM tracking_auditevent
WHERE project_id = 3 AND created_at >= CURRENT_TIMESTAMP - INTERVAL '7 days';

EXPLAIN (ANALYZE, BUFFERS)
SELECT id, action, created_at
FROM tracking_auditevent
WHERE project_id = 3
ORDER BY created_at DESC, id DESC
LIMIT 20;
```

Check the scan, sort and filter nodes together with row counts and buffers. Planner choices and timings depend on project size, data distribution and cache state.

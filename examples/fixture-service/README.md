# Fixture Service

A second sample project for the review evals. It is intentionally **not** a
toy: it contains the defect classes a real review must catch.

| File | Seeded problems |
|---|---|
| `src/service.py` | hardcoded token, `==` on secrets, MD5 dedup key, mutable default, swallowed exceptions, unguarded `json.loads` |
| `src/store.py` | no transaction on insert, module-level singleton connection, long line |
| `src/handlers.py` | no `kind` whitelist, error payload indistinguishable from data |

`evals/cases/fixture-service.json` labels each one with a file and line. Run:

```powershell
.\.venv\Scripts\python.exe -m evals.run --case fixture-service
```

The repo is read-only for the agent; nothing here is imported by Exhibit itself.

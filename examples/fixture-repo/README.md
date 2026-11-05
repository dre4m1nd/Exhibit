# Fixture Repo

A tiny sample project used to exercise Exhibit's architecture and review tasks.

## Layout

```
src/
  app.py            # entrypoint
  core/report.py    # domain model
  adapters/reader.py# filesystem access
```

The fixture is intentionally small but deliberately contains a couple of
smells (an `__import__` call in `app.py` and a cross-layer import from
`adapters` into `core`) so the review tasks have something to report.

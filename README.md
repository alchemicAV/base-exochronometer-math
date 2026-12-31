# base-exochronometer-math

Bare, dependency-free port of the Exochronometer instrument's phase/geometry math.

Usage:

- `python exochronometer.py` — print the current state as JSON
- `python exochronometer.py --next 24h` — next regular-polygon marks over 24h

Pure Python standard library — no third-party imports. Constants and formulas
match the Exochronometer app.

## License

MIT — see [LICENSE](LICENSE).

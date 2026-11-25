# dafb-sigma

Experiments E6–E8 on DAFB's operating envelope (concurrency, network conditions, sensitivity and
break-even), for a paper in preparation for *Sigma Journal of Engineering and Natural Sciences*.

DAFB source: dafb-grpc-interceptor @ b7a0e6b16bb5a165dac4d07d1bb74ef82b6e59a8
(https://github.com/budisentana/dafb-grpc-interceptor, vendored unchanged into `vendor/`).

See `DESIGN.md` for the experiment design and `CLAUDE.md` for repository conventions.

## Setup

```bash
python3.14 -m venv venv
venv/bin/pip install -r requirements.lock
export PYTHONPATH=vendor
```

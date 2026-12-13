"""Logs JSON estructurados: ts, level, service, event + campos (endpoint, latency_ms, provider, status...).
Van a stdout (→ journalctl con systemd) y, si existe, al archivo /var/log/wolfedge/<service>.log (rotación con logrotate)."""
import json
import os
import sys
import time

SERVICE = os.environ.get("WOLFEDGE_SERVICE", "wolfedge-api")
LOG_DIR = os.environ.get("WOLFEDGE_LOG_DIR", "/var/log/wolfedge")


def logj(level: str, event: str, **kw):
    line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "level": level, "service": SERVICE, "event": event, **kw},
                      ensure_ascii=False, default=str)
    print(line, file=sys.stdout, flush=True)
    try:
        if os.path.isdir(LOG_DIR):
            with open(os.path.join(LOG_DIR, SERVICE + ".log"), "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        pass

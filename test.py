"""Проверка: отдаёт ли Pinnacle данные серверу GitHub Actions (только статусы, без обхода блокировок)."""
import json, urllib.request
URLS = [
    "https://www.pinnacle.com/en/soccer/matchups/",
    "https://guest.api.arcadia.pinnacle.com/0.1/sports/29/leagues?all=false",
]
out = []
for u in URLS:
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json,text/html"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(400).decode("utf-8", "replace")
            out.append({"url": u, "status": r.status, "final": r.geturl(), "head": body[:200]})
    except Exception as e:
        out.append({"url": u, "error": f"{type(e).__name__}: {getattr(e, 'code', '')} {e}"[:300]})
print(json.dumps(out, ensure_ascii=False, indent=1))

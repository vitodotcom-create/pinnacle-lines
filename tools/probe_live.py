import json, urllib.request
API = "https://guest.api.arcadia.pinnacle.com/0.1"
H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=30).read())
live = get(f"{API}/sports/29/matchups/live")
syd = [m for m in live if "Sydney FC" in json.dumps(m) and m.get("type") == "matchup"]
for m in syd:
    print("MU", m["id"], "parent", m.get("parentId"), m.get("isLive"), m.get("liveMode"), [p.get("name") for p in m.get("participants", [])],
          json.dumps({k: m.get(k) for k in ("state", "period", "status", "units")}, ensure_ascii=False)[:300])
    for p in m.get("participants", []):
        print("  part", json.dumps(p, ensure_ascii=False)[:200])
ids = {m["id"] for m in syd}
for u in (f"{API}/sports/29/markets/live/straight", ) + tuple(f"{API}/matchups/{i}/markets/related/straight" for i in ids):
    try:
        x = get(u)
        print("URL", u, len(x))
        for k in x:
            if k.get("matchupId") in ids and k.get("period") == 0 and k["type"] in ("moneyline", "total") and not k.get("isAlternate"):
                print("MK", k["matchupId"], k["type"], [(p.get("designation"), p.get("points"), p.get("price")) for p in k["prices"]], k.get("limits"))
    except Exception as e:
        print("URL", u, "ERR", e)

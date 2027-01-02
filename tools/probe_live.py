# разовая проверка: как Pinnacle отдаёт лайв (дочерние matchup с parentId)
import json, urllib.request
API = "https://guest.api.arcadia.pinnacle.com/0.1"
H = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
get = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=30).read())
lg = [l for l in get(f"{API}/sports/29/leagues?all=false") if "Australia - A" in l["name"]]
print(lg)
L = lg[0]["id"]
mus = get(f"{API}/leagues/{L}/matchups")
mks = get(f"{API}/leagues/{L}/markets/straight")
ids = set()
for m in mus:
    if "Sydney" in json.dumps(m, ensure_ascii=False):
        ids.add(m["id"])
        print("MU", m["id"], m.get("type"), "parent", m.get("parentId"), "live", m.get("isLive"), m.get("liveMode"), m.get("status"),
              [p.get("name") for p in m.get("participants", [])], m.get("units"))
for k in mks:
    if k.get("matchupId") in ids and k.get("period") == 0 and not k.get("isAlternate"):
        print("MK", k["matchupId"], k["type"], k.get("status"), [(p.get("designation"), p.get("points"), p.get("price")) for p in k.get("prices", [])])
for u in (f"{API}/sports/29/matchups/live", ):
    try:
        x = get(u); print(u, len(x), [ (m["id"], m.get("parentId")) for m in x if "Sydney" in json.dumps(m)][:5])
    except Exception as e:
        print(u, e)

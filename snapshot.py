"""Ежечасный снимок линии Pinnacle (футбол) -> data/lines.json.
Для каждого матча хранится история: время снимка, П1/Х/П2 и основной тотал (десятичные кэфы).
Новая запись добавляется только если линия изменилась."""
import json, os, re, time, urllib.request
from datetime import datetime, timezone

API = "https://guest.api.arcadia.pinnacle.com/0.1"
HDR = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
# какие лиги снимаем (по названию в Pinnacle)
WANT = [
    r"^England - Premier League$", r"^England - Championship$", r"^Spain - La Liga$", r"^Italy - Serie A$",
    r"^Germany - Bundesliga$", r"^France - Ligue 1$", r"^Netherlands - Eredivisie$", r"^Portugal - (Primeira Liga|Liga Portugal)$",
    r"^Brazil - Serie A$", r"^UEFA - Champions League$", r"^UEFA - Europa League$", r"^Italy - Super ?Cup", r"^Spain - Super ?Cup",
]
PATH = "data/lines.json"


def get(url):
    req = urllib.request.Request(url, headers=HDR)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def dec(american):
    a = float(american)
    return round(1 + (a / 100 if a > 0 else 100 / -a), 3)


def main():
    now = int(time.time() * 1000)
    data = {}
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as f:
            data = json.load(f)
    leagues = get(f"{API}/sports/29/leagues?all=false")
    chosen = [l for l in leagues if any(re.search(p, l.get("name", ""), re.I) for p in WANT)]
    print("leagues:", [(l["id"], l["name"], l.get("matchupCount")) for l in chosen])
    seen = 0
    for lg in chosen:
        try:
            mus = get(f"{API}/leagues/{lg['id']}/matchups")
            mks = get(f"{API}/leagues/{lg['id']}/markets/straight")
        except Exception as e:
            print("skip", lg["name"], e)
            continue
        games = {}
        for m in mus:
            if m.get("type") != "matchup" or m.get("parentId") or len(m.get("participants", [])) != 2:
                continue
            p = {x.get("alignment"): x.get("name") for x in m["participants"]}
            if not p.get("home") or not p.get("away") or "(" in p["home"]:
                continue
            games[m["id"]] = {"home": p["home"], "away": p["away"], "kick": m.get("startTime"), "league": lg["name"], "live": bool(m.get("isLive"))}
        snap = {}
        for k in mks:
            g = k.get("matchupId")
            if g not in games or k.get("period") != 0 or k.get("isAlternate"):
                continue
            r = snap.setdefault(g, {})
            pr = {x.get("designation"): x for x in k.get("prices", [])}
            if k.get("type") == "moneyline" and {"home", "draw", "away"} <= pr.keys():
                r["П1"], r["Х"], r["П2"] = (dec(pr[d]["price"]) for d in ("home", "draw", "away"))
            elif k.get("type") == "total" and {"over", "under"} <= pr.keys():
                r["тотал"] = pr["over"].get("points")
                r["ТБ"], r["ТМ"] = dec(pr["over"]["price"]), dec(pr["under"]["price"])
        for g, r in snap.items():
            if "П1" not in r:
                continue
            info = games[g]
            key = str(g)
            e = data.setdefault(key, {**{k: info[k] for k in ("home", "away", "kick", "league")}, "s": []})
            e["kick"] = info["kick"]
            last = e["s"][-1] if e["s"] else None
            vals = {k: r.get(k) for k in ("П1", "Х", "П2", "тотал", "ТБ", "ТМ")}
            if not last or any(last.get(k) != v for k, v in vals.items()):
                e["s"].append({"t": now, **vals, **({"live": 1} if info["live"] else {})})
                if len(e["s"]) > 60:
                    del e["s"][1]
            seen += 1
    # убираем матчи, которые закончились больше суток назад
    cut = datetime.now(timezone.utc).timestamp() - 86400
    for k in list(data):
        try:
            if datetime.fromisoformat(data[k]["kick"].replace("Z", "+00:00")).timestamp() < cut:
                del data[k]
        except Exception:
            pass
    os.makedirs("data", exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"матчей в снимке: {seen}, всего в файле: {len(data)}")


if __name__ == "__main__":
    main()

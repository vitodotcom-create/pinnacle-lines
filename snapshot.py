"""Снимок линии Pinnacle (футбол) каждые 20 минут -> data/lines.json
+ уведомления в Telegram о сильных сдвигах линии.

Правила сигнала (по «честной» вероятности без маржи Pinnacle):
  ⚠️ СДВИГ   — вероятность исхода выросла на 4+ п.п. с первого снимка
               или на 3+ п.п. за последние 3 часа (быстрые деньги, «steam»);
  🚨 АНОМАЛИЯ — рост на 8+ п.п. с первого снимка или 5+ п.п. за 3 часа;
  тотал      — основная линия тотала сдвинулась на 0.5+ гола.
Матчи, которые уже идут, не проверяются. Повтор по тому же исходу — только если сдвиг вырос ещё на 3+ п.п."""
import json, os, re, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta

API = "https://guest.api.arcadia.pinnacle.com/0.1"
HDR = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
WANT = [
    # Европа (их разбирает бот в n8n)
    r"^England - Premier League$", r"^England - Championship$", r"^Spain - La Liga$", r"^Italy - Serie A$",
    r"^Germany - Bundesliga$", r"^France - Ligue 1$", r"^Netherlands - Eredivisie$", r"^Portugal - (Primeira Liga|Liga Portugal)$",
    r"^Brazil - Serie A$", r"^Greece - Super League( 1)?$", r"^UEFA - Champions League$", r"^UEFA - Europa League$", r"^Italy - Super ?Cup", r"^Spain - Super ?Cup",
    # Азия и Океания (только высшие дивизионы)
    r"^Japan - J1 League", r"^Japan - J2 League", r"^China - Super League", r"^Korea Republic - K League 1",
    r"^Australia - A[- ]League$", r"^Saudi Arabia - (Pro League|Super Cup)", r"^Thailand - (Thai )?League 1", r"^Indonesia - (Liga 1|Super League)",
    r"^Vietnam - V\.?League 1", r"^India - (Indian )?Super League", r"^Qatar - Stars League", r"^(United Arab Emirates|UAE) - (UAE )?Pro League$",
    r"^Iran - Pro League", r"^Malaysia - Super League", r"^Uzbekistan - Super League", r"^AFC - Champions League",
]
SKIP = re.compile(r"women|u\d\d|youth|reserve|friendl", re.I)
LINES, ALERTS = "data/lines.json", "data/alerts.json"
STEP, STEP3H, BIG, BIG3H, AGAIN = 4.0, 3.0, 8.0, 5.0, 3.0
TG_TOKEN, TG_CHAT = os.environ.get("TG_TOKEN", ""), os.environ.get("TG_CHAT", "")


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def dec(american):
    a = float(american)
    return round(1 + (a / 100 if a > 0 else 100 / -a), 3)


def load(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def fair(s):
    """честные вероятности П1/Х/П2 (%), без маржи"""
    if not all(s.get(k) for k in ("П1", "Х", "П2")):
        return None
    inv = {k: 1 / s[k] for k in ("П1", "Х", "П2")}
    tot = sum(inv.values())
    return {k: v / tot * 100 for k, v in inv.items()}


def at(snaps, t):
    """линия на момент t (последний снимок не позже t)"""
    best = None
    for s in snaps:
        if s["t"] <= t:
            best = s
    return best


def yer(ts_ms):
    return (datetime.fromtimestamp(ts_ms / 1000, timezone.utc) + timedelta(hours=4)).strftime("%d.%m %H:%M")


def tg(text):
    if not TG_TOKEN or not TG_CHAT:
        print("TG не настроен:\n" + text)
        return
    body = urllib.parse.urlencode({"chat_id": TG_CHAT, "text": text, "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=body), timeout=30).read()
    except Exception as e:
        print("TG ошибка:", e)


def main():
    now = int(time.time() * 1000)
    data, alerts = load(LINES), load(ALERTS)
    leagues = get(f"{API}/sports/29/leagues?all=false")
    chosen = [l for l in leagues if any(re.search(p, l.get("name", ""), re.I) for p in WANT) and not SKIP.search(l.get("name", ""))]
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
            e = data.setdefault(str(g), {**{k: info[k] for k in ("home", "away", "kick", "league")}, "s": []})
            e["kick"] = info["kick"]
            last = e["s"][-1] if e["s"] else None
            vals = {k: r.get(k) for k in ("П1", "Х", "П2", "тотал", "ТБ", "ТМ")}
            if not last or any(last.get(k) != v for k, v in vals.items()):
                e["s"].append({"t": now, **vals, **({"live": 1} if info["live"] else {})})
                if len(e["s"]) > 150:
                    del e["s"][1]
            seen += 1

    # --- сигналы ---
    msgs = []
    names = {"П1": "победа хозяев (П1)", "Х": "ничья (Х)", "П2": "победа гостей (П2)"}
    for gid, e in data.items():
        pre = [s for s in e["s"] if not s.get("live")]
        try:
            kick = datetime.fromisoformat(e["kick"].replace("Z", "+00:00")).timestamp() * 1000
        except Exception:
            continue
        if len(pre) < 2 or kick < now or pre[-1]["t"] != now:
            continue  # нет истории, матч уже начался или линия в этот раз не менялась
        cur, first = pre[-1], pre[0]
        ago = at(pre, now - 3 * 3600e3) or first
        fc, f0, f3 = fair(cur), fair(first), fair(ago)
        if not (fc and f0 and f3):
            continue
        st = alerts.setdefault(gid, {})
        lines = []
        level = 0
        for k in ("П1", "Х", "П2"):
            d0, d3 = fc[k] - f0[k], fc[k] - f3[k]
            hit = d0 >= STEP or d3 >= STEP3H
            if not hit or fc[k] - st.get(k, -999) < AGAIN and k in st:
                continue
            big = d0 >= BIG or d3 >= BIG3H
            level = max(level, 2 if big else 1)
            st[k] = fc[k]
            src = first if d0 >= STEP else ago
            when = f"с {yer(first['t'])}" if d0 >= STEP else "за 3 часа"
            lines.append(f"• {names[k]}: кэф {src[k]}→{cur[k]}, вероятность {fair(src)[k]:.0f}%→{fc[k]:.0f}% (+{max(d0, d3):.1f} п.п. {when})")
        if first.get("тотал") is not None and cur.get("тотал") is not None and abs(cur["тотал"] - first["тотал"]) >= 0.5 \
                and st.get("tot") != cur["тотал"]:
            st["tot"] = cur["тотал"]
            level = max(level, 1)
            lines.append(f"• тотал: линия {first['тотал']}→{cur['тотал']} ({'ждут больше голов' if cur['тотал'] > first['тотал'] else 'ждут меньше голов'})")
        if lines:
            head = "🚨 АНОМАЛИЯ" if level == 2 else "⚠️ СДВИГ"
            msgs.append(f"{head} | {e['league']}\n{e['home']} — {e['away']}, начало {yer(kick)} (Ереван)\n" + "\n".join(lines))

    cut = now - 86400e3
    for k in list(data):
        try:
            if datetime.fromisoformat(data[k]["kick"].replace("Z", "+00:00")).timestamp() * 1000 < cut:
                data.pop(k)
                alerts.pop(k, None)
        except Exception:
            pass
    os.makedirs("data", exist_ok=True)
    for path, obj in ((LINES, data), (ALERTS, alerts)):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    print(f"матчей в снимке: {seen}, всего в файле: {len(data)}, сигналов: {len(msgs)}")
    # не больше 10 сигналов в одном сообщении, сильные первыми
    if os.environ.get("TG_TEST") == "true":
        lg = sorted({e["league"] for e in data.values()})
        tg(f"✅ Сигналы Pinnacle подключены.\nСлежу за {len(data)} матчами в {len(lg)} лигах, снимок каждые 20 минут.\n"
           f"⚠️ СДВИГ: +4 п.п. вероятности с первого снимка или +3 п.п. за 3 часа.\n🚨 АНОМАЛИЯ: +8 п.п. или +5 п.п. за 3 часа.\n"
           f"Тотал: сдвиг основной линии на 0.5+.\n\nЛиги: " + ", ".join(lg))
    msgs.sort(key=lambda m: not m.startswith("🚨"))
    for i in range(0, min(len(msgs), 30), 10):
        tg("📈 Pinnacle: движение линии\n\n" + "\n\n".join(msgs[i:i + 10]))


if __name__ == "__main__":
    main()

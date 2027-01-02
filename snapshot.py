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
# лимит Pinnacle на матч: чем он ниже, тем меньше денег нужно, чтобы сдвинуть линию
LIM_BANDS = [("малый лимит (до $500)", 500), ("средний ($500–1 500)", 1500), ("большой (от $1 500)", float("inf")), "лимит неизвестен"]
HIST = "data/signals_history.csv"   # журнал всех рассчитанных сигналов (GitHub показывает его таблицей)
LOG, STATS = "data/alerts_log.json", "data/alerts_stats.json"   # отправленные сигналы (для итогов) и общая статистика
STEP, STEP3H, BIG, BIG3H, AGAIN = 4.0, 3.0, 8.0, 5.0, 3.0
MOVE = 1.0   # после аномалии: сообщать о каждом движении этого исхода на 1+ п.п.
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


def _norm(x):
    x = re.sub(r"\b(fc|afc|cf|sc|ac|fk|sk|ss|as|club|de|calcio|united|city)\b", " ", x.lower())
    return re.sub(r"[^a-z0-9]+", " ", x).split()


def same_team(a, b):
    a, b = _norm(a), _norm(b)
    return bool(a and b and (a[0] == b[0] or set(a) & set(b) - {"real", "sporting", "athletic", "al"}))


def settle_total(goals, line, over):
    """результат ставки на тотал с учётом азиатских линий: 1 выигрыш, 0.5 полвыигрыша, 0 возврат, -0.5, -1"""
    def one(l):
        d = goals - l if over else l - goals
        return 1 if d > 0 else (0 if d == 0 else -1)
    if abs(line * 4 - round(line * 4)) < 1e-9 and round(line * 4) % 2 == 1:   # .25 / .75 — пополам на соседние линии
        return (one(line - 0.25) + one(line + 0.25)) / 2
    return one(line)


ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard?limit=900&dates="
ESPN_ST = {"STATUS_FULL_TIME": "FT", "STATUS_FINAL": "FT", "STATUS_FINAL_AET": "AET", "STATUS_FINAL_PEN": "PEN",
           "STATUS_POSTPONED": "PST", "STATUS_CANCELED": "CANC", "STATUS_ABANDONED": "ABD", "STATUS_FORFEIT": "AWD"}


def parse_espn(events):
    """матчи ESPN → список {t, home, away, st, hg, ag}; hg/ag — счёт за 90 минут (None, если неизвестен)"""
    out = []
    for x in events:
        try:
            c = x["competitions"][0]
            t = {k["homeAway"]: k for k in c["competitors"]}
            st = ESPN_ST.get(c["status"]["type"]["name"])
            g = []
            for side in ("home", "away"):
                if st in ("AET", "PEN"):   # score включает доп. время — берём только два тайма
                    ls = t[side].get("linescores") or []
                    g.append(int(sum(float(z["value"]) for z in ls[:2])) if len(ls) >= 2 else None)
                else:
                    g.append(int(t[side]["score"]) if st == "FT" else None)
            out.append({"t": datetime.fromisoformat(x["date"].replace("Z", "+00:00")).timestamp() * 1000,
                        "home": t["home"]["team"]["displayName"], "away": t["away"]["team"]["displayName"],
                        "st": st, "hg": g[0], "ag": g[1]})
        except (KeyError, IndexError, ValueError, TypeError):
            continue
    return out


def fetch_results(kicks):
    """счёт матчей из открытых данных ESPN: без ключа, работает с серверов GitHub"""
    days = set()
    for k in kicks:
        d = datetime.fromtimestamp(k / 1000, timezone.utc)
        days |= {d.strftime("%Y%m%d"), (d - timedelta(days=1)).strftime("%Y%m%d")}   # у ESPN день американский
    ev, ok = {}, True
    for d in sorted(days):
        try:
            for x in json.loads(urllib.request.urlopen(urllib.request.Request(ESPN + d, headers={"User-Agent": "Mozilla/5.0"}), timeout=40).read().decode()).get("events", []):
                ev[x.get("id")] = x
        except Exception as e:
            print("ESPN:", d, e)
            ok = False
    return parse_espn(ev.values()), ok


def find_result(e, rows):
    """матч с тем же временем начала, где совпали обе команды; если подходит не один — не угадываем"""
    m = [r for r in rows if abs(r["t"] - e["kick_ms"]) <= 30 * 60e3 and same_team(r["home"], e["home"]) and same_team(r["away"], e["away"])]
    return m[0] if len(m) == 1 else None


def hist_row(row):
    import csv
    new = not os.path.exists(HIST)
    with open(HIST, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["Начало (Ереван)", "Лига", "Матч", "Сигнал", "Кэф", "Уровень", "Лимит $", "Счёт", "Итог", "Прибыль (ставка 1)"])
        w.writerow(row)


def settle_signals(log, stats, now):
    """через ~2,5 ч после начала матча находим счёт и пишем итог по каждому отправленному сигналу"""
    due = {g: e for g, e in log.items() if not e.get("done") and now - e["kick_ms"] > 2.5 * 3600e3}
    if not due:
        return []
    rows, loaded = fetch_results([e["kick_ms"] for e in due.values()])
    out = []
    for g, e in due.items():
        fx = find_result(e, rows)
        st = fx["st"] if fx else None
        if st in ("FT", "AET", "PEN") and fx["hg"] is not None and fx["ag"] is not None:
            hg, ag = fx["hg"], fx["ag"]
            res = "П1" if hg > ag else ("П2" if ag > hg else "Х")
            lines = []
            for p in e["picks"]:
                if p["k"] == "тотал":
                    r = settle_total(hg + ag, p["line"], p["over"])
                    name = f"{'ТБ' if p['over'] else 'ТМ'} {p['line']}"
                else:
                    r = 1 if res == p["k"] else -1
                    name = p["k"]
                profit = (p["odds"] - 1) * r if r > 0 else r          # полвыигрыш = половина выигрыша, полпроигрыш = -0.5
                mark = "✅ зашла" if r == 1 else "🟡 полвыигрыш" if r == 0.5 else "⚪ возврат" if r == 0 else "🟠 полпроигрыш" if r == -0.5 else "❌ не зашла"
                lim = p.get("lim")
                lines.append(f"• {name} (кэф {p['odds']} на момент сигнала, {p['level']}" + (", лимит $" + f"{lim:,.0f}".replace(",", " ") if lim else "") + f"): {mark}")
                band = LIM_BANDS[-1] if not lim else next(n for n, top in LIM_BANDS[:-1] if lim < top)
                band = band if isinstance(band, str) else band[0]
                c = stats.setdefault("по лимиту", {}).setdefault(band, {"n": 0, "won": 0, "profit": 0.0})
                c["n"] += 1
                c["won"] += 1 if r > 0 else 0
                c["profit"] = round(c["profit"] + profit, 3)
                hist_row([datetime.fromtimestamp(e["kick_ms"] / 1000 + 4 * 3600, timezone.utc).strftime("%d.%m.%Y %H:%M"), e["league"],
                          f"{e['home']} — {e['away']}", name, p["odds"], p["level"], int(lim) if lim else "", f"{hg}:{ag}",
                          mark.split(" ", 1)[1], round(profit, 2)])
                b = stats.setdefault(p["level"], {"n": 0, "won": 0, "profit": 0.0})
                b["n"] += 1
                b["won"] += 1 if r > 0 else 0
                b["profit"] = round(b["profit"] + profit, 3)
            shown = [ln for ln, p in zip(lines, e["picks"]) if p["level"].startswith("аномалия")]   # в Telegram — только аномалии
            if shown:
                out.append(f"{e['league']}\n{e['home']} — {e['away']}: счёт {hg}:{ag}\n" + "\n".join(shown))
            e["done"] = True
        elif st in ("PST", "CANC", "ABD", "AWD", "WO"):
            if any(p["level"].startswith("аномалия") for p in e["picks"]):
                out.append(f"{e['league']}\n{e['home']} — {e['away']}: матч не состоялся ({st}), сигнал не считается")
            e["done"] = True
        elif loaded and now - e["kick_ms"] > 30 * 3600e3:
            if any(p["level"].startswith("аномалия") for p in e["picks"]):
                out.append(f"{e['league']}\n{e['home']} — {e['away']}: не удалось найти результат, сигнал не считается")
            e["done"] = True
    for g in [g for g, e in log.items() if e.get("done") and now - e["kick_ms"] > 3 * 86400e3]:
        log.pop(g)
    return out


def main():
    now = int(time.time() * 1000)
    data, alerts = load(LINES), load(ALERTS)
    log, stats = load(LOG), load(STATS)
    if not os.path.exists(LOG):   # один раз: переносим сигналы, отправленные до появления итогов
        for gid, st in alerts.items():
            e = data.get(gid)
            if not e or not e.get("s"):
                continue
            try:
                kick = datetime.fromisoformat(e["kick"].replace("Z", "+00:00")).timestamp() * 1000
            except Exception:
                continue
            pre = [x for x in e["s"] if not x.get("live")]
            picks = []
            for k in ("П1", "Х", "П2"):
                if k in st:
                    best = min((x for x in pre if fair(x)), key=lambda x: abs(fair(x)[k] - st[k]), default=None)
                    if best:
                        picks.append({"k": k, "odds": best[k], "level": "сдвиг"})
            if "tot" in st and pre and pre[0].get("тотал") is not None:
                over = st["tot"] > pre[0]["тотал"]
                x = next((x for x in pre if x.get("тотал") == st["tot"]), None)
                if x and x.get("ТБ" if over else "ТМ"):
                    picks.append({"k": "тотал", "line": st["tot"], "over": over, "odds": x["ТБ" if over else "ТМ"], "level": "сдвиг тотала"})
            if picks:
                log[gid] = {"home": e["home"], "away": e["away"], "league": e["league"], "kick_ms": kick, "picks": picks}
        print("перенесено прошлых сигналов:", len(log))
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
                lims = [l.get("amount") for l in k.get("limits") or [] if isinstance(l.get("amount"), (int, float))]
                if lims:
                    r["lim"] = max(lims)   # максимальная ставка Pinnacle на исход матча — показатель «денег за линией"
            elif k.get("type") == "total" and {"over", "under"} <= pr.keys():
                r["тотал"] = pr["over"].get("points")
                r["ТБ"], r["ТМ"] = dec(pr["over"]["price"]), dec(pr["under"]["price"])
        for g, r in snap.items():
            if "П1" not in r:
                continue
            info = games[g]
            e = data.setdefault(str(g), {**{k: info[k] for k in ("home", "away", "kick", "league")}, "s": []})
            e["kick"] = info["kick"]
            if r.get("lim"):
                e["lim"] = r["lim"]
            last = e["s"][-1] if e["s"] else None
            vals = {k: r.get(k) for k in ("П1", "Х", "П2", "тотал", "ТБ", "ТМ")}
            if not last or any(last.get(k) != v for k, v in vals.items()):
                e["s"].append({"t": now, **vals, **({"live": 1} if info["live"] else {})})
                if len(e["s"]) > 150:
                    del e["s"][1]
            seen += 1

    # --- лайв: Pinnacle отдаёт идущий матч отдельным matchup с parentId = id предматчевого ---
    try:
        lmu = get(f"{API}/sports/29/matchups/live")
        lmk = get(f"{API}/sports/29/markets/live/straight")
    except Exception as ex:
        print("live skip", ex)
        lmu, lmk = [], []
    kid = {}
    for m in lmu:
        par = str(m.get("parentId"))
        if m.get("type") == "matchup" and m.get("units") == "Regular" and par in data and par not in kid.values():
            kid[m["id"]] = par
            data[par]["_live"] = m
    lsnap = {}
    for k in lmk:
        g = k.get("matchupId")
        if g not in kid or k.get("period") != 0 or k.get("isAlternate"):
            continue
        r = lsnap.setdefault(g, {})
        pr = {x.get("designation"): x for x in k.get("prices", [])}
        if k.get("type") == "moneyline" and {"home", "draw", "away"} <= pr.keys():
            r["П1"], r["Х"], r["П2"] = (dec(pr[d]["price"]) for d in ("home", "draw", "away"))
        elif k.get("type") == "total" and {"over", "under"} <= pr.keys():
            r["тотал"] = pr["over"].get("points")
            r["ТБ"], r["ТМ"] = dec(pr["over"]["price"]), dec(pr["under"]["price"])
    nlive = 0
    for g, r in lsnap.items():
        if "П1" not in r:
            continue
        e = data[kid[g]]
        m = e.pop("_live")
        sc = {p.get("alignment"): (p.get("state") or {}).get("score") for p in m.get("participants", [])}
        vals = {k: r.get(k) for k in ("П1", "Х", "П2", "тотал", "ТБ", "ТМ")}
        last = e["s"][-1] if e["s"] else None
        if not last or any(last.get(k) != v for k, v in vals.items()):
            e["s"].append({"t": now, **vals, "live": 1, "счёт": f"{sc.get('home')}:{sc.get('away')}",
                           "мин": (m.get("state") or {}).get("minutes")})
            if len(e["s"]) > 150:
                del e["s"][1]
        nlive += 1
    for e in data.values():
        e.pop("_live", None)
    print("лайв-матчей с линией:", nlive)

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
        picks = []
        rev, mv = [], []
        level = 0
        lpicks = log.get(gid, {}).get("picks", [])
        for k in ("П1", "Х", "П2"):
            # откат аномалии: если больше половины движения ушло обратно — сообщаем и помечаем сигнал
            a = st.get(k + "_a")
            if a is None and k in st and any(q["k"] == k and q["level"] == "аномалия" for q in lpicks):
                a = st[k + "_a"] = {"p": st[k], "b": f0[k],   # старые аномалии: база — первый снимок
                                    "lo": next((q["odds"] for q in lpicks if q["k"] == k), cur[k])}
            if not a:
                continue
            last, lo = a.get("last", a["p"]), a.get("lo", cur[k])
            if not a.get("rev") and fc[k] - a["b"] <= (a["p"] - a["b"]) / 2:
                a["rev"] = 1
                a["last"], a["lo"] = fc[k], cur[k]
                rev.append(f"• {names[k]}: кэф вернулся к {cur[k]}, вероятность {fc[k]:.0f}% "
                           f"(на сигнале {a['p']:.0f}%, до сдвига {a['b']:.0f}%) — аномалия отменена")
                for q in lpicks:
                    if q["k"] == k and q["level"] == "аномалия":
                        q["level"], q["rev_odds"] = "аномалия (откат)", cur[k]
            elif abs(fc[k] - last) >= MOVE:   # после аномалии сообщаем о каждом заметном движении этого исхода
                a["last"], a["lo"] = fc[k], cur[k]
                mv.append(f"• {names[k]}: кэф {lo}→{cur[k]}, вероятность {last:.0f}%→{fc[k]:.0f}% ({fc[k] - last:+.1f} п.п.; "
                          f"на аномалии {a['p']:.0f}%, до сдвига {a['b']:.0f}%)")
        for k in ("П1", "Х", "П2"):
            d0, d3 = fc[k] - f0[k], fc[k] - f3[k]
            hit = d0 >= STEP or d3 >= STEP3H
            if not hit or fc[k] - st.get(k, -999) < AGAIN and k in st:
                continue
            big = d0 >= BIG or d3 >= BIG3H
            level = max(level, 2 if big else 1)
            st[k] = fc[k]
            src = first if d0 >= STEP else ago
            if big:
                st[k + "_a"] = {"p": fc[k], "b": fair(src)[k], "lo": cur[k]}
            when = f"с {yer(first['t'])}" if d0 >= STEP else "за 3 часа"
            lines.append(f"• {names[k]}: кэф {src[k]}→{cur[k]}, вероятность {fair(src)[k]:.0f}%→{fc[k]:.0f}% (+{max(d0, d3):.1f} п.п. {when})")
            picks.append({"k": k, "odds": cur[k], "level": "аномалия" if big else "сдвиг", "lim": e.get("lim")})
        if first.get("тотал") is not None and cur.get("тотал") is not None and abs(cur["тотал"] - first["тотал"]) >= 0.5 \
                and st.get("tot") != cur["тотал"]:
            st["tot"] = cur["тотал"]
            level = max(level, 1)
            lines.append(f"• тотал: линия {first['тотал']}→{cur['тотал']} ({'ждут больше голов' if cur['тотал'] > first['тотал'] else 'ждут меньше голов'})")
            over = cur["тотал"] > first["тотал"]
            if cur.get("ТБ" if over else "ТМ"):
                picks.append({"k": "тотал", "line": cur["тотал"], "over": over, "odds": cur["ТБ" if over else "ТМ"], "level": "сдвиг тотала", "lim": e.get("lim")})
        if mv and not rev:
            msgs.append(f"🔄 ДВИЖЕНИЕ после аномалии | {e['league']}\n{e['home']} — {e['away']}, начало {yer(kick)} (Ереван)\n" + "\n".join(mv))
        if rev:
            rev += mv
            msgs.append(f"↩️ ОТКАТ | {e['league']}\n{e['home']} — {e['away']}, начало {yer(kick)} (Ереван)\n" + "\n".join(rev)
                        + "\nЛиния вернулась — похоже, за сдвигом не было серьёзных денег.")
        if lines:
            head = "🚨 АНОМАЛИЯ" if level == 2 else "⚠️ СДВИГ"
            if level == 2:   # в Telegram — только аномалии; сдвиги молча пишутся в журнал и статистику
                msgs.append(f"{head} | {e['league']}\n{e['home']} — {e['away']}, начало {yer(kick)} (Ереван)\n" + "\n".join(lines))
            le = log.setdefault(gid, {"home": e["home"], "away": e["away"], "league": e["league"], "kick_ms": kick, "picks": []})
            le["kick_ms"] = kick
            for p in picks:   # по одному исходу считаем один (последний) сигнал
                le["picks"] = [q for q in le["picks"] if not (q["k"] == p["k"])] + [p]

    cut = now - 86400e3
    for k in list(data):
        try:
            if datetime.fromisoformat(data[k]["kick"].replace("Z", "+00:00")).timestamp() * 1000 < cut:
                data.pop(k)
                alerts.pop(k, None)
        except Exception:
            pass
    os.makedirs("data", exist_ok=True)
    results = settle_signals(log, stats, now)
    for path, obj in ((LINES, data), (ALERTS, alerts), (LOG, log), (STATS, stats)):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    print(f"матчей в снимке: {seen}, всего в файле: {len(data)}, сигналов: {len(msgs)}, с лимитом: {sum(1 for e in data.values() if e.get('lim'))}")
    # не больше 10 сигналов в одном сообщении, сильные первыми
    if os.environ.get("TG_TEST") == "true":
        lg = sorted({e["league"] for e in data.values()})
        tg(f"✅ Сигналы Pinnacle подключены.\nСлежу за {len(data)} матчами в {len(lg)} лигах, снимок каждые 20 минут.\n"
           f"⚠️ СДВИГ: +4 п.п. вероятности с первого снимка или +3 п.п. за 3 часа.\n🚨 АНОМАЛИЯ: +8 п.п. или +5 п.п. за 3 часа.\n"
           f"Тотал: сдвиг основной линии на 0.5+.\n\nЛиги: " + ", ".join(lg))
    if results:
        tot = []
        for lv in ("аномалия", "аномалия (откат)", "сдвиг", "сдвиг тотала"):
            b = stats.get(lv)
            if b and b["n"]:
                tot.append(f"{lv}: {b['won']} из {b['n']} ({b['won'] / b['n'] * 100:.0f}%), прибыль {b['profit']:+.2f} ед. на ставку 1")
        bl = stats.get("по лимиту") or {}
        names_b = [x[0] for x in LIM_BANDS[:-1]] + [LIM_BANDS[-1]]
        rows = [f"{n}: {bl[n]['won']} из {bl[n]['n']} ({bl[n]['won'] / bl[n]['n'] * 100:.0f}%), прибыль {bl[n]['profit']:+.2f}" for n in names_b if bl.get(n, {}).get("n")]
        if rows:
            tot.append("\nПо лимиту матча:\n" + "\n".join(rows))
        for i in range(0, len(results), 10):
            tg("🧾 Итоги сигналов Pinnacle\n\n" + "\n\n".join(results[i:i + 10]) + ("\n\nЗа всё время:\n" + "\n".join(tot) if tot and i + 10 >= len(results) else ""))
    msgs.sort(key=lambda m: not m.startswith("🚨"))
    for i in range(0, min(len(msgs), 30), 10):
        tg("📈 Pinnacle: движение линии\n\n" + "\n\n".join(msgs[i:i + 10]))


if __name__ == "__main__":
    main()

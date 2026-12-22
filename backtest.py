"""Проверка идеи: ставить на исход, куда сильно сдвинулась линия Pinnacle.
Данные: football-data.co.uk (кэфы Pinnacle перед матчем PSH/PSD/PSA и закрывающие PSCH/PSCD/PSCA, тоталы 2.5)."""
import csv, io, json, os, urllib.request
LEAGUES = {"E0": "Англия АПЛ", "E1": "Чемпионшип", "SP1": "Ла Лига", "I1": "Серия A", "D1": "Бундеслига",
           "F1": "Лига 1", "N1": "Эредивизи", "P1": "Португалия", "B1": "Бельгия", "T1": "Турция"}
SEASONS = ["2122", "2223", "2324", "2425", "2526"]


def f(x):
    try:
        v = float(x); return v if v > 1 else None
    except Exception:
        return None


def fair(odds):
    inv = [1 / o for o in odds]; s = sum(inv); return [i / s * 100 for i in inv]


rows = []
for s in SEASONS:
    for code in LEAGUES:
        url = f"https://www.football-data.co.uk/mmz4281/{s}/{code}.csv"
        try:
            raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read().decode("latin-1")
        except Exception as e:
            print("skip", url, e); continue
        for r in csv.DictReader(io.StringIO(raw)):
            r["_lg"], r["_s"] = code, s
            rows.append(r)
print("матчей:", len(rows))

# bets[(market, threshold, price)] -> list of (won, odds)
res = {}
def add(key, won, odds):
    if odds: res.setdefault(key, []).append((won, odds))

THR = [3, 4, 6, 8]
for r in rows:
    ftr = r.get("FTR")
    if ftr not in ("H", "D", "A"):
        continue
    o = [f(r.get(k)) for k in ("PSH", "PSD", "PSA")]
    c = [f(r.get(k)) for k in ("PSCH", "PSCD", "PSCA")]
    avgc = [f(r.get(k)) for k in ("AvgCH", "AvgCD", "AvgCA")]
    maxc = [f(r.get(k)) for k in ("MaxCH", "MaxCD", "MaxCA")]
    b365o = [f(r.get(k)) for k in ("B365H", "B365D", "B365A")]
    if all(o) and all(c):
        fo, fc = fair(o), fair(c)
        for i, res_k in enumerate("HDA"):
            d = fc[i] - fo[i]
            won = ftr == res_k
            for t in THR:
                if d >= t:
                    add(("1X2", t, "Pinnacle закрытие (после сдвига)"), won, c[i])
                    add(("1X2", t, "средний кэф рынка на закрытии"), won, avgc[i])
                    add(("1X2", t, "лучший кэф рынка на закрытии"), won, maxc[i])
                    add(("1X2", t, "Pinnacle ДО сдвига (старая цена)"), won, o[i])
                    add(("1X2", t, "Bet365 ДО сдвига (старая цена)"), won, b365o[i])
            add(("1X2", 0, "все исходы, Pinnacle закрытие"), won, c[i])
    # тотал 2.5
    to = [f(r.get("P>2.5")), f(r.get("P<2.5"))]; tc = [f(r.get("PC>2.5")), f(r.get("PC<2.5"))]
    mc = [f(r.get("MaxC>2.5")), f(r.get("MaxC<2.5"))]
    try:
        goals = int(r["FTHG"]) + int(r["FTAG"])
    except Exception:
        continue
    if all(to) and all(tc):
        fo, fc = fair(to), fair(tc)
        for i, name in enumerate(("ТБ", "ТМ")):
            d = fc[i] - fo[i]; won = goals > 2.5 if i == 0 else goals < 2.5
            for t in THR:
                if d >= t:
                    add(("Тотал 2.5", t, "Pinnacle закрытие (после сдвига)"), won, tc[i])
                    add(("Тотал 2.5", t, "лучший кэф рынка на закрытии"), won, mc[i])
                    add(("Тотал 2.5", t, "Pinnacle ДО сдвига (старая цена)"), won, to[i])

out = []
for (mkt, t, price), bets in sorted(res.items(), key=lambda x: (x[0][0], x[0][1], x[0][2])):
    n = len(bets); w = sum(1 for b in bets if b[0]); profit = sum((b[1] - 1) if b[0] else -1 for b in bets)
    avg = sum(b[1] for b in bets) / n
    out.append({"рынок": mkt, "сдвиг_пп": t, "по_какому_кэфу": price, "ставок": n, "выиграло_%": round(w / n * 100, 1),
                "средний_кэф": round(avg, 2), "ROI_%": round(profit / n * 100, 2)})
os.makedirs("results", exist_ok=True)
json.dump({"матчей": len(rows), "строки": out}, open("results/backtest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for x in out: print(x)

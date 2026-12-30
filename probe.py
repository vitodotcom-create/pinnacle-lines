import json,urllib.request,time
from datetime import datetime,timezone,timedelta
from snapshot import same_team
def get(u):
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0"}),timeout=40) as r: return json.loads(r.read().decode())
    except Exception as e: print("ERR",u[:110],e); return {}
log=json.load(open('data/alerts_log.json')); n=time.time()*1000
days=set()
for e in log.values():
    d=datetime.fromtimestamp(e['kick_ms']/1000,timezone.utc)
    days|={d.strftime('%Y%m%d'),(d-timedelta(days=1)).strftime('%Y%m%d')}
ev={}
for d in sorted(days):
    r=get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard?dates={d}&limit=900")
    L=r.get('events',[]); print('DAY',d,len(L)); ev.update({x['id']:x for x in L})
rows=[]
for x in ev.values():
    c=x['competitions'][0]; t={k['homeAway']:k for k in c['competitors']}
    rows.append((datetime.fromisoformat(x['date'].replace('Z','+00:00')).timestamp()*1000,t['home']['team']['displayName'],t['away']['team']['displayName'],t['home'].get('score'),t['away'].get('score'),c['status']['type']['name'],c['status'].get('displayClock'),[z.get('displayValue') or z.get('value') for z in t['home'].get('linescores',[])]))
for g,e in sorted(log.items(),key=lambda x:x[1]['kick_ms']):
    if e.get('done'): continue
    m=[r for r in rows if abs(r[0]-e['kick_ms'])<=30*60e3 and same_team(r[1],e['home']) and same_team(r[2],e['away'])]
    o=[r for r in rows if abs(r[0]-e['kick_ms'])<=30*60e3 and (same_team(r[1],e['home']) or same_team(r[2],e['away']))]
    print('SIG','due' if n-e['kick_ms']>9e6 else 'next',e['league'],'|',e['home'],'-',e['away'],'=>',[r[1:] for r in m] or ('ONE-SIDE',[r[1:] for r in o]))
from collections import Counter
print('STATUS',Counter(r[5] for r in rows))
print('SAMPLE',[r[1:] for r in rows if 'AET' in r[5] or 'PEN' in r[5]][:3])
t=get("https://raw.githubusercontent.com/vitodotcom-create/msx/claude/focused-ritchie-npbods/data/liveball.json")
now=datetime.now(timezone(timedelta(hours=4)))
for i in t.get('items',[])[1:]:
    f=i['titleFooter']
    try: k=datetime.strptime(f"2026.{f}","%Y.%d.%m · %H:%M").replace(tzinfo=timezone(timedelta(hours=4))).timestamp()*1000
    except ValueError: print('TILE',i['title'],f); continue
    print('TILE',i.get('titleHeader'),'|',i['title'],f,'=>',[r[1:3] for r in rows if abs(r[0]-k)<60e3][:4])

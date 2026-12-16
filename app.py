import base64, hashlib, hmac, html, ipaddress, json, os, secrets, sqlite3, time, urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from savemgr import download_title_archive, list_inventory
from garlic_backend import DownloadSession
import threading
RETAIL_SESSION = None
RETAIL_LOCK = threading.Lock()
import socket

BIND_IP = os.environ.get('BIND_IP', '127.0.0.1')
SYNC_PORT = int(os.environ.get('SYNC_PORT', '8085'))

DATA=Path(os.environ.get('DATA_DIR','data')); DATA.mkdir(parents=True,exist_ok=True)
DB=DATA/'sync.sqlite'; BACKUPS=DATA/'backups'; BACKUPS.mkdir(exist_ok=True)
PASSWORD=os.environ.get('SYNC_PASSWORD',''); TOKEN=secrets.token_hex(32)
MAX=512*1024*1024

def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c

def init():
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS profiles(kind TEXT PRIMARY KEY, ip TEXT, title TEXT, account TEXT);
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, direction TEXT NOT NULL, step INTEGER DEFAULT 0, backup TEXT, digest TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
        ''')

def private_ip(s):
    a=ipaddress.IPv4Address(s)
    if not any(a in ipaddress.IPv4Network(n) for n in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']): raise ValueError('Use a private IP address on your local network.')
    return str(a)

def discover_consoles():
    """Send a local PS5 DDP discovery request; do not infer jailbreak status."""
    local = private_ip(BIND_IP)
    found = {}
    request = b"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:00030000\n"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind((local, 0))
        sock.sendto(request, ('255.255.255.255', 1006))
        end = time.monotonic() + 3
        while time.monotonic() < end:
            sock.settimeout(max(0.01, end-time.monotonic()))
            try:
                raw, sender = sock.recvfrom(4096)
            except socket.timeout:
                break
            if not raw.startswith(b'HTTP/1.1'):
                continue
            fields = {}
            for line in raw.decode('utf-8', errors='replace').splitlines()[1:]:
                if ':' in line:
                    key, value = line.split(':',1)
                    fields[key.strip().lower()] = value.strip()
            if fields.get('host-type','').upper() != 'PS5':
                continue
            try:
                ip = private_ip(sender[0])
            except ValueError:
                continue
            found[ip] = (fields.get('host-name','PS5'), fields.get('system-version',''))
    return sorted(found.items())

def e(s): return html.escape(str(s or ''),quote=True)

def steps(direction):
    if direction=='to_mod':
        return [('Prepare the regular PS5','Close GTA VI and return to the PS5 home screen. In GarlicTransfer, select this console and request its save list. If the console requests physical authorization, follow the power-button instructions displayed by GarlicTransfer.'),('Download and back up','Download a copy of the save with GarlicTransfer. Select the exported file below to back it up on the server and calculate its SHA-256 checksum.'),('Prepare the jailbroken PS5','Make sure the console is on your local network and disconnected from PSN. Start Garlic SaveMgr according to its official guide and check that the service responds.'),('Prepare the region and account','Compare the source and destination game and account IDs. Use the documented Garlic features where compatible. Keep the original backup.'),('Import and verify','With the game closed, follow the SaveMgr import procedure. Launch the game and check that the save loads. Do not confirm this step if an error occurs.')]
    return [('Prepare the jailbroken PS5','Close GTA VI. Send garlic-savemgr.elf to the elfldr service using the supported method for your console. Open http://YOUR-PS5-IP:8082 and verify that the SaveMgr interface loads.'),('Export and back up','Choose Download from SaveMgr to fetch the complete title archive directly to the Beelink. It may include multiple local users. Alternatively, select a manually exported file.'),('Prepare the region and account','Check the destination title and account. Prepare a compatible copy using the documented Garlic features. Do not modify the original backup.'),('Back up the regular PS5','In GarlicTransfer, download and verify a separate backup of the destination saves before considering any replacement. Stop if you cannot verify it.'),('Transfer and verify','Follow the GarlicTransfer Upload workflow and the confirmation prompts on the regular PS5. It may require removing an existing save; never do this without a verified backup. Launch the game and check that the save loads.')]

CSS='''*{box-sizing:border-box}body{margin:0;background:#10141d;color:#eef3fa;font:16px system-ui,sans-serif}main{max-width:720px;margin:auto;padding:24px 16px 48px}header{display:flex;justify-content:space-between;align-items:center}h1{font-size:25px;margin:8px 0}h2{font-size:19px;margin:0 0 12px}p{line-height:1.5}small,.muted{color:#aab6c7}section{background:#1b2331;border:1px solid #344158;border-radius:16px;padding:18px;margin:16px 0}button,a.btn{display:inline-block;border:0;border-radius:10px;padding:13px 15px;background:#82b5ff;color:#101827;font:inherit;font-weight:650;text-decoration:none;cursor:pointer}button.secondary,a.secondary{background:#344158;color:#fff}input,select{width:100%;padding:12px;margin:5px 0 12px;background:#10141d;color:white;border:1px solid #53617a;border-radius:8px;font:inherit}label{display:block}form{margin:0 0 10px}progress{width:100%;height:18px;accent-color:#82b5ff}a{color:#a8caff}.row{display:flex;gap:10px;flex-wrap:wrap}.warn{color:#ffd48a}.tag{font-size:12px;border:1px solid #53617a;padding:6px 8px;border-radius:8px}.entry{border-top:1px solid #344158;padding:10px 0;overflow-wrap:anywhere}'''

def hidden(): return f'<input type="hidden" name="token" value="{TOKEN}">'
def page(body): return f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>PS5 Save Sync</title><style>{CSS}</style><main><header><h1>PS5 Save Sync</h1><span class="tag">Prototype · local</span></header><p class="muted">Beelink · Save management</p>{body}</main></html>'

class Handler(BaseHTTPRequestHandler):
    def auth(self):
        want='Basic '+base64.b64encode(('admin:'+PASSWORD).encode()).decode()
        if PASSWORD and hmac.compare_digest(self.headers.get('Authorization',''),want): return True
        self.send_response(401); self.send_header('WWW-Authenticate','Basic realm="Save Sync"'); self.end_headers(); return False
    def reply(self,body,status=200,kind='text/html; charset=utf-8'):
        b=body.encode(); self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(b))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(b)
    def redirect(self,path='/'):
        self.send_response(303); self.send_header('Location',path); self.end_headers()
    def do_GET(self):
        if not self.auth(): return
        path=urlsplit(self.path).path
        if path=='/retail':
            with db() as c:
                profiles={p['kind']:p for p in c.execute('SELECT * FROM profiles')}
            if len(profiles)!=2:
                return self.reply(page('<p>Register both consoles first.</p><a href="/">Back</a>'),400)
            session=RETAIL_SESSION
            body='<section><h2>Regular PS5 — live GarlicTransfer</h2><p>Start the upstream garlic-local-worker.elf on the jailbroken PS5. Keep both consoles on the LAN and the game closed. The worker must be listening on port 9022.</p>'
            if not session or session.process.poll() is not None:
                body+=f'<form method="post" action="/retail-start">{hidden()}<label>Decimal PSN account ID (not password)<input name="account" value="{e(profiles["retail"]["account"])}" required inputmode="numeric"></label><button>Browse console saves</button></form>'
            if session:
                s=session.snapshot()
                body+=f'<p><strong>{e(s["state"])}</strong> — {e(s["message"])}</p>'
                if s["error"]: body+=f'<p class="warn">{e(s["error"])}</p>'
                if s["state"]=="authorization":
                    body+='<p class="warn">On the regular PS5, briefly press the power button until it beeps, then release.</p>'
                if s["progress"]: body+=f'<p>Backend progress: {e(json.dumps(s["progress"]))}</p>'
                if s["downloaded"]: body+=f'<p>Downloaded entries: {e(s["downloaded"])} · server folder: {e(s["output"])}</p>'
                if s["state"]=="ready":
                    users={str(u["id"]):u.get("name",u["id"]) for u in s["users"]}
                    body+=f'<form method="post" action="/retail-download">{hidden()}'
                    for x in s["entries"]:
                        body+=f'<label><input style="width:auto" type="checkbox" name="entry" value="{int(x["id"])}">{e(x["title"])} — {e(users.get(str(x["owner"]),x["owner"]))} {"(downloaded)" if x.get("downloaded") else ""}</label>'
                    body+='<button>Download selected</button></form>'
                    body+=f'<form method="post" action="/retail-finish">{hidden()}<button>Finish and reboot regular PS5</button></form>'
                if s["state"] in ("connecting","authorization","downloading","finishing"):
                    body+='<script>setTimeout(()=>location.reload(),2000)</script>'
            return self.reply(page(body+'<p><a href="/retail">Refresh</a> · <a href="/">Back</a></p></section>'))
        if path=='/inventory':
            with db() as c: p=c.execute("SELECT ip FROM profiles WHERE kind='mod'").fetchone()
            if not p: return self.reply(page('<p>Register the jailbroken PS5 first.</p><a href="/">Back</a>'),400)
            try:
                rows=list_inventory(p['ip'])
            except Exception as exc:
                return self.reply(page(f'<p>SaveMgr inventory failed: {e(exc)}</p><a href="/">Back</a>'),502)
            body='<section><h2>Jailbroken PS5 — live SaveMgr inventory</h2><p>Select a game and user. The current archive download includes the entire title, not just the chosen account.</p>'
            for row in rows:
                body+=f'<form method="post" action="/inventory-select">{hidden()}<input type="hidden" name="title" value="{e(row["title"])}"><input type="hidden" name="account" value="{e(row["uid"])}"><p>{e(row["game"])} · {e(row["user"])} · {row["count"]} save(s)</p><button>Select</button></form>'
            if not rows: body+='<p>No internal PS5 saves found.</p>'
            return self.reply(page(body+'<a href="/">Back</a></section>'))
        if path=='/status':
            with db() as c: p=c.execute("SELECT ip FROM profiles WHERE kind='mod'").fetchone()
            if not p: return self.reply(page('<p>Register the jailbroken PS5 first.</p><a href="/">Back</a>'),400)
            try:
                ip=private_ip(p['ip'])
                # Disable system proxy and redirects; only query the configured LAN address.
                class NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self,*args,**kwargs): return None
                op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
                with op.open(f'http://{ip}:8082/api/cloud/status',timeout=3) as r: json.loads(r.read(65536))
                msg='SaveMgr is responding on the network. This does not establish save compatibility or worker availability.'
            except Exception: msg='SaveMgr did not return JSON. Check the IP address, network, and whether the service is running.'
            return self.reply(page(f'<section><h2>Connection</h2><p>{e(msg)}</p><a href="/">Back</a></section>'))
        if path!='/': return self.reply('Not found',404)
        with db() as c:
            profiles={p['kind']:p for p in c.execute('SELECT * FROM profiles')}; jobs=c.execute('SELECT * FROM jobs ORDER BY id DESC LIMIT 20').fetchall()
        body='<section><h2>New transfer</h2><p>Guided setup. This version does not transfer or convert saves automatically.</p><form method="post" action="/new">'+hidden()+'<div class="row"><button name="direction" value="to_mod">Regular → Jailbroken</button><button name="direction" value="to_retail">Jailbroken → Regular</button></div></form></section>'
        for j in jobs[:1]:
            st=steps(j['direction']); i=j['step']; body+=f'<section><h2>Transfer #{j["id"]}</h2><progress max="5" value="{i}"></progress><p class="muted">{i} of 5 steps confirmed by you</p>'
            if i>=len(st): body+='<p>Workflow confirmed by the user. This is not automatic console verification.</p>'
            else:
                title,desc=st[i]; body+=f'<h2>{i+1}. {e(title)}</h2><p>{e(desc)}</p><p class="warn">Action required.</p>'
                if i==1:
                    body+=f'<label>Backup file<input id="file" type="file"></label><button type="button" onclick="upload({j["id"]})">Save backup</button><p id="uploadstatus" aria-live="polite">{"Backup recorded" if j["backup"] else "No backup yet"}</p>'
                if i==1 and j['direction']=='to_retail':
                    body+=f'<form method="post" action="/savemgr-backup" onsubmit="this.querySelector(\'button\').disabled=true;this.querySelector(\'button\').textContent=\'Downloading and verifying…\'">{hidden()}<input type="hidden" name="id" value="{j["id"]}"><p class="muted">Downloads the full registered title archive; may include multiple local accounts.</p><button>Download from SaveMgr</button></form>'
                if j['backup']: body+=f'<p class="muted">SHA-256: {e(j["digest"])}</p>'
                body+=f'<form method="post" action="/advance">{hidden()}<input type="hidden" name="id" value="{j["id"]}"><input type="hidden" name="step" value="{i}"><button {"disabled" if i==1 and not j["backup"] else ""}>Confirm and continue</button></form>'
            body+='</section>'
        body+='<section><h2>Registered consoles</h2><p class="muted">Discover your PS5 consoles or enter their addresses manually. Select which console is regular and which is jailbroken. Browse each console to select games and users. Manual fields remain available.</p><p><a class="btn secondary" href="/?discover=1">Discover consoles</a></p>'
        discovered = []
        if parse_qs(urlsplit(self.path).query).get('discover') == ['1']:
            try:
                discovered = discover_consoles()
                body+=f'<p>{len(discovered)} PS5 console(s) found. Select a console for each role below.</p>' if discovered else '<p>No consoles responded. Ensure both are on and on the same LAN, or enter their IP addresses manually.</p>'
            except (OSError, ValueError) as exc:
                body+=f'<p>Discovery unavailable: {e(exc)}. Check BIND_IP or enter IP addresses manually.</p>'
        body+='<form method="post" action="/profiles">'+hidden()
        for kind,label in [('retail','Regular PS5'),('mod','Jailbroken PS5')]:
            p=profiles.get(kind,{})
            body+=f'<h3>{label}</h3>'
            if discovered:
                body+=f'<label>Detected consoles<select onchange="document.getElementById(\'{kind}_ip\').value=this.value"><option value="">Choose a console</option>'
                for ip,(name,firmware) in discovered:
                    body+=f'<option value="{e(ip)}">{e(name)} — {e(ip)} ({e(firmware)})</option>'
                body+='</select></label>'
            for key,lab,ph in [('ip','Local IP address','192.168.1.20'),('title','Game title ID','PPSA…'),('account','Account reference','My profile')]:
                body+=f'<label>{lab}<input id="{kind}_{key}" name="{kind}_{key}" value="{e(p[key] if p else "")}" placeholder="{ph}" {"required" if key=="ip" else ""}></label>'
        body+='<button>Save profiles</button></form><a class="btn secondary" href="/status">Check SaveMgr</a><p><a class="btn secondary" href="/inventory">Browse jailbroken saves</a></p><p><a class="btn secondary" href="/retail">Browse regular saves</a></p></section><section><h2>History</h2>'
        for j in jobs: body+=f'<div class="entry">#{j["id"]} · {e("Regular → Jailbroken" if j["direction"]=="to_mod" else "Jailbroken → Regular")} · {j["step"]}/5 · {e(j["created"])} UTC {"· backup saved" if j["backup"] else ""}</div>'
        body+='</section><section><h2>Help</h2><a href="https://github.com/earthonion/GarlicTransfer">GarlicTransfer guide</a><p><a href="https://github.com/earthonion/garlic-savemgr/">Garlic SaveMgr guide</a></p></section>'
        body+=f'''<script>async function upload(id){{let f=document.getElementById('file').files[0],s=document.getElementById('uploadstatus');if(!f){{s.textContent='Select a file';return;}}s.textContent='Saving backup…';try{{let r=await fetch('/backup?id='+id,{{method:'POST',headers:{{'X-Sync-Token':'{TOKEN}','Content-Type':'application/octet-stream'}},body:f}});if(!r.ok)throw Error(await r.text());location.reload();}}catch(x){{s.textContent='Error: '+x.message;}}}}</script>'''
        self.reply(page(body))
    def do_POST(self):
        if not self.auth(): return
        path=urlsplit(self.path); n=int(self.headers.get('Content-Length','0'))
        if path.path=='/backup':
            if not hmac.compare_digest(self.headers.get('X-Sync-Token',''),TOKEN): return self.reply('Invalid token',403)
            if not 0<n<=MAX: return self.reply('Empty file or larger than 512 MiB',400)
            try: jid=int(parse_qs(path.query)['id'][0])
            except Exception: return self.reply('Invalid ID',400)
            with db() as c:
                job=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
                if not job or job['step']!=1: return self.reply('Incorrect step',409)
            filename=f'job-{jid}-{secrets.token_hex(8)}.bin'; tmp=BACKUPS/(filename+'.tmp'); h=hashlib.sha256()
            try:
                with tmp.open('xb') as f:
                    remaining=n
                    while remaining:
                        chunk=self.rfile.read(min(remaining,65536))
                        if not chunk: raise ValueError('Incomplete file')
                        f.write(chunk); h.update(chunk); remaining-=len(chunk)
                    f.flush(); os.fsync(f.fileno())
                tmp.rename(BACKUPS/filename)
                with db() as c: c.execute('UPDATE jobs SET backup=?,digest=? WHERE id=? AND step=1',(filename,h.hexdigest(),jid))
            except Exception:
                tmp.unlink(missing_ok=True); return self.reply('Could not save backup',500)
            return self.reply('OK',kind='text/plain')
        if not 0<n<=16384: return self.reply('Invalid request',400)
        values=parse_qs(self.rfile.read(n).decode(),keep_blank_values=True)
        form={k:v[0] for k,v in values.items()}
        if not hmac.compare_digest(form.get('token',''),TOKEN): return self.reply('Invalid token',403)
        global RETAIL_SESSION
        try:
            if path.path in ('/retail-start','/retail-download','/retail-finish'):
                with RETAIL_LOCK:
                    if path.path=='/retail-start':
                        if RETAIL_SESSION and RETAIL_SESSION.process.poll() is None:
                            raise ValueError('A console session is already open.')
                        with db() as c:
                            profiles={p['kind']:p for p in c.execute('SELECT * FROM profiles')}
                        if len(profiles)!=2: raise ValueError('Register both consoles first.')
                        account=form['account'].strip()
                        RETAIL_SESSION=DownloadSession(profiles['retail']['ip'],profiles['mod']['ip'],account,DATA/'retail-downloads'/secrets.token_hex(12))
                        with db() as c: c.execute("UPDATE profiles SET account=? WHERE kind='retail'",(account,))
                    elif not RETAIL_SESSION:
                        raise ValueError('No open session.')
                    elif path.path=='/retail-download':
                        RETAIL_SESSION.select([int(x) for x in values.get('entry',[])])
                    else:
                        RETAIL_SESSION.finish()
                return self.redirect('/retail')
            with db() as c:
                if path.path=='/inventory-select':
                    p=c.execute("SELECT ip FROM profiles WHERE kind='mod'").fetchone()
                    if not p: raise ValueError('Register the jailbroken console.')
                    rows=list_inventory(p['ip'])
                    if not any(x['title']==form['title'] and x['uid']==form['account'] for x in rows):
                        raise ValueError('Save no longer present; refresh inventory.')
                    c.execute("UPDATE profiles SET title=?, account=? WHERE kind='mod'",(form['title'],form['account']))
                elif path.path=='/profiles':
                    if private_ip(form['retail_ip']) == private_ip(form['mod_ip']):
                        raise ValueError('Select two different consoles.')
                    for kind in ('retail','mod'):
                        ip=private_ip(form[kind+'_ip']); title=form[kind+'_title'].strip(); account=form[kind+'_account'].strip()
                        if len(title)>40 or len(account)>100: raise ValueError('Invalid profile')
                        c.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?,?)',(kind,ip,title,account))
                elif path.path=='/savemgr-backup':
                    jid=int(form['id'])
                    job=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
                    profile=c.execute("SELECT * FROM profiles WHERE kind='mod'").fetchone()
                    if not job or job['direction']!='to_retail' or job['step']!=1:
                        raise ValueError('Start a Jailbroken → Regular transfer and complete preparation first.')
                    if not profile:
                        raise ValueError('Register the jailbroken console and its title ID first.')
                    try:
                        name,digest,size=download_title_archive(profile['ip'],profile['title'],BACKUPS)
                    except Exception as exc:
                        raise ValueError('SaveMgr backup failed: '+str(exc)) from exc
                    result=c.execute('UPDATE jobs SET backup=?,digest=? WHERE id=? AND step=1',(name,digest,jid))
                    if result.rowcount!=1:
                        raise ValueError('Transfer step changed. Archive retained in backup storage.')
                elif path.path=='/new':
                    d=form['direction']; assert d in ('to_mod','to_retail'); c.execute('INSERT INTO jobs(direction) VALUES(?)',(d,))
                elif path.path=='/advance':
                    jid=int(form['id']); step=int(form['step']); j=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
                    if not j or step!=j['step'] or not 0<=step<5 or (step==1 and not j['backup']): raise ValueError('Invalid step or backup')
                    c.execute('UPDATE jobs SET step=step+1 WHERE id=? AND step=?',(jid,step))
                else: return self.reply('Not found',404)
        except (ValueError,KeyError,AssertionError,OSError,RuntimeError) as x: return self.reply(page(f'<p>Error: {e(x)}</p><a href="/">Back</a>'),400)
        self.redirect()

if __name__=='__main__':
    if len(PASSWORD)<12: raise SystemExit('Set SYNC_PASSWORD to at least 12 characters.')
    init(); ThreadingHTTPServer((BIND_IP,SYNC_PORT),Handler).serve_forever()

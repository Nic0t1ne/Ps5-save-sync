import base64, hashlib, hmac, html, ipaddress, json, os, secrets, sqlite3, time, urllib.request
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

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
    if not any(a in ipaddress.IPv4Network(n) for n in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']): raise ValueError('Usa una IP privada de tu red local.')
    return str(a)

def e(s): return html.escape(str(s or ''),quote=True)

def steps(direction):
    if direction=='to_mod':
        return [('Preparar la PS5 original','Cierra GTA VI y deja la consola en inicio. En GarlicTransfer, selecciona esta consola y solicita explorar sus saves. Si la consola lo pide, pulsa brevemente el botón de encendido hasta oír el pitido; no lo mantengas pulsado.'),('Descargar y respaldar','Descarga una copia de la partida con GarlicTransfer. Selecciona el archivo exportado abajo para crear una copia en el servidor y comprobar su SHA-256.'),('Preparar la PS5 modificada','Comprueba que la consola esté en tu red local, sin PSN. Abre Garlic SaveMgr según su guía oficial; verifica que el servicio responde.'),('Preparar la región y el usuario','Compara los identificadores del juego y del usuario de origen y destino. Usa las funciones documentadas de Garlic cuando sean compatibles. Conserva el respaldo original.'),('Importar y verificar','Con el juego cerrado, sigue la función de importación de SaveMgr. Abre el juego y comprueba que la partida carga. No confirmes si hay algún error.')]
    return [('Preparar la PS5 modificada','Cierra GTA VI. Abre Garlic SaveMgr según su guía oficial y verifica que responde.'),('Exportar y respaldar','Exporta una copia de la partida desde SaveMgr. Selecciona el archivo abajo para respaldarlo en el Beelink y calcular SHA-256.'),('Preparar la región y el usuario','Comprueba el título y la cuenta de destino. Prepara una copia compatible mediante las funciones documentadas de Garlic. No cambies el respaldo original.'),('Respaldar la PS5 original','En GarlicTransfer, descarga y verifica una copia independiente de las partidas actuales del destino antes de considerar cualquier reemplazo. Si no puedes verificarla, detente.'),('Transferir y verificar','Sigue el flujo de Upload de GarlicTransfer y sus confirmaciones en la PS5 original. Puede requerir retirar la partida anterior; no lo hagas sin respaldo verificado. Abre el juego y comprueba que carga.')]

CSS='''*{box-sizing:border-box}body{margin:0;background:#10141d;color:#eef3fa;font:16px system-ui,sans-serif}main{max-width:720px;margin:auto;padding:24px 16px 48px}header{display:flex;justify-content:space-between;align-items:center}h1{font-size:25px;margin:8px 0}h2{font-size:19px;margin:0 0 12px}p{line-height:1.5}small,.muted{color:#aab6c7}section{background:#1b2331;border:1px solid #344158;border-radius:16px;padding:18px;margin:16px 0}button,a.btn{display:inline-block;border:0;border-radius:10px;padding:13px 15px;background:#82b5ff;color:#101827;font:inherit;font-weight:650;text-decoration:none;cursor:pointer}button.secondary,a.secondary{background:#344158;color:#fff}input{width:100%;padding:12px;margin:5px 0 12px;background:#10141d;color:white;border:1px solid #53617a;border-radius:8px;font:inherit}label{display:block}form{margin:0 0 10px}progress{width:100%;height:18px;accent-color:#82b5ff}a{color:#a8caff}.row{display:flex;gap:10px;flex-wrap:wrap}.warn{color:#ffd48a}.tag{font-size:12px;border:1px solid #53617a;padding:6px 8px;border-radius:8px}.entry{border-top:1px solid #344158;padding:10px 0;overflow-wrap:anywhere}'''

def hidden(): return f'<input type="hidden" name="token" value="{TOKEN}">'
def page(body): return f'<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>PS5 Save Sync</title><style>{CSS}</style><main><header><h1>PS5 Save Sync</h1><span class="tag">Prototipo · local</span></header><p class="muted">Beelink · Gestión de partidas</p>{body}</main></html>'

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
        if path=='/status':
            with db() as c: p=c.execute("SELECT ip FROM profiles WHERE kind='mod'").fetchone()
            if not p: return self.reply(page('<p>Registra primero la PS5 modificada.</p><a href="/">Volver</a>'),400)
            try:
                ip=private_ip(p['ip'])
                # Disable system proxy and redirects; only query the configured LAN address.
                class NoRedirect(urllib.request.HTTPRedirectHandler):
                    def redirect_request(self,*args,**kwargs): return None
                op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
                with op.open(f'http://{ip}:8082/api/cloud/status',timeout=3) as r: json.loads(r.read(65536))
                msg='SaveMgr responde en la red. Esto no demuestra compatibilidad de saves ni disponibilidad del worker.'
            except Exception: msg='SaveMgr no respondió con JSON. Revisa IP, red y que el servicio esté iniciado.'
            return self.reply(page(f'<section><h2>Conexión</h2><p>{e(msg)}</p><a href="/">Volver</a></section>'))
        if path!='/': return self.reply('No encontrado',404)
        with db() as c:
            profiles={p['kind']:p for p in c.execute('SELECT * FROM profiles')}; jobs=c.execute('SELECT * FROM jobs ORDER BY id DESC LIMIT 20').fetchall()
        body='<section><h2>Nueva transferencia</h2><p>Asistente guiado. No envía ni convierte partidas automáticamente en esta versión.</p><form method="post" action="/new">'+hidden()+'<div class="row"><button name="direction" value="to_mod">Original → Jailbreak</button><button name="direction" value="to_retail">Jailbreak → Original</button></div></form></section>'
        for j in jobs[:1]:
            st=steps(j['direction']); i=j['step']; body+=f'<section><h2>Transferencia #{j["id"]}</h2><progress max="5" value="{i}"></progress><p class="muted">{i} de 5 pasos confirmados por ti</p>'
            if i>=len(st): body+='<p>Flujo confirmado por el usuario. No es una verificación automática de la consola.</p>'
            else:
                title,desc=st[i]; body+=f'<h2>{i+1}. {e(title)}</h2><p>{e(desc)}</p><p class="warn">Tu intervención es necesaria.</p>'
                if i==1:
                    body+=f'<label>Archivo de respaldo<input id="file" type="file"></label><button type="button" onclick="upload({j["id"]})">Guardar respaldo</button><p id="uploadstatus" aria-live="polite">{"Respaldo registrado" if j["backup"] else "Aún no hay respaldo"}</p>'
                if j['backup']: body+=f'<p class="muted">SHA-256: {e(j["digest"])}</p>'
                body+=f'<form method="post" action="/advance">{hidden()}<input type="hidden" name="id" value="{j["id"]}"><input type="hidden" name="step" value="{i}"><button {"disabled" if i==1 and not j["backup"] else ""}>Confirmar y continuar</button></form>'
            body+='</section>'
        body+='<section><h2>Consolas registradas</h2><p class="muted">Usa IPs reservadas en tu router. Los títulos y cuentas se introducen manualmente por ahora.</p><form method="post" action="/profiles">'+hidden()
        for kind,label in [('retail','PS5 original'),('mod','PS5 jailbreak')]:
            p=profiles.get(kind,{})
            body+=f'<h3>{label}</h3>'
            for key,lab,ph in [('ip','IP local','192.168.1.20'),('title','ID del juego','PPSA…'),('account','Referencia del usuario','Mi perfil')]:
                body+=f'<label>{lab}<input name="{kind}_{key}" value="{e(p[key] if p else "")}" placeholder="{ph}" required></label>'
        body+='<button>Guardar perfiles</button></form><a class="btn secondary" href="/status">Comprobar SaveMgr</a></section><section><h2>Historial</h2>'
        for j in jobs: body+=f'<div class="entry">#{j["id"]} · {e("Original → Jailbreak" if j["direction"]=="to_mod" else "Jailbreak → Original")} · {j["step"]}/5 · {e(j["created"])} UTC {"· respaldo guardado" if j["backup"] else ""}</div>'
        body+='</section><section><h2>Ayuda</h2><a href="https://github.com/earthonion/GarlicTransfer">Guía GarlicTransfer</a><p><a href="https://github.com/earthonion/garlic-savemgr/">Guía Garlic SaveMgr</a></p></section>'
        body+=f'''<script>async function upload(id){{let f=document.getElementById('file').files[0],s=document.getElementById('uploadstatus');if(!f){{s.textContent='Selecciona un archivo';return;}}s.textContent='Guardando respaldo…';try{{let r=await fetch('/backup?id='+id,{{method:'POST',headers:{{'X-Sync-Token':'{TOKEN}','Content-Type':'application/octet-stream'}},body:f}});if(!r.ok)throw Error(await r.text());location.reload();}}catch(x){{s.textContent='Error: '+x.message;}}}}</script>'''
        self.reply(page(body))
    def do_POST(self):
        if not self.auth(): return
        path=urlsplit(self.path); n=int(self.headers.get('Content-Length','0'))
        if path.path=='/backup':
            if not hmac.compare_digest(self.headers.get('X-Sync-Token',''),TOKEN): return self.reply('Token inválido',403)
            if not 0<n<=MAX: return self.reply('Archivo vacío o superior a 512 MiB',400)
            try: jid=int(parse_qs(path.query)['id'][0])
            except Exception: return self.reply('ID inválido',400)
            with db() as c:
                job=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
                if not job or job['step']!=1: return self.reply('Paso incorrecto',409)
            filename=f'job-{jid}-{secrets.token_hex(8)}.bin'; tmp=BACKUPS/(filename+'.tmp'); h=hashlib.sha256()
            try:
                with tmp.open('xb') as f:
                    remaining=n
                    while remaining:
                        chunk=self.rfile.read(min(remaining,65536))
                        if not chunk: raise ValueError('Archivo incompleto')
                        f.write(chunk); h.update(chunk); remaining-=len(chunk)
                    f.flush(); os.fsync(f.fileno())
                tmp.rename(BACKUPS/filename)
                with db() as c: c.execute('UPDATE jobs SET backup=?,digest=? WHERE id=? AND step=1',(filename,h.hexdigest(),jid))
            except Exception:
                tmp.unlink(missing_ok=True); return self.reply('No se pudo guardar el respaldo',500)
            return self.reply('OK',kind='text/plain')
        if not 0<n<=16384: return self.reply('Solicitud inválida',400)
        form={k:v[0] for k,v in parse_qs(self.rfile.read(n).decode(),keep_blank_values=True).items()}
        if not hmac.compare_digest(form.get('token',''),TOKEN): return self.reply('Token inválido',403)
        try:
            with db() as c:
                if path.path=='/profiles':
                    for kind in ('retail','mod'):
                        ip=private_ip(form[kind+'_ip']); title=form[kind+'_title'].strip(); account=form[kind+'_account'].strip()
                        if not title or not account or len(title)>40 or len(account)>100: raise ValueError('Perfil inválido')
                        c.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?,?)',(kind,ip,title,account))
                elif path.path=='/new':
                    d=form['direction']; assert d in ('to_mod','to_retail'); c.execute('INSERT INTO jobs(direction) VALUES(?)',(d,))
                elif path.path=='/advance':
                    jid=int(form['id']); step=int(form['step']); j=c.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
                    if not j or step!=j['step'] or not 0<=step<5 or (step==1 and not j['backup']): raise ValueError('Paso o respaldo no válido')
                    c.execute('UPDATE jobs SET step=step+1 WHERE id=? AND step=?',(jid,step))
                else: return self.reply('No encontrado',404)
        except (ValueError,KeyError,AssertionError) as x: return self.reply(page(f'<p>Error: {e(x)}</p><a href="/">Volver</a>'),400)
        self.redirect()

if __name__=='__main__':
    if len(PASSWORD)<12: raise SystemExit('Define SYNC_PASSWORD con al menos 12 caracteres.')
    init(); ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()

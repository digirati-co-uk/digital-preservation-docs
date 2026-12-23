"""Kill a local Fedora during the final storage steps of a commit that creates an N-file group. Then check, from S3
alone, whether OCFL has a complete v1 (every file in the inventory's manifest, against its digest), restart Fedora,
and ask for the group. Prints one JSON line. Usage: crash.py <port> <label> <container> <files>
The S3 prefix is the container's name without "fx-", as up.sh sets it. The helper code is the same as drive.py's."""
import sys, time, json, hashlib, http.client, base64, re, subprocess, threading
port, label, container, ns = int(sys.argv[1]), sys.argv[2], sys.argv[3], [int(x) for x in sys.argv[4].split(',')]
AUTH = 'Basic ' + base64.b64encode(b'fedoraAdmin:fedoraAdmin').decode()
import os, socket
class C(http.client.HTTPConnection):
    def connect(self):
        super().connect(); self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
c = C('127.0.0.1', port, timeout=3600)
B = f'http://localhost:{port}/fcrepo/rest'
CD = 'return=representation; include="http://www.w3.org/ns/oa#PreferContainedDescriptions"'
def r(m, path, body=None, ok=(200,201,204), **h):
    hd = {'Authorization': AUTH}; hd.update({k.replace('_','-'): v for k, v in h.items()})
    c.request(m, '/fcrepo/rest' + path, body, hd); x = c.getresponse(); d = x.read()
    if x.status not in ok: raise SystemExit(f'{m} {path} -> {x.status} {d[:400]}')
    return x, d
def dumps(stop, out):
    while not stop.wait(1.0):
        t = subprocess.run(['docker','exec',container,'sh','-c','jstack 1'], capture_output=True, text=True).stdout
        for th in t.split('\n\n'):
            if 'http-nio' in th and 'TransactionImpl.commit' in th: out.append(th)
def tag(st):
    a = 'events' if 'emitEvents' in st else 'cacheHeaders' if 'moveStagedHeadersToCache' in st else 'other'
    w = 'buildFileMap' if re.search(r'mapFileDetails|getObjectStreams|DefaultOcflRepository\.(getObject|lambda\$getObject)|createVersionDetails', st) else 's3' if 'awssdk' in st else 'other'
    return a + '/' + w
def logs(txid):
    t = subprocess.run(['docker','logs','--since','60m',container], capture_output=True, text=True, encoding='utf-8', errors='replace'); t = t.stdout + t.stderr
    o = {}
    for k in ('Committing transaction','Emitting events for transaction','Committed transaction'):
        m = re.search(r'(\d\d):(\d\d):(\d\d)\.(\d{3}).*' + k + ' ' + txid, t)
        if m: h, mi, s, ms = map(int, m.groups()); o[k] = h*3600+mi*60+s+ms/1000
    return o
def commit(tx, prof=False):
    txid = tx.rsplit('/',1)[1]; stop, out = threading.Event(), []
    if prof: th = threading.Thread(target=dumps, args=(stop, out)); th.start()
    t = time.time(); r('PUT', '/fcr:tx/' + txid); el = time.time() - t
    if prof: stop.set(); th.join()
    L = logs(txid); cnt = {}
    for s in out: cnt[tag(s)] = cnt.get(tag(s), 0) + 1
    a, b, e = (L.get(k) for k in ('Committing transaction','Emitting events for transaction','Committed transaction'))
    return dict(total=round(el,2), store=round(b-a,2) if a and b else None, events=round(e-b,2) if b and e else None, stacks=cnt)
TTL = 'INSERT {<> <http://purl.org/dc/elements/1.1/title> "%s"} WHERE {}'
def put(ag, i, tx, text):
    d = text.encode(); p = f'{ag}/objects/file-{i:05d}.txt'
    r('PUT', p, d, Atomic_ID=tx, Content_Type='text/plain', Digest='sha-256=' + hashlib.sha256(d).hexdigest())
    return p

n=ns[0]; ag=f'/{label}-{n}-{int(time.time())}'
tx=r('POST','/fcr:tx')[0].getheader('Location')
r('PUT',ag,b'',Atomic_ID=tx,Content_Type='text/turtle',Link='<http://fedora.info/definitions/v4/repository#ArchivalGroup>;rel="type"')
r('PUT',ag+'/objects',b'',Atomic_ID=tx,Content_Type='text/turtle')
for i in range(n): put(ag,i,tx,f'{label} {i}')
txid=tx.rsplit('/',1)[1]; res={}
def go():
    try: r('PUT','/fcr:tx/'+txid); res['commit']='returned success'
    except BaseException as e: res['commit']=type(e).__name__+': '+str(e)[:80]
th=threading.Thread(target=go); th.start()
while th.is_alive():
    t=subprocess.run(['docker','exec',container,'jstack','1'],capture_output=True,text=True).stdout
    if 'moveStagedHeadersToCache' in t:
        subprocess.run(['docker','kill',container],capture_output=True); res['killed_in']='moveStagedHeadersToCache'; break
th.join()
def ocfl_in_s3():
    """Copy the prefix out of MinIO and check the group's object: head version, and each manifest file's digest."""
    env=dict(os.environ, MSYS_NO_PATHCONV='1'); vol='fx-ocfl-check'; prefix=container[3:]
    def run(*a): return subprocess.run(['docker',*a],capture_output=True,text=True,env=env,check=True).stdout
    run('volume','create',vol)
    try:
        run('run','--rm','--network','fx','-v',vol+':/o','--entrypoint','sh','minio/mc:latest','-c',
            f'mc alias set m http://fx-minio:9000 minioadmin minioadmin >/dev/null && mc mirror -q m/ocfl/{prefix} /o >/dev/null')
        # The object's root is the shallowest inventory.json that has the group's id.
        found=run('run','--rm','-v',vol+':/o','postgres:14','sh','-c',f"""grep -rlE '"id" *: *"info:fedora{ag}"' /o --include=inventory.json""").split()
        if not found: return dict(s3_head=None)
        root=min(found,key=len).rsplit('/',1)[0]
        inv=json.loads(run('run','--rm','-v',vol+':/o','postgres:14','cat',root+'/inventory.json'))
        sums=run('run','--rm','-v',vol+':/o','postgres:14','sh','-c',f"cd '{root}' && find . -type f -path './v*/content/*' -exec {inv['digestAlgorithm']}sum {{}} +")
        have={f.removeprefix('./'):d for d,f in (l.split(None,1) for l in sums.splitlines())}
        want={f:d for d,fs in inv['manifest'].items() for f in fs}
        return dict(s3_head=inv['head'],digest=inv['digestAlgorithm'],manifest_files=len(want),
                    verified=sum(have.get(f)==d.lower() for f,d in want.items()))
    finally: run('volume','rm',vol)
res.update(ocfl_in_s3())
subprocess.run(['docker','start',container],capture_output=True)
for _ in range(90):
    time.sleep(2)
    try:
        c.close(); c.request('GET','/fcrepo/rest/',headers={'Authorization':AUTH}); x=c.getresponse(); x.read()
        if x.status==200: break
    except Exception: pass
c.close(); x,_d=r('GET',ag,ok=(200,404,410)); res['get_after_restart']=x.status
print(json.dumps(dict(ag=ag,files=n,**res)),flush=True)

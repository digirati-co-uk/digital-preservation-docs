"""Mimic our importer against a local Fedora: one tx, an AG, objects/, N small files (PUT, GET, PATCH title, GET), commit.
Then an update import touching 50 existing files, and the wide read-back. Prints one JSON line per N."""
import sys, time, json, hashlib, http.client, base64, re, subprocess, threading
port, label, container, ns = int(sys.argv[1]), sys.argv[2], sys.argv[3], [int(x) for x in sys.argv[4].split(',')]
AUTH = 'Basic ' + base64.b64encode(b'fedoraAdmin:fedoraAdmin').decode()
import socket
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
for n in ns:
    ag = f'/{label}-{n}-{int(time.time())}'
    tx = r('POST','/fcr:tx')[0].getheader('Location')
    r('PUT', ag, b'', Atomic_ID=tx, Content_Type='text/turtle', Link='<http://fedora.info/definitions/v4/repository#ArchivalGroup>;rel="type"')
    r('PUT', ag + '/objects', b'', Atomic_ID=tx, Content_Type='text/turtle')
    t = time.time()
    for i in range(n):
        p = put(ag, i, tx, f'{label} {n} {i}\n' * 20) + '/fcr:metadata'
        r('GET', p, Atomic_ID=tx, Accept='application/ld+json')
        r('PATCH', p, (TTL % f'File {i}').encode(), Atomic_ID=tx, Content_Type='application/sparql-update')
        r('GET', p, Atomic_ID=tx, Accept='application/ld+json')
    w = time.time() - t; res = dict(variant=label, files=n, write_ms_per_file=round(w/n*1000,1), commit=commit(tx, True))
    t = time.time(); x, d = r('GET', ag + '/objects', Prefer=CD, Accept='application/ld+json'); res['readback_s'] = round(time.time()-t,2); res['readback_MB'] = round(len(d)/1e6,1)
    k = 50; tx = r('POST','/fcr:tx')[0].getheader('Location'); t = time.time()
    for i in range(k): put(ag, i, tx, f'changed {i} {time.time()}'); r('GET', f'{ag}/objects/file-{i:05d}.txt/fcr:metadata', Atomic_ID=tx, Accept='application/ld+json')
    res['update_ms_per_file'] = round((time.time()-t)/k*1000,1); res['update50_commit'] = commit(tx)
    print(json.dumps(res), flush=True)

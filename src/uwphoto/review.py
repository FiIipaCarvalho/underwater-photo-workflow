"""Review page: look at every edit beside its original and AI reference, mark what to change,
and choose between candidate edits. Runs on this computer only (127.0.0.1).

Every click saves to the project's picks file, one entry per photo:
  {"<id>": {"actions": ["ai", ...], "note": "...", "candidate": "<file>" | "rejected", "candidate_note": "..."}}
Photos without marks have no entry. Originals, references, edits and candidates are only read;
display copies are cached in <review>/_review_cache/.
"""
import http.server
import json
import os
import re
import urllib.parse

from PIL import Image, ImageOps

from .project import Project

SIZES = {"t": 480, "f": 2000}
QC_SHOWN = ["variant", "dE_now", "dE_new", "contrast_now", "contrast_new", "flags", "mask_verdict"]


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def load_picks(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def clean_picks(data, ids, actions, cands):
    """Keep only well-formed entries for known photos; drop empty ones."""
    keys = {a[0] for a in actions}
    out = {}
    for pid, q in (data or {}).items():
        if pid not in ids or not isinstance(q, dict):
            continue
        e = {"actions": [a for a in q.get("actions", []) if a in keys],
             "note": str(q.get("note", "")).strip()}
        c = q.get("candidate")
        if c == "rejected" or c in cands.get(pid, []):
            e["candidate"] = c
        if q.get("candidate_note"):
            e["candidate_note"] = str(q["candidate_note"]).strip()
        if e["actions"] or e["note"] or "candidate" in e or "candidate_note" in e:
            out[pid] = e
    return out


class Review:
    def __init__(self, project_path, picks_path=None):
        self.p = Project(project_path)
        if picks_path:
            self.p.picks_path = picks_path
        self.cache = self.p.review_dir / "_review_cache"

    def data(self):
        ids = self.p.review_ids()
        cands = self.p.candidates()
        qc = self.p.candidate_qc()
        return {"title": self.p.title, "ids": ids, "picks": load_picks(self.p.picks_path),
                "actions": self.p.actions, "flags": self.p.flags(), "cands": cands,
                "cqc": {f: {k: r[k] for k in QC_SHOWN if r.get(k)} for f, r in qc.items()},
                "has": {pid: [k for k, f in (("o", self.p.original), ("r", self.p.reference), ("e", self.p.edit))
                              if f(pid)] for pid in ids}}

    def source(self, kind, pid, name=None):
        if kind == "o":
            return self.p.original(pid)
        if kind == "r":
            return self.p.reference(pid)
        if kind == "e":
            return self.p.edit(pid)
        if kind == "c" and name in self.p.candidates().get(pid, []):
            return self.p.candidate_path(name)
        return None

    def image(self, kind, size, pid, name=None):
        """Cached display JPEG, or None. Never writes next to the source."""
        if size not in SIZES or pid not in set(self.p.review_ids()):
            return None
        src = self.source(kind, pid, name)
        if not src or not src.exists():
            return None
        key = re.sub(r"[^A-Za-z0-9._-]", "_", f"{kind}-{name or pid}-{size}.jpg")
        out = self.cache / key
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            self.cache.mkdir(parents=True, exist_ok=True)
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((SIZES[size], SIZES[size]), Image.Resampling.LANCZOS)
                im.save(out, quality=85 if size == "t" else 90)
        return out

    def save(self, data):
        ids = set(self.p.review_ids())
        picks = clean_picks(data, ids, self.p.actions, self.p.candidates())
        # keep entries for photos that are not on the page (e.g. edits removed since), untouched
        old = load_picks(self.p.picks_path)
        picks.update({k: v for k, v in old.items() if k not in ids})
        save_json(self.p.picks_path, picks)


def handler(review):
    class H(http.server.BaseHTTPRequestHandler):
        def send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urllib.parse.unquote(self.path)
            if path == "/":
                return self.send(200, PAGE.encode(), "text/html; charset=utf-8")
            if path == "/data":
                return self.send(200, json.dumps(review.data()).encode(), "application/json")
            m = re.fullmatch(r"/img/([orec])/([tf])/([^/]+)(?:/([^/]+))?", path)
            if m:
                f = review.image(m[1], m[2], m[3], m[4])
                return self.send(200, f.read_bytes(), "image/jpeg") if f else self.send(404, b"not found", "text/plain")
            self.send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/picks":
                return self.send(404, b"", "text/plain")
            try:
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            except ValueError:
                return self.send(400, b"bad json", "text/plain")
            review.save(data)
            self.send(200, b"ok", "text/plain")

        def log_message(self, *a):
            pass
    return H


def serve(project_path, port=8766, picks_path=None):
    review = Review(project_path, picks_path)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler(review))
    print(f"{review.p.title}: {len(review.p.review_ids())} photos on http://127.0.0.1:{port}  "
          f"(saves to {review.p.picks_path})", flush=True)
    srv.serve_forever()


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Review</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:#111;--card:#1c1c1c;--ink:#eee;--mut:#999;--on:#2f7dd1;--rm:#c0392b}
body{margin:0;background:var(--bg);color:var(--ink);font:14px system-ui,sans-serif}
header{position:sticky;top:0;z-index:5;background:#111e;backdrop-filter:blur(6px);padding:10px 16px;display:flex;gap:12px;flex-wrap:wrap;align-items:center;border-bottom:1px solid #333}
header b{font-size:16px} .cnt{color:var(--mut)} #saved{color:#6c6;margin-left:auto} label{cursor:pointer;color:var(--mut)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px;padding:16px}
.c{background:var(--card);border-radius:8px;overflow:hidden;border:2px solid transparent}
.c.has{border-color:var(--on)} .c.del{border-color:var(--rm);opacity:.55}
.im{position:relative;aspect-ratio:4/3;display:flex;align-items:center;justify-content:center;background:#000;cursor:zoom-in;overflow:hidden}
.im img{max-width:100%;max-height:100%;transition:transform .2s}
.cb{position:absolute;top:6px;right:6px;background:#8e44ad;color:#fff;font-weight:700;font-size:11px;padding:2px 7px;border-radius:10px}
.id{padding:6px 8px 0;font-weight:600;font-size:13px} .flag{padding:0 8px;color:#e6a23c;font-size:11px}
.bt{display:flex;flex-wrap:wrap;gap:4px;padding:6px 8px}
.bt button,#cp button{background:#2a2a2a;color:var(--ink);border:1px solid #444;border-radius:12px;padding:3px 8px;font-size:12px;cursor:pointer}
.bt button.on,#cp button.on{background:var(--on);border-color:var(--on)} .bt button.on.remove{background:var(--rm);border-color:var(--rm)}
.c input{width:calc(100% - 16px);margin:0 8px 8px;box-sizing:border-box;background:#222;color:var(--ink);border:1px solid #444;border-radius:4px;padding:4px 6px;font-size:12px}
#zoom{position:fixed;inset:0;background:#000;display:none;z-index:9;flex-direction:column;cursor:zoom-out}
#zoom .row{flex:1;min-height:0;display:grid;gap:6px;padding:6px}
#zoom figure{margin:0;display:flex;flex-direction:column;min-width:0;min-height:0;overflow:hidden;border:3px solid transparent;border-radius:6px}
#zoom figure.pick{cursor:pointer} #zoom figure.pick:hover{border-color:#666} #zoom figure.chosen{border-color:var(--on)}
#zoom img{flex:1 1 0;min-height:0;width:100%;object-fit:contain} #zoom figcaption{text-align:center;color:var(--mut);padding:4px;font-size:12px}
#zoom figure.chosen figcaption{color:#fff;font-weight:600}
#zn{height:64px;box-sizing:border-box;padding:4px 6px 6px;display:flex;gap:8px;align-items:center;cursor:default}
#zn textarea{flex:1;height:100%;box-sizing:border-box;background:#222;color:var(--ink);border:1px solid #444;border-radius:4px;padding:6px;font:13px system-ui;resize:none}
</style></head><body>
<header><b id="title">Review</b><span class="cnt" id="cnt"></span>
<label><input type="checkbox" id="only"> only marked</label><label><input type="checkbox" id="onlycand"> only with candidates</label><span id="saved"></span></header>
<div class="grid" id="g"></div>
<div id="zoom"><div class="row" id="top"></div><div class="row" id="bot"></div>
<div id="zn"><b id="znid"></b><textarea id="znt" placeholder="Note for this photo (saved when you click away)"></textarea><span id="zns" style="color:var(--mut);font-size:11px"></span></div></div>
<script>
let D={}, picks={}; const $=id=>document.getElementById(id);
const empty=q=>!q.actions.length&&!q.note&&!q.candidate&&!q.candidate_note;
const entry=id=>picks[id]||(picks[id]={actions:[],note:''});
const tidy=id=>{if(picks[id]&&empty(picks[id]))delete picks[id]};
const rot=id=>{const a=(picks[id]||{}).actions||[];return a.includes('cw')?90:a.includes('ccw')?-90:0};
const img=(k,s,id,f)=>`/img/${k}/${s}/${encodeURIComponent(id)}`+(f?'/'+encodeURIComponent(f):'');
function save(){fetch('/picks',{method:'POST',body:JSON.stringify(picks)}).then(r=>{$('saved').textContent=r.ok?'saved '+new Date().toLocaleTimeString():'SAVE FAILED'});count()}
function count(){const n={};for(const k in picks)for(const a of picks[k].actions)n[a]=(n[a]||0)+1;
 const c=Object.keys(D.cands).length, d=Object.values(picks).filter(q=>q.candidate).length;
 $('cnt').textContent=D.ids.length+' photos · '+D.actions.map(([k,l])=>l+': '+(n[k]||0)).join(' · ')+(c?` · candidates decided: ${d} of ${c}`:'')}
function thumb(id){const h=D.has[id]||[];return h.includes('e')?img('e','t',id):D.cands[id]?img('c','t',id,D.cands[id][0]):img('o','t',id)}
function card(id){const c=document.createElement('div');c.className='c';c.dataset.id=id;
 c.innerHTML=`<div class="im"><img loading="lazy" src="${thumb(id)}"></div><div class="id"></div>${D.flags[id]?'<div class="flag"></div>':''}<div class="bt"></div><input placeholder="note (optional)">`;
 c.querySelector('.id').textContent=id; if(D.flags[id])c.querySelector('.flag').textContent=D.flags[id];
 const im=c.querySelector('img'),bt=c.querySelector('.bt'),inp=c.querySelector('input');
 function paint(){const q=picks[id];c.classList.toggle('has',!!q);c.classList.toggle('del',!!q&&q.actions.includes('remove'));
  im.style.transform=`rotate(${rot(id)}deg)`;bt.querySelectorAll('button').forEach(b=>b.classList.toggle('on',!!q&&q.actions.includes(b.dataset.k)))}
 for(const [k,l] of D.actions){const b=document.createElement('button');b.textContent=l;b.dataset.k=k;b.className=k;bt.appendChild(b);
  b.onclick=()=>{const q=entry(id),i=q.actions.indexOf(k);if(i>=0)q.actions.splice(i,1);else{q.actions.push(k);
   if(k=='cw')q.actions=q.actions.filter(x=>x!='ccw');if(k=='ccw')q.actions=q.actions.filter(x=>x!='cw')}tidy(id);paint();save()}}
 inp.value=(picks[id]||{}).note||'';inp.onchange=()=>{entry(id).note=inp.value.trim();tidy(id);paint();save()};
 if(D.cands[id]){const b=document.createElement('span');b.className='cb';const d=(picks[id]||{}).candidate;
  b.textContent=d?(d=='rejected'?'kept current':'candidate ✓'):'candidate';c.querySelector('.im').appendChild(b)}
 c.querySelector('.im').onclick=()=>openZoom(id);paint();return c}
function fig(lab,src,id,val){const f=document.createElement('figure');f.innerHTML=`<img src="${src}" style="transform:rotate(${rot(id)}deg)"><figcaption></figcaption>`;
 f.querySelector('figcaption').textContent=lab;
 if(val!=null){f.classList.add('pick');f.dataset.val=val;f.dataset.lab=lab;f.onclick=e=>{e.stopPropagation();const q=entry(id);
  q.candidate=q.candidate==val?undefined:val;if(q.candidate===undefined)delete q.candidate;tidy(id);save();render();marks(id)}}
 return f}
function qcText(f){const m=D.cqc[f]||{};return Object.entries(m).filter(([k])=>k!='variant').map(([k,v])=>k+' '+v).join(' · ')}
function candName(f){const m=D.cqc[f]||{};return m.variant?'Candidate: '+m.variant:'Candidate: '+f}
function marks(id){const q=picks[id]||{};for(const f of $('bot').querySelectorAll('figure.pick')){const on=q.candidate==f.dataset.val;
 f.classList.toggle('chosen',on);f.querySelector('figcaption').textContent=(on?'✓ CHOSEN · ':'')+f.dataset.lab}
 $('znid').textContent=id+(D.cands[id]?(q.candidate?'':' · click the version you want (bottom row)'):'')}
function openZoom(id){const h=D.has[id]||[],cs=D.cands[id]||[],top=$('top'),bot=$('bot');top.innerHTML='';bot.innerHTML='';
 top.appendChild(fig('Original',img('o','f',id),id));
 top.appendChild(fig(h.includes('r')?'AI reference (colour and tone target only)':'no AI reference',img('r','f',id),id));
 if(!cs.length)top.appendChild(fig('Current edit',img('e','f',id),id));
 else{bot.appendChild(fig('Keep current edit',img('e','f',id),id,'rejected'));
  for(const f of cs)bot.appendChild(fig(candName(f)+(qcText(f)?' · '+qcText(f):''),img('c','f',id,f),id,f))}
 const n=Math.max(top.children.length,bot.children.length);top.style.gridTemplateColumns=bot.style.gridTemplateColumns=`repeat(${n},minmax(0,1fr))`;
 bot.style.display=cs.length?'grid':'none';
 $('znt').value=(picks[id]||{}).note||'';$('zns').textContent='';
 $('znt').onchange=()=>{entry(id).note=$('znt').value.trim();tidy(id);save();$('zns').textContent='note saved';render()};
 marks(id);$('zoom').style.display='flex'}
function render(){const g=$('g');g.innerHTML='';for(const id of D.ids)if((!$('only').checked||picks[id])&&(!$('onlycand').checked||D.cands[id]))g.appendChild(card(id));count()}
$('only').onchange=render;$('onlycand').onchange=render;$('zoom').onclick=()=>$('zoom').style.display='none';
$('zn').onclick=e=>e.stopPropagation();$('znt').onkeydown=e=>e.stopPropagation();
document.onkeydown=e=>{if(e.key=='Escape')$('zoom').style.display='none'};
fetch('/data').then(r=>r.json()).then(d=>{D=d;picks=d.picks;$('title').textContent=d.title;document.title='Review: '+d.title;render();
 const h=decodeURIComponent(location.hash.slice(1));if(h&&D.ids.includes(h))openZoom(h)});
</script></body></html>"""

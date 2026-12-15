"""Output-only asciicast capture and a self-contained, offline HTML player.

Only pass reviewed, non-secret text to ``write`` and ``command``. This module
never records terminal input or credentials and does not redact arbitrary output.
The .cast file preserves actual capture timing; the player can skip idle time.
"""
from __future__ import annotations

import codecs
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import tempfile
import time


def _publish(path: Path, text: str) -> None:
    fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(temporary, 0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _script_json(value) -> str:
    # JSON is script data, not HTML. Escaping '<' prevents closing script tags.
    return json.dumps(value, ensure_ascii=True).replace("<", "\\u003c").replace(
        ">", "\\u003e").replace("&", "\\u0026")


class Recorder:
    """Record reviewed output at monotonic timestamps and publish local playback.

    ``command`` displays a command as narration; it does not execute it. ``run``
    executes an argv with stdin closed, streaming stdout/stderr as they arrive.
    Its explicit display string avoids automatically exposing secret argv values.
    """

    def __init__(self, output_dir, slug, title, *, width=120, height=32,
                 clock=time.monotonic, stream=None):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", slug):
            raise ValueError("Use a simple filename slug")
        if not 20 <= width <= 400 or not 5 <= height <= 120:
            raise ValueError("Unsupported terminal dimensions")
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.slug, self.title = slug, title
        self.clock, self.stream = clock, stream
        self.started = clock()
        self.header = {"version": 2, "width": width, "height": height,
                       "timestamp": int(datetime.now(timezone.utc).timestamp()),
                       "title": title, "env": {"TERM": "xterm-256color"}}
        self.events = []
        self.finished = False
        self._last_was_cr = False

    def write(self, text):
        if self.finished:
            raise RuntimeError("Recording is already finished")
        if not isinstance(text, str):
            raise TypeError("Recorded output must be text")
        if text:
            # Pipes do not apply the terminal's usual LF -> CRLF conversion.
            # Preserve existing CRLF, including one split across two chunks.
            last_was_cr = text.endswith("\r")
            prefix = ""
            if self._last_was_cr and text.startswith("\n"):
                prefix, text = "\n", text[1:]
            text = prefix + re.sub(r"(?<!\r)\n", "\r\n", text)
            self._last_was_cr = last_was_cr
            elapsed = round(max(0, self.clock() - self.started), 6)
            if self.events:
                elapsed = max(elapsed, self.events[-1][0])
            self.events.append([elapsed, "o", text])
            if self.stream is not None:
                self.stream.write(text)
                self.stream.flush()

    def command(self, display):
        """Narrate a reviewed command, without executing or recording its input."""
        self.write("\r\n\x1b[1;36m$ " + display + "\x1b[0m\r\n")

    def run(self, argv, *, display, timeout=120, env=None, cwd=None, check=True):
        """Execute and capture real output; argv must not contain credentials."""
        self.command(display)
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   env=env, cwd=cwd)
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        chunks = []
        deadline = time.monotonic() + timeout
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while selector.get_map():
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(argv, timeout)
                    for key, _ in selector.select(min(.2, max(0, deadline-time.monotonic()))):
                        data = os.read(key.fileobj.fileno(), 65536)
                        if not data:
                            selector.unregister(key.fileobj)
                            break
                        text = decoder.decode(data)
                        chunks.append(text)
                        self.write(text)
            tail = decoder.decode(b"", final=True)
            if tail:
                chunks.append(tail)
                self.write(tail)
            process.wait(timeout=max(.01, deadline-time.monotonic()))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
        result = subprocess.CompletedProcess(argv, process.returncode, "".join(chunks))
        if check and result.returncode:
            raise subprocess.CalledProcessError(result.returncode, argv, output=result.stdout)
        return result

    def finish(self, success, metadata=None):
        """Publish .cast, .html and evidence JSON; metadata must be non-secret."""
        if self.finished:
            raise RuntimeError("Recording is already finished")
        self.finished = True
        evidence = {"title": self.title, "success": bool(success),
                    "duration_seconds": self.events[-1][0] if self.events else 0,
                    "event_count": len(self.events), "output_only": True,
                    "capture": "live output with monotonic timestamps",
                    "metadata": metadata or {}}
        cast = "\n".join(json.dumps(item, ensure_ascii=False)
                         for item in [self.header, *self.events]) + "\n"
        _publish(self.output_dir / (self.slug + ".cast"), cast)
        _publish(self.output_dir / (self.slug + ".json"),
                 json.dumps(evidence, indent=2) + "\n")
        _publish(self.output_dir / (self.slug + ".html"),
                 _player(self.header, self.events, evidence, self.slug))
        return evidence


def write_index(output_dir, entries, title="Latch terminal demos"):
    """Write an offline landing page for {slug, title, success} entries."""
    cards = []
    for entry in entries:
        slug = entry["slug"]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", slug):
            raise ValueError("Invalid recording slug")
        status = "Completed" if entry.get("success") else "Incomplete / failed"
        cards.append('<li><a href="' + slug + '.html">' + html.escape(entry["title"]) +
                     '</a><p>' + status + ' · <a href="' + slug +
                     '.cast" download>Download .cast</a></p></li>')
    page = ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>' + html.escape(title) + '</title><style>' + _CSS +
            '</style><main><h1>' + html.escape(title) + '</h1>'
            '<p>Local terminal captures. Each playback page includes its run status and '
            'evidence. No internet connection is needed.</p><ul class="cards">' +
            ''.join(cards) + '</ul></main></html>')
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    _publish(output_dir / "index.html", page)


_CSS = """
:root{color-scheme:dark;font:16px/1.5 system-ui,sans-serif;background:#101722;color:#e3ebf5}
*{box-sizing:border-box}body{margin:0}main{max-width:1440px;margin:auto;padding:24px}
h1{font-size:clamp(22px,3vw,32px);margin:0 0 8px}p{color:#bac9db;margin:8px 0 18px}
a{color:#8bc5ff}button,select,input{font:inherit}button,select{background:#22334a;color:#f2f6ff;
border:1px solid #637895;border-radius:6px;padding:7px 13px}button{cursor:pointer}
button:hover{background:#304a68}button:focus-visible,select:focus-visible,input:focus-visible{
outline:3px solid #8bc5ff;outline-offset:2px}.controls{display:flex;gap:12px;align-items:center;
flex-wrap:wrap;margin:18px 0}.controls label{display:flex;gap:6px;align-items:center}
#seek{flex:1;min-width:150px;accent-color:#8bc5ff}#time{font-variant-numeric:tabular-nums;min-width:95px}
.terminal-wrap{overflow:auto;border:1px solid #637895;border-radius:8px;background:#080e16}
#terminal{font:clamp(12px,1.15vw,17px)/1.35 ui-monospace,SFMono-Regular,Consolas,monospace;
padding:18px;margin:0;min-height:420px;white-space:pre;tab-size:8;color:#dce5f0}
.badge{display:inline-block;padding:3px 10px;border:1px solid #6eaf8d;border-radius:20px;
color:#b5edca;font-size:14px}.badge.failed{border-color:#dfaa62;color:#ffd19a}
details{margin-top:18px}#evidence{overflow:auto;padding:16px;background:#172234;border-radius:6px}
.cards{padding:0;list-style:none;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:20px}
.cards li{background:#172234;border:1px solid #637895;border-radius:8px;padding:20px}
.cards li>a{font-size:21px}.cards p{margin:8px 0 0}
@media(max-width:600px){main{padding:14px}.controls{gap:8px}#terminal{padding:12px}#seek{order:5;flex-basis:100%}}
"""


def _player(header, events, evidence, slug):
    title = html.escape(header["title"])
    status = "Completed" if evidence["success"] else "Incomplete / failed"
    return ('''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>''' + title +
            '''</title><style>''' + _CSS + '''</style></head><body><main>
<h1>''' + title + '''</h1><span class="badge''' +
            ("" if evidence["success"] else " failed") + '''">''' + status + '''</span>
<p>Live output capture. Commands prefixed with $ are narration; no keystrokes or stdin were recorded.
This playback is separate from Warpgate's target session recordings.</p>
<div class="controls"><button id="play" type="button">Play</button>
<button id="restart" type="button">Restart</button>
<label>Speed <select id="speed"><option value="0.5">0.5×</option><option value="1" selected>1×</option>
<option value="2">2×</option><option value="4">4×</option></select></label>
<label><input id="idle" type="checkbox" checked>Skip long waits</label>
<input id="seek" type="range" min="0" step="0.01" value="0" aria-label="Playback position">
<output id="time">0:00 / 0:00</output></div>
<div class="terminal-wrap"><pre id="terminal" tabindex="0" aria-label="Recorded terminal output"></pre></div>
<p><a href="''' + slug + '''.cast" download>Download asciicast</a> ·
<a href="''' + slug + '''.json">Run evidence</a></p>
<details><summary>Run evidence and status</summary><pre id="evidence"></pre></details>
</main><script id="recording" type="application/json">''' +
            _script_json({"header": header, "events": events, "evidence": evidence}) +
            '''</script><script>''' + _PLAYER_JS + '''</script></body></html>''')


_PLAYER_JS = r"""
"use strict";
const data=JSON.parse(document.getElementById('recording').textContent), events=data.events;
const terminal=document.getElementById('terminal'), play=document.getElementById('play');
const seek=document.getElementById('seek'), speed=document.getElementById('speed');
const idle=document.getElementById('idle'), duration=events.length?events[events.length-1][0]:0;
document.getElementById('evidence').textContent=JSON.stringify(data.evidence,null,2);
seek.max=duration;let position=0,index=0,playing=false,last=0,lines=[],row=0,col=0;
let style={},saved=[0,0],pending='';
const basic=['#171e29','#f08d8d','#96dba3','#f1d185','#8bbcff','#c5a2ed','#84d7df','#dce5f0'];
const bright=['#8494a7','#ffaaaa','#b0efba','#ffe7a2','#b3d3ff','#dfc1ff','#b2f0f2','#ffffff'];
function color(n){if(n<8)return basic[n];if(n<16)return bright[n-8];
 if(n>=232){let c=8+(n-232)*10;return `rgb(${c},${c},${c})`;}
 let a=n-16,conv=v=>v?55+v*40:0;return `rgb(${conv(Math.floor(a/36))},${conv(Math.floor(a/6)%6)},${conv(a%6)})`;}
function line(){while(lines.length<=row)lines.push([]);return lines[row];}
function put(c){let l=line();while(l.length<col)l.push({c:' ',s:{}});l[col++]={c,s:{...style}};
 if(col>=data.header.width){col=0;row++;}}
function sgr(p){if(!p.length)p=[0];for(let i=0;i<p.length;i++){let n=p[i];
 if(n===0)style={};else if(n===1)style.bold=true;else if(n===22)delete style.bold;
 else if(n===3)style.italic=true;else if(n===23)delete style.italic;
 else if(n===4)style.underline=true;else if(n===24)delete style.underline;
 else if(n>=30&&n<=37)style.fg=basic[n-30];else if(n>=90&&n<=97)style.fg=bright[n-90];
 else if(n>=40&&n<=47)style.bg=basic[n-40];else if(n>=100&&n<=107)style.bg=bright[n-100];
 else if(n===39)delete style.fg;else if(n===49)delete style.bg;
 else if((n===38||n===48)&&p[i+1]===5){style[n===38?'fg':'bg']=color(p[i+2]);i+=2;}
 else if((n===38||n===48)&&p[i+1]===2){style[n===38?'fg':'bg']=`rgb(${p[i+2]},${p[i+3]},${p[i+4]})`;i+=4;}}}
function csi(raw,op){let p=raw.replace(/^[?>]/,'').split(';').map(v=>Number(v)||0),n=p[0]||1;
 if(op==='m')sgr(p);else if(op==='H'||op==='f'){row=Math.max(0,(p[0]||1)-1);col=Math.max(0,(p[1]||1)-1);}
 else if(op==='A')row=Math.max(0,row-n);else if(op==='B')row+=n;
 else if(op==='C')col=Math.min(data.header.width-1,col+n);else if(op==='D')col=Math.max(0,col-n);
 else if(op==='E'){row+=n;col=0;}else if(op==='F'){row=Math.max(0,row-n);col=0;}
 else if(op==='G')col=n-1;else if(op==='d')row=n-1;
 else if(op==='J'){if(p[0]===2||p[0]===3){lines=[];}else if(p[0]===0){line().splice(col);lines.splice(row+1);}}
 else if(op==='K'){if(p[0]===2)lines[row]=[];else if(p[0]===1){let l=line();for(let i=0;i<=col;i++)l[i]={c:' ',s:{}};}else line().splice(col);}
 else if(op==='s')saved=[row,col];else if(op==='u')[row,col]=saved;
 row=Math.min(row,10000);col=Math.min(Math.max(0,col),data.header.width-1);}
function feed(text){text=pending+text;pending='';for(let i=0;i<text.length;){let c=text[i];
 if(c==='\x1b'){let rest=text.slice(i),m;
  if((m=/^\x1b\[([0-?]*[ -/]*)([@-~])/.exec(rest))){csi(m[1],m[2]);i+=m[0].length;continue;}
  if(rest.startsWith('\x1b]')){let end=rest.search(/\x07|\x1b\\/);if(end<0){pending=rest;break;}
   i+=end+(rest[end]==='\x07'?1:2);continue;}
  if(rest.length===1||(rest.startsWith('\x1b[')&&!/[A-Za-z~]$/.test(rest))){pending=rest;break;}
  i+=2;continue;}
 if(c==='\r')col=0;else if(c==='\n'){row++;col=0;}
 else if(c==='\b')col=Math.max(0,col-1);else if(c==='\t'){let n=8-col%8;while(n--)put(' ');}
 else if(c>=' '&&c!=='\x7f'){let cp=text.codePointAt(i);c=String.fromCodePoint(cp);put(c);if(cp>65535)i++;}i++;}}
function render(){const fragment=document.createDocumentFragment();lines.forEach((l,j)=>{
 let previous='',span=null;l.forEach(cell=>{cell=cell||{c:' ',s:{}};let key=JSON.stringify(cell.s);
  if(!span||key!==previous){span=document.createElement('span');if(cell.s.fg)span.style.color=cell.s.fg;
   if(cell.s.bg)span.style.backgroundColor=cell.s.bg;if(cell.s.bold)span.style.fontWeight='700';
   if(cell.s.italic)span.style.fontStyle='italic';if(cell.s.underline)span.style.textDecoration='underline';
   fragment.appendChild(span);previous=key;}span.appendChild(document.createTextNode(cell.c));});
 if(j<lines.length-1)fragment.appendChild(document.createTextNode('\n'));});terminal.replaceChildren(fragment);
 const frame=terminal.parentElement;frame.scrollTop=frame.scrollHeight;}
function stamp(n){return Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0');}
function update(){seek.value=position;document.getElementById('time').textContent=stamp(position)+' / '+stamp(duration);}
function reset(){lines=[];row=col=0;style={};saved=[0,0];pending='';index=0;position=0;}
function advance(to){while(index<events.length&&events[index][0]<=to){feed(events[index][2]);index++;}position=to;render();update();}
function pause(){playing=false;play.textContent='Play';}
function tick(now){if(!playing)return;let dt=(now-last)/1000*Number(speed.value);last=now;
 let next=Math.min(duration,position+dt);if(idle.checked&&index<events.length&&events[index][0]-next>2)
 next=Math.min(duration,events[index][0]-.5);advance(next);if(position>=duration)pause();else requestAnimationFrame(tick);}
play.onclick=()=>{if(playing){pause();return;}if(position>=duration){reset();advance(0);}playing=true;play.textContent='Pause';last=performance.now();requestAnimationFrame(tick);};
document.getElementById('restart').onclick=()=>{pause();reset();advance(0);};
seek.oninput=()=>{pause();let target=Number(seek.value);reset();advance(target);};
reset();advance(0);
"""

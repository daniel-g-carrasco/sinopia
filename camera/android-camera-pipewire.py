#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""User-session side of the bounded call trial. No camera device access."""
import http.server
import json
import os
import secrets
import select
import socket
import subprocess
import sys
import threading
import time

NAME = "sinopia.camera"
FORMATS = ("I420", "NV12", "YUY2")
WIDTH, HEIGHT = 1280, 720
SIZE = WIDTH * HEIGHT * 3 // 2
BROWSERS = {"firefox": ["org.mozilla.firefox"],
            "chromium": ["org.chromium.Chromium", "--enable-features=WebRtcPipeWireCamera"]}


def lookup(graph):
    nodes = [item["id"] for item in graph if item["type"].endswith(":Node")
             and item["info"]["props"].get("node.name") == NAME
             and item["info"]["props"].get("media.class") == "Video/Source"]
    if not nodes:
        return None
    if len(nodes) != 1:
        raise ValueError("ambiguous Sinopia source")
    return sum(link["info"]["output-node-id"] == nodes[0] and link["info"]["state"] == "active"
               for link in graph if link["type"].endswith(":Link"))


def links():
    return lookup(json.loads(subprocess.check_output(["pw-dump"], timeout=2)))


def pipeline(plugins):
    return ["gst-launch-1.0", "-q", plugins]


def publish(channel, plugins, rate, fmt, transform):
    if fmt not in FORMATS or links() is not None:
        raise ValueError("invalid format or source already published")
    cmd = pipeline(plugins) + [
        "fdsrc", "fd=0", "!", "rawvideoparse", "format=i420",
        f"width={WIDTH}", f"height={HEIGHT}", f"framerate={rate}/1"]
    cmd.extend(transform)
    cmd.extend(["!", "videoconvert", "!", "video/x-raw,format=" + fmt,
                "!", "pipewiresink", "mode=provide", "sync=false",
                "stream-properties=props,media.class=Video/Source,media.role=Camera,"
                f"node.name={NAME},node.description=Sinopia,node.virtual=true"])
    gst = subprocess.Popen(cmd, stdin=subprocess.PIPE, bufsize=0)

    def transfer():
        # One neutral image negotiates caps before any sensor access. No
        # further frames until the service confirms a link and opens the HAL.
        data = bytes([16]) * (WIDTH * HEIGHT) + bytes([128]) * (SIZE // 3)
        try:
            while data:
                view = memoryview(data)
                while view:
                    view = view[os.write(gst.stdin.fileno(), view):]
                data = channel.recv(262144)
        except OSError:
            pass

    writer = threading.Thread(target=transfer, daemon=True)
    writer.start()
    seen = streaming = False
    try:
        until = time.monotonic() + 8
        hangup = select.poll()
        hangup.register(channel, select.POLLRDHUP)
        while writer.is_alive() and gst.poll() is None:
            # Revocation must also stop a writer blocked in GStreamer.
            if hangup.poll(0):
                return
            count = links()
            if count is None:
                if seen or time.monotonic() > until:
                    raise ValueError("PipeWire source unavailable")
            else:
                if not seen:
                    channel.sendall(b"R")
                    seen = True
                if count and not streaming:
                    channel.sendall(b"L")
                    streaming = True
                if streaming and not count:
                    channel.sendall(b"D")
                    return
            time.sleep(.15)
    finally:
        gst.terminate()
        try:
            gst.wait(timeout=2)
        except subprocess.TimeoutExpired:
            gst.kill()
            gst.wait()


def probe(action, plugins):
    count = links()
    if count is None:
        raise ValueError("no Sinopia Video/Source")
    print(f"{NAME} Video/Source active_links={count}", flush=True)
    if action == "sample":
        # Consume complete converted frames, without retaining a file or
        # counting the neutral caps negotiation frame as camera output.
        cmd = pipeline(plugins) + ["pipewiresrc", "target-object=" + NAME, "num-buffers=7",
                                   "!", "videoconvert", "!", "video/x-raw,format=I420", "!", "fdsink", "fd=1"]
        data = subprocess.check_output(cmd, timeout=40)
        if len(data) != SIZE*7:
            raise ValueError("incomplete sample")
        print("received 6 frames I420 after warmup")


PAGE = b"""<!doctype html><html lang="it"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sinopia</title><style>body{background:#15202b;color:white;font:22px sans-serif}
button{font:inherit;padding:1em}video{display:block;width:90vw;max-height:68vh}</style>
<p>Seleziona Sinopia nel browser. Nessun audio, nessuna registrazione.</p>
<button id="start">Prova Sinopia</button> <button id="stop">Arresta</button>
<label><input id="mirror" type="checkbox"> Inverti solo la vista locale</label>
<video autoplay playsinline muted></video><p id="status"></p>
<script>
const el = id => document.getElementById(id), v = document.querySelector("video");
const mirror = () => v.style.transform = el("mirror").checked ? "scaleX(-1)" : "";
el("mirror").onchange = mirror; mirror();
let request = 0;
function closeCamera(){
  ++request;
  if(v.srcObject) v.srcObject.getTracks().forEach(t=>t.stop());
  v.srcObject=null; el("status").textContent="Arrestata"; el("start").disabled=false;
}
el("stop").onclick=closeCamera; window.onpagehide=closeCamera;
document.onvisibilitychange=()=>{if(document.hidden)closeCamera()};
el("start").onclick=async()=>{
  const token=++request; el("start").disabled=true;
  el("status").textContent="\\u25cf Richiesta video in corso";
  try {
    const devices=await navigator.mediaDevices.enumerateDevices();
    const d=devices.find(x=>x.kind==="videoinput" && /sinopia/i.test(x.label));
    const s=await navigator.mediaDevices.getUserMedia({audio:false,video:{
      ...(d?{deviceId:{exact:d.deviceId}}:{}),frameRate:30}});
    const t=s.getVideoTracks()[0];
    if(token!==request || !/sinopia/i.test(t.label)){
      s.getTracks().forEach(x=>x.stop()); throw Error();
    }
    t.onended=closeCamera; v.srcObject=s;
    const c=t.getSettings(); el("status").textContent="\\u25cf Video attivo - Sinopia "+c.width+" x "+c.height;
  } catch(e) {if(token===request){closeCamera();el("status").textContent="Sinopia non disponibile. Controlla permessi e selezione.";}}
};
</script></html>"""


def browser(name):
    path = "/" + secrets.token_hex(16)

    class Page(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != path:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; media-src blob:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(PAGE)
            self.server.sent = True

    with http.server.HTTPServer(("127.0.0.1", 0), Page) as server:
        server.timeout = .5
        server.sent = False
        url = f"http://127.0.0.1:{server.server_port}{path}"
        proc = subprocess.Popen(["flatpak", "run", *BROWSERS[name], url],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + 30
        while not server.sent and time.monotonic() < end and proc.poll() in (None, 0):
            server.handle_request()
        if not server.sent:
            raise ValueError("test page not fetched, check Flatpak ID and loopback access")
        print("Sinopia test page served")


if __name__ == "__main__":
    try:
        action = sys.argv[1]
        if os.getuid() == 0:
            raise ValueError("graphical user required")
        if action in BROWSERS:
            browser(action)
        else:
            os.environ.update(GST_REGISTRY="/dev/null", GST_PLUGIN_SYSTEM_PATH_1_0="")
            if action == "publish":
                with socket.socket(fileno=int(sys.argv[3])) as channel:
                    publish(channel, sys.argv[2], int(sys.argv[4]), sys.argv[5], sys.argv[6:])
            else:
                probe(action, sys.argv[2])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit("Sinopia PipeWire: " + str(error))

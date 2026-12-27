"""`droidpane serve` as over SSH, on Linux without a monitor: needs labwc, foot, wlr-randr, xterm,
openbox, Xvfb, x11-utils.

    python3 tests/cli_smoke.py
"""
import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "daemon"))
CLI = [sys.executable, os.path.join(ROOT, "daemon", "droidpane_gui.py")]  # the `droidpane` command
HOME = tempfile.mkdtemp()
RT = os.path.join(HOME, "run")
os.mkdir(RT, 0o700)
ENV = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE")}
ENV.update(HOME=HOME, XDG_RUNTIME_DIR=RT, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", LANG="C.UTF-8")
PORT, CODE, fails = 17644, "482913", []


def check(name, ok, note=""):
    print("ok  " if ok else "FAIL", name, note if not ok or len(str(note)) < 90 else "", flush=True)
    if not ok:
        fails.append(name)
    return ok


def cli(*args, **kw):
    return subprocess.run([*CLI, *args], env=ENV, capture_output=True, text=True, timeout=90, **kw)


def connect(line=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", PORT), 10))
    s.settimeout(20)
    if line:
        s.sendall(line.encode() + b"\n")
    return s


def hello(**extra):
    s = connect(json.dumps({"t": "hello", "v": 4, "w": 1280, "h": 800, "pen": True, "name": "Tab", **extra}))
    f = s.makefile("rb")
    msgs = {}
    while "ready" not in msgs and "error" not in msgs:
        m = json.loads(f.readline() or b'{"t":"error","msg":"closed"}')
        msgs[m["t"]] = m
    return s, msgs


def start(*args):
    p = subprocess.Popen([*CLI, "serve", "--port", str(PORT), "--no-discovery", *args], env=ENV, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    out = ""
    for ln in p.stdout:
        out += ln
        if "Paired tablets reconnect" in ln:
            break
    return p, out


def picture(s, token, seconds=4, act=lambda: None):
    """Reads video, calls act() after a second; returns (frames, errors, path of the last picture)."""
    v, data, t0, done = connect(token), b"", time.time(), False
    v.settimeout(0.5)
    while time.time() - t0 < seconds:
        try:
            data += v.recv(65536)
        except socket.timeout:
            pass
        if not done and time.time() - t0 > 1:
            done = True
            act()
    v.close()
    path = os.path.join(HOME, "v.h264")
    with open(path, "wb") as f:
        f.write(data[:max(data.rfind(b"\0\0\0\1\x09"), 0)])
    png = os.path.join(HOME, "last.png")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-stats", "-i", path, "-update", "1", png],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    n = re.findall(r"frame=\s*(\d+)", r.stderr)
    return int(n[-1]) if n else 0, [x for x in r.stderr.splitlines() if x.strip() and "frame=" not in x], png


def left_over():
    time.sleep(1)
    out = subprocess.run(["ps", "-eo", "stat,args"], capture_output=True, text=True).stdout
    return [ln for ln in out.splitlines() if re.match(r"[^Z]\S*\s+(\S*labwc|Xvfb :2\d|\S*python\S* \S*(wl|cli|gui)\.py)\b", ln)]


def session(kind, size):
    s, m = hello(pair=CODE)
    if not check(f"{kind}: pairing with the fixed code", "ready" in m, m):
        return
    r = m["ready"]
    check(f"{kind}: mirror at {size}", r["mode"] == "mirror" and f"{r['w']}x{r['h']}" == size, f"{r['mode']} {r['w']}x{r['h']}")
    note = os.path.join(HOME, "note")

    def act():
        for a in ("move", "down", "up"):
            s.sendall(b'{"t":"touch","a":"%s","x":0.4,"y":0.4}\n' % a.encode())
        time.sleep(0.5)
        s.sendall((json.dumps({"t": "text", "s": f"echo 'typed on the tablet: 1+1=2 @#~' > {note}\n"}) + "\n").encode())
        time.sleep(1)
        s.sendall(b'{"t":"quality","q":"latency"}\n')
    n, errors, png = picture(s, r["token"], 6, act)
    check(f"{kind}: video decodes, also after a preset change", n >= 8 and not errors, f"{n} frames {errors[:2]}")
    got = open(note).read() if os.path.exists(note) else ""
    check(f"{kind}: touch and keyboard reach a program", got == "typed on the tablet: 1+1=2 @#~\n", repr(got))
    if os.path.exists(note):
        os.unlink(note)
    s.close()
    if len(sys.argv) > 1 and os.path.exists(png):
        os.replace(png, os.path.join(sys.argv[1], kind.replace(" ", "-") + ".png"))
    return m["paired"]


def main():
    r = cli()
    check("no screen: says what to do", r.returncode and "droidpane serve" in r.stderr, r.stderr[-200:])
    check("code must be 6 digits", "6 digits" in cli("serve", "--code", "12").stderr)

    p, out = start("--code", CODE)
    check("own desktop: starts", CODE in out and "invisible desktop" in out, out[-600:])
    check("QR code in the terminal", "▀" in out or "█" in out or "python3-qrcode" in out)
    dev = session("own desktop", "1280x800")
    time.sleep(1)
    s, m = hello(id=dev["id"], token=dev["token"])
    check("paired tablet reconnects without a code", "ready" in m, m)
    s.close()
    time.sleep(1)
    s, m = hello(pair=CODE, name="Second")
    check("the fixed code works again", "ready" in m, m)
    s.close()
    time.sleep(1)
    last = [hello(pair="000000")[1]["error"]["msg"] for _ in range(5)][-1]
    check("5 wrong codes pause pairing", "60 s" in last, last)
    check("also for the right code", "Too many" in hello(pair=CODE)[1]["error"]["msg"])
    check("devices", len(cli("devices").stdout.splitlines()) == 2)
    check("status", "is running" in cli("status").stdout)
    check("only one server", "already running" in cli("serve").stderr)
    check("stop", "Stopped" in cli("stop").stdout and p.wait(10) == 0)
    check("nothing is left running", not left_over(), left_over())

    env = {**ENV, "WLR_BACKENDS": "headless", "WLR_LIBINPUT_NO_DEVICES": "1", "WLR_RENDERER": "pixman"}
    lab = subprocess.Popen(["labwc", "-s", "foot"], env=env, stderr=subprocess.DEVNULL)
    time.sleep(2)
    p, out = start("--code", CODE, "--size", "1024x768", "--fps", "15")
    check("running desktop: found", "this computer's desktop" in out, out[-600:])
    session("running desktop", "1024x768")
    lab.terminate()
    try:
        out = p.communicate(timeout=20)[0]
        check("ends with its desktop", p.returncode == 1 and "desktop has ended" in out, out[-300:])
    except subprocess.TimeoutExpired:
        check("ends with its desktop", False)
        p.kill()

    r = cli("serve", "--port", str(PORT), "--code", CODE, "--background", "--no-discovery")
    check("background: starts", r.returncode == 0 and CODE in r.stdout, r.stdout[-300:] + r.stderr[-300:])
    ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    check("background: the code is not visible to other users", not [ln for ln in ps.splitlines() if CODE in ln and ln.split("/")[-1].startswith("droidpane_")])
    s, m = hello(pair=CODE)
    check("background: pairing", "ready" in m, m)
    s.close()
    check("background: stop", "Stopped" in cli("stop").stdout and not left_over(), left_over())
    check("forget all", cli("forget", "all").returncode == 0 and "No tablet" in cli("devices").stdout)

    auth = os.path.join(HOME, ".Xauthority")
    subprocess.run(["xauth", "-f", auth, "add", ":19", ".", "00" * 16], capture_output=True)
    x = subprocess.Popen(["Xvfb", ":19", "-screen", "0", "1024x600x24", "-auth", auth], stderr=subprocess.DEVNULL)
    time.sleep(1)
    xe = {**ENV, "DISPLAY": ":19", "XAUTHORITY": auth}
    subprocess.Popen(["openbox"], env=xe, stderr=subprocess.DEVNULL)
    for _ in range(60):  # a window opened before the window manager is ready gets no focus
        if "window id" in subprocess.run(["xprop", "-root", "_NET_SUPPORTING_WM_CHECK"], env=xe, capture_output=True, text=True).stdout:
            break
        time.sleep(0.25)
    subprocess.Popen(["xterm", "-geometry", "120x40+0+0"], env=xe, stderr=subprocess.DEVNULL)
    time.sleep(2)
    p, out = start("--code", CODE)
    check("X11 desktop: found", "this computer's desktop" in out, out[-600:])
    session("X11 desktop", "1024x600")
    p.send_signal(signal.SIGHUP)  # what closing the SSH window does
    check("closing SSH ends it", p.wait(10) == 0)
    x.terminate()


if __name__ == "__main__":
    main()
    print("FAILED: " + ", ".join(fails) if fails else "all checks passed")
    sys.exit(bool(fails))

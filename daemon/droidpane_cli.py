#!/usr/bin/env python3
"""DroidPane without a window, for SSH: Raspberry Pi, servers, any Linux computer without a monitor.

    droidpane serve                      mirror this computer's desktop; prints a pairing code and QR code
    droidpane serve --code 482913        the same with your own 6-digit code, which stays valid
    droidpane serve --background         keep running after you log out of SSH
    droidpane autostart on --code 482913 start at every boot
    droidpane status | stop | devices | forget ID | autostart off

It mirrors the desktop you are logged in to. Without one (no monitor, text mode, Raspberry Pi OS Lite) it
starts an invisible desktop of its own. Run it as your normal user, not with sudo.
"""
import argparse
import ctypes
import glob
import json
import logging
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wl  # noqa: E402
from security import default_config_dir, ensure_dir, pair_uri, short_code  # noqa: E402
from streaming import local_ips  # noqa: E402

COMMANDS = ("serve", "status", "stop", "devices", "forget", "autostart")
CONF = default_config_dir()
STATE, SAVED, LOG = (os.path.join(CONF, n) for n in ("server.json", "serve-options.json", "server.log"))
UNIT = os.path.expanduser("~/.config/systemd/user/droidpane.service")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
SESSION_VARS = ("DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP", "PULSE_SERVER")
DESKTOPS_X11 = ("startlxde-pi", "startxfce4", "startlxqt", "startlxde", "mate-session", "openbox-session")
TERMINALS = ("lxterminal", "foot", "xfce4-terminal", "xterm")


class Problem(Exception):
    """Something the user has to know; shown without a traceback."""


def pi_model():
    try:
        with open("/proc/device-tree/model") as f:
            m = f.read().strip("\0\n ")
        return m if "Raspberry Pi" in m else ""
    except OSError:
        return ""


def write_private(path, data):
    ensure_dir(CONF)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(fd, "w") as f:
        json.dump(data, f)


def read_json(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# ---- finding the desktop --------------------------------------------------------------------
def my_processes():
    """The environments of this user's programs: they know which display they are on."""
    envs = []
    for p in glob.glob("/proc/[0-9]*"):
        try:
            if os.stat(p).st_uid != os.getuid():
                continue
            with open(p + "/environ", "rb") as f:
                pairs = (v.split("=", 1) for v in f.read().decode("utf-8", "replace").split("\0") if "=" in v)
                envs.append(dict(pairs))
        except OSError:
            pass
    return envs


def wayland_sockets():
    found = []
    for p in sorted(glob.glob(os.path.join(RUNTIME, "wayland-*"))):
        try:
            if stat.S_ISSOCK(os.stat(p).st_mode):
                found.append(p)
        except OSError:
            pass
    return found


def find_desktop():
    """The environment of the desktop that is running for this user, or None."""
    envs, reason = my_processes(), ""
    for path in wayland_sockets():
        try:
            reason = wl.usable(path)
        except OSError:
            continue  # left behind by a desktop that is gone
        if reason:
            continue
        env = {"XDG_SESSION_TYPE": "wayland", "XDG_RUNTIME_DIR": RUNTIME, "WAYLAND_DISPLAY": os.path.basename(path)}
        like = next((e for e in envs if e.get("WAYLAND_DISPLAY") == env["WAYLAND_DISPLAY"]), {})
        return {**{k: like[k] for k in SESSION_VARS if k in like}, **env}
    if reason:
        raise Problem(f"The Wayland desktop on this computer cannot be mirrored: {reason}.\n"
                      "Log in to an X11 session, or use --new-desktop for a separate invisible desktop.")
    for sock in sorted(glob.glob("/tmp/.X11-unix/X*")):
        display = ":" + os.path.basename(sock)[1:]
        same = [e for e in envs if e.get("DISPLAY", "").split(".")[0] == display]
        if not same:
            continue  # somebody else's, or a login screen
        keys = {e.get("XAUTHORITY", "") for e in same} | {os.path.expanduser("~/.Xauthority")}
        for key in keys:
            env = {"XDG_SESSION_TYPE": "x11", "DISPLAY": display, "XAUTHORITY": key}
            try:
                if subprocess.run(["xrandr", "--current"], env={**os.environ, **env}, capture_output=True,
                                  timeout=5).returncode == 0:
                    return {**{k: same[0][k] for k in SESSION_VARS if k in same[0]}, **env}
            except FileNotFoundError:
                raise Problem("missing tool: xrandr (sudo apt install x11-xserver-utils)") from None
            except subprocess.TimeoutExpired:
                pass
    return None


# ---- a desktop of our own ---------------------------------------------------------------------
def _end_with_parent():
    ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG: never leave the desktop behind


def shows_something(display):
    """Has the desktop started a program one can see, such as a panel?"""
    unseen = ("labwc", "sh", "bash", "Xwayland", "swaybg", "kanshi", "mako", "swayidle")
    for p in glob.glob("/proc/[0-9]*"):
        try:
            with open(p + "/environ", "rb") as f:
                here = f"WAYLAND_DISPLAY={display}".encode() in f.read().split(b"\0")
            with open(p + "/comm") as f:
                if here and f.read().strip() not in unseen:
                    return True
        except OSError:
            pass
    return False


class OwnDesktop:
    """An invisible desktop: labwc without a monitor, or an X server without one."""

    def __init__(self, size):
        self.size, self.procs, self.files = size, [], []
        ensure_dir(CONF)
        self.log = open(os.path.join(CONF, "desktop.log"), "w")

    def _run(self, cmd, env):
        clean = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")}
        p = subprocess.Popen(cmd, env={**clean, **env}, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log,
                             cwd=os.path.expanduser("~"), preexec_fn=_end_with_parent)  # noqa: PLW1509
        self.procs.append(p)
        return p

    def start(self):
        labwc = shutil.which("labwc-pi") or shutil.which("labwc")
        if labwc:
            for renderer in ({}, {"WLR_RENDERER": "pixman"}):  # with the graphics chip, else without
                env = self._wayland(labwc, renderer)
                if env:
                    return env
        if shutil.which("Xvfb") and shutil.which("xrandr"):
            session = next((s for s in DESKTOPS_X11 if shutil.which(s)), None)
            if session:
                return self._x11(session)
        if labwc:
            raise Problem(f"labwc did not start. Its messages are in {self.log.name}")
        raise Problem("No desktop is running, and none is installed to start. Install a small one:\n"
                      "  sudo apt install labwc wlr-randr foot wl-clipboard")

    def _wayland(self, labwc, renderer):
        if not os.path.isdir(RUNTIME):
            raise Problem(f"{RUNTIME} does not exist. Log in over SSH as your normal user (not with su or sudo).")
        before = set(wayland_sockets())
        env = {"XDG_RUNTIME_DIR": RUNTIME, "XDG_SESSION_TYPE": "wayland", "WLR_BACKENDS": "headless",
               "WLR_LIBINPUT_NO_DEVICES": "1", **renderer}
        p, end = self._run([labwc], env), time.time() + 12
        while time.time() < end and p.poll() is None:
            for path in set(wayland_sockets()) - before:
                try:
                    if wl.usable(path):
                        continue
                except OSError:
                    continue
                env = {"XDG_SESSION_TYPE": "wayland", "XDG_RUNTIME_DIR": RUNTIME, "WAYLAND_DISPLAY": os.path.basename(path)}
                term = next((t for t in TERMINALS if shutil.which(t)), None)
                time.sleep(2.5)
                if term and not shows_something(env["WAYLAND_DISPLAY"]):  # nothing set up: not an empty screen
                    self._run([term], env)
                return env
            time.sleep(0.2)
        self.stop()
        return None

    def _x11(self, session):
        n = next(i for i in range(20, 100) if not os.path.exists(f"/tmp/.X11-unix/X{i}"))
        key, name = os.path.join(CONF, "Xauthority"), b"MIT-MAGIC-COOKIE-1"
        with open(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(struct.pack(">HHHH", 0xFFFF, 0, 0, len(name)) + name + struct.pack(">H", 16) + secrets.token_bytes(16))
        env = {"XDG_SESSION_TYPE": "x11", "DISPLAY": f":{n}", "XAUTHORITY": key}
        w, h = self.size
        p = self._run(["Xvfb", f":{n}", "-screen", "0", f"{w}x{h}x24", "-auth", key, "-nolisten", "tcp"], {})
        end = time.time() + 10
        while not os.path.exists(f"/tmp/.X11-unix/X{n}"):
            if time.time() > end or p.poll() is not None:
                raise Problem(f"Xvfb did not start. Its messages are in {self.log.name}")
            time.sleep(0.1)
        self._run([session], env)
        return env

    def stop(self):
        for p in reversed(self.procs):
            if p.poll() is None:
                p.terminate()
        for p in self.procs:
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
        self.procs = []


def set_size(size):
    """Sets the size of an invisible screen. A real monitor is left alone."""
    if os.environ.get("XDG_SESSION_TYPE") != "wayland":
        return
    out = next((o for o in wl.list_outputs() if o["name"].startswith(("NOOP", "HEADLESS"))), None)
    if not out:
        print("--size ignored: a real monitor is connected, so its own size is used.")
    elif not shutil.which("wlr-randr"):
        print("--size ignored: it needs wlr-randr (sudo apt install wlr-randr)")
    else:
        subprocess.run(["wlr-randr", "--output", out["name"], "--custom-mode", "%dx%d" % size], capture_output=True)
        time.sleep(0.5)


# ---- serve ------------------------------------------------------------------------------------
def running():
    """The state of the server that is running in the background or elsewhere, or {}."""
    st = read_json(STATE)
    try:
        with open(f"/proc/{int(st['pid'])}/cmdline") as f:
            return st if "droidpane" in f.read() else {}
    except (KeyError, ValueError, OSError):
        return {}


def banner(srv, o, what):
    ips, code, fixed = local_ips() or ["127.0.0.1"], srv.pairing.code, srv.pairing.fixed
    print(f"\nDroidPane is ready: {what}\n")
    print(f"  Address        {ips[0]}" + (f"  (also {', '.join(ips[1:4])})" if ips[1:] else ""))
    print(f"  Port           {o.port}")
    print(f"  Pairing code   {code}  ({'your code, stays valid' if fixed else 'for one tablet, then it changes'})")
    print(f"  Identity       {short_code(srv.fp)}  (the tablet shows the same when you pair by hand)\n")
    if not o.no_qr:
        try:
            import qrcode
            q = qrcode.QRCode(border=2, error_correction=qrcode.constants.ERROR_CORRECT_L)
            q.add_data(pair_uri(ips[0], o.port, srv.fp, code, socket.gethostname()))
            q.print_ascii(invert=True)
            print("  Scan this with DroidPane on the tablet, or type the address and code there.")
        except ImportError:
            print("  Type the address and code in DroidPane on the tablet. (For a QR code: sudo apt install python3-qrcode)")
        except UnicodeEncodeError:
            print("  (This terminal cannot show the QR code. Type the address and code on the tablet.)")
    print("  Paired tablets reconnect without a code.\n", flush=True)


def quiet(record):
    """Leaves out what the banner already says."""
    return not record.getMessage().startswith(("ffmpeg:", "FINGERPRINT", "Identity code", "Listening", "Session:")) and \
        record.getMessage() != serve.known


def serve(o):
    serve.known = ""  # the log line with the code that the banner has shown
    if running():
        raise Problem("DroidPane is already running here. Stop it first: droidpane stop")
    if o.background:
        return background(o)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    if not o.verbose:
        handler.addFilter(quiet)
    logging.root.addHandler(handler)
    logging.root.setLevel(logging.DEBUG if o.verbose else logging.INFO)

    def end(*_):
        if watch.gone:
            raise Problem("The desktop has ended, so DroidPane stops too.")
        raise SystemExit(0)
    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, end)

    own, env, until = None, None, time.time() + o.wait
    while not o.new_desktop:
        env = find_desktop()
        if env or time.time() >= until:
            break
        time.sleep(2)
    srv = []
    try:
        if not env:
            print("Starting an invisible desktop..." if o.new_desktop else
                  "No desktop is running for this user: starting an invisible one...", flush=True)
            own = OwnDesktop(o.size or (1280, 800))
            env = own.start()
        if env["XDG_SESSION_TYPE"] == "x11":
            os.environ.pop("WAYLAND_DISPLAY", None)
        os.environ.update(env)
        if o.size or own:
            set_size(o.size or own.size)
        import droidpane_daemon as daemon

        model = pi_model()
        strong = not model or re.search(r"(Pi|Module) 5|Pi 500", model)
        args = ["--mode", "mirror", "--control-port", str(o.port), "--quality", o.quality,
                "--max-long", str(o.max_size or (1920 if strong else 1280)),
                "--encoder", o.encoder or ("x264" if model else "auto"), "--display", env.get("DISPLAY", ":0")]
        fps = o.fps or (30 if model else None)
        if fps:
            args += ["--max-fps", str(fps)]
        if o.code:
            args += ["--pin", o.code, "--fixed-code"]
        if o.monitor:
            args += ["--mirror-output", o.monitor]
        if own:
            args.append("--no-pen")  # the invisible desktop reads no devices; the pen acts as a mouse
        args += [f for f, on in (("--no-audio", o.no_audio), ("--no-discovery", o.no_discovery),
                                 ("--no-clipboard", o.no_clipboard), ("--verbose", o.verbose)) if on]

        def ready(server):
            srv.append(server)
            for s in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(s, end)
            write_private(STATE, {"pid": os.getpid(), "port": o.port, "own_desktop": bool(own)})
            shown = "an invisible desktop" if own else "this computer's desktop"
            banner(server, o, f"mirroring {shown}" + (f" ({model})" if model else ""))
            serve.known = f"PIN: {server.pairing.code}"
            threading.Thread(target=watch, args=(env, own), daemon=True).start()

        try:
            daemon.main(args, ready)
        except OSError as exc:
            if exc.errno == 98:
                raise Problem(f"Port {o.port} is in use. Is DroidPane already running? Else choose another: --port 7540") from None
            raise
    finally:
        if srv:
            srv[0].disconnect()
            srv[0].busy.acquire(timeout=3)  # let a session clean up
            if read_json(STATE).get("pid") == os.getpid():
                os.unlink(STATE)
        if own:
            own.stop()


def watch(env, own):
    """Ends the server when its desktop goes away (log-out), so that a service can start again."""
    misses = 0
    while misses < 2:
        time.sleep(3)
        if env["XDG_SESSION_TYPE"] == "wayland":
            try:
                wl.Client(os.path.join(RUNTIME, env["WAYLAND_DISPLAY"])).close()
                misses = 0
            except OSError:
                misses += 1
        else:
            alive = os.path.exists("/tmp/.X11-unix/X" + env["DISPLAY"][1:].split(".")[0])
            misses = 0 if alive and not (own and own.procs[0].poll() is not None) else misses + 1
    watch.gone = True
    os.kill(os.getpid(), signal.SIGTERM)


watch.gone = False


def background(o):
    ensure_dir(CONF)
    opts = {**vars(o), "background": False}
    with open(os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as log:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "serve", "--options-from-env"],
                             env={**os.environ, "DROIDPANE_OPTIONS": json.dumps(opts), "PYTHONUNBUFFERED": "1",
                                  "PYTHONIOENCODING": "utf-8"},
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd="/")
    while p.poll() is None and running().get("pid") != p.pid:
        time.sleep(0.2)
    time.sleep(0.3)
    with open(LOG, encoding="utf-8") as f:
        print(f.read().rstrip())
    if p.poll() is not None:
        return 1
    print(f"\nRunning in the background. Messages: {LOG}\nStop it with: droidpane stop")
    if running().get("own_desktop"):
        keep_after_logout()
    return 0


def keep_after_logout(why="To keep it alive after you log out"):
    """systemd removes a user's runtime folder, and the desktop with it, after the last log-out."""
    try:
        r = subprocess.run(["loginctl", "--no-ask-password", "enable-linger"], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=10)
        if r.returncode == 0:
            return
    except (OSError, subprocess.TimeoutExpired):
        return
    import getpass
    print(f"{why}, run once: sudo loginctl enable-linger {getpass.getuser()}")


# ---- the other commands -------------------------------------------------------------------------
def status(_o):
    st = running()
    if not st:
        print("DroidPane is not running.")
        return 1
    print(f"DroidPane is running (process {st['pid']}, port {st['port']}), mirroring "
          + ("an invisible desktop." if st.get("own_desktop") else "this computer's desktop."))
    print("Addresses:", ", ".join(local_ips()))
    return 0


def stop(_o):
    st = running()
    if not st:
        print("DroidPane is not running.")
        return 0
    os.kill(st["pid"], signal.SIGTERM)
    end = time.time() + 12
    while running() and time.time() < end:
        time.sleep(0.2)
    print("Stopped." if not running() else "It does not stop. Try: kill -9 %d" % st["pid"])
    return int(bool(running()))


def devices(_o):
    data = read_json(os.path.join(CONF, "paired.json"))
    for i, d in data.items():
        print(f"{i}  {d.get('name')}  last seen {time.strftime('%Y-%m-%d %H:%M', time.localtime(d.get('last_seen', 0)))}")
    if not data:
        print("No tablet is paired.")
    return 0


def forget(o):
    path = os.path.join(CONF, "paired.json")
    data = read_json(path)
    if o.id != "all" and o.id not in data:
        raise Problem("No paired tablet has that ID. See: droidpane devices")
    write_private(path, {} if o.id == "all" else {k: v for k, v in data.items() if k != o.id})
    print("Done. A tablet that is connected now stays connected until you run: droidpane stop")
    return 0


def systemctl(*args):
    r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True,
                       env={**os.environ, "XDG_RUNTIME_DIR": RUNTIME})
    if r.returncode:
        raise Problem(f"systemctl {args[0]}: {(r.stderr or r.stdout).strip()}")


def autostart(o):
    if not shutil.which("systemctl"):
        raise Problem("Automatic start needs systemd.")
    if o.state == "off":
        if os.path.exists(UNIT):
            systemctl("disable", "--now", "droidpane.service")
            os.unlink(UNIT)
        print("DroidPane no longer starts at boot.")
        return 0
    stop(o)
    graphical = subprocess.run(["systemctl", "get-default"], capture_output=True, text=True).stdout.strip() == "graphical.target"
    keep = {k: v for k, v in vars(o).items() if k not in ("state", "command", "func")}
    write_private(SAVED, {**keep, "background": False, "no_qr": True, "wait": 90 if graphical else 0})
    os.makedirs(os.path.dirname(UNIT), exist_ok=True)
    with open(UNIT, "w") as f:
        f.write("[Unit]\nDescription=DroidPane: this desktop on an Android tablet\n\n[Service]\n"
                f'ExecStart="{sys.executable}" "{os.path.abspath(__file__)}" serve --saved\n'
                "Environment=PYTHONUNBUFFERED=1\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n")
    systemctl("daemon-reload")
    systemctl("enable", "droidpane.service")
    systemctl("restart", "droidpane.service")
    print("DroidPane starts at every boot now" + (f", with your code {o.code}." if o.code else
          ". It makes a new code each time; choose your own with --code."))
    print("Messages: journalctl --user -u droidpane\nSwitch it off: droidpane autostart off")
    keep_after_logout("To let it start before anybody logs in")
    return 0


# ---- command line ---------------------------------------------------------------------------------
def code_arg(v):
    if not re.fullmatch(r"[0-9]{6}", v):
        raise argparse.ArgumentTypeError("the code has to be 6 digits, such as 482913")
    return v


def size_arg(v):
    m = re.fullmatch(r"(\d{3,4})x(\d{3,4})", v.lower())
    if not m:
        raise argparse.ArgumentTypeError("write the size as 1280x800")
    return tuple(int(n) // 2 * 2 for n in m.groups())


def options(p):
    p.add_argument("--code", type=code_arg, default=os.environ.get("DROIDPANE_CODE"),
                   help="your own 6-digit pairing code; it stays valid (default: a new one-time code)")
    p.add_argument("--port", type=int, default=7532)
    p.add_argument("--size", type=size_arg, help="size of the invisible screen when no monitor is connected, e.g. 1280x800")
    p.add_argument("--monitor", help="mirror this monitor (default: the main one)")
    p.add_argument("--new-desktop", action="store_true", help="always start a separate invisible desktop")
    p.add_argument("--fps", type=int, help="pictures per second at most (default on a Raspberry Pi: 30)")
    p.add_argument("--max-size", type=int, help="longest side of the streamed picture (default: 1920, 1280 up to a Pi 4)")
    p.add_argument("--quality", choices=["latency", "balanced", "quality", "saver"], default="balanced",
                   help="used when the app does not choose")
    p.add_argument("--encoder", choices=["auto", "x264", "vaapi", "nvenc", "v4l2m2m"],
                   help="v4l2m2m: the video chip of a Pi 4 or older (experimental)")
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--no-clipboard", action="store_true")
    p.add_argument("--no-discovery", action="store_true", help="do not announce this computer on the network")
    p.add_argument("--no-qr", action="store_true")
    p.add_argument("--wait", type=int, default=0, help="seconds to wait for a desktop before starting an invisible one")
    p.add_argument("-v", "--verbose", action="store_true")


def main(argv=None):
    p = argparse.ArgumentParser(prog="droidpane", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")
    s = sub.add_parser("serve", help="start the server")
    options(s)
    s.add_argument("--background", action="store_true", help="keep running after you log out")
    s.add_argument("--saved", action="store_true", help=argparse.SUPPRESS)
    s.add_argument("--options-from-env", action="store_true", help=argparse.SUPPRESS)
    a = sub.add_parser("autostart", help="start at every boot: on or off")
    a.add_argument("state", choices=["on", "off"])
    options(a)
    f = sub.add_parser("forget", help="unpair a tablet")
    f.add_argument("id", help="ID from 'droidpane devices', or: all")
    for n, h in (("status", "is it running?"), ("stop", "stop the server"), ("devices", "list the paired tablets")):
        sub.add_parser(n, help=h)
    o = p.parse_args(argv)
    try:
        if os.geteuid() == 0 and os.environ.get("SUDO_UID"):
            raise Problem("Run this without sudo: it needs the desktop of your own user.")
        if o.command == "serve" and (o.saved or o.options_from_env):
            d = read_json(SAVED) if o.saved else json.loads(os.environ.pop("DROIDPANE_OPTIONS", "{}"))
            vars(o).update({k: v for k, v in d.items() if k in vars(o) and k not in ("saved", "options_from_env")})
            o.size = tuple(o.size) if o.size else None
        return {"serve": serve, "status": status, "stop": stop, "devices": devices, "forget": forget,
                "autostart": autostart}[o.command](o) or 0
    except Problem as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

"""A small Wayland client, with no packages needed, for wlroots desktops: labwc (Raspberry Pi OS), Sway,
Wayfire, Hyprland, river. It lists the monitors, captures one of them, and acts as mouse and keyboard. All of
that works from an SSH login and without root.

    python3 wl.py capture OUTPUT FPS     BMP pictures on stdout, in the format evdi-bridge uses
"""
import mmap
import os
import select
import socket
import struct
import sys
import tempfile
import time

from uinput_dev import _CHARS, MODS, Keyboard as _Keys

OUTPUT, XDG_OUTPUT, SHM, SEAT = "wl_output", "zxdg_output_manager_v1", "wl_shm", "wl_seat"
COPY, POINTER, KEYBOARD = "zwlr_screencopy_manager_v1", "zwlr_virtual_pointer_manager_v1", "zwp_virtual_keyboard_manager_v1"


class WaylandError(OSError):
    pass


def socket_path():
    name = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
    if name.startswith("/"):
        return name
    uid = os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID") or os.getuid()
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}", name)


def u(*v):
    return struct.pack(f"={len(v)}I", *(x & 0xFFFFFFFF for x in v))


def text(s):
    b = s.encode() + b"\0"
    return u(len(b)) + b + b"\0" * (-len(b) % 4)


def fixed(v):
    return int(v * 256)


def get_text(body, at):
    n = struct.unpack_from("=I", body, at)[0]
    return body[at + 4:at + 3 + n].decode("utf-8", "replace") if n else ""


class Client:
    """One connection. on[object id] = function(opcode, body) receives that object's events."""

    def __init__(self, path=None):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.settimeout(5)
            self.sock.connect(path or socket_path())
        except OSError as exc:
            self.sock.close()
            raise WaylandError(f"no Wayland desktop at {path or socket_path()}: {exc}") from None
        self.next, self.buf, self.on, self.globals = 2, b"", {1: self._display}, []
        self.registry = self.new(self._registry)
        self.send(1, 1, u(self.registry))
        self.sync()

    def close(self):
        self.sock.close()

    def new(self, handler=None):
        i, self.next = self.next, self.next + 1
        if handler:
            self.on[i] = handler
        return i

    def send(self, obj, opcode, body=b"", fds=()):
        msg = u(obj, (len(body) + 8) << 16 | opcode) + body
        try:
            if fds:
                socket.send_fds(self.sock, [msg], fds)
            else:
                self.sock.sendall(msg)
        except OSError as exc:
            raise WaylandError(f"the desktop closed the connection: {exc}") from None

    def _display(self, op, body):
        if op == 0:
            raise WaylandError("the desktop refused a request: " + get_text(body, 8))
        if op == 1:
            self.on.pop(struct.unpack("=I", body)[0], None)

    def _registry(self, op, body):
        if op == 0:
            iface = get_text(body, 4)
            version = struct.unpack_from("=I", body, len(body) - 4)[0]
            self.globals.append((struct.unpack_from("=I", body)[0], iface, version))

    def has(self, iface):
        return any(g[1] == iface for g in self.globals)

    def bind(self, iface, version, handler=None):
        """Binds the first global of that kind."""
        g = next((g for g in self.globals if g[1] == iface), None)
        if not g:
            raise WaylandError(f"this desktop does not offer {iface}")
        return self.bind_global(g, version, handler)

    def bind_global(self, g, version, handler=None):
        i = self.new(handler)
        self.send(self.registry, 0, u(g[0]) + text(g[1]) + u(min(version, g[2]), i))
        return i

    def dispatch(self, timeout):
        """Handles what has arrived; waits up to `timeout` seconds for something. False: nothing came."""
        if not select.select([self.sock], [], [], max(0, timeout))[0]:
            return False
        try:
            d = self.sock.recv(65536)
        except OSError as exc:
            raise WaylandError(str(exc)) from None
        if not d:
            raise WaylandError("the desktop has ended")
        self.buf += d
        while len(self.buf) >= 8:
            obj, w = struct.unpack_from("=II", self.buf)
            if len(self.buf) < w >> 16:
                break
            body, self.buf = self.buf[8:w >> 16], self.buf[w >> 16:]
            if obj in self.on:
                self.on[obj](w & 0xFFFF, body)
        return True

    def sync(self):
        """Waits until the desktop has handled everything sent so far."""
        done = []
        self.send(1, 0, u(self.new(lambda op, body: done.append(1))))
        end = time.monotonic() + 5
        while not done:
            if not self.dispatch(end - time.monotonic()):
                raise WaylandError("the desktop does not answer")

    def outputs(self):
        """The monitors, as in desktop.py, plus 'id' (wl_output), 'transform' and 'size' in real pixels."""
        outs = []
        xdg = self.bind(XDG_OUTPUT, 3) if self.has(XDG_OUTPUT) else None
        for g in [g for g in self.globals if g[1] == OUTPUT]:
            o = {"name": f"output-{g[0]}", "size": None, "pos": (0, 0), "logical": None, "scale": 1, "transform": 0}

            def on_output(op, body, o=o):
                if op == 0:
                    o["pos"] = struct.unpack_from("=ii", body)
                    o["transform"] = struct.unpack_from("=i", body, len(body) - 4)[0]
                elif op == 1 and struct.unpack_from("=I", body)[0] & 1:
                    o["size"] = struct.unpack_from("=ii", body, 4)
                elif op == 3:
                    o["scale"] = struct.unpack("=i", body)[0]
                elif op == 4:
                    o["name"] = get_text(body, 0)

            def on_xdg(op, body, o=o):
                if op == 0:
                    o["pos"] = struct.unpack("=ii", body)
                elif op == 1:
                    o["logical"] = struct.unpack("=ii", body)
                elif op == 3:
                    o["name"] = get_text(body, 0)

            o["id"] = self.bind_global(g, 4, on_output)
            if xdg:
                self.send(xdg, 1, u(self.new(on_xdg), o["id"]))
            outs.append(o)
        self.sync()
        for o in outs:
            size = o["logical"]
            if not size and o["size"]:
                size = tuple(round(v / o["scale"]) for v in (o["size"][::-1] if o["transform"] % 2 else o["size"]))
            o.update(connected=True, primary=False, geom=(*o["pos"], *size) if size else None)
        return outs


def list_outputs():
    c = Client()
    try:
        return c.outputs()
    finally:
        c.close()


def usable(path=None):
    """'' when this desktop can be mirrored and controlled, else what is missing. Raises WaylandError without
    a desktop."""
    c = Client(path)
    c.close()
    return "" if c.has(COPY) and c.has(SHM) and c.has(POINTER) and c.has(KEYBOARD) else (
        "it does not offer the wlroots screen capture and input protocols (KDE Plasma and GNOME do not)")


# ---- screen capture -----------------------------------------------------------------------
BGR, RGB = (0, 1), (0x34324241, 0x34324258)  # ARGB/XRGB8888, ABGR/XBGR8888 (wl_shm names; bytes are reversed)


def bmp_header(w, h, fmt, bottom_up):
    masks = struct.pack("<III", 0xFF, 0xFF00, 0xFF0000) if fmt in RGB else b""
    start = 54 + len(masks)
    return (struct.pack("<2sIII", b"BM", start + w * h * 4, 0, start) +
            struct.pack("<IiiHHIIiiII", 40, w, h if bottom_up else -h, 1, 32, 3 if masks else 0, w * h * 4, 0, 0, 0, 0) + masks)


class Capture:
    """Pictures of one output. Waits for changes, and repeats the last picture when nothing moves."""

    REPEAT = 0.4  # seconds

    def __init__(self, name):
        self.c = c = Client()
        out = next((o for o in c.outputs() if o["name"] == name), None)
        if not out:
            raise WaylandError(f"no monitor named {name}")
        self.out, self.shm = out["id"], c.bind(SHM, 1)
        self.version = next(g[2] for g in c.globals if g[1] == COPY)
        self.mgr = c.bind(COPY, 3)
        self.bufs, self.spec, self.last = [None, None], None, None
        self.frame = None

    def _buffer(self, i, spec):
        """A shared picture of (format, w, h, stride); a new one when the size has changed."""
        b = self.bufs[i]
        if b and b["spec"] == spec:
            return b
        if b:
            self.c.send(b["id"], 0)
        _fmt, w, h, stride = spec
        with tempfile.TemporaryFile(dir="/dev/shm" if os.access("/dev/shm", os.W_OK) else None) as f:
            f.truncate(stride * h)
            pool, bid = self.c.new(), self.c.new()
            self.c.send(self.shm, 0, u(pool) + u(stride * h), [f.fileno()])
            self.c.send(pool, 0, u(bid, 0, w, h, stride, _fmt))
            self.c.send(pool, 1)
            self.bufs[i] = {"id": bid, "spec": spec, "map": mmap.mmap(f.fileno(), stride * h)}
        return self.bufs[i]

    def _request(self):
        st = {"specs": [], "flags": 0, "state": "", "asked": False, "buf": None}
        self.frame = st

        def copy():
            if st["asked"] or not st["specs"]:
                return
            st["asked"] = True
            spec = next((s for s in st["specs"] if s[0] in BGR + RGB), None)
            if not spec:
                raise WaylandError(f"unknown picture format 0x{st['specs'][0][0]:x}")
            i = 1 if self.last is self.bufs[0] else 0
            st["buf"] = self._buffer(i, spec)
            changes = self.version >= 2 and self.last and self.last["spec"] == spec
            self.c.send(fid, 2 if changes else 0, u(st["buf"]["id"]))

        def on_frame(op, body):
            if op == 0:
                st["specs"].append(struct.unpack("=IIII", body))
                if self.version < 3:
                    copy()
            elif op == 6:
                copy()
            elif op == 1:
                st["flags"] = struct.unpack("=I", body)[0]
            elif op in (2, 3):
                st["state"] = "ready" if op == 2 else "failed"

        fid = st["id"] = self.c.new(on_frame)
        self.c.send(self.mgr, 0, u(fid, 1, self.out))

    def next(self):
        """(picture, its flags), new or repeated."""
        end = time.monotonic() + (self.REPEAT if self.last else 10)
        fails = 0
        while True:
            if not self.frame:
                self._request()
            st = self.frame
            if st["state"]:
                self.c.send(st["id"], 1)
                self.frame = None
                if st["state"] == "ready":
                    self.last, self.flags = st["buf"], st["flags"]
                    return self.last, self.flags
                fails += 1  # the monitor is being changed
                if fails > 50:
                    raise WaylandError("the desktop gives no picture of this monitor")
                time.sleep(0.05)
                continue
            left = end - time.monotonic()
            if left <= 0:
                if self.last:
                    return self.last, self.flags
                raise WaylandError("the desktop gives no picture of this monitor")
            self.c.dispatch(left)


def capture(name, fps):
    def put(data):
        view = memoryview(data)
        while view:
            view = view[os.write(1, view):]

    cap, due = Capture(name), time.monotonic()
    while True:
        b, flags = cap.next()
        fmt, w, h, stride = b["spec"]
        put(bmp_header(w, h, fmt, flags & 1))
        if stride == w * 4:
            put(b["map"])
        else:
            put(b"".join(b["map"][y * stride:y * stride + w * 4] for y in range(h)))
        due = max(due + 1 / fps, time.monotonic() - 1 / fps)
        time.sleep(max(0, due - time.monotonic()))


# ---- mouse and keyboard ---------------------------------------------------------------------
def now_ms():
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class _Input:
    """Shares the reading of (mostly unused) events: nothing else empties the socket."""

    def __init__(self, client):
        self.c = client

    def flush(self):
        while self.c.dispatch(0):
            pass

    def close(self):
        self.c.close()


class Pointer(_Input):
    BUTTONS = {1: 0x110, 2: 0x112, 3: 0x111}

    def __init__(self, bounds, client=None):
        super().__init__(client or Client())
        self.bounds = bounds
        mgr = self.c.bind(POINTER, 2)
        self.id = self.c.new()
        self.c.send(mgr, 0, u(0, self.id))
        self.c.sync()

    def move(self, x, y):
        x0, y0, w, h = self.bounds
        self.c.send(self.id, 1, u(now_ms(), max(0, min(w - 1, round(x - x0))), max(0, min(h - 1, round(y - y0))), w, h))
        self.c.send(self.id, 4)
        self.flush()

    def button(self, n, down):
        if n in self.BUTTONS:
            self.c.send(self.id, 2, u(now_ms(), self.BUTTONS[n], int(down)))
            self.c.send(self.id, 4)
            self.flush()

    def wheel(self, ticks):
        self.c.send(self.id, 5, u(0))
        self.c.send(self.id, 7, u(now_ms(), 0, fixed(-15 * ticks), -ticks))
        self.c.send(self.id, 4)
        self.flush()


class Keyboard(_Input, _Keys):
    """US layout. Other characters are put on spare keys (F13 to F24) while they are needed."""

    MASK = {29: 4, 56: 8, 42: 1, 125: 64}
    SPARE = range(183, 195)

    def __init__(self, client=None):
        _Input.__init__(self, client or Client())
        mgr, seat = self.c.bind(KEYBOARD, 1), self.c.bind(SEAT, 1)
        self.id, self.extra, self.mods = self.c.new(), {}, 0  # (ids have to be used in order)
        self.c.send(mgr, 0, u(seat, self.id))
        self._keymap()
        self.c.sync()

    def _keymap(self):
        extra = "".join(f"override key <FK{13 + i}> {{ [ U{ord(ch):04X} ] }};" for ch, i in self.extra.items())
        km = ('xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; xkb_types { include "complete" }; '
              'xkb_compat { include "complete" }; xkb_symbols { include "pc+us+inet(evdev)" ' + extra + ' }; };').encode() + b"\0"
        with tempfile.TemporaryFile() as f:
            f.write(km)
            f.flush()
            self.c.send(self.id, 0, u(1, len(km)), [f.fileno()])

    def emit(self, events):
        for _type, code, down in events:
            self.c.send(self.id, 1, u(now_ms(), code, down))
            if code in self.MASK:
                self.mods = self.mods | self.MASK[code] if down else self.mods & ~self.MASK[code]
                self.c.send(self.id, 2, u(self.mods, 0, 0, 0))
        self.flush()

    def type_text(self, text):
        text = text[:2000]
        while text:
            run, new = 0, set()
            for ch in text:  # as many characters as the spare keys allow
                if ch not in _CHARS and ch.isprintable():
                    if len(new | {ch}) > len(self.SPARE):
                        break
                    new.add(ch)
                run += 1
            if not new <= set(self.extra):
                self.extra = {ch: i for i, ch in enumerate(sorted(new))}
                self._keymap()
            for ch in text[:run]:
                if ch in _CHARS:
                    code, shift = _CHARS[ch]
                    self._tap(code, [MODS["shift"]] if shift else [])
                elif ch in self.extra:
                    self._tap(self.SPARE[self.extra[ch]], [])
            text = text[run:]


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "capture":
        sys.exit(__doc__)
    try:
        capture(sys.argv[2], float(sys.argv[3]))
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    except OSError as err:
        sys.exit(str(err))

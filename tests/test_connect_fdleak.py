"""hub-connect streams leave nothing behind (modules/connect/link.py serve_stream and pump): whichever way a stream
ends — a pooled stream the server closed with no phone, a phone gone half-way through the handshake, no certificate, a
device revoked, the page's server refusing it — its pump thread, its selector and its socket pair are gone a moment later.

16.12: a page process held ~490 pumps, an eventpoll and a socket each, and ran out of descriptors after a day. The
pooled stream closed with no phone: the hub's TLS server wrote an alert for the phone, serve_stream closed the stream
from its own thread while the pump waited to write that alert to it, the kernel dropped the closed descriptor from the
pump's selector, and the pump waited on nothing for ever. The pump owns the stream now; its wait looks at its sockets.

The stream here is plain TCP on 127.0.0.1 (as on the stand's DirectDial): the phone holds its other end."""
import tests  # noqa: F401 — keeps the machine's settings out
import errno
import os
import socket
import ssl
import tempfile
import threading
import time
import unittest
from unittest import mock

from modules.connect import link

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
except ImportError:
    x509 = None

NO_CRYPTO = "the device keys need the cryptography package"


def tcp_pair():
    """(phone, stream): two ends of one TCP connection"""
    ls = socket.create_server(("127.0.0.1", 0))
    try:
        phone = socket.create_connection(ls.getsockname(), timeout=10)
        stream, _ = ls.accept()
    finally:
        ls.close()
    return phone, stream


def pumps():
    return [t for t in threading.enumerate() if t.name == "connect-pump"]


def descriptors():
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None     # not Linux: the threads tell it


def settled(base, within=10.0):
    """no pump left and (where the system lists them) no descriptor over `base`"""
    until = time.monotonic() + within
    while time.monotonic() < until:
        fds = descriptors()
        if not pumps() and (fds is None or fds <= base):
            return True
        time.sleep(0.05)
    return False


class Pump(unittest.TestCase):
    def setUp(self):
        for name, value in (("LOOK", 0.2), ("LINGER", 0.5)):
            p = mock.patch.object(link, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)

    def test_a_stream_closed_under_a_waiting_pump_ends_the_pump(self):
        # the pump holds bytes for a phone that does not read (its buffers full), so it waits only to write to the
        # stream; the stream closed by another thread leaves the selector unseen — the wait must still end
        phone, stream = tcp_pair()
        for s, opt in ((phone, socket.SO_RCVBUF), (stream, socket.SO_SNDBUF)):
            s.setsockopt(socket.SOL_SOCKET, opt, 4096)
        a, b = socket.socketpair()
        th = threading.Thread(target=link.pump, args=(stream, a), daemon=True, name="connect-pump")
        th.start()
        b.setblocking(False)
        quiet = time.monotonic()
        while time.monotonic() - quiet < 0.5:      # until neither the pump nor the pair takes more
            try:
                b.send(b"x" * 65536)
                quiet = time.monotonic()
            except BlockingIOError:
                time.sleep(0.02)
        b.close()
        stream.close()
        th.join(5)
        self.assertFalse(th.is_alive(), "the pump waits for ever on a stream closed under it")
        self.assertEqual(a.fileno(), -1)
        phone.close()

    def test_no_selector_to_be_had_closes_both(self):
        # too many open files at the pump's start: the stream and its end of the pair are closed, not left
        phone, stream = tcp_pair()
        a, b = socket.socketpair()
        with mock.patch("selectors.DefaultSelector", side_effect=OSError(errno.EMFILE, "Too many open files")):
            link.pump(stream, a)
        self.assertEqual((stream.fileno(), a.fileno()), (-1, -1))
        for s in (phone, b):
            s.close()


@unittest.skipIf(x509 is None, NO_CRYPTO)
class Streams(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys
        self.keys = keys
        self.tmp = tempfile.mkdtemp(prefix="connect-fd-")
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        os.makedirs(os.path.join(self.tmp, "conf"))
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        s = keys.read(self.state)
        s.update(enabled=True)
        keys.write(self.state, s)
        keys.ensure(self.state, "s1.example.test")
        for name, value in (("LOOK", 0.2), ("LINGER", 0.5), ("HANDSHAKE_FOR", 2)):
            p = mock.patch.object(link, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.refuse_all = False
        self.handed = []
        self.lk = link.Link(self.state, "page", self.dispatch)
        self.lk.refresh(force=True)
        self.good = self.device(listed=True)
        self.revoked = self.device(listed=False)

    def dispatch(self, t, dev):
        if self.refuse_all:
            raise RuntimeError("no slot")      # the page's server refused it
        self.handed.append(dev)
        t.recv(65536)
        t.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        t.close()

    def device(self, listed):
        k = ec.generate_private_key(ec.SECP256R1())
        csr = (x509.CertificateSigningRequestBuilder()
               .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "phone")])).sign(k, hashes.SHA256()))
        dev, crt = self.keys.sign_device(self.state, csr.public_bytes(serialization.Encoding.PEM))
        if listed:
            with self.keys.editing(self.state) as s:
                s["devices"][dev] = {"name": "Pixel", "last": int(time.time())}
        kp, cp = os.path.join(self.tmp, dev + ".key"), os.path.join(self.tmp, dev + ".crt")
        with open(kp, "wb") as f:
            f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
        with open(cp, "w") as f:
            f.write(crt)
        return cp, kp

    def stream(self):
        phone, outer = tcp_pair()
        th = threading.Thread(target=self.lk.serve_stream, args=(outer,), daemon=True)
        th.start()
        return phone, th

    def ask(self, cert=None, request=b"GET / HTTP/1.1\r\n\r\n"):
        """a phone's TLS on a stream, one request, the answer read to its end"""
        phone, th = self.stream()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        if cert:
            ctx.load_cert_chain(*cert)
        got = b""
        try:
            t = ctx.wrap_socket(phone, server_hostname="hub.example.test")
            t.sendall(request)
            while True:
                c = t.recv(65536)
                if not c:
                    break
                got += c
        except (OSError, ssl.SSLError):
            pass
        phone.close()
        th.join(10)
        return got

    def leaves_nothing(self, case, n):
        settled(10 ** 6, 2)
        base, held = descriptors(), len(pumps())
        self.assertEqual(held, 0)
        for _ in range(n):
            case()
        self.assertTrue(settled(base if base is not None else 0), f"after {n}: {len(pumps())} pumps left, "
                                                                  f"descriptors {base} -> {descriptors()}")

    def test_a_pooled_stream_closed_with_no_phone(self):
        # the most common end of all: the server opens streams ahead and closes those no phone took within 60 s
        def case():
            phone, th = self.stream()
            phone.close()
            th.join(10)
        self.leaves_nothing(case, 40)

    def test_a_phone_gone_half_way_through_the_handshake(self):
        def case():
            phone, th = self.stream()
            phone.sendall(b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03")   # a ClientHello cut short
            phone.close()
            th.join(10)
        self.leaves_nothing(case, 40)

    def test_a_phone_silent_past_the_handshake_time(self):
        def case():
            phone, th = self.stream()
            th.join(10)
            phone.close()
        self.leaves_nothing(case, 2)

    def test_no_certificate_and_a_revoked_device_and_a_refused_one(self):
        self.leaves_nothing(lambda: self.assertIn(b"device_needed", self.ask()), 5)
        self.leaves_nothing(lambda: self.assertIn(b"bad_request", self.ask(request=b"POST /connect/v1/pair HTTP/1.1"
                                                                                    b"\r\nContent-Length: 3\r\n\r\nxyz")), 5)
        self.leaves_nothing(lambda: self.assertIn(b"device_revoked", self.ask(self.revoked)), 5)
        self.refuse_all = True
        self.leaves_nothing(lambda: self.ask(self.good), 5)
        self.refuse_all = False
        self.leaves_nothing(lambda: self.assertTrue(self.ask(self.good).endswith(b"ok")), 5)
        self.assertEqual(len(self.handed), 5)

    def test_a_failed_handshake_leaves_the_stream_to_the_pump(self):
        # whoever else closes the stream while the pump waits on it, the pump never learns of it (above)
        seen = []
        with mock.patch.object(link, "pump", lambda outer, inner: seen.append((outer, inner))):
            phone, outer = tcp_pair()
            link.HANDSHAKE_FOR = 0.3
            self.lk.serve_stream(outer)            # nothing moves the bytes: the handshake times out
        (stream, a), = seen
        self.assertIs(stream, outer)
        self.assertNotEqual(outer.fileno(), -1, "the stream was closed outside its pump")
        a.settimeout(2)
        self.assertEqual(a.recv(10), b"", "the pump's end of the pair has not seen the hub's end close")
        for s in (outer, a, phone):
            s.close()

    def test_no_socket_pair_to_be_had_closes_the_stream(self):
        phone, outer = tcp_pair()
        with mock.patch.object(link.socket, "socketpair", side_effect=OSError(errno.EMFILE, "Too many open files")):
            self.lk.serve_stream(outer)
        self.assertEqual(outer.fileno(), -1)
        phone.close()


if __name__ == "__main__":
    unittest.main()

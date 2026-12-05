"""Session-wide test hygiene: sockets reach loopback only (tests never touch the internet) and the SEC limiter skips its real wait (it still counts and paces on its own clock)."""
import socket, sys; from pathlib import Path; import pytest; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts")); local = lambda host: host is None or str(host) in ("localhost", "::1", "0.0.0.0") or str(host).startswith("127.")
def guard(real, host):
    if not local(host): raise socket.gaierror(f"network disabled in tests: {host}")
    return real
@pytest.fixture(autouse=True, scope="session")
def hermetic_session():
    import v345_collect; gai, connect = socket.getaddrinfo, socket.socket.connect
    with pytest.MonkeyPatch.context() as mp: mp.setattr(socket, "getaddrinfo", lambda host, *a, **k: guard(gai, host)(host, *a, **k)); mp.setattr(socket.socket, "connect", lambda self, addr: guard(connect, addr[0] if isinstance(addr, tuple) else None)(self, addr)); mp.setitem(v345_collect.SecRateLimiter.__init__.__kwdefaults__, "sleep_fn", lambda s: None); yield
def pytest_collection_finish(session): pool = __import__("concurrent.futures").futures.ThreadPoolExecutor(1); [c.prefetch(pool) for c in dict.fromkeys(i.cls for i in session.items if hasattr(getattr(i, "cls", None), "prefetch")) if not session.config.option.collectonly]

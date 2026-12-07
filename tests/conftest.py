"""Session-wide test hygiene: sockets reach loopback only (tests never touch the internet), the SEC limiter skips its real wait (it still counts and paces on its own clock), and class prefetch runs once per real session (never under --collect-only or an xdist worker) and is joined at session end."""; import ipaddress, os, socket, sys; from concurrent.futures import ThreadPoolExecutor; from pathlib import Path; import pytest; sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts")); POOL: list = []
def local(host) -> bool:
    h = str(host.decode() if isinstance(host, bytes) else host).strip("[]").split("%")[0].lower()
    try: return host is None or h in ("localhost", "0.0.0.0") or (lambda ip: (getattr(ip, "ipv4_mapped", None) or ip).is_loopback)(ipaddress.ip_address(h))
    except ValueError: return False
assert [local(h) for h in (None, "[::1]", "::ffff:127.0.0.1", b"localhost", "127.8.8.8", "example.com", "10.0.0.1", "fe80::1%3")] == [True] * 5 + [False] * 3
def guard(real, host):
    if not local(host): raise socket.gaierror(socket.EAI_NONAME, f"network disabled in tests: {host}")
    return real
checked = lambda real: lambda self, addr: guard(real, addr[0] if isinstance(addr, tuple) and addr else None)(self, addr)  # AF_UNIX paths and malformed addresses reach the real call and keep its real error
@pytest.fixture(autouse=True, scope="session")
def hermetic_session():
    import v345_collect; gai = socket.getaddrinfo
    with pytest.MonkeyPatch.context() as mp: mp.setattr(socket, "getaddrinfo", lambda host, *a, **k: guard(gai, host)(host, *a, **k)); [mp.setattr(socket.socket, n, checked(getattr(socket.socket, n))) for n in ("connect", "connect_ex")]; mp.setitem(v345_collect.SecRateLimiter.__init__.__kwdefaults__, "sleep_fn", lambda s: None); yield
def pytest_collection_finish(session):
    if session.config.option.collectonly or os.environ.get("PYTEST_XDIST_WORKER"): return
    POOL.append(ThreadPoolExecutor(2)); [c.prefetch(POOL[-1]) for c in dict.fromkeys(i.cls for i in session.items if hasattr(getattr(i, "cls", None), "prefetch"))]
def pytest_sessionfinish(session, exitstatus): [POOL.pop().shutdown(wait=True, cancel_futures=True) for _ in list(POOL)]

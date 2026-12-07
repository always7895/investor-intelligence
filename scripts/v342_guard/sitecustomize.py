import ipaddress, os, socket; ALLOWED = frozenset(("data.sec.gov", "www.sec.gov", "www.nasdaqtrader.com"))
if os.environ.get("B37_OFFLINE_NO_NETWORK") == "1":
    def _offline_refuse(*args, **kwargs): raise OSError("B37_OFFLINE_NETWORK_BLOCKED")
    socket.getaddrinfo = socket.socket.connect = socket.socket.connect_ex = _offline_refuse
_lookup, _connect, _connect_ex, _permitted = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex, set()
def _check(address):
    if not isinstance(address, tuple) or len(address) < 2: raise OSError("B34_INVALID_SOCKET")
    try: ip = ipaddress.ip_address(str(address[0]).split("%")[0])
    except ValueError: raise OSError("B34_DIRECT_HOST_REFUSED") from None
    if not ip.is_global or address[1] != 443 or (str(ip), 443) not in _permitted: raise OSError("B34_UNAPPROVED_CONNECT_REFUSED")
def _gai(host, port, *a, **k):
    if str(host or "").lower().rstrip(".") not in ALLOWED or port not in (443, "https"): raise OSError("B34_UNAPPROVED_DNS_REFUSED")
    out = []
    for row in _lookup(host, port, *a, **k):
        try: (_permitted.add((str(ip), 443)), out.append(row)) if (ip := ipaddress.ip_address(str(row[4][0]).split("%")[0])).is_global else None
        except (ValueError, TypeError, IndexError): pass
    if not out: raise OSError("B34_PUBLIC_DNS_EMPTY")
    return out
_connect_guard = lambda sock, address: (_check(address), _connect(sock, address))[-1]; _connect_ex_guard = lambda sock, address: (_check(address), _connect_ex(sock, address))[-1]; socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex = _gai, _connect_guard, _connect_ex_guard; os.environ["B33_NETWORK_GUARD_ACTIVE"] = os.environ["B34_NETWORK_GUARD_ACTIVE"] = "1"

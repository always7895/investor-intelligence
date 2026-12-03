"""V342 installed SEC-only public-source network barrier: SEC/NasdaqTrader public DNS and resolved IP/443 only."""
import ipaddress,os,socket
ALLOWED=frozenset(("data.sec.gov","www.sec.gov","www.nasdaqtrader.com"))
if os.environ.get("B37_OFFLINE_NO_NETWORK")=="1":
    # Test-only stronger barrier: replay copied byte-verified public SEC cache;
    # reject all network attempts. Never fabricate a response or refresh clock.
    def _offline_refuse(*args, **kwargs):
        raise OSError("B37_OFFLINE_NETWORK_BLOCKED")
    socket.getaddrinfo=_offline_refuse
    socket.socket.connect=_offline_refuse
    socket.socket.connect_ex=_offline_refuse
_lookup=socket.getaddrinfo
_connect=socket.socket.connect
_connect_ex=socket.socket.connect_ex
_permitted=set()
def _check(address):
    if not isinstance(address,tuple) or len(address)<2:raise OSError("B34_INVALID_SOCKET")
    try:
        ip=ipaddress.ip_address(str(address[0]).split("%")[0])
    except ValueError:raise OSError("B34_DIRECT_HOST_REFUSED") from None
    if not ip.is_global or address[1]!=443 or (str(ip),443) not in _permitted:
        raise OSError("B34_UNAPPROVED_CONNECT_REFUSED")
def _gai(host,port,*a,**k):
    if str(host or "").lower().rstrip(".") not in ALLOWED or port not in (443,"https"):
        raise OSError("B34_UNAPPROVED_DNS_REFUSED")
    out=[]
    for row in _lookup(host,port,*a,**k):
        try:
            ip=ipaddress.ip_address(str(row[4][0]).split("%")[0])
            if ip.is_global:
                _permitted.add((str(ip),443))
                out.append(row)
        except (ValueError,TypeError,IndexError):pass
    if not out:raise OSError("B34_PUBLIC_DNS_EMPTY")
    return out
def _connect_guard(sock,address):
    _check(address)
    return _connect(sock,address)
def _connect_ex_guard(sock,address):
    _check(address)
    return _connect_ex(sock,address)
socket.getaddrinfo=_gai
socket.socket.connect=_connect_guard
socket.socket.connect_ex=_connect_ex_guard
os.environ["B33_NETWORK_GUARD_ACTIVE"]="1"
os.environ["B34_NETWORK_GUARD_ACTIVE"]="1"

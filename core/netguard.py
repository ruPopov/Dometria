"""Само адреси в интернет — за всичко, което сваля страници по адрес от човек
или от чужда страница (вносът на продукти, снимките им).

Студиото (studio.<домейна>) е на публичен адрес: адрес на „продукт“ като
http://127.0.0.1:8090/… или http://192.168.100.1/ би накарал сървъра да
чете себе си или мрежата у дома. Затова:

    public_url(url)          http(s) и всеки адрес на името е публичен (не
                             loopback, частен, link-local, 169.254.169.254…)
    open_public(req, t)      urlopen, който отказва вътрешен адрес — и при
                             пренасочване, на всяка стъпка
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request


def public_url(url: str) -> bool:
    try:
        части = urllib.parse.urlparse(url)
        порт = части.port
    except ValueError:
        return False
    if части.scheme not in ("http", "https") or not части.hostname:
        return False
    try:
        адреси = {ai[4][0] for ai in socket.getaddrinfo(части.hostname, порт, proto=socket.IPPROTO_TCP)}
        return bool(адреси) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in адреси)
    except (OSError, UnicodeError, ValueError):
        return False


class _СамоНавън(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public_url(newurl):
            raise urllib.error.URLError("пренасочване към вътрешен адрес")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_отварящ = urllib.request.build_opener(_СамоНавън)


def open_public(request: urllib.request.Request | str, timeout: float):
    url = request.full_url if isinstance(request, urllib.request.Request) else request
    if not public_url(url):
        raise urllib.error.URLError("вътрешен адрес — само магазини в интернет")
    return _отварящ.open(request, timeout=timeout)

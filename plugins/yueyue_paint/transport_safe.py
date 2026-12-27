"""Bound image downloads. A provider's signed URL never goes to the DNS resolver."""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
import ipaddress
import socket
from urllib.parse import urlsplit
import httpx

FAKE = ipaddress.ip_network("198.18.0.0/15")
# Exact origins observed in authenticated generation responses. No wildcard cloud buckets.
ORIGINS = {
    "zhipu": frozenset({"maas-watermark-prod-new.cn-wlcb.ufileos.com"}),
    "modelscope": frozenset({"modelscope-studios.oss-cn-zhangjiakou.aliyuncs.com"}),
}
class PictureFailure(ValueError):
    """Safe, fixed reason code only."""
    def __init__(self, code):
        self.code = code
        super().__init__(code)

def _public(ip):
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved and
            not ip.is_loopback and not ip.is_link_local and not ip.is_unspecified and
            not getattr(ip, "ipv4_mapped", None) and not getattr(ip, "sixtofour", None)
            and not getattr(ip, "teredo", None))

def _destination(raw, source):
    try:
        if not isinstance(raw,str) or not raw or len(raw)>16384 or "\\" in raw or any(ord(x)<=32 or ord(x)==127 for x in raw):
            raise ValueError()
        p = urlsplit(raw)
        u = httpx.URL(raw)
        host = u.raw_host.decode("ascii").lower()
        if (not host or host != p.hostname or p.scheme != u.scheme or
                p.scheme not in ("http", "https") or p.username is not None or
                p.password is not None or u.userinfo or "%" in host or
                host.rstrip(".") == "localhost" or host.rstrip(".").endswith(".local")):
            raise ValueError()
        if source and (u.scheme != "https" or p.port not in (None,443) or host.endswith(".")):
            raise ValueError()
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None and (source or not _public(literal)):
            raise ValueError()
        return u,host
    except (ValueError,UnicodeError,httpx.InvalidURL):
        raise PictureFailure("unsafe_image_url") from None

async def _query(host, kind):
    typ = 1 if kind=="A" else 28
    async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=5.) as client:
        async with client.stream("GET","https://dns.alidns.com/resolve",
                                 params={"name":host,"type":kind},headers={"Accept-Encoding":"identity"}) as r:
            r.raise_for_status()
            if r.headers.get("content-encoding","identity")!="identity":
                raise ValueError()
            buf=bytearray()
            async for block in r.aiter_raw():
                if len(buf)+len(block)>65536:
                    raise ValueError()
                buf.extend(block)
    import json
    data=json.loads(buf)
    q=data["Question"]
    if (data["Status"]!=0 or data.get("TC") or q["type"]!=typ
            or q["name"].lower().rstrip(".")!=host):
        raise ValueError()
    answers=data.get("Answer") or []
    aliases={x["name"].lower().rstrip("."):x["data"].lower().rstrip(".")
             for x in answers if x["type"]==5}
    name=host
    for _ in range(12):
        if name not in aliases:
            break
        name=aliases[name]
    else:
        raise ValueError()
    out=[]
    for record in answers:
        if record["type"] in (1,28):
            ip=ipaddress.ip_address(record["data"])
            if not _public(ip):
                raise PictureFailure("unsafe_image_url")
            if (record["type"]==typ and ip.version==(4 if typ==1 else 6)
                    and record["name"].lower().rstrip(".")==name):
                out.append(ip)
    return out

async def _resolve(host, source):
    try:
        info=await asyncio.to_thread(socket.getaddrinfo,host,None)
        ips=list(dict.fromkeys(ipaddress.ip_address(a[4][0]) for a in info))
    except (OSError,ValueError,UnicodeError):
        raise PictureFailure("image_dns_failed") from None
    if not ips:
        raise PictureFailure("image_dns_failed")
    if any(ip in FAKE for ip in ips):
        if not all(ip in FAKE for ip in ips):
            raise PictureFailure("unsafe_image_url")
        if host not in ORIGINS.get(source, ()):
            raise PictureFailure("fake_ip_detected")
        try:
            async with asyncio.TaskGroup() as tasks:
                v4=tasks.create_task(_query(host,"A"))
                v6=tasks.create_task(_query(host,"AAAA"))
            ips=v4.result()+v6.result()
        except Exception:
            raise PictureFailure("image_real_dns_failed") from None
        if not ips:
            raise PictureFailure("image_real_dns_failed")
    if not all(_public(ip) for ip in ips):
        raise PictureFailure("unsafe_image_url")
    return [str(ip) for ip in ips]

@asynccontextmanager
async def _stream(request):
    # Avoid HTTPX client's informational request logging of temporary signed links.
    async with httpx.AsyncHTTPTransport(trust_env=False, retries=0) as transport:
        resp=await transport.handle_async_request(request)
        try:
            yield resp
        finally:
            await resp.aclose()

async def _get(u,host,ip,limit,source):
    # Fresh connection for every destination to prevent TLS/session reuse between hosts.
    headers={"User-Agent":"Mozilla/5.0","Host":u.netloc.decode("ascii"),"Accept-Encoding":"identity"}
    if not source and any(host==n or host.endswith("."+n) for n in ("hdslb.com","bilibili.com")):
        headers["Referer"]="https://www.bilibili.com/"
    request=httpx.Request("GET",u.copy_with(host=ip),headers=headers,
        extensions={"sni_hostname":host,"timeout":httpx.Timeout(12.).as_dict()})
    async with _stream(request) as resp:
        if resp.is_redirect and resp.headers.get("location"):
            try:
                return str(u.join(resp.headers["location"]))
            except (httpx.InvalidURL,ValueError):
                raise PictureFailure("unsafe_image_url") from None
        if resp.status_code!=200:
            raise PictureFailure("image_http_error")
        if resp.headers.get("content-encoding","identity").lower()!="identity":
            raise PictureFailure("image_encoding")
        raw=bytearray()
        async for part in resp.aiter_raw():
            if len(raw)+len(part)>limit:
                raise PictureFailure("invalid_image_size")
            raw.extend(part)
        if len(raw)<256:
            raise PictureFailure("invalid_image_size")
        return bytes(raw)

async def download(url,limit,*,source=None):
    try:
        async with asyncio.timeout(30):
            first=None
            for _ in range(5):
                u,host=_destination(url,source)
                if first is None:
                    first=host
                # Unknown CDN origins get only the normal public-address route.
                if source and first!=host:
                    raise PictureFailure("image_redirect_denied")
                ips=await _resolve(host,source)
                for index,ip in enumerate(ips[:2]):
                    try:
                        result=await _get(u,host,ip,limit,source)
                        break
                    except (httpx.ConnectError,httpx.ConnectTimeout):
                        if index or len(ips)==1:
                            raise
                if isinstance(result,bytes):
                    return result
                url=result
            raise PictureFailure("too_many_redirects")
    except (TimeoutError,httpx.TimeoutException):
        raise PictureFailure("image_download_timeout") from None
    except httpx.HTTPError:
        raise PictureFailure("image_download_failed") from None
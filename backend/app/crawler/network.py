"""URL policy and bounded, DNS-pinned HTTP transport for the site auditor."""

import gzip
import http.client
import io
import ipaddress
import re
import socket
import ssl
import time
import unicodedata
from urllib.parse import quote, unquote, unquote_plus, urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, Field

PRODUCT = "PromereSEO"
USER_AGENT = "PromereSEO/1.0 (technical site audit)"
PERCENT = re.compile(r"%[0-9A-Fa-f]{2}")
UNRESERVED = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
TRACKING = {"gclid","fbclid","msclkid","sid","sessionid","phpsessid","jsessionid"}
TRAPS = {"calendar","add-to-cart","wc-ajax","replytocom","preview","action"}
REDIRECTS = {301,302,303,307,308}


class CrawlConfig(BaseModel):
    start_urls: list[str] = Field(default_factory=list,max_length=20)
    allowed_hosts: list[str] = Field(default_factory=list,max_length=20)
    include: list[str] = Field(default_factory=list,max_length=30)
    exclude: list[str] = Field(default_factory=list,max_length=30)
    preserve_query: bool = True
    obey_robots: bool = True
    sitemaps: bool = True
    sitemap_only: bool = False
    links: bool = True
    search_console: bool = False
    verify_images: bool = False
    max_depth: int = Field(8,ge=0,le=30)
    max_urls: int = Field(2000,ge=1,le=10000)
    max_seconds: int = Field(3600,ge=10,le=14400)
    concurrency: int = Field(2,ge=1,le=4)
    requests_per_second: float = Field(1,gt=0,le=2)
    connect_timeout: float = Field(5,ge=1,le=15)
    timeout: float = Field(15,ge=1,le=60)
    max_bytes: int = Field(5_000_000,ge=10000,le=5_000_000)
    retries: int = Field(1,ge=0,le=3)
    max_redirects: int = Field(8,ge=1,le=12)
    max_sitemaps: int = Field(12,ge=1,le=40)
    title_min: int = Field(15,ge=0,le=120)
    title_max: int = Field(65,ge=1,le=250)
    description_min: int = Field(55,ge=0,le=200)
    description_max: int = Field(165,ge=1,le=400)
    thin_words: int = Field(100,ge=0,le=1000)
    deep_level: int = Field(4,ge=1,le=20)
    weak_links: int = Field(2,ge=0,le=20)
    rule_exceptions: dict[str, list[str]] = Field(default_factory=dict,max_length=100)
    disabled_rules: list[str] = Field(default_factory=list,max_length=70)
    user_agent_label: str = Field("",max_length=80,pattern=r"^[A-Za-z0-9 ._@/+()\-]*$")


class CrawlBlocked(ValueError):
    pass


def host_name(value):
    try:
        host = value.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError as error:
        raise CrawlBlocked("Invalid hostname.") from error
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?",host) or ".." in host or "." not in host or len(host)>253:
        raise CrawlBlocked("Use a public DNS hostname.")
    return host


def canonical_percent(value):
    return PERCENT.sub(lambda match: chr(int(match[0][1:],16)) if chr(int(match[0][1:],16)) in UNRESERVED else match[0].upper(),value)


def normalize(value, base=None, preserve_query=True, strip_tracking=True):
    if not value or len(value)>4096 or any(unicodedata.category(char) in {"Cc","Cf"} for char in value) or "\\" in value:
        raise CrawlBlocked("Invalid URL.")
    value=value.strip()
    try:
        parts=urlsplit(urljoin(base,value) if base else value)
        port=parts.port
        if parts.scheme not in {"http","https"} or not parts.hostname or parts.username is not None or parts.password is not None:
            raise CrawlBlocked("Only public HTTP(S) URLs without credentials are permitted.")
        if port is not None and port!=(443 if parts.scheme=="https" else 80):
            raise CrawlBlocked("Nonstandard ports are outside the crawl policy.")
        host=host_name(parts.hostname)
    except ValueError as exc:
        if isinstance(exc,CrawlBlocked):
            raise
        raise CrawlBlocked("Invalid URL.") from exc
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise CrawlBlocked("IP literals are outside the crawl policy.")
    path=canonical_percent(quote(parts.path or "/",safe="/:@!$&'()*+,;=-._~%"))
    if any(part in {".",".."} for part in path.split("/")):
        raise CrawlBlocked("Ambiguous dot segments are outside the crawl policy.")
    fields=parts.query.split("&") if parts.query else []
    keys=[unquote_plus(field.split("=",1)[0]).casefold() for field in fields]
    if strip_tracking and (any(key in TRAPS for key in keys) or len(fields)>8 or len(parts.query)>600):
        raise CrawlBlocked("Potential dynamic crawl trap.")
    query="&".join(field for key,field in zip(keys,fields) if key not in TRACKING and not key.startswith("utm_")) if preserve_query else ""
    query=canonical_percent(quote(query,safe=":/?@!$&'()*+,;=-._~%"))
    if preserve_query and not strip_tracking:
        query=quote(parts.query,safe=":/?@!$&'()*+,;=-._~%")
    return urlunsplit((parts.scheme,host,path,query,""))


def in_scope(url, hosts):
    host=urlsplit(url).hostname or ""
    return any(host==allowed or allowed.startswith("*.") and host.endswith(allowed[1:]) for allowed in hosts)


def exclusion(url, config, depth):
    path=unquote(urlsplit(url).path).casefold()
    if not in_scope(url,config.allowed_hosts):
        return "Outside configured host scope"
    if depth>config.max_depth:
        return "Depth limit"
    blocked=("/wp-admin","/wp-login","/cdn-cgi/","/wp-json/","/xmlrpc.php","/checkout","/cart","/my-account",
             "/sepet","/odeme","/hesabim","/logout","/login","/search/","/calendar/")
    if any(path.startswith(item) or item.endswith("/") and item in path for item in blocked):
        return "Administrative, transactional, or generated path"
    if re.search(r"/(?:page|sayfa)/([0-9]{3,})(?:/|$)",path):
        return "Pagination limit"
    if config.include and not any(pattern in url for pattern in config.include):
        return "Outside inclusion patterns"
    if any(pattern in url for pattern in config.exclude):
        return "Excluded by URL pattern"
    return None


def public_addresses(host,port,resolver=None):
    resolver=resolver or socket.getaddrinfo
    answers=resolver(host,port,type=socket.SOCK_STREAM)
    addresses=list(dict.fromkeys(item[4][0] for item in answers))
    if not addresses:
        raise CrawlBlocked("DNS returned no usable address.")
    for address in addresses:
        ip=ipaddress.ip_address(address)
        transitional=ip.version==6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or
                                        ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network("64:ff9b:1::/48"))
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or transitional:
            raise CrawlBlocked("DNS returned a non-public or transitional address.")
    return addresses


class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, port, address, timeout, secure, connect_timeout=None):
        super().__init__(host,port,timeout=timeout)
        self.address=address
        self.secure=secure
        self.connect_timeout=connect_timeout or timeout

    def connect(self):
        # Connect directly to the validated address without a second name lookup.
        address=ipaddress.ip_address(self.address)
        sock=socket.socket(socket.AF_INET6 if address.version==6 else socket.AF_INET,socket.SOCK_STREAM)
        try:
            sock.settimeout(self.connect_timeout)
            sock.connect((self.address,self.port))
            if self.secure:
                sock=ssl.create_default_context().wrap_socket(sock,server_hostname=self.host)
            sock.settimeout(self.timeout)
            self.sock=sock
        except BaseException:
            sock.close()
            raise


def inflate(payload,limit):
    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
        expanded=stream.read(limit+1)
    if len(expanded)>limit:
        raise CrawlBlocked("Decompressed response exceeded the size limit.")
    return expanded


def http_get(url,config,limit=None):
    parts=urlsplit(url)
    port=443 if parts.scheme=="https" else 80
    if not in_scope(url,config.allowed_hosts):
        raise CrawlBlocked("Request destination is outside the configured hosts.")
    addresses=public_addresses(parts.hostname,port)
    maximum=min(config.max_bytes,limit or config.max_bytes)
    started=time.monotonic()
    response=None
    for address in addresses[:2]:
        conn=PinnedHTTP(parts.hostname,port,address,config.timeout,parts.scheme=="https",config.connect_timeout)
        try:
            conn.request("GET",urlunsplit(("", "", parts.path,parts.query,"")),headers={
                "Accept-Encoding":"identity","Connection":"close",
                "User-Agent":USER_AGENT+(" "+config.user_agent_label if config.user_agent_label else ""),
            })
            response=conn.getresponse()
        except (OSError,http.client.HTTPException):
            conn.close()
            continue
        try:
            # Persist useful response headers while excluding cookie and credential headers.
            headers={}
            for key,value in response.getheaders():
                key=key.lower()
                if key not in {"set-cookie","authorization","proxy-authenticate","www-authenticate","authentication-info"}:
                    headers[key]=(headers[key]+", "+value if key in headers else value)[:5000]
            data=bytearray()
            if response.status not in REDIRECTS:
                declared=headers.get("content-length","")
                if declared.isdigit() and int(declared)>maximum:
                    raise CrawlBlocked("Response exceeded the size limit.")
                while True:
                    if time.monotonic()-started>config.timeout:
                        raise TimeoutError("Response deadline exceeded.")
                    chunk=response.read1(min(65536,maximum-len(data)+1))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data)>maximum:
                        raise CrawlBlocked("Response exceeded the size limit.")
            wire_size=len(data)
            encoding=headers.get("content-encoding","identity").strip().lower()
            if data and encoding=="gzip":
                data=inflate(data,maximum)
            elif data and encoding not in {"","identity"}:
                raise CrawlBlocked("Unsupported response content encoding.")
            return response.status,headers,bytes(data),round((time.monotonic()-started)*1000,1),wire_size
        finally:
            conn.close()
    raise OSError("Connection to the public host failed.")

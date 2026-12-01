"""Bounded raw HTML and sitemap evidence extraction."""

from collections import defaultdict
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin
import xml.etree.ElementTree as ET

from app.crawler.network import CrawlBlocked, canonical_percent, inflate, normalize


def clean(values, maximum=5000):
    return " ".join(" ".join(values).split())[:maximum]


class PageParser(HTMLParser):
    VOID={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.base=None
        self.title=None
        self.headings=[]
        self.meta=defaultdict(list)
        self.lang=""
        self.canonical=[]
        self.hreflang=[]
        self.links=[]
        self.images=[]
        self.resources=[]
        self.structured=[]
        self.main=[]
        self.intro=[]
        self.hidden=[]
        self.schema_types=set()
        self.body=[]
        self.main_size=0
        self.body_size=0
        self.buffers=[]

    def handle_starttag(self,tag,attrs):
        parts={key:(value or "")[:4096] for key,value in attrs}
        if tag=="html":
            self.lang=parts.get("lang","")[:80]
        if tag=="base" and self.base is None and parts.get("href"):
            self.base=parts["href"]
        if tag=="meta":
            key=(parts.get("name") or parts.get("property","")).lower()
            if key and len(self.meta)<60 and len(self.meta[key])<10:
                self.meta[key].append(parts.get("content",""))
        if tag=="link" and parts.get("href"):
            rel=parts.get("rel","").lower().split()
            if "canonical" in rel and len(self.canonical)<20:
                self.canonical.append(parts["href"])
            if "alternate" in rel and parts.get("hreflang") and len(self.hreflang)<200:
                self.hreflang.append({"lang":parts["hreflang"],"url":parts["href"]})
            if "stylesheet" in rel and len(self.resources)<100:
                self.resources.append({"kind":"stylesheet","url":parts["href"]})
        if tag=="script" and parts.get("src") and len(self.resources)<100:
            self.resources.append({"kind":"script","url":parts["src"]})
        if tag=="img" and parts.get("src") and len(self.images)<300:
            self.images.append({"url":parts["src"],"alt":parts.get("alt")})
        if tag not in self.VOID and len(self.stack)<200:
            self.stack.append(tag)
            marker=" ".join(parts.get(key,"") for key in ("id","class","role")).lower()
            if "hidden" in parts or parts.get("aria-hidden")=="true" or re.search(r"cookie|consent|sidebar|newsletter|announcement-bar|promo-banner",marker):
                self.hidden.append(len(self.stack))
            if (tag in {"title","h1","h2","h3","h4","h5","h6"} or tag=="a" and parts.get("href")
                or tag=="p" and not self.hidden and any(item in self.stack for item in ("main","article"))
                or tag=="script" and parts.get("type","").lower()=="application/ld+json") and len(self.buffers)<20:
                self.buffers.append([tag,parts,[],next((item for item in reversed(self.stack) if item in {"nav","main","article","header","footer","aside"}),"")])

    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        self.handle_endtag(tag)

    def handle_endtag(self,tag):
        if tag in self.stack:
            offset=len(self.stack)-1-self.stack[::-1].index(tag)
            del self.stack[offset:]
            self.hidden=[depth for depth in self.hidden if depth<=offset]
        for index in range(len(self.buffers)-1,-1,-1):
            buffered,parts,text,location=self.buffers[index]
            if buffered!=tag:
                continue
            self.buffers.pop(index)
            if tag=="title" and self.title is None:
                self.title=clean(text)
            elif tag in {"h1","h2","h3","h4","h5","h6"} and len(self.headings)<200:
                self.headings.append({"level":int(tag[1]),"text":clean(text,1000)})
            elif tag=="a" and len(self.links)<800:
                self.links.append({"url":parts["href"],"anchor":clean(text,500),"rel":parts.get("rel","").lower().split(),"location":location})
            elif tag=="p" and len(self.intro)<4:
                paragraph=clean(text,1000)
                if paragraph:
                    self.intro.append(paragraph)
            elif tag=="script" and len(self.structured)<20:
                payload="".join(text)
                try:
                    data=json.loads(payload)
                    frontier=[data]
                    for _ in range(300):
                        if not frontier:
                            break
                        item=frontier.pop()
                        if isinstance(item,dict):
                            kinds=item.get("@type",[])
                            self.schema_types.update(str(kind)[:120] for kind in ([kinds] if isinstance(kinds,str) else kinds if isinstance(kinds,list) else []))
                            frontier.extend(item.values())
                        elif isinstance(item,list):
                            frontier.extend(item)
                    self.structured.append({"valid":True,"json":payload[:12000],"truncated":len(payload)>12000})
                except (ValueError,RecursionError):
                    self.structured.append({"valid":False,"sample":payload[:500]})
            break

    def handle_data(self,text):
        for tag,_,values,_ in self.buffers:
            if self.hidden and tag not in {"script","title"}:
                continue
            limit=65000 if tag=="script" else 6000
            if len(values)<200 and sum(map(len,values))<limit:
                values.append(text[:limit])
        if self.hidden or not self.stack or any(tag in self.stack for tag in ("head","script","style","noscript","nav","footer","header","aside","form","template")):
            return
        if self.body_size<65000:
            self.body.append(text[:65000-self.body_size]);self.body_size+=len(text)
        if ("main" in self.stack or "article" in self.stack) and self.main_size<65000:
            self.main.append(text[:65000-self.main_size]);self.main_size+=len(text)


def extract(body,url,headers):
    parser=PageParser()
    charset=re.search(r"charset\s*=\s*([\w-]+)",headers.get("content-type",""),re.I)
    if not charset:
        charset=re.search(r"<meta[^>]+charset\s*=\s*[\"']?([\w-]+)",body[:4096].decode("ascii","ignore"),re.I)
    try:
        text=body.decode(charset[1] if charset else "utf-8-sig","replace")
    except LookupError:
        text=body.decode("utf-8","replace")
    parser.feed(text)
    parser.close()
    base=urljoin(url,parser.base) if parser.base else url
    def absolute(value):
        try:
            return normalize(value,base)
        except CrawlBlocked:
            return None
    for rows in (parser.links,parser.images,parser.resources,parser.hreflang):
        for row in rows:
            row["original"]=row["url"]
            row["url"]=absolute(row["url"])
    content=clean(parser.main or parser.body,65000)
    fingerprint=sha256(content.casefold().encode()).hexdigest() if content else None
    return {"title":parser.title,"description":next(iter(parser.meta["description"]),None),
            "heading":parser.headings,"language":parser.lang,"canonical":[absolute(value) for value in parser.canonical],
            "robots":parser.meta["robots"],"named_robots":parser.meta["googlebot"],"x_robots":headers.get("x-robots-tag",""),
            "hreflang":parser.hreflang,"social":{key:value for key,value in parser.meta.items() if key.startswith(("og:","twitter:"))},
            "jsonld":parser.structured,"images":parser.images,"links":parser.links,"resources":parser.resources,
            "text":content,"words":len(content.split()),"fingerprint":fingerprint,"content_hash":sha256(body).hexdigest(),
            "intro":parser.intro,"schema_types":sorted(parser.schema_types)[:40], "extractor":2,
            "extraction":"main landmarks" if parser.main else "body fallback",
            "truncated":(parser.main_size if parser.main else parser.body_size)>65000}


def sitemap(body,limit=2_000_000):
    if body.startswith(b"\x1f\x8b"):
        body=inflate(body,limit)
    folded=body.replace(b"\x00",b"").lower()
    if len(body)>limit or b"<!doctype" in folded or b"<!entity" in folded:
        raise CrawlBlocked("Sitemap exceeds the XML safety policy.")
    try:
        tree=ET.fromstring(body)
    except ET.ParseError as exc:
        raise CrawlBlocked("Malformed sitemap XML.") from exc
    tag=lambda child:child.tag.rsplit("}",1)[-1]
    kind=tag(tree)
    if kind not in {"sitemapindex","urlset"}:
        raise CrawlBlocked("Unrecognized sitemap document.")
    rows=[]
    for item in tree:
        if tag(item)!=("sitemap" if kind=="sitemapindex" else "url"):
            continue
        fields={tag(field):(field.text or "").strip() for field in item}
        if fields.get("loc"):
            rows.append({"url":fields["loc"],"lastmod":fields.get("lastmod")})
        if len(rows)>10000:
            raise CrawlBlocked("Sitemap exceeds the entry limit.")
    return kind,rows


def robots_rules(text, product):
    groups=[]
    agents, rules=[],[]
    sitemaps=[]
    for line in text.splitlines():
        name,sep,value=line.split("#",1)[0].partition(":")
        if not sep:
            continue
        name,value=name.strip().lower(),value.strip()
        if name=="sitemap" and value and len(sitemaps)<40:
            sitemaps.append(value)
        elif name=="user-agent":
            if rules:
                groups.append((agents,rules));agents,rules=[],[]
            agents.append(value.lower())
        elif name in {"allow","disallow"} and agents:
            # Empty rules delimit groups without blocking a path.
            rules.append((name=="allow",canonical_percent(value)))
    groups.append((agents,rules))
    exact=[rule for names,rules in groups if product.lower() in names for rule in rules]
    fallback=[rule for names,rules in groups if "*" in names for rule in rules]
    return exact if any(product.lower() in names for names,_ in groups) else fallback,sitemaps


def robots_allowed(url_path,rules):
    choices=[]
    for allow,pattern in rules:
        if not pattern or not pattern.startswith("/"):
            continue
        terminal=pattern.endswith("$")
        value=pattern[:-1] if terminal else pattern
        path=canonical_percent(url_path)
        parts=value.split("*")
        # Match ordered literal segments in linear space, keeping wildcard patterns bounded.
        if not path.startswith(parts[0]):
            continue
        offset=len(parts[0])
        if len(parts)==1:
            if terminal and path!=value:
                continue
        else:
            for segment in parts[1:-1]:
                index=path.find(segment,offset)
                if index<0:
                    break
                offset=index+len(segment)
            else:
                last=parts[-1]
                if (not terminal and path.find(last,offset)>=0) or (terminal and path.endswith(last) and len(path)-len(last)>=offset):
                    choices.append((len(value),allow))
            continue
        choices.append((len(value),allow))
    return max(choices,default=(0,True))[1]

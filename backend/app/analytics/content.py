"""Local multilingual content evidence and sparse similarity calculations."""

from collections import Counter, defaultdict
from hashlib import sha256
from math import log, sqrt
import re
import unicodedata
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field


class TypeThreshold(BaseModel):
    minimum_impressions: int = Field(20, ge=1)
    relevance: float = Field(.40, ge=.05, le=1)


class ContentConfig(BaseModel):
    similarity: float = Field(.72, ge=.1, le=1)
    min_impressions: int = Field(20, ge=1)
    alignment_threshold: float = Field(.40, ge=.05, le=1)
    thresholds_by_type: dict[str, TypeThreshold] = Field(default_factory=dict, max_length=40)
    page_types: dict[str, str] = Field(default_factory=dict, max_length=50)
    classified_urls: dict[str, str] = Field(default_factory=dict, max_length=2000)
    retention_days: int = Field(0, ge=0, le=3650)


STOP = set("with that this from there have about will your their were için olan veya olarak kadar daha ile bir the and for you are".split())
TURKISH_CASE = str.maketrans({"I": "ı", "İ": "i"})
PATH_TYPES = (
    ("/insights/", "Insights article"), ("/blog/", "Blog article"), ("/blogs/", "Blog article"),
    ("/product-category/", "Product category"), ("/urun-kategori/", "Product category"),
    ("/product/", "Product page"), ("/urun/", "Product page"),
    ("/services/", "Service page"), ("/hizmet", "Service page"),
    ("kurumsal", "Corporate training page"), ("corporate", "Corporate training page"),
    ("placement", "Assessment page"), ("seviye-tespit", "Assessment page"),
    ("course", "Language course landing page"), ("kurs", "Language course landing page"),
    ("contact", "Contact page"), ("iletisim", "Contact page"), ("iletişim", "Contact page"),
    ("privacy", "Legal or policy page"), ("cookies", "Legal or policy page"), ("gizlilik", "Legal or policy page"),
    ("/tag/", "Archive"), ("/category/", "Archive"),
)


def normalized(text, language=""):
    text = unicodedata.normalize("NFC", text)
    if language.lower().startswith("tr"):
        text = text.translate(TURKISH_CASE)
    return text.casefold()


def tokens(text, language=""):
    return [term for term in re.findall(r"[^\W\d_]+", normalized(text, language))
            if len(term) >= 2 and term not in STOP]


def page_type(url, html, config):
    if url in config.classified_urls:
        return config.classified_urls[url]
    path = unquote(urlsplit(url).path).casefold()
    for marker, name in config.page_types.items():
        if marker.casefold() in path:
            return name
    if not path.strip("/") or path.strip("/") in {"en", "tr"}:
        return "Homepage"
    types = set(html.get("schema_types") or ())
    if "Product" in types:
        return "Product page"
    for marker, label in PATH_TYPES:
        if marker in path:
            if path.rstrip("/").endswith(marker.rstrip("/")) and label.endswith("article"):
                return "Archive"
            return label
    if types & {"Article", "BlogPosting", "NewsArticle"}:
        return "Blog article"
    return "Other"


def relevance(query, page, inbound=()):
    lang = page.get("language", "")
    query_tokens = set(tokens(query, lang))
    fields = {
        "title": page.get("title") or "", "description": page.get("description") or "",
        "h1": " ".join(item["text"] for item in page.get("heading", []) if item["level"] == 1),
        "headings": " ".join(item["text"] for item in page.get("heading", []) if item["level"] > 1),
        "body": page.get("text") or "", "url": unquote(urlsplit(page["url"]).path), "anchors": " ".join(inbound),
    }
    weights = {"title":.20,"description":.08,"h1":.19,"headings":.12,"body":.29,"url":.05,"anchors":.07}
    evidence = {}
    for field, value in fields.items():
        features = set(tokens(value, lang))
        exact = query_tokens & features
        # Prefix matching gives limited credit for inflected words without conflating I and ı.
        variant = {term for term in query_tokens-exact if len(term) >= 5 and any(
            len(part) >= 5 and min(len(term),len(part)) >= max(len(term),len(part))-3
            and (part.startswith(term) or term.startswith(part)) for part in features)}
        score = (len(exact) + .5 * len(variant)) / len(query_tokens) if query_tokens else 0
        evidence[field] = {"score":round(score,3), "exact":sorted(exact), "variant":sorted(variant)}
    return {"score":round(sum(weights[field]*data["score"] for field,data in evidence.items()),3),
            "components":evidence}


def similarities(pages, threshold, max_pairs=1000):
    corpus = {}
    frequencies = Counter()
    for url, page in pages.items():
        lang = page.get("language","").lower().split("-")[0]
        terms = Counter(tokens(page.get("text",""),lang))
        terms = dict(terms.most_common(350))
        corpus[url] = (lang,terms)
        frequencies.update((lang,word) for word in terms)
    inverted = defaultdict(list)
    vectors = {}
    for url,(lang,counts) in corpus.items():
        vector={word:(1+log(count))*log(1+(len(corpus)/frequencies[lang,word])) for word,count in counts.items()}
        norm=sqrt(sum(weight**2 for weight in vector.values())) or 1
        vectors[url]={word:weight/norm for word,weight in vector.items()}
        for word in vector:
            inverted[lang,word].append(url)
    fingerprints=defaultdict(list)
    title_index=defaultdict(list)
    heading_index=defaultdict(list)
    found={}
    def record(a,b,score,kind,component="content"):
        if a==b:
            return
        a,b=sorted((a,b))
        row=found.setdefault((a,b),{"a":a,"b":b,"similarity":0,"kinds":[]})
        row["similarity"]=max(row["similarity"],round(score,4))
        key=component+"_similarity"
        row[key]=max(row.get(key,0),round(score,4))
        if kind not in row["kinds"]:
            row["kinds"].append(kind)
    for url,(lang,counts) in corpus.items():
        page=pages[url]
        body=normalized(page.get("text",""),lang)
        if len(tokens(body,lang)) >= 15:
            fingerprints[lang,sha256(body.encode()).hexdigest()].append(url)
        title=tuple(tokens(page.get("title") or "",lang))
        if len(title)>=3:
            title_index[lang,title].append(url)
        heading=tuple(tokens(" ".join(item["text"] for item in page.get("heading",[]) if item["level"]==1),lang))
        if len(heading)>=3:
            heading_index[lang,heading].append(url)
        candidates=Counter()
        for word in sorted(counts,key=lambda term:(len(inverted[lang,term]),term))[:60]:
            posting=inverted[lang,word]
            if len(posting)>80:
                continue
            candidates.update(other for other in posting if other!=url)
        for other,hits in candidates.most_common(16):
            if hits<3:
                continue
            score=sum(weight*vectors[other].get(word,0) for word,weight in vectors[url].items())
            if score>=threshold:
                template=page.get("page_type")==pages[other].get("page_type")=="Product page"
                record(url,other,score,"Product-template overlap" if template else "Similar main content")
    for component, index in (("title",title_index),("heading",heading_index)):
        named={}
        postings=defaultdict(list)
        for (lang,value),urls in index.items():
            for url in urls:
                words=set(value)
                named[url]=(lang,words)
                for word in words:
                    postings[lang,word].append(url)
        for url,(lang,words) in named.items():
            candidates=Counter(other for word in words if len(postings[lang,word])<=40
                               for other in postings[lang,word] if other>url)
            for other,hits in candidates.most_common(10):
                score=hits/len(words|named[other][1])
                if .7<=score<1:
                    record(url,other,score,"Similar "+component,component)
    for buckets,kind,component in ((fingerprints,"Exact main content","content"),
        (title_index,"Identical normalized title","title"),(heading_index,"Identical normalized H1","heading")):
        for urls in buckets.values():
            for left,right in zip(urls,urls[1:]):
                record(left,right,1,kind,component)
    return sorted(found.values(),key=lambda row:(-row["similarity"],row["a"],row["b"]))[:max_pairs]

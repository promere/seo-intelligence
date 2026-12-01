"""Sparse Turkish/English TF-IDF similarity clusters without external dependencies."""

from collections import Counter, defaultdict
from hashlib import blake2b
from math import log, sqrt
import re
import unicodedata

from pydantic import BaseModel, Field

from app.analytics.keywords import normalize

STOPWORDS = ("and","or","the","in","of","a","an","ve","veya","ile","bir","için")
PROTECTED = {"course","private","online","corporate","price","beginner","advanced","kurs","kursu","özel","kurumsal","fiyat","başlangıç","ileri"}


class ClusterConfig(BaseModel):
    minimum_similarity: float = Field(.39,ge=.1,le=.95)
    minimum_members: int = Field(2,ge=2,le=15)
    maximum_queries: int = Field(3500,ge=10,le=6000)
    minimum_impressions: int = Field(3,ge=1)
    max_postings: int = Field(70,ge=10,le=150)
    max_neighbors: int = Field(4,ge=1,le=10)
    word_weight: float = Field(1,gt=0,le=4)
    char_weight: float = Field(.55,gt=0,le=4)
    identity_overlap: float = Field(.3,gt=0,le=1)
    stopwords: list[str] = Field(default_factory=lambda:list(STOPWORDS),max_length=100)
    scheduled_rebuild_days: int = Field(0, ge=0, le=90)
    scheduled_window_days: int = Field(28, ge=7, le=183)
    content_impressions: int = Field(200,ge=1)
    weak_ctr: float = Field(.015,gt=0,le=1)
    weak_position: float = Field(12,ge=1)
    fragmentation_limit: float = Field(.55,gt=0,le=1)
    growth_fraction: float = Field(.25,gt=0,le=3)
    content_weight_volume: float = Field(25,ge=0,le=100)
    content_weight_growth: float = Field(20,ge=0,le=100)
    content_weight_position: float = Field(15,ge=0,le=100)
    content_weight_fragmentation: float = Field(15,ge=0,le=100)
    content_weight_importance: float = Field(15,ge=0,le=100)
    content_weight_reliable_ctr_gap: float = Field(10,ge=0,le=100)


def tokens(query, language, stopwords):
    base=unicodedata.normalize("NFKC",query)
    base=base.casefold() if language=="en" else normalize(base)
    return [word for word in re.findall(r"[^\W_]+",base) if word in PROTECTED or word not in stopwords]


def features(words):
    counts=Counter("w:"+word for word in words)
    counts.update("b:"+a+" "+b for a,b in zip(words,words[1:]))
    for token in words:
        bounded="^"+token+"$"
        counts.update(f"c{width}:"+bounded[start:start+width] for width in (3,4)
                      for start in range(len(bounded)-width+1))
    return counts


def vectors(corpus,cfg):
    frequencies=Counter()
    for document in corpus:
        frequencies.update(document.keys())
    output=[]
    for document in corpus:
        weighted={token:(1+log(count))*(log((1+len(corpus))/(1+frequencies[token]))+1)
                  *(cfg.char_weight if token.startswith("c") else cfg.word_weight) for token,count in document.items()
                  if 2<=frequencies[token]<=cfg.max_postings}
        norm=sqrt(sum(value*value for value in weighted.values()))
        output.append({token:value/norm for token,value in weighted.items()} if norm else {})
    return output


def projection(vector):
    axes=[0.0,0.0]
    for feature,weight in vector.items():
        hashed=blake2b(feature.encode(),digest_size=2,person=b"SEO topics").digest()
        axes[0]+=weight*(1 if hashed[0]%2 else -1)
        axes[1]+=weight*(1 if hashed[1]%2 else -1)
    return [round(value,5) for value in axes]


def cluster(queries,cfg,excluded=frozenset()):
    """Mutual cosine-neighbor components, with bounded postings and no dense matrix."""
    data=sorted(queries,key=lambda item:(-item["impressions"],item["query"]))[:cfg.maximum_queries]
    stop=set(cfg.stopwords)|{normalize(word) for word in cfg.stopwords}
    words=[tokens(item["query"],item["language"],stop) for item in data]
    sparse=vectors([features(text) for text in words],cfg)
    postings=defaultdict(list)
    for index,vector in enumerate(sparse):
        if data[index]["query"] in excluded:
            continue
        for key,value in vector.items():
            postings[key].append((index,value))
    neighbors=[]
    for index,vector in enumerate(sparse):
        if data[index]["query"] in excluded:
            neighbors.append(set())
            continue
        scores=defaultdict(float)
        for key,value in vector.items():
            for neighbor,other in postings[key]:
                if neighbor!=index and data[index]["language"]==data[neighbor]["language"]:
                    scores[neighbor]+=value*other
        neighbors.append({i for i,value in sorted(scores.items(),key=lambda item:(-item[1],item[0]))[:cfg.max_neighbors]
                          if value>=cfg.minimum_similarity})
    roots=list(range(len(data)))
    def find(index):
        while roots[index]!=index:
            roots[index]=roots[roots[index]]
            index=roots[index]
        return index
    for index,near in enumerate(neighbors):
        for neighbor in sorted(near):
            if index in neighbors[neighbor]:
                a,b=find(index),find(neighbor)
                roots[max(a,b)]=min(a,b)
    components=defaultdict(list)
    for index in range(len(data)):
        if data[index]["query"] not in excluded:
            components[find(index)].append(index)
    topics=[]
    for indices in components.values():
        if len(indices)<cfg.minimum_members:
            continue
        counts=Counter(word for index in indices for word in set(words[index]))
        representative=max(indices,key=lambda i:(sum(counts[word] for word in words[i]),data[i]["impressions"],-i))
        topics.append({"name":data[representative]["query"][:150],"members":[data[i]["query"] for i in indices],
                       "terms":[word for word,_ in sorted(counts.items(),key=lambda item:(-item[1],item[0]))[:8]]})
    return topics,[{"query":item["query"],"xy":projection(sparse[index]),"language":item["language"],
                    "impressions":item["impressions"]} for index,item in enumerate(data)]


def match_identity(proposed,previous,threshold):
    best,count=None,0.0
    proposed=set(proposed)
    for item in previous:
        members=set(item.automatic)
        overlap=len(proposed&members)/len(proposed|members) if members or proposed else 0
        if overlap>count:
            best,count=item,overlap
    return best if count>=threshold else None


def content_evidence(values,relative,new,shares,importance,stable,config,peer_gap=None):
    if (values["impressions"] or 0)<config.content_impressions:
        return None
    checks=[]
    if relative is not None and relative>=config.growth_fraction and new and stable:
        checks.append("Emerging topic with sustained visibility growth")
    if ((values["ctr"] or 0)<config.weak_ctr or (values["position"] or 0)>=config.weak_position) and values["ctr"] is not None:
        checks.append("Review underperforming topic observations")
    if len(shares)>1 and max(shares)<config.fragmentation_limit:
        checks.append("Review fragmented landing pages and whether a dedicated page is appropriate")
    elif shares and (new or peer_gap):
        checks.append("Investigate expanding the leading landing page")
    if importance>=4 and (stable or peer_gap):
        checks.append("Review the topic against recorded business priorities")
    if not checks:
        return None
    factors={"volume":min(1,.4*(values["impressions"]/config.content_impressions)),
        "growth":min(1,max(0,relative or 0)*1.5) if stable else 0,
        "position":min(1,max(0,(values["position"] or 0)-4)/15),
        "fragmentation":1-max(shares) if len(shares)>1 else 0,
        "importance":importance/5,"reliable_ctr_gap":min(1,(peer_gap or 0)*20)}
    weights={key:getattr(config,"content_weight_"+key) for key in factors}
    scale=100/(sum(weights.values()) or 100)
    components={key:round(value*weights[key]*scale,3) for key,value in factors.items()}
    return {"score":round(sum(components.values()),2),"components":components,"findings":checks}

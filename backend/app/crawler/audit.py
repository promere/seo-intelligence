"""Technical evidence and sparse internal link graph calculations."""

from collections import Counter, defaultdict, deque
from hashlib import sha256
import re
from urllib.parse import urlsplit
from time import perf_counter

from app.crawler.network import in_scope


def indexability(row):
    data=row["evidence"]
    http=data.get("status")
    html=data.get("html")
    if row["state"]=="robots":
        return "Robots-blocked"
    if data.get("redirects"):
        return "Redirected"
    if http is not None and http>=400:
        return "HTTP error"
    if not http or not 200<=http<300:
        return "Unknown"
    if html is None:
        return "Non-HTML"
    header_directives=[]
    agent=None
    for value in html["x_robots"].lower().split(","):
        directive=value.strip()
        match=re.match(r"([a-z][a-z0-9_-]*):\s*(.*)",directive)
        if match and match[1] not in {"unavailable_after","max-snippet","max-video-preview","max-image-preview"}:
            agent,directive=match.groups()
        if agent in (None,"googlebot"):
            header_directives.append(directive)
    directives=" ".join([*html["robots"],*html["named_robots"],*header_directives]).lower()
    if re.search(r"(?:^|[\s,:])(?:noindex|none)(?:$|[\s,])",directives):
        return "Noindex"
    canonicals=set(html["canonical"])
    if len(canonicals)>1 or None in canonicals:
        return "Unknown"
    if canonicals and row["url"] not in canonicals:
        return "Canonicalized"
    return "Technically indexable"


def pagerank(graph, iterations=30):
    if not graph:
        return {}
    count=len(graph)
    scores=dict.fromkeys(graph,1/count)
    for _ in range(iterations):
        dangling=sum(scores[node] for node,edges in graph.items() if not edges)
        next_scores=dict.fromkeys(graph,(.15+.85*dangling)/count)
        for node,edges in graph.items():
            if edges:
                share=.85*scores[node]/len(edges)
                for target in edges:
                    next_scores[target]+=share
        scores=next_scores
    return scores


def architecture(rows,seeds,config):
    destinations={row["url"]:row for row in rows}
    html={row["url"]:row for row in rows if row["evidence"].get("html") is not None and not row["evidence"].get("redirects")}
    graph={url:set() for url in html}
    follow_graph={url:set() for url in html}
    incoming=defaultdict(set)
    outgoing=defaultdict(set)
    in_count=Counter()
    anchors=Counter()
    broken=Counter()
    redirects=Counter()
    broken_incoming=Counter()
    redirecting_incoming=Counter()
    for source,row in html.items():
        for link in row["evidence"]["html"]["links"]:
            target=link["url"]
            if not target or "/cdn-cgi/" in urlsplit(target).path or not in_scope(target,config.allowed_hosts):
                continue
            outgoing[source].add(target)
            incoming[target].add(source)
            in_count[target]+=1
            if link["anchor"]:
                anchors[link["anchor"]]+=1
            target_row=destinations.get(target)
            if target_row:
                evidence=target_row["evidence"]
                if (evidence.get("status") or 0)>=400:
                    broken[source]+=1
                    broken_incoming[target]+=1
                if evidence.get("redirects"):
                    redirects[source]+=1
                    redirecting_incoming[target]+=1
            if target in graph:
                graph[source].add(target)
                if "nofollow" not in link["rel"]:
                    follow_graph[source].add(target)
    reachable={}
    frontier=deque((seed,0) for seed in seeds if seed in graph)
    for seed in seeds:
        final=destinations.get(seed,{}).get("evidence",{}).get("final")
        if final in graph:
            frontier.append((final,0))
    while frontier:
        node,distance=frontier.popleft()
        if node not in reachable:
            reachable[node]=distance
            frontier.extend((target,distance+1) for target in graph[node] if target not in reachable)
    scores=pagerank(follow_graph)
    visited=set()
    components={}
    for start in graph:
        if start in visited:
            continue
        frontier=deque([start])
        component=[]
        while frontier:
            item=frontier.popleft()
            if item in visited:
                continue
            visited.add(item)
            component.append(item)
            frontier.extend(x for x in graph[item] | (incoming[item]&graph.keys()) if x not in visited)
        for item in component:
            components[item]=len(component)
    metrics={}
    for url,row in html.items():
        sources=row["evidence"].get("sources",[])
        metrics[url]={"incoming":in_count[url],"linking_pages":len(incoming[url]),"destinations":len(outgoing[url]),
                      "outgoing":sum(bool(link["url"] and in_scope(link["url"],config.allowed_hosts)) for link in row["evidence"]["html"]["links"]),
                      "reachable_depth":reachable.get(url),"pagerank":scores[url],"component_size":components[url],
                      "broken_outgoing":broken[url],"redirecting_outgoing":redirects[url],
                      "potential_orphan":url not in reachable and bool({"sitemap","search_console"}&set([row["source"],*sources])),
                      "dead_end":not bool(graph[url]-{url})}
    return metrics,anchors,broken_incoming,redirecting_incoming


RULES = {
    "http_4xx":("HTTP","Warning","Verify the response and correct internal references where appropriate."),
    "http_5xx":("HTTP","Critical","Verify availability with the site operator."),
    "redirect_loop":("Redirects","Critical","Inspect the recorded redirect sequence."),
    "redirect_chain":("Redirects","Warning","Review the intermediate redirect steps."),
    "link_redirect":("Links","Notice","Consider linking directly to the verified final URL."),
    "link_error":("Links","Warning","Review the source hyperlink and confirmed destination response."),
    "http_link_on_https":("Links","Notice","Check whether an HTTPS destination is available."),
    "sitemap_response":("Sitemaps","Warning","Review the sitemap entry and its fetched response."),
    "sitemap_error":("Sitemaps","Warning","Verify that the sitemap can be retrieved and parsed."),
    "sitemap_duplicate":("Sitemaps","Notice","Review duplicate sitemap entries."),
    "title_missing":("Metadata","Warning","Add a descriptive page title where appropriate."),
    "title_empty":("Metadata","Warning","Review the empty title element."),
    "title_length":("Metadata","Notice","Review title length as a presentation heuristic."),
    "title_duplicate":("Metadata","Notice","Check whether these pages need distinct titles."),
    "description_missing":("Metadata","Notice","Consider a useful summary for the page."),
    "description_length":("Metadata","Notice","Review description length as a presentation heuristic."),
    "description_duplicate":("Metadata","Notice","Review identical descriptions across URLs."),
    "h1_missing":("Headings","Notice","Check how the main topic is communicated."),
    "h1_multiple":("Headings","Informational","Review the heading structure in context."),
    "h1_duplicate":("Headings","Notice","Check whether equivalent main headings are intentional."),
    "heading_empty":("Headings","Notice","Review the extracted empty heading."),
    "heading_hierarchy":("Headings","Notice","Review skipped heading levels."),
    "thin_content":("Content","Notice","Review the page purpose and raw HTML extraction before acting."),
    "duplicate_content":("Content","Notice","Review URLs with identical extracted text."),
    "canonical_missing":("Canonicals","Notice","Check the intended canonical URL."),
    "canonical_conflict":("Canonicals","Warning","Review multiple or invalid canonical declarations."),
    "canonical_outside":("Canonicals","Notice","Confirm the external canonical is intentional."),
    "canonical_target":("Canonicals","Warning","Review the verified response or directives at the canonical target."),
    "canonical_chain":("Canonicals","Warning","Review the canonical declarations across the observed chain."),
    "canonical_loop":("Canonicals","Warning","Review the observed canonical cycle."),
    "indexability_conflict":("Indexability","Warning","Review conflicting canonical and noindex instructions."),
    "hreflang_invalid":("Hreflang","Warning","Verify language and region syntax."),
    "hreflang_duplicate":("Hreflang","Warning","Review repeated language declarations."),
    "hreflang_reciprocal":("Hreflang","Warning","Check reciprocal references on the verified alternate."),
    "hreflang_target":("Hreflang","Warning","Review the verified alternate response or indexability."),
    "hreflang_canonical":("Hreflang","Warning","Check canonical consistency across the alternate pair."),
    "alt_missing":("Images","Notice","Review the image purpose and provide alternative text where needed."),
    "alt_empty":("Images","Informational","An empty alt can be intentional for decorative images."),
    "image_error":("Images","Warning","Review the verified image response."),
    "structured_data":("Metadata","Warning","Check the JSON-LD syntax in the raw HTML."),
    "social_missing":("Metadata","Informational","Consider optional sharing metadata."),
}


def audit(rows, config, seeds):
    started=perf_counter()
    issues={}
    by_url={row["url"]:row for row in rows}
    index={url:indexability(row) for url,row in by_url.items()}
    duplicates=defaultdict(list)
    canonical_map={}
    def add(rule,url,**details):
        if rule in config.disabled_rules or rule in config.rule_exceptions.get(url,[]):
            return
        category,severity,action=RULES[rule]
        identifier=sha256(f"{rule}\0{url}".encode()).hexdigest()
        evidence=issues.setdefault(identifier,{"issue_id":identifier,"url":url,"rule":rule,"category":category,
                        "severity":severity,"evidence":{"recommendation":action,"observations":[]}})
        if len(evidence["evidence"]["observations"])<25:
            evidence["evidence"]["observations"].append(details)

    for url,row in by_url.items():
        data=row["evidence"]
        status=data.get("status") or 0
        html=data.get("html")
        if 400<=status<500: add("http_4xx",url,status=status)
        if status>=500: add("http_5xx",url,status=status)
        if data.get("error")=="Redirect loop": add("redirect_loop",url,hops=data.get("redirects"))
        if len(data.get("redirects",[]))>=3: add("redirect_chain",url,hops=data["redirects"])
        sources={row["source"],*data.get("sources",[])}
        if "sitemap" in sources and (status>=400 or data.get("redirects")):
            add("sitemap_response",url,status=status,hops=data.get("redirects"))
        if not html or data.get("redirects") or not 200<=status<300:
            continue
        title,description=html["title"],html["description"]
        if title is None: add("title_missing",url)
        elif not title: add("title_empty",url)
        elif not config.title_min<=len(title)<=config.title_max: add("title_length",url,length=len(title),title=title)
        if not description: add("description_missing",url)
        elif not config.description_min<=len(description)<=config.description_max: add("description_length",url,length=len(description))
        h1=[entry["text"] for entry in html["heading"] if entry["level"]==1]
        if not h1: add("h1_missing",url)
        if len(h1)>1: add("h1_multiple",url,count=len(h1))
        if any(not item["text"] for item in html["heading"]): add("heading_empty",url)
        levels=[item["level"] for item in html["heading"]]
        if any(right>left+1 for left,right in zip(levels,levels[1:])): add("heading_hierarchy",url,levels=levels)
        if html["words"]<config.thin_words: add("thin_content",url,words=html["words"],threshold=config.thin_words)
        for rule,value in (("title_duplicate",title),("description_duplicate",description),("h1_duplicate",h1[0] if h1 else None),("duplicate_content",html["fingerprint"])):
            if value and (rule!="duplicate_content" or html["words"]>=20 and not html["truncated"]):
                duplicates[rule,value.casefold()].append(url)
        canonicals=html["canonical"]
        if not canonicals: add("canonical_missing",url)
        if len(canonicals)>1 or None in canonicals: add("canonical_conflict",url,targets=canonicals)
        if len(set(canonicals))==1 and canonicals[0] and canonicals[0]!=url:
            target=canonicals[0]
            canonical_map[url]=target
            if index[url]=="Noindex": add("indexability_conflict",url,canonical=target)
            if not in_scope(target,config.allowed_hosts): add("canonical_outside",url,target=target)
            if index.get(target) in {"HTTP error","Redirected","Noindex"}: add("canonical_target",url,target=target,observed=index[target])
        languages=Counter()
        for link in html["hreflang"]:
            lang,target=link["lang"].lower(),link["url"]
            languages[lang]+=1
            if lang!="x-default" and not re.fullmatch(r"[a-z]{2,3}(?:-[a-z]{4})?(?:-[a-z]{2}|-[0-9]{3})?",lang):
                add("hreflang_invalid",url,lang=lang)
            if index.get(target) in {"HTTP error","Redirected","Noindex"}: add("hreflang_target",url,target=target,observed=index[target])
            target_html=by_url.get(target,{}).get("evidence",{}).get("html")
            if target_html and index.get(target) in {"Technically indexable","Canonicalized"} and target!=url:
                if not any(item["url"]==url for item in target_html["hreflang"]): add("hreflang_reciprocal",url,target=target,lang=lang)
                if index[target]=="Canonicalized": add("hreflang_canonical",url,target=target,canonical=target_html["canonical"])
            if index[url]=="Canonicalized": add("hreflang_canonical",url,target=target,canonical=canonicals)
        if any(count>1 for count in languages.values()): add("hreflang_duplicate",url,languages=dict(languages))
        for image in html["images"]:
            if image["alt"] is None: add("alt_missing",url,image=image["url"])
            elif not image["alt"].strip(): add("alt_empty",url,image=image["url"])
            if index.get(image["url"])=="HTTP error": add("image_error",url,image=image["url"])
        if any(not item["valid"] for item in html["jsonld"]): add("structured_data",url)
        if not html["social"]: add("social_missing",url)
        for link in html["links"]:
            target=link["url"]
            if not target or "/cdn-cgi/" in urlsplit(target).path: continue
            if index.get(target)=="Redirected": add("link_redirect",url,target=target,anchor=link["anchor"])
            if index.get(target)=="HTTP error": add("link_error",url,target=target,anchor=link["anchor"],status=by_url[target]["evidence"].get("status"))
            if url.startswith("https:") and target.startswith("http:"): add("http_link_on_https",url,target=target)
    for source,target in canonical_map.items():
        if target not in canonical_map:
            continue
        visited={source}
        while target in canonical_map and target not in visited and len(visited)<12:
            visited.add(target)
            target=canonical_map[target]
        add("canonical_loop" if target in visited else "canonical_chain",source,target=target,steps=len(visited))
    for (rule,_),urls in duplicates.items():
        if len(urls)>1:
            for url in urls:
                add(rule,url,matches=len(urls),examples=[item for item in urls[:6] if item!=url])
    rule_ms=round((perf_counter()-started)*1000,1)
    started=perf_counter()
    graph,anchors,broken_incoming,redirecting_incoming=architecture(rows,seeds,config)
    return list(issues.values()), index, graph, {"rules_ms":rule_ms,"graph_ms":round((perf_counter()-started)*1000,1),
            "anchors":anchors.most_common(100),"broken_incoming":dict(broken_incoming),"redirecting_incoming":dict(redirecting_incoming)}

from types import SimpleNamespace
import uuid

from app.analytics.topics import ClusterConfig, cluster, content_evidence, features, match_identity, tokens, vectors
from app.api.v1.topics import resolved


def test_sparse_vectors_and_bilingual_components_are_reproducible():
    sample=[
        {"query":"İngilizce özel kurs","language":"tr","impressions":100},
        {"query":"İNGİLİZCE özel kurs fiyatı","language":"tr","impressions":80},
        {"query":"private english course","language":"en","impressions":60},
        {"query":"private english course price","language":"en","impressions":50},
        {"query":"ısıtma","language":"tr","impressions":10},
    ]
    cfg=ClusterConfig(minimum_similarity=.25)
    first,points=cluster(sample,cfg)
    assert (first,points)==cluster(list(reversed(sample)),cfg)
    assert len(first)==2
    assert {member for group in first for member in group["members"]}=={item["query"] for item in sample[:4]}
    assert len(points)==5
    assert tokens("IŞIK ve İTALYANCA ÖZEL", "tr", {"ve","özel"})==["ışık","italyanca","özel"]
    assert tokens("ONLINE COURSE", "en", {"online","course"})==["online","course"]
    sparse=vectors([features(["english","course"]),features(["english","price"])],cfg)
    assert all(abs(sum(weight**2 for weight in row.values())-1)<1e-9 for row in sparse)
    excluded,points=cluster(sample,cfg,{"İngilizce özel kurs"})
    assert all("İngilizce özel kurs" not in group["members"] for group in excluded)
    assert len(points)==5


def test_identity_and_manual_membership_and_content_evidence():
    one=SimpleNamespace(id=uuid.uuid4(),automatic=["italian course","online italian"],archived=False)
    two=SimpleNamespace(id=uuid.uuid4(),automatic=["english course"],archived=False)
    assert match_identity(["italian course","online italian","advanced italian"],[one,two],.3) is one
    membership=resolved([one,two],{"italian course":two.id,"english course":None})
    assert membership=={one.id:{"online italian"},two.id:{"italian course"}}
    evidence=content_evidence({"impressions":500,"ctr":.01,"position":15},.4,["italian course"],[.48,.32,.2],4,True,ClusterConfig())
    assert "Emerging topic with sustained visibility growth" in evidence["findings"]
    assert abs(sum(evidence["components"].values())-evidence["score"])<.01
    assert content_evidence({"impressions":5},None,[],[],5,False,ClusterConfig()) is None


async def test_manual_membership_split_merge_and_queue(client,sample_project):
    root=f"/api/v1/projects/{sample_project.id}/topics"
    one=(await client.post(root+"/clusters",json={"name":"Italian","notes":"Remember this"})).json()["id"]
    for key in ("Italian online course","Advanced Italian"):
        assert (await client.put(root+"/membership",json={"query":key,"cluster_id":one})).status_code==200
    split=(await client.post(root+"/split",json={"source":one,"name":"Advanced","queries":["Advanced Italian"]})).json()["id"]
    values={item["id"]:item for item in (await client.get(root+"/clusters")).json()}
    assert values[split]["members"]==["Advanced Italian"]
    assert values[one]["members"]==["Italian online course"]
    assert (await client.post(root+"/merge",json={"source":split,"destination":one})).status_code==200
    values={item["id"]:item for item in (await client.get(root+"/clusters")).json()}
    assert len(values[one]["members"])==2 and values[one]["notes"]=="Remember this"
    assert values[split]["archived"]
    request={"start":"2025-01-01","end":"2025-01-28"}
    first=(await client.post(root+"/jobs/rebuild",json=request)).json()["id"]
    assert (await client.post(root+"/jobs/rebuild",json=request)).json()["id"]==first
    assert (await client.get(root+"/jobs/"+first)).json()["status"]=="queued"
    assert (await client.post(root+"/jobs/"+first+"/cancel")).status_code==200
    assert (await client.post(root+"/jobs/"+first+"/retry")).status_code==200

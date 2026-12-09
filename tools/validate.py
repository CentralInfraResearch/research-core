#!/usr/bin/env python3
"""Offline structural and local evidence integrity gate; not scientific review."""
import argparse, hashlib, json, re, sys
from pathlib import Path

def load(p):
    def unique(pairs):
        d = {}
        for k, v in pairs:
            if k in d: raise ValueError(f"duplicate key: {k}")
            d[k] = v
        return d
    return json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))

def check(ok, msg):
    if not ok: raise ValueError(msg)

def schema_check(v, s, path):
    t=s.get("type")
    if t: check({"object":lambda:isinstance(v,dict),"array":lambda:isinstance(v,list),"string":lambda:isinstance(v,str)}[t](), f"{path}: expected {t}")
    if "enum" in s: check(v in s["enum"], f"{path}: invalid enum")
    if "const" in s: check(v==s["const"], f"{path}: invalid constant")
    if isinstance(v,str):
        check(len(v)>=s.get("minLength",0), f"{path}: empty")
        if "pattern" in s: check(re.fullmatch(s["pattern"],v) is not None, f"{path}: invalid pattern")
    if isinstance(v,dict):
        props=s.get("properties",{})
        check(set(s.get("required",[]))<=set(v), f"{path}: missing keys")
        if s.get("additionalProperties") is False: check(set(v)<=set(props), f"{path}: unknown keys")
        for k in v:
            if k in props: schema_check(v[k],props[k],f"{path}.{k}")
    if isinstance(v,list):
        check(len(v)>=s.get("minItems",0), f"{path}: too few items")
        if s.get("uniqueItems"): check(len({json.dumps(x,sort_keys=True) for x in v})==len(v),f"{path}: duplicate items")
        for i,x in enumerate(v):
            if "items" in s: schema_check(x,s["items"],f"{path}[{i}]")

def review_digest(claim, evidence):
    payload={"claim":{k:v for k,v in claim.items() if k != "review_refs"},
             "evidence":[evidence[e] for e in sorted(claim["evidence_refs"])]}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def validate(root):
    meta=load(root/"research.json")
    check(meta.get("schema_version")=="0.1.0", "unsupported schema version")
    tid=meta["id"]
    check(re.fullmatch(r"CIR-0[1-5]",tid) is not None,"invalid topic id")
    def records(kind):
        schema=load(root/"schemas"/(kind+".schema.json"))
        result={}
        for p in sorted((root/kind).glob("*.json")):
            x=load(p); schema_check(x,schema,p.name)
            check(x["id"].startswith(tid+"-"),f"{p}: wrong topic")
            check(p.stem==x["id"] and x["id"] not in result,f"{p}: invalid/duplicate id")
            result[x["id"]]=x
        return result
    evidence=records("evidence"); claims=records("claims"); reviews=records("reviews")
    for eid,e in evidence.items():
        p=(root/e["path"]).resolve()
        check(p.is_relative_to((root/"artifacts").resolve()) and p.is_relative_to(root.resolve()) and p.is_file(),f"{eid}: missing/unsafe artifact")
        check(hashlib.sha256(p.read_bytes()).hexdigest()==e["sha256"],f"{eid}: digest mismatch")
    for rid,r in reviews.items():
        check(r["claim_id"] in claims,f"{rid}: unknown claim")
    for cid,c in claims.items():
        for eid in c["evidence_refs"]: check(eid in evidence,f"{cid}: unknown evidence {eid}")
        for rid in c["review_refs"]: check(rid in reviews and reviews[rid]["claim_id"]==cid,f"{cid}: invalid review")
        if c["status"] in ("supported","contradicted"):
            check(bool(c["evidence_refs"]),f"{cid}: missing evidence")
            check(any(reviews[r]["decision"]==c["status"] and reviews[r]["claim_sha256"]==review_digest(c,evidence) for r in c["review_refs"]),f"{cid}: missing matching review declaration")
    return {"topic":tid,"schema_version":"0.1.0","claims":list(claims.values()),"evidence":list(evidence.values()),"reviews":list(reviews.values()),"validation":"structural_and_local_integrity_only"}

def main():
    p=argparse.ArgumentParser(); p.add_argument("--root",type=Path,default=Path.cwd()); p.add_argument("--index",type=Path); a=p.parse_args()
    try:
        data=validate(a.root.resolve())
        if a.index: a.index.write_text(json.dumps(data,sort_keys=True,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        print(f"PASS {data['topic']}: {len(data['claims'])} claims, {len(data['evidence'])} evidence records, {len(data['reviews'])} reviews; structural checks only")
    except (ValueError, KeyError, OSError, TypeError) as e:
        print(f"FAIL: {e}",file=sys.stderr); sys.exit(1)
if __name__=="__main__": main()

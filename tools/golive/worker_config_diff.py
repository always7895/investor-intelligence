#!/usr/bin/env python3
from __future__ import annotations;import argparse,re,sys,tomllib;from pathlib import Path;SENSITIVE,NAME_KEYS=re.compile(r"(^|_)(id|token|secret|key|password|credential)s?$|_id$",re.I),("binding","name","tag");sensitive=lambda name:bool(SENSITIVE.search(name.rsplit(".",1)[-1].rsplit("]",1)[-1].lstrip(".")));flatten=lambda node,path,out:(([flatten(v,f"{path}.{k}"if path else str(k),out)for k,v in node.items()]if isinstance(node,dict)else([flatten(a,f"{path}[{next((str(a[n]) for n in NAME_KEYS if n in a), str(i))}]",out)for i,a in enumerate(node)]if(isinstance(node,list)and node and all(isinstance(x,dict)for x in node))else(out.__setitem__(path,tuple(map(repr,node)))if isinstance(node,list)else out.__setitem__(path,node)))),None)[-1];load=lambda p:(lambda out:(flatten(tomllib.loads(Path(p).read_text(encoding="utf-8")),"",out),out)[1])({})
def main(argv=None)->int:
 ap=argparse.ArgumentParser();ap.add_argument("--a",required=True);ap.add_argument("--b",required=True);d=ap.parse_args(argv)
 try:a,b=load(d.a),load(d.b)
 except Exception as exc:print("ERROR unreadable config: "+type(exc).__name__);return 2
 c=[f"{'removed' if k not in b else 'added' if k not in a else 'changed'} {k}" for k in sorted(set(a)|set(b))if k not in b or k not in a or a[k]!=b[k]];[print(l)for l in c];return 1 if c else 0
if __name__=="__main__":sys.exit(main())

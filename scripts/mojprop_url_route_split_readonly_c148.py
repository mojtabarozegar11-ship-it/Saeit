#!/usr/bin/env python3
"""C148: split Django URL drift into route-pattern/name and view-target signatures.

Only fixed config/urls.py is read from the safe MojProp docroot. Output reports
counts and parity booleans only; route strings, view names, source and paths
are never emitted.
"""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import subprocess

OWNER="zomorod2"
DOMAIN="mojprop.top"
HOME=Path("/home/zomorod2")
MAX_BYTES=2_000_000
MAX_UAPI_BYTES=2_000_000
MAX_SOURCE_BYTES=8_000_000


def _expr(node):
    # AST dump is used on BOTH runner and cPanel so Python 3.8/3.11
    # cannot serialize the same route expression differently.
    return ast.dump(node, include_attributes=False)


def _call_name(node):
    if isinstance(node,ast.Name):
        return node.id
    if isinstance(node,ast.Attribute):
        return node.attr
    return ""


def signatures(source:bytes):
    if type(source) is not bytes or len(source)>MAX_SOURCE_BYTES:
        raise ValueError("source_invalid_or_oversized")
    tree=ast.parse(source.decode("utf-8"),mode="exec")
    patterns=set()
    views=set()
    full=set()
    kinds={}
    static_count=dynamic_count=0
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call):
            continue
        kind=_call_name(node.func)
        if kind not in ("path","re_path") or len(node.args)<2:
            continue
        pattern=_expr(node.args[0])
        view=_expr(node.args[1])
        name=""
        for keyword in node.keywords:
            if keyword.arg=="name" and isinstance(keyword.value,ast.Constant) and type(keyword.value.value) is str:
                name=keyword.value.value
        patterns.add(hashlib.sha256((pattern+"\0"+name).encode()).hexdigest())
        views.add(hashlib.sha256(view.encode()).hexdigest())
        full.add(hashlib.sha256((pattern+"\0"+view+"\0"+name).encode()).hexdigest())
        literal= isinstance(node.args[0],ast.Constant) and type(node.args[0].value) is str
        static_count+=int(literal)
        dynamic_count+=int(not literal)
        k=kind+("_literal" if literal else "_dynamic")
        kinds[k]=kinds.get(k,0)+1
    return {
        "pattern_name":sorted(patterns),
        "view_target":sorted(views),
        "full_route":sorted(full),
        "route_kinds":kinds,
        "static_pattern_count":static_count,
        "dynamic_pattern_count":dynamic_count,
    }


def _manifest(encoded):
    if type(encoded) is not str or len(encoded)>MAX_BYTES:
        raise ValueError("manifest_missing_or_oversized")
    try:
        raw=base64.b64decode(encoded,validate=True)
        data=json.loads(raw)
    except (ValueError,UnicodeError):
        raise ValueError("manifest_invalid")
    if not isinstance(data,dict) or set(data)!={"pattern_name","view_target","full_route","route_kinds","static_pattern_count","dynamic_pattern_count"}:
        raise ValueError("manifest_shape_invalid")
    for key in ("pattern_name","view_target","full_route"):
        if not isinstance(data[key],list) or len(data[key])>2000 or any(
            type(x) is not str or len(x)!=64 for x in data[key]
        ):
            raise ValueError("manifest_signature_invalid")
    if not isinstance(data["route_kinds"],dict) or any(
        k not in ("path_literal","path_dynamic","re_path_literal","re_path_dynamic")
        or type(v) is not int or not 0<=v<=2000
        for k,v in data["route_kinds"].items()
    ):
        raise ValueError("manifest_route_kinds_invalid")
    return data


def build_manifest(root:Path):
    path=root/"config"/"urls.py"
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_SOURCE_BYTES:
        raise ValueError("pr_source_missing_or_unsafe")
    data=signatures(path.read_bytes())
    raw=json.dumps(data,sort_keys=True,separators=(",",":")).encode()
    return base64.b64encode(raw).decode("ascii")


def _docroot(payload):
    result=payload.get("result") if isinstance(payload,dict) else None
    if not isinstance(result,dict) or result.get("status") not in (1,"1",True):
        raise ValueError("uapi_not_success")
    data=result.get("data")
    if not isinstance(data,(dict,list)):
        raise ValueError("uapi_data_missing")
    hits=[]
    def walk(x,depth=0):
        if depth>8 or len(hits)>128:return
        if isinstance(x,dict):
            domains=[v for k,v in x.items() if isinstance(k,str) and k.lower() in ("domain","servername")]
            if any(type(v) is str and v.strip().lower().rstrip(".")==DOMAIN for v in domains):
                hits.append(x);return
            for k,v in x.items():
                if isinstance(k,str) and k.strip().lower().rstrip(".")==DOMAIN and isinstance(v,dict):hits.append(v)
                elif isinstance(v,(dict,list)):walk(v,depth+1)
        elif isinstance(x,list):
            for v in x[:256]:walk(v,depth+1)
    walk(data)
    if len(hits)!=1:raise ValueError("domain_missing_or_ambiguous")
    roots=[v.strip() for k,v in hits[0].items() if isinstance(k,str) and k.lower() in ("documentroot","document_root","docroot") and type(v) is str and v.strip()]
    roots=list(dict.fromkeys(roots))
    if len(roots)!=1:raise ValueError("docroot_missing_or_ambiguous")
    return roots[0]


def _safe_root(raw,home=HOME,uid=None):
    if uid is None:uid=os.geteuid()
    if type(raw) is not str or not raw.startswith(str(home)+"/") or ".." in Path(raw).parts:
        raise ValueError("docroot_outside_owner_home")
    root=Path(raw)
    try:
        hm=home.lstat()
        if stat.S_ISLNK(hm.st_mode) or not stat.S_ISDIR(hm.st_mode) or hm.st_uid!=uid or hm.st_mode&0o022:
            raise ValueError("owner_home_unsafe")
        cur=home
        for part in root.relative_to(home).parts:
            cur=cur/part;meta=cur.lstat()
            if stat.S_ISLNK(meta.st_mode) or not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=uid or meta.st_mode&0o022:
                raise ValueError("docroot_component_unsafe")
        if root.resolve(strict=True)!=root:raise ValueError("docroot_symlink_or_alias")
        return root
    except ValueError:raise
    except OSError:raise ValueError("docroot_unavailable")


def _compare(expected,actual,key):
    e,a=set(expected[key]),set(actual[key])
    return {
        "expected_count":len(e),"actual_count":len(a),
        "added_count":len(a-e),"removed_count":len(e-a),
        "exact_match":e==a,
    }


def inspect(expected=None,domain_payload=None):
    if pwd.getpwuid(os.geteuid()).pw_name!=OWNER:
        raise ValueError("wrong_owner")
    if expected is None:
        expected=_manifest(os.environ.get("MOJPROP_URL_MANIFEST_B64"))
    else:
        expected=_manifest(base64.b64encode(json.dumps(expected).encode()).decode())
    if domain_payload is None:
        exe=shutil.which("uapi") or ("/usr/local/cpanel/bin/uapi" if Path("/usr/local/cpanel/bin/uapi").is_file() else None)
        if not exe:raise ValueError("uapi_unavailable")
        r=subprocess.run([exe,"--output=json","DomainInfo","domains_data","format=list"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=25,check=False,
                         env={"PATH":os.environ.get("PATH","/usr/local/bin:/usr/bin:/bin"),"LANG":"C","LC_ALL":"C"})
        if r.returncode or len(r.stdout)>MAX_UAPI_BYTES:raise ValueError("uapi_failed_or_oversized")
        domain_payload=json.loads(r.stdout)
    root=_safe_root(_docroot(domain_payload))
    file=root/"config"/"urls.py"
    try:
        meta=file.lstat()
        if stat.S_ISLNK(meta.st_mode) or not stat.S_ISREG(meta.st_mode) or meta.st_uid!=os.geteuid() or meta.st_mode&0o022 or meta.st_nlink!=1 or meta.st_size>MAX_SOURCE_BYTES:
            raise ValueError("urls_file_unsafe")
        actual=signatures(file.read_bytes())
    except FileNotFoundError:
        raise ValueError("urls_file_missing")
    result={
        "schema":"mojprop.url_route_split.readonly.c148.v1",
        "domain":DOMAIN,"read_only":True,"docroot_state":"safe",
        "route_pattern_name":_compare(expected,actual,"pattern_name"),
        "route_view_target":_compare(expected,actual,"view_target"),
        "route_full":_compare(expected,actual,"full_route"),
        "route_kinds":{
            "expected":expected["route_kinds"],"actual":actual["route_kinds"],
            "exact_match":expected["route_kinds"]==actual["route_kinds"]
        },
        "static_pattern_count":{"expected":expected["static_pattern_count"],"actual":actual["static_pattern_count"]},
        "dynamic_pattern_count":{"expected":expected["dynamic_pattern_count"],"actual":actual["dynamic_pattern_count"]},
        "customer_data_accessed":False,"database_accessed":False,
        "source_text_emitted":False,"route_strings_emitted":False,
        "view_names_emitted":False,"filesystem_paths_emitted":False,
        "files_modified":False,"passenger_restarted":False,
        "email_sent":False,"payment_created":False,"release_permitted":False
    }
    return result


if __name__=="__main__":
    try:
        if os.environ.get("MOJPROP_C148_BUILD_MANIFEST")=="1":
            print(build_manifest(Path.cwd()))
        else:
            print("MOJPROP_C148_URL_ROUTE_SPLIT_READONLY="+json.dumps(inspect(),sort_keys=True,separators=(",",":")))
    except ValueError as exc:
        allowed={"source_invalid_or_oversized","manifest_missing_or_oversized","manifest_invalid","manifest_shape_invalid","manifest_signature_invalid","manifest_route_kinds_invalid","pr_source_missing_or_unsafe","wrong_owner","uapi_not_success","uapi_data_missing","domain_missing_or_ambiguous","docroot_missing_or_ambiguous","docroot_outside_owner_home","owner_home_unsafe","docroot_component_unsafe","docroot_symlink_or_alias","docroot_unavailable","uapi_unavailable","uapi_failed_or_oversized","urls_file_unsafe","urls_file_missing"}
        raw=exc.args[0] if exc.args and type(exc.args[0]) is str else ""
        code=raw if raw in allowed else "validation_failed"
        print("MOJPROP_C148_URL_ROUTE_SPLIT_READONLY="+json.dumps({"schema":"mojprop.url_route_split.readonly.c148.v1","read_only":True,"error_code":code,"files_modified":False,"passenger_restarted":False,"payment_created":False,"release_permitted":False},sort_keys=True,separators=(",",":")))

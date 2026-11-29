#!/usr/bin/env python3
"""C149: verify critical MojProp Django URL route contracts in the live docroot.

Expected signatures are extracted from the exact checked-out PR source.
Live output contains fixed route IDs and booleans/counts only. No URL path,
Django route name, view name, source code or filesystem path is emitted.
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
MAX_BYTES=32_000
MAX_SOURCE=8_000_000
ROUTES=(
 ("public_home","mojprop_home"),
 ("starter30_landing","mojprop_starter30_public"),
 ("starter30_checkout","mojprop_starter30_checkout"),
 ("starter30_status","mojprop_starter30_status"),
 ("lead_intake","mojprop_intake"),
 ("lead_status","mojprop_receipt_status"),
 ("public_quote","mojprop_quote_public"),
 ("legacy_intake","mojprop_intake_legacy"),
 ("free_signal_subscribe","moj_signal_free_subscribe"),
 ("free_signal_confirm","moj_signal_free_confirm"),
 ("free_signal_unsubscribe","moj_signal_free_unsubscribe"),
)


def _call_name(node):
    if isinstance(node,ast.Name):return node.id
    if isinstance(node,ast.Attribute):return node.attr
    return ""


def _route_map(source:bytes):
    tree=ast.parse(source.decode("utf-8"),mode="exec")
    found={}
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call) or _call_name(node.func) not in ("path","re_path") or len(node.args)<2:
            continue
        name=None
        for kw in node.keywords:
            if kw.arg=="name" and isinstance(kw.value,ast.Constant) and type(kw.value.value) is str:
                name=kw.value.value
                break
        if not name:continue
        pattern=hashlib.sha256(ast.dump(node.args[0],include_attributes=False).encode()).hexdigest()
        view=hashlib.sha256(ast.dump(node.args[1],include_attributes=False).encode()).hexdigest()
        method=_call_name(node.func)
        item={"pattern":pattern,"view":view,"method":method,
              "full":hashlib.sha256((pattern+"\0"+view+"\0"+method).encode()).hexdigest()}
        found.setdefault(name,[]).append(item)
    return found,tree


def build_manifest(source_root:Path):
    source=source_root/"config"/"urls.py"
    if source.is_symlink() or not source.is_file() or source.stat().st_size>MAX_SOURCE:
        raise ValueError("pr_source_missing_or_unsafe")
    found,tree=_route_map(source.read_bytes())
    expected={}
    for route_id,name in ROUTES:
        entries=found.get(name,[])
        if len(entries)!=1:
            raise ValueError("pr_expected_route_missing_or_ambiguous")
        expected[route_id]={"route_name":name,"signature":entries[0]}
    commerce_include=False
    buyer_portal=False
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call) or _call_name(node.func) not in ("path","re_path") or len(node.args)<2:
            continue
        if isinstance(node.args[0],ast.Constant) and node.args[0].value=="":
            target=node.args[1]
            if isinstance(target,ast.Call) and _call_name(target.func)=="include":
                if target.args and isinstance(target.args[0],ast.Constant) and target.args[0].value=="config.mpw_commerce_urls":
                    commerce_include=True
        for kw in node.keywords:
            if kw.arg=="name" and isinstance(kw.value,ast.Constant) and kw.value.value=="mojprop_buyer_portal":
                buyer_portal=True
    raw=json.dumps({"schema":"mojprop.critical_routes.c149.v1","routes":expected,
                    "commerce_include_expected":True,
                    "buyer_portal_in_source":buyer_portal},
                   sort_keys=True,separators=(",",":")).encode()
    if len(raw)>MAX_BYTES:raise ValueError("manifest_oversized")
    return base64.b64encode(raw).decode("ascii")


def _load_manifest(encoded):
    if type(encoded) is not str or len(encoded)>MAX_BYTES:
        raise ValueError("manifest_missing_or_oversized")
    try:data=json.loads(base64.b64decode(encoded,validate=True))
    except (ValueError,UnicodeError):raise ValueError("manifest_invalid")
    if not isinstance(data,dict) or data.get("schema")!="mojprop.critical_routes.c149.v1" or set(data.get("routes",{}))!={x[0] for x in ROUTES}:
        raise ValueError("manifest_shape_invalid")
    for route_id,_ in ROUTES:
        item=data["routes"][route_id]
        if not isinstance(item,dict) or not isinstance(item.get("route_name"),str) or not isinstance(item.get("signature"),dict):
            raise ValueError("manifest_entry_invalid")
        sig=item["signature"]
        if any(type(sig.get(k)) is not str for k in ("pattern","view","method","full")):
            raise ValueError("manifest_signature_invalid")
    return data


def _docroot(payload):
    result=payload.get("result") if isinstance(payload,dict) else None
    if not isinstance(result,dict) or result.get("status") not in (1,"1",True):raise ValueError("uapi_not_success")
    data=result.get("data")
    if not isinstance(data,(dict,list)):raise ValueError("uapi_data_missing")
    hits=[]
    def walk(x,depth=0):
        if depth>8 or len(hits)>128:return
        if isinstance(x,dict):
            values=[v for k,v in x.items() if isinstance(k,str) and k.lower() in ("domain","servername")]
            if any(type(v) is str and v.strip().lower().rstrip(".")==DOMAIN for v in values):hits.append(x);return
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


def _safe_root(raw,uid=None):
    if uid is None:uid=os.geteuid()
    if type(raw) is not str or not raw.startswith(str(HOME)+"/") or ".." in Path(raw).parts:raise ValueError("docroot_outside_owner_home")
    root=Path(raw)
    try:
        hm=HOME.lstat()
        if stat.S_ISLNK(hm.st_mode) or not stat.S_ISDIR(hm.st_mode) or hm.st_uid!=uid or hm.st_mode&0o022:raise ValueError("owner_home_unsafe")
        cur=HOME
        for part in root.relative_to(HOME).parts:
            cur=cur/part;meta=cur.lstat()
            if stat.S_ISLNK(meta.st_mode) or not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=uid or meta.st_mode&0o022:raise ValueError("docroot_component_unsafe")
        if root.resolve(strict=True)!=root:raise ValueError("docroot_symlink_or_alias")
        return root
    except ValueError:raise
    except OSError:raise ValueError("docroot_unavailable")


def inspect(expected=None,domain_payload=None):
    if pwd.getpwuid(os.geteuid()).pw_name!=OWNER:raise ValueError("wrong_owner")
    if expected is None:expected=_load_manifest(os.environ.get("MOJPROP_CRITICAL_ROUTES_B64"))
    else:
        raw=base64.b64encode(json.dumps(expected).encode()).decode()
        expected=_load_manifest(raw)
    if domain_payload is None:
        exe=shutil.which("uapi") or ("/usr/local/cpanel/bin/uapi" if Path("/usr/local/cpanel/bin/uapi").is_file() else None)
        if not exe:raise ValueError("uapi_unavailable")
        call=subprocess.run([exe,"--output=json","DomainInfo","domains_data","format=list"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=25,check=False,
                            env={"PATH":os.environ.get("PATH","/usr/local/bin:/usr/bin:/bin"),"LANG":"C","LC_ALL":"C"})
        if call.returncode or len(call.stdout)>2_000_000:raise ValueError("uapi_failed_or_oversized")
        domain_payload=json.loads(call.stdout)
    root=_safe_root(_docroot(domain_payload))
    file=root/"config"/"urls.py"
    try:
        meta=file.lstat()
        if stat.S_ISLNK(meta.st_mode) or not stat.S_ISREG(meta.st_mode) or meta.st_uid!=os.geteuid() or meta.st_mode&0o022 or meta.st_nlink!=1 or meta.st_size>MAX_SOURCE:
            raise ValueError("urls_file_unsafe")
        live,tree=_route_map(file.read_bytes())
    except FileNotFoundError:raise ValueError("urls_file_missing")
    checks={}
    for route_id,name in ROUTES:
        wanted=expected["routes"][route_id]["signature"]
        actual=live.get(name,[])
        pattern=any(x["pattern"]==wanted["pattern"] for x in actual)
        view=any(x["view"]==wanted["view"] for x in actual)
        method=any(x["method"]==wanted["method"] for x in actual)
        full=any(x["full"]==wanted["full"] for x in actual)
        checks[route_id]={"count":len(actual),"present":bool(actual),
                          "pattern_match":pattern,"view_match":view,
                          "method_match":method,"full_match":full}
    commerce=False
    buyer=False
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call) or _call_name(node.func) not in ("path","re_path") or len(node.args)<2:continue
        if isinstance(node.args[0],ast.Constant) and node.args[0].value=="":
            target=node.args[1]
            if isinstance(target,ast.Call) and _call_name(target.func)=="include" and target.args and isinstance(target.args[0],ast.Constant) and target.args[0].value=="config.mpw_commerce_urls":commerce=True
        for kw in node.keywords:
            if kw.arg=="name" and isinstance(kw.value,ast.Constant) and kw.value.value=="mojprop_buyer_portal":buyer=True
    return {
        "schema":"mojprop.critical_routes.readonly.c149.v1",
        "domain":DOMAIN,"read_only":True,"docroot_state":"safe",
        "critical_routes":checks,
        "critical_route_count":len(checks),
        "exact_full_route_matches":sum(x["full_match"] for x in checks.values()),
        "route_paths_present":sum(x["present"] for x in checks.values()),
        "commerce_url_include_present":commerce,
        "buyer_portal_route_present":buyer,
        "buyer_portal_condition_present_in_source":expected["buyer_portal_in_source"],
        "customer_data_accessed":False,"database_accessed":False,
        "source_text_emitted":False,"route_strings_emitted":False,
        "view_names_emitted":False,"filesystem_paths_emitted":False,
        "files_modified":False,"passenger_restarted":False,
        "email_sent":False,"payment_created":False,"release_permitted":False
    }


if __name__=="__main__":
    try:
        if os.environ.get("MOJPROP_C149_BUILD_MANIFEST")=="1":
            print(build_manifest(Path.cwd()))
        else:
            print("MOJPROP_C149_CRITICAL_ROUTES_READONLY="+json.dumps(inspect(),sort_keys=True,separators=(",",":")))
    except ValueError as exc:
        allowed={"pr_source_missing_or_unsafe","manifest_oversized","manifest_missing_or_oversized","manifest_invalid","manifest_shape_invalid","manifest_entry_invalid","manifest_signature_invalid","wrong_owner","uapi_not_success","uapi_data_missing","domain_missing_or_ambiguous","docroot_missing_or_ambiguous","docroot_outside_owner_home","owner_home_unsafe","docroot_component_unsafe","docroot_symlink_or_alias","docroot_unavailable","uapi_unavailable","uapi_failed_or_oversized","urls_file_unsafe","urls_file_missing","pr_expected_route_missing_or_ambiguous"}
        raw=exc.args[0] if exc.args and type(exc.args[0]) is str else ""
        code=raw if raw in allowed else "validation_failed"
        print("MOJPROP_C149_CRITICAL_ROUTES_READONLY="+json.dumps({"schema":"mojprop.critical_routes.readonly.c149.v1","read_only":True,"error_code":code,"files_modified":False,"passenger_restarted":False,"payment_created":False,"release_permitted":False},sort_keys=True,separators=(",",":")))

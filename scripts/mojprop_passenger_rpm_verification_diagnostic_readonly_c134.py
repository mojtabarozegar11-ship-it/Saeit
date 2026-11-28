#!/usr/bin/env python3
"""C134: capture bounded, sanitized RPM verification diagnostics for one fixed path."""
from __future__ import annotations
import json, os, pwd, re, subprocess
from pathlib import Path

ACCOUNT="zomorod2"
PACKAGE="ea-passenger-runtime"
TARGET="/usr/local/bin/ea-passenger-runtime-applications-settings"

def run(argv, runner=subprocess.run):
    try:
        p=runner(argv,capture_output=True,text=True,timeout=6,check=False)
        stdout=(p.stdout or "")[:4096]
        stderr=(p.stderr or "")[:2048]
        # Preserve only fixed target/package identifiers and RPM's status tokens.
        safe=[]
        for line in (stdout+"\n"+stderr).splitlines()[:30]:
            line=line.strip()
            if line in (PACKAGE, TARGET) or line.endswith(" "+TARGET) or re.fullmatch(r"(?:[.SM5TUG?]{9}|missing)\\s+/.{1,240}",line):
                safe.append(line[:300])
            elif re.fullmatch(r"(error|warning): (cannot open Packages database|rpmdbNextIterator: skipping|package .* is not installed)",line,re.I):
                safe.append(line[:300])
        return {"available":True,"returncode":p.returncode,"output_lines":safe}
    except subprocess.TimeoutExpired:
        return {"available":False,"returncode":None,"timed_out":True,"output_lines":[]}
    except OSError:
        return {"available":False,"returncode":None,"timed_out":False,"output_lines":[]}

def inspect(runner=subprocess.run):
    try: owner=pwd.getpwuid(os.geteuid()).pw_name=="zomorod2"
    except (OSError,KeyError): owner=False
    q=run(["rpm","-qf","--",TARGET],runner)
    vf=run(["rpm","-Vf","--",TARGET],runner)
    vp=run(["rpm","-V",PACKAGE],runner)
    return {
      "schema":"mojprop.passenger_rpm_verification_diagnostic.readonly.c134.v1",
      "read_only":True,"owner_identity_verified":owner,
      "fixed_target":TARGET,"fixed_package":PACKAGE,
      "rpm_owner_query_completed":q["available"],
      "rpm_owner_returncode":q["returncode"],
      "rpm_owner_matches_expected_package":q["returncode"]==0 and q["output_lines"]==[PACKAGE],
      "rpm_verify_file_available":vf["available"],
      "rpm_verify_file_returncode":vf["returncode"],
      "rpm_verify_file_output":vf["output_lines"],
      "rpm_verify_package_available":vp["available"],
      "rpm_verify_package_returncode":vp["returncode"],
      "rpm_verify_package_output":vp["output_lines"],
      "command_executed":False,"files_modified":False,"database_accessed":False,
      "customer_data_accessed":False,"service_restarted":False,"payment_created":False,
      "email_sent":False,"deployment_authorized":False,"cost_incurred":False
    }

if __name__=="__main__":
 print("MOJPROP_C134_PASSENGER_RPM_VERIFY_DIAGNOSTIC_READONLY="+json.dumps(inspect(),sort_keys=True,separators=(",",":")))

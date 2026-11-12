"""Run safe regression suites and archive structured results on the test host."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
os.umask(0o077)
run_id=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
out=ROOT/'private_runtime/test-runs'/run_id
out.mkdir(parents=True,mode=0o700)
suites=['test_minna_pacing.py','test_minna_latency.py','test_minna_log.py','test_minna_flowact_standard.py','test_minna_volcengine_bridge.py']
xml=out/'transient.xml'
proc=subprocess.run([sys.executable,'-m','pytest',*[str(ROOT/'scripts'/s) for s in suites],'-q','--junitxml='+str(xml)],cwd=ROOT,capture_output=True)
result={'run_id':run_id,'issues':[1,2,3],'scope':'offline_regression_on_server','exit_code':proc.returncode,'tests':[],'source_sha256':{}}
result['worktree_dirty']=bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip())
result['commit']=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
for name in ['minna_pacing.py','minna_flowact_standard.py','minna_latency.py','minna_log.py',*suites]:
 result['source_sha256'][name]=hashlib.sha256((ROOT/'scripts'/name).read_bytes()).hexdigest()
if xml.exists():
 for test in ET.parse(xml).iter('testcase'):
  result['tests'].append({'name':test.get('name'),'seconds':float(test.get('time','0')),'passed':test.find('failure') is None and test.find('error') is None,'skipped':test.find('skipped') is not None})
 xml.unlink()
# Do not archive stdout, exception strings or JUnit captured output.
(out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'run_id':run_id,'exit_code':proc.returncode,'tests':len(result['tests']),'artifact':str(out/'result.json')}))
raise SystemExit(proc.returncode)

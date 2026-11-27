"""Poll OpenViking cloud ingest tasks parsed from the upload latency log until all terminal."""
import os
import pathlib
import re
import time

import requests

# Project root (Ask-Dr-Minna-Agent/) is three levels up from github-repo/cv-engine/scripts.
ROOT = pathlib.Path(__file__).resolve().parents[3]
ENV_PATH = ROOT / "private-workspace" / "openviking-cloud.env"
LATENCY_LOG = ROOT / "private_runtime" / "logs" / "ov_cloud_upload_latency.log"

env = {}
for line in ENV_PATH.read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k] = v
base = env["OPENVIKING_CLOUD_API_BASE"].rstrip("/")
key = env["OPENVIKING_CLOUD_SPACE_API_KEY"]
sess = requests.Session()
sess.trust_env = False
headers = {"Authorization": f"Bearer {key}"}

log_text = LATENCY_LOG.read_text()
task_ids = sorted(set(re.findall(r"task_id=([0-9a-f-]{36})", log_text)))
print(f"polling {len(task_ids)} tasks", flush=True)

pending = set(task_ids)
deadline = time.time() + 3600
done = {}
while pending and time.time() < deadline:
    time.sleep(25)
    for tid in list(pending):
        try:
            r = sess.get(f"{base}/api/v1/tasks/{tid}", headers=headers, timeout=30)
            r.raise_for_status()
            t = r.json()["result"]
        except Exception as e:
            print(f"poll error {tid}: {e}", flush=True)
            continue
        status = t.get("status")
        if status in ("completed", "failed"):
            pending.discard(tid)
            done[tid] = t
            line = (
                f"{time.strftime('%Y-%m-%dT%H:%M:%S')} task_id={tid} status={status} "
                f"processing_seconds={t.get('processing_seconds')} "
                f"resource={t.get('resource_id')}"
            )
            print(line, flush=True)
            with open(LATENCY_LOG, "a") as lf:
                lf.write(line + "\n")
    print(f"pending: {len(pending)}", flush=True)

bad = [tid for tid, t in done.items() if t.get("status") != "completed"]
print(f"DONE: {len(done)} terminal, {len(pending)} stuck, failed={len(bad)}", flush=True)

"""Upload Ask-Dr-Minna parenting PDFs to the OpenViking cloud space (ask-dr-minna).

Reads credentials from private-workspace/openviking-cloud.env.
Flow per file: temp_upload (multipart) -> POST /api/v1/resources {temp_file_id}
               -> poll GET /api/v1/tasks/{id} until completed/failed.
Writes a manifest JSON with task ids and timings, and appends latency lines
to private_runtime/logs/ov_cloud_upload_latency.log
"""
import json
import os
import pathlib
import sys
import time

import requests

# Project root (Ask-Dr-Minna-Agent/) is three levels up from github-repo/cv-engine/scripts.
ROOT = pathlib.Path(__file__).resolve().parents[3]  # Ask-Dr-Minna-Agent/
ENV_PATH = ROOT / "private-workspace" / "openviking-cloud.env"
BOOKS_DIR = ROOT / "000-Assets" / "Parenting books"
MANIFEST = ROOT / "private-workspace" / "ov_cloud_upload_manifest.json"
LATENCY_LOG = ROOT / "private_runtime" / "logs" / "ov_cloud_upload_latency.log"


def load_env():
    env = {}
    for line in ENV_PATH.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k] = v
    return env


def main():
    env = load_env()
    base = env["OPENVIKING_CLOUD_API_BASE"].rstrip("/")
    key = env["OPENVIKING_CLOUD_SPACE_API_KEY"]
    sess = requests.Session()
    sess.trust_env = False  # bypass local proxy (known TLS hijack issue)
    headers = {"Authorization": f"Bearer {key}"}

    pdfs = sorted(p for p in BOOKS_DIR.rglob("*.pdf") if p.name != ".DS_Store")
    print(f"found {len(pdfs)} pdfs", flush=True)

    LATENCY_LOG.parent.mkdir(parents=True, exist_ok=True)
    jobs = []
    for pdf in pdfs:
        t0 = time.time()
        with pdf.open("rb") as f:
            r = sess.post(
                f"{base}/api/v1/resources/temp_upload",
                headers=headers,
                files={"file": (pdf.name, f, "application/pdf")},
                timeout=300,
            )
        up_ms = (time.time() - t0) * 1000
        r.raise_for_status()
        temp_id = r.json()["result"]["temp_file_id"]

        t1 = time.time()
        r2 = sess.post(
            f"{base}/api/v1/resources",
            headers={**headers, "Content-Type": "application/json"},
            json={"temp_file_id": temp_id},
            timeout=60,
        )
        create_ms = (time.time() - t1) * 1000
        r2.raise_for_status()
        res = r2.json()["result"]
        task_id = res.get("task_id")
        root_uri = res.get("root_uri")
        line = (
            f"{time.strftime('%Y-%m-%dT%H:%M:%S')} upload file={pdf.name!r} "
            f"size={pdf.stat().st_size} temp_upload_ms={up_ms:.0f} "
            f"create_ms={create_ms:.0f} task_id={task_id} uri={root_uri}"
        )
        print(line, flush=True)
        with open(LATENCY_LOG, "a") as lf:
            lf.write(line + "\n")
        jobs.append({
            "file": str(pdf),
            "name": pdf.name,
            "size": pdf.stat().st_size,
            "temp_upload_ms": round(up_ms),
            "create_ms": round(create_ms),
            "task_id": task_id,
            "uri": root_uri,
        })

    # Poll tasks until all reach a terminal state.
    pending = {j["task_id"]: j for j in jobs}
    deadline = time.time() + 3600
    while pending and time.time() < deadline:
        time.sleep(20)
        ids = ",".join(pending)
        r = sess.get(
            f"{base}/api/v1/tasks",
            headers=headers,
            params={"task_ids": ids},
            timeout=30,
        )
        r.raise_for_status()
        for t in r.json().get("result", []):
            tid = t.get("task_id")
            status = t.get("status")
            if status in ("completed", "failed"):
                j = pending.pop(tid)
                j["task_status"] = status
                j["processing_seconds"] = t.get("processing_seconds")
                line = (
                    f"{time.strftime('%Y-%m-%dT%H:%M:%S')} task file={j['name']!r} "
                    f"status={status} processing_seconds={t.get('processing_seconds')}"
                )
                print(line, flush=True)
                with open(LATENCY_LOG, "a") as lf:
                    lf.write(line + "\n")
        print(f"polling: {len(pending)} tasks pending", flush=True)

    MANIFEST.write_text(json.dumps(jobs, ensure_ascii=False, indent=1))
    print(f"manifest -> {MANIFEST}", flush=True)
    failed = [j for j in jobs if j.get("task_status") != "completed"]
    print(f"DONE: {len(jobs) - len(failed)} completed, {len(failed)} failed/pending", flush=True)


if __name__ == "__main__":
    main()

"""Run isolated local voice services; credentials remain outside repositories."""
import os,sys,subprocess,signal,shutil
from pathlib import Path

import yaml
ROOT=Path(__file__).resolve().parents[1];PROJECT=ROOT.parent
BUSINESS=PROJECT if (PROJECT/'minna-core').is_dir() else PROJECT/'github-repo'
# MINNA_PRIVATE_DIR wins (the server unit sets it); otherwise use whichever private-workspace
# exists, since this tree may sit at the project root or one level below it (github-repo/).
PRIVATE=Path(os.getenv('MINNA_PRIVATE_DIR') or next((d for d in (PROJECT/'private-workspace',PROJECT.parent/'private-workspace') if d.is_dir()),PROJECT/'private-workspace'))
RUN=ROOT/'private_runtime';RUN.mkdir(exist_ok=True)
(ROOT/'config').mkdir(exist_ok=True)
# Keep the runtime config away from upstream infra/config/env defaults.
def _merge_yaml(base: dict, override: dict) -> dict:
    """Overlay local deltas on the production config without duplicating voice params."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge_yaml(result[key], value)
        else:
            result[key] = value
    return result

config_temp=ROOT/'config'/f'.minna-{os.getpid()}.yaml'
source = os.getenv('MINNA_CONFIG_SOURCE')
if source:
    shutil.copyfile(Path(source), config_temp)
else:
    with (ROOT.parent/'deploy'/'tencent-voice.yaml').open(encoding='utf-8') as fh:
        merged = yaml.safe_load(fh)
    with (ROOT/'infra/config/minna-voice.yaml').open(encoding='utf-8') as fh:
        merged = _merge_yaml(merged, yaml.safe_load(fh) or {})
    with config_temp.open('w', encoding='utf-8') as fh:
        yaml.safe_dump(merged, fh, sort_keys=False, allow_unicode=True)
os.replace(config_temp,ROOT/'config/cyberverse.yaml')
env=os.environ.copy()
for line in (PRIVATE/'bailian.env').read_text().splitlines():
    key,value=line.split('=',1);env[key]=value
baidu_file=PRIVATE/'baidu.env'
if baidu_file.exists():
    for line in baidu_file.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1);env[key]=value
minimax_file=PRIVATE/'minimax.env'
if minimax_file.exists():
    for line in minimax_file.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1);env[key]=value
anam_file=PRIVATE/'anam.env'
if anam_file.exists():
    for line in anam_file.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1);env[key]=value
ov_file=PRIVATE/'openviking-cloud.env'
if ov_file.exists():
    for line in ov_file.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1);env[key]=value
livekit_file=PRIVATE/'livekit.env'
if livekit_file.exists():
    for line in livekit_file.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1);env[key]=value
env['OV_LATENCY_LOG']=str(RUN/'logs'/'ov_knowledge_latency.log')
env['MINNA_VOICE_TEST']='true'
# Legacy name: despite "FLOWACT", this gates the voice-only audio tap in
# orchestrator/minna_audio.go. It must stay 'true' or voice-only calls are silent.
env['MINNA_FLOWACT_TAP']='true'
env['OPENAI_BASE_URL']='http://127.0.0.1:18100/v1'
env['NO_PROXY']=env['no_proxy']='localhost,127.0.0.1,::1'
commands={
 'brain':([str(ROOT/'.venv/bin/python'),'-m','uvicorn','minna.brain.app:app','--host','127.0.0.1','--port','18100','--no-access-log'],BUSINESS/'minna-core'),
 'inference':([str(ROOT/'.venv/bin/python'),'-m','inference.server','--config',str(ROOT/'config/cyberverse.yaml')],ROOT),
 'engine':([str(ROOT/'bin/cyberverse-server'),'--config',str(ROOT/'config/cyberverse.yaml')],ROOT),
 'frontend':(['npm','run','dev','--','--host','127.0.0.1','--port','15173','--strictPort'],ROOT/'frontend')}
# Optional service, started only when named explicitly ("minna_run.py start core"
# / "run core"): the business API on 18110 hosts the OpenViking trusted gateway
# (Phase 1). It needs PostgreSQL (MINNA_DATABASE_URL, default minna_dev) and,
# in trusted mode, the OpenViking root key and the internal token from the
# environment (env names documented in docs/21 and minna/ov_gateway/config.py)
# — none of which the plain local voice stack provides, so it is deliberately
# NOT part of the default start set.
optional_commands={
 'core':([str(ROOT/'.venv/bin/python'),'-m','uvicorn','minna.api.app:app','--host','127.0.0.1','--port','18110','--no-access-log'],BUSINESS/'minna-core')}
all_commands={**commands,**optional_commands}
if len(sys.argv)<2 or sys.argv[1] not in ('start','stop','run'):raise SystemExit('Usage: minna_run.py start|stop|run [service ...] (services: %s; optional: %s)'%(', '.join(commands),', '.join(optional_commands)))
if sys.argv[1]=='run' and len(sys.argv)!=3:raise SystemExit('run requires one service')
for name in sys.argv[2:] or list(commands):
    if sys.argv[1] in ('start','run') and name in optional_commands and name not in sys.argv[2:]:
        raise SystemExit('optional service %r must be named explicitly'%name)
    pidfile=RUN/(name+'.pid')
    if sys.argv[1]=='stop':
        if pidfile.exists():
            try:os.killpg(int(pidfile.read_text()),signal.SIGTERM)
            except ProcessLookupError:pass
            pidfile.unlink()
        continue
    if sys.argv[1]!='run' and pidfile.exists():
        try:os.kill(int(pidfile.read_text()),0);print(name,'already running');continue
        except ProcessLookupError:pidfile.unlink()
    cmd,cwd=all_commands[name]
    supervisor=[str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/minna_log.py'),name,str(RUN/'logs'),*cmd]
    if sys.argv[1]=='run':
        os.chdir(cwd)
        os.execve(supervisor[0],supervisor,env)
    proc=subprocess.Popen(supervisor,cwd=cwd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    pidfile.write_text(str(proc.pid));print(name,'started',proc.pid)

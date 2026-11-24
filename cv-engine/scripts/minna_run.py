"""Run isolated local voice services; credentials remain outside repositories."""
import os,sys,subprocess,json,signal,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];PROJECT=ROOT.parent
BUSINESS=PROJECT if (PROJECT/'minna-core').is_dir() else PROJECT/'github-repo'
PRIVATE=Path(os.getenv('MINNA_PRIVATE_DIR',str(PROJECT/'private-workspace')))
RUN=ROOT/'private_runtime';RUN.mkdir(exist_ok=True)
(ROOT/'config').mkdir(exist_ok=True)
# Keep the runtime config away from upstream infra/config/env defaults.
config_temp=ROOT/'config'/f'.minna-{os.getpid()}.yaml'
shutil.copyfile(Path(os.getenv('MINNA_CONFIG_SOURCE',str(ROOT/'infra/config/minna-voice.yaml'))),config_temp)
os.replace(config_temp,ROOT/'config/cyberverse.yaml')
env=os.environ.copy()
for line in (PRIVATE/'bailian.env').read_text().splitlines():
    key,value=line.split('=',1);env[key]=value
# (vidu.env loader removed 2026-11-20 vendor convergence)
vidu_file=PRIVATE/'baidu.env'
if vidu_file.exists():
    for line in vidu_file.read_text().splitlines():
        line=line.strip()
        if line and not line.startswith('#') and '=' in line:
            key,value=line.split('=',1);env[key]=value
# (duix.env loader removed 2026-11-20 vendor convergence)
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
env['OV_LATENCY_LOG']=str(RUN/'logs'/'ov_knowledge_latency.log')
xfyun_file=PRIVATE/'xfyun-avatar.json'
if xfyun_file.exists():
    credentials=json.loads(xfyun_file.read_text())
    for field in ('app_id','api_key','api_secret','scene_id'):
        env['XUNFEI_AVATAR_'+field.upper()]=credentials[field]
env['MINNA_VOICE_TEST']='true'
env['MINNA_FLOWACT_TAP']='true'
env['OPENAI_BASE_URL']='http://127.0.0.1:18100/v1'
env['NO_PROXY']=env['no_proxy']='localhost,127.0.0.1,::1'
commands={
 'volcengine':([str(ROOT/'.venv/bin/python'),'-m','uvicorn','minna_volcengine_bridge:app','--host','127.0.0.1','--port','18101','--no-access-log','--log-level','critical'],ROOT/'scripts'),
 'brain':([str(ROOT/'.venv/bin/python'),'-m','uvicorn','minna.brain.app:app','--host','127.0.0.1','--port','18100','--no-access-log'],BUSINESS/'minna-core'),
 'inference':([str(ROOT/'.venv/bin/python'),'-m','inference.server','--config',str(ROOT/'config/cyberverse.yaml')],ROOT),
 'engine':([str(ROOT/'bin/cyberverse-server'),'--config',str(ROOT/'config/cyberverse.yaml')],ROOT),
 'frontend':(['npm','run','dev','--','--host','127.0.0.1','--port','15173','--strictPort'],ROOT/'frontend')}
if len(sys.argv)<2 or sys.argv[1] not in ('start','stop','run'):raise SystemExit('Usage: minna_run.py start|stop|run [service ...]')
if sys.argv[1]=='run' and len(sys.argv)!=3:raise SystemExit('run requires one service')
for name in sys.argv[2:] or list(commands):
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
    cmd,cwd=commands[name]
    supervisor=[str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/minna_log.py'),name,str(RUN/'logs'),*cmd]
    if sys.argv[1]=='run':
        os.chdir(cwd)
        os.execve(supervisor[0],supervisor,env)
    proc=subprocess.Popen(supervisor,cwd=cwd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    pidfile.write_text(str(proc.pid));print(name,'started',proc.pid)

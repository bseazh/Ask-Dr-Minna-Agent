"""Bounded local diagnostics: allowlisted events only, never raw process output."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from datetime import datetime, timezone

AVATAR_REASONS = {'STARTING','CONNECTED','INITIALIZATION_FAILED','INIT_REJECTED','INTERRUPTED_VOICE_FALLBACK','TIME_LIMIT_VOICE_FALLBACK','ENGINE_DISCONNECTED','PROVIDER_DISCONNECTED','CLIENT_ENDED','PROVIDER_ERROR','CONNECTION_FAILED','AUDIO_PACKET_GAP','AUDIO_FORMAT_INVALID','AUDIO_QUEUE_LIMIT','CLIENT_PCM_FORBIDDEN','SESSION_NOT_FOUND'}

RULES = [
 ('xunfei_diagnostic event=reset', 'xunfei_reset'),
 ('xunfei_diagnostic event=stop', 'xunfei_stop'),
 ('Xunfei audio_driver summary:', 'xunfei_audio_summary'),
 ('Xunfei stream proxy connected', 'xunfei_stream_connected'),
 ('voice_timing ', 'voice_timing'),
 ('avatar_diagnostic ', 'avatar_diagnostic'),
 ('volc_session_starting', 'avatar_session_starting'),
 ('volc_session_ready', 'avatar_session_ready'),
 ('volc_init_failed', 'avatar_init_failed'),
 ('volc_connection_failed', 'avatar_connection_failed'),
 ('volc_cleanup_failed', 'avatar_cleanup_failed'),
 ('volc_session_ended', 'avatar_session_ended'),
 ('subscribed to user audio track', 'microphone_audio_received'),
 ('user audio track closed', 'microphone_audio_closed'),
 ('ASR stream error', 'asr_failed'),
 ('ASR_FINAL', 'asr_final_received'),
 ('ASR_STARTED', 'asr_started'),
 ('TTS stream error', 'tts_failed'),
 ('assistant speech TTS error', 'tts_failed'),
 ('MiniMax TTS error', 'tts_failed'),
 ('MiniMax bidi error', 'tts_failed'),
 ('Qwen TTS session error', 'tts_failed'),
 ('Qwen TTS response error', 'tts_failed'),
 ('CosyVoice task failed', 'tts_failed'),
 ('Qwen TTS decode failed', 'tts_failed'),
 ('CosyVoice decode failed', 'tts_failed'),
 # Audio-only PCM publish (std / voice / assistant speech drain loops).
 # Precise markers, not the python_log_error wide net: the stage and the
 # consecutive-failure count make postmortems of a dead peer possible.
 ('audio-only publish failed', 'audio_publish_failed'),
 ('audio publish circuit-open', 'audio_publish_circuit_open'),
 ('LLM stream error', 'llm_failed'),
 ('HTTP Request: POST http://127.0.0.1:18100/', 'brain_response'),
 ('connection state: connected', 'media_connected'),
 ('connection state: disconnected', 'media_disconnected'),
 ('connection state: failed', 'media_failed'),
 ('OnSessionEnd:', 'session_ended'),
 ('Server starting', 'service_ready'),
 ('Server started', 'service_ready'),
 ('Application startup complete', 'service_ready'),
 ('Initialized plugin:', 'plugin_initialized'),
 ('ConnectionResetError', 'transport_reset'),
 ('HTTP 401', 'vendor_auth_failed'),
 ('HTTP 429', 'vendor_rate_limited'),
 # Wide net for in-process ERROR lines: keeps them out of unclassified_error
 # with zero detail. Only the logger name is kept (code path, not raw text).
 ('ERROR:', 'python_log_error'),
]

def normalize(service, line):
    event = next((event for marker, event in RULES if marker in line), None)
    if event is None:
        if re.search(r'\b(ERROR|FATAL|panic|failed|Error:)\b', line):
            event = 'unclassified_error'
        else:
            return None
    result = {'timestamp':datetime.now(timezone.utc).isoformat(), 'service':service,
              'level':'error' if any(x in event for x in ('failed','error','reset','limited','circuit_open')) else 'info', 'event':event}
    match = re.search(r'(?:session[= ]|session_id=|session_id[\'\"]: [\'\"]?)([0-9a-f]{8}-[0-9a-f-]{27,28})\b', line)
    if match: result['session_id'] = match.group(1)
    for code in ('401','403','429','500','502','503'):
        if re.search(r'\b'+code+r'\b',line): result['status_code']=int(code);break
    if event in {'xunfei_reset','xunfei_stop','xunfei_audio_summary'}:
        for field in ('elapsed_ms','source_bytes','driver_packets','driver_bytes'):
            match=re.search(r'\b'+field+r'=(\d{1,10})\b',line)
            if match: result[field]=int(match.group(1))
        result['ok']='ok=true' in line
        result['outcome']='completed' if result['ok'] else 'cancelled' if 'err=cancelled' in line else 'failed'
        result['level']='error' if result['outcome']=='failed' else 'info'
    if event == 'avatar_diagnostic':
        reason = re.search(r'\breason=([A-Z_]+)\b',line)
        result['reason'] = reason.group(1) if reason and reason.group(1) in AVATAR_REASONS else 'UNKNOWN'
        provider_code = re.search(r'\bprovider_code=(\d{1,8})\b',line)
        if provider_code: result['provider_code'] = int(provider_code.group(1))
        elapsed = re.search(r'\belapsed_seconds=(\d{1,6})\b',line)
        if elapsed: result['elapsed_seconds'] = int(elapsed.group(1))
    if event == 'tts_failed':
        # Structured fields only: provider enum + upstream numeric status.
        # Never log status_msg text (raw vendor strings stay out of jsonl).
        for name in ('minimax','qwen','cosyvoice','dashscope'):
            if name in line.lower(): result['provider']=name;break
        provider_status=re.search(r'\berror[\'\"]?[:= ] ?(\d{1,8})\b',line)
        if provider_status: result['provider_status_code']=int(provider_status.group(1))
    if event in {'audio_publish_failed','audio_publish_circuit_open'}:
        stage=re.search(r'\b(std|voice|assistant) audio(?:-only publish| publish)',line)
        if stage: result['stage']=stage.group(1)
        streak=re.search(r'\bconsecutive(?:_failures)?=(\d{1,4})\b',line)
        if streak: result['consecutive']=int(streak.group(1))
    if event == 'python_log_error':
        # Logger name only, e.g. asyncio / inference.plugins.tts.qwen_tts_plugin.
        # Logging-formats without a name (uvicorn "ERROR:    msg") carry none.
        component=re.search(r'\bERROR:([A-Za-z][A-Za-z0-9_.]{0,64}):',line)
        if component: result['component']=component.group(1)
    if event == 'voice_timing':
        stage = re.search(r'\bstage=([a-z_]+)\b',line)
        if not stage or stage.group(1) not in {'asr_final','brain_first','tts_first','avatar_first_sent','avatar_turn_sent'}:
            return None
        result['stage'] = stage.group(1)
        result.pop('status_code',None)
        for field in ('turn_seq','elapsed_ms','after_asr_ms'):
            value = re.search(r'\b'+field+r'=(\d{1,9})\b',line)
            if value: result[field] = int(value.group(1))
    return result

def make_logger(service, directory, max_bytes=2097152):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory,0o700)
    handler=RotatingFileHandler(directory/(service+'.jsonl'),maxBytes=max_bytes,backupCount=5,encoding='utf-8')
    os.chmod(directory/(service+'.jsonl'),0o600)
    handler.setFormatter(logging.Formatter('%(message)s'))
    logger=logging.getLogger('minna.'+service);logger.setLevel(logging.INFO);logger.addHandler(handler)
    return logger

def main():
    os.umask(0o077)
    service=sys.argv[1];directory=Path(sys.argv[2]);logger=make_logger(service,directory)
    def emit(event, **fields):
        logger.info(json.dumps({'timestamp':datetime.now(timezone.utc).isoformat(),'service':service,'level':'info','event':event,**fields}))
    # Migrate previous logs to the same safe schema before removing raw copies.
    legacy=directory.parent/(service+'.log')
    if legacy.exists():
        with legacy.open(errors='replace') as old:
            for line in old:
                record=normalize(service,line)
                if record:
                    record['migrated']=True;record['timestamp']=None
                    logger.info(json.dumps(record))
        legacy.unlink()
    child=subprocess.Popen(sys.argv[3:],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    signal.signal(signal.SIGTERM,lambda *_:child.terminate())
    emit('process_started')
    try:
        for raw in iter(lambda:child.stdout.readline(16384),b''):
            record=normalize(service,raw.decode('utf-8',errors='replace'))
            if record:logger.info(json.dumps(record))
    finally:
        exit_code=child.wait()
        emit('process_exited',exit_code=exit_code)
    raise SystemExit(exit_code if exit_code>=0 else 1)
if __name__=='__main__':main()

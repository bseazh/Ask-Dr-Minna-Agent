import importlib.util
import json
from pathlib import Path
spec=importlib.util.spec_from_file_location('minna_log',Path(__file__).with_name('minna_log.py'))
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_no_raw_dialogue_credentials_or_network_addresses():
    record=module.normalize('engine','ASR stream error for session 22f0b196-9f56-442e-823f-c0dd7c0d9211: HTTP 401 secret-token test-dialogue 192.168.0.4')
    encoded=json.dumps(record)
    assert record['event']=='asr_failed' and record['status_code']==401
    assert record['session_id']=='22f0b196-9f56-442e-823f-c0dd7c0d9211'
    for sensitive in ['secret-token','test-dialogue','192.168.0.4']:assert sensitive not in encoded
    assert module.normalize('engine','arbitrary conversation body') is None


def test_rotation_is_bounded(tmp_path):
    logger=module.make_logger('test_rotation',tmp_path,max_bytes=150)
    for _ in range(100):logger.info(json.dumps({'event':'asr_final_received','session_id':'synthetic'}))
    for handler in logger.handlers:handler.close()
    assert len(list(tmp_path.glob('test_rotation.jsonl*')))<=6
    for path in tmp_path.glob('test_rotation.jsonl*'):
        for line in path.read_text().splitlines():assert json.loads(line)['event']=='asr_final_received'


def test_avatar_reason_allowlist_and_elapsed_without_sensitive_payload():
    record=module.normalize('volcengine','avatar_diagnostic reason=TIME_LIMIT_VOICE_FALLBACK elapsed_seconds=180 secret-token dialogue')
    assert record['reason']=='TIME_LIMIT_VOICE_FALLBACK'
    assert record['elapsed_seconds']==180
    assert 'secret-token' not in json.dumps(record)
    assert 'dialogue' not in json.dumps(record)
    assert module.normalize('volcengine','avatar_diagnostic reason=SECRET')['reason']=='UNKNOWN'


def test_provider_error_code_is_numeric_only():
    r=module.normalize("volcengine","avatar_diagnostic reason=INIT_REJECTED provider_code=4000 token=private")
    assert r["provider_code"]==4000 and "private" not in json.dumps(r)


def test_xunfei_logs_are_allowlisted():
    from minna_log import normalize
    row=normalize('engine','Xunfei audio_driver summary: source_bytes=3200 driver_packets=3 elapsed_ms=150 err=https://private/?token=secret user text')
    assert row['source_bytes']==3200
    assert 'secret' not in str(row) and 'user text' not in str(row)
    assert normalize('engine','xunfei_diagnostic event=reset ok=true secret=hidden')['ok'] is True


def test_tts_failure_carries_provider_and_numeric_status_only():
    qwen=module.normalize('inference','Qwen TTS session error: {\'type\': \'error\', \'code\': \'invalid_parameter\', \'error\': 4000, \'session_id\': \'22f0b196-9f56-442e-823f-c0dd7c0d9211\'}')
    assert qwen['event']=='tts_failed' and qwen['provider']=='qwen'
    assert qwen['provider_status_code']==4000 and qwen['session_id']=='22f0b196-9f56-442e-823f-c0dd7c0d9211'
    assert qwen['level']=='error'
    minimax=module.normalize('inference','RuntimeError: MiniMax TTS error 2049: invalid group or params')
    assert minimax['provider']=='minimax' and minimax['provider_status_code']==2049
    bidi=module.normalize('inference','MiniMax bidi error 2205: rate limit exceeded')
    assert bidi['provider']=='minimax' and bidi['provider_status_code']==2205
    cosy=module.normalize('inference','CosyVoice task failed: api key invalid')
    assert cosy['provider']=='cosyvoice' and cosy['event']=='tts_failed'
    for record in (qwen,minimax,bidi,cosy):
        encoded=json.dumps(record)
        assert 'invalid group' not in encoded and 'invalid_parameter' not in encoded and 'private' not in encoded
    assert module.normalize('inference','tts synth ok') is None


def test_tts_decode_failure_is_structured_and_aborts():
    """Decode failures must land as tts_failed with byte counts, never as
    swallowed exceptions (zero-audio -> robotic fallback, session 2a1bf6fb)."""
    qwen=module.normalize('inference','Qwen TTS decode failed bytes=6144 type=binascii.Error')
    assert qwen['event']=='tts_failed' and qwen['provider']=='qwen' and qwen['level']=='error'
    assert 'provider_status_code' not in qwen
    cosy=module.normalize('inference','CosyVoice decode failed bytes=3200 type=ValueError')
    assert cosy['event']=='tts_failed' and cosy['provider']=='cosyvoice'
    assert 'binascii.Error' not in json.dumps(qwen) and 'ValueError' not in json.dumps(cosy)


def test_minimax_no_permission_stream_error_is_one_shot_readable():
    """MiniMax 2042 (account-rotated clone) must come out fully structured:
    tts_failed + provider + numeric status + session id, vendor text dropped.
    Previously the assistant-speech variant fell through to unclassified_error
    with no detail at all."""
    line='assistant speech TTS error for session 22f0b196-9f56-442e-823f-c0dd7c0d9211: rpc error: code = Unknown desc = MiniMax TTS error 2042: voice not found on current account'
    row=module.normalize('engine',line)
    assert row['event']=='tts_failed' and row['provider']=='minimax'
    assert row['provider_status_code']==2042
    assert row['session_id']=='22f0b196-9f56-442e-823f-c0dd7c0d9211'
    assert row['level']=='error'
    encoded=json.dumps(row)
    assert 'voice not found' not in encoded and 'rpc error' not in encoded
    # stream variant keeps extracting the numeric status too
    stream=module.normalize('engine','TTS stream error for session 22f0b196-9f56-442e-823f-c0dd7c0d9212: MiniMax TTS error 2042: no permission')
    assert stream['event']=='tts_failed' and stream['provider_status_code']==2042 and stream['provider']=='minimax'


def test_python_log_error_keeps_component_only():
    """In-process ERROR lines with no allowlisted marker (e.g. the per-turn
    ~60s unclassified_error ops sees on the pure-voice path) land as
    python_log_error carrying only the logger name; message text stays out."""
    asyncio_row=module.normalize('inference','ERROR:asyncio:Task exception was never retrieved future: <Task finished name=Task-7>')
    assert asyncio_row['event']=='python_log_error'
    assert asyncio_row['component']=='asyncio'
    assert asyncio_row['level']=='error'
    assert 'never retrieved' not in json.dumps(asyncio_row) and 'Task finished' not in json.dumps(asyncio_row)
    dotted=module.normalize('inference','ERROR:inference.plugins.tts.qwen_tts_plugin:boom secret-token')
    assert dotted['component']=='inference.plugins.tts.qwen_tts_plugin'
    assert 'secret-token' not in json.dumps(dotted)
    # name-less logging formats still get classified, just without a component
    plain=module.normalize('engine','ERROR:    something failed badly')
    assert plain['event']=='python_log_error' and 'component' not in plain
    # existing allowlisted markers win over the generic ERROR: catch
    minimax=module.normalize('inference','ERROR:root:MiniMax TTS error 2042: no permission')
    assert minimax['event']=='tts_failed' and minimax['provider_status_code']==2042


def test_audio_publish_failures_get_precise_marker_and_stage():
    """Wave11: the three audio-only publish logs must land on their own
    audio_publish_* events (never unclassified_error) with stage + streak."""
    std=module.normalize('engine','std audio-only publish failed session=22f0b196-9f56-442e-823f-c0dd7c0d9211 consecutive=1: rpc error: connection closed')
    assert std['event']=='audio_publish_failed' and std['stage']=='std'
    assert std['consecutive']==1 and std['level']=='error'
    assert std['session_id']=='22f0b196-9f56-442e-823f-c0dd7c0d9211'
    voice=module.normalize('engine','voice audio-only publish failed session=22f0b196-9f56-442e-823f-c0dd7c0d9211 consecutive=2: peer gone')
    assert voice['event']=='audio_publish_failed' and voice['stage']=='voice'
    trip=module.normalize('engine','assistant audio publish circuit-open session=22f0b196-9f56-442e-823f-c0dd7c0d9211 consecutive_failures=3: connection closed')
    assert trip['event']=='audio_publish_circuit_open' and trip['stage']=='assistant'
    assert trip['consecutive']==3 and trip['level']=='error'
    for record in (std,voice,trip):
        encoded=json.dumps(record)
        assert 'connection closed' not in encoded and 'peer gone' not in encoded and 'rpc error' not in encoded

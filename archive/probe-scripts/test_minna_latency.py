from minna_latency import TurnTiming
from minna_log import normalize


def test_timing_deduplicates_and_never_exports_content():
    now=[10.0];lines=[]
    timer=TurnTiming('22f0b196-9f56-442e-823f-c0dd7c0d9211',clock=lambda:now[0],emit=lambda line,**kw:lines.append(line))
    timer.mark('asr_final',1)
    now[0]=12.5
    timer.mark('tts_first',1);timer.mark('tts_first',1)
    timer.mark('secret_dialogue',1);timer.mark('tts_first','secret')
    assert len(lines)==2
    record=normalize('volcengine',lines[-1]+' token=secret pcm=private')
    assert record['after_asr_ms']==2500 and record['turn_seq']==1
    assert 'secret' not in str(record) and 'private' not in str(record)
    assert normalize('volcengine','voice_timing stage=secret') is None


def test_timing_without_asr_does_not_invent_latency_and_is_bounded():
    timer=TurnTiming('test',emit=lambda *a,**kw:None)
    for turn in range(100):timer.mark('tts_first',turn)
    assert len(timer.turns)==32
    record=normalize('volcengine','voice_timing stage=tts_first turn_seq=2 elapsed_ms=401')
    assert 'after_asr_ms' not in record and 'status_code' not in record

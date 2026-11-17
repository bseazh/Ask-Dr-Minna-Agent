"""Probe real cloud speech using synthetic test content; never print credentials."""
import asyncio, os
from pathlib import Path
from inference.core.types import PluginConfig
from inference.plugins.tts.qwen_tts_plugin import QwenTTSPlugin
from inference.plugins.asr.qwen_asr_plugin import QwenASRPlugin
async def main():
    for line in (Path(__file__).resolve().parents[2]/'private-workspace/bailian.env').read_text().splitlines():
        k,v=line.split('=',1);os.environ[k]=v
    tts=QwenTTSPlugin()
    await tts.initialize(PluginConfig(plugin_name='tts.qwen',params={'api_key':os.environ['DASHSCOPE_API_KEY'],'model':'qwen3-tts-flash-realtime','voice':'Cherry','target_sample_rate':16000}))
    async def text():yield '你好，这是语音连接测试。'
    chunks=[]
    async for chunk in tts.synthesize_stream(text()): chunks.append(chunk.data)
    import numpy as np
    pcm=(np.clip(np.frombuffer(b''.join(chunks),dtype=np.float32),-1,1)*32767).astype('<i2').tobytes()
    import wave
    with wave.open(str(Path(__file__).resolve().parents[1]/'private_runtime/synthetic.wav'),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000)
        wav.writeframes(bytes(16000*2*5)+pcm+bytes(16000*2*30))
    print('TTS PCM bytes:',len(pcm),flush=True)
    asr=QwenASRPlugin()
    await asr.initialize(PluginConfig(plugin_name='asr.qwen',params={'api_key':os.environ['DASHSCOPE_API_KEY'],'model':'qwen3-asr-flash-realtime','language':'zh','sample_rate':16000}))
    async def audio():
        for i in range(0,len(pcm),3200):
            yield pcm[i:i+3200];await asyncio.sleep(.1)
        for _ in range(15):yield bytes(3200);await asyncio.sleep(.1)
    results=[]
    async for event in asr.transcribe_stream(audio()):
        results.append(str(event))
        if event.is_final and event.text: break
    print('ASR synthetic test:',results,flush=True)
if __name__=='__main__':
    try:asyncio.run(asyncio.wait_for(main(),60))
    except Exception as e:
        print('Probe failed:',type(e).__name__,str(e).replace(os.environ.get('DASHSCOPE_API_KEY','NONE'),'[REDACTED]')[:400])
        raise SystemExit(1)

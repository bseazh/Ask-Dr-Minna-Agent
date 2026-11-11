"""Local SDK contract probe. Does not create or authenticate a cloud session."""
import asyncio,json
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True)
  try:
   page=await b.new_page()
   await page.goto('http://localhost:15173/minna/aliyun')
   await page.get_by_text('SDK 1.1.4：已加载',exact=False).wait_for(timeout=15000)
   await page.get_by_role('textbox').fill('{"data":{}}')
   await page.get_by_role('button',name='连接数字人 / Connect').click()
   await page.get_by_role('status').filter(has_text='初始化信息无效或过期').wait_for()
   result=await page.evaluate('''async()=>{
    // The package declares CloudAvatar but does not export the runtime class.
    // Expose it in a test-only Blob module without constructing an RTC session.
    const source=await (await fetch('/node_modules/lm-avatar-chat-sdk/lmCloudAvatarChat.js')).text();
    const name=source.match(/function \\w+\\(\\w+\\) \\{\\s*return new (\\w+)\\(\\w+\\);\\s*\\}\\s*export \\{/)[1];
    const url=URL.createObjectURL(new Blob([source+'\\nexport { '+name+' as ProbeCloudAvatar };'],{type:'text/javascript'}));
    const sdk=await import(url);URL.revokeObjectURL(url);
    const packets=[];
    const target={_sessionId:'synthetic-session',_dialogConfig:{outboundSampleRate:16000},_clientMotionBatchSeq:0,_sendClientMotionDataChunked:(data)=>packets.push(data)};
    sdk.ProbeCloudAvatar.prototype.pushAudioData.call(target,new Int16Array(32000),true);
    const meta=packets.map(packet=>{const length=new DataView(packet.buffer).getUint32(4,true);return JSON.parse(new TextDecoder().decode(packet.slice(12,12+length)))});
    const parser=await import('/src/embed/aliyun/session.ts');
    let rejected=0;for(const value of ['null','{}','{"data":{"sessionId":"x","rtcParams":{}}}']){try{parser.parseSession(value,'#video')}catch{rejected++}}
    return {sdkLoaded:typeof sdk.createCloudAvatar==='function',pcmChunks:packets.length,sampleRates:meta.map(m=>m.data_records.audio.sample_rate),endFlags:meta.map(m=>m.end_of_batch),invalidSessionsRejected:rejected,cloudSessionTested:false};
   }''')
   assert result['pcmChunks']==2 and result['sampleRates']==[16000,16000] and result['endFlags']==[False,True] and result['invalidSessionsRejected']==3
   (ROOT/'private_runtime/aliyun-sdk-verification.json').write_text(json.dumps(result,indent=2))
   print(json.dumps(result))
  finally:await b.close()
if __name__=='__main__':asyncio.run(main())

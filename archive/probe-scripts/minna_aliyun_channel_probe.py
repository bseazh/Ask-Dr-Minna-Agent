"""Local contract/lifecycle checks with a mock vendor; never opens a cloud session."""
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright

MOCK = '''
export const Logger = {setLevel(){},disableTracking(){}};
export const TYVoiceChatMode={tap2talk:'tap2talk'};
export const IAvatarAudioFormat={s16:'s16'};
export function createCloudAvatar(){
  const a={setLogLevel(){},onFirstFrameReceived(f){this.frame=f},onReadyToSpeech(f){this.ready=f},
    onErrorReceived(f){this.error=f},async start(){},exit(){window.exits=(window.exits||0)+1},
    pushAudioData(data,final){(window.packets ||= []).push({size:data.length,final})}};
  window.mockAvatar=a; return a;
}
'''

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless=True)
        try:
            page = await browser.new_page()
            await page.route('**/*lm-avatar-chat-sdk_cloud*', lambda route: route.fulfill(status=200, content_type='application/javascript', body=MOCK))
            await page.goto(os.getenv('MINNA_TEST_URL', 'http://127.0.0.1:15174/minna/aliyun'))
            await page.get_by_role('heading', name='与 Minna 面对面').wait_for()
            result = await page.evaluate('''async () => {
              const {AliyunAudioForwarder}=await import('/src/embed/aliyun/audio.ts');
              const {parseSession}=await import('/src/embed/aliyun/session.ts');
              const {setAliyunHandoff,takeAliyunHandoff}=await import('/src/embed/aliyun/handoff.ts');
              const check=(condition,message)=>{if(!condition)throw Error(message)};
              const packets=[];
              const f=new AliyunAudioForwarder((audio,final)=>packets.push({audio:[...audio],final}));
              const pcm=btoa(String.fromCharCode(...new Uint8Array(new Int16Array(640).fill(123).buffer)));
              const e={pcm,sample_rate:16000,turn_seq:1,chunk_seq:0,final:false,cancelled:false};
              f.accept(e);f.accept(e);
              f.accept({...e,pcm:'',chunk_seq:1,final:true});
              check(packets.length===2 && packets.every(p=>p.audio.length===320),'tail or dedup');
              check(!packets[0].final && packets[1].final && packets.flatMap(p=>p.audio).every(v=>v===123),'PCM/final corruption');
              let rejected=0;
              for(const event of [{...e,turn_seq:2,chunk_seq:1},{...e,turn_seq:3,sample_rate:24000},{...e,turn_seq:4,cancelled:true}]){
                try{f.accept(event)}catch{rejected++}
              }
              check(rejected===3,'invalid audio accepted');
              for(const raw of ['null','{}','{"data":{}}']){let failed=false;try{parseSession(raw,'#v')}catch{failed=true}check(failed,'invalid session accepted')}
              setAliyunHandoff('one','secret');check(takeAliyunHandoff('other')==='','cross session');check(takeAliyunHandoff('one')==='','not single use');
              const raw=JSON.stringify({data:{sessionId:'test',rtcParams:{appId:'test',channel:'test',token:'test',clientUserId:'test',serverUserId:'test',avatarUserId:'test',timestamp:Math.floor(Date.now()/1000)+60}}});
              const {createApp,h,nextTick}=await import('/node_modules/.vite/deps/vue.js');
              const {default:Player}=await import('/src/components/AliyunPlayer.vue');
              const root=document.createElement('div');document.body.append(root);
              const readiness=[];let player;
              setAliyunHandoff('test',raw);
              const app=createApp({render:()=>h(Player,{sessionId:'test',ref:v=>player=v,onReady:v=>readiness.push(v)})});app.mount(root);
              for(let i=0;i<100&&!window.mockAvatar;i++)await new Promise(r=>setTimeout(r,20));
              check(!!window.mockAvatar,'mock SDK not loaded');
              window.mockAvatar.ready();await nextTick();check(!readiness.includes(true),'ready before frame');
              window.mockAvatar.frame();await nextTick();check(readiness.includes(true),'frame gate');
              player.pushAudio(e);player.pushAudio({...e,pcm:'',chunk_seq:1,final:true});
              check(window.packets.length===2 && window.packets[1].final,'player audio bridge');
              window.mockAvatar.error({code:1120});await nextTick();check(readiness.at(-1)===false && window.exits===1,'error cleanup');
              window.mockAvatar.ready();window.mockAvatar.frame();check(readiness.at(-1)===false,'late callback revived');
              app.unmount();check(window.exits===1,'duplicate exit');root.remove();
              return {audioTailAndFinal:true,duplicateRejected:true,invalidAudioRejected:3,invalidSessionsRejected:3,singleUseHandoff:true,firstFrameGate:true,errorCleanup:true,lateCallbackIgnored:true,cloudSessionTested:false};
            }''')
            out = Path(__file__).resolve().parents[1] / 'private_runtime/test-runs/aliyun-channel-contract.json'
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(result, indent=2) + '\n')
            out.chmod(0o600)
            print(json.dumps(result))
        finally:
            await browser.close()

if __name__ == '__main__':
    asyncio.run(main())

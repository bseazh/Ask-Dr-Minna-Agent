"""Verify the actual CyberVerse avatar page with a synthetic microphone."""
import asyncio
import json
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]

async def main():
    result = {'synthetic_input': True, 'real_microphone_used': False}
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True, args=['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--use-file-for-fake-audio-capture='+str(ROOT/'private_runtime/synthetic.wav'), '--autoplay-policy=no-user-gesture-required'])
        context = await browser.new_context(permissions=['microphone'])
        page = await context.new_page()
        await page.add_init_script('window.probePeers=[];const PC=window.RTCPeerConnection;window.RTCPeerConnection=class extends PC{constructor(...a){super(...a);window.probePeers.push(this)}}')
        try:
            await page.goto('http://127.0.0.1:15173/minna/volcengine')
            await page.get_by_role('button', name='连接数字人 / Connect', exact=True).click()
            await page.get_by_role('button', name='开启麦克风 / Enable mic', exact=True).wait_for()
            await page.wait_for_function("document.querySelector('video')?.videoWidth > 0", timeout=60000)
            result['video_visible'] = True
            await page.get_by_role('button', name='开启麦克风 / Enable mic', exact=True).click()
            await page.get_by_role('button', name='关闭麦克风 / Mute', exact=True).wait_for(timeout=10000)
            await page.wait_for_timeout(18000)
            await page.get_by_role('button', name='关闭麦克风 / Mute', exact=True).click()
            await page.wait_for_timeout(10000)
            result['stats'] = await page.evaluate('''async()=>{const rows=[];for(const pc of window.probePeers){const stats=await pc.getStats();for(const s of stats.values())if(s.type==='inbound-rtp')rows.push({kind:s.kind,bytes:s.bytesReceived,frames:s.framesDecoded,energy:s.totalAudioEnergy,width:s.frameWidth,height:s.frameHeight})}return rows}''')
            text = await page.locator('aside').inner_text()
            import re
            match = re.search(r'Audio packets: (\d+)', text)
            result['audio_packets_sent'] = int(match.group(1)) if match else 0
            result['video_frames_decoded'] = sum(s.get('frames',0) for s in result['stats'] if s.get('kind')=='video')
            result['non_silent_reply'] = any(s.get('energy',0)>0 for s in result['stats'] if s.get('kind')=='audio')
            await page.screenshot(path=str(ROOT/'private_runtime/volcengine-cyberverse-call.png'))
        except Exception as exc:
            result['error_type']=type(exc).__name__
            result['ui_status'] = await page.get_by_role('status').inner_text()
        finally:
            try:
                await page.get_by_role('button', name='结束 / End',exact=True).click(timeout=5000)
                await page.wait_for_function("!document.querySelector('video')?.srcObject",timeout=10000)
                result['player_released']=True
            except Exception:
                result['player_released']=False
            await browser.close()
            result['browser_closed']=True
        import httpx
        async with httpx.AsyncClient() as client:
            for _ in range(20):
                health=(await client.get('http://127.0.0.1:18101/health')).json()
                if not health['busy']:break
                await asyncio.sleep(.5)
            result['server_session_released']=not health['busy']
    result['passed']=all([result.get('video_visible'),result.get('non_silent_reply'),result.get('audio_packets_sent',0)>0,result.get('player_released'),result.get('server_session_released')])
    path=ROOT/'private_runtime/volcengine-cyberverse-verification.json'
    path.write_text(json.dumps(result,indent=2)+'\n');path.chmod(0o600)
    print(json.dumps(result),flush=True)

if __name__=='__main__':asyncio.run(main())

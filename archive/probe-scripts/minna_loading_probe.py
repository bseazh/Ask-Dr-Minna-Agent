"""Public UI regression with mocked avatar transport; allocates no vendor session."""
import asyncio,json,os
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
    auth=json.loads(Path(os.environ['MINNA_PROBE_AUTH_FILE']).read_text())
    result={'scope':'public_loading_ui_mock_avatar','passed':False}
    async with async_playwright() as p:
        browser=await p.chromium.launch(channel='chrome',headless=True,args=['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream'])
        context=await browser.new_context(http_credentials={k:auth[k] for k in ('username','password')},permissions=['microphone'])
        page=await context.new_page()
        await page.add_init_script("window.micCalls=0;const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);navigator.mediaDevices.getUserMedia=(c)=>{window.micCalls++;return gum(c)}")
        sockets=[]
        def avatar(ws):
            sockets.append(ws)
            ws.on_message(lambda msg:None)
        await page.route_web_socket('**/volc-test/standard',avatar)
        try:
            await page.goto('https://call-minna.hehaizhao.site/minna')
            await page.get_by_role('button',name='开始数字人通话 / Start avatar call',exact=True).click()
            await page.locator('.preparation').wait_for()
            await page.wait_for_timeout(1500)
            result['loading_visible']=await page.locator('.spinner').is_visible()
            result['microphone_calls_while_loading']=await page.evaluate('window.micCalls')
            sockets[-1].send(json.dumps({'type':'error','code':'INIT_REJECTED'}))
            await page.get_by_role('button',name='重新连接 / Retry',exact=True).wait_for()
            result['failure_visible']=await page.get_by_text('暂时无法连接数字人',exact=True).is_visible()
            await page.get_by_role('button',name='重新连接 / Retry',exact=True).click()
            await page.locator('.spinner').wait_for()
            result['retry_count']=len(sockets)
            sid=page.url.split('/session/')[1].split('?')[0]
            await page.get_by_role('button',name='取消并返回 / Cancel',exact=True).click()
            await page.wait_for_url('**/minna')
            response=await context.request.get('https://call-minna.hehaizhao.site/api/v1/sessions')
            result['cancel_released']=sid not in {x['id'] for x in await response.json()}
            result['passed']=all([result['loading_visible'],result['microphone_calls_while_loading']==0,result['failure_visible'],result['retry_count']==2,result['cancel_released']])
        finally:
            await browser.close()
    target=ROOT/'private_runtime/loading-ui-result.json';target.parent.mkdir(exist_ok=True);target.write_text(json.dumps(result,indent=2));target.chmod(0o600)
    print(json.dumps(result));return result['passed']
if __name__=='__main__':raise SystemExit(0 if asyncio.run(main()) else 1)

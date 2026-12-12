import asyncio, subprocess, os
from playwright.async_api import async_playwright
FPS=30
SCENES=[(0,6),(6,14.5),(14.5,21),(21,30),(30,40),(40,47),(47,55),(55,61)]
async def main():
    os.makedirs('scenes', exist_ok=True)
    async with async_playwright() as p:
        b = await p.chromium.launch(); pg = await b.new_page(viewport={'width':1920,'height':1080})
        await pg.goto('file:///home/claude/video/v.html'); await pg.evaluate('document.fonts.ready')
        for i,(a,z) in enumerate(SCENES):
            out=f'scenes/s{i}.mp4'
            if os.path.exists(out): continue
            tmp=f'scenes/tmp{i}.mp4'
            ff=subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','image2pipe','-framerate',str(FPS),'-c:v','mjpeg','-i','-','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-r',str(FPS),tmp],stdin=subprocess.PIPE)
            n=round((z-a)*FPS)
            for f in range(n):
                await pg.evaluate(f'T({a+f/FPS})')
                ff.stdin.write(await pg.screenshot(type='jpeg', quality=92))
            ff.stdin.close()
            if ff.wait()==0: os.replace(tmp,out); print('scene',i,'ok',n)
        await b.close()
asyncio.run(main())

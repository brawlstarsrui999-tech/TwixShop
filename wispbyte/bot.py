"""Wispbyte entry point. One asyncio loop, one persistent SQLite database."""
import asyncio, json, logging, os, ssl, signal, re, sys
from pathlib import Path
import aiohttp
from aiohttp import web
from storage import ROOT,DB,now,js
from bridge import app,tls
from ui import process

log=logging.getLogger('twix')
class APIError(Exception):
    def __init__(self,status,description='',delay=0):
        self.status=status;self.description=description;self.delay=delay

class Telegram:
    def __init__(self,db,session,token):
        self.db=db;self.session=session;self.base='https://api.telegram.org/bot'+token+'/';self.cache={}
    async def call(self,method,**params):
        f=aiohttp.FormData()
        for k,v in params.items():
            if isinstance(v,bytes):f.add_field(k,v,filename='twix.png',content_type='image/png')
            else:f.add_field(k,v if isinstance(v,str) else js(v))
        async with self.session.post(self.base+method,data=f,allow_redirects=False,
              timeout=aiohttp.ClientTimeout(total=45 if method=='getUpdates' else 8)) as res:
            data=await res.json()
        if not data.get('ok'):
            raise APIError(data.get('error_code',0),data.get('description',''),data.get('parameters',{}).get('retry_after',0))
        return data['result']
    def media(self,img):
        if img.startswith('tg:'):return img[3:]
        if img.startswith('avatar:'):
            url=os.getenv('AVATAR_URL','https://mc-heads.net/avatar/{uuid}/256')
            if url.startswith('https://'):return url.replace('{uuid}',img[7:])
            img='profile'
        if not re.fullmatch('[a-z0-9_]+',img):return None
        if img in self.cache:return self.cache[img]
        f=ROOT/'assets'/(img+'.png')
        return f.read_bytes() if f.is_file() else None
    async def panel(self,t,view,fresh=False):
        img,caption,rows=view
        panel=None if fresh else self.db.user(t)['panel']
        opts=dict(chat_id=t,reply_markup=dict(inline_keyboard=rows))
        photo=self.media(img)
        for attempt in range(3):
            try:
                if panel and photo:
                    file=isinstance(photo,bytes)
                    result=await self.call('editMessageMedia',**opts,message_id=panel,
                        media=dict(type='photo',media='attach://asset' if file else photo,caption=caption),
                        **({'asset':photo} if file else {}))
                elif panel:result=await self.call('editMessageText',**opts,message_id=panel,text=caption)
                elif photo:result=await self.call('sendPhoto',**opts,photo=photo,caption=caption)
                else:result=await self.call('sendMessage',**opts,text=caption)
                if not panel:self.db.q('UPDATE users SET panel=? WHERE tg=?',result['message_id'],t)
                if isinstance(photo,bytes) and result.get('photo'):self.cache[img]=result['photo'][-1]['file_id']
                return
            except APIError as ex:
                if ex.status!=400:raise
                if 'not modified' in ex.description:return
                if 'not found' in ex.description or "can't be edited" in ex.description or 'no text' in ex.description:panel=None
                elif photo:
                    if img.startswith('avatar:'):img='profile';photo=self.media(img)
                    else:photo=None;panel=None
                else:raise
        raise APIError(400)
    async def poll(self):
        while True:
            try:
                updates=await self.call('getUpdates',offset=self.db.get('system','offset',0),timeout=28,
                    allowed_updates=['message','callback_query','pre_checkout_query'])
                for event in updates:
                    with self.db.tx():immediate=process(self.db,event)
                    if immediate:
                        try:await self.panel(*immediate)
                        except (aiohttp.ClientError,APIError,TimeoutError):log.warning('Запросите новый код после сбоя Telegram')
            except APIError as e:
                if e.status in (401,409):raise
                log.warning('Telegram %s',e.status);await asyncio.sleep(max(e.delay,3))
            except (aiohttp.ClientError,TimeoutError,ValueError):
                log.warning('Ожидание сети');await asyncio.sleep(4)
    async def deliver(self,o):
        t=o['dest'];method=o['method'];p=json.loads(o['params'])
        if p.pop('_buyer',False) and not self.db.user(t).get('buyer'):return 'skip'
        if method=='sendInvoice' and (not self.db.live or self.db.blocked(t)):return 'skip'
        if method in ('panel','startPanel'):await self.panel(t,p['view'],method=='startPanel');return 'sent'
        if method=='buyer':
            photo=self.media('buyer');method='sendMessage'
            if photo:method='sendPhoto';p.update(photo=photo,caption=p.pop('text'))
        if t:p['chat_id']=t
        await self.call(method,**p)
        return 'sent'
    async def drain_one(self,fast=False):
        db=self.db
        if db.get('system','pause'):return False
        with db.tx():
            condition="priority>=20" if fast else "priority<20"
            o=db.one(f"SELECT * FROM outbox WHERE status='new' AND due<=? AND {condition} ORDER BY priority DESC,id LIMIT 1",now())
            if not o:return False
            db.q("UPDATE outbox SET status='sending' WHERE id=?",o['id'])
        try:status=await self.deliver(o)
        except APIError as e:
            if e.status==429:
                with db.tx():
                    db.put('system','pause',1,max(2,e.delay+1))
                    db.q("UPDATE outbox SET status='new',due=? WHERE id=?",now()+max(2,e.delay+1),o['id'])
                return True
            status='review'
            log.warning('Telegram %s, отправка №%s',e.status,o['id'])
        except (TimeoutError,aiohttp.ClientError,ValueError):
            status='review'
        db.q("UPDATE outbox SET status=?,params=CASE WHEN ?='review' THEN params ELSE '{}' END WHERE id=?",status,status,o['id'])
        return True
    async def worker(self,fast=False):
        cleanup=0
        while True:
            if not fast and now()>=cleanup:
                self.db.q('DELETE FROM records WHERE expires>0 AND expires<=?',now())
                cleanup=now()+60
            sent=await self.drain_one(fast)
            await asyncio.sleep(.075 if sent else .2)

def database_path():return Path(os.getenv('TWIX_DB',str(ROOT/'data'/'store.sqlite')))
def port():
    for k in ('TWIX_PORT','SERVER_PORT','PORT'):
        if os.getenv(k):
            v=int(os.environ[k])
            if 1<=v<=65535:return v
            raise RuntimeError('Проверьте TWIX_PORT')
    return 9833
async def main():
    token=os.environ['BOT_TOKEN']
    if not re.fullmatch(r'\d+:[\w-]{25,}',token):raise RuntimeError('Проверьте BOT_TOKEN')
    keys={r:os.environ['TWIX_'+r.upper()] for r in ['main','lobby']}
    ctx=tls();listen=port();path=database_path()
    path.parent.mkdir(parents=True,exist_ok=True)
    # Wispbyte runs Linux. Prevent two workers from claiming the same database.
    if sys.platform=='linux':
        import fcntl
        lock=open(str(path)+'.lock','a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    db=DB(path)
    if db.support<=0 or db.support not in db.admins:raise RuntimeError('Укажите ADMIN_IDS и SUPPORT_ID')
    runner=web.AppRunner(app(db,keys),access_log=None)
    stop=asyncio.Event()
    if sys.platform=='linux':
        for sig in (signal.SIGTERM,signal.SIGINT):asyncio.get_running_loop().add_signal_handler(sig,stop.set)
    tasks=[]
    try:
        async with aiohttp.ClientSession() as session:
            tg=Telegram(db,session,token)
            me=await tg.call('getMe')
            db.bot_name=me['username']
            if db.get('system','bot',me['id'])!=me['id']:raise RuntimeError('База закреплена за другим ботом')
            db.put('system','bot',me['id'])
            if (await tg.call('getWebhookInfo'))['url']:
                if os.getenv('REMOVE_WEBHOOK')!='1':raise RuntimeError('Для перехода с webhook задайте REMOVE_WEBHOOK=1')
                await tg.call('deleteWebhook',drop_pending_updates=False)
            await runner.setup()
            await web.TCPSite(runner,os.getenv('TWIX_HOST','0.0.0.0'),listen,ssl_context=ctx).start()
            log.info('@%s • long polling • HTTPS %s • Stars %s • обязательная 2FA %s',me['username'],listen,db.live,db.mandatory)
            tasks=[asyncio.create_task(c) for c in (tg.poll(),tg.worker(),tg.worker(True),stop.wait())]
            done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
            for task in done:task.result()
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        await runner.cleanup();db.conn.close()

def run():
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO)
    try:asyncio.run(main())
    except KeyError as e:sys.exit('Не задана переменная окружения '+str(e))
    except RuntimeError as e:sys.exit(str(e))
    except ValueError:sys.exit("Проверьте числовые параметры в .env")
    except APIError as e:sys.exit('Telegram API '+str(e.status)+' — проверьте токен и другие экземпляры')
    except (ssl.SSLError,OSError) as e:sys.exit(f'Проверьте TLS, порт, базу и сетевой доступ ({type(e).__name__})')


if __name__=='__main__':
    from settings import load_settings
    load_settings()
    run()

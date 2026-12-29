import unittest, tempfile, os, json, uuid, asyncio, ssl, subprocess, sqlite3, threading, concurrent.futures
from unittest.mock import patch
from pathlib import Path
import aiohttp
from aiohttp.test_utils import TestServer
from storage import DB,now,Denied
from bridge import mac,app,tls,backend,lobby,decide
from ui import process,chart
from bot import Telegram,port,APIError
from probe import probe
from manage import operator,old_python

U=str(uuid.uuid4())
class Suite(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'db'
        env=patch.dict(os.environ,dict(ADMIN_IDS='8,9',SUPPORT_ID='9',STARS_MODE='off',REQUIRE_2FA='0'))
        env.start();self.addCleanup(env.stop)
        self.d=DB(self.path)
        self.seq=0
        self.msg('/start')
    def tearDown(self):self.d.conn.close()
    def event(self,e):
        self.seq+=1
        with self.d.tx():return process(self.d,dict(update_id=self.seq,**e))
    def msg(self,s,t=1,photo=None):
        self.event({'message':{'from':{'id':t},'chat':{'id':t,'type':'private'},'text':s,'photo':photo}})
    def click(self,a,t=1):
        return self.event({'callback_query':{'id':'query','from':{'id':t},'message':{'chat':{'id':t,'type':'private'}},'data':a}})
    def link(self):
        c=lobby(self.d,dict(op='link',nick='Void',uuid=U))['code']
        self.click('me');self.msg(c)
        self.assertEqual(self.d.user(1)['uuid'],U)
        o=backend(self.d,dict(op='poll'))
        backend(self.d,dict(op='report',id=o['id'],uuid=U,balance=500,rank='default',status='done'))
        return c
    def restart(self):
        self.d.conn.close();self.d=DB(self.path)
    def test_link_hint(self):
        d=self.d
        d.bot_name='TwixFixtureBot'
        gate=dict(op='gate',uuid=U,sid='join',nick='Void')
        main=dict(op='linkHint',uuid=U)
        self.assertEqual(lobby(d,gate)['linkBot'],d.bot_name)
        self.assertEqual(backend(d,main)['linkBot'],d.bot_name)
        self.link()
        self.assertNotIn('linkBot',lobby(d,gate))
        self.assertFalse(backend(d,main))
        self.restart()
        self.assertFalse(backend(self.d,main))

    def test_link_replay(self):
        c=self.link()
        self.msg('/start',2);self.click('me',2);self.msg(c,2)
        self.assertIsNone(self.d.user(2)['uuid'])
        self.restart();self.assertEqual(self.d.user(1)['balance'],500)
    def another(self,nick):
        uid=str(uuid.uuid4())
        code=lobby(self.d,dict(op='link',uuid=uid,nick=nick))['code']
        self.d.pop('bindTry',1)
        self.click('addMC');self.msg(code)
        self.assertEqual(self.d.user(1)['uuid'],uid)
        return uid
    def test_slots(self):
        self.link();b=self.another('Two');c=self.another('Three')
        d=self.d
        fourth=str(uuid.uuid4())
        code=lobby(d,dict(op='link',uuid=fourth,nick='Four'))['code']
        with self.assertRaises(Denied):d.bind(d.user(1),code)
        self.msg('/start',2)
        with self.assertRaises(Denied):d.select_player(2,b)
        self.restart();d=self.d
        self.assertEqual(d.user(1)['uuid'],c)
        self.assertEqual(len(d.characters(1)),3)
        self.click('switch:'+U)
        self.assertEqual(d.user(1)['balance'],500)
        self.click('a:find',8);self.msg('Two',8)
        self.assertEqual(d.get('inspectPlayer',8),b)
        self.click('a:add:1',8);self.msg('15',8);self.confirm()
        self.assertEqual(d.one("SELECT uuid FROM orders WHERE kind='adjust'")['uuid'],b)
        self.assertEqual(d.user(1)['uuid'],U)
    def test_first_link_bonus_and_gate(self):
        self.link();b=self.another('Second');d=self.d
        d.factor(d.player(b),True)
        self.assertFalse(d.one("SELECT * FROM orders WHERE kind='bonus'"))
        d.factor(d.player(U),True)
        lobby(d,dict(op='gate',uuid=U,sid='first',nick='Void'))
        self.click('allow:'+d.get('gate',U)['key'])
        self.assertTrue(backend(d,dict(op='admit',uuid=U)))
        self.assertEqual(d.user(1)['uuid'],b)
        self.restart();d=self.d
        d.factor(d.player(U),False);d.factor(d.player(U),True)
        self.assertEqual(list(map(tuple,d.q("SELECT uuid,delta FROM orders WHERE kind='bonus'"))),[(U,10)])
        d.unlink(1,b)
        self.assertEqual(d.user(1)['uuid'],U)
    def test_switch_payment(self):
        self.link();d=self.d
        self.click('buy:9');q=d.get('quote',1)['id']
        k=d.order(d.user(1),'credit','Stars',50,status='invoice',stars=50)
        p=dict(currency='XTR',total_amount=50,invoice_payload=k,telegram_payment_charge_id='unique',id='checkout')
        self.assertTrue(d.payment(1,p,False))
        b=self.another('Other')
        with self.assertRaises(Denied):d.buy(d.user(1),q)
        self.assertTrue(d.payment(1,p,True))
        self.assertFalse(d.payment(1,p,True))
        self.assertEqual(d.one('SELECT uuid FROM orders WHERE id=?',k)['uuid'],U)
        self.assertIsNone(d.player(b)['balance'])
    def test_factor(self):
        self.link();d=self.d
        self.assertFalse(d.mandatory)
        for _ in range(3):
            self.click('factor');k=d.get('security',1)[0];self.click('secure:'+k)
        self.assertTrue(d.user(1)['factor'])
        self.assertEqual(d.q("SELECT COUNT(*) FROM orders WHERE kind='bonus' AND delta=10").fetchone()[0],1)
        g=dict(op='gate',uuid=U,sid='one',nick='Void')
        enter=dict(op='admit',uuid=U)
        self.assertEqual(lobby(d,g)['state'],0);self.assertFalse(backend(d,enter))
        k=d.get('gate',U)['key']
        self.assertFalse(decide(d,{'uuid':'another'},k,True))
        self.click('allow:'+k)
        self.assertTrue(backend(d,enter)['ok']);self.assertFalse(backend(d,enter))
        self.assertEqual(lobby(d,g)['state'],-1)
    def test_deny_and_reset(self):
        self.link();d=self.d;d.factor(d.user(1),True)
        g=dict(op='gate',uuid=U,sid='sid',nick='Void')
        lobby(d,g);self.click('deny:'+d.get('gate',U)['key'])
        self.assertEqual(lobby(d,g)['state'],-1)
        self.click('reset');v=self.click('secure:'+d.get('security',1)[0])
        c=v[1][1].split(' · ')[1].splitlines()[0]
        self.assertNotIn(c,' '.join(d.conn.iterdump()))
        r=dict(op='redeem',uuid=U,code=c)
        self.assertTrue(lobby(d,r));d.pop('reset_try',U);self.assertFalse(lobby(d,r))
    def confirm(self,t=8):
        k=self.d.get('adminConfirm',t)['key']
        self.click('a:confirm:'+k,t)
        return k
    def test_admin_stars_switch(self):
        self.link()
        self.assertTrue(self.d.live)
        self.click('a:stars:0',1)
        self.assertTrue(self.d.live)
        self.click('invoice:100')
        k=self.d.one("SELECT id FROM orders WHERE kind='credit'")['id']
        p=dict(currency='XTR',total_amount=100,invoice_payload=k,telegram_payment_charge_id='realistic-fixture',id='q')
        self.click('a:stars:0',8);self.restart()
        self.assertFalse(self.d.live)
        self.assertFalse(self.d.payment(1,p,False))
        self.click('a:stars:1',9);self.restart()
        self.assertTrue(self.d.payment(1,p,False))
        self.click('a:stars:0',8)
        self.assertTrue(self.d.payment(1,p,True))
        self.assertFalse(self.d.payment(1,p,True))
    def test_accounts(self):
        self.link();d=self.d
        self.click('a:find',8);self.msg('void',8)
        self.assertIn(U,d.one("SELECT params FROM outbox WHERE dest=8 ORDER BY id DESC")['params'])
        self.click('a:add:1',1);self.assertFalse(d.user(1)['state'])
        self.click('a:add:1',8);self.msg('30',8)
        k=self.confirm();self.click('a:confirm:'+k,8)
        self.click('a:sub:1',8);self.msg('20',8);self.confirm()
        self.assertEqual([r[0] for r in d.q("SELECT delta FROM orders WHERE kind='adjust' ORDER BY rowid")],[30,-20])
        self.click('a:sub:1',8);self.msg('501',8)
        self.assertIsNone(d.get('adminConfirm',8))
    def test_gift_take(self):
        self.link();d=self.d
        self.click('a:gift:1:9',8);self.confirm()
        self.assertNotIn('id',backend(d,dict(op='poll')))
        gift=backend(d,dict(op='poll',inventory=1))
        self.assertEqual((gift['kind'],gift['delta'],gift['uuid']),('gift',0,U))
        backend(d,dict(op='report',id=gift['id'],uuid=U,status='done',balance=500,rank='default'))
        self.click('a:take:1:'+gift['id'],8);self.confirm()
        self.restart();d=self.d
        take=backend(d,dict(op='poll',inventory=1))
        self.assertEqual((take['kind'],take['source'],take['delta']),('take',gift['id'],0))
        self.click('a:take:1:'+gift['id'],8)
        self.assertIsNone(d.get('adminConfirm',8))
        backend(d,dict(op='report',id=take['id'],uuid=U,status='failed',balance=500,rank='default'))
        self.assertIsNone(d.get('taken',gift['id']))
    def test_block(self):
        self.link()
        self.click('a:lock:9',8);self.assertIsNone(self.d.get('adminConfirm',8))
        self.click('a:lock:1',8);self.confirm();self.restart()
        d=self.d
        self.assertTrue(d.blocked(1))
        self.click('invoice:10');self.assertFalse(d.one("SELECT id FROM orders WHERE kind='credit'"))
        gate=dict(op='gate',uuid=U,nick='Void',sid='new')
        self.assertEqual(lobby(d,gate)['state'],-1)
        self.assertFalse(backend(d,dict(op='admit',uuid=U)))
        self.msg('/support');self.msg('Нужна помощь')
        self.assertTrue(d.one('SELECT * FROM outbox WHERE dest=9'))
        self.click('a:unlock:1',8);self.confirm()
        self.assertEqual(lobby(d,gate)['state'],1)
    def test_stars(self):
        self.link();d=self.d
        d.live=False
        self.assertFalse(d.live)
        self.click('invoice:500')
        k=d.one("SELECT id FROM orders WHERE kind='credit'")['id']
        self.click('pay:'+k);self.assertFalse(d.one("SELECT * FROM outbox WHERE method='sendInvoice'"))
        d.live=True;self.click('pay:'+k)
        self.assertEqual(json.loads(d.one("SELECT * FROM outbox WHERE method='sendInvoice'")['params'])['currency'],'XTR')
        p=dict(currency='XTR',total_amount=500,invoice_payload=k,telegram_payment_charge_id='fixture',id='q')
        self.assertFalse(d.payment(2,p,False))
        self.assertFalse(d.payment(1,dict(p,total_amount=1),False))
        self.assertFalse(d.payment(1,dict(p,currency='RUB'),False))
        self.event({'pre_checkout_query':{**p,'from':{'id':1}}})
        self.assertNotIn('id',backend(d,dict(op='poll')))
        e={'message':{'from':{'id':1},'chat':{'type':'private','id':1},'successful_payment':p}}
        self.event(e);self.restart();self.event(e)
        d=self.d;j=backend(d,dict(op='poll'))
        self.assertEqual((j['delta'],j['uuid']),(525,U))
        self.assertFalse(d.payment(1,dict(p,telegram_payment_charge_id='other'),True))
        self.assertTrue(d.one('SELECT * FROM incidents'))
        self.assertFalse(d.payment(1,p,True))
        self.assertNotIn('id',backend(d,dict(op='poll')))
        self.assertEqual(d.user(1)['balance'],500)
        r=dict(op='report',uuid=U,id=k,balance=1025,rank='default',status='done')
        backend(d,r);backend(d,r);self.event(e)
        self.assertEqual(d.user(1)['balance'],1025)
        self.assertNotIn('id',backend(d,dict(op='poll')))
    def test_concurrent_receipt(self):
        self.link();d=self.d;d.live=True
        k=d.order(d.user(1),'credit','XTR',50,status='invoice',stars=50)
        p=dict(currency='XTR',total_amount=50,invoice_payload=k,telegram_payment_charge_id='charge',id='x')
        self.assertTrue(d.payment(1,p,False))
        barrier=threading.Barrier(2)
        def process_payment(_):
            local=DB(self.path)
            try:
                barrier.wait(timeout=5)
                with local.tx():return local.payment(1,p,True)
            finally:local.conn.close()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:self.assertEqual(sum(pool.map(process_payment,range(2))),1)
    def catalog(self):
        backend(self.d,dict(op='catalog',groups=['iron','diamond','arcane','hero'],rules=['list','kits:kit grant','relics:give']))
    def apply_preview(self):
        k=self.d.get('actionPreview',8)['id']
        self.click('a:apply:'+k,8)
        return k
    def test_dynamic_bundle(self):
        self.link();self.catalog();d=self.d
        self.click('a:goods',8);self.msg('Arcane',8)
        self.click('a:field:11:target',8)
        picker=d.get('groupPicker',8)
        select=next(k for k,v in picker['choices'].items() if v=='arcane')
        self.click('a:group:11:'+select,8);self.apply_preview()
        lines='kits:kit grant {player} void\nrelics:give {uuid} {order}'
        self.click('a:field:11:command',8);self.msg(lines,8)
        self.assertFalse(d.get('goods',11)['command'])
        self.apply_preview()
        d.edit(11,'days',14);d.edit(11,'price',85);d.edit(11,'active',1)
        self.click('buy:11')
        self.click('confirm:'+d.get('quote',1)['id'])
        poll=dict(op='poll',inventory=1,protocol=3)
        j=backend(d,poll)
        self.assertEqual((j['command'],j['target'],j['days'],j['delta']),(lines,'arcane',14,-85))
        d.q('UPDATE orders SET ready=0')
        self.assertTrue(backend(d,poll)['reconcile'])
        backend(d,dict(op='report',uuid=U,id=j['id'],status='review',rank='arcane',balance=415))
        self.assertNotIn('id',backend(d,poll))
    def test_rank_prices(self):
        self.link();self.catalog();d=self.d
        d.edit(2,'price',91)
        player=dict(d.user(1),rank_name='iron')
        self.assertEqual(d.price(player,4)['cost'],209)
        self.click('a:ranks',8)
        self.msg('diamond coal iron gold emerald netherite',8)
        self.apply_preview();self.restart()
        with self.assertRaises(Denied):self.d.price(player,4)
        with self.assertRaises(Denied):self.d.edit(2,'target','unknown')
    def test_console_permissions(self):
        self.catalog();d=self.d
        self.click('a:console',1);self.msg('list',1)
        self.assertFalse(d.get('actionPreview',1))
        self.click('a:console',8);self.msg('list',8)
        k=d.get('actionPreview',8)['id']
        self.click('a:apply:'+k,1)
        self.assertFalse(d.one('SELECT * FROM console_jobs'))
        self.apply_preview();self.click('a:apply:'+k,8)
        self.assertEqual(d.one('SELECT count(*) n FROM console_jobs')['n'],1)
        poll=dict(op='poll',protocol=3)
        self.assertEqual(backend(d,poll)['command'],'list')
        self.restart();d=self.d
        self.assertNotIn('command',backend(d,poll))
        self.assertTrue(backend(d,dict(op='consoleResult',id=k,status='done',result='Online 7')))
        self.assertFalse(backend(d,dict(op='consoleResult',id=k,status='done',result='Online 8')))
        self.assertTrue(d.one("SELECT * FROM outbox WHERE dest=8 AND params LIKE '%Online 7%'"))
    def test_no_console_retry(self):
        self.catalog();d=self.d
        self.click('a:console',8);self.msg('list',8);k=self.apply_preview()
        poll=dict(op='poll',protocol=3)
        self.assertEqual(backend(d,poll)['id'],k)
        d.q('UPDATE console_jobs SET expires=0')
        self.assertNotIn('command',backend(d,poll))
        self.assertEqual(d.one('SELECT status FROM console_jobs')['status'],'review')
        self.click('a:console',8);self.msg('list',8);self.apply_preview()
        d.admins.discard(8)
        self.assertNotIn('command',backend(d,poll))
    def test_bad_templates(self):
        self.catalog()
        for text in ['kits:kit grant {bad}','kits:kit grant {player}\nstop','shell','kits:kit granting test','list secret.key','list .env','list\rlist']:
            with self.assertRaises(Denied):self.d.edit(1,'command',text)
        with self.assertRaises(Denied):self.d.templates('list\nlist',True)
        self.click('a:field:1:command',1);self.msg('list',1)
        self.assertFalse(self.d.get('goods',1)['command'])
    def test_one_notice(self):
        self.click('a:post',1);self.msg('test',1)
        self.assertFalse(self.d.get('adPreview',1))
        self.click('a:post',8);self.msg('Открой [наш бот](https://t.me/twix_official_bot)!',8)
        d=self.d;token=d.get('adPreview',8)['id']
        poll=dict(op='poll',protocol=3,announcements=True)
        self.assertNotIn('notice',backend(d,poll))
        self.click('a:saveAd:'+token,1)
        self.assertNotIn('notice',backend(d,poll))
        self.click('a:saveAd:'+token,8)
        self.assertNotIn('notice',backend(d,dict(poll,announcements=False)))
        parts=backend(d,poll)['notice']['parts']
        self.assertEqual(parts[1],dict(text='наш бот',url='https://t.me/twix_official_bot'))
        self.restart();self.click('a:saveAd:'+token,8);self.d.pop('system','noticePause')
        self.assertNotIn('notice',backend(self.d,poll))
    def test_auto_notice(self):
        self.click('a:auto',8);self.msg('30\n[Сайт](https://example.org)',8)
        k=self.d.get('adPreview',8)['id'];self.click('a:saveAd:'+k,8)
        poll=dict(op='poll',protocol=3,announcements=True)
        self.assertNotIn('notice',backend(self.d,poll))
        self.restart();d=self.d
        ad=d.get('notice',k);ad['due']=now()-7200;d.put('notice',k,ad)
        self.assertIn('notice',backend(d,poll))
        self.assertGreaterEqual(d.get('notice',k)['due'],now()+1799)
        d.pop('system','noticePause')
        self.assertNotIn('notice',backend(d,poll))
        self.click('a:toggleAd:'+k,8);self.assertFalse(d.get('notice',k)['enabled'])
        self.click('a:editAd:'+k,8);self.msg('15\nНовый текст',8)
        self.click('a:saveAd:'+d.get('adPreview',8)['id'],8)
        self.assertEqual(d.get('notice',k)['minutes'],15)
        self.click('a:deleteAd:'+k,8);self.click('a:removeAd:'+k,8)
        self.assertFalse(d.get('notice',k))
    def test_notice_links(self):
        from ui import notice_parts
        for url in ('file:///tmp/test','javascript:bad','https://user@example.org','http://example.org'):
            with self.assertRaises(Denied):notice_parts('[Сайт]('+url+')')
    def test_shop(self):
        self.link();d=self.d
        self.msg('/admin',8);self.click('a:coupon',8);self.msg('VOID 20 5',8)
        self.click('promo');self.msg('VOID');self.click('buy:9')
        k=d.get('quote',1)['id']
        self.click('confirm:'+k);self.click('confirm:'+k)
        j=backend(d,dict(op='poll'))
        self.assertEqual(j['delta'],-12)
        self.restart();d=self.d;d.q("UPDATE orders SET ready=0")
        self.assertEqual(j,backend(d,dict(op='poll')))
        backend(d,dict(op='report',status='wait',id=j['id'],uuid=U,balance=500,rank='iron'))
        self.assertEqual(d.price(d.user(1),4)['cost'],225)
        self.assertEqual(d.price(d.user(1),7)['days'],30)
        with self.assertRaises(Denied):d.price(d.user(1),1)
    def test_admin(self):
        self.click('a:adjust');self.assertFalse(self.d.user(1)['state'])
        self.msg('/admin',8);self.click('a:goods',8);self.msg('Void',8)
        self.click('a:field:11:price',8);self.msg('55',8)
        self.assertEqual(self.d.get('goods',11)['price'],55)
        with self.assertRaises(Denied):self.d.edit(11,'command','op {player}')
        self.click('a:draft',8);self.msg('Новости\n---\nСайт | https://example.org',8,[{'file_id':'photo'}])
        cmd='a:send:'+self.d.get('draft',8)['id'];self.click(cmd,8);self.restart();self.click(cmd,8)
        self.assertEqual(self.d.q("SELECT count(*) FROM outbox WHERE method='sendPhoto'").fetchone()[0],2)
    def test_support(self):
        self.click('help');self.msg('Test',photo=[{'file_id':'img'}])
        k=self.d.one("SELECT k FROM records WHERE bucket='ticket'")['k']
        self.msg('/admin',9);self.click('reply:'+k,9);self.msg('Ответ',9)
        self.assertEqual(self.d.get('ticket',k)['status'],'answered')
        self.click('close:'+k,9);self.assertEqual(self.d.get('ticket',k)['status'],'closed')
    def test_stats_buyer_chest(self):
        self.link();d=self.d;u=d.user(1)
        backend(d,dict(op='stats',rows=[[U,'Void',10,3600,2]]))
        backend(d,dict(op='clans',rows=[['a','Twix',80,[U]]]))
        for c in ['clan','kills','money','time']:self.assertIn('место · 1',chart(d,u,c))
        self.click('buyer')
        for epoch in [1,2,2]:backend(d,dict(op='buyer',rows={'a':['stone',5,3]},epoch=epoch))
        self.assertEqual(d.q("SELECT COUNT(*) FROM outbox WHERE method='buyer'").fetchone()[0],1)
        d.factor(u,True)
        for _ in range(2):backend(d,dict(op='chest',uuid=U,nick='Alex',loc='world 1 2 3'))
        self.assertEqual(d.q("SELECT COUNT(*) FROM outbox WHERE params LIKE '%Alex%'").fetchone()[0],1)
    def test_https(self):
        async def run():
            f=Path(self.tmp.name);cert=str(f/'cert.pem');priv=str(f/'key.pem')
            from setup_tls import generate
            generate(Path(cert),Path(priv),'127.0.0.1')
            keys={'main':os.urandom(32).hex(),'lobby':os.urandom(32).hex()}
            with patch.dict(os.environ,TLS_CERT=cert,TLS_KEY=priv,TWIX_PORT='31025'):
                self.assertEqual(port(),31025)
                server=TestServer(app(self.d,keys))
                await server.start_server(ssl=tls())
            try:
                url=server.make_url('/bridge.php');self.assertEqual(url.scheme,'https')
                trusted=ssl.create_default_context(cafile=cert)
                await probe(str(url),keys,cert)
                async with aiohttp.ClientSession() as s:
                    with self.assertRaises(aiohttp.ClientConnectorCertificateError):await s.post(url)
                    async def send(role,body,expect,age=0,signas=None):
                        ts=str(now()-age);n=str(uuid.uuid4())
                        sig=mac(keys[signas or role],role+'\n'+ts+'\n'+n,body)
                        h={'X-Role':role,'X-Time':ts,'X-Nonce':n,'X-Mac':sig}
                        async with s.post(url,data=body,headers=h,ssl=trusted) as r:
                            self.assertEqual(r.status,expect)
                            if expect==200:self.assertEqual(r.headers['X-Mac'],mac(keys[role],'response\n'+n,await r.read()))
                        if expect==200:
                            async with s.post(url,data=body,headers=h,ssl=trusted) as retry:self.assertEqual(retry.status,409)
                    await send('main',b'{"op":"poll"}',200)
                    await send('main',b'{"op":"poll"}',401,60)
                    await send('main',b'{"op":"poll"}',401,signas='lobby')
                    await send('lobby',b'{"op":"poll"}',403)
                    for op in ['consoleResult','catalog','report']:
                        await send('lobby',json.dumps(dict(op=op)).encode(),403)
                    await send('lobby',json.dumps(dict(op='link',uuid=U,nick='Test')).encode(),200)
            finally:await server.close()
        asyncio.run(run())
    def test_recovery(self):
        self.link();db=self.d;db.factor(db.user(1),True)
        db.put('ticket','case',dict(user=1))
        os.environ['RECOVERY_KEY']=os.urandom(32).hex()
        operator(db,'recover',[U,'case'])
        with self.assertRaises(Denied):operator(db,'recover-final',[U])
        self.click('stopRecovery')
        self.assertIsNone(db.get('recovery',U))
        self.assertEqual(db.user(1)['factor'],1)
    def test_old_python(self):
        path=Path(self.tmp.name)/'old'
        src=sqlite3.connect(path)
        src.executescript("""
          CREATE TABLE users AS SELECT 34 tg,'id' uuid,'Void' nick,15 balance,'gold' rank,'' promo;
          CREATE TABLE categories AS SELECT 1 id,'Ранги' title;
          CREATE TABLE goods AS SELECT 11 id,21 price,'Old' name;
          CREATE TABLE promos AS SELECT 'PROMO' code,30 percent,50 remaining;
          CREATE TABLE orders AS SELECT 'abc' id,34 tg,'buy' kind,'Gold' title,-15 delta,'{}' body,'queued' status,11 created;
          CREATE TABLE audit AS SELECT 8 actor,'test' event;
        """);src.close()
        with self.assertRaises(RuntimeError):DB(path)
        new=DB(Path(self.tmp.name)/'import',seed=False)
        old_python(new,path)
        self.assertEqual(new.get('goods',11)['price'],21)
        self.assertEqual(new.user(34)['rank_name'],'gold')
        self.assertEqual(new.one("SELECT status FROM orders")['status'],'review')
        new.conn.close()
    def test_poll_offset(self):
        class Stop(Exception):pass
        class Fake(Telegram):
            async def call(self,method,**kwargs):
                if kwargs['offset']==0:
                    return [{'update_id':100,'message':{'chat':{'type':'private','id':10},'from':{'id':10},'text':'/start'}}]
                if kwargs['offset']==101:raise Stop()
                raise AssertionError()
        self.d.pop("system","offset")
        with self.assertRaises(Stop):asyncio.run(Fake(self.d,None,'').poll())
        self.restart()
        self.assertEqual(self.d.get('system','offset'),101)
        self.assertEqual(self.d.q("SELECT COUNT(*) FROM outbox WHERE dest=10").fetchone()[0],1)
    def test_delivery(self):
        class Fake(Telegram):
            attempts=0
            async def call(self,m,**kw):
                self.attempts+=1
                if self.attempts==1:raise APIError(429,delay=1)
                return dict(message_id=55)
        async def run():
            d=self.d;tg=Fake(d,None,'')
            await tg.drain_one();self.assertTrue(d.get('system','pause'))
            d.pop('system','pause');d.q('UPDATE outbox SET due=0')
            await tg.drain_one();self.assertEqual(d.user(1)['panel'],55)
            d.send(1,{'text':'x'});d.q("UPDATE outbox SET status='sending' WHERE status='new'")
            self.restart();self.assertTrue(self.d.one("SELECT * FROM outbox WHERE status='review'"))
        asyncio.run(run())

    def test_telegram_transport(self):
        async def run():
            from aiohttp import web
            seen=[]
            async def endpoint(request):
                form=await request.post()
                method=request.match_info['method']
                if method=='sendPhoto':
                    if hasattr(form['photo'],'file'):self.assertTrue(form['photo'].file.read().startswith(b'\x89PNG'))
                    else:self.assertEqual(form['photo'],'cached')
                    self.assertEqual(len(json.loads(form['reply_markup'])['inline_keyboard']),5)
                    result={'message_id':55,'photo':[{'file_id':'cached'}]}
                elif method=='editMessageMedia':
                    self.assertEqual(json.loads(form['media'])['media'],'attach://asset')
                    self.assertTrue(form['asset'].file.read().startswith(b'\x89PNG'))
                    self.assertEqual(int(form['message_id']),55)
                    result={'message_id':55}
                else:
                    self.assertEqual(method,'getUpdates')
                    self.assertEqual(int(form['timeout']),28)
                    result=[]
                seen.append(method)
                return web.json_response({'ok':True,'result':result})
            server_app=web.Application(client_max_size=12000000)
            server_app.router.add_post('/{method}',endpoint)
            server=TestServer(server_app)
            await server.start_server()
            try:
                async with aiohttp.ClientSession() as s:
                    tg=Telegram(self.d,s,'fixture')
                    tg.base=str(server.make_url('/'))
                    await tg.call('getUpdates',timeout=28)
                    await tg.drain_one()
                    self.click('coins')
                    await tg.drain_one()
                    self.msg('/start')
                    await tg.drain_one()
                    self.assertEqual(seen,['getUpdates','sendPhoto','editMessageMedia','sendPhoto'])
            finally:await server.close()
        asyncio.run(run())
    def test_reused_charge_distinct_orders(self):
        self.link();d=self.d;d.live=True
        for i in range(2):
            k=d.order(d.user(1),'credit','XTR',50,status='invoice',stars=50)
            p=dict(currency='XTR',total_amount=50,invoice_payload=k,telegram_payment_charge_id='same',id=str(i))
            self.assertTrue(d.payment(1,p,False))
            self.assertEqual(d.payment(1,p,True),i==0)
        self.assertEqual(d.q("SELECT COUNT(*) FROM orders WHERE kind='credit' AND status='queued'").fetchone()[0],1)
    def test_non_admin_recovery_and_order_review(self):
        self.link()
        self.click('a:send:fake');self.assertFalse(self.d.one("SELECT * FROM outbox WHERE priority=0"))
        k=self.d.order(self.d.user(1),'adjust','Example',-10)
        j=backend(self.d,dict(op='poll'))
        self.assertEqual(j['id'],k)
        backend(self.d,dict(op='report',id=k,uuid=U,status='review',balance=490,rank='default'))
        k2=self.d.order(self.d.user(1),'adjust','Example',1)
        self.assertNotIn('id',backend(self.d,dict(op='poll')))
        operator(self.d,'resolve',[k,'done','checked'])
        self.assertEqual(backend(self.d,dict(op='poll'))['id'],k2)

"""HTTPS endpoint compatible with TwixLobby and TwixMain."""
import os, hmac, json, ssl, uuid, re
from aiohttp import web
from storage import now,js,digest,key,otp,row,number,Denied

LOBBY={'health','gate','leave','redeem','link'}
MAIN={'linkHint','catalog','consoleResult','health','poll','report','admit','buyer','stats','clans','chest'}

def decide(db,u,k,allow):
    id=u['uuid'];g=db.get('gate',id)
    if not g or g['key']!=k or g['state']!=0 or g['until']<=now():return False
    g['state']=1 if allow else -1
    db.put('gate',id,g,90)
    db.log(u['tg'],'admission',allow)
    return True

def hint(db,user):
    return {} if user else {'linkBot':getattr(db,'bot_name','')}

def lobby(db,d):
    op=d['op'];id=d['uuid'];u=db.player(id);g=db.get('gate',id)
    if u and db.blocked(u['tg']) and op!='leave':return {'state':-1} if op=='gate' else {}
    if op=='link':
        if u or not db.once('issue',id,15):return {}
        c=otp();h=digest(c)
        db.put('current',id,h,300);db.put('links',h,id,300);db.put('nick',id,d['nick'],300)
        return {'code':c}
    if op=='redeem':
        if not u or not db.once('reset_try',id,4) or db.get('reset',id)!=digest(d['code'].strip().upper()):return {}
        db.pop('reset',id);db.pop('gate',id);db.log(u['tg'],'reset-used')
        db.notify(u['tg'],'🔐 Код смены пароля использован в лобби. Если это не вы, обратитесь в поддержку.')
        return {'ok':True}
    sid=d['sid']
    if op=='leave':
        db.put('closed',sid,1,180)
        if g and g['sid']==sid:db.pop('gate',id)
        return {}
    if not sid or db.get('closed',sid):return {'state':-1}
    if u and u['nick']!=d['nick']:db.q('UPDATE characters SET nick=? WHERE uuid=?',d['nick'],id)
    if db.mandatory and not u.get('factor'):return {'state':0,**hint(db,u)}
    if not g or g['sid']!=sid:
        if g:db.put('closed',g['sid'],1,180)
        k=key();g={'key':k,'state':0 if u.get('factor') else 1,'sid':sid,'until':now()+90}
        if u.get('factor'):
            if not db.once('invite',id,25):g['state']=-1
            else:db.notify(u['tg'],'🔐 Вход в TwixRPG · '+d['nick']+'\nПодтвердите в течение 90 секунд только свой вход.',[row(('Разрешить','allow:'+k),('Отклонить','deny:'+k))],10)
    if not g['state'] and g['until']<=now():g['state']=-1
    db.put('gate',id,g,10 if g['state']==1 else 120)
    return {'state':g['state'],**hint(db,u)}

def catalog(db,d):
    groups=d['groups'];rules=d['rules']
    if not isinstance(groups,list) or not isinstance(rules,list):raise ValueError
    if any(not re.fullmatch('[a-zA-Z0-9_.-]{1,128}',g) for g in groups):raise ValueError
    if any(not isinstance(r,str) or not 0<len(r)<=256 for r in rules):raise ValueError
    db.put('system','catalog',dict(groups=sorted(set(groups)),rules=rules,updated=now()),180)
    return {'ok':True}

def console_result(db,k,status,answer):
    row=db.one("SELECT actor FROM console_jobs WHERE id=? AND status='running'",k)
    if not row or status not in ('done','failed','review'):return {}
    actor=row['actor']
    answer=str(answer)[:1200]
    db.q('UPDATE console_jobs SET status=?,result=? WHERE id=?',status,answer,k)
    db.log(actor,'console-'+status,k)
    if actor in db.admins:
        label={'done':'Команда принята','failed':'Отклонено','review':'Нужна ручная сверка'}[status]
        db.notify(actor,f'🖥 TwixMain · {label}\n{k}\n{answer}')
    return {'ok':True}

def console_job(db):
    for r in list(db.q("SELECT id FROM console_jobs WHERE status='running' AND expires<=?",now())):
        console_result(db,r['id'],'review','Нет ответа сервера. Автоповтор отключён.')
    for r in list(db.q("SELECT * FROM console_jobs WHERE status='queued' ORDER BY rowid LIMIT 20")):
        db.q("UPDATE console_jobs SET status='running',expires=? WHERE id=?",now()+90,r['id'])
        if r['actor'] not in db.admins or r['expires']<=now():
            console_result(db,r['id'],'failed','Подтверждение истекло или доступ отозван.')
            continue
        return dict(kind='console',id=r['id'],command=r['command'])
    return {}

def job(db,inventory=False,modern=False):
    res={'guards':[r[0] for r in db.q('SELECT uuid FROM characters WHERE factor=1 AND chest=1 AND uuid IS NOT NULL')]}
    if modern:
        res['ranks']=list(db.ranks())
        task=console_job(db)
        if task:return dict(res,**task)
    ts=now()
    o=db.one("""SELECT * FROM orders a WHERE status IN ('queued','running') AND ready<=? AND (? OR kind NOT IN ('gift','take'))
        AND NOT EXISTS(SELECT 1 FROM orders b WHERE b.uuid=a.uuid AND b.id<>a.id
        AND (b.status='review' OR (b.status='running' AND b.ready>?)))
        ORDER BY ready,created,rowid LIMIT 1""",ts,inventory,ts)
    if o:
        if modern and o['status']=='running' and o['kind']!='sync':
            res['reconcile']=True
        db.q("UPDATE orders SET status='running',ready=? WHERE id=?",ts+60,o['id'])
        body=json.loads(o['data']) or {}
        res.update({k:body[k] for k in ['command','days','target','expected','source'] if k in body})
        res.update({k:o[k] for k in ['id','uuid','kind','delta']})
    return res

def report(db,d):
    o=db.one("SELECT * FROM orders WHERE id=? AND uuid=? AND status='running'",d['id'],d['uuid'])
    s=d['status']
    if not o or s not in ('done','failed','review','wait'):return {}
    if s=='failed' and o['delta']>0:s='review'
    if s=='failed':
        promo=(json.loads(o['data']) or {}).get('promo')
        p=db.get('promo',promo)
        if promo and p:p['remaining']+=1;db.put('promo',promo,p)
    db.q('UPDATE orders SET status=?,ready=? WHERE id=?','queued' if s=='wait' else s,now()+15,o['id'])
    db.q('UPDATE characters SET balance=?,rank_name=?,synced=? WHERE uuid=?',number(d['balance'],0,2147483647),d['rank'],now(),d['uuid'])
    if s!='wait' and o['kind']!='sync':
        db.log(o['tg'],s,o['id'])
        if s=='review' and db.support:db.notify(db.support,'⚠ Сверьте заказ '+o['id'])
        if o['kind'] in ('adjust','gift','take'):
            data=json.loads(o['data'])
            if s=='failed' and o['kind']=='take':db.pop('taken',data['source'])
            msg={'done':'✓ Выполнено','failed':'Отказ сервера','review':'Требуется сверка'}[s]+' · '+o['title']
            if data.get('actor'):db.notify(data['actor'],msg+' · '+str(o['tg']))
            if s=='done':db.notify(o['tg'],msg)
        if s=='done' and o['kind'] in ['credit','bonus']:db.notify(o['tg'],f"💎 {db.player(o['uuid']).get('nick','')} · Зачислено {o['delta']} TwixCoin")
    return {}

def next_notice(db):
    ts=now()
    if db.get('system','noticePause'):return None
    due=[]
    for row in list(db.q("SELECT k,v FROM records WHERE bucket='notice'")):
        ad=json.loads(row['v']);k=row['k']
        if ad['actor'] not in db.admins or (not ad['minutes'] and ts-ad['due']>600):
            db.pop('notice',k);db.log(ad['actor'],'notice-expired',k)
        elif ad['enabled'] and ad['due']<=ts:due.append((ad['due'],k,ad))
    if not due:return None
    _,k,ad=min(due)
    if ad['minutes']:
        ad['due']=ts+60*ad['minutes']
        db.put('notice',k,ad)
    else:db.pop('notice',k)
    db.put('system','noticePause',1,8)
    db.log(ad['actor'],'notice-dispatched',k)
    return dict(parts=ad['parts'])

def backend(db,d):
    op=d['op'];id=d.get('uuid')
    if op=='linkHint':return hint(db,db.player(id))
    if op=='admit':
        u=db.player(id)
        if u and db.blocked(u['tg']):return {}
        g=db.get('gate',id)
        if not g or g['state']!=1 or (db.mandatory and not db.player(id).get('factor')):return {}
        db.put('closed',g['sid'],1,180);db.pop('gate',id)
        return {'ok':True}
    if op=='catalog':return catalog(db,d)
    if op=='consoleResult':return console_result(db,d['id'],d['status'],d['result'])
    if op=='poll':
        result=job(db,d.get('inventory')==1,d.get('protocol')==3)
        if d.get('protocol')==3 and d.get('announcements') is True:
            notice=next_notice(db)
            if notice:result['notice']=notice
        return result
    if op=='report':return report(db,d)
    if op=='chest':
        u=db.player(id)
        if u.get('factor') and u['chest'] and db.once('chest',digest(id+d['loc']),900) and db.once('chestburst',id,15):
            db.notify(u['tg'],f"⚠ Сундук открыт\n{d['nick']} · {d['loc']}")
    elif op=='stats':
        for uid,name,money,seconds,kills in d['rows']:
            for cat,v in [('money',money),('time',seconds),('kills',kills)]:
                db.q('INSERT OR REPLACE INTO scores VALUES(?,?,?,?)',cat,uid,name,float(v))
    elif op=='clans':
        db.q("DELETE FROM scores WHERE category='clan'");db.q("DELETE FROM records WHERE bucket='clan'")
        for cid,name,value,members in d['rows']:
            db.q("INSERT INTO scores VALUES('clan',?,?,?)",cid,name,value)
            for m in members:db.put('clan',m,cid)
    elif op=='buyer':
        h=digest(js([d['epoch'],d['rows']]))
        old=db.get('system','buyer')
        if old==h:return {}
        db.put('system','buyer',h)
        if not old:return {}
        parts=['🔮 Байер обновился\nСдача / покупка']
        for name,sell,buy in d['rows'].values():
            line='\n'+re.sub('§.','',name)[:120]+f'  ·  {sell} / {buy}'
            if len(parts[-1]+line)>850:parts.append('✦ Продолжение')
            parts[-1]+=line
        for r in db.q('SELECT tg FROM users WHERE buyer=1'):
            for i,part in enumerate(parts):
                p={'text':part,'_buyer':True,'reply_markup':{'inline_keyboard':[row(('Настройки','settings'))]}}
                db.send(r[0],p,'buyer' if not i else 'sendMessage',0,f'buyer:{h}:{i}')
    return {}

def mac(secret,prefix,body):
    return hmac.digest(secret.encode(),prefix.encode()+b'\n'+body,'sha256').hex()

def app(db,keys):
    if set(keys)!= {'main','lobby'} or len(set(keys.values()))!=2 or min(map(len,keys.values()))<32:
        raise RuntimeError('Нужны разные TWIX_LOBBY и TWIX_MAIN длиной от 32 символов')
    async def handle(request):
        if not request.secure:raise web.HTTPForbidden()
        h=request.headers;role=h.get('X-Role','');ts=h.get('X-Time','');n=h.get('X-Nonce','');sig=h.get('X-Mac','')
        if role not in keys or not re.fullmatch('[0-9]{10}',ts) or abs(now()-int(ts))>45 or not re.fullmatch('[a-f0-9-]{36}',n) or not re.fullmatch('[a-f0-9]{64}',sig):raise web.HTTPUnauthorized()
        raw=await request.read()
        if not hmac.compare_digest(sig,mac(keys[role],role+'\n'+ts+'\n'+n,raw)):raise web.HTTPUnauthorized()
        try:
            d=json.loads(raw)
            if not isinstance(d,dict) or d.get('op') not in (LOBBY if role=='lobby' else MAIN):raise web.HTTPForbidden()
            if d['op'] in (LOBBY-{'health'})|{'report','admit','chest','linkHint'} and str(uuid.UUID(d['uuid']))!=d['uuid']:raise ValueError
            with db.tx():
                if not db.once('nonce',n,120):raise web.HTTPConflict()
                if d['op']=='poll' and d.get('protocol')!=3:
                    result={'upgrade':'TwixMain v3'}
                else:result={'ok':True,'role':role} if d['op']=='health' else (lobby if role=='lobby' else backend)(db,d)
                data=js(result).encode()
        except (KeyError,ValueError,TypeError,AttributeError,Denied):raise web.HTTPBadRequest()
        return web.Response(body=data,content_type='application/json',headers={'X-Mac':mac(keys[role],'response\n'+n,data)})
    server=web.Application(client_max_size=2*1024*1024)
    server.router.add_post('/bridge.php',handle)
    server.router.add_post('/v1/bridge',handle)
    return server

def tls():
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    from setup_tls import paths
    ctx.load_cert_chain(*paths(),password=os.getenv('TLS_KEY_PASSWORD',''))
    return ctx

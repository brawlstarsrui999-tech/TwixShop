"""Russian Telegram screens. Routes never trust callback_data for permissions."""
import re,os,sqlite3,json
from urllib.parse import urlsplit
from storage import SEED_COMMANDS,DEFAULT,Denied,row,need,number,key,digest,otp,now
from bridge import decide

FIELDS={'name':'Название','description':'Описание','price':'Цена','image':'Фото','cat':'Категория','discount':'Скидка %','command':'Команды','target':'Группа','upgrade':'Зачёт','days':'Срок','active':'Публикация','deleted':'Удаление'}
STATUS={'invoice':'счёт','checkout':'оплата','done':'готово','review':'сверка','queued':'очередь','failed':'отказ','running':'обработка','cancel':'отменено'}
TOP={'money':'💰 Деньги','clan':'🏰 Казна кланов','time':'⌛ Онлайн','kills':'⚔ Убийства'}

def card(img,text,rows=None,home=True):
    buttons=list(rows or [])
    if home:buttons.append(row(('⌂ Главное меню','home')))
    return [img,text[:990],buttons]
def pages(rows,p,prefix):
    n=p*8;out=rows[n:n+8];nav=[]
    if p:nav.append(('‹ Назад',prefix+str(p-1)))
    if n+8<len(rows):nav.append(('Далее ›',prefix+str(p+1)))
    if nav:out.append(row(*nav))
    return out
def chart(db,u,k):
    need(k in TOP)
    uid=db.get('clan',u['uuid']) if k=='clan' else u['uuid']
    scores=db.q('SELECT * FROM scores WHERE category=? ORDER BY score DESC,uid LIMIT 10',k)
    lines=[]
    for i,r in enumerate(scores,1):
        v=f"{r['score']/3600:.1f} ч" if k=='time' else f"{r['score']:,.2f}".rstrip('0').rstrip('.').replace(',',' ')
        lines.append(f"{i}  {r['title'][:34]}  ·  {v}")
    rec=db.one('SELECT score FROM scores WHERE category=? AND uid=?',k,uid)
    pos='—'
    if rec:pos=db.one('SELECT COUNT(*)+1 n FROM scores WHERE category=? AND (score>? OR (score=? AND uid<?))',k,rec['score'],rec['score'],uid)['n']
    return '🏆 Топ-10 · '+TOP[k]+'\n\n'+('\n'.join(lines) or 'Ждём данные сервера')+f'\n\nВаше место · {pos}'

def account(db,t,v,w,z):
    need(t in db.admins)
    back=row(('‹ Управление','a'))
    if v=='stars':
        need(w in ('0','1'))
        db.live=w=='1'
        db.log(t,'stars-switch',db.live)
        return panel(db,t,'a')
    if v=='find':
        db.q("UPDATE users SET state='a:find' WHERE tg=?",t)
        return card('admin','🔎 Введите Telegram ID, UUID или точный игровой ник.',[back])
    if v=='users':
        p=number(w or 0,0)
        users=db.q('SELECT users.tg,c.nick FROM users LEFT JOIN characters c ON c.uuid=users.uuid ORDER BY users.tg LIMIT 9 OFFSET ?',8*p)
        rows=[row((f"{r['nick'] or 'Без привязки'} · {r['tg']}",f"a:user:{r['tg']}")) for r in users]
        nav=[]
        if p:nav.append(('‹ Назад',f'a:users:{p-1}'))
        if len(rows)>8:nav.append(('Далее ›',f'a:users:{p+1}'))
        return card('admin','👥 Аккаунты',[row(('🔎 Найти','a:find'))]+rows[:8]+([row(*nav)] if nav else [])+[back])
    if v=='confirm':
        pending=db.get('adminConfirm',t)
        need(pending and pending['key']==w,'Подтверждение устарело.')
        w=str(pending['tg'])
    uid=number(w,1,10**16-1)
    u=db.user(uid);need(u,'Аккаунт не найден.')
    if v=='user':
        selected=z or u['uuid']
        if selected:db.put('inspectPlayer',t,selected,900)
    else:selected=db.get('inspectPlayer',t)
    if selected and db.player(selected).get('tg')==uid:u=db.player(selected)
    prefix=f'a:user:{uid}:'+str(u['uuid'] or '')
    go=row(('‹ К игроку',prefix))
    blocked=db.blocked(uid)
    label=f"{u['nick'] or 'Без привязки'} · {uid}"
    if v=='user':
        db.refresh(u)
        lines=[f'👤 {label}',u['uuid'] or 'Minecraft не привязан',
               '⛔ Заблокирован' if blocked else '🟢 Доступ открыт',
               f"💎 {u['balance'] if u['balance'] is not None else '…'} TC · {u['rank_name']} · 2FA {'✓' if u['factor'] else '—'}"]
        for o in db.q("SELECT title,status,delta FROM orders WHERE tg=? AND uuid=? AND kind!='sync' ORDER BY rowid DESC LIMIT 5",uid,u['uuid']):
            lines.append(f"{o['title']} · {o['delta']:+} · {STATUS.get(o['status'],o['status'])}")
        rows=[row(('↻ Обновить',prefix),('👥 Аккаунты','a:users'))]
        for c in db.characters(uid):
            if c['uuid']!=u['uuid']:rows.append(row((c['nick'],f"a:user:{uid}:"+c['uuid'])))
        if u['uuid']:
            rows.extend([row(('＋ TwixCoin','a:add:'+w),('− TwixCoin','a:sub:'+w)),
                         row(('🎁 Выдать','a:gifts:'+w),('Изъять','a:takes:'+w))])
        if uid not in db.admins:rows.append(row(('Разблокировать' if blocked else 'Заблокировать',('a:unlock:' if blocked else 'a:lock:')+w)))
        return card('admin','\n'.join(lines),rows+[back])
    if v=='gifts':
        rows=[row((g['name'],f'a:gift:{w}:{i}')) for i,g in db.items('goods').items() if g['active'] and not g['deleted']]
        return card('admin','🎁 Бесплатная выдача · '+label,pages(rows,number(z or 0,0),f'a:gifts:{w}:')+[go])
    if v=='takes':
        p=number(z or 0,0)
        orders=list(db.q("""SELECT id,title FROM orders o WHERE tg=? AND uuid=? AND status='done' AND kind IN ('buy','gift')
            AND NOT EXISTS (SELECT 1 FROM records WHERE bucket='taken' AND k=o.id)
            ORDER BY rowid DESC LIMIT 9 OFFSET ?""",uid,u['uuid'],8*p))
        rows=[row((o['title']+' · '+o['id'][-6:],f"a:take:{uid}:{o['id']}")) for o in orders]
        nav=[]
        if p:nav.append(('‹ Назад',f'a:takes:{uid}:{p-1}'))
        if len(rows)>8:nav.append(('Далее ›',f'a:takes:{uid}:{p+1}'))
        return card('admin','Изъятие по выполненному заказу · '+label+('' if rows else '\nНет доступных выдач.'),rows[:8]+([row(*nav)] if nav else [])+[go])
    if v in ('add','sub') and not z:
        db.q("UPDATE users SET state=? WHERE tg=?",f'a:{v}:{uid}',t)
        return card('admin',('Начисление' if v=='add' else 'Списание')+' · '+label+'\nВведите сумму TwixCoin положительным числом.',[go])
    if v=='confirm':
        need(pending['uuid']==u['uuid'])
        action,argument=pending['action'],pending['argument']
    else:action,argument=v,z
    data=dict(actor=t)
    delta=0
    if action in ('lock','unlock'):
        need(uid not in db.admins and blocked==(action=='unlock'))
        title='Закрыть магазин и вход всем персонажам Telegram' if action=='lock' else 'Разблокировать аккаунт'
    elif action in ('add','sub'):
        delta=number(argument,1,99999999)*(1 if action=='add' else -1)
        title=f'Корректировка {delta:+} TC'
        if delta<0:
            reserved=db.one("SELECT COALESCE(SUM(-delta),0) n FROM orders WHERE uuid=? AND status IN ('queued','running','review') AND delta<0",u['uuid'])['n']
            need((u['balance'] or 0)>=reserved-delta,'Недостаточно свободных TC. Обновите профиль.')
    elif action=='gift':
        i=number(argument)
        b=db.price(u,i)
        data.update(b,cost=0,promo='',pct=0)
        title='Выдать бесплатно · '+db.get('goods',i)['name']
    elif action=='take':
        o=db.one("SELECT * FROM orders WHERE id=? AND tg=? AND uuid=? AND status='done' AND kind IN ('buy','gift')",argument,uid,u['uuid'])
        need(o and not db.get('taken',argument))
        b=json.loads(o['data'] or '{}')
        need(isinstance(b,dict) and ((b.get('target') and not b.get('command')) or b.get('command') in SEED_COMMANDS),'Составная или нестандартная выдача требует ручного изъятия.')
        data.update(source=argument,target=b.get('target',''),command=b.get('command',''),days=b.get('days',0))
        title='Изъять без возврата TC · '+o['title']
    else:raise Denied('Неизвестное действие')
    if v!='confirm':
        k=key()
        db.put('adminConfirm',t,dict(key=k,tg=uid,uuid=u['uuid'],action=action,argument=argument,data=data),180)
        return card('admin',f'{label}\n{title}\nПодтвердить действие?', [row(('✓ Подтвердить','a:confirm:'+k)),go])
    need(pending['data']==data,'Товар изменился.')
    db.pop('adminConfirm',t)
    if action in ('lock','unlock'):
        db.put('blocked',uid,action=='lock')
        db.q("UPDATE users SET state='' WHERE tg=?",uid)
        for c in db.characters(uid):
            for bucket in ('gate','reset'):db.pop(bucket,c['uuid'])
        db.notify(uid,'⛔ Доступ заблокирован. Для связи используйте /support.' if action=='lock' else '✓ Доступ восстановлен. /start')
        result='✓ Сохранено'
    else:
        order=db.order(u,'adjust' if delta else action,title,delta,data)
        if action=='take':db.put('taken',argument,order)
        result='⏳ В очереди · '+order
    db.log(t,'account-'+action,[uid,u['uuid'],argument,result])
    return card('admin',result,[go,back])

def preview(db,t,mode,value,product='',field=''):
    need(t in db.admins)
    k=key()
    draft=dict(id=k,mode=mode,value=value,product=product,field=field)
    if mode=='console':
        draft['value']=db.templates(value,True)
        title='🖥 Консоль TwixMain · выполнить сейчас?'
    elif mode=='ranks':
        names=value.split()
        need(len(names)==len(set(names)) and set(names)==set(db.ranks()),'Укажите каждую группу каталога ровно один раз.')
        draft['before']=list(db.ranks())
        title='👑 Порядок от низшего к высшему'
    else:
        g=db.get('goods',product)
        need(g and not g['deleted'] and field in ('target','command','deleted','active'))
        if field=='command' and value!='-':draft['value']=db.templates(value)
        draft['before']=digest(json.dumps(g,sort_keys=True))
        title=f"{g['name']} · {FIELDS[field]}"
    db.put('actionPreview',t,draft,180)
    return card('admin',title+'\n\n'+draft['value'],[row(('✓ Подтвердить','a:apply:'+k),('Отмена','a'))],False)

def tools_panel(db,t,v,w,z):
    need(t in db.admins)
    back=row(('‹ Управление','a'))
    catalog=db.get('system','catalog',{})
    if v=='apply':
        draft=db.get('actionPreview',t)
        need(draft and draft['id']==w,'Подтверждение устарело.')
        db.pop('actionPreview',t)
        mode=draft['mode'];value=draft['value']
        db.log(t,'approved',draft)
        if mode=='console':
            db.templates(value,True)
            db.q("INSERT INTO console_jobs(id,actor,command,status,expires) VALUES(?,?,?,'queued',?)",w,t,value,now()+120)
            return card('admin','⏳ Отправлено в очередь TwixMain · '+w,[back])
        if mode=='ranks':
            need(list(db.ranks())==draft['before'],'Каталог изменился.')
            db.put('system','rankOrder',value.split())
            return tools_panel(db,t,'ranks','','')
        i=draft['product']
        need(digest(json.dumps(db.get('goods',i),sort_keys=True))==draft['before'],'Товар уже изменён.')
        db.edit(i,draft['field'],value)
        return panel(db,t,'a:list' if db.get('goods',i)['deleted'] else 'a:item:'+str(i))
    if v=='console':
        need(catalog,'Нет свежего ответа TwixMain.')
        db.q("UPDATE users SET state='a:console' WHERE tg=?",t)
        return card('admin','🖥 Консоль сервера · TwixMain\nОтправьте одну игровую команду без / для предпросмотра. Не вводите пароли и ключи.\n\nРазрешённые команды\n'+', '.join(catalog['rules']),[back])
    if v=='ranks':
        db.q("UPDATE users SET state='a:ranks' WHERE tg=?",t)
        return card('admin','👑 Порядок привилегий\nПришлите названия через пробел от низшего ранга к высшему. Цены и сроки меняются в карточках товаров.\n\n'+' '.join(db.ranks()),[row(('Группы LuckPerms','a:groups')),back])
    if v=='group':
        options=db.get('groupPicker',t)
        need(options and options['product']==w and z in options['choices'])
        return preview(db,t,'edit',options['choices'][z],w,'target')
    need(catalog,'TwixMain не передал группы. Проверьте подключение и версию JAR.')
    groups=catalog['groups']
    page=number(z or 0,0)
    options={key():g for g in groups[page*8:page*8+8]}
    rows=[]
    if w:
        db.put('groupPicker',t,dict(product=w,choices=options),180)
        db.q("UPDATE users SET state=? WHERE tg=?",'a:field:'+w+':target',t)
        rows=[row((g,f'a:group:{w}:{k}')) for k,g in options.items()]
    nav=[]
    if page:nav.append(('‹ Назад',f'a:groups:{w}:{page-1}'))
    if (page+1)*8<len(groups):nav.append(('Далее ›',f'a:groups:{w}:{page+1}'))
    desc='Выберите группу или введите имя. Для очистки отправьте минус.' if w else '\n'.join(options.values())
    return card('admin',f"👑 LuckPerms · {len(groups)} групп · {now()-catalog['updated']} с назад\n"+desc,rows+([row(*nav)] if nav else [])+[back])

def notice_parts(text):
    need(0<len(text)<=650 and text.count('\n')<=8 and not re.search(r'[§\x00-\x09\x0b-\x1f\u202a-\u202e\u2066-\u2069]',text),'До 650 символов и 9 строк.')
    parts=[];start=0
    for m in re.finditer(r'\[([^\[\]\n]{1,80})\]\(([^()\s]+)\)',text):
        label,url=m.groups()
        parsed=urlsplit(url)
        need(label.strip() and url.startswith('https://') and parsed.hostname and parsed.username is None
             and re.fullmatch(r'[A-Za-z0-9.-]+',parsed.hostname) and (parsed.port or 443)==443
             and re.fullmatch(r"https://[a-zA-Z0-9._~:/?#&=+!%,$@*-]+",url)
             and not re.search(r'%(?![a-fA-F0-9]{2})',url),'Нужна HTTPS-ссылка без логина и пароля.')
        if m.start()>start:parts.append(dict(text=text[start:m.start()]))
        parts.append(dict(text=label,url=url))
        start=m.end()
    if start<len(text):parts.append(dict(text=text[start:]))
    need(all('](' not in p['text'] for p in parts),'Проверьте формат [текст](https://сайт).')
    return parts

def notices(db,t,action,k='',text=None):
    need(t in db.admins)
    back=row(('‹ Объявления','a:ads'))
    if action=='ads':
        rows=[row(('📢 Разовое','a:post'),('⏱ Автоматическое','a:auto'))]
        items=[]
        for r in db.q("SELECT k,v FROM records WHERE bucket='notice' ORDER BY rowid DESC"):
            ad=json.loads(r['v'])
            label='⏸' if not ad['enabled'] else (f"↻ {ad['minutes']} мин" if ad['minutes'] else '⏳')
            items.append(row((label+' · '+ad['body'].splitlines()[0][:32],'a:viewAd:'+r['k'])))
        return card('admin','✦ Объявления · основной сервер\nСообщения видят игроки онлайн.',rows+pages(items,number(k or 0,0),'a:ads:')+[row(('‹ Управление','a'))])
    if action in ('post','auto','editAd'):
        old=db.get('notice',k) if action=='editAd' else None
        need(action!='editAd' or old)
        auto=action=='auto' or bool(old and old['minutes'])
        if text is None:
            db.q("UPDATE users SET state=? WHERE tg=?",f'a:{action}:{k}',t)
            tip='Первой строкой укажите интервал в минутах (1–43200), ниже текст.' if auto else 'Отправьте текст сообщения.'
            return card('admin',tip+'\nСсылки необязательны. Пример\n\n'+('30\n' if auto else '')+'✦ Открывай [наш Telegram](https://t.me/twix_official_bot) и привязывай аккаунт!',[back])
        minutes=0
        if auto:
            n,_,text=text.partition('\n')
            minutes=number(n.strip(),1,43200)
        text=text.strip()
        ad=dict(body=text,parts=notice_parts(text),minutes=minutes,actor=t,enabled=True)
        token=key()
        db.put('adPreview',t,dict(id=token,ad=ad,edit=k if old else '',revision=old and old['revision']),180)
        title=f'Каждые {minutes} мин · первый показ через {minutes} мин' if minutes else 'Разовая отправка'
        links=[[dict(text='↗ '+p['text'][:50],url=p['url'])] for p in ad['parts'] if 'url' in p]
        need(len(links)<=5,'До пяти ссылок.')
        return card('admin','Предпросмотр · '+title+'\n\n✦ TWIXRPG • ОБЪЯВЛЕНИЕ\n'+text,links+[row(('✓ Подтвердить','a:saveAd:'+token),('Отмена','a:ads'))],False)
    if action=='saveAd':
        draft=db.get('adPreview',t)
        need(draft and draft['id']==k,'Подтверждение устарело.')
        ad=draft['ad'];uid=draft['edit'] or k
        if draft['edit']:need(db.get('notice',uid,{}).get('revision')==draft['revision'])
        db.pop('adPreview',t)
        ad.update(due=now()+60*ad['minutes'],revision=key())
        db.put('notice',uid,ad)
        db.log(t,'notice-save',[uid,ad])
        return card('admin','✓ Расписание сохранено' if ad['minutes'] else '✓ В очереди на отправку. Если сервер пуст, сообщение ждёт до 10 минут.',[back])
    ad=db.get('notice',k);need(ad,'Объявление уже снято.')
    if action=='deleteAd':
        return card('admin','Удалить объявление?\n'+ad['body'],[row(('Удалить','a:removeAd:'+k),('Отмена','a:ads'))])
    if action=='removeAd':
        db.pop('notice',k)
        return notices(db,t,'ads')
    if action=='toggleAd':
        need(ad['minutes'])
        ad.update(enabled=not ad['enabled'],due=now()+60*ad['minutes'],revision=key())
        db.put('notice',k,ad)
    rows=[row(('✎ Изменить','a:editAd:'+k),('Удалить','a:deleteAd:'+k))]
    if ad['minutes']:rows.append(row(('Пауза' if ad['enabled'] else 'Возобновить','a:toggleAd:'+k)))
    title=f"Каждые {ad['minutes']} мин" if ad['minutes'] else 'Разовое'
    return card('admin',title+(' · пауза' if not ad['enabled'] else '')+'\n\n'+ad['body'],rows+[back])

def panel(db,t,a,text='',photo=''):
    need(t in db.admins,'Доступ закрыт.')
    db.log(t,'admin',a)
    _,v,w,z=(a.split(':',3)+['','',''])[:4]
    back=row(('‹ Управление','a'))
    if v in ('ads','post','auto','editAd','viewAd','saveAd','toggleAd','deleteAd','removeAd'):return notices(db,t,v,w)
    if v in ('console','groups','group','ranks','apply'):return tools_panel(db,t,v,w,z)
    if v in ('users','find','user','add','sub','gifts','takes','gift','take','lock','unlock','confirm','stars'):
        return account(db,t,v,w,z)
    if not v:
        s=db.one("SELECT COUNT(*) n,COALESCE(-SUM(delta),0) tc FROM orders WHERE kind='buy' AND status='done'")
        return card('admin',f"✦ Управление TwixRPG\nПокупок · {s['n']} / {s['tc']} TC",[
            row(('👥 Аккаунты','a:users'),('⭐ Выключить Stars' if db.live else '⭐ Включить Stars','a:stars:'+str(int(not db.live)))),
            row(('📢 Объявления на сервере','a:ads')),
            row(('🖥 Консоль сервера','a:console'),('👑 Порядок групп','a:ranks')),
            row(('Каталог','a:list'),('Новый товар','a:goods')),row(('Категория','a:cat'),('Промокод','a:coupon')),
            row(('Баланс','a:adjust'),('Все заказы','sales:0')),row(('Рассылка','a:draft'),('Журнал','a:logs'))])
    if v=='list':
        rows=[row((('● ' if g['active'] else '○ ')+g['name'],f'a:item:{i}')) for i,g in db.items('goods').items() if not g['deleted']]
        return card('admin','Каталог · ○ скрыто',pages(rows,number(w or 0,0),'a:list:')+[back])
    if v=='item':
        g=db.get('goods',w);need(g and not g['deleted'])
        f=[(label,'a:field:'+w+':'+k) for k,label in FIELDS.items()]
        return card(g['image'],f"{g['name']} · {g['price']} TC\n{g['description']}\nГруппа · {g['target'] or '—'} · {g['days']} дн.\n{g['command']}",[row(*f[i:i+2]) for i in range(0,len(f),2)]+[back])
    if v=='send':
        draft=db.get('draft',t);need(draft and draft['id']==w)
        db.pop('draft',t);p=draft['payload']
        for u in db.q('SELECT tg FROM users'):
            db.send(u[0],p,'sendPhoto' if 'photo' in p else 'sendMessage',0,'cast:'+w)
        return card('admin','✓ Рассылка в очереди',[back])
    if v=='cancel':
        db.pop('draft',t);return card('admin','Рассылка отменена',[back])
    if v=='logs':
        lines=[f"{r['created']} · {r['actor']} · {r['action']}" for r in db.q('SELECT * FROM audit ORDER BY id DESC LIMIT 10')]
        return card('admin','Журнал UTC\n'+'\n'.join(lines),[back])
    tips={'goods':'Название нового товара','cat':'Название категории','coupon':'Код, процент и лимит. Например VOID 15 50','adjust':'Telegram ID, сумма со знаком и причина. Изменение сразу встанет в очередь.','draft':'Пришлите текст или фото с подписью. Кнопки добавьте ниже в формате\n---\nСайт | https://example.org'}
    if v=='field':
        g=db.get('goods',w);need(g and z in FIELDS)
        tip=FIELDS[z]+' · '+str(g[z])+'\nВведите значение. Переключатели 1 — да, 0 — нет.'
        if z=='target':return tools_panel(db,t,'groups',w,'')
        if z=='command':tip='Каждая команда с новой строки, до 12 строк и 800 символов. Метки {player}, {uuid}, {order}. Группа сохраняется. Для очистки отправьте минус.\nРазрешено TwixMain · '+', '.join(db.get('system','catalog',{}).get('rules',[]))
        if z=='cat':tip+='\n'+'\n'.join(f'{i} · {n}' for i,n in db.items('cat').items())
        if z=='image':tip+='\nОтправьте фото или имя файла без .png'
    else:need(v in tips);tip=tips[v]
    db.q('UPDATE users SET state=? WHERE tg=?',a,t)
    return card('admin',tip,[back])

def admin_input(db,t,a,text,photo):
    need(t in db.admins)
    _,v,w,z=(a.split(':',3)+['','',''])[:4]
    if v in ('post','auto','editAd'):return notices(db,t,v,w,text)
    if v=='console':return preview(db,t,'console',text)
    if v=='ranks':return preview(db,t,'ranks',text)
    if v=='field' and z in ('target','command','deleted','active'):
        need(0<len(text)<=800)
        return preview(db,t,'edit',text,w,z)
    db.log(t,'admin-input',[a,text,photo])
    rows=[row(('Управление','a'))]
    if v=='find':
        user=db.user(int(text)) if re.fullmatch('[0-9]{1,16}',text) else {}
        if not user:
            matches=list(db.q("SELECT tg,uuid FROM characters WHERE uuid=? OR nick=? COLLATE NOCASE LIMIT 2",text.lower(),text))
            need(len(matches)==1,'Уточните Telegram ID или UUID.')
            user=matches[0]
        return account(db,t,'user',str(user['tg']),user['uuid'] or '')
    if v in ('add','sub'):return account(db,t,v,w,str(number(text,1,99999999)))
    if v=='field':
        db.edit(w,z,'tg:'+photo if z=='image' and photo else text)
        if not db.get('goods',w)['deleted']:rows.insert(0,row(('К товару','a:item:'+w)))
    elif v in ['goods','cat']:
        need(0<len(text)<=48);i=max(db.items(v),default=0)+1
        db.put(v,i,dict(DEFAULT,name=text) if v=='goods' else text)
        if v=='goods':rows.insert(0,row(('Настроить',f'a:item:{i}')))
    elif v=='coupon':
        p=text.upper().split()
        need(len(p)==3 and re.fullmatch('[A-Z0-9_-]{3,24}',p[0]) and not db.get('promo',p[0]))
        db.put('promo',p[0],dict(percent=number(p[1],1,99),remaining=number(p[2],1,999999)))
    elif v=='adjust':
        p=text.split(maxsplit=2);need(len(p)==3 and len(p[2])<=300)
        n=number(p[1],-99999999,99999999);need(n)
        db.order(db.user(number(p[0],1,10**16-1)),'adjust','Корректировка',n,dict(actor=t,reason=p[2]))
    elif v=='draft':
        msg,_,urls=text.partition('\n---\n')
        need((photo or msg) and len(msg)<=850,'До 850 символов.')
        links=[]
        for line in urls.splitlines():
            title,_,url=line.partition('|');url=url.strip()
            need(0<len(title.strip())<=50 and len(links)<6 and len(url)<=512 and url.startswith('https://') and urlsplit(url).hostname and not re.search(r'\s',url),'Проверьте HTTPS-ссылки.')
            links.append([dict(text=title.strip(),url=url)])
        p=dict(photo=photo,caption=msg) if photo else dict(text=msg)
        if links:p['reply_markup']=dict(inline_keyboard=links)
        k=key();db.put('draft',t,dict(id=k,payload=p),900)
        return card('tg:'+photo if photo else 'admin','Предпросмотр рассылки\n\n'+msg,links+[row(('Отправить всем','a:send:'+k),('Отмена','a:cancel'))])
    else:raise Denied()
    return card('admin','✓ Сохранено',rows)

def ticket(db,t,state,text,photo):
    need((text or photo) and len(text)<=900 and db.once('helpRate',t,4),'Пришлите текст или фото с подписью до 900 символов. Интервал 4 секунды.')
    if state=='support':
        dest=db.support;need(dest,'Поддержка пока не настроена.')
        k=key();case=dict(user=t,status='open',messages=[])
        buttons=[row(('Ответить','reply:'+k),('Закрыть','close:'+k))]
        title=f'💬 Обращение {t}'
    else:
        k=state.split(':')[1];case=db.get('ticket',k)
        need(t==db.support and case and case['status']!='closed')
        dest=case['user'];case['status']='answered'
        buttons=[row(('Ещё вопрос','help'))];title='✦ Поддержка TwixRPG'
        db.log(t,'reply',k)
    case['messages'].append([t,now(),text,photo]);db.put('ticket',k,case)
    msg=title+'\n'+text
    p=dict(photo=photo,caption=msg) if photo else dict(text=msg)
    p['reply_markup']=dict(inline_keyboard=buttons)
    db.send(dest,p,'sendPhoto' if photo else 'sendMessage',5)
    return card('help','✓ Сообщение принято · №'+k)

def screen(db,u,a,text='',photo=''):
    t=u['tg'];id=u['uuid'];state=u['state']
    def ask(s):db.q('UPDATE users SET state=? WHERE tg=?',s,t)
    ask('')
    if t in db.admins and not a.startswith('a:saveAd:'):db.pop('adPreview',t)
    if t in db.admins and not a.startswith('a:apply:'):db.pop('actionPreview',t)
    if t in db.admins and not a.startswith('a:confirm:'):db.pop('adminConfirm',t)
    if db.blocked(t):
        if a=='help' or (not a and text in ('/support','/paysupport')):a='help'
        elif not a and state=='support' and not text.startswith('/'):return ticket(db,t,state,text,photo)
        else:return card('help','⛔ Аккаунт заблокирован.',[row(('Поддержка','help'))],False)
    if not a:
        cmd=text.split(' ',1)[0].split('@')[0]
        if cmd in ['/start','/menu','/cancel']:a='home'
        elif cmd=='/admin':a='a'
        elif cmd in ['/paysupport','/support']:a='help'
        elif state=='bind':
            db.bind(u,text);return card('profile','✓ Аккаунт привязан',[row(('Кабинет','me'))])
        elif state=='promo':
            c=text.upper();need(re.fullmatch('[A-Z0-9_-]{3,24}',c) and db.get('promo',c,{}).get('remaining',0)>0,'Промокод недействителен.')
            db.q('UPDATE characters SET promo=? WHERE uuid=?',c,id)
            return card('coins','✦ Промокод применён')
        elif state=='support' or state.startswith('reply:'):return ticket(db,t,state,text,photo)
        elif state=='amount':a='invoice:'+str(number(text,1,10000))
        elif state.startswith('a:'):return admin_input(db,t,state,text,photo)
        else:a='home'
    name,v,w=(a.split(':',2)+['',''])[:3]
    if name=='a':return panel(db,t,a)
    if name=='home':
        rows=[row(('👤 Личный кабинет','me'),('💎 Пополнить TwixCoin','coins')),
              row(('👑 Привилегии','c:1'),('⚔️ Предметы','c:2')),
              row(('✦ Другие услуги','c:3'),('📜 История покупок','history:0')),
              row(('🏆 Топы','tops'),('⚙ Настройки','settings')),
              row(('🌐 Информация о сервере','info'),('💬 Поддержка','help'))]
        return card('home','✦ TwixRPG · Магазин Пустоты\n\nДобро пожаловать, '+(u['nick'] or 'путник')+'!',rows,False)
    if name=='characters':
        chars=db.characters(t)
        rows=[row((('✓ ' if c['uuid']==id else '▫ ')+c['nick'],'switch:'+c['uuid'])) for c in chars]
        if len(chars)<3:rows.append(row(('＋ Привязать персонажа','addMC')))
        return card('profile',f'👤 Мои персонажи · {len(chars)}/3\nВыберите аккаунт для покупок и настроек.',rows)
    if name=='addMC':
        need(len(db.characters(t))<3,'Уже привязано три персонажа.')
        ask('bind')
        return card('profile','Войдите нужным персонажем в лобби, выполните /twixlink и отправьте код сюда в течение 5 минут.',[row(('Назад','characters'))])
    if name=='switch':
        db.select_player(t,v)
        return screen(db,db.user(t),'me')
    if name=='me':
        if not id:
            ask('bind');return card('profile','👤 Личный кабинет\nВойдите в лобби, выполните /twixlink и отправьте сюда свой код в течение 5 минут.')
        db.refresh(u);bal=u['balance'] if u['balance'] is not None else '…'
        rank='Игрок' if u['rank_name']=='default' else u['rank_name'].replace('~','⏳ ').title()
        return card('avatar:'+id,f"👤 {u['nick']}  ·  {rank}\n💎 {bal} TwixCoin\nID · {t}\nПромокод · {u['promo'] or '—'}",
            [row((f'👥 Мои персонажи · {len(db.characters(t))}/3','characters')),row(('↻ Обновить','me'),('Промокод','promo')),row(('Защита','settings'),('Операции','history:0'))])
    if name in ['settings','buyer','chest']:
        if name!='settings':
            if name=='chest':need(u['factor'],'Включите 2FA.')
            if name=='chest':db.q('UPDATE characters SET chest=1-chest WHERE uuid=?',id)
            else:db.q('UPDATE users SET buyer=1-buyer WHERE tg=?',t)
            u=db.user(t)
        rows=[row(('🔮 Байер · '+('вкл' if u['buyer'] else 'выкл'),'buyer'))]
        if id:
            rows.append(row(('Отключить 2FA' if u['factor'] else 'Включить 2FA','factor')))
            if u['factor']:rows.append(row(('Охрана сундуков · '+('вкл' if u['chest'] else 'выкл'),'chest')))
            rows.append(row(('Сменить пароль в игре','reset')))
        rows.append(row(('Восстановление доступа','help')))
        return card('settings',f"⚙ Настройки · {u['nick'] or 'Telegram'}\n\n10 TwixCoin за первое включение 2FA только на первом привязанном персонаже. При потере доступа обратитесь в поддержку.",rows)
    if name in ['factor','reset']:
        need(id);k=key()
        need(not (db.mandatory and u['factor'] and name=='factor'),'2FA обязательна.')
        db.put('security',t,[k,name,u['factor'],id],120)
        s='Получить одноразовый код смены пароля?' if name=='reset' else ('Отключить подтверждение входа?' if u['factor'] else 'Подтверждать вход через Telegram?')
        return card('settings',u['nick']+' · '+s,[row(('Подтверждаю','secure:'+k),('Отмена','cancelSecurity'))])
    if name=='cancelSecurity':db.pop('security',t);return card('settings','Отменено')
    if name=='secure':
        s=db.get('security',t);need(id and s and s[0]==v and s[2:]==[u['factor'],id])
        db.pop('security',t)
        if s[1]=='factor':
            need(not(db.mandatory and u['factor']))
            db.factor(u,not u['factor']);msg='2FA отключена' if u['factor'] else '🔐 2FA включена'
        else:
            need(db.once('resetRate',id,60),'Повторите через минуту.')
            c=otp();db.put('reset',id,digest(c),180)
            msg=f'🔐 В лобби введите /twixreset\nКод на 3 минуты · {c}\nПароль вводите только в игре. Никому не сообщайте код.'
        return card('settings',msg,[row(('Настройки','settings'))])
    if name=='stopRecovery':
        need(db.player(v or id).get('tg')==t);db.pop('recovery',v or id);db.log(t,'recovery-cancel')
        return card('settings','Восстановление отменено')
    if name in ['allow','deny']:
        need(any(decide(db,c,v,name=='allow') for c in db.characters(t)),'Запрос истёк.')
        return card('settings','✓ Вход разрешён' if name=='allow' else 'Вход отклонён')
    if name=='help':
        ask('support');return card('help','💬 Поддержка\nОпишите вопрос одним сообщением или отправьте фото с подписью. Не передавайте пароли и коды.')
    if name in ['reply','close']:
        case=db.get('ticket',v);need(t==db.support and case)
        db.log(t,name,v)
        if name=='close':
            case['status']='closed';db.put('ticket',v,case);return card('help','Обращение закрыто')
        need(case['status']!='closed')
        ask('reply:'+v);return card('help','Введите ответ или приложите фото для '+str(case['user']))
    if name=='info':return card('info','🌐 TwixRPG · Java 1.21.11\n'+os.getenv('SERVER_ADDRESS','Адрес уточняется'))
    if name=='tops':return card(v or 'ranks',chart(db,u,v) if v else '🏆 Рейтинги TwixRPG',[row((label,'tops:'+k)) for k,label in TOP.items()])
    if name=='promo':ask('promo');return card('coins','Отправьте промокод. Применится большая скидка.')
    if name=='coins':
        if not db.live:return card('coins','⭐ Пополнение временно отключено.',[row(('Связаться с поддержкой','help'))])
        rows=[row((f'{n} ⭐','invoice:'+str(n))) for n in [50,100,250,500,1000]]
        rows.append(row(('Своя сумма','amount'),('Связаться с поддержкой','help')))
        return card('coins',f'💎 TwixCoin · Telegram Stars · {u["nick"] or "—"}\n1 ⭐ = {db.rate} TC\n500 ⭐ · +5%   /   1000 ⭐ · +10%',rows)
    if name=='amount':ask('amount');return card('coins','Введите количество звёзд от 1 до 10000.')
    if name=='invoice':
        n=number(v,1,10000);coins=n*db.rate*(110 if n>=1000 else 105 if n>=500 else 100)//100
        k=db.order(u,'credit','Telegram Stars',coins,status='invoice',stars=n)
        return card('coins',f"{u['nick']} · {n} ⭐ → {coins} TwixCoin\nНачисление после подтверждения Telegram.",[row(('Оплатить звёздами','pay:'+k)),row(('Связаться с поддержкой','help'))])
    if name=='pay':
        if not db.live:return card('coins','Реальные платежи отключены.',[row(('Связаться с поддержкой','help'))])
        o=db.one("SELECT * FROM orders WHERE id=? AND tg=? AND uuid=? AND status='invoice' AND created>?",v,t,id,now()-1800)
        need(o and db.once('invoice',v))
        db.send(t,dict(title='TwixCoin',description=f"{u['nick']} · {o['delta']} TwixCoin",payload=v,currency='XTR',provider_token='',prices=[dict(label='TwixCoin',amount=o['stars'])]),'sendInvoice',5,'invoice'+v)
        return card('coins','Счёт в очереди на отправку.')
    if name=='c':
        i=number(v);rows=[]
        ranks=list(db.ranks())
        for k,g in sorted(db.items('goods').items(),key=lambda pair:ranks.index(pair[1]['target']) if pair[1]['target'] in ranks else len(ranks)):
            if g['active'] and not g['deleted'] and g['cat']==i:
                rows.append(row((f"{g['name']} · {g['price']} TC",f'g:{k}')))
        if i==3:rows.extend(row((n,f'c:{k}')) for k,n in db.items('cat').items() if k>3)
        return card({1:'ranks',2:'items'}.get(i,'services'),db.get('cat',i,'Каталог'),pages(rows,number(w or 0,0),f'c:{i}:'))
    if name in ('g','buy'):
        i=number(v);b=db.price(u,i);g=db.get('goods',i)
        msg=f"{g['name']}\n\n{g['description']}"
        if g['days']:msg+=f"\nСрок · {g['days']} дней"
        msg+=f"\nСкидка · {b['pct']}%\nИтого · {b['cost']} TwixCoin"
        if name=='buy':
            need(id and now()-u['synced']<=180,'Обновите личный кабинет.')
            k=key();db.put('quote',t,dict(id=k,body=b,uuid=id),600)
            msg+='\nПодтвердите покупку для '+u['nick']
            rows=[row(('Подтвердить','confirm:'+k),('Отмена','cancelBuy'))]
        else:rows=[row(('Купить','buy:'+v),('‹ Каталог','c:'+str(g['cat'])))]
        return card(g['image'],msg,rows)
    if name=='cancelBuy':db.pop('quote',t);return card('history','Покупка отменена')
    if name=='confirm':return card('history','Заказ в очереди · '+db.buy(u,v),[row(('История','history:0'))])
    if name in ('sales','history'):
        if name=='sales':
            need(t in db.admins);db.log(t,'sales')
        offset=number(v or 0,0)
        orders=list(db.q("SELECT * FROM orders WHERE kind<>'sync' AND ((tg=? AND uuid=?) OR ?) ORDER BY created DESC,rowid DESC LIMIT 7 OFFSET ?",t,id,name=='sales',offset))
        lines=['📜 Операции'+(' · '+u['nick'] if name=='history' and id else '')]
        for o in orders[:6]:
            lines.append(f"{o['title']} · {o['delta']:+} TC · {STATUS.get(o['status'],'архив')}\n{o['id']}"+(f" · {o['tg']}" if name=='sales' else ''))
        nav=[('Сначала',name+':0')]
        if len(orders)>6:nav.append(('Далее',name+':'+str(offset+6)))
        return card('history','\n\n'.join(lines),[row(*nav)])
    raise Denied()

def process(db,event):
    """Commit offset, order and outbound intent together. Caller owns transaction."""
    seq=event['update_id']
    db.put('system','offset',seq+1)
    if not db.once('updates',seq,604800):return
    if 'pre_checkout_query' in event:
        p=event['pre_checkout_query'];ok=db.payment(p['from']['id'],p,False)
        answer=dict(pre_checkout_query_id=p['id'],ok=ok)
        if not ok:answer['error_message']='Счёт недоступен. Создайте новый.'
        db.send(0,answer,'answerPreCheckoutQuery',100,'checkout:'+p['id'])
        return
    cb=event.get('callback_query')
    m=(cb or event).get('message',{})
    t=(cb or m).get('from',{}).get('id')
    if not t or m.get('chat',{}).get('type')!='private' or m['chat']['id']!=t:return
    db.q('INSERT OR IGNORE INTO users(tg) VALUES(?)',t)
    if not cb and 'successful_payment' in m:
        if db.payment(t,m['successful_payment'],True):db.notify(t,'⭐ Оплата получена. Начисление в очереди.')
        return
    a=cb.get('data','') if cb else ''
    rate=[x for x in db.get('rate',t,[]) if x>now()-10]
    if len(rate)>=12 and not a.startswith(('deny:','allow:')):return
    db.put('rate',t,rate[-12:]+[now()],11)
    if cb:db.send(0,dict(callback_query_id=cb['id']),'answerCallbackQuery',20)
    text=(m.get('text') or m.get('caption') or '').strip() if not cb else ''
    photo=m['photo'][-1]['file_id'] if not cb and m.get('photo') else ''
    u=db.user(t)
    if not cb and u['state']=='bind' and not text.startswith('/') and not db.once('bindTry',t,3):return
    db.q('SAVEPOINT route')
    try:view=screen(db,u,a,text,photo)
    except (Denied,ValueError,sqlite3.IntegrityError) as ex:
        db.q('ROLLBACK TO route')
        if a.startswith('a:') or text=='/admin':db.log(t,'denied',a)
        view=card('profile',str(ex) if isinstance(ex,Denied) else 'Проверьте введённое значение.',[row(('Личный кабинет','me'))])
    finally:db.q('RELEASE route')
    # A reset code must not be persisted in plaintext.
    if a.startswith('secure:') and '/twixreset' in view[1]:
        return (t,view)
    db.q("UPDATE outbox SET status='skip',params='{}' WHERE method='panel' AND status='new' AND dest=?",t)
    fresh=not cb and text.split(' ',1)[0].split('@')[0]=='/start'
    db.send(t,dict(view=view),'startPanel' if fresh else 'panel',4)

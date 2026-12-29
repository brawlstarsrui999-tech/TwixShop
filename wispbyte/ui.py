"""Russian Telegram screens. Routes never trust callback_data for permissions."""
import re,json,os,sqlite3
from urllib.parse import urlsplit
from storage import RANKS,COMMANDS,DEFAULT,Denied,button,row,need,number,key,digest,otp,now
from bridge import decide

FIELDS={'name':'Название','description':'Описание','price':'Цена','image':'Фото','cat':'Категория','discount':'Скидка %','command':'Команда','target':'Группа','upgrade':'Зачёт','days':'Срок','active':'Публикация','deleted':'Удаление'}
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

def panel(db,t,a,text='',photo=''):
    need(t in db.admins,'Доступ закрыт.')
    db.log(t,'admin',a)
    _,v,w,z=(a.split(':',3)+['','',''])[:4]
    back=row(('‹ Управление','a'))
    if not v:
        s=db.one("SELECT COUNT(*) n,COALESCE(-SUM(delta),0) tc FROM orders WHERE kind='buy' AND status='done'")
        return card('admin',f"✦ Управление TwixRPG\nПокупок · {s['n']} / {s['tc']} TC",[
            row(('Каталог','a:list'),('Новый товар','a:goods')),row(('Категория','a:cat'),('Промокод','a:coupon')),
            row(('Баланс','a:adjust'),('Все заказы','sales:0')),row(('Рассылка','a:draft'),('Журнал','a:logs'))])
    if v=='list':
        rows=[row((('● ' if g['active'] else '○ ')+g['name'],f'a:item:{i}')) for i,g in db.items('goods').items() if not g['deleted']]
        return card('admin','Каталог · ○ скрыто',pages(rows,number(w or 0,0),'a:list:')+[back])
    if v=='item':
        g=db.get('goods',w);need(g and not g['deleted'])
        f=[(label,'a:field:'+w+':'+k) for k,label in FIELDS.items()]
        return card(g['image'],f"{g['name']} · {g['price']} TC\n{g['description']}\n{g['target'] or g['command']}",[row(*f[i:i+2]) for i in range(0,len(f),2)]+[back])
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
        if z=='target':tip+='\n'+', '.join(RANKS)
        if z=='command':tip+='\n'+'\n'.join(COMMANDS)
        if z=='cat':tip+='\n'+'\n'.join(f'{i} · {n}' for i,n in db.items('cat').items())
        if z=='image':tip+='\nОтправьте фото или имя файла без .png'
    else:need(v in tips);tip=tips[v]
    db.q('UPDATE users SET state=? WHERE tg=?',a,t)
    return card('admin',tip,[back])

def admin_input(db,t,a,text,photo):
    need(t in db.admins)
    _,v,w,z=(a.split(':',3)+['','',''])[:4]
    db.log(t,'admin-input',[a,text,photo])
    rows=[row(('Управление','a'))]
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
    if not a:
        cmd=text.split(' ',1)[0].split('@')[0]
        if cmd in ['/start','/menu','/cancel']:a='home'
        elif cmd=='/admin':a='a'
        elif cmd in ['/paysupport','/support']:a='help'
        elif state=='bind':
            db.bind(u,text);return card('profile','✓ Аккаунт привязан',[row(('Кабинет','me'))])
        elif state=='promo':
            c=text.upper();need(re.fullmatch('[A-Z0-9_-]{3,24}',c) and db.get('promo',c,{}).get('remaining',0)>0,'Промокод недействителен.')
            db.q('UPDATE users SET promo=? WHERE tg=?',c,t)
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
    if name=='me':
        if not id:
            ask('bind');return card('profile','👤 Личный кабинет\nВойдите в лобби, выполните /twixlink и отправьте сюда свой код в течение 5 минут.')
        db.refresh(u);bal=u['balance'] if u['balance'] is not None else '…'
        rank='Игрок' if u['rank_name']=='default' else u['rank_name'].replace('~','⏳ ').title()
        return card('avatar:'+id,f"👤 {u['nick']}  ·  {rank}\n💎 {bal} TwixCoin\nID · {t}\nПромокод · {u['promo'] or '—'}",
            [row(('↻ Обновить','me'),('Промокод','promo')),row(('Защита','settings'),('Операции','history:0'))])
    if name in ['settings','buyer','chest']:
        if name!='settings':
            if name=='chest':need(u['factor'],'Включите 2FA.')
            db.q(f'UPDATE users SET {name}=1-{name} WHERE tg=?',t);u=db.user(t)
        rows=[row(('🔮 Байер · '+('вкл' if u['buyer'] else 'выкл'),'buyer'))]
        if id:
            rows.append(row(('Отключить 2FA' if u['factor'] else 'Включить 2FA','factor')))
            if u['factor']:rows.append(row(('Охрана сундуков · '+('вкл' if u['chest'] else 'выкл'),'chest')))
            rows.append(row(('Сменить пароль в игре','reset')))
        rows.append(row(('Восстановление доступа','help')))
        return card('settings','⚙ Настройки\n\nЗа первое подключение 2FA — 10 TwixCoin. При потере доступа обратитесь в поддержку.',rows)
    if name in ['factor','reset']:
        need(id);k=key()
        need(not (db.mandatory and u['factor'] and name=='factor'),'2FA обязательна.')
        db.put('security',t,[k,name,u['factor'],id],120)
        s='Получить одноразовый код смены пароля?' if name=='reset' else ('Отключить подтверждение входа?' if u['factor'] else 'Подтверждать вход через Telegram?')
        return card('settings',s,[row(('Подтверждаю','secure:'+k),('Отмена','cancelSecurity'))])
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
        need(id);db.pop('recovery',id);db.log(t,'recovery-cancel')
        return card('settings','Восстановление отменено')
    if name in ['allow','deny']:
        need(decide(db,u,v,name=='allow'),'Запрос истёк.')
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
        rows=[row((f'{n} ⭐','invoice:'+str(n))) for n in [50,100,250,500,1000]]
        rows.append(row(('Своя сумма','amount'),('Связаться с поддержкой','help')))
        return card('coins',f'💎 TwixCoin · Telegram Stars\n1 ⭐ = {db.rate} TC\n500 ⭐ · +5%   /   1000 ⭐ · +10%'+('' if db.live else '\nПлатежи отключены для проверки.'),rows)
    if name=='amount':ask('amount');return card('coins','Введите количество звёзд от 1 до 10000.')
    if name=='invoice':
        n=number(v,1,10000);coins=n*db.rate*(110 if n>=1000 else 105 if n>=500 else 100)//100
        k=db.order(u,'credit','Telegram Stars',coins,status='invoice',stars=n)
        return card('coins',f'{n} ⭐ → {coins} TwixCoin\nНачисление после подтверждения Telegram.',[row(('Оплатить звёздами','pay:'+k)),row(('Связаться с поддержкой','help'))])
    if name=='pay':
        if not db.live:return card('coins','Реальные платежи отключены.',[row(('Связаться с поддержкой','help'))])
        o=db.one("SELECT * FROM orders WHERE id=? AND tg=? AND uuid=? AND status='invoice' AND created>?",v,t,id,now()-1800)
        need(o and db.once('invoice',v))
        db.send(t,dict(title='TwixCoin',description=f"{o['delta']} TwixCoin",payload=v,currency='XTR',provider_token='',prices=[dict(label='TwixCoin',amount=o['stars'])]),'sendInvoice',5,'invoice'+v)
        return card('coins','Счёт в очереди на отправку.')
    if name=='c':
        i=number(v);rows=[]
        for k,g in db.items('goods').items():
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
            k=key();db.put('quote',t,dict(id=k,body=b),600)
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
        orders=list(db.q("SELECT * FROM orders WHERE kind<>'sync' AND (tg=? OR ?) ORDER BY created DESC,rowid DESC LIMIT 7 OFFSET ?",t,name=='sales',offset))
        lines=['📜 Операции']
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
    db.send(t,dict(view=view),'panel',4)

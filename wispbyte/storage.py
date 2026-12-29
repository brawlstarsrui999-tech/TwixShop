"""SQLite. All mutations happen in synchronous transactions on one event loop."""
import json, os, sqlite3, secrets, time, hashlib, re
from pathlib import Path
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parent
SEED_PRICES={'coal':25,'iron':75,'gold':150,'diamond':300,'emerald':399,'netherite':499}
SEED_COMMANDS=['spawnerpickaxe:givespawnerpick {player}','minecraft:give {player} minecraft:amethyst_shard 16','minecraft:experience add {player} 5 levels']
DEFAULT=dict(name='Товар',description='',price=1,cat=2,image='items',active=0,deleted=0,discount=0,target='',command='',upgrade=0,days=0)

def now(): return int(time.time())
def js(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def key():return secrets.token_hex(12)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def otp():return secrets.token_hex(6).upper()
def button(label,data):return {'text':label,'callback_data':data}
def row(*pairs):return [button(*x) for x in pairs]
class Denied(Exception):pass
def need(cond,msg='Действие недоступно. Обновите меню.'):
    if not cond:raise Denied(msg)
def number(v,lo=1,hi=10**8):
    need(re.fullmatch('[+-]?[0-9]{1,16}',str(v)) and lo<=int(v)<=hi,f'Введите число от {lo} до {hi}.')
    return int(v)

class DB:
    def __init__(self,path,seed=True,worker=True):
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        self.conn=sqlite3.connect(path,timeout=10,isolation_level=None)
        self.conn.row_factory=sqlite3.Row
        columns={r[1] for r in self.conn.execute("PRAGMA table_info(users)")}
        if columns and "rank_name" not in columns:
            self.conn.close()
            raise RuntimeError("Старая схема. Перенесите данные через manage.py import-python в новый TWIX_DB.")
        self.conn.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=FULL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS users(tg INTEGER PRIMARY KEY,uuid TEXT UNIQUE,nick TEXT,
        balance INTEGER CHECK(balance>=0),rank_name TEXT DEFAULT 'default',synced INTEGER DEFAULT 0,
        panel INTEGER,state TEXT DEFAULT '',factor INTEGER DEFAULT 0,buyer INTEGER DEFAULT 0,chest INTEGER DEFAULT 1,promo TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS characters(
            uuid TEXT PRIMARY KEY,tg INTEGER NOT NULL REFERENCES users(tg),nick TEXT,
            balance INTEGER CHECK(balance>=0),rank_name TEXT DEFAULT 'default',
            synced INTEGER DEFAULT 0,factor INTEGER DEFAULT 0,chest INTEGER DEFAULT 1,promo TEXT DEFAULT '');
        CREATE INDEX IF NOT EXISTS by_owner ON characters(tg);
        CREATE TABLE IF NOT EXISTS first_link(tg INTEGER PRIMARY KEY,uuid TEXT NOT NULL);
        INSERT OR IGNORE INTO characters SELECT uuid,tg,nick,balance,rank_name,synced,factor,chest,promo
            FROM users WHERE uuid IS NOT NULL;
        INSERT OR IGNORE INTO first_link SELECT tg,uuid FROM users WHERE uuid IS NOT NULL;
        CREATE TRIGGER IF NOT EXISTS import_character AFTER INSERT ON users WHEN NEW.uuid IS NOT NULL BEGIN
            INSERT INTO characters VALUES(NEW.uuid,NEW.tg,NEW.nick,NEW.balance,NEW.rank_name,NEW.synced,NEW.factor,NEW.chest,NEW.promo);
            INSERT OR IGNORE INTO first_link VALUES(NEW.tg,NEW.uuid);
        END;
        CREATE TRIGGER IF NOT EXISTS limit_characters BEFORE INSERT ON characters
            WHEN (SELECT count(*) FROM characters WHERE tg=NEW.tg)>=3 AND NOT EXISTS(SELECT 1 FROM characters WHERE uuid=NEW.uuid)
            BEGIN SELECT RAISE(ABORT,'limit'); END;
        CREATE TABLE IF NOT EXISTS records(bucket TEXT,k TEXT,v TEXT,expires INTEGER DEFAULT 0,PRIMARY KEY(bucket,k));
        CREATE INDEX IF NOT EXISTS expiry ON records(expires);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,tg INTEGER REFERENCES users,uuid TEXT NOT NULL,kind TEXT,title TEXT,
        delta INTEGER,data TEXT,status TEXT,stars INTEGER DEFAULT 0,charge TEXT UNIQUE,created INTEGER,ready INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS tasks ON orders(status,ready);
        CREATE INDEX IF NOT EXISTS history ON orders(tg,created);
        CREATE INDEX IF NOT EXISTS account ON orders(uuid,status);
        CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT,dedup TEXT UNIQUE,dest INTEGER,method TEXT,
        params TEXT,status TEXT DEFAULT 'new',due INTEGER DEFAULT 0,priority INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS queue ON outbox(status,priority,due);
        CREATE TABLE IF NOT EXISTS scores(category TEXT,uid TEXT,title TEXT,score REAL,PRIMARY KEY(category,uid));
        CREATE INDEX IF NOT EXISTS chart ON scores(category,score);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor INTEGER,action TEXT,details TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS console_jobs(id TEXT PRIMARY KEY,actor INTEGER NOT NULL,command TEXT NOT NULL,
        status TEXT NOT NULL,expires INTEGER NOT NULL,result TEXT DEFAULT '');
        CREATE INDEX IF NOT EXISTS console_queue ON console_jobs(status,expires);
        CREATE TABLE IF NOT EXISTS incidents(charge TEXT PRIMARY KEY,tg INTEGER,payload TEXT,amount INTEGER,created INTEGER);
        """)
        self.admins={int(x) for x in os.getenv('ADMIN_IDS','').split(',') if x.strip()}
        self.support=int(os.getenv('SUPPORT_ID','0'))
        self.mandatory=os.getenv('REQUIRE_2FA','0')=='1'
        self.rate=number(os.getenv('TC_RATE','1'),1,1000)
        with self.tx():
            if worker:self.q("UPDATE outbox SET status='review' WHERE status='sending'")
            if seed and not self.items('cat'):self.seed()
    @contextmanager
    def tx(self):
        self.q('BEGIN IMMEDIATE')
        try:
            yield
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
    def q(self,stmt,*params):return self.conn.execute(stmt,params)
    def one(self,stmt,*params):
        r=self.q(stmt,*params).fetchone()
        return dict(r) if r else {}
    def get(self,b,k,default=None):
        r=self.one("SELECT v FROM records WHERE bucket=? AND k=? AND (expires=0 OR expires>?)",b,str(k),now())
        return json.loads(r['v']) if r else default
    def items(self,b):
        return {int(r['k']):json.loads(r['v']) for r in self.q('SELECT k,v FROM records WHERE bucket=? ORDER BY CAST(k AS INTEGER)',b)}
    def put(self,b,k,v,ttl=0):
        self.q('INSERT OR REPLACE INTO records VALUES(?,?,?,?)',b,str(k),js(v),now()+ttl if ttl else 0)
    def pop(self,b,k):self.q('DELETE FROM records WHERE bucket=? AND k=?',b,str(k))
    def once(self,b,k,ttl=0):
        if self.get(b,k) is not None:return False
        self.put(b,k,1,ttl);return True
    def log(self,t,a,data=None):self.q('INSERT INTO audit(actor,action,details) VALUES(?,?,?)',t,a,js(data))
    @property
    def live(self):return self.get('system','stars',True) is True
    @live.setter
    def live(self,value):self.put('system','stars',bool(value))
    def blocked(self,t):return t not in self.admins and bool(self.get('blocked',t))
    def user(self,t):
        u=self.one("SELECT * FROM users WHERE tg=?",t)
        if u.get('uuid'):u.update(self.player(u['uuid']))
        return u
    def player(self,id):return self.one("SELECT * FROM characters WHERE uuid=?",id)
    def characters(self,t):
        return [dict(r) for r in self.q('SELECT * FROM characters WHERE tg=? ORDER BY rowid',t)]
    def select_player(self,t,id):
        need(self.player(id).get('tg')==t,'Этот персонаж недоступен.')
        self.q("UPDATE users SET uuid=?,state='' WHERE tg=?",id,t)
        for b in ('quote','security'):self.pop(b,t)
        self.log(t,'switch',id)
        self.refresh(self.player(id))
    def unlink(self,t,id):
        need(self.player(id).get('tg')==t)
        active=self.user(t)['uuid']==id
        self.q('DELETE FROM characters WHERE tg=? AND uuid=?',t,id)
        if active:
            self.q("UPDATE users SET uuid=NULL,nick=NULL,balance=NULL,synced=0,rank_name='default',factor=0,chest=1,promo='',state='' WHERE tg=?",t)
            self.pop('quote',t)
            rest=self.characters(t)
            if rest:self.select_player(t,rest[0]['uuid'])
        self.log(t,'unlink',id)
    def send(self,t,p,method='sendMessage',priority=1,tag=None):
        self.q('INSERT OR IGNORE INTO outbox(dedup,dest,method,params,priority) VALUES(?,?,?,?,?)',digest(f'{tag or key()}:{t}'),t,method,js(p),priority)
    def notify(self,t,text,rows=None,priority=1):
        p=dict(text=text)
        if rows:p['reply_markup']={'inline_keyboard':rows}
        self.send(t,p,priority=priority)
    def seed(self):
        for i,name in enumerate(['Привилегии','Предметы','Другие услуги'],1):self.put('cat',i,name)
        for i,(r,p) in enumerate(SEED_PRICES.items(),1):
            self.put('goods',i,dict(DEFAULT,name=r.title(),target=r,price=p,image=r,cat=1,description='Постоянный ранг. Наборы и права — в /donate.',active=1,upgrade=1))
        self.put('goods',7,dict(DEFAULT,name='Diamond · 30 дней',target='diamond',days=30,price=100,cat=1,image='month',active=1,description='Без автопродления'))
        for i,(n,d,p,img) in enumerate([('Кирка спавнера','Одноразовая кирка',90,'pick'),('Осколки Пустоты','16 осколков аметиста',15,'shards'),('Знания древних','5 уровней опыта',30,'xp')]):
            self.put('goods',8+i,dict(DEFAULT,name=n,description=d,price=p,image=img,cat=3 if i==2 else 2,command=SEED_COMMANDS[i],active=int(i!=0)))
    def order(self,u,kind,title,delta,data=None,status='queued',stars=0):
        need(u.get('uuid'),'Сначала привяжите персонажа.')
        k=key()
        self.q('INSERT INTO orders(id,tg,uuid,kind,title,delta,data,status,stars,created) VALUES(?,?,?,?,?,?,?,?,?,?)',k,u['tg'],u['uuid'],kind,title,delta,js(data or {}),status,stars,now())
        return k
    def refresh(self,u):
        if u['uuid'] and self.once('sync',u['uuid'],6):self.order(u,'sync','Профиль',0)
    def payment(self,t,p,paid):
        k=p.get('invoice_payload','')
        o=self.one("SELECT * FROM orders WHERE id=? AND tg=? AND kind='credit'",k,t)
        match=o and self.player(o['uuid']).get('tg')==t and p.get('currency')=='XTR' and o['stars']==p.get('total_amount') and o['stars']>0
        if not paid:
            if not self.live or self.blocked(t) or not match or now()-o['created']>1800:return False
            if o['status']=='checkout':return self.get('checkout',k)==p.get('id')
            if o['status']!='invoice' or not p.get('id'):return False
            self.put('checkout',k,p['id'],1800)
            self.q("UPDATE orders SET status='checkout' WHERE id=? AND status='invoice'",k)
            return True
        charge=p.get('telegram_payment_charge_id','')
        if not charge or self.one('SELECT id FROM orders WHERE charge=?',charge) or self.one('SELECT charge FROM incidents WHERE charge=?',charge):return False
        if not match or o['status']!='checkout':
            self.q('INSERT INTO incidents VALUES(?,?,?,?,?)',charge,t,k,p.get('total_amount'),now())
            self.log(t,'payment-review',k)
            if self.support:self.notify(self.support,'⚠ Проверьте квитанцию Stars в incidents · '+str(t))
            return False
        self.q("UPDATE orders SET status='queued',charge=? WHERE id=? AND status='checkout'",charge,k)
        self.log(t,'stars',k)
        return True
    def ranks(self):
        # Ordering and upgrade credits are independent. Permanent SKUs set credits.
        goods=self.items('goods').values()
        prices={}
        for g in goods:
            name=g.get('target')
            if not name:continue
            prices.setdefault(name,0)
            if not g.get('deleted') and not g.get('days'):
                prices[name]=min(prices[name] or g['price'],g['price'])
        order=self.get('system','rankOrder',[])
        return {name:prices[name] for name in [*order,*prices] if name in prices}

    def templates(self,value,console=False):
        rules=self.get('system','catalog',{}).get('rules',[])
        lines=value.replace('\r\n','\n').strip().split('\n')
        need(len(value)<=800 and len(lines)<=(1 if console else 12),'До 12 команд, всего до 800 символов. В консоли одна команда.')
        out=[]
        for line in lines:
            cmd=line.strip().removeprefix('/')
            need(cmd and not re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]',cmd))
            need(re.fullmatch(r'[a-z0-9_-]+(?::[a-z0-9_-]+)?',cmd.partition(' ')[0]),'Проверьте имя команды.')
            need(not re.search(r'(?i)(?:^|[ :])(op|deop|sudo|execute|eval|shell|bash|cmd|script|runcommand|console|rcon|file|files|env|debug|dump|paste|token|password|secret|download|upload|plugman|js|reload|restart|stop)(?:[ .=:]|$)|[.]env|[.]key|[.]pem|[.][.]|[/\\;&|$<>]|[0-9]{7,}:[a-zA-Z0-9_-]{20,}',cmd),'Запрещённые параметры игровой команды.')
            clean=cmd if console else re.sub(r'\{(player|uuid|order)\}','value',cmd)
            need(not re.search(r'[{}]',clean),'Разрешены только {player}, {uuid}, {order} в товарах.')
            need(any(cmd==p or cmd.startswith(p+' ') for p in rules),'Команда не разрешена TwixMain. Проверьте правила и связь с сервером.')
            out.append(cmd)
        return '\n'.join(out)

    def price(self,u,i):
        g=self.get('goods',i);need(g and g['active'] and not g['deleted'],'Товар недоступен.')
        r=u['rank_name'];base=g['price']
        if g['target']:
            ranks=self.ranks()
            catalog=self.get('system','catalog')
            need(not catalog or g['target'] in catalog['groups'],'Группа отсутствует на сервере.')
            sequence=list(ranks)
            current=r.lstrip('~')
            need(current not in ranks or sequence.index(g['target'])>sequence.index(current),'Этот или более высокий ранг уже действует.')
            if g['upgrade'] and not g['days']:base-=ranks.get(r,0)
        if g['command'] and g['command'] not in SEED_COMMANDS:self.templates(g['command'])
        need(g['target'] or g['command'],'Команда не настроена.')
        need(base>0)
        p=self.get('promo',u['promo'],{})
        promo=p.get('remaining',0)>0 and p['percent']>g['discount']
        pct=p['percent'] if promo else g['discount']
        return dict(cost=(base*(100-pct)+99)//100,expected=r,product=i,promo=u['promo'] if promo else '',revision=digest(js([g,self.ranks() if g['target'] else None])),command=g['command'],target=g['target'],days=g['days'],pct=pct)
    def buy(self,u,k):
        need(not self.blocked(u['tg']))
        t=u['tg'];offer=self.get('quote',t)
        need(offer and offer.get('uuid')==u['uuid'] and offer['id']==k,'Счёт закрыт.')
        b=self.price(u,offer['body']['product'])
        need(u['uuid'] and b==offer['body'] and now()-u['synced']<=180,'Условия изменились. Обновите кабинет и товар.')
        reserved=self.one("SELECT COALESCE(SUM(-delta),0) n FROM orders WHERE uuid=? AND status IN ('queued','running','review') AND delta<0",u['uuid'])['n']
        need(u['balance']>=reserved+b['cost'],'Недостаточно свободных TwixCoin.')
        if b['promo']:
            p=self.get('promo',b['promo']);p['remaining']-=1
            self.put('promo',b['promo'],p);self.q("UPDATE characters SET promo='' WHERE uuid=?",u['uuid'])
        self.pop('quote',t)
        return self.order(u,'buy',self.get('goods',b['product'])['name'],-b['cost'],b)
    def edit(self,i,f,v):
        g=self.get('goods',i)
        need(g and not g['deleted'] and f in DEFAULT)
        if f in ('price','days','cat','discount','active','upgrade','deleted'):
            v=number(v,*{'price':(1,10**8),'cat':(1,10**6),'discount':(0,99),'days':(0,3650)}.get(f,(0,1)))
            if f=='cat':need(self.get('cat',v))
        else:
            need(0<len(v)<=(48 if f=='name' else 800 if f=='command' else 450))
            if f=='image':need(re.fullmatch('tg:[a-zA-Z0-9_-]+|[a-z0-9_]+',v))
            if f=='target':
                if v=='-':v='';g.update(days=0,upgrade=0)
                else:need(v in self.get('system','catalog',{}).get('groups',[]),'Обновите список групп TwixMain.')
            if f=='command':v='' if v=='-' else self.templates(v)
        g[f]=v
        need(not g['active'] or g['target'] or g['command'],'Настройте выдачу.')
        need(not g['days'] or (g['target'] and not g['upgrade']),'Для подписки отключите зачёт.')
        self.put('goods',i,g)
    def factor(self,u,active):
        id=u['uuid'];need(id)
        self.q('UPDATE characters SET factor=? WHERE uuid=?',active,id)
        self.pop('gate',id);self.pop('reset',id)
        first=self.one('SELECT uuid FROM first_link WHERE tg=?',u['tg'])
        if (active and first.get('uuid')==id and not self.get('bonus',id)
            and not self.one("SELECT 1 FROM orders WHERE tg=? AND kind='bonus'",u['tg'])
            and self.once('bonusOwner',u['tg'])):
            self.put('bonus',id,1)
            self.order(u,'bonus','Защита аккаунта',10)
        self.log(u['tg'],'factor',active)
    def bind(self,u,c):
        h=digest(c.strip().upper());id=self.get('links',h)
        need(len(self.characters(u['tg']))<3,'Уже привязано три персонажа.')
        need(id and not self.player(id) and self.get('current',id)==h,'Код истёк или неверен.')
        self.pop('links',h);self.pop('current',id)
        self.q('INSERT INTO characters(uuid,tg,nick) VALUES(?,?,?)',id,u['tg'],self.get('nick',id))
        self.q('INSERT OR IGNORE INTO first_link VALUES(?,?)',u['tg'],id)
        self.select_player(u['tg'],id)
        self.log(u['tg'],'link',id)

"""Offline import, backup, supervised recovery and reconciliation."""
import sys,os,sqlite3,json,hashlib,hmac
from pathlib import Path
from storage import DB,need,now,digest,row,Denied,js
from bot import database_path

def import_php(db,path):
    checksum=hashlib.sha256()
    tables={k:{r['name'] for r in db.q('PRAGMA table_info('+k+')')} for k in ['users','records','orders','outbox','scores','audit']}
    with db.tx(),open(path,'rb') as f:
        need(not any(db.one('SELECT 1 FROM '+k+' LIMIT 1') for k in tables),'Нужна пустая база.')
        first=f.readline();need(json.loads(first)==['format','twix-php-1'])
        checksum.update(first)
        for raw in f:
            table,r=json.loads(raw)
            if table=='end':
                need(hmac.compare_digest(checksum.hexdigest(),r) and not f.read(1),'Нарушена целостность экспорта.')
                break
            checksum.update(raw)
            need(table in tables and set(r)==tables[table],'Схема PHP несовместима.')
            if table=='users':r.update(panel=None,synced=0,state='')
            if table=='records':
                if r['bucket'] in ['security','quote','links','current','reset','gate','closed','draft','recovery','nonce','sync','invite']:continue
                if r['bucket']=='system' and r['k'] in ['pause','offset','bot','buyer']:continue
                json.loads(r['v'])
            if table=='orders':
                if r['status'] in ('running','queued'):r['status']='review'
                if r['status']=='invoice':r['status']='cancel'
            if table=='outbox':
                if r['status']=='sending':r['status']='review'
                p=json.loads(r['params'])
                if r['method']=='sendPhoto' and p.get('_buyer'):
                    p['text']=p.pop('caption');r.update(method='buyer',params=js(p))
                if r['method']=='sendInvoice' and r['status']=='new':r['status']='skip'
            db.q('INSERT INTO '+table+' ('+','.join(r)+') VALUES ('+','.join('?' for _ in r)+')',*r.values())
        else:raise Denied('Неполный экспорт.')
        need(db.items('cat') and db.items('goods'),'В экспорте нет каталога.')
        db.log(0,'php-import')
    for table in tables:print(table,db.q('SELECT COUNT(*) FROM '+table).fetchone()[0])

def old_python(db,path):
    src=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    src.row_factory=sqlite3.Row
    try:
        with db.tx():
            need(not db.items('cat') and not db.one('SELECT 1 FROM users'))
            for table in ['users','goods','categories','promos','orders','audit']:
                for i,rec in enumerate(src.execute('SELECT * FROM '+table)):
                    r=dict(rec);db.put('legacy_'+table,i,r)
                    if table=='users':
                        db.q("INSERT INTO users(tg,uuid,nick,balance,rank_name,promo) VALUES(?,?,?,?,?,?)",r['tg'],r['uuid'],r['nick'],r['balance'],r['rank'] or 'default',r['promo'] or '')
                    elif table=='goods':db.put('goods',r['id'],r)
                    elif table=='categories':db.put('cat',r['id'],r['title'])
                    elif table=='promos':db.put('promo',r['code'],r)
                    elif table=='audit':db.log(r['actor'],'legacy:'+r['event'],r)
                    else:
                        status=r['status']
                        if status in ['queued','running']:status='review'
                        if status in ['quote','pending']:status='cancel'
                        db.q('INSERT INTO orders(id,tg,uuid,kind,title,delta,data,status,created) VALUES(?,?,?,?,?,?,?,?,?)',r['id'],r['tg'],db.user(r['tg'])['uuid'],r['kind'],r['title'],r['delta'],r['body'],status,r['created'])
    finally:src.close()

def operator(db,act,args):
    with db.tx():
        if act=='recover':
            id,ticket=args;u=db.player(id)
            need(u.get('factor') and db.get('ticket',ticket) and not db.get('recovery',id))
            k=os.environ['RECOVERY_KEY'];need(len(k)>=32);db.put('recovery',id,[digest(k),now()+86400,u['tg']],172800)
            db.notify(u['tg'],'⚠ Оператор запросил восстановление. Отменить можно в течение суток.',[row(('Отклонить восстановление','stopRecovery'))],10)
            db.log(0,act,[id,ticket]);print('Запрос принят. Завершите через 24–48 часов.')
        elif act=='recover-final':
            id,=args;k=os.environ['RECOVERY_KEY'];r=db.get('recovery',id);u=db.player(id)
            need(r and now()>=r[1] and hmac.compare_digest(digest(k),r[0]) and u['tg']==r[2])
            need(not db.one("SELECT id FROM orders WHERE uuid=? AND status IN ('queued','running','review','checkout')",id))
            db.pop('recovery',id);db.pop('current',id);db.pop('security',u['tg'])
            db.factor(u,False)
            db.q("UPDATE users SET uuid=NULL,nick=NULL,balance=NULL,synced=0,rank_name='default',state='' WHERE tg=?",u['tg'])
            db.log(0,act,id)
        elif act=='resolve':
            k,s,note=args
            need(s in ('failed','done') and note.strip() and db.q("UPDATE orders SET status=? WHERE id=? AND status='review'",s,k).rowcount==1)
            db.log(0,act,args)
        else:raise Denied('Неизвестная команда')

def main():
    os.umask(0o077)
    act,*args=sys.argv[1:] or ['review']
    path=database_path()
    if act.startswith('import-'):need(not path.exists(),'Задайте новый TWIX_DB.')
    else:need(path.is_file(),'Нет файла базы.')
    if act=='backup':
        need(not Path(args[0]).exists())
        src=sqlite3.connect(path);target=sqlite3.connect(args[0])
        src.backup(target);target.close();src.close();return
    db=DB(path,seed=False,worker=False)
    try:
        if act=='import-php':import_php(db,args[0])
        elif act=='import-python':old_python(db,args[0])
        elif act=='review':
            for stmt in ["SELECT * FROM orders WHERE status='review'","SELECT * FROM incidents","SELECT id,dest,method FROM outbox WHERE status='review'"]:
                for r in db.q(stmt):print(dict(r))
        else:operator(db,act,args)
    finally:db.conn.close()

if __name__=='__main__':
    from settings import load_settings
    load_settings()
    try:main()
    except Denied as e:sys.exit(str(e))

<?php
if(PHP_SAPI!=='cli')exit;
require __DIR__.'/ui.php';
switch($argv[1]??''){
case 'init':
    txn(function(){need(!items('goods')&&!items('cat'));catalog();});
    break;
case 'cron':
    q('DELETE FROM records WHERE expires>0 AND expires<=? LIMIT 1000',time());
    drain(100);break;
case 'webhook':
    $base=rtrim(envv('PUBLIC_URL'),'/');
    need(str_starts_with($base,'https://')&&filter_var($base,FILTER_VALIDATE_URL));
    need(preg_match('/^[A-Za-z0-9_-]{32,256}$/D',secret('HOOK_SECRET')));
    need(support()>0&&admin(support())&&secret('TWIX_MAIN')!==secret('TWIX_LOBBY'));
    $r=tg('setWebhook',['url'=>$base.'/webhook.php','secret_token'=>secret('HOOK_SECRET'),'max_connections'=>2,
        'allowed_updates'=>['message','callback_query','pre_checkout_query']]);
    need(!empty($r['ok']),'Webhook rejected');echo "Webhook OK\n";break;
case 'import':
    $src=realpath($argv[2]??'');need($src&&is_file($src));
    $sqlite=new PDO('sqlite:'.$src,null,null,[PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
    $sqlite->exec('PRAGMA query_only=1');
    txn(function()use($sqlite){
        need(!items('goods')&&!items('cat')&&!one('SELECT tg FROM users LIMIT 1')&&!one('SELECT id FROM orders LIMIT 1'));
        foreach(['users','goods','categories','promos','orders','audit'] as $table){
            $n=0;
            foreach($sqlite->query('SELECT * FROM '.$table) as $r){
                put('legacy_'.$table,++$n,$r);
                switch($table){
                case 'users':
                    q('INSERT INTO users(tg,uuid,nick,balance,rank_name,promo) VALUES(?,?,?,?,?,?)',
                        $r['tg'],$r['uuid'],$r['nick'],$r['balance'],$r['rank']?:'default',$r['promo']?:'');break;
                case 'categories':put('cat',$r['id'],$r['title']);break;
                case 'goods':put('goods',$r['id'],$r+defaults());break;
                case 'promos':put('promo',$r['code'],$r);break;
                case 'orders':
                    $status=match($r['status']){
                        'queued','running','review'=>'review','quote','pending'=>'cancel',default=>$r['status']
                    };
                    q('INSERT INTO orders(id,tg,uuid,kind,title,delta,data,status,created) VALUES(?,?,?,?,?,?,?,?,?)',
                        $r['id'],$r['tg'],user($r['tg'])['uuid'],$r['kind'],$r['title'],$r['delta'],$r['body'],$status,$r['created']);
                    break;
                case 'audit':logEvent($r['actor'],'legacy:'.$r['event'],$r);break;
                }
            }
            echo $table.' '.$n.PHP_EOL;
        }
    });break;
case 'recover':
    txn(function()use($argv){
        [,,$uuid,$ticket]=$argv;
        $u=uid($uuid);
        need($u&&!empty($u['factor'])&&getv('ticket',$ticket)&&getv('recovery',$uuid)===null);
        $key=id24();put('recovery',$uuid,[$key,time()+86400,$u['tg']],172800);
        notifyUser($u['tg'],'⚠ Запрошено восстановление через администрацию. Можно отменить в течение суток.',[[btn('Отклонить восстановление','stopRecovery')] ],10);
        logEvent(0,'recovery-request',[$uuid,$ticket]);
        echo "Complete in 24–48 h: $key\n";
    });break;
case 'recover-final':
    txn(function()use($argv){
        [,,$uuid,$key]=$argv;
        $r=getv('recovery',$uuid);$u=uid($uuid);
        need($r&&time()>=$r[1]&&hash_equals($r[0],$key)&&$r[2]===$u['tg']);
        need(!one("SELECT id FROM orders WHERE uuid=? AND status IN ('running','queued','review','checkout')",$uuid));
        forget('recovery',$uuid);forget('security',$u['tg']);forget('current',$uuid);
        setFactor($u,false);
        q("UPDATE users SET uuid=NULL,nick=NULL,balance=NULL,synced=0,rank_name='default',state='' WHERE tg=?",$u['tg']);
        logEvent(0,'recovery-complete',$uuid);
    });break;
case 'resolve':
    txn(function()use($argv){
        [,,$key,$s,$note]=$argv;
        need(in_array($s,['failed','done'],true)&&trim($note)!=='');
        need(q("UPDATE orders SET status=? WHERE id=? AND status='review'",$s,$key)->rowCount()===1);
        logEvent(0,'manual',[$key,$s,$note]);
    });break;
default:echo "init | import /path/store.sqlite | cron | webhook | resolve ID done|failed NOTE\n";
}

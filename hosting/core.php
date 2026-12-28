<?php
declare(strict_types=1);
ini_set('display_errors','0');
if(is_file(__DIR__.'/private.php'))require __DIR__.'/private.php';
function envv($name,$default=''){return getenv($name)?:$default;}
function secret($name){
    $s=envv($name);
    if(strlen($s)<32)throw new RuntimeException("Missing ".$name);
    return $s;
}
function db(){
    static $p;
    return $p??=new PDO(envv('DSN','mysql:host=127.0.0.1;dbname=twix;charset=utf8mb4'),envv('DB_USER','root'),envv('DB_PASS'),[
        PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_EMULATE_PREPARES=>false,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
}
function q($sql,...$a){$s=db()->prepare($sql);$s->execute($a);return $s;}
function one($sql,...$a){return q($sql,...$a)->fetch()?:[];}
function js($v){return json_encode($v,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);}
function dec($v){return json_decode($v,true,128,JSON_THROW_ON_ERROR);}
function txn(callable $cb){
    $pdo=db();$pdo->beginTransaction();
    try{
        q("SELECT k FROM records WHERE bucket='system' AND k='lock' FOR UPDATE");
        $r=$cb();$pdo->commit();return $r;
    }catch(Throwable $e){$pdo->rollBack();throw $e;}
}
function getv($b,$k,$fallback=null){
    $v=one('SELECT v FROM records WHERE bucket=? AND k=? AND (expires=0 OR expires>?)',$b,$k,time());
    return $v?dec($v['v']):$fallback;
}
function put($b,$k,$v,$ttl=0){
    q('REPLACE INTO records VALUES(?,?,?,?)',$b,$k,js($v),$ttl?time()+$ttl:0);
}
function forget($b,$k){q('DELETE FROM records WHERE bucket=? AND k=?',$b,$k);}
function once($b,$k,$ttl=0){
    if(getv($b,$k)!==null)return false;
    put($b,$k,1,$ttl);return true;
}
function logEvent($t,$action,$detail=[]){q('INSERT INTO audit(actor,action,details) VALUES(?,?,?)',$t,$action,js($detail));}
function admin($t){return in_array((string)$t,array_map('trim',explode(',',envv('ADMIN_IDS'))),true);}
function support(){return (int)envv('SUPPORT_ID');}
function uid($uuid){return one('SELECT * FROM users WHERE uuid=?',$uuid);}
function user($t){return one('SELECT * FROM users WHERE tg=?',$t);}
function id24(){return bin2hex(random_bytes(12));}
function code(){return strtoupper(bin2hex(random_bytes(6)));}
function hashcode($s){return hash('sha256',strtoupper(trim($s)));}
function btn($label,$key){return ['text'=>$label,'callback_data'=>$key];}
function queueMsg($key,$dest,$params,$method='sendMessage',$priority=0){
    q('INSERT IGNORE INTO outbox(dedup,dest,method,params,priority) VALUES(?,?,?,?,?)',
        hash('sha256',$key.':'.$dest),$dest,$method,js($params),$priority);
}
function notifyUser($t,$text,$rows=[],$priority=1){
    $p=['text'=>$text];if($rows)$p['reply_markup']=['inline_keyboard'=>$rows];
    queueMsg(id24(),$t,$p,'sendMessage',$priority);
}
function order($u,$kind,$title,$delta,$data=[],$status='queued',$stars=0){
    if(empty($u['uuid']))throw new DomainException('Сначала привяжите персонажа.');
    $k=id24();
    q('INSERT INTO orders(id,tg,uuid,kind,title,delta,data,status,stars,created) VALUES(?,?,?,?,?,?,?,?,?,?)',
        $k,$u['tg'],$u['uuid'],$kind,$title,$delta,js($data),$status,$stars,time());
    return $k;
}
function refresh($u){
    if($u['uuid']&&once('sync',$u['uuid'],6))order($u,'sync','Профиль',0);
}
function tg($method,$p){
    $ch=curl_init('https://api.telegram.org/bot'.secret('BOT_TOKEN').'/'.$method);
    foreach($p as &$v)if(is_array($v))$v=js($v);
    unset($v);
    curl_setopt_array($ch,[CURLOPT_POST=>true,CURLOPT_POSTFIELDS=>$p,CURLOPT_RETURNTRANSFER=>true,
        CURLOPT_CONNECTTIMEOUT=>3,CURLOPT_TIMEOUT=>8]);
    $s=curl_exec($ch);
    return $s?json_decode($s,true)?:[]:[];
}
function drain($limit=8){
    if(!q("SELECT GET_LOCK('twix_outbox',0)")->fetchColumn())return;
    try{
        for($i=0;$i<$limit;$i++){
            $o=txn(function(){
                if(getv('system','pause'))return [];
                $o=one("SELECT * FROM outbox WHERE status='new' AND due<=? ORDER BY priority DESC,id LIMIT 1 FOR UPDATE",time());
                if($o)q("UPDATE outbox SET status='sending' WHERE id=?",$o['id']);
                return $o;
            });
            if(!$o)break;
            $p=dec($o['params']);
            if(isset($p['_buyer'])){
                if(!user($o['dest'])['buyer']){q("UPDATE outbox SET status='skip' WHERE id=?",$o['id']);continue;}
                unset($p['_buyer']);
                if($o['method']==='sendPhoto')$p['photo']=new CURLFile(__DIR__.'/assets/buyer.png','image/png');
            }
            $r=tg($o['method'],['chat_id'=>$o['dest']]+$p);
            if(($r['error_code']??0)==429){
                $delay=1+(int)($r['parameters']['retry_after']??10);
                put('system','pause',1,$delay);
                q("UPDATE outbox SET status='new',due=? WHERE id=?",time()+$delay,$o['id']);break;
            }
            q("UPDATE outbox SET status=? WHERE id=?",($r['ok']??false)?'sent':'review',$o['id']);
            usleep(70000);
        }
    }finally{q("SELECT RELEASE_LOCK('twix_outbox')");}
}
function stars(){return envv('STARS_MODE')==='live';}
function payment($t,$p,$paid){
    $o=one("SELECT * FROM orders WHERE id=? AND tg=? AND kind='credit' FOR UPDATE",$p['invoice_payload']??'',$t);
    if(!$o||$o['uuid']!==user($t)['uuid']||($p['currency']??'')!=='XTR'||($p['total_amount']??0)!==(int)$o['stars'])return false;
    if(!$paid){
        if(!stars()||$o['status']!=='invoice'||time()-$o['created']>1800)return false;
        q("UPDATE orders SET status='checkout' WHERE id=?",$o['id']);return true;
    }
    $charge=$p['telegram_payment_charge_id']??'';
    if(!$charge||$o['status']!=='checkout'||one('SELECT id FROM orders WHERE charge=?',$charge))return false;
    q("UPDATE orders SET status='queued',charge=? WHERE id=?",$charge,$o['id']);
    logEvent($t,'stars',$o['id']);return true;
}

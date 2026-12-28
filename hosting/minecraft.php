<?php
require_once __DIR__.'/core.php';
function bindAccount($t,$code){
    $hash=hashcode($code);
    $id=getv('links',$hash);
    if(!$id||user($t)['uuid']||uid($id)||getv('current',$id)!==$hash)return false;
    forget('links',$hash);forget('current',$id);
    q('UPDATE users SET uuid=?,nick=? WHERE tg=?',$id,getv('nick',$id),$t);
    refresh(user($t));logEvent($t,'link',$id);return true;
}
function setFactor($u,$active){
    $id=$u['uuid'];if(!$id)return;
    q('UPDATE users SET factor=? WHERE uuid=?',(int)$active,$id);
    forget('gate',$id);forget('reset',$id);
    if($active&&once('bonus',$id))order($u,'bonus','Защита аккаунта',10);
    logEvent($u['tg'],'factor',$active);
}
function decide($t,$key,$allow){
    $u=user($t);$id=$u['uuid']??'';
    $g=getv('gate',$id);
    if(!$g||$g['key']!==$key||$g['state']!==0||$g['until']<time())return false;
    $g['state']=$allow?1:-1;
    put('gate',$id,$g,90);return true;
}
function lobby($d){
    $id=$d['uuid'];$u=uid($id);$sid=$d['sid']??'';
    $g=getv('gate',$id);
    switch($d['op']){
        case 'link':
            if($u||!once('issue',$id,15))return [];
            $c=code();$hash=hashcode($c);put('current',$id,$hash,300);
            put('links',$hash,$id,300);put('nick',$id,$d['nick'],300);return ['code'=>$c];
        case 'redeem':
            if(!$u||!once('reset_try',$id,4)||getv('reset',$id)!==hashcode($d['code']))return [];
            forget('reset',$id);forget('gate',$id);logEvent($u['tg'],'reset-used');
            notifyUser($u['tg'],'🔐 Код смены пароля использован в лобби. Если это не вы, обратитесь в поддержку.');
            return ['ok'=>true];
        case 'leave':
            put('closed',$sid,1,180);
            if($g&&$g['sid']===$sid){
                forget('gate',$id);
            }
            return [];
        case 'gate':
            if(!$sid||getv('closed',$sid))return ['state'=>-1];
            if($u)q('UPDATE users SET nick=? WHERE uuid=?',$d['nick'],$id);
            if(!$g||$g['sid']!==$sid){
                $key=id24();$need=!empty($u['factor']);
                $g=['sid'=>$sid,'state'=>$need?0:1,'key'=>$key,'until'=>time()+90];
                if($need){
                    if(!once('invite',$id,25))$g['state']=-1;
                    else notifyUser($u['tg'],"🔐 Вход в TwixRPG · ".$d['nick']."\nПодтвердите в течение 90 секунд, только если вы сейчас в лобби.",
                        [[btn('Разрешить','allow:'.$key),btn('Отклонить','deny:'.$key)]],10);
                }
            }
            if($g['state']===0&&$g['until']<time())$g['state']=-1;
            put('gate',$id,$g,$g['state']===1?10:120);
            return ['state'=>$g['state']];
    }
    return [];
}
function backend($d){
    $id=$d['uuid']??'';
    switch($d['op']){
        case 'admit':
            $gate=getv('gate',$id);
            if(($gate['state']??0)!==1)return [];
            put('closed',$gate['sid'],1,180);forget('gate',$id);return ['ok'=>true];
        case 'poll':
            $res=['guards'=>q('SELECT uuid FROM users WHERE factor=1 AND chest=1')->fetchAll(PDO::FETCH_COLUMN)];
            $o=one("SELECT * FROM orders a WHERE status IN ('queued','running') AND ready<=?
             AND NOT EXISTS(SELECT 1 FROM orders b WHERE b.uuid=a.uuid AND b.id<>a.id AND
             (b.status='review' OR (b.status='running' AND b.ready>?))) ORDER BY ready,created LIMIT 1",time(),time());
            if(!$o)return $res;
            q("UPDATE orders SET status='running',ready=? WHERE id=?",time()+60,$o['id']);
            return $res+array_intersect_key($o,array_flip(['uuid','kind','delta','id']))+dec($o['data']);
        case 'report':
            $o=one("SELECT * FROM orders WHERE id=? AND uuid=? AND status='running'",$d['id'],$id);
            $s=$d['status'];
            if(!$o||!in_array($s,['done','wait','failed','review'],true))return [];
            if($s==='failed'&&$o['delta']>0)$s='review';
            if($s==='failed'&&($promo=dec($o['data'])['promo']??'')){
                $p=getv('promo',$promo);if($p){$p['remaining']++;put('promo',$promo,$p);}
            }
            q('UPDATE orders SET status=?,ready=? WHERE id=?',$s==='wait'?'queued':$s,time()+15,$o['id']);
            q('UPDATE users SET balance=?,rank_name=?,synced=? WHERE uuid=?',$d['balance'],$d['rank'],time(),$id);
            if($s!=='wait'&&$o['kind']!=='sync'){
                logEvent($o['tg'],$s,$o['id']);
                if($s==='review')notifyUser(support(),'⚠ Сверьте заказ '.$o['id']);
                if($o['kind']==='credit'&&$s==='done')notifyUser($o['tg'],'💎 Зачислено '.$o['delta'].' TwixCoin');
            }
            break;
        case 'chest':
            $u=uid($id);
            if($u&&!empty($u['chest'])&&$u['factor']&&once('chest',hash('sha256',$id.$d['loc']),900)
                &&once('chestburst',$id,15))
                notifyUser($u['tg'],"⚠ Сундук открыт\n".$d['nick']." · ".$d['loc']);
            break;
        case 'stats':
            foreach($d['rows'] as [$uuid,$name,$money,$seconds,$kills])
                foreach(['money'=>$money,'time'=>$seconds,'kills'=>$kills] as $k=>$v)
                    q('REPLACE INTO scores VALUES(?,?,?,?)',$k,$uuid,$name,$v);
            break;
        case 'clans':
            q("DELETE FROM scores WHERE category='clan'");q("DELETE FROM records WHERE bucket='clan'");
            foreach($d['rows'] as [$cid,$name,$value,$members]){
                q("INSERT INTO scores VALUES('clan',?,?,?)",$cid,$name,$value);
                foreach($members as $m)put('clan',$m,$cid);
            }
            break;
        case 'buyer':
            $hash=hash('sha256',js([$d['epoch'],$d['rows']]));
            $old=getv('system','buyer');
            if($old===$hash)break;
            put('system','buyer',$hash);
            if(!$old)break;
            $parts=["🔮 Байер обновился\nСдача / покупка"];
            foreach($d['rows'] as [$name,$sell,$buy]){
                $i=count($parts)-1;
                if(mb_strlen($parts[$i])>800)$parts[]='✦ Продолжение';
                $parts[count($parts)-1].="\n".preg_replace('/§./u','',$name)."  ·  $sell / $buy";
            }
            foreach(q('SELECT tg FROM users WHERE buyer=1') as $r)
                foreach($parts as $i=>$text){
                    $photo=$i===0&&mb_strlen($text)<1000&&is_file(__DIR__.'/assets/buyer.png');
                    queueMsg("buyer:$hash:$i",$r['tg'],[($photo?'caption':'text')=>$text,'_buyer'=>true,
                       'reply_markup'=>['inline_keyboard'=>[[btn('Настройки уведомлений','settings')]]]],$photo?'sendPhoto':'sendMessage');
                }
    }
    return [];
}
function signedRequest($raw,$role,$ts,$nonce,$mac){
    if(!in_array($role,['main','lobby'],true)||!preg_match('/^[a-f0-9-]{36}$/D',$nonce)||!ctype_digit($ts)||abs(time()-(int)$ts)>45)return null;
    $key=secret('TWIX_'.strtoupper($role));
    if(!hash_equals(hash_hmac('sha256',"$role\n$ts\n$nonce\n".$raw,$key),$mac))return null;
    return txn(function()use($raw,$role,$nonce){
        if(!once('nonce',$nonce,120))return null;
        $d=dec($raw);
        if(isset($d['uuid'])&&!preg_match('/^[a-f0-9-]{36}$/D',$d['uuid']))return null;
        return $role==='lobby'?lobby($d):backend($d);
    });
}

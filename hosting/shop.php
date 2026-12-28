<?php
require_once __DIR__.'/minecraft.php';
const RANKS=['coal'=>25,'iron'=>75,'gold'=>150,'diamond'=>300,'emerald'=>399,'netherite'=>499];
const COMMANDS=['spawnerpickaxe:givespawnerpick {player}','minecraft:give {player} minecraft:amethyst_shard 16','minecraft:experience add {player} 5 levels'];
function catalog(){
    $goods=[];
    foreach(RANKS as $name=>$cost)$goods[]=['name'=>ucfirst($name),'price'=>$cost,'target'=>$name,'image'=>$name,'upgrade'=>1,'cat'=>1,'description'=>'Постоянный ранг. Доступные наборы смотрите в /donate.'];
    $goods[]=['name'=>'Diamond · 30 дней','price'=>100,'target'=>'diamond','days'=>30,'image'=>'month','cat'=>1,'description'=>'Без автопродления'];
    foreach(['Кирка спавнера','Осколки Пустоты','Знания древних'] as $i=>$name)
        $goods[]=['name'=>$name,'description'=>['Одноразовая кирка','16 осколков аметиста','5 уровней опыта'][$i],'image'=>['pick','shards','xp'][$i],'cat'=>$i===2?3:2,'price'=>[90,15,30][$i],'command'=>COMMANDS[$i],'active'=>$i!==0];
    foreach($goods as $i=>$g)put('goods',$i+1,$g+defaults());
    foreach([1=>'Привилегии',2=>'Предметы',3=>'Другие услуги'] as $k=>$v)put('cat',$k,$v);
}
function defaults(){return ['name'=>'Товар','description'=>'','price'=>1,'cat'=>2,'image'=>'items','active'=>1,'deleted'=>0,'discount'=>0,'target'=>'','command'=>'','upgrade'=>0,'days'=>0];}
function items($bucket){
    $rows=[];
    foreach(q('SELECT k,v FROM records WHERE bucket=? ORDER BY CAST(k AS UNSIGNED)',$bucket) as $r)$rows[$r['k']]=dec($r['v']);
    return $rows;
}
function need($ok,$msg='Действие недоступно.'){if(!$ok)throw new DomainException($msg);}
function price($u,$k){
    $g=getv('goods',$k);
    need($g&&$g['active']&&!$g['deleted']);
    $base=(int)$g['price'];$rank=$u['rank_name'];
    if($g['target']){
        need((RANKS[$g['target']]??0)>(RANKS[ltrim($rank,'~')]??0),'Ранг уже действует или выше.');
        if($g['upgrade']&&!$g['days'])$base-=RANKS[$rank]??0;
    }else need(in_array($g['command'],COMMANDS,true),'Выдача не настроена.');
    need($base>0);
    $p=getv('promo',$u['promo']);
    $use=($p['remaining']??0)>0&&$p['percent']>$g['discount'];
    $pct=$use?$p['percent']:$g['discount'];
    return ['cost'=>(int)ceil($base*(100-$pct)/100),'expected'=>$rank,'product'=>$k,'promo'=>$use?$u['promo']:'',
            'revision'=>hash('sha256',js($g)),'command'=>$g['command'],'target'=>$g['target'],'days'=>$g['days']];
}
function confirmBuy($u,$key){
    $offer=getv('quote',$u['tg']);
    need($offer&&$key===$offer['id'],'Счёт закрыт.');
    $b=price($u,$offer['body']['product']);
    need($b==$offer['body']&&$u['uuid']&&time()-$u['synced']<=180,'Обновите кабинет и цену.');
    $reserved=q("SELECT COALESCE(SUM(-delta),0) FROM orders WHERE uuid=? AND status IN ('queued','running','review') AND delta<0",$u['uuid'])->fetchColumn();
    need($u['balance']>=$reserved+$b['cost'],'Недостаточно TwixCoin.');
    if($b['promo']){
        $p=getv('promo',$b['promo']);$p['remaining']--;put('promo',$b['promo'],$p);
        q("UPDATE users SET promo='' WHERE tg=?",$u['tg']);
    }
    forget('quote',$u['tg']);
    return order($u,'buy',getv('goods',$b['product'])['name'],-$b['cost'],$b);
}
function editGood($k,$field,$v){
    $g=getv('goods',$k);need($g&&!$g['deleted']&&isset(defaults()[$field]));
    $bounds=['price'=>[1,100000000],'discount'=>[0,99],'days'=>[0,3650],'active'=>[0,1],'upgrade'=>[0,1],'deleted'=>[0,1],'cat'=>[1,1000000]];
    if(isset($bounds[$field])){
        [$a,$b]=$bounds[$field];need(ctype_digit($v)&&$v>=$a&&$v<=$b);$v=(int)$v;
        if($field==='cat')need(getv('cat',$v));
    }else{
        need($v!==''&&mb_strlen($v)<=($field==='name'?48:450));
        if($field==='target'){need(isset(RANKS[$v]));$g['command']='';}
        if($field==='command'){need(in_array($v,COMMANDS,true));$g['target']='';$g['days']=$g['upgrade']=0;}
        if($field==='image')need(preg_match('/^(tg:[\w-]+|[a-z0-9_]+)$/D',$v));
    }
    $g[$field]=$v;
    need(!$g['active']||$g['target']||in_array($g['command'],COMMANDS,true),'Сначала выберите выдачу.');
    need(!$g['days']||($g['target']&&!$g['upgrade']),'Выключите зачёт для подписки.');
    put('goods',$k,$g);
}
function chart($u,$cat){
    need(in_array($cat,['money','clan','kills','time'],true));
    $id=$cat==='clan'?getv('clan',$u['uuid']??''):$u['uuid'];
    $out='';$i=0;
    foreach(q('SELECT * FROM scores WHERE category=? ORDER BY score DESC,uid LIMIT 10',$cat) as $r){
        $v=$cat==='time'?round($r['score']/3600,1).' ч':(float)$r['score'];
        $out.=(++$i).'  '.$r['title'].'  ·  '.$v."\n";
    }
    $r=one('SELECT score FROM scores WHERE category=? AND uid=?',$cat,$id);
    $pos=$r?q('SELECT 1+COUNT(*) FROM scores WHERE category=? AND (score>? OR (score=? AND uid<?))',$cat,$r['score'],$r['score'],$id)->fetchColumn():'—';
    return ($out?:'Ждём данные сервера')."\nВаше место  ·  ".$pos;
}

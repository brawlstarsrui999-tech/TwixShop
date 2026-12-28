<?php
require_once __DIR__.'/shop.php';
function authenticate($token){return hash_equals(secret('HOOK_SECRET'),$token);}
function webhook($event){
    $id=$event['update_id'];
    if(!once('updates',$id,604800))return [];
    if(isset($event['pre_checkout_query'])){
        $p=$event['pre_checkout_query'];$ok=payment($p['from']['id'],$p,false);
        return ['method'=>'answerPreCheckoutQuery','pre_checkout_query_id'=>$p['id'],'ok'=>$ok]+($ok?[]:['error_message'=>'Счёт недоступен. Создайте новый.']);
    }
    $cb=$event['callback_query']??null;
    $m=$cb['message']??$event['message']??[];
    $t=$cb['from']['id']??$m['from']['id']??0;
    if(!$t||($m['chat']['type']??'')!=='private'||$t!==$m['chat']['id'])return [];
    q("INSERT IGNORE INTO users(tg) VALUES(?)",$t);
    if(isset($m['successful_payment'])&&!$cb){
        if(payment($t,$m['successful_payment'],true))notifyUser($t,'⭐ Оплата получена. Начисление в очереди.');
        else logEvent($t,'payment-check',$m['successful_payment']['telegram_payment_charge_id']??'');
        return [];
    }
    $rate=getv('rate',$t,[]);
    $rate=array_values(array_filter($rate,fn($x)=>$x>time()-10));
    if(count($rate)>=12)return [];
    $rate[]=time();put('rate',$t,$rate,11);
    q('SAVEPOINT before_ui');
    try{return screen(user($t),$cb['data']??'', $m);}
    catch(DomainException $e){
        q('ROLLBACK TO SAVEPOINT before_ui');
        return ['card'=>['profile',$e->getMessage(),[[btn('⌂ Меню','home')]]],'t'=>$t];
    }
}
function screen($u,$action,$m){
    $t=$u['tg'];$id=$u['uuid'];$state=$u['state'];
    $text=trim($m['text']??$m['caption']??'');
    $photo=empty($m['photo'])?'':end($m['photo'])['file_id'];
    $image='home';$rows=[];$body='';$next='';
    if(!$action){
        if(str_starts_with($text,'/start')||in_array($text,['/menu','/cancel']))$action='home';
        elseif($text==='/admin')$action='a';
        elseif($text==='/paysupport')$action='help';
        elseif($state)$action='input:'.$state;
        else $action='home';
    }
    [$a,$v,$w,$z]=array_pad(explode(':',$action,4),4,'');
    $back=[btn('⌂ Главное меню','home')];
    if($a==='input'){
        need($state===substr($action,6)&&$state!=='');
        if($v==='bind'){
            need(once('bindTry',$t,3)&&bindAccount($t,$text),'Код недействителен или истёк.');
            $body='✓ Аккаунт привязан';$rows[]=[btn('Кабинет','me')];
        }elseif($v==='promo'){
            $key=strtoupper($text);need(preg_match('/^[A-Z0-9_-]{3,24}$/D',$key)&&getv('promo',$key)['remaining']>0,'Код недействителен.');
            q('UPDATE users SET promo=? WHERE tg=?',$key,$t);$body='✦ Промокод применён';
        }elseif($v==='support'||$v==='reply'){
            need(($photo||$text!=='')&&mb_strlen($text)<=900&&once('helpRate',$t,4),'Пришлите текст или фото с подписью до 900 символов. Интервал 4 секунды.');
            if($v==='support'){
                need(support()>0,'Поддержка пока не настроена.');
                $w=id24();$ticket=['user'=>$t,'status'=>'open','messages'=>[]];$dest=support();
                $buttons=[[btn('Ответить','reply:'.$w),btn('Закрыть','close:'.$w)]];
            }else{
                need($t===support());$ticket=getv('ticket',$w);need($ticket&&$ticket['status']!=='closed');
                $dest=$ticket['user'];$ticket['status']='answered';$buttons=[[btn('Ещё вопрос','help')]];
            }
            $ticket['messages'][]=[$t,time(),$text,$photo];put('ticket',$w,$ticket);
            $title=($v==='support'?'💬 Обращение '.$t:'✦ Поддержка TwixRPG')."\n".$text;
            queueMsg(id24(),$dest,($photo?['photo'=>$photo,'caption'=>$title]:['text'=>$title])+['reply_markup'=>['inline_keyboard'=>$buttons]],$photo?'sendPhoto':'sendMessage',5);
            $body='✓ Сообщение принято · №'.$w;$image='help';
        }elseif($v==='amount'){
            need(ctype_digit($text));$a='invoice';$v=$text;
        }else{
            need(admin($t));$image='admin';$rows[]=[btn('Управление','a')];
            logEvent($t,'admin-input',[$state,$text,$photo]);
            if($v==='field'){
                editGood($w,$z,$z==='image'&&$photo?'tg:'.$photo:$text);
                $rows[]=[btn('К товару','a:item:'.$w)];
            }elseif(in_array($v,['goods','cat'])){
                need($text!==''&&mb_strlen($text)<=48);$n=max([0,...array_keys(items($v))])+1;
                put($v,$n,$v==='cat'?$text:['name'=>$text,'active'=>0]+defaults());
                if($v==='goods')$rows[]=[btn('Настроить','a:item:'.$n)];
            }elseif($v==='coupon'){
                $p=explode(' ',strtoupper($text));
                need(count($p)===3&&preg_match('/^[A-Z0-9_-]{3,24}$/D',$p[0])&&!getv('promo',$p[0])&&ctype_digit($p[1])&&ctype_digit($p[2])&&$p[1]>0&&$p[1]<100&&$p[2]>0&&$p[2]<1000000);
                put('promo',$p[0],['percent'=>(int)$p[1],'remaining'=>(int)$p[2]]);
            }elseif($v==='adjust'){
                need(preg_match('/^([0-9]{1,16}) ([+-]?[0-9]{1,8}) (.+)$/u',$text,$parts)&&intval($parts[2]));
                order(user($parts[1]),'adjust','Корректировка',(int)$parts[2],['actor'=>$t,'reason'=>$parts[3]]);
            }elseif($v==='draft'){
                $parts=explode("\n---\n",$text,2);$msg=$parts[0];need(($photo||$msg!=='')&&mb_strlen($msg)<=850);
                $links=[];
                if(isset($parts[1]))foreach(explode("\n",$parts[1]) as $line){
                    $pair=explode('|',$line,2);need(count($pair)===2&&str_starts_with(trim($pair[1]),'https://')&&filter_var(trim($pair[1]),FILTER_VALIDATE_URL)&&count($links)<6);
                    $links[]=[['text'=>trim($pair[0]),'url'=>trim($pair[1])]];
                }
                $key=id24();$payload=$photo?['photo'=>$photo,'caption'=>$msg]:['text'=>$msg];
                if($links)$payload['reply_markup']=['inline_keyboard'=>$links];
                put('draft',$t,['id'=>$key,'payload'=>$payload],900);
                $rows=[...$links,[btn('Отправить всем','a:send:'.$key),btn('Отмена','a:cancel')]];
                $body="Предпросмотр рассылки\n\n".$msg;$image=$photo?'tg:'.$photo:'admin';
            }else need(false);
            $body=$body?:'✓ Сохранено';
        }
    }
    switch($a){
    case 'home':
        $body="✦ TwixRPG  ·  Магазин Пустоты\n\nДобро пожаловать, ".($u['nick']?:'путник').'!';
        $rows=[[btn('👤 Личный кабинет','me'),btn('💎 Пополнить TwixCoin','coins')],
            [btn('👑 Привилегии','c:1'),btn('⚔️ Предметы','c:2')],
            [btn('✦ Другие услуги','c:3'),btn('📜 История покупок','history:0')],
            [btn('🏆 Топы','tops'),btn('⚙ Настройки','settings')],
            [btn('🌐 Информация о сервере','info'),btn('💬 Поддержка','help')]];
        break;
    case 'me':
        $image='profile';$body='👤 Личный кабинет';
        if(!$id){
            $body.="\nВойдите в лобби, выполните /twixlink и отправьте сюда код в течение 5 минут.";
            $next='bind';
        }else{
            refresh($u);$image='avatar:'.$id;
            $body.="\n\n".$u['nick']."  ·  ".$u['rank_name']."\n💎 ".($u['balance']??'…')." TwixCoin\nID · $t\nПромокод · ".($u['promo']?:'—');
            $rows=[[btn('↻ Обновить','me'),btn('Промокод','promo')],[btn('Защита','settings'),btn('Операции','history:0')]];
        }break;
    case 'settings':case 'buyer':case 'chest':
        if($a!=='settings'){
            if($a==='chest')need($u['factor'],'Включите 2FA.');
            q("UPDATE users SET $a=1-$a WHERE tg=?",$t);$u=user($t);
        }
        $image='settings';$body="⚙ Настройки\n\nЗа первое подключение 2FA — 10 TwixCoin. При потере доступа свяжитесь с поддержкой.";
        $rows[]=[btn('🔮 Байер · '.($u['buyer']?'вкл':'выкл'),'buyer')];
        if($id){
            $rows[]=[btn($u['factor']?'Отключить 2FA':'Включить 2FA','factor')];
            if($u['factor'])$rows[]=[btn('Охрана сундуков · '.($u['chest']?'вкл':'выкл'),'chest')];
            $rows[]=[btn('Сменить пароль в игре','reset')];
        }
        $rows[]=[btn('Восстановление доступа','help')];break;
    case 'factor':case 'reset':
        need($id);$key=id24();put('security',$t,[$key,$a,$u['factor']],120);
        $body=$a==='reset'?'Получить одноразовый код смены пароля?':($u['factor']?'Отключить подтверждение входа через Telegram?':'Подтверждать вход через Telegram?');
        $rows[]=[btn('Подтверждаю','secure:'.$key),btn('Отмена','cancelSecurity')];break;
    case 'stopRecovery':need($id);forget('recovery',$id);logEvent($t,'recovery-cancel');$body='Восстановление отменено';break;
    case 'cancelSecurity':forget('security',$t);$body='Отменено';break;
    case 'secure':
        $s=getv('security',$t);need($id&&$s&&$v===$s[0]&&$u['factor']===$s[2]);
        forget('security',$t);
        if($s[1]==='factor'){
            setFactor($u,!$u['factor']);$body=$u['factor']?'2FA отключена':'🔐 2FA включена';
        }else{
            need(once('resetRate',$id,60),'Повторите через минуту.');
            $c=code();put('reset',$id,hashcode($c),180);
            $body="🔐 В лобби введите /twixreset\nКод на 3 минуты · $c\nВведите новый пароль только в игровом окне. Никому не сообщайте код.";
        }
        $rows[]=[btn('Настройки','settings')];break;
    case 'allow':case 'deny':
        need(decide($t,$v,$a==='allow'),'Запрос истёк.');
        $body=$a==='allow'?'✓ Вход разрешён':'Вход отклонён';break;
    case 'help':$next='support';$image='help';$body="💬 Поддержка\nОпишите вопрос одним сообщением или отправьте фото с подписью. Не передавайте пароли и коды.";break;
    case 'reply':case 'close':
        $ticket=getv('ticket',$v);need($t===support()&&$ticket);
        if($a==='close'){$ticket['status']='closed';put('ticket',$v,$ticket);$body='Обращение закрыто';}
        else{$next="reply:$v";$body='Введите ответ или приложите фото для '.$ticket['user'];}
        logEvent($t,$a,$v);break;
    case 'info':$image='info';$body="🌐 TwixRPG · Java 1.21.11\n".envv('SERVER_ADDRESS','Адрес уточняется');break;
    case 'tops':
        $image=in_array($v,['money','clan','time','kills'],true)?$v:'ranks';$labels=['money'=>'💰 Деньги','clan'=>'🏰 Казна кланов','time'=>'⌛ Онлайн','kills'=>'⚔ Убийства'];
        $body=$v?"🏆 Топ-10 · ".$labels[$v]."\n\n".chart($u,$v):'🏆 Рейтинги TwixRPG';
        foreach($labels as $key=>$title)$rows[]=[btn($title,'tops:'.$key)];break;
    case 'promo':$next='promo';$body='Отправьте промокод. Применится большая скидка.';break;
    case 'coins':
        $image='coins';$body="💎 TwixCoin · Telegram Stars\n1 ⭐ = ".(int)envv('TC_RATE','1').' TC'.(stars()?'':"\nПлатежи отключены для проверки.");
        foreach([50,100,250,500,1000] as $n)$rows[]=[btn("$n ⭐",'invoice:'.$n)];
        $rows[]=[btn('Своя сумма','amount'),btn('Связаться с поддержкой','help')];break;
    case 'amount':$next='amount';$body='Введите количество звёзд от 1 до 10000';break;
    case 'invoice':
        need($id&&ctype_digit($v)&&$v>0&&$v<=10000,'Проверьте сумму и привязку.');
        $n=(int)$v;$coins=(int)floor($n*(int)envv('TC_RATE','1')*(100+($n>=1000?10:($n>=500?5:0)))/100);
        $key=order($u,'credit','Telegram Stars',$coins,[],'invoice',$n);
        $image='coins';$body="$n ⭐ → $coins TwixCoin\nНачисление после подтверждения Telegram.";
        $rows=[[btn('Оплатить звёздами','pay:'.$key)],[btn('Связаться с поддержкой','help')]];break;
    case 'pay':
        need(stars(),'Реальные платежи отключены.');$o=one("SELECT * FROM orders WHERE id=? AND tg=? AND status='invoice'",$v,$t);
        need($o&&once('invoice',$v));queueMsg('invoice'.$v,$t,['title'=>'TwixCoin','description'=>$o['delta'].' TwixCoin','payload'=>$v,'currency'=>'XTR','provider_token'=>'','prices'=>[['label'=>'TwixCoin','amount'=>$o['stars']]]],'sendInvoice',5);
        $body='Счёт отправлен';break;
    case 'c':
        $image=[1=>'ranks',2=>'items'][$v]??'services';$body=getv('cat',$v,'Каталог');
        foreach(items('goods') as $i=>$g)if($g['active']&&!$g['deleted']&&$g['cat']==$v)$rows[]=[btn($g['name'].' · '.$g['price'].' TC','g:'.$i)];
        if($v==='3')foreach(items('cat') as $i=>$label)if($i>3)$rows[]=[btn($label,'c:'.$i)];
        break;
    case 'g':case 'buy':
        $g=getv('goods',$v);need($g&&$g['active']&&!$g['deleted']);$image=$g['image'];
        $body=$g['name']."\n\n".$g['description']."\n".($g['days']?$g['days'].' дн.':'');
        $b=price($u,$v);$body.="\nИтого · ".$b['cost'].' TwixCoin';
        if($a==='buy'){
            need($id&&time()-$u['synced']<180,'Обновите личный кабинет.');
            $key=id24();put('quote',$t,['id'=>$key,'body'=>$b],600);
            $body.="\nПодтвердите покупку для ".$u['nick'];
            $rows[]=[btn('Подтвердить','confirm:'.$key),btn('Отмена','cancelBuy')];
        }else $rows[]=[btn('Купить','buy:'.$v),btn('‹ Каталог','c:'.$g['cat'])];
        break;
    case 'cancelBuy':forget('quote',$t);$body='Покупка отменена';break;
    case 'confirm':$body='Заказ в очереди · '.confirmBuy($u,$v);$rows[]=[btn('История','history:0')];break;
    case 'history':case 'sales':
        $all=$a==='sales';need(!$all||admin($t));if($all)logEvent($t,'sales');
        $image='history';$offset=max(0,(int)$v);$body="📜 Операции\n";
        $where=$all?'':' AND tg='.(int)$t;
        foreach(q("SELECT * FROM orders WHERE kind<>'sync' $where ORDER BY created DESC,id LIMIT 6 OFFSET $offset") as $o){
            $status=['invoice'=>'счёт','checkout'=>'оплата','done'=>'готово','review'=>'сверка','queued'=>'очередь','failed'=>'отказ','running'=>'обработка'][$o['status']]??'архив';
            $body.="\n".$o['title'].' · '.$o['delta'].' TC · '.$status."\n".$o['id'].($all?' · '.$o['tg']:'')."\n";
        }
        $rows[]=[btn('Сначала',$a.':0'),btn('Далее',$a.':'.($offset+6))];break;
    case 'a':
        need(admin($t));logEvent($t,'admin',$action);$image='admin';$body='✦ Управление TwixRPG';
        if(!$v){
            $stats=one("SELECT COUNT(*) n,COALESCE(-SUM(delta),0) tc FROM orders WHERE kind='buy' AND status='done'");
            $body.="\nПокупок · ".$stats['n']."  /  ".$stats['tc'].' TC';
            $rows=[[btn('Каталог','a:list'),btn('Новый товар','a:goods')],[btn('Категория','a:cat'),btn('Промокод','a:coupon')],[btn('Баланс','a:adjust'),btn('Все заказы','sales:0')],[btn('Рассылка','a:draft'),btn('Журнал','a:logs')]];
        }elseif($v==='list'){
            foreach(items('goods') as $k=>$g)if(!$g['deleted'])$rows[]=[btn(($g['active']?'● ':'○ ').$g['name'],'a:item:'.$k)];
        }elseif($v==='item'){
            $g=getv('goods',$w);need($g);$body=$g['name'].' · '.$g['price'].' TC';$image=$g['image'];
            foreach(['name'=>'Название','description'=>'Описание','price'=>'Цена','image'=>'Фото','cat'=>'Категория','discount'=>'Скидка %','command'=>'Команда','target'=>'Группа','upgrade'=>'Зачёт','days'=>'Срок','active'=>'Публикация','deleted'=>'Удаление'] as $k=>$label)$rows[]=[btn($label,'a:field:'.$w.':'.$k)];
        }elseif($v==='field'){
            $next="field:$w:$z";$body="Введите новое значение. Для переключателей 1 — да, 0 — нет.\nТекущее · ".(getv('goods',$w)[$z]??'');
            if($z==='command')$body.="\n".implode("\n",COMMANDS);
            if($z==='cat')foreach(items('cat') as $i=>$label)$body.="\n$i · $label";
            if($z==='target')$body.="\n".implode(', ',array_keys(RANKS));
        }elseif($v==='send'){
            $draft=getv('draft',$t);need($draft&&$draft['id']===$w);forget('draft',$t);
            $p=$draft['payload'];foreach(q('SELECT tg FROM users') as $r)queueMsg('cast'.$w,$r['tg'],$p,isset($p['photo'])?'sendPhoto':'sendMessage');
            $body='Рассылка поставлена в очередь.';
        }elseif($v==='cancel'){forget('draft',$t);$body='Рассылка отменена';}
        elseif($v==='logs'){foreach(q('SELECT * FROM audit ORDER BY id DESC LIMIT 10') as $r)$body.="\n".$r['created'].' · '.$r['actor'].' · '.$r['action'];}
        else{
            $body=['goods'=>'Название нового товара','cat'=>'Название категории','coupon'=>'Код, процент, лимит. Пример VOID 10 50','adjust'=>'Telegram ID, сумма со знаком и причина. Изменение сразу попадёт в очередь.','draft'=>"Пришлите текст или фото с подписью. Для кнопок добавьте отдельной строкой --- и ниже по одной ссылке\nСайт | https://example.org"][$v]??'';
            need($body);$next=$v;
        }
        if($v)$rows[]=[btn('‹ Управление','a')];break;
    }
    q('UPDATE users SET state=? WHERE tg=?',$next,$t);
    if(count($rows)>80){
        $page=(int)$w;
        $many=$rows;
        $rows=array_slice($many,$page*75,75);
        if($page>0)$rows[]=[btn('‹ Сначала',"$a:$v:0")];
        if(count($many)>($page+1)*75)$rows[]=[btn('Далее ›',"$a:$v:".($page+1))];
    }
    if($a!=='home')$rows[]=$back;
    return ['t'=>$t,'card'=>[$image,mb_substr($body,0,1000),array_slice($rows,0,90)]];
}

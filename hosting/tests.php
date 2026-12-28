<?php
if(PHP_SAPI!=='cli'||getenv('GITHUB_ACTIONS')!=='true')exit(1);
require __DIR__.'/ui.php';
function verify($b,$label){if(!$b)throw new Exception($label);echo "PASS $label\n";}
putenv('HOOK_SECRET='.str_repeat('t',40));putenv('TWIX_LOBBY='.str_repeat('l',40));
putenv('SUPPORT_ID=9');putenv('ADMIN_IDS=9,10');
verify(!authenticate('x')&&authenticate(secret('HOOK_SECRET')),'webhook secret');
catalog();
function message($n,$t,$text){
    return txn(fn()=>webhook(['update_id'=>$n,'message'=>['from'=>['id'=>$t],'chat'=>['id'=>$t,'type'=>'private'],'text'=>$text]]));
}
function click($n,$t,$a){
    return txn(fn()=>webhook(['update_id'=>$n,'callback_query'=>['from'=>['id'=>$t],'data'=>$a,'message'=>['chat'=>['id'=>$t,'type'=>'private']]]]));
}
message(1,1,'/start');verify(!message(1,1,'/start'),'update replay');
click(2,1,'me');
$id='11111111-2222-3333-4444-555555555555';
$raw=js(['op'=>'link','uuid'=>$id,'nick'=>'Tester']);$ts=(string)time();
$mac=hash_hmac('sha256',"lobby\n$ts\n$id\n".$raw,secret('TWIX_LOBBY'));
verify(signedRequest($raw.' ','lobby',$ts,$id,$mac)===null,'HMAC tamper');
$c=signedRequest($raw,'lobby',$ts,$id,$mac)['code'];
verify(signedRequest($raw,'lobby',$ts,$id,$mac)===null,'nonce replay');
message(3,1,$c);
verify(user(1)['uuid']===$id&&!bindAccount(1,$c),'game link');
click(4,1,'factor');click(5,1,'secure:'.getv('security',1)[0]);
setFactor(user(1),true);
verify(q("SELECT COUNT(*) FROM orders WHERE kind='bonus'")->fetchColumn()==1,'one bonus');
$gate=['op'=>'gate','sid'=>'one','uuid'=>$id,'nick'=>'Tester'];
$entry=['op'=>'admit','uuid'=>$id];
verify(lobby($gate)['state']===0&&!backend($entry),'gate closed');
$key=getv('gate',$id)['key'];verify(!decide(2,$key,true)&&decide(1,$key,true)&&!decide(1,$key,true),'approval owner');
verify(backend($entry)&&!backend($entry),'single admission');
click(6,1,'reset');$s=click(7,1,'secure:'.getv('security',1)[0]);
preg_match('/[A-F0-9]{12}/',$s['card'][1],$matches);
$r=['op'=>'redeem','uuid'=>$id,'code'=>$matches[0]];
verify(lobby($r)&&!getv('reset',$id),'reset consumed');
$k=order(user(1),'credit','Test',100,[],'invoice',100);
$p=['currency'=>'XTR','invoice_payload'=>$k,'total_amount'=>100,'telegram_payment_charge_id'=>'test-fixture'];
verify(!payment(1,$p,false)&&!payment(1,$p,true),'payments disabled');
putenv('STARS_MODE=live');
verify(!payment(2,$p,false)&&!payment(1,['total_amount'=>5]+$p,false)&&payment(1,$p,false),'XTR checkout');
verify(!one("SELECT id FROM orders WHERE kind='credit' AND status='queued'"),'checkout no credit');
verify(payment(1,$p,true)&&!payment(1,$p,true),'XTR receipt replay');
putenv('STARS_MODE=off');
q('UPDATE users SET balance=200,synced=? WHERE tg=1',time());
click(8,1,'buy:9');$offer=getv('quote',1);click(9,1,'confirm:'.$offer['id']);click(10,1,'confirm:'.$offer['id']);
verify(q("SELECT COUNT(*) FROM orders WHERE kind='buy'")->fetchColumn()==1,'buy once');
message(11,9,'/admin');click(12,9,'a:draft');message(13,9,'Test');
$act='a:send:'.getv('draft',9)['id'];click(14,9,$act);click(15,9,$act);
verify(q("SELECT count(*) FROM outbox WHERE priority=0")->fetchColumn()==2,'broadcast once');

verify(lobby($gate)['state']===-1,'old session closed');
$event=['op'=>'buyer','epoch'=>1,'rows'=>['stone'=>['Stone',1,2]]];
q('UPDATE users SET buyer=1 WHERE tg=1');
backend($event);$event['epoch']=2;backend($event);backend($event);
verify(q("SELECT COUNT(*) FROM outbox WHERE JSON_EXTRACT(params,'$._buyer')=true")->fetchColumn()==1,'buyer rotation once');
$event=['op'=>'chest','uuid'=>$id,'nick'=>'Bob','loc'=>'world 1 2 3'];
backend($event);backend($event);
verify(q("SELECT COUNT(*) FROM outbox WHERE params LIKE '%Bob%'")->fetchColumn()==1,'chest cooldown');
backend(['op'=>'clans','rows'=>[['a','Twix',400,[$id]]]]);
verify(str_contains(chart(user(1),'clan'),'Ваше место  ·  1'),'clan personal rank');

message(20,3,'/start');
click(21,3,'help');
message(22,3,'Question');
$ticket=q("SELECT k FROM records WHERE bucket='ticket'")->fetchColumn();
verify(getv('ticket',$ticket)['user']===3,'ticket routing');
click(23,9,'reply:'.$ticket);
message(24,9,'Reply');
verify(getv('ticket',$ticket)['status']==='answered'&&one("SELECT id FROM outbox WHERE dest=3 AND params LIKE '%Reply%'"),'support reply');
click(25,9,'close:'.$ticket);
verify(getv('ticket',$ticket)['status']==='closed','support close');
click(26,3,'a:adjust');
verify(user(3)['state']==='','admin denied');
click(27,10,'a:field:9:price');message(28,10,'60');
verify(getv('goods',9)['price']===60,'admin edit');
setFactor(user(1),false);setFactor(user(1),true);
verify(q("SELECT COUNT(*) FROM orders WHERE kind='bonus'")->fetchColumn()==1,'bonus after reconnect');

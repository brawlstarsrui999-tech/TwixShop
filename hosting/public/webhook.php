<?php
require dirname(__DIR__).'/ui.php';
if(!authenticate($_SERVER['HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN']??'')){http_response_code(403);exit;}
$e=dec(file_get_contents('php://input'));
$r=txn(fn()=>webhook($e));
if(isset($r['method'])){
    header('Content-Type: application/json');echo js($r);exit;
}
if(isset($e['callback_query']))tg('answerCallbackQuery',['callback_query_id'=>$e['callback_query']['id']]);
if(isset($r['card'])){
    $t=$r['t'];[$img,$caption,$buttons]=$r['card'];
    $panel=user($t)['panel'];
    $m=['chat_id'=>$t,'reply_markup'=>['inline_keyboard'=>$buttons]];
    $path=dirname(__DIR__).'/assets/'.basename($img).'.png';
    $photo=str_starts_with($img,'tg:')?substr($img,3):(is_file($path)?new CURLFile($path,'image/png'):null);
    if(str_starts_with($img,'avatar:')&&envv('AVATAR_URL'))$photo=str_replace('{uuid}',substr($img,7),envv('AVATAR_URL'));
    $response=[];
    if($panel&&$photo){
        $upload=$photo instanceof CURLFile;
        $response=tg('editMessageMedia',$m+['message_id'=>$panel,'media'=>['type'=>'photo','media'=>$upload?'attach://asset':$photo,'caption'=>$caption]]+($upload?['asset'=>$photo]:[]));
    }elseif($panel)$response=tg('editMessageText',$m+['message_id'=>$panel,'text'=>$caption]);
    if(!($response['ok']??false)&&!str_contains($response['description']??'','not modified')){
        $new=$photo?tg('sendPhoto',$m+['photo'=>$photo,'caption'=>$caption]):[];
        if(empty($new['ok']))$new=tg('sendMessage',$m+['text'=>$caption]);
        if(isset($new['result']['message_id']))q('UPDATE users SET panel=? WHERE tg=?',$new['result']['message_id'],$t);
    }
}
if(function_exists('fastcgi_finish_request'))fastcgi_finish_request();
drain(3);

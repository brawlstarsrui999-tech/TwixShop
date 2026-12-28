<?php
require dirname(__DIR__).'/minecraft.php';
$role=$_SERVER['HTTP_X_ROLE']??'';$n=$_SERVER['HTTP_X_NONCE']??'';
$result=signedRequest(file_get_contents('php://input'),$role,$_SERVER['HTTP_X_TIME']??'',$n,$_SERVER['HTTP_X_MAC']??'');
if($result===null){http_response_code(403);exit;}
$body=js((object)$result);
header('Content-Type: application/json');
header('X-Mac: '.hash_hmac('sha256',"response\n$n\n".$body,secret('TWIX_'.strtoupper($role))));
echo $body;
if(function_exists('fastcgi_finish_request')){fastcgi_finish_request();drain(2);}

<?php
// Copy beside hosting/core.php on the OLD private PHP host and run from CLI only.
if(PHP_SAPI!=='cli')exit(1);
require __DIR__.'/core.php';
umask(0077);
$out=fopen($argv[1]??'twix.jsonl','xb');
if(!$out)exit(2);
$hash=hash_init('sha256');
function line($data){
    global $out,$hash;
    $line=js($data)."\n";hash_update($hash,$line);
    if(fwrite($out,$line)!==strlen($line))throw new RuntimeException('Write failed');
}
db()->exec('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ');
db()->beginTransaction();
line(['format','twix-php-1']);
foreach(['users','records','orders','outbox','scores','audit'] as $table){
    foreach(q("SELECT * FROM $table") as $r){
        if($table==='records'&&$r['expires']&&$r['expires']<=time())continue;
        line([$table,$r]);
    }
}
db()->commit();
fwrite($out,js(['end',hash_final($hash)])."\n");
fclose($out);

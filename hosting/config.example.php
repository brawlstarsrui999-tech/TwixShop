<?php
// Скопируйте в private.php вне web root. Не коммитьте этот файл с заполненными значениями.
$settings=[
 'DSN'=>'mysql:host=localhost;dbname=twix;charset=utf8mb4',
 'DB_USER'=>'',
 'DB_PASS'=>'',
 'PUBLIC_URL'=>'https://bot.example.invalid',
 'BOT_TOKEN'=>'',
 'HOOK_SECRET'=>'',
 'TWIX_LOBBY'=>'',
 'TWIX_MAIN'=>'',
 'ADMIN_IDS'=>'',
 'SUPPORT_ID'=>'',
 'SERVER_ADDRESS'=>'',
 'STARS_MODE'=>'off',
 'TC_RATE'=>'1',
 'AVATAR_URL'=>'https://mc-heads.net/avatar/{uuid}/256'
];
foreach($settings as $name=>$value)putenv($name.'='.$value);
unset($settings);

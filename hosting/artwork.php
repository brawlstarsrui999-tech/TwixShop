<?php
// CLI / CI. Existing PNG artwork always wins.
if(PHP_SAPI!=='cli')exit;
$font=$argv[1]??'/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf';
if(!is_dir('assets'))mkdir('assets',0755);
mt_srand(123);
$cards=['home'=>'TwixRPG','profile'=>'Личный кабинет','ranks'=>'Привилегии','items'=>'Предметы','services'=>'Услуги','history'=>'История','admin'=>'Управление','help'=>'Поддержка','info'=>'О сервере','coins'=>'TwixCoin','month'=>'Diamond · 30 дней','shards'=>'Осколки','pick'=>'Кирка','xp'=>'Знания древних','money'=>'Богатство','clan'=>'Казна кланов','time'=>'Время в игре','kills'=>'Победы','buyer'=>'Байер','settings'=>'Безопасность'];
foreach(['coal','iron','gold','diamond','emerald','netherite'] as $k)$cards[$k]=ucfirst($k);
foreach($cards as $key=>$title){
    $path='assets/'.$key.'.png';if(file_exists($path))continue;
    $im=imagecreatetruecolor(1200,460);
    imagefill($im,0,0,0x090413);
    for($r=650;$r>0;$r-=3){
        $f=(1-$r/650)**1.6;
        imagefilledellipse($im,915,235,2*$r,2*$r,imagecolorallocate($im,9+round(104*$f),4+round(25*$f),19+round(190*$f)));
    }
    for($i=0;$i<250;$i++){
        $x=mt_rand(0,1200);$y=mt_rand(0,460);if($x<700&&$y>80&&$y<350)continue;
        $n=mt_rand(0,15)?1:5;
        imageline($im,$x-$n,$y,$x+$n,$y,0xab83ef);
        imageline($im,$x,$y-$n,$x,$y+$n,0xab83ef);
    }
    foreach([338,350] as $d)imageellipse($im,915,225,$d,$d,0xab69ed);
    $accent=['diamond'=>0x52dcff,'gold'=>0xffbd3f,'emerald'=>0x3ee3ac,'netherite'=>0xfc517d,'iron'=>0xe9eeff,'coal'=>0x928ca4][$key]??0xb362ff;
    foreach([[815,272,36,84],[1010,233,40,90],[912,221,77,148]] as [$x,$y,$w,$h]){
        $a=[$x+13,$y-$h];$b=[$x-$w,$y-19];$c=[$x-14,$y+$h];$d=[$x+$w,$y-28];$o=[$x,$y+8];
        foreach([[...$a,...$b,...$o,0xe1b6ff],[...$b,...$c,...$o,$accent],[...$a,...$d,...$o,$accent],[...$d,...$o,...$c,0x5e17ad]] as $p){
            $color=array_pop($p);imagefilledpolygon($im,$p,$color);imagepolygon($im,$p,0xf9ecff);
        }
    }
    $size=84;
    while(imagettfbbox($size,0,$font,$title)[2]>615)$size--;
    imagettftext($im,20,0,82,128,0xdcb4ff,$font,'✦   T W I X   /   R P G');
    imagettftext($im,$size,0,78,267,0x7432bf,$font,$title);
    imagettftext($im,$size,0,78,260,0xfaf3ff,$font,$title);
    imagefilledrectangle($im,86,329,136,332,$accent);
    imagettftext($im,16,0,157,339,0xc8a4eb,$font,'М А Г А З И Н    П У С Т О Т Ы');
    imagepng($im,$path);
}

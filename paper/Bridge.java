package ru.twix;
import java.util.*;
import java.net.*;
import java.net.http.*;
import java.time.*;
import java.security.*;
import org.bukkit.*;
import org.bukkit.event.*;
import org.bukkit.plugin.java.JavaPlugin;
import com.google.gson.*;
import static java.nio.charset.StandardCharsets.UTF_8;

public abstract class Bridge extends JavaPlugin implements Listener {
    final Gson json=new Gson();
    private HttpClient http;
    private PinnedTls tls;
    private URI url;
    private String role;
    private BridgeAuth auth;
    public void onEnable(){
        saveDefaultConfig();
        role=getName().substring(4).toLowerCase(Locale.ROOT);
        var dir=getDataFolder().toPath();
        String problem="Проверьте HTTPS-адрес в "+dir.resolve("config.yml");
        try{
            url=URI.create(getConfig().getString("url"));
            if(!"https".equals(url.getScheme()) || url.getHost()==null || url.getUserInfo()!=null ||
               url.getQuery()!=null || url.getFragment()!=null || url.getHost().endsWith(".invalid"))
                throw new IllegalStateException();
            problem="Проверьте "+dir.resolve("secret.key")+" или TWIX_"+role.toUpperCase(Locale.ROOT)
                    +" (одна строка, не менее 32 символов)";
            auth=BridgeAuth.load(dir,role);
            problem="Проверьте публичный сертификат "+dir.resolve("server.crt");
            tls=new PinnedTls(dir.resolve("server.crt"));
            http=tls.client();
            getLogger().info("Twix TLS SHA-256: "+tls.fingerprint());
        }catch(Exception error){
            http=null;
            getLogger().severe("Мост заблокирован. "+problem);
        }
        // Keep Main's pre-login gate registered even when configuration is invalid.
        Bukkit.getPluginManager().registerEvents(this,this);
    }
    void remind(org.bukkit.entity.Player player,JsonObject reply,boolean lobby){
        if(!player.isOnline()||!reply.has("linkBot"))return;
        String name=reply.get("linkBot").getAsString();
        var label=net.kyori.adventure.text.Component.text("Telegram-бот TwixRPG",net.kyori.adventure.text.format.TextColor.color(0xDA9CFF));
        if(name.matches("[a-zA-Z0-9_]{5,32}"))
            label=net.kyori.adventure.text.Component.text("@"+name,net.kyori.adventure.text.format.TextColor.color(0xDA9CFF))
                .clickEvent(net.kyori.adventure.text.event.ClickEvent.openUrl("https://t.me/"+name));
        var link=net.kyori.adventure.text.Component.text("/twixlink",net.kyori.adventure.text.format.TextColor.color(0xDA9CFF));
        if(lobby)link=link.clickEvent(net.kyori.adventure.text.event.ClickEvent.suggestCommand("/twixlink"));
        player.sendMessage(net.kyori.adventure.text.Component.text("✦ TwixRPG ",net.kyori.adventure.text.format.TextColor.color(0xAC60FF))
            .append(net.kyori.adventure.text.Component.text("Привяжи аккаунт к Telegram! "+
                (lobby?"Введи ":"Вернись в лобби и введи "),net.kyori.adventure.text.format.TextColor.color(0xFFFFFF)))
            .append(link).append(net.kyori.adventure.text.Component.text(", затем отправь код в «Личный кабинет» → ",net.kyori.adventure.text.format.TextColor.color(0xFFFFFF)))
            .append(label));
    }
    void sync(Runnable r){Bukkit.getScheduler().runTask(this,r);}
    void async(Runnable r){Bukkit.getScheduler().runTaskAsynchronously(this,r);}
    static Object call(Object obj,String method,Object... args){
        try{
            for(var m:obj.getClass().getMethods())
                if(m.getName().equals(method)&&m.getParameterCount()==args.length){
                    try{return m.invoke(obj,args);}catch(IllegalArgumentException ignored){}
                }
            throw new NoSuchMethodException(method);
        }catch(Exception e){throw new IllegalStateException(method,e);}
    }
    JsonObject send(String op,Object... fields){
        try{
            if(http==null)throw new SecurityException();
            tls.checkValidity();
            var d=new JsonObject();
            d.addProperty("op",op);
            for(int i=0;i<fields.length;i+=2)d.add(fields[i].toString(),json.toJsonTree(fields[i+1]));
            String raw=d.toString(),nonce=UUID.randomUUID().toString(),ts=""+Instant.now().getEpochSecond();
            var req=HttpRequest.newBuilder(url).timeout(Duration.ofSeconds(5))
              .header("Content-Type","application/json").header("X-Role",role)
              .header("X-Time",ts).header("X-Nonce",nonce)
              .header("X-Mac",HexFormat.of().formatHex(auth.sign(role+"\n"+ts+"\n"+nonce+"\n"+raw)))
              .POST(HttpRequest.BodyPublishers.ofString(raw)).build();
            var res=http.send(req,HttpResponse.BodyHandlers.ofString(UTF_8));
            if(res.statusCode()!=200||!MessageDigest.isEqual(auth.sign("response\n"+nonce+"\n"+res.body()),
                HexFormat.of().parseHex(res.headers().firstValue("X-Mac").orElse(""))))throw new SecurityException();
            return JsonParser.parseString(res.body()).getAsJsonObject();
        }catch(Exception e){throw new IllegalStateException("Ошибка API "+op);}
    }
}

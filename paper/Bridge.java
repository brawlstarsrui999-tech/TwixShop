package ru.twix;
import java.util.*;
import java.net.*;
import java.net.http.*;
import java.time.*;
import java.security.*;
import javax.crypto.*;
import javax.crypto.spec.*;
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
    private byte[] key;
    public void onEnable(){
        saveDefaultConfig();
        role=getName().substring(4).toLowerCase(Locale.ROOT);
        try{
        url=URI.create(getConfig().getString("url"));
        key=System.getenv().getOrDefault("TWIX_"+role.toUpperCase(Locale.ROOT),"").getBytes(UTF_8);
        if(key.length<32||!"https".equals(url.getScheme())||url.getHost()==null||url.getUserInfo()!=null||url.getQuery()!=null||url.getFragment()!=null||url.getHost().endsWith(".invalid"))
            throw new IllegalStateException("Настройте секрет и URL до открытия сервера");
        tls=new PinnedTls(getDataFolder().toPath().resolve("server.crt"));
        http=tls.client();
        getLogger().info("Twix TLS SHA-256: "+tls.fingerprint());
        }catch(Exception error){
            http=null;
            getLogger().severe("Мост заблокирован. Проверьте URL, ключ окружения и server.crt: "+error.getClass().getSimpleName());
        }
        Bukkit.getPluginManager().registerEvents(this,this);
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
    byte[] sign(String s)throws Exception{
        Mac m=Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(key,"HmacSHA256"));
        return m.doFinal(s.getBytes(UTF_8));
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
              .header("X-Mac",HexFormat.of().formatHex(sign(role+"\n"+ts+"\n"+nonce+"\n"+raw)))
              .POST(HttpRequest.BodyPublishers.ofString(raw)).build();
            var res=http.send(req,HttpResponse.BodyHandlers.ofString(UTF_8));
            if(res.statusCode()!=200||!MessageDigest.isEqual(sign("response\n"+nonce+"\n"+res.body()),
                HexFormat.of().parseHex(res.headers().firstValue("X-Mac").orElse(""))))throw new SecurityException();
            return JsonParser.parseString(res.body()).getAsJsonObject();
        }catch(Exception e){throw new IllegalStateException("Ошибка API "+op);}
    }
}

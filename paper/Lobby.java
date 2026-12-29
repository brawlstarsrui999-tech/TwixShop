package ru.twix;
import org.bukkit.*;
import org.bukkit.command.*;
import org.bukkit.entity.Player;
import org.bukkit.event.*;
import org.bukkit.event.player.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.event.ClickCallback;
import io.papermc.paper.dialog.Dialog;
import io.papermc.paper.registry.data.dialog.*;
import io.papermc.paper.registry.data.dialog.input.*;
import io.papermc.paper.registry.data.dialog.action.*;
import io.papermc.paper.registry.data.dialog.type.*;

public final class Lobby extends Bridge {
    private final Map<UUID,String> sessions=new HashMap<>();
    private final Set<UUID> reminded=new HashSet<>();
    private final Set<UUID> pending=new HashSet<>();
    private final Map<UUID,Long> cooldown=new HashMap<>();
    private ClassLoader loader;
    private Object manager;
    public void onEnable(){
        super.onEnable();
        try{
            Class<?> ls=Bukkit.getPluginManager().getPlugin("LoginSecurity").getClass();
            loader=ls.getClassLoader();
            manager=ls.getMethod("getSessionManager").invoke(null);
        }catch(Exception e){throw new IllegalStateException(e);}
        Bukkit.getScheduler().runTaskTimer(this,()->{
            for(Player p:Bukkit.getOnlinePlayers()){
                UUID id=p.getUniqueId();
                Object session=call(manager,"getPlayerSession",p);
                if(session==null||!Boolean.TRUE.equals(call(session,"isLoggedIn"))){clear(id);continue;}
                if(!pending.add(id))continue;
                String sid=sessions.computeIfAbsent(id,k->UUID.randomUUID().toString());
                String nick=p.getName();
                async(()->{
                    try{
                        var reply=send("gate","uuid",id,"sid",sid,"nick",nick);
                        int state=reply.get("state").getAsInt();
                        sync(()->{
                            if(!sid.equals(sessions.get(id)))return;
                            if(state>=0&&reply.has("linkBot")&&reminded.add(id))remind(p,reply,true);
                            if(state<0)p.kickPlayer("Вход отклонён или время истекло");
                            else if(state==0&&reply.has("linkBot"))p.sendActionBar(Component.text("✦ Привяжите Telegram через /twixlink"));
                            else if(state==0)p.sendActionBar(Component.text("✦ Подтвердите вход в Telegram"));
                            else p.sendActionBar(Component.text("✦ Вход подтверждён"));
                        });
                    }finally{sync(()->pending.remove(id));}
                });
            }
        },30,60);
    }
    void clear(UUID id){
        reminded.remove(id);
        String sid=sessions.remove(id);
        if(sid!=null)async(()->send("leave","uuid",id,"sid",sid));
    }
    @EventHandler public void quit(PlayerQuitEvent e){clear(e.getPlayer().getUniqueId());}
    @Override public boolean onCommand(CommandSender s,Command cmd,String label,String[] args){
        if(!(s instanceof Player p))return true;
        UUID id=p.getUniqueId();
        if(cooldown.getOrDefault(id,0L)>System.currentTimeMillis())return true;
        cooldown.put(id,System.currentTimeMillis()+5000);
        if(cmd.getName().equals("twixreset")){reset(p);return true;}
        Object session=call(manager,"getPlayerSession",p);
        if(session==null||!Boolean.TRUE.equals(call(session,"isLoggedIn"))){p.sendMessage(Component.text("Сначала войдите через LoginSecurity. Затем откройте ").append(botLink()));return true;}
        String nick=p.getName();
        async(()->{
            String message;
            try{
                var response=send("link","uuid",id,"nick",nick);
                message=response.has("code")
                    ?"Код на 5 минут: "+response.get("code").getAsString()+"\nОтправьте его в «Личный кабинет» → "
                    :"Код недоступен. Проверьте привязку в ";
            }catch(RuntimeException error){
                message="Нет связи с ботом. Повторите позже → ";
            }
            var answer=Component.text(message).append(botLink());
            sync(()->{if(p.isOnline())p.sendMessage(answer);});
        });
        return true;
    }
    private void reset(Player p){
        UUID id=p.getUniqueId();
        p.showDialog(Dialog.create(b->b.empty().base(DialogBase.builder(Component.text("TwixRPG • Новый пароль"))
            .inputs(List.of(DialogInput.text("otp",Component.text("Код из Telegram")).maxLength(16).build(),
                DialogInput.text("pwd",Component.text("Новый пароль (виден на экране)")).maxLength(64).build())).build())
            .type(DialogType.notice(ActionButton.builder(Component.text("Сохранить"))
            .action(DialogAction.customClick((view,audience)->{
                if(audience!=p)return;
                String code=view.getText("otp"),pwd=view.getText("pwd");
                if(code==null||pwd==null||!pwd.matches("[!-~]{12,64}")){p.sendMessage("Нужно 12–64 символа ASCII без пробелов");return;}
                Object session=call(manager,"getPlayerSession",p);
                if(session==null||!Boolean.TRUE.equals(call(session,"isRegistered")))return;
                async(()->{
                    boolean ok=false;
                    try{
                        if(send("redeem","uuid",id,"code",code).has("ok")){
                            String base="com.lenis0012.bukkit.loginsecurity.session.";
                            Class<?> service=loader.loadClass(base+"AuthService");
                            Object action=loader.loadClass(base+"action.ChangePassAction").getConstructor(service,Object.class,String.class)
                               .newInstance(service.getField("PLAYER").get(null),p,pwd);
                            Object result=call(session,"performAction",action);
                            ok=Boolean.TRUE.equals(call(result,"isSuccess"));
                        }
                    }catch(Exception ex){getLogger().warning("Сброс не подтверждён");}
                    final boolean done=ok;
                    sync(()->{if(p.isOnline())p.kickPlayer(done?"Пароль обновлён. Войдите заново.":"Код истёк или сброс не подтверждён");});
                });
            },ClickCallback.Options.builder().uses(1).build())).build()))));
    }
}
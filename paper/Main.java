package ru.twix;
import org.bukkit.*;
import net.kyori.adventure.text.Component;
import org.bukkit.event.*;
import org.bukkit.entity.Player;
import org.bukkit.block.*;
import org.bukkit.event.block.*;
import org.bukkit.event.player.*;
import org.bukkit.event.inventory.*;
import org.bukkit.persistence.PersistentDataType;
import org.bukkit.inventory.InventoryHolder;
import org.black_ixx.playerpoints.*;
import net.luckperms.api.*;
import net.luckperms.api.model.user.User;
import net.luckperms.api.node.NodeType;
import net.luckperms.api.node.types.InheritanceNode;
import java.nio.file.*;
import java.nio.channels.FileChannel;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.time.*;
import com.google.gson.*;

public final class Main extends Bridge {
    PlayerPointsAPI pp;
    LuckPerms lp;
    NamespacedKey owner;
    List<String> ranks=List.of();
    final AtomicBoolean busy=new AtomicBoolean();
    final Set<UUID> guards=ConcurrentHashMap.newKeySet();
    final Map<String,Long> throttles=new HashMap<>();
    Path dir;
    public void onEnable(){
        super.onEnable();
        pp=PlayerPoints.getInstance().getAPI();
        lp=Objects.requireNonNull(Bukkit.getServicesManager().load(LuckPerms.class));
        owner=new NamespacedKey(this,"twix_owner");
        policy=new GameRules(getConfig().getStringList("command-rules"));
        dir=getDataFolder().toPath().resolve("journal");
        try{Files.createDirectories(dir);}catch(Exception e){throw new IllegalStateException(e);}
        Bukkit.getScheduler().runTaskTimerAsynchronously(this,()->{
            if(!busy.compareAndSet(false,true))return;
            try{poll();}catch(Exception e){getLogger().warning("Задание не завершено: "+e.getClass().getSimpleName());}
            finally{busy.set(false);}
        },40,40);
        Bukkit.getScheduler().runTaskTimer(this,this::markets,100,1200);
        Bukkit.getScheduler().runTaskTimer(this,this::players,160,6000);
    }
    @EventHandler public void joined(PlayerJoinEvent event){
        Player player=event.getPlayer();
        UUID id=player.getUniqueId();
        Bukkit.getScheduler().runTaskLater(this,()->{
            if(!player.isOnline())return;
            async(()->{
                var reply=send("linkHint","uuid",id);
                if(reply.has("linkBot"))sync(()->remind(player,reply,false));
            });
        },40L);
    }
    @EventHandler(priority=EventPriority.HIGHEST) public void login(AsyncPlayerPreLoginEvent e){
        boolean pass=false;
        try{pass=send("admit","uuid",e.getUniqueId()).has("ok");}catch(Exception ignored){}
        if(!pass)e.disallow(AsyncPlayerPreLoginEvent.Result.KICK_OTHER,"Сначала войдите через лобби и подтвердите вход");
    }
    <T>T game(Callable<T> c)throws Exception{return Bukkit.getScheduler().callSyncMethod(this,c).get();}
    String rank(User u){
        String best="default";boolean temp=false;
        for(var n:u.getNodes(NodeType.INHERITANCE)){
            String g=n.getGroupName();
            if(n.getValue()&&!n.hasExpired()&&n.getContexts().isEmpty()&&ranks.contains(g)
                &&(ranks.indexOf(g)>ranks.indexOf(best)||g.equals(best)&&!n.hasExpiry())){
                best=g;temp=n.hasExpiry();
            }
        }
        return (temp?"~":"")+best;
    }
    void mark(Path p,String state)throws Exception{
        Path tmp=p.resolveSibling(p.getFileName()+".tmp");
        Files.writeString(tmp,state,StandardOpenOption.CREATE,StandardOpenOption.TRUNCATE_EXISTING,StandardOpenOption.WRITE,StandardOpenOption.SYNC);
        Files.move(tmp,p,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
        if(!System.getProperty("os.name").startsWith("Windows"))
            try(var d=FileChannel.open(dir,StandardOpenOption.READ)){d.force(true);}
    }
    String field(JsonObject o,String k){return o.has(k)?o.get(k).getAsString():"";}
    long nextCatalog;
    GameRules policy;
    void publishCatalog() throws Exception {
        var manager=lp.getGroupManager();
        manager.loadAllGroups().get(10,TimeUnit.SECONDS);
        var groups=manager.getLoadedGroups().stream().map(g->g.getName()).sorted().toList();
        var rules=game(()->policy.prefixes().stream().filter(this::registered).toList());
        send("catalog","groups",groups,"rules",rules);
        nextCatalog=System.currentTimeMillis()+30000;
    }
    boolean registered(String cmd){
        var command=Bukkit.getCommandMap().getCommand(cmd.split(" ",2)[0]);
        return command!=null&&GameRules.valid(command.getName().toLowerCase(Locale.ROOT));
    }
    static void append(StringBuilder text,net.kyori.adventure.text.Component c){
        if(text.length()>2048)return;
        if(c instanceof net.kyori.adventure.text.TextComponent t)text.append(t.content());
        else if(c instanceof net.kyori.adventure.text.TranslatableComponent t)text.append(t.key());
        for(var child:c.children())append(text,child);
    }
    record Reply(boolean accepted,String text){}
    Reply dispatch(String command){
        if(policy.match(command)==null||!registered(command))return new Reply(false,"Команда недоступна.");
        var out=new StringBuilder();
        var sender=Bukkit.createCommandSender(c->{
            if(out.length()<2048){append(out,c);out.append('\n');}
        });
        boolean ok=Bukkit.dispatchCommand(sender,command);
        return new Reply(ok,out.toString().strip());
    }
    void console(JsonObject j,String key)throws Exception{
        Path file=dir.resolve("console-"+key);
        String status="review",message="Неизвестный результат. Проверьте консоль Paper.";
        if(Files.notExists(file)){
            String command=field(j,"command");
            if(policy.match(command)==null||!game(()->registered(command))){
                status="failed";message="Команда отсутствует или запрещена правилами TwixMain.";
            }else{
                mark(file,"executing");
                try{
                    Reply result=game(()->dispatch(command));
                    status=result.accepted()?"done":"review";
                    message=result.text().isBlank()?"Команда передана. Нет текстового ответа.":GameRules.safeOutput(result.text());
                }catch(Exception ignored){status="review";}
            }
            mark(file,status);
        }
        send("consoleResult","id",key,"status",status,"result",message);
    }
    String deliverCommands(List<String> lines,UUID id,String key,boolean groupGranted){
        if(!available(id))return groupGranted?"review":"wait";
        Player p=Bukkit.getPlayer(id);
        boolean verified=true;
        int step=0;
        for(String line:lines){
            step++;
            if(!p.isOnline())return "review";
            String cmd=policy.expand(line,p.getName(),id,key);
            if(cmd==null)return "review";
            int slot=p.getInventory().firstEmpty(),level=p.getLevel(),before=shards(p);
            Reply reply=dispatch(cmd);
            if(!reply.accepted())return "review";
            if(line.equals("spawnerpickaxe:givespawnerpick {player}")){
                if(slot<0)return "review";
                var pick=p.getInventory().getItem(slot);
                if(pick==null||!pick.getType().name().endsWith("_PICKAXE"))return "review";
                var meta=pick.getItemMeta();
                meta.getPersistentDataContainer().set(new NamespacedKey(this,"issued"),PersistentDataType.STRING,key);
                if(!pick.setItemMeta(meta))return "review";
            }else if(line.equals("minecraft:experience add {player} 5 levels")){
                if(p.getLevel()!=level+5)return "review";
            }else if(line.equals("minecraft:give {player} minecraft:amethyst_shard 16")){
                if(shards(p)!=before+16)return "review";
            }else if(!policy.verified(cmd,reply.text())){
                verified=false;
                getLogger().warning("Нет подтверждения выдачи заказа "+key+" (шаг "+step+")");
            }
        }
        return verified?"done":"review";
    }
    void announce(JsonObject notice){
        var violet=net.kyori.adventure.text.format.TextColor.color(0xB679FF);
        var white=net.kyori.adventure.text.format.TextColor.color(0xF3EDFF);
        var message=Component.text("✦  TWIXRPG  •  ОБЪЯВЛЕНИЕ\n",violet)
            .decorate(net.kyori.adventure.text.format.TextDecoration.BOLD);
        Component body=Component.empty().append(message);
        for(var part:notice.getAsJsonArray("parts")){
            var data=part.getAsJsonObject();
            String text=field(data,"text"),url=field(data,"url");
            if(url.isEmpty())body=body.append(Component.text(text,white));
            else{
                var uri=java.net.URI.create(url);
                if(!"https".equals(uri.getScheme())||uri.getHost()==null||uri.getUserInfo()!=null)return;
                body=body.append(Component.text(text,violet)
                    .decorate(net.kyori.adventure.text.format.TextDecoration.UNDERLINED)
                    .hoverEvent(Component.text("Перейти → "+uri.getHost(),white))
                    .clickEvent(net.kyori.adventure.text.event.ClickEvent.openUrl(url)));
            }
        }
        for(Player player:Bukkit.getOnlinePlayers())player.sendMessage(body);
    }
    void poll()throws Exception{
        if(System.currentTimeMillis()>=nextCatalog){
            try{publishCatalog();}catch(Exception e){
                nextCatalog=System.currentTimeMillis()+15000;
                getLogger().warning("Не удалось обновить группы и команды магазина");
            }
        }
        var j=send("poll","inventory",1,"protocol",3,"announcements",game(()->!Bukkit.getOnlinePlayers().isEmpty()));
        if(j.has("notice"))sync(()->announce(j.getAsJsonObject("notice")));
        if(!j.has("ranks"))throw new IllegalStateException("Обновите API магазина");
        ranks=new ArrayList<>();
        for(var g:j.getAsJsonArray("ranks"))ranks.add(g.getAsString());
        if(j.has("guards")){
            Set<UUID> latest=new HashSet<>();
            for(var e:j.getAsJsonArray("guards"))latest.add(UUID.fromString(e.getAsString()));
            guards.addAll(latest);guards.retainAll(latest);
        }
        if(!j.has("id"))return;
        String key=field(j,"id");
        if(!key.matches("[0-9a-f]{24}"))return;
        if("console".equals(field(j,"kind"))){console(j,key);return;}
        UUID id=UUID.fromString(field(j,"uuid"));
        User u=lp.getUserManager().loadUser(id).get(12,TimeUnit.SECONDS);
        String result;
        Path file=dir.resolve(key);
        try{
            result=field(j,"kind").equals("sync")?"done":execute(j,id,u,file);
            if(result.equals("failed")||result.equals("review"))mark(file,result);
        }catch(Exception ex){
            result="review";
            mark(file,result);
        }
        send("report","uuid",id,"id",key,"status",result,"rank",rank(u),"balance",game(()->pp.look(id)));
    }
    String take(JsonObject j,UUID id,User u,Path file)throws Exception{
        String group=field(j,"target"),cmd=field(j,"command"),source=field(j,"source");
        if(!source.matches("[0-9a-f]{24}")||j.get("delta").getAsInt()!=0)return "failed";
        if(!group.isEmpty()){
            if(lp.getGroupManager().getGroup(group)==null||!cmd.isEmpty())return "failed";
            boolean temporary=j.get("days").getAsInt()>0;
            Path stamp=dir.resolve(source+".expiry");
            if(temporary&&!Files.exists(stamp))return "failed";
            for(var n:u.getNodes(NodeType.INHERITANCE)){
                if(!n.getValue()||n.hasExpired()||!n.getContexts().isEmpty()
                   ||!group.equals(n.getGroupName())||n.hasExpiry()!=temporary)continue;
                if(temporary&&n.getExpiry().getEpochSecond()!=Long.parseLong(Files.readString(stamp)))continue;
                mark(file,"revoking");
                if(!u.data().remove(n).wasSuccessful())return "review";
                lp.getUserManager().saveUser(u).get(12,TimeUnit.SECONDS);
                return "done";
            }
            return "failed";
        }
        if(!cmd.isEmpty()&&policy.match(cmd.replace("{player}","Player"))==null)return "failed";
        if(!game(()->Bukkit.getPlayer(id)!=null))return "wait";
        mark(file,"revoking");
        return game(()->{
            Player p=Bukkit.getPlayer(id);
            if(p==null)return "wait";
            var inv=p.getInventory();
            if(cmd.equals("minecraft:experience add {player} 5 levels")){
                if(p.getLevel()<5)return "failed";
                p.giveExpLevels(-5);
                return "done";
            }
            if(cmd.equals("minecraft:give {player} minecraft:amethyst_shard 16")){
                var stack=new org.bukkit.inventory.ItemStack(Material.AMETHYST_SHARD,16);
                if(!inv.containsAtLeast(stack,16))return "failed";
                return inv.removeItem(stack).isEmpty()?"done":"review";
            }
            if(cmd.equals("spawnerpickaxe:givespawnerpick {player}")){
                for(int slot=0;slot<inv.getSize();slot++){
                    var item=inv.getItem(slot);
                    if(item!=null&&item.hasItemMeta()&&source.equals(item.getItemMeta()
                         .getPersistentDataContainer().get(new NamespacedKey(this,"issued"),PersistentDataType.STRING))){
                        inv.setItem(slot,null);
                        return "done";
                    }
                }
            }
            return "failed";
        });
    }
    String execute(JsonObject j,UUID id,User u,Path file)throws Exception{
        if(j.has("reconcile")&&Files.notExists(file))return "review";
        String s=Files.notExists(file)?"new":Files.readString(file);
        if(Set.of("failed","done","review").contains(s))return s;
        if(!Set.of("new","charged").contains(s))return "review";
        String group=field(j,"target"),cmd=field(j,"command");
        int delta=j.get("delta").getAsInt();
        String kind=field(j,"kind");
        if(kind.equals("take")){
            String result=take(j,id,u,file);
            mark(file,result.equals("wait")?"new":result);
            return result;
        }
        boolean gift=kind.equals("gift"),buy=gift||kind.equals("buy");
        if(gift?delta!=0:buy?delta>=0:!Set.of("credit","adjust","bonus").contains(kind))return "review";
        List<String> lines=cmd.isEmpty()?List.of():List.of(cmd.split("\\n",-1));
        if(buy&&group.isEmpty()&&lines.isEmpty())return "failed";
        if(buy&&!group.isEmpty()){
            if(!ranks.contains(group)||lp.getGroupManager().getGroup(group)==null||!rank(u).equals(field(j,"expected"))
                ||ranks.indexOf(group)<=ranks.indexOf(rank(u).replace("~","")))return s.equals("new")?"failed":"review";
        }
        if(buy&&!lines.isEmpty()){
            if(lines.size()>12||cmd.length()>800||!game(()->{
                Player online=Bukkit.getPlayer(id);
                String player=online==null?"Player":online.getName();
                return lines.stream().allMatch(line->policy.expand(line,player,id,field(j,"id"))!=null&&registered(line));
            }))
                return s.equals("new")?"failed":"review";
            if(!game(()->available(id)))return "wait";
        }
        if(s.equals("new")&&!gift){
            mark(file,"changing");
            String status=game(()->{
                int b=pp.look(id);
                if((long)b+delta<0)return "failed";
                if((long)b+delta>Integer.MAX_VALUE)return "review";
                boolean ok=delta<0?pp.take(id,-delta):pp.give(id,delta);
                return ok&&pp.look(id)==b+delta?(buy?"charged":"done"):"review";
            });
            mark(file,status);
            if(!status.equals("charged"))return status;
        }
        mark(file,"issuing");
        String result="review";
        if(!group.isEmpty()){
            var n=InheritanceNode.builder(group);
            int days=j.get("days").getAsInt();
            if(days>0){
                var expiry=Instant.now().plus(Duration.ofDays(days));
                mark(dir.resolve(field(j,"id")+".expiry"),Long.toString(expiry.getEpochSecond()));
                n.expiry(expiry);
            }
            if(rank(u).equals(field(j,"expected"))&&u.data().add(n.build()).wasSuccessful()){
                lp.getUserManager().saveUser(u).get(12,TimeUnit.SECONDS);
                result="done";
            }
        }
        if(!lines.isEmpty()&&(group.isEmpty()||result.equals("done")))
            result=game(()->deliverCommands(lines,id,field(j,"id"),!group.isEmpty()));
        mark(file,result.equals("wait")?"charged":result);
        return result;
    }
    int shards(Player p){
        int n=0;
        for(var i:p.getInventory().getStorageContents())if(i!=null&&i.getType()==Material.AMETHYST_SHARD)n+=i.getAmount();
        return n;
    }
    boolean available(UUID id){var p=Bukkit.getPlayer(id);return p!=null&&p.getInventory().firstEmpty()>=0;}

    @EventHandler(priority=EventPriority.MONITOR,ignoreCancelled=true)
    public void place(BlockPlaceEvent e){
        var id=e.getPlayer().getUniqueId();
        if(e.getBlockPlaced().getState() instanceof Chest c){
            var data=c.getPersistentDataContainer();
            data.remove(owner);
            if(guards.contains(id))data.set(owner,PersistentDataType.STRING,id.toString());
            c.update(false,false);
        }
    }
    @EventHandler(priority=EventPriority.MONITOR,ignoreCancelled=true)
    public void open(InventoryOpenEvent e){
        if(!(e.getPlayer() instanceof Player p))return;
        var holder=e.getInventory().getHolder();
        List<Chest> boxes=new ArrayList<>();
        if(holder instanceof Chest c)boxes.add(c);
        if(holder instanceof DoubleChest pair){
            if(pair.getLeftSide() instanceof Chest c)boxes.add(c);
            if(pair.getRightSide() instanceof Chest c)boxes.add(c);
        }
        long now=System.currentTimeMillis();
        Set<String> sent=new HashSet<>();
        for(var c:boxes){
            String uid=c.getPersistentDataContainer().get(owner,PersistentDataType.STRING);
            if(uid==null||uid.equals(p.getUniqueId().toString())||!guards.contains(UUID.fromString(uid))||!sent.add(uid))continue;
            String loc=c.getWorld().getName()+" "+c.getX()+" "+c.getY()+" "+c.getZ();
            String key=uid+":"+loc;
            if(throttles.getOrDefault(key,0L)>now||throttles.getOrDefault(uid,0L)>now)continue;
            throttles.put(key,now+900000);throttles.put(uid,now+10000);
            String nick=p.getName();
            async(()->send("chest","uuid",uid,"nick",nick,"loc",loc));
        }
    }
    void markets(){
        throttles.values().removeIf(n->n<System.currentTimeMillis());
        var clan=Bukkit.getPluginManager().getPlugin("ClanPlugin");
        if(clan!=null)try{
            List<Object> rows=new ArrayList<>();
            for(Object c:(Collection<?>)call(call(clan,"getClanManager"),"getAllClans")){
                Set<Object> ids=new HashSet<>((Collection<?>)call(c,"getMembers"));
                ids.add(call(c,"getOwner"));
                rows.add(List.of(call(c,"getId"),call(c,"getName"),call(c,"getBalance"),ids));
            }
            async(()->send("clans","rows",rows));
        }catch(Exception e){getLogger().warning("Проверьте ClanPlugin");}
        var buyer=Bukkit.getPluginManager().getPlugin("BuyerPlugin");
        if(buyer!=null)try{
            var type=buyer.getClass().getClassLoader().loadClass("com.buyerplugin.ShopRegistry");
            Map<String,Object> rows=new TreeMap<>();
            for(Object i:(Collection<?>)type.getMethod("getAllItems").invoke(null))
                rows.put(call(i,"getId").toString(),List.of(call(i,"getDisplayName"),call(i,"getSellPrice"),call(i,"getBuyPrice")));
            Object epoch=call(call(buyer,"getShopData"),"getNextResetEpoch");
            async(()->send("buyer","rows",rows,"epoch",epoch));
        }catch(Exception e){getLogger().warning("Проверьте BuyerPlugin");}
    }
    void players(){
        try{
            Object economy=Bukkit.getServicesManager().load(Class.forName("net.milkbowl.vault.economy.Economy"));
            var queue=new ArrayDeque<>(Arrays.asList(Bukkit.getOfflinePlayers()));
            List<Object> rows=new ArrayList<>();
            Bukkit.getScheduler().runTaskTimer(this,task->{
                for(int i=0;i<4&&!queue.isEmpty();i++){
                    var p=queue.remove();
                    if(p.getName()==null)continue;
                    rows.add(List.of(p.getUniqueId(),p.getName(),call(economy,"getBalance",p),
                        p.getStatistic(Statistic.PLAY_ONE_MINUTE)/20,p.getStatistic(Statistic.PLAYER_KILLS)));
                }
                if(rows.size()>=100||queue.isEmpty()){
                    var batch=List.copyOf(rows);rows.clear();
                    async(()->send("stats","rows",batch));
                }
                if(queue.isEmpty())task.cancel();
            },1,1);
        }catch(Exception e){getLogger().warning("Проверьте Vault");}
    }
}
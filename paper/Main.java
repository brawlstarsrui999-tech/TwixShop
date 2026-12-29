package ru.twix;
import org.bukkit.*;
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
    List<String> ranks,commands;
    final AtomicBoolean busy=new AtomicBoolean();
    final Set<UUID> guards=ConcurrentHashMap.newKeySet();
    final Map<String,Long> throttles=new HashMap<>();
    Path dir;
    public void onEnable(){
        super.onEnable();
        pp=PlayerPoints.getInstance().getAPI();
        lp=Objects.requireNonNull(Bukkit.getServicesManager().load(LuckPerms.class));
        owner=new NamespacedKey(this,"twix_owner");
        ranks=getConfig().getStringList("ranks");
        commands=getConfig().getStringList("commands");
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
    void poll()throws Exception{
        var j=send("poll","inventory",1);
        if(j.has("guards")){
            Set<UUID> latest=new HashSet<>();
            for(var e:j.getAsJsonArray("guards"))latest.add(UUID.fromString(e.getAsString()));
            guards.addAll(latest);guards.retainAll(latest);
        }
        if(!j.has("id"))return;
        UUID id=UUID.fromString(field(j,"uuid"));
        User u=lp.getUserManager().loadUser(id).get(12,TimeUnit.SECONDS);
        String key=field(j,"id");
        if(!key.matches("[0-9a-f]{24}"))return;
        String result=field(j,"kind").equals("sync")?"done":execute(j,id,u,dir.resolve(key));
        send("report","uuid",id,"id",key,"status",result,"rank",rank(u),"balance",game(()->pp.look(id)));
    }
    String take(JsonObject j,UUID id,User u,Path file)throws Exception{
        String group=field(j,"target"),cmd=field(j,"command"),source=field(j,"source");
        if(!source.matches("[0-9a-f]{24}")||j.get("delta").getAsInt()!=0)return "failed";
        if(!group.isEmpty()){
            if(!ranks.contains(group)||!cmd.isEmpty())return "failed";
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
        if(!commands.contains(cmd))return "failed";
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
        if(buy&&!group.isEmpty()){
            if(!ranks.contains(group)||lp.getGroupManager().getGroup(group)==null||!rank(u).equals(field(j,"expected"))
                ||ranks.indexOf(group)<=ranks.indexOf(rank(u).replace("~","")))return s.equals("new")?"failed":"review";
        }else if(buy){
            if(!commands.contains(cmd)||!game(()->Bukkit.getCommandMap().getCommand(cmd.split(" ")[0])!=null))return s.equals("new")?"failed":"review";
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
        }else result=game(()->{
            if(!available(id))return "wait";
            Player p=Bukkit.getPlayer(id);
            if(!p.getName().matches("[A-Za-z0-9_]{1,16}"))return "review";
            int slot=p.getInventory().firstEmpty(),level=p.getLevel(),before=shards(p);
            if(!Bukkit.dispatchCommand(Bukkit.getConsoleSender(),cmd.replace("{player}",p.getName())
              .replace("{uuid}",id.toString()).replace("{order}",field(j,"id"))))return "review";
            if(cmd.startsWith("spawnerpickaxe:")){
                var pick=p.getInventory().getItem(slot);
                if(pick==null||!pick.getType().name().endsWith("_PICKAXE"))return "review";
                var meta=pick.getItemMeta();
                meta.getPersistentDataContainer().set(new NamespacedKey(this,"issued"),PersistentDataType.STRING,field(j,"id"));
                if(!pick.setItemMeta(meta))return "review";
            }
            if(cmd.equals("minecraft:experience add {player} 5 levels")&&p.getLevel()!=level+5)return "review";
            if(cmd.equals("minecraft:give {player} minecraft:amethyst_shard 16")&&shards(p)!=before+16)return "review";
            return "done";
        });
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
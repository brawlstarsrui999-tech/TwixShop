package ru.twix;

import java.util.*;

public final class RulesCheck {
    public static void main(String[] args) {
        GameRules rules=new GameRules(List.of("kits:kit grant | Delivered","list","shell","say"));
        UUID uuid=UUID.randomUUID();
        String key="0".repeat(24);
        String line="kits:kit grant {player} {uuid} {order}";
        String expanded=rules.expand(line,"Void_7",uuid,key);
        if(!("kits:kit grant Void_7 "+uuid+" "+key).equals(expanded)) throw new AssertionError();
        if(!rules.verified(expanded,"Delivered to Void_7")||rules.verified(expanded,"Error")||
            rules.verified(expanded,"")) throw new AssertionError();
        if(rules.expand(line,"Bad Name",uuid,key)!=null||rules.expand(line,"Good",uuid,"?")!=null)
            throw new AssertionError();
        for(String cmd:List.of("kits:kit grantOther","kits:kit grant {name}","list\nsay nope",
            "list; stop","shell","say ../data","say secret.key","say .env","say token"))
            if(rules.match(cmd)!=null) throw new AssertionError(cmd);
        if(GameRules.safeOutput("token: value").contains("value"))throw new AssertionError();
    }
}

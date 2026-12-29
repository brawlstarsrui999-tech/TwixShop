package ru.twix;

import java.util.*;
import java.util.regex.Pattern;

/** Local game-command policy, independent from Telegram and scoped to this Paper server. */
final class GameRules {
    private final Map<String,String> rules=new LinkedHashMap<>();
    private static final Pattern ROOT=Pattern.compile("[a-z0-9_-]+(?::[a-z0-9_-]+)?");
    private static final Pattern UNSAFE=Pattern.compile("(?i)(?:^|[ :])(op|deop|sudo|execute|eval|shell|bash|cmd|script|runcommand|console|rcon|file|files|env|debug|dump|paste|token|password|secret|download|upload|plugman|js|reload|restart|stop)(?:[ .=:]|$)|[.]env|[.]key|[.]pem|[\\p{Cntrl}\\p{Cf}\\p{Zl}\\p{Zp}]|\\.\\.|[/\\\\]|[;&|$<>]|[0-9]{7,}:[a-zA-Z0-9_-]{20,}");
    GameRules(List<String> config){
        for(String entry:config){
            String[] parts=entry.split("\\|",2);
            String prefix=parts[0].strip();
            if(valid(prefix)&&!prefix.contains("{")&&!prefix.contains("}"))
                rules.put(prefix,parts.length==2?parts[1].strip():"");
        }
    }
    static boolean valid(String command){
        return !command.isBlank()&&command.length()<=800&&ROOT.matcher(command.split(" ",2)[0]).matches()
            &&!UNSAFE.matcher(command).find();
    }
    Set<String> prefixes(){return rules.keySet();}
    String match(String command){
        if(!valid(command)||command.contains("{")||command.contains("}"))return null;
        return rules.keySet().stream().filter(p->command.equals(p)||command.startsWith(p+" "))
            .max(Comparator.comparingInt(String::length)).orElse(null);
    }
    String expand(String template,String player,UUID uuid,String order){
        if(!player.matches("[A-Za-z0-9_]{1,16}")||!order.matches("[0-9a-f]{24}"))return null;
        String command=template.replace("{player}",player).replace("{uuid}",uuid.toString()).replace("{order}",order);
        return match(command)==null?null:command;
    }
    boolean verified(String command,String output){
        String signal=rules.get(match(command));
        return signal!=null&&!signal.isEmpty()&&output.strip().startsWith(signal);
    }
    static String safeOutput(String output){
        if(output.matches("(?is).*(?:token|password|secret|парол|токен|ключ|private key|\\.env|[a-zA-Z0-9_-]{32,}|[/\\\\]).*"))return "Скрыт потенциально конфиденциальный вывод.";
        return output.substring(0,Math.min(1100,output.length()));
    }
}

package ru.twix;
import java.net.URI;
import java.net.http.*;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.security.MessageDigest;
import static java.nio.charset.StandardCharsets.UTF_8;

public class HostCheck {
    public static void main(String[] args) throws Exception {
        Path folder=Path.of(args[0]);
        String role=args[1];
        String ts=Long.toString(Instant.now().getEpochSecond()), nonce=UUID.randomUUID().toString();
        String body="{\"op\":\"health\"}";
        var auth=BridgeAuth.load(folder,role);
        var tls=new PinnedTls(folder.resolve("server.crt"));
        var req=HttpRequest.newBuilder(URI.create(args[2]))
            .header("X-Role",role).header("X-Time",ts).header("X-Nonce",nonce)
            .header("X-Mac",HexFormat.of().formatHex(auth.sign(role+"\n"+ts+"\n"+nonce+"\n"+body)))
            .POST(HttpRequest.BodyPublishers.ofString(body)).build();
        var client=tls.client();
        var result=client.send(req,HttpResponse.BodyHandlers.ofString(UTF_8));
        if(result.statusCode()!=200 || !MessageDigest.isEqual(auth.sign("response\n"+nonce+"\n"+result.body()),
            HexFormat.of().parseHex(result.headers().firstValue("X-Mac").orElseThrow())))throw new AssertionError();
        if(client.send(req,HttpResponse.BodyHandlers.discarding()).statusCode()!=409)throw new AssertionError();
        Path file=folder.resolve("secret.key");
        Files.writeString(file,UUID.randomUUID().toString());
        var wrong=BridgeAuth.load(folder,role);
        if(System.getenv("TWIX_"+role.toUpperCase(Locale.ROOT))==null){
            var invalid=HttpRequest.newBuilder(req,(n,v)->true)
                .setHeader("X-Mac",HexFormat.of().formatHex(wrong.sign(role+"\n"+ts+"\n"+nonce+"\n"+body))).build();
            if(client.send(invalid,HttpResponse.BodyHandlers.discarding()).statusCode()!=401)throw new AssertionError();
            Files.writeString(file,"short");
            try{BridgeAuth.load(folder,role);throw new AssertionError();}catch(java.io.IOException expected){}
            Files.delete(file);
            try{BridgeAuth.load(folder,role);throw new AssertionError();}catch(java.io.IOException expected){}
        }
    }
}

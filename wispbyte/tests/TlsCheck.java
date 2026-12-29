package ru.twix;

import java.net.URI;
import java.net.http.*;
import java.nio.file.Path;
import javax.net.ssl.SSLHandshakeException;

public class TlsCheck {
    public static void main(String[] args) throws Exception {
        var tls=new PinnedTls(Path.of(args[0]));
        var request=HttpRequest.newBuilder(URI.create(args[1])).POST(HttpRequest.BodyPublishers.ofString("{}")).build();
        try {
            var response=tls.client().send(request,HttpResponse.BodyHandlers.discarding());
            if (!args[2].equals("ok") || response.statusCode()!=401)
                throw new AssertionError("Expected valid TLS with HMAC rejection only for positive fixture");
        } catch(SSLHandshakeException ex) {
            if(args[2].equals("ok"))throw ex;
            System.out.println("Rejected "+args[2]+": "+ex.getClass().getSimpleName());
        }
    }
}

package ru.twix;

import static java.nio.charset.StandardCharsets.UTF_8;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.Locale;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

final class BridgeAuth {
    private final SecretKeySpec key;

    private BridgeAuth(String secret) {
        key = new SecretKeySpec(secret.getBytes(UTF_8), "HmacSHA256");
    }

    static BridgeAuth load(Path dir, String role) throws IOException {
        String env = "TWIX_" + role.toUpperCase(Locale.ROOT);
        String secret = System.getenv(env);
        Path file = dir.resolve("secret.key");
        String source = env;
        if (secret == null || secret.isBlank()) {
            source = file.toString();
            if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) || Files.size(file)>4096)
                throw new IOException("Нет корректного файла " + source + " или переменной " + env);
            secret = Files.readString(file, UTF_8);
            if (secret.startsWith("\uFEFF")) secret = secret.substring(1);
            secret = secret.stripTrailing();
        }
        if (secret.length()<32 || secret.startsWith("TWIX_MAIN=") || secret.startsWith("TWIX_LOBBY=")
                || secret.codePoints().anyMatch(c -> Character.isWhitespace(c) || Character.isISOControl(c)))
            throw new IOException(source + ": нужен один секрет от 32 символов без пробелов и имени переменной");
        return new BridgeAuth(secret);
    }

    byte[] sign(String data) throws java.security.GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(key);
        return mac.doFinal(data.getBytes(UTF_8));
    }
}

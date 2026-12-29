package ru.twix;

import javax.net.ssl.*;
import java.net.Socket;
import java.net.http.HttpClient;
import java.nio.file.*;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.time.Duration;
import java.util.*;
import java.io.ByteArrayInputStream;

/** Private TLS context scoped to one bridge. JSSE performs HTTPS/SAN verification. */
final class PinnedTls extends X509ExtendedTrustManager {
    private final X509Certificate pin;
    private final X509ExtendedTrustManager delegate;

    PinnedTls(Path file) throws Exception {
        byte[] pem = Files.readAllBytes(file);
        if (new String(pem, java.nio.charset.StandardCharsets.US_ASCII).contains("PRIVATE KEY"))
            throw new CertificateException("Never copy a private key to Paper");
        var certs = CertificateFactory.getInstance("X.509")
            .generateCertificates(new ByteArrayInputStream(pem));
        if (certs.size()!=1) throw new CertificateException("Expected one public certificate");
        pin = (X509Certificate) certs.iterator().next();
        pin.checkValidity();
        pin.verify(pin.getPublicKey());
        if (pin.getBasicConstraints()!=-1 || pin.getSubjectAlternativeNames()==null ||
            pin.getExtendedKeyUsage()==null || !pin.getExtendedKeyUsage().contains("1.3.6.1.5.5.7.3.1"))
            throw new CertificateException("Not a Twix server certificate");
        KeyStore trust=KeyStore.getInstance("PKCS12");
        trust.load(null,null);
        trust.setCertificateEntry("twix",pin);
        var factory=TrustManagerFactory.getInstance("PKIX");
        factory.init(trust);
        delegate=Arrays.stream(factory.getTrustManagers())
            .filter(X509ExtendedTrustManager.class::isInstance)
            .map(X509ExtendedTrustManager.class::cast).findFirst().orElseThrow();
    }

    HttpClient client() throws GeneralSecurityException {
        SSLContext ssl=SSLContext.getInstance("TLS");
        ssl.init(null,new TrustManager[]{this},null);
        SSLParameters params=ssl.getDefaultSSLParameters();
        params.setProtocols(new String[]{"TLSv1.3","TLSv1.2"});
        params.setEndpointIdentificationAlgorithm("HTTPS");
        return HttpClient.newBuilder().sslContext(ssl).sslParameters(params)
            .followRedirects(HttpClient.Redirect.NEVER).connectTimeout(Duration.ofSeconds(3)).build();
    }
    void checkValidity() throws CertificateException { pin.checkValidity(); }
    String fingerprint() throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(pin.getEncoded()));
    }
    private void check(X509Certificate[] chain) throws CertificateException {
        if(chain==null || chain.length==0 || !pin.equals(chain[0]))
            throw new CertificateException("Twix TLS pin mismatch");
        checkValidity();
    }
    public void checkServerTrusted(X509Certificate[] c,String a,SSLEngine e) throws CertificateException {
        check(c);
        if(!"HTTPS".equals(e.getSSLParameters().getEndpointIdentificationAlgorithm()))
            throw new CertificateException("HTTPS identity verification required");
        delegate.checkServerTrusted(c,a,e);
    }
    public void checkServerTrusted(X509Certificate[] c,String a,Socket s) throws CertificateException {
        check(c);
        if(!(s instanceof SSLSocket ssl) || !"HTTPS".equals(ssl.getSSLParameters().getEndpointIdentificationAlgorithm()))
            throw new CertificateException("HTTPS identity verification required");
        delegate.checkServerTrusted(c,a,s);
    }
    public void checkServerTrusted(X509Certificate[] c,String a) throws CertificateException {
        throw new CertificateException("Missing endpoint");
    }
    public X509Certificate[] getAcceptedIssuers(){ return delegate.getAcceptedIssuers(); }
    public void checkClientTrusted(X509Certificate[] c,String a) throws CertificateException {delegate.checkClientTrusted(c,a);}
    public void checkClientTrusted(X509Certificate[] c,String a,Socket s) throws CertificateException {delegate.checkClientTrusted(c,a,s);}
    public void checkClientTrusted(X509Certificate[] c,String a,SSLEngine e) throws CertificateException {delegate.checkClientTrusted(c,a,e);}
}

"""Read-only check: validate TLS, exact certificate and signed response."""
import asyncio,os,uuid,ssl,hmac,http.client,json
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.hazmat.primitives import hashes
from setup_tls import paths,read_public,URL
from storage import now
from bridge import mac

def check(url,keys,certpath):
    parts=urlsplit(url)
    if parts.scheme!='https' or parts.username is not None or parts.query or parts.fragment or not parts.hostname:
        raise ValueError('Нужен HTTPS URL без логина и параметров')
    cert=read_public(certpath)
    der=cert.public_bytes(Encoding.DER)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.hostname_checks_common_name=False
    context.load_verify_locations(cadata=cert.public_bytes(Encoding.PEM).decode('ascii'))
    print('SHA-256:',cert.fingerprint(hashes.SHA256()).hex())
    for role,secret in keys.items():
        if len(secret)<32:raise ValueError('Слишком короткий ключ HMAC')
        ts=str(now());nonce=str(uuid.uuid4());body=b'{"op":"health"}'
        headers={'X-Nonce':nonce,'X-Time':ts,'X-Role':role,'Content-Type':'application/json','X-Mac':mac(secret,role+'\n'+ts+'\n'+nonce,body)}
        for payload,status in [(body+b' ',401),(body,200),(body,409)]:
            conn=http.client.HTTPSConnection(parts.hostname,parts.port or 443,timeout=12,context=context)
            try:
                conn.connect()
                if not hmac.compare_digest(conn.sock.getpeercert(binary_form=True),der):
                    raise ssl.SSLCertVerificationError('Подмена сертификата')
                conn.request('POST',parts.path or '/',body=payload,headers=headers)
                r=conn.getresponse()
                if r.status!=status:raise RuntimeError(f'{role}: HTTP {r.status}, ожидался {status}')
                if status==200:
                    data=r.read(4096)
                    if not hmac.compare_digest(mac(secret,'response\n'+nonce,data),r.getheader('X-Mac','')) or json.loads(data)!=dict(ok=True,role=role):
                        raise RuntimeError('Неверный ответ моста')
            finally:conn.close()
        print(role,'TLS + HMAC OK, tamper 401, replay 409')

async def probe(url,keys,certpath):
    await asyncio.to_thread(check,url,keys,certpath)

if __name__=='__main__':
    from settings import load_settings
    load_settings()
    keys={k:os.environ['TWIX_'+k.upper()] for k in ['main','lobby'] if os.getenv('TWIX_'+k.upper())}
    if not keys:raise SystemExit('Укажите TWIX_MAIN и/или TWIX_LOBBY')
    check(os.getenv('PUBLIC_API_URL',URL),keys,paths()[0])

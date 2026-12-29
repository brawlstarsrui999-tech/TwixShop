"""Read-only check of the Wispbyte public TLS endpoint."""
import os, asyncio, uuid, hmac
import aiohttp
from urllib.parse import urlsplit
from storage import now
from bridge import mac

async def probe(url,keys,context=True):
    parts=urlsplit(url)
    if parts.scheme!='https' or parts.username or parts.query or parts.fragment or not parts.hostname:
        raise ValueError('Нужен HTTPS URL без логина и параметров')
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
        for role,secret in keys.items():
            ts=str(now());nonce=str(uuid.uuid4());body=b'{"op":"health"}'
            headers={'X-Nonce':nonce,'X-Time':ts,'X-Role':role,'X-Mac':mac(secret,role+'\n'+ts+'\n'+nonce,body)}
            for payload,status in [(body+b' ',401),(body,200),(body,409)]:
                async with session.post(url,data=payload,headers=headers,allow_redirects=False,ssl=context) as r:
                    if r.status!=status:raise RuntimeError(f'{role}: HTTP {r.status}, ожидался {status}')
                    if status==200:
                        data=await r.read()
                        if not hmac.compare_digest(mac(secret,'response\n'+nonce,data),r.headers.get('X-Mac','')) or await r.json()!=dict(ok=True,role=role):
                            raise RuntimeError('Неверный ответ моста')
            print(role,'TLS + HMAC OK, tamper 401, replay 409')

if __name__=='__main__':
    asyncio.run(probe(os.environ['PUBLIC_API_URL'],{k:os.environ['TWIX_'+k.upper()] for k in ['main','lobby']}))

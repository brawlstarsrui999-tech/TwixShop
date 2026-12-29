import tempfile, ssl, os, asyncio, unittest, subprocess, shutil, ipaddress
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestServer
from cryptography import x509
from setup_tls import generate,IP
from probe import probe
from bridge import app,tls
from storage import DB

class Pins(unittest.TestCase):
    def test_setup(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,TLS_KEY_PASSWORD=os.urandom(24).hex()):
            a=Path(tmp)/'server.crt';b=Path(tmp)/'server.key'
            c=generate(a,b)
            self.assertEqual(c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress),[ipaddress.ip_address(IP)])
            self.assertEqual(c,generate(a,b))
            if os.name=='posix':self.assertEqual(b.stat().st_mode&0o777,0o600)
            with self.assertRaises(ValueError):generate(a,b,'127.0.0.1')
            a.unlink()
            with self.assertRaises(ValueError):generate(a,b)
    def test_java_python(self):
        async def exercise(folder):
            path=Path(folder)
            keys={role:os.urandom(32).hex() for role in ['main','lobby']}
            db=DB(':memory:')
            try:
                jars=[Path('paper')/('Twix'+role+'.jar') for role in ['Main','Lobby']]
                java=shutil.which('javac') and all(j.exists() for j in jars)
                if os.getenv('GITHUB_ACTIONS'):self.assertTrue(java)
                if java:subprocess.run(['javac','-cp',str(jars[0]),'-d',folder,'tests/TlsCheck.java'],check=True)
                for num,scenario in enumerate(['ok','wrong-pin','wrong-ip']):
                    cert=path/f'cert{num}.crt';private=path/f'key{num}.key'
                    generate(cert,private,'127.0.0.2' if scenario=='wrong-ip' else '127.0.0.1')
                    pin=path/'cert0.crt' if scenario=='wrong-pin' else cert
                    server=TestServer(app(db,keys))
                    with patch.dict(os.environ,TLS_CERT=str(cert),TLS_KEY=str(private)):
                        await server.start_server(ssl=tls())
                    try:
                        url=str(server.make_url('/bridge.php'))
                        if scenario=='ok':await probe(url,keys,pin)
                        else:
                            with self.assertRaises(ssl.SSLCertVerificationError):await probe(url,keys,pin)
                        if java:
                            for jar in jars:
                                proc=await asyncio.create_subprocess_exec('java','-cp',os.pathsep.join([folder,str(jar)]),'ru.twix.TlsCheck',str(pin),url,scenario)
                                self.assertEqual(await proc.wait(),0)
                    finally:await server.close()
            finally:db.conn.close()
        with tempfile.TemporaryDirectory() as tmp:asyncio.run(exercise(tmp))

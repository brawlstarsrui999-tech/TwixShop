import asyncio,os,subprocess,sys,shutil,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestServer
from storage import DB
from setup_tls import generate
from bridge import app,tls

class Hosting(unittest.TestCase):
    def test_start_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for filename in Path('.').glob('*.py'):
                shutil.copy(filename,root)
            env={k:v for k,v in os.environ.items() if not k.startswith(('TWIX_','TLS_','BOT_','SERVER_PORT','PORT','STARS_MODE','REQUIRE_2FA'))}
            (root/'.env').write_text('TWIX_MAIN='+os.urandom(32).hex()+'\nTWIX_LOBBY='+os.urandom(32).hex()+'\nADMIN_IDS=9\nSUPPORT_ID=9\nBOT_TOKEN=111111111:'+os.urandom(22).hex()+'\n')
            # Run full startup, substituting only outbound Telegram calls.
            script="""
import asyncio,bot,start,os,sys
from storage import DB
async def fake(self,method,**params):
    if method=='getMe':return dict(id=123,username='test')
    if method=='getWebhookInfo':return dict(url='')
    assert method=='getUpdates'
    assert self.db.live and not self.db.mandatory
    assert bot.port()==9833
    if sys.argv[1]=='first':self.db.put('fixture','persistent',42)
    else:assert self.db.get('fixture','persistent')==42
    raise RuntimeError("mock-poll-ready")
bot.Telegram.call=fake
start.start()
"""
            for phase in ['first','second']:
                result=subprocess.run([sys.executable,'-c',script,phase],cwd=root,env=env,capture_output=True,text=True,timeout=15)
                self.assertEqual(result.stderr.strip().splitlines()[-1],'mock-poll-ready')
                pair=[(p.read_bytes(),p.stat().st_mtime_ns) for p in [root/'data/tls/server.crt',root/'data/tls/server.key']]
                if phase=='first':saved=pair
                else:self.assertTrue(saved==pair)

    def test_host_files(self):
        async def run(tmp):
            jars=[Path('paper')/('Twix'+role+'.jar') for role in ['Main','Lobby']]
            if not shutil.which('javac') or not all(p.exists() for p in jars):
                if os.getenv('GITHUB_ACTIONS'):self.fail('JDK and both JARs required')
                self.skipTest('Run after Java build')
            path=Path(tmp)
            subprocess.run(['javac','-cp',str(jars[0]),'-d',tmp,'tests/HostCheck.java','tests/RulesCheck.java'],check=True)
            subprocess.run(['java','-cp',os.pathsep.join([tmp,str(jars[0])]),'ru.twix.RulesCheck'],check=True)
            keys={k:os.urandom(32).hex() for k in ['main','lobby']}
            cert=path/'server.crt';priv=path/'server.key'
            generate(cert,priv,'127.0.0.1')
            db=DB(':memory:');server=TestServer(app(db,keys))
            with patch.dict(os.environ,TLS_CERT=str(cert),TLS_KEY=str(priv)):
                await server.start_server(ssl=tls())
            try:
                for jar,role in zip(jars,['main','lobby']):
                    for use_env in [False,True]:
                        folder=path/jar.stem
                        folder.mkdir(exist_ok=True)
                        shutil.copy(cert,folder)
                        env={k:v for k,v in os.environ.items() if not k.startswith('TWIX_')}
                        if use_env:env['TWIX_'+role.upper()]=keys[role]
                        (folder/'secret.key').write_text(('short' if use_env else keys[role])+'\r\n')
                        proc=await asyncio.create_subprocess_exec('java','-cp',os.pathsep.join([tmp,str(jar)]),'ru.twix.HostCheck',str(folder),role,str(server.make_url('/bridge.php')),env=env)
                        self.assertEqual(await proc.wait(),0)
            finally:await server.close();db.conn.close()
        with tempfile.TemporaryDirectory() as tmp:asyncio.run(run(tmp))

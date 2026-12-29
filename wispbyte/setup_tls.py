"""Prepare local TLS on first launch and check it on restart. Never overwrites a key pair."""
import ipaddress, os, ssl, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID

ROOT=Path(__file__).resolve().parent
IP='78.154.103.58'
URL='https://'+IP+':9833/bridge.php'

def paths():
    return (Path(os.getenv('TLS_CERT',ROOT/'data/tls/server.crt')),
            Path(os.getenv('TLS_KEY',ROOT/'data/tls/server.key')))

def read_public(path,ip=None):
    data=Path(path).read_bytes()
    if b'PRIVATE KEY' in data:raise ValueError('Ожидается только публичный сертификат')
    cert,=x509.load_pem_x509_certificates(data)
    if cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
        raise ValueError('CA не разрешён')
    cert.verify_directly_issued_by(cert)
    if not cert.not_valid_before_utc<=datetime.now(timezone.utc)<cert.not_valid_after_utc:
        raise ValueError('Срок действия сертификата истёк или ещё не наступил')
    names=cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    if ip is not None and ip not in names.get_values_for_type(x509.IPAddress):
        raise ValueError('IP отсутствует в SAN')
    return cert

def generate(cert_path,key_path,ip=IP):
    address=ipaddress.ip_address(ip)
    if cert_path.resolve()==key_path.resolve():raise ValueError('Одинаковые пути')
    for path in (cert_path,key_path):
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if path.is_symlink():raise ValueError('Символические ссылки запрещены')
    password=os.getenv('TLS_KEY_PASSWORD','').encode()
    if cert_path.exists()!=key_path.exists():
        raise ValueError('Неполная пара TLS. Восстановите оба файла или выберите новые пути.')
    if not cert_path.exists():
        private=ec.generate_private_key(ec.SECP256R1())
        now=datetime.now(timezone.utc)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,str(address))])
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(private.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now).not_valid_after(now+timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]),critical=False)
            .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
            .add_extension(x509.KeyUsage(True,False,False,False,False,False,False,None,None),critical=True)
            .sign(private,hashes.SHA256()))
        protection=serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
        raw=private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,protection)
        with os.fdopen(os.open(key_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:
            f.write(raw)
        with cert_path.open('xb') as f:f.write(cert.public_bytes(serialization.Encoding.PEM))
    key_path.chmod(0o600)
    cert=read_public(cert_path,address)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert_path,key_path,password=password)
    return cert

def prepare():
    certpath,keypath=paths()
    cert=generate(certpath,keypath,os.getenv('TWIX_IP',IP))
    print('Публичный сертификат:',certpath)
    print('SHA-256:',cert.fingerprint(hashes.SHA256()).hex())
    print('Годен до:',cert.not_valid_after_utc)
    print('На Paper копируйте только публичный server.crt.',flush=True)

if __name__=='__main__':
    from settings import load_settings
    load_settings()
    os.umask(0o077)
    try:
        prepare()
    except (ValueError,OSError) as e:
        sys.exit('TLS: '+str(e))

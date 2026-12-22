"""独立好友服务。默认仅监听本机。--lan 使用私有 HTTPS 证书和注册邀请码。"""
from pathlib import Path
import argparse
import ipaddress
import secrets
import socket
import ssl
import hashlib
import datetime as dt

from community.hub import create_hub


def invitation(folder):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "registration.txt"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(16),encoding="utf8")
    return path.read_text(encoding="utf8").strip()


def make_certificate(folder, addresses):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key, cert = folder/"tls-key.pem", folder/"tls-cert.pem"
    if not key.exists():
        private=ec.generate_private_key(ec.SECP256R1())
        key.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    private=serialization.load_pem_private_key(key.read_bytes(),password=None)
    now=dt.datetime.now(dt.timezone.utc)
    names=[x509.IPAddress(ipaddress.ip_address(ip)) for ip in addresses]
    if cert.exists():
        old=x509.load_pem_x509_certificate(cert.read_bytes())
        valid=old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if (old.public_key().public_numbers()==private.public_key().public_numbers()
            and old.not_valid_after_utc>now+dt.timedelta(days=2) and all(n in valid for n in names)):
            return cert,key
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"TuangParts Friends")])
    signed=(x509.CertificateBuilder().issuer_name(name).subject_name(name).public_key(private.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-dt.timedelta(minutes=10))
            .not_valid_after(now+dt.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(names),False)
            .add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
            .sign(private,hashes.SHA256()))
    cert.write_bytes(signed.public_bytes(serialization.Encoding.PEM))
    return cert,key


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument("--directory", default="friends-data")
    p.add_argument("--port",type=int,default=17870)
    p.add_argument("--lan",action="store_true",help="选择私网地址开启 HTTPS")
    p.add_argument("--address",default="",help="指定此设备的私网 IPv4 地址")
    p.add_argument("--tls-local", action="store_true", help="只在本机测试 HTTPS")
    args=p.parse_args(argv)
    directory=Path(args.directory).resolve()
    secret=invitation(directory)
    hub=create_hub(directory,secret)
    if args.lan or args.tls_local:
        import uvicorn
        from community.controller import addresses as local_addresses
        addresses=local_addresses()
        private=[a for a in addresses if a!="127.0.0.1"]
        if args.tls_local:
            host="127.0.0.1"
        elif args.address and args.address in private:
            host=args.address
        elif len(private)==1 and not args.address:
            host=private[0]
        else:
            p.error("请用 --address 选择本机私网地址，或使用图形面板。可选地址 "+", ".join(private))
        cert,key=make_certificate(directory, addresses)
        pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        options=[f"https://{host}:{args.port}#{pin}"]
        note="好友服务地址，选择双方能访问的同一地址\n"+"\n".join(options)+"\n注册邀请码\n"+secret+"\n仅私下交给认识的好友。每人单独注册，关闭服务后无法联网共享。"
        (directory/"连接邀请.txt").write_text(note,encoding="utf-8-sig")
        print("已生成连接邀请.txt，私钥和数据库请留在本机。",flush=True)
        uvicorn.run(hub,host=host,proxy_headers=False,port=args.port,interface="wsgi",loop="asyncio",
                    http="h11",ws="none",lifespan="off",ssl_certfile=str(cert),ssl_keyfile=str(key),access_log=False)
    else:
        from waitress import serve
        print(f"仅在本机 127.0.0.1:{args.port} 监听。注册邀请码见 registration.txt",flush=True)
        serve(hub,host="127.0.0.1",port=args.port,max_request_body_size=24*1024*1024)


if __name__=="__main__":
    main()

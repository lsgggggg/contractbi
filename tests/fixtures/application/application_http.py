"""A bounded TLS mock on loopback. No external endpoint or production registration."""
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
import json
from pathlib import Path
import ssl
import subprocess


@dataclass
class Loopback:
    base_url: str
    verify: ssl.SSLContext
    sent: list


@contextmanager
def loopback(root, replies):
    root=Path(root);root.mkdir(parents=True)
    config=root/'certificate.conf';cert=root/'certificate.pem';key=root/'certificate.key'
    config.write_text('[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=127.0.0.1\n[ext]\nsubjectAltName=IP:127.0.0.1\n')
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-config',str(config),'-keyout',str(key),'-out',str(cert)],check=True,capture_output=True,timeout=30)
    sent=[];responses=list(replies)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            assert self.path=='/v1/chat/completions'
            assert self.headers.get('Authorization')=='Bearer synthetic-key'
            size=int(self.headers['Content-Length']);assert 0<size<262144
            sent.append(json.loads(self.rfile.read(size)))
            reply=responses.pop(0) if responses else {'status':503}
            raw=reply.get('raw',json.dumps(reply.get('body')).encode())
            self.send_response(reply.get('status',200));self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    server=HTTPServer(('127.0.0.1',0),Handler)
    server.timeout=.2
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
    server.socket=tls.wrap_socket(server.socket,server_side=True)
    verify=ssl.create_default_context(cafile=str(cert))
    thread=Thread(target=server.serve_forever,name='application-loopback',daemon=False);thread.start()
    try:yield Loopback('https://127.0.0.1:'+str(server.server_address[1])+'/v1',verify,sent)
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)
        assert not thread.is_alive()

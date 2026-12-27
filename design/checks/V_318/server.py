import http.server, json, os, ssl, sys, urllib.parse as u
W = "/mnt/www"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a):
        with open("/tmp/srv.log", "a") as f: f.write(s.headers.get("Host", "") + " " + s.path + "\n")
    def send(s, code, b, t="application/octet-stream"):
        s.send_response(code); s.send_header("Content-Type", t); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
    def git(s, args, data=b""):            # 本物の GitHub と同じ smart HTTP（/tmp/dumb が在れば、古い形のまま）
        import subprocess
        env = {"PATH": "/usr/bin:/bin", "HOME": "/nonexist", "GIT_PROTOCOL": s.headers.get("Git-Protocol", "")}
        return subprocess.run(["git", "-c", "safe.directory=*", "-c", "uploadpack.allowAnySHA1InWant=true", "upload-pack", "--stateless-rpc", *args, W + "/t0m0h1r0/ai-research-harness.git"], input=data, stdout=subprocess.PIPE, env=env).stdout
    def do_POST(s):
        import gzip
        n = s.headers.get("Content-Length")
        if n is not None: d = s.rfile.read(int(n))
        else:
            d = b""
            while (k := int(s.rfile.readline().strip() or b"0", 16)): d += s.rfile.read(k); s.rfile.readline()
        if s.headers.get("Content-Encoding") == "gzip": d = gzip.decompress(d)
        if s.headers.get("Host", "").startswith("api.") or not s.path.endswith("ai-research-harness.git/git-upload-pack"): return s.send(403, b"")
        s.send(200, s.git([], d), "application/x-git-upload-pack-result")
    def do_GET(s):
        p = u.urlparse(s.path).path
        if s.headers.get("Host", "").startswith("api."):
            if os.path.exists("/tmp/api-down"): return s.send(503, b"")
            if p.endswith("/releases/tags/v0.8.2"): return s.send(200, open("/mnt/rel.json", "rb").read(), "application/json")
            if p.endswith("/issues/1/comments"):
                rows = [json.loads(x) for x in open("/mnt/comments.jsonl")]
                if os.path.exists("/tmp/no-approval"): rows = [r for r in rows if r["id"] != 9000000002]
                return s.send(200, json.dumps(rows).encode(), "application/json")
            return s.send(404, b"{}")
        if p.endswith("ai-research-harness.git/info/refs") and "service=git-upload-pack" in s.path and not os.path.exists("/tmp/dumb"):
            return s.send(200, b"001e# service=git-upload-pack\n0000" + s.git(["--advertise-refs"]), "application/x-git-upload-pack-advertisement")
        f = os.path.realpath(W + p)
        if not f.startswith(W + "/") or not os.path.isfile(f): return s.send(404, b"")
        s.send(200, open(f, "rb").read(), "text/plain")
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 443), H)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/mnt/cert.pem", "/mnt/key.pem")
srv.socket = c.wrap_socket(srv.socket, server_side=True)
os.setgroups([]); os.setgid(65534); os.setuid(65534)
srv.serve_forever()

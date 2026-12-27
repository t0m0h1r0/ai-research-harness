import http.server, json, os, ssl, sys, urllib.parse as u
W = "/mnt/www"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s, *a):
        with open("/tmp/srv.log", "a") as f: f.write(s.headers.get("Host", "") + " " + s.path + "\n")
    def send(s, code, b, t="application/octet-stream"):
        s.send_response(code); s.send_header("Content-Type", t); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_GET(s):
        p = u.urlparse(s.path).path
        if s.headers.get("Host", "").startswith("api."):
            if os.path.exists("/tmp/api-down"): return s.send(503, b"")
            if p.endswith("/releases/tags/v0.8.1"): return s.send(200, open("/mnt/rel.json", "rb").read(), "application/json")
            if p.endswith("/issues/1/comments"):
                rows = [json.loads(x) for x in open("/mnt/comments.jsonl")]
                if os.path.exists("/tmp/no-approval"): rows = [r for r in rows if r["id"] != 8114511610]
                return s.send(200, json.dumps(rows).encode(), "application/json")
            return s.send(404, b"{}")
        f = os.path.realpath(W + p)
        if not f.startswith(W + "/") or not os.path.isfile(f): return s.send(404, b"")
        s.send(200, open(f, "rb").read(), "text/plain")
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 443), H)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/mnt/cert.pem", "/mnt/key.pem")
srv.socket = c.wrap_socket(srv.socket, server_side=True)
os.setgroups([]); os.setgid(65534); os.setuid(65534)
srv.serve_forever()

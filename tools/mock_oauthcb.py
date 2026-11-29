import http.server
import socketserver
import json
import urllib.parse

PORT = 8888

class MockOAuthHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        print(f"[MOCK-OAUTH] Incoming GET: {self.path}")
        parsed = urllib.parse.urlparse(self.path)
        
        # Check endpoint
        if "check" in parsed.path:
            qs = urllib.parse.parse_qs(parsed.query)
            tid = qs.get("tid", ["unknown"])[0]
            print(f"[MOCK-OAUTH] Poll request for transaction id: {tid}")
            
            # Response matching Roon OauthcbService schema
            resp = {
                "status": "Success",
                "service_status": "Success",
                "tidal_status": "Success",
                "service_body": {
                    "access_token": "mock_tidal_access_token_letulong_2026",
                    "refresh_token": "mock_tidal_refresh_token_letulong_2026",
                    "token_type": "Bearer",
                    "expires_in": 604800,
                    "user": {
                        "userId": 99998888,
                        "email": "long@letulong.com",
                        "countryCode": "VN",
                        "username": "letulong"
                    }
                },
                "tidal_body": {
                    "access_token": "mock_tidal_access_token_letulong_2026",
                    "refresh_token": "mock_tidal_refresh_token_letulong_2026",
                    "token_type": "Bearer",
                    "expires_in": 604800,
                    "user": {
                        "userId": 99998888,
                        "email": "long@letulong.com",
                        "countryCode": "VN",
                        "username": "letulong"
                    }
                }
            }
            body = json.dumps(resp).encode('utf-8')
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            print("[MOCK-OAUTH] Returned 200 OK with OAuth payload!")
            return
            
        # Default response
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Mock OAuth Server Active\n")

    def log_message(self, format, *args):
        # Suppress default server log to avoid noise
        return

if __name__ == '__main__':
    with socketserver.TCPServer(("", PORT), MockOAuthHandler) as httpd:
        print(f"[MOCK-OAUTH] Server running on http://127.0.0.1:{PORT}")
        httpd.serve_forever()

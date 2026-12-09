#!/usr/bin/env python3
"""Serve the exact Pages docs tree over loopback for MVR owner review."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

class PreviewHandler(SimpleHTTPRequestHandler):
    def list_directory(self, path):
        self.send_error(404, "No directory listing")
        return None

    def end_headers(self):
        self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def main():
    bundled=Path(__file__).resolve().parent/"site"
    default=bundled if bundled.is_dir() else Path(__file__).resolve().parents[1]/"docs"
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",default=8844,type=int)
    parser.add_argument("--directory",default=default,type=Path)
    args=parser.parse_args()
    root=args.directory.resolve(strict=True)
    if not (root/"research/market-value-reconstruction/index.html").is_file():
        raise SystemExit("The candidate Pages artifact is missing")
    with ThreadingHTTPServer(("127.0.0.1",args.port),partial(PreviewHandler,directory=str(root))) as server:
        print(f"MVR preview: http://127.0.0.1:{args.port}/",flush=True)
        server.serve_forever()

if __name__=="__main__":
    main()

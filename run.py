"""Start Certificate Distributor with a production web server (waitress).

    python run.py            ->  http://127.0.0.1:8000
    python run.py --dev      ->  Flask debug server with auto-reload (for development only)
"""
import sys

from distributor import config, create_app

app = create_app()

if __name__ == "__main__":
    if config.HOST not in ("127.0.0.1", "localhost") and not config.ACCESS_PASSWORD:
        print("  [!] The app is reachable from other computers but APP_ACCESS_PASSWORD is empty. Set one in .env.")
    url = f"http://{'127.0.0.1' if config.HOST == '0.0.0.0' else config.HOST}:{config.PORT}"
    if "--dev" in sys.argv:
        app.run(host=config.HOST, port=config.PORT, debug=True, use_reloader=False)
    else:
        from waitress import serve
        print(f"\n  Certificate Distributor is running at {url}\n  (press Ctrl+C to stop)\n")
        serve(app, host=config.HOST, port=config.PORT, threads=8, channel_timeout=120,
              max_request_body_size=config.MAX_UPLOAD_MB * 1024 * 1024 + 65536, ident="CertificateDistributor")

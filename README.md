# Snapp Bridge

Snapp Bridge connects a Persian, right-to-left account administration panel to an Android WebView client. An administrator confirms ownership of a Snapp account through USSD and issues a ten-digit code with an expiration. The Android app uses the code to open the Snapp passenger web app, then uses a short-lived access reference for recurring checks.

## Local stack

Install Docker Engine with Docker Compose v2 and OpenSSL 3. From the repository root, run these commands as your regular account.

```bash
./ops/init-local.sh
docker compose up --build --wait
docker compose run --rm bootstrap
```

Open `https://localhost:8443` after trusting `ops/local-ca/Development.pem` in your development browser. The bootstrap username and password are in `.env`. The bootstrap command is safe to rerun for an existing username. The migration service applies Alembic upgrades before the API starts.

To connect a debug Android app running in the standard emulator, use these build-time settings from the Android repository. Replace the certificate path with the absolute path to the generated development CA certificate.

```bash
flutter run --dart-define=BRIDGE_API_URL=https://10.0.2.2:8443/api \
  --dart-define="BRIDGE_DEBUG_CA_BASE64=$(base64 -w0 /path/to/ops/local-ca/Development.pem)"
```

The public listener binds to loopback in the local configuration. Port `8080` redirects to HTTPS. Nginx publishes both host ports while the backend, database, Redis and panel listen on private Docker networks. Nginx verifies the API certificate against the internal CA before forwarding `/api` requests. Only the Nginx container's IP is trusted for proxy headers, and Nginx replaces the incoming forwarding headers.

If the proxy subnet overlaps an existing network, configure `PROXY_SUBNET`, `PROXY_DYNAMIC_RANGE` and `PROXY_IP` together. Place the fixed proxy IP inside the subnet and outside the range assigned dynamically to the other services.

```bash
curl --fail --cacert ops/local-ca/Development.pem https://localhost:8443/
docker compose ps -a
docker compose logs migrate backend nginx
```

## Production deployment

Generate `.env` and the internal API TLS pair with `./ops/init-local.sh`. Set `PUBLIC_HOST` to your domain, `LISTEN_ADDRESS` to `0.0.0.0`, `HTTP_PORT` to `80`, `HTTPS_PORT` to `443`, `TLS_HSTS_MAX_AGE` to `31536000` and `TLS_DIR` to your public certificate directory. Keep the chosen domain dedicated to the bridge. Set `BACKEND_UID` and `BACKEND_GID` to the owner of the internal key if the file owner differs from the generated configuration. Keep that key readable only by its owner.

Obtain a publicly trusted certificate for the configured domain. For example, run Certbot in standalone mode before starting Nginx, after pointing the DNS record at the host and making TCP port 80 available. Replace the example domain below.

```bash
bridge_domain=bridge.example.com
sudo certbot certonly --standalone -d "$bridge_domain"
sudo install -d -m 0700 /etc/snapp-bridge/tls
sudo install -m 0644 "/etc/letsencrypt/live/$bridge_domain/fullchain.pem" /etc/snapp-bridge/tls/fullchain.pem
sudo install -m 0600 "/etc/letsencrypt/live/$bridge_domain/privkey.pem" /etc/snapp-bridge/tls/privkey.pem
```

With `TLS_DIR=/etc/snapp-bridge/tls`, start the stack and create the first administrator using the same Compose commands as above. For certificate renewals, use a Certbot DNS challenge or free port 80 while the standalone challenge runs. Copy the renewed files into `TLS_DIR` and run `docker compose exec nginx nginx -s reload`. For the internal TLS certificate, rerun `./ops/init-local.sh` before its expiration and restart the backend. The script renews the internal leaf within two weeks of expiration. If you rotate the internal CA, recreate both TLS-using containers with `docker compose up -d --force-recreate backend nginx`.

Keep `.env`, the internal certificate material and MySQL backups private. Back up the encryption and code HMAC keys with the database because stored tokens and codes depend on them. Use URL-safe passwords for MySQL and Redis in Compose. Redis holds expiring OTP and rate-limit state in memory, so restarting it discards that state. Monitor service health and upstream failures through the structured backend and proxy logs. Set `ENABLE_API_DOCS=true` only when you intend to expose the API documentation through `/api/docs`.

## Access and revocation

1. In the panel, enter the account phone number and dial the displayed USSD string from that phone. The API exchanges a confirmed USSD login for Snapp tokens, encrypts them and issues a code. Pending logins live in Redis with a time limit.
2. In the Android app, enter the session's code. A successful exchange supplies the Snapp credentials and a short-lived bridge access reference. The app uses only the reference for periodic checks. The code lifetime defaults to 24 hours, and the reference lifetime defaults to 15 minutes. Both are configurable in `.env`.
3. Regenerating a code replaces the old code. Deactivating or deleting the session stops future exchanges and invalidates the app's authorization on its next check. The bridge controls its own exchange and checks. Once a Snapp credential has been delivered, Snapp controls its validity and any revocation at the upstream account.

The reverse OTP integration uses the Snapp headers and client settings in `.env.example`. `SNAPP_RAW_FINGERPRINT` supports a configured value if the upstream requires it. The automated tests simulate the upstream response and the USSD confirmation. A live check needs an authorized account and confirmation from its registered phone.

## Checks

Run backend checks with Python 3.12 or later in a virtual environment.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
ruff check .
black --check .
isort --check-only .
mypy
```

The backend test suite defaults to an isolated SQLite database and fake Redis. Set `TEST_DATABASE_URL` to an empty MySQL schema with a name ending in `_test` and `TEST_REDIS_URL` to a dedicated nonzero Redis database to exercise the real services. The suite migrates and resets test state. Point release builds of the Android app at the public HTTPS API address, including `/api`. The Android repository documents its configuration and tests.

```bash
cd admin
npm ci
npm test
npm run build
```

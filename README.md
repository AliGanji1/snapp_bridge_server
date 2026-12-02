# Snapp Bridge

Snapp Bridge connects a Persian account administration panel to an Android WebView client. An administrator confirms ownership of a Snapp account through USSD and issues a ten-digit code. The Android app exchanges the code for the Snapp web session and periodically checks its bridge access reference.

## Run the stack

Install Docker Engine, Docker Compose and Python 3. From the repository root, run these commands as your regular account.

```bash
./ops/init-local.sh
docker compose up --build --wait --remove-orphans
docker compose run --rm bootstrap
```

The initialization script creates `.env` with random secrets when the file is missing. Sign in with `BOOTSTRAP_ADMIN_PASSWORD` from that file. The bootstrap command preserves an existing administrator password. Keep `.env` and MySQL backups private. Back up the token encryption and code HMAC keys with the database so stored values remain readable.

Use the server's LAN IP in place of `192.168.1.20` to connect from another device.

| Service | Default address | Published port setting |
| --- | --- | --- |
| Admin panel | `http://192.168.1.20:8080` | `ADMIN_PORT` |
| API | `http://192.168.1.20:8000/api` | `API_PORT` |

Both services listen on `0.0.0.0`. MySQL and Redis are accessible on the private data network. Alembic applies upgrades before the API starts. The password-only upgrade retains the oldest administrator password and every existing Snapp session and code.

The panel makes API requests directly to the hostname in the browser address bar using `API_PORT`. Set `ADMIN_API_ORIGIN` to an absolute origin such as `http://api.example.com:8000` for a separate API address. `CORS_ALLOWED_ORIGINS` accepts a JSON array. Compose defaults to `["*"]` for LAN access from varying hostnames. Set it to the panel origins to limit cross-origin browser requests to specific addresses.

```dotenv
CORS_ALLOWED_ORIGINS='["http://192.168.1.20:8080","http://localhost:8080"]'
```

```bash
curl --fail http://localhost:8080/healthz
curl --fail http://localhost:8000/health/ready
docker compose ps -a
docker compose logs migrate backend admin
```

Set `ENABLE_API_DOCS=true` to show OpenAPI documentation at `/api/docs`.

## Android configuration

Point the app at the server's API address. Use `10.0.2.2` to reach the host from the standard Android emulator. On a physical device, use the server's LAN IP address and the published API port.

```bash
flutter run --dart-define=BRIDGE_API_URL=http://10.0.2.2:8000/api
```

## Access and revocation

1. Enter the account phone number in the panel and dial the displayed USSD string from that phone. The API encrypts the resulting Snapp credentials and issues a code after confirmation. Pending OTP challenges have a time limit and live in Redis.
2. Enter the code in the Android app. A successful exchange supplies the Snapp credentials and a renewable, short-lived access reference for background checks. The Snapp session and the issued code remain valid in the bridge until an administrative action changes them.
3. Regenerating a code replaces the old code. Deactivating or deleting a session invalidates the app's reference on its next check. Snapp controls the validity of its own delivered credentials.

The reverse OTP integration uses the upstream settings in `.env.example`. `SNAPP_RAW_FINGERPRINT` accepts an optional value. Automated tests simulate USSD confirmation. A live check requires an authorized account and confirmation from its registered phone. Restarting Redis discards pending OTP challenges and rate-limit state.

## Checks

Run the backend checks with Python 3.12 or later in a virtual environment.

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

The backend test suite defaults to an isolated SQLite database and fake Redis. Set `TEST_DATABASE_URL` to an empty MySQL schema with a name ending in `_test` and `TEST_REDIS_URL` to a dedicated nonzero Redis database to exercise the real services. The suite migrates and resets test state.

From the repository root, run the panel checks.

```bash
cd admin
npm ci
npm test
npm run build
```

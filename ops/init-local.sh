#!/usr/bin/env bash
set -euo pipefail
umask 077

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ ! -e .env ]]; then
    local_env=$(mktemp .env.XXXXXX)
    trap 'rm -f -- "$local_env"' EXIT
    while IFS= read -r line || [[ -n $line ]]; do
        case "$line" in
            TOKEN_ENCRYPTION_KEY=)
                printf '%s%s\n' "$line" "$(python3 -c 'from base64 import urlsafe_b64encode; from secrets import token_bytes; print(urlsafe_b64encode(token_bytes(32)).decode())')"
                ;;
            MYSQL_PASSWORD=|MYSQL_ROOT_PASSWORD=|REDIS_PASSWORD=|JWT_SECRET=|ACCESS_CODE_HMAC_KEY=|BOOTSTRAP_ADMIN_PASSWORD=)
                printf '%s%s\n' "$line" "$(python3 -c 'from secrets import token_hex; print(token_hex(32))')"
                ;;
            *) printf '%s\n' "$line" ;;
        esac
    done < .env.example > "$local_env"
    mv -n -- "$local_env" .env
fi

printf '%s\n' 'Local configuration is ready. The bootstrap password is in .env.'

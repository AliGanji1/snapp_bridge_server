#!/usr/bin/env bash
set -euo pipefail
umask 077

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ ! -e .env ]]; then
    local_env=$(mktemp .env.XXXXXX)
    trap 'rm -f -- "$local_env"' EXIT
    while IFS= read -r line || [[ -n $line ]]; do
        case "$line" in
            BACKEND_UID=*) printf 'BACKEND_UID=%s\n' "$(id -u)" ;;
            BACKEND_GID=*) printf 'BACKEND_GID=%s\n' "$(id -g)" ;;
            TOKEN_ENCRYPTION_KEY=)
                printf 'TOKEN_ENCRYPTION_KEY=%s\n' "$(openssl rand -base64 32 | tr '/+' '_-')"
                ;;
            MYSQL_PASSWORD=|MYSQL_ROOT_PASSWORD=|REDIS_PASSWORD=|JWT_SECRET=|ACCESS_CODE_HMAC_KEY=|BOOTSTRAP_ADMIN_PASSWORD=)
                printf '%s%s\n' "$line" "$(openssl rand -hex 32)"
                ;;
            *) printf '%s\n' "$line" ;;
        esac
    done < .env.example > "$local_env"
    mv -n -- "$local_env" .env
fi

generate_tls() (
    local certificate_dir=$1 ca_name=$2 server_name=$3 subject_alt_names=$4
    local ca_certificate="ops/local-ca/$ca_name.pem" ca_key="ops/local-ca/$ca_name.key"
    mkdir -p "$certificate_dir" ops/local-ca
    if [[ ! -f $ca_certificate || ! -f $ca_key ]]; then
        openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc \
            -days 3650 -sha256 -subj "/CN=Snapp Bridge $ca_name CA" \
            -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
            -addext 'keyUsage=critical,keyCertSign,cRLSign' \
            -keyout "$ca_key" -out "$ca_certificate"
    fi

    if [[ ! -f $certificate_dir/privkey.pem ]] ||
        ! openssl verify -CAfile "$ca_certificate" "$certificate_dir/fullchain.pem" >/dev/null 2>&1 ||
        ! openssl x509 -in "$certificate_dir/fullchain.pem" -checkend 1209600 -noout >/dev/null; then
        local_tls=$(mktemp -d "$certificate_dir/.new.XXXXXX")
        trap 'rm -rf -- "$local_tls"' EXIT
        openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -noenc \
            -sha256 -subj "/CN=$server_name" \
            -addext "subjectAltName=$subject_alt_names" \
            -addext 'basicConstraints=critical,CA:FALSE' \
            -addext 'keyUsage=critical,digitalSignature' \
            -addext 'extendedKeyUsage=serverAuth' \
            -keyout "$local_tls/privkey.pem" -out "$local_tls/server.csr"
        openssl x509 -req -days 365 -sha256 -copy_extensions copy \
            -in "$local_tls/server.csr" -CA "$ca_certificate" \
            -CAkey "$ca_key" -out "$local_tls/fullchain.pem"
        mv -- "$local_tls/privkey.pem" "$local_tls/fullchain.pem" "$certificate_dir/"
    fi
    cp -- "$ca_certificate" "$certificate_dir/ca.pem"
)

generate_tls ops/tls Development localhost DNS:localhost,IP:127.0.0.1,IP:10.0.2.2
generate_tls ops/internal-tls Backend backend DNS:backend,IP:127.0.0.1

printf '%s\n' 'Local configuration is ready. The bootstrap credentials are in .env.' \
    'Trust ops/local-ca/Development.pem on development clients before opening https://localhost:8443.'

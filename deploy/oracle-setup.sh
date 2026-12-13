#!/usr/bin/env bash
# WolfEdge — instalación en Oracle Cloud Always Free (Ubuntu 22.04/24.04, VM.Standard.A1.Flex ARM).
# Uso (como usuario ubuntu):   REPO_URL=https://github.com/<tu-usuario>/<tu-repo>.git DOMAIN=api.tudominio.duckdns.org bash deploy/oracle-setup.sh
# Es idempotente: puedes volver a ejecutarlo. NO imprime secretos en pantalla (quedan en /opt/wolfedge/backend/.env, permisos 600).
set -euo pipefail
: "${REPO_URL:?Define REPO_URL (URL git de tu repositorio con la carpeta backend/)}"
: "${DOMAIN:?Define DOMAIN (p. ej. wolfedge.duckdns.org) — Letsencrypt no emite certificados para IPs}"
APP=/opt/wolfedge
SUDO="sudo"

echo "==> Paquetes del sistema"
$SUDO apt-get update -y
$SUDO apt-get install -y nginx postgresql postgresql-contrib redis-server python3-venv python3-pip git logrotate certbot python3-certbot-nginx curl openssl
if [ "${INSTALL_DOCKER:-0}" = "1" ]; then $SUDO apt-get install -y docker.io docker-compose-v2 || $SUDO apt-get install -y docker.io; fi

echo "==> Usuario y directorios"
id wolfedge >/dev/null 2>&1 || $SUDO useradd --system --create-home --shell /usr/sbin/nologin wolfedge
$SUDO mkdir -p "$APP" /var/log/wolfedge
$SUDO chown -R wolfedge:wolfedge /var/log/wolfedge

echo "==> Código"
if [ -d "$APP/.git" ]; then $SUDO -u wolfedge git -C "$APP" pull --ff-only; else $SUDO rm -rf "$APP" && $SUDO git clone "$REPO_URL" "$APP" && $SUDO chown -R wolfedge:wolfedge "$APP"; fi
BACK="$APP/backend"; [ -d "$BACK" ] || BACK="$APP"      # admite repo con backend/ en la raíz o dentro de otra carpeta
[ -f "$BACK/requirements.txt" ] || { echo "No encuentro requirements.txt en $BACK"; exit 1; }

echo "==> PostgreSQL local"
DBPASS_FILE=/root/.wolfedge_dbpass
if [ ! -f "$DBPASS_FILE" ]; then $SUDO sh -c "openssl rand -hex 16 > $DBPASS_FILE && chmod 600 $DBPASS_FILE"; fi
DBPASS=$($SUDO cat "$DBPASS_FILE")
$SUDO -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='wolfedge'" | grep -q 1 || $SUDO -u postgres psql -c "CREATE USER wolfedge WITH PASSWORD '$DBPASS';"
$SUDO -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='wolfedge'" | grep -q 1 || $SUDO -u postgres createdb -O wolfedge wolfedge

echo "==> Redis solo en localhost"
$SUDO sed -i 's/^# *bind .*/bind 127.0.0.1 ::1/' /etc/redis/redis.conf || true
$SUDO systemctl enable --now redis-server

echo "==> Entorno Python"
$SUDO -u wolfedge python3 -m venv "$BACK/.venv"
$SUDO -u wolfedge "$BACK/.venv/bin/pip" install --upgrade pip
$SUDO -u wolfedge "$BACK/.venv/bin/pip" install -r "$BACK/requirements.txt" -r "$BACK/requirements-extras.txt"

echo "==> .env (solo si no existe)"
if [ ! -f "$BACK/.env" ]; then
  JWT=$(openssl rand -hex 32)
  $SUDO -u wolfedge sh -c "cat > $BACK/.env" <<ENVEOF
DATABASE_URL=postgresql+psycopg://wolfedge:${DBPASS}@localhost:5432/wolfedge
REDIS_URL=redis://localhost:6379/0
JWT_SECRET=${JWT}
CORS_ORIGINS=https://ronnygambler.github.io,http://localhost:5173
ADMIN_EMAIL=
ADMIN_PASSWORD=
ODDS_API_KEY=
API_FOOTBALL_KEY=
NEWSAPI_KEY=
ROTOWIRE_KEY=
SELF_PING_URL=http://localhost:8000/health
ENVEOF
  $SUDO chmod 600 "$BACK/.env"
  echo "   Creado $BACK/.env — EDÍTALO (ADMIN_EMAIL, ADMIN_PASSWORD, claves de proveedores) antes de seguir."
fi

echo "==> systemd, nginx y logrotate"
for f in wolfedge-api wolfedge-celery; do $SUDO sed "s#__BACK__#$BACK#g" "$APP/deploy/systemd/$f.service" | $SUDO tee /etc/systemd/system/$f.service >/dev/null; done
$SUDO sed "s#__DOMAIN__#$DOMAIN#g" "$APP/deploy/nginx-wolfedge.conf" | $SUDO tee /etc/nginx/sites-available/wolfedge >/dev/null
$SUDO ln -sf /etc/nginx/sites-available/wolfedge /etc/nginx/sites-enabled/wolfedge
$SUDO rm -f /etc/nginx/sites-enabled/default
$SUDO cp "$APP/deploy/logrotate-wolfedge.conf" /etc/logrotate.d/wolfedge
$SUDO nginx -t && $SUDO systemctl reload nginx
$SUDO systemctl daemon-reload

echo "==> Firewall de la VM (las imágenes de Oracle traen reglas iptables que bloquean 80/443)"
$SUDO iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null || $SUDO iptables -I INPUT 5 -p tcp --dport 80 -j ACCEPT
$SUDO iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || $SUDO iptables -I INPUT 5 -p tcp --dport 443 -j ACCEPT
$SUDO sh -c 'command -v netfilter-persistent >/dev/null && netfilter-persistent save || true'

cat <<MSG

LISTO. Pasos siguientes (README, secciones 5–8):
  1) Edita $BACK/.env
  2) cd $BACK && sudo -u wolfedge .venv/bin/alembic upgrade head
  3) cd $BACK && sudo -u wolfedge .venv/bin/python -m app.auth.seed_admin     (y luego borra ADMIN_PASSWORD del .env)
  4) sudo systemctl enable --now wolfedge-api wolfedge-celery
  5) sudo certbot --nginx -d $DOMAIN        (HTTPS + redirección HTTP→HTTPS)
  6) curl https://$DOMAIN/health
MSG

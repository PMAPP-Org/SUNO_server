#!/usr/bin/env bash
# SUNO — comprueba la segregación de redes del stack en marcha (ISO 27001
# A.8.22, ADR-0050). Falla si una frontera de red que debe existir no existe:
#
#   - Caddy (lo único expuesto a Internet) no resuelve ni alcanza `db:5432`,
#     ni ve a `worker`/`backup`; sí resuelve y alcanza `api:8000` (control
#     positivo: la prueba de verdad mide la red, no la ausencia de `nc`).
#   - `db` no tiene ruta por defecto: está solo en la red interna `backend`.
#   - `worker` sí la tiene (control positivo: necesita IMAP/Graph/R2).
#   - Con --monitoring: node-exporter y postgres-exporter sin ruta por
#     defecto; ni Prometheus ni blackbox alcanzan `db`.
#
# La ruta por defecto se lee de /proc/net/route (destino 00000000): no depende
# de que el runner tenga Internet ni de herramientas en las imágenes.
#
# Las conexiones se prueban por IP, no por nombre: el `nc` de las imágenes de
# Prometheus y blackbox puede no resolver los nombres de Compose (`bad address`)
# aunque el DNS responda. Por nombre, eso hacía fallar los controles positivos y
# daba por buena la frontera con `db` sin haberla probado.
#
# Uso (con el stack levantado; COMPOSE = el comando compose del workflow):
#   COMPOSE="docker compose --project-directory infra ..." \
#     bash infra/scripts/check_network_segregation.sh [--monitoring]
#
# Exit codes: 0 = segregación correcta, 1 = alguna frontera falla, 2 = uso.

set -euo pipefail

[ -n "${COMPOSE:-}" ] || { echo "Define COMPOSE (comando docker compose del stack)" >&2; exit 2; }
read -ra compose <<< "$COMPOSE"

monitoring=0
case "${1:-}" in
	"") ;;
	--monitoring) monitoring=1 ;;
	*) echo "uso: $0 [--monitoring]" >&2; exit 2 ;;
esac

failures=0
ok() { printf 'OK    %s\n' "$*"; }
bad() { printf 'FALLA %s\n' "$*"; failures=$((failures + 1)); }

# $1 = servicio. Escribe sus IPv4, una por cada red en la que está. Una red sin
# IPv4 sale vacía o como `invalid IP`, según la versión de Docker: se descarta.
addresses() {
	local id
	id="$("${compose[@]}" ps -q "$1")" && [ -n "$id" ] || return 1
	docker inspect -f '{{range .NetworkSettings.Networks}}{{println .IPAddress}}{{end}}' "$id" \
		| grep -E '^[0-9]+(\.[0-9]+){3}$'
}

# $1 = servicio de origen; $2 = servicio de destino; $3 = puerto. Éxito si
# conecta con alguna de las IPv4 del destino (3 s por cada una). Si el destino
# no tiene ninguna (contenedor caído), aborta: "sin datos" no es "sin conexión".
connects() {
	local ips ip
	ips="$(addresses "$2")" || { echo "No se pudo leer la IP de $2" >&2; exit 1; }
	for ip in $ips; do
		if "${compose[@]}" exec -T "$1" nc -z -w 3 "$ip" "$3" > /dev/null 2>&1; then return 0; fi
	done
	return 1
}

# $1 = servicio. Éxito si el contenedor tiene ruta por defecto. Si no se
# puede leer la tabla (contenedor caído), aborta: "sin datos" no es "sin ruta".
has_default_route() {
	local routes
	routes="$("${compose[@]}" exec -T "$1" cat /proc/net/route)" \
		|| { echo "No se pudo leer /proc/net/route de $1" >&2; exit 1; }
	awk 'NR > 1 && $2 == "00000000" { found = 1 } END { exit !found }' <<< "$routes"
}

if connects caddy api 8000; then ok "caddy → api:8000"; else bad "caddy no alcanza api:8000 (control positivo)"; fi
if connects caddy db 5432; then bad "caddy alcanza db:5432"; else ok "caddy ↛ db:5432"; fi
if "${compose[@]}" exec -T caddy getent hosts api > /dev/null 2>&1; then
	ok "caddy resuelve 'api' (control positivo)"
else
	bad "caddy no resuelve 'api' (control positivo)"
fi
for svc in db worker backup; do
	if "${compose[@]}" exec -T caddy getent hosts "$svc" > /dev/null 2>&1; then
		bad "caddy resuelve '$svc'"
	else
		ok "caddy no resuelve '$svc'"
	fi
done
if has_default_route db; then bad "db tiene ruta por defecto (salida a Internet)"; else ok "db sin ruta por defecto"; fi
if has_default_route worker; then ok "worker con ruta por defecto (control positivo)"; else bad "worker sin salida (IMAP/Graph/R2)"; fi

if [ "$monitoring" = 1 ]; then
	for svc in node-exporter postgres-exporter; do
		if has_default_route "$svc"; then bad "$svc tiene ruta por defecto"; else ok "$svc sin ruta por defecto"; fi
	done
	for svc in prometheus blackbox; do
		if connects "$svc" db 5432; then bad "$svc alcanza db:5432"; else ok "$svc ↛ db:5432"; fi
	done
	# Controles positivos de las mismas sondas.
	if connects prometheus api 8000; then ok "prometheus → api:8000"; else bad "prometheus no alcanza api:8000"; fi
	if connects blackbox caddy 443; then ok "blackbox → caddy:443"; else bad "blackbox no alcanza caddy:443"; fi
fi

if [ "$failures" -gt 0 ]; then
	echo "Segregación de redes: $failures frontera(s) fallan (ADR-0050)"
	exit 1
fi
echo "Segregación de redes correcta (ADR-0050)"

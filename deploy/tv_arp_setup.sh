#!/usr/bin/env bash
# TARS — entrada ARP fija para la TV TCL.
#
# Por qué: la TV en reposo NO contesta ARP. Sin una entrada ARP, el kernel no sabe a qué MAC
# mandar el Wake-on-LAN "unicast" a 192.168.1.54 y el paquete NUNCA sale de la laptop
# (sendto() no da error, el paquete se descarta en silencio). Funcionó el 22/11 solo porque
# la TV acababa de estar prendida y la ARP seguía en caché; días después: "La TV no respondió".
#
# Qué hace: instala un script de NetworkManager que, al conectarse a la Wi-Fi de casa,
# fija 192.168.1.54 → MAC de la TV (nud permanent), y lo aplica ya mismo.
#
# Uso:  sudo bash deploy/tv_arp_setup.sh
set -euo pipefail

TV_IP="${TV_IP:-192.168.1.54}"
TV_MAC="${TV_MAC:-44:0f:b4:12:fa:ee}"
HOME_UUID="${HOME_UUID:-2d73cf91-73d4-418c-a047-d598a83a4cdd}"   # conexión "ZARATE"
DISPATCH=/etc/NetworkManager/dispatcher.d/90-tars-tv-arp

if [ "$(id -u)" -ne 0 ]; then
  echo "Ejecuta con sudo: sudo bash $0" >&2
  exit 1
fi

cat > "$DISPATCH" <<EOF
#!/bin/sh
# TARS: ARP fija de la TV para Wake-on-LAN unicast. Generado por deploy/tv_arp_setup.sh
# Solo en la Wi-Fi de casa, para no secuestrar esa IP en otras redes.
[ "\$2" = "up" ] || exit 0
[ "\$CONNECTION_UUID" = "$HOME_UUID" ] || exit 0
ip neigh replace $TV_IP lladdr $TV_MAC dev "\$1" nud permanent 2>/dev/null || true
EOF
chown root:root "$DISPATCH"
chmod 755 "$DISPATCH"
echo "✔ Instalado $DISPATCH"

DEV="$(ip -4 route show default | awk '{print $5; exit}')"
ACTIVE_UUID="$(nmcli -g UUID,DEVICE connection show --active | awk -F: -v d="$DEV" '$2==d{print $1; exit}')"
if [ "$ACTIVE_UUID" = "$HOME_UUID" ]; then
  ip neigh replace "$TV_IP" lladdr "$TV_MAC" dev "$DEV" nud permanent
  echo "✔ Aplicado ahora en $DEV:"
  ip neigh show "$TV_IP"
else
  echo "ℹ No estás en la Wi-Fi de casa; se aplicará solo al conectarte."
fi

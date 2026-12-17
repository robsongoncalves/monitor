#!/usr/bin/env bash
# Executar NA SABIDONA: encaminha uma porta local ao node do Santos Dumont via login.
# SSH_LOGIN=usuario@login... SDUMONT_NODE=IP_DO_NODE bash scripts/sabidona/start_tunnel.sh
set -Eeuo pipefail
: "${SSH_LOGIN:?Informe SSH_LOGIN=usuario@login.sdumont2nd.lncc.br}"
: "${SDUMONT_NODE:?Informe SDUMONT_NODE com o hostname/IP do compute node alocado}"
TUNNEL_BIND="${TUNNEL_BIND:-127.0.0.1}"
TUNNEL_PORT="${TUNNEL_PORT:-8010}"
REMOTE_PORT="${REMOTE_PORT:-8010}"
ssh_options=(-N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3)
if [[ -n "${SSH_IDENTITY:-}" ]]; then ssh_options+=(-i "$SSH_IDENTITY"); fi
forward="$TUNNEL_BIND:$TUNNEL_PORT:$SDUMONT_NODE:$REMOTE_PORT"
echo "Tunel: $TUNNEL_BIND:$TUNNEL_PORT -> $SDUMONT_NODE:$REMOTE_PORT via $SSH_LOGIN"
if command -v autossh >/dev/null 2>&1; then
  exec autossh -M 0 "${ssh_options[@]}" -L "$forward" "$SSH_LOGIN"
fi
exec ssh "${ssh_options[@]}" -L "$forward" "$SSH_LOGIN"

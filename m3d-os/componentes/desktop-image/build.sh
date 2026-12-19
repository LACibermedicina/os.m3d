#!/bin/sh
# Monta a imagem do desktop (requer Buildroot e rede). Copia o agente e o shell para /opt/m3d da imagem.
set -e; BR=${1:?uso: build.sh CAMINHO_DO_BUILDROOT}; HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$HERE/overlay/opt/m3d"; cp "$HERE"/../m3d_agent.py "$HERE"/../m3d_boot_client.py "$HERE"/../m3d_auth.py "$HERE"/../shell.html "$HERE/overlay/opt/m3d/"
cp "$HERE/m3d_desktop_defconfig" "$BR/.config"; make -C "$BR" BR2_EXTERNAL="$HERE" olddefconfig && make -C "$BR"

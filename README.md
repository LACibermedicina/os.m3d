# OS.m3d.pro

Sistema de boot remoto com hub de soluções: painel do usuário, marketplace de apps em subdomínios, carteira única de créditos TM3D e console administrativo.

- **Painel:** https://os.m3d.pro · **Console:** https://admin.os.m3d.pro · **Apps:** `https://APP.os.m3d.pro`
- Documentação: [`docs/`](docs/00-LEIA-ME.md) · Hub e créditos: [`docs/11-HUB-DE-SOLUCOES.md`](docs/11-HUB-DE-SOLUCOES.md) · VPS: [`docs/12-VPS-E-ATUALIZACOES.md`](docs/12-VPS-E-ATUALIZACOES.md)

Cada push na `main` roda os testes e publica na VPS (`.github/workflows/publicar.yml`).

Depois de mudar algo em `m3d-os/`, atualize os checksums: `bash deploy/checksums.sh`.

# OS.m3d.pro 0.8.2

Sistema operativo dedicado e portátil de **boot remoto**: a estação (desktop, celular ou relógio) guarda só um núcleo mínimo; ao ligar, o usuário se autentica e o servidor entrega o perfil dele (apps, tema, políticas e dados). Tudo é administrado por um painel web em janelas.

## O que vem na distribuição

| Pasta ou arquivo | Conteúdo |
|---|---|
| m3d-os-completo.tar.gz | Pacote único de instalação (servidor, console, agente, shell, instaladores, PKI) |
| docs/ | Esta documentação (hotsite interativo em docs/index.html e guias em Markdown) |
| modelos-m3dapp/ | Pacotes base para criar apps e módulos (process, docker, pm2, módulo, app cliente) |
| prototipos/ | Simulações navegáveis em HTML (sala de controle, MVP interativo, console, estação, instalador) |
| marca/ | Logo voxel m3d.pro em SVG |
| SHA256SUMS | Checksums de todos os arquivos |

## Início rápido (servidor Linux)

```
tar xzf m3d-os-completo.tar.gz && cd m3d-os
nano plano.json            # defina servidor.host, usuários e estações
./instalar.sh --dry-run    # mostra o plano sem alterar nada
sudo ./instalar.sh         # instala e configura tudo
```

No Windows, use `instalar.bat` em um terminal de Administrador. O resultado fica em `saida/`: credenciais, pacotes das estações e `RELATORIO.md` (o que instalar em cada estação e como).

## Requisitos

- Python 3.9 ou superior. A biblioteca `cryptography` é instalada em ambiente virtual se faltar (precisa de internet).
- Linux é recomendado para o servidor. macOS e Windows geram a configuração de serviço, mas não foram executados nesses sistemas.
- Opcional: Docker e/ou PM2 para apps de terceiros; adb e libimobiledevice para instalar estações por cabo.

## Mapa dos documentos

1. **01-INSTALACAO**: instalar o servidor, plano.json, serviços, variáveis, portas, backup.
2. **02-GUIA-DO-ADMINISTRADOR**: cada janela do console e os fluxos do dia a dia.
3. **03-GUIA-DA-ESTACAO**: boot, cache offline, pacotes por estação e instalação por cabo.
4. **04-ARQUITETURA-E-SEGURANCA**: protocolo de boot, dados, ameaças e controles.
5. **05-REFERENCIA-API**: rotas do servidor com exemplos.
6. **06-FORMATO-M3DAPP**: como criar e instalar apps e módulos.
7. **07-OPERACAO-E-PROBLEMAS**: rotinas e solução de problemas.
8. **08-ESTADO-E-ROADMAP**: o que está pronto, testado e pendente.
9. **09-ELABORACAO-DE-PACOTES**: o mecanismo de elaboração, validação e instalação de pacotes.
10. **10-CONVERSOR-DE-WEB-APPS**: transformar web apps standalone em apps das estações.
11. **11-HUB-DE-SOLUCOES**: marketplace, carteira TM3D, subdomínios e integração de apps.
12. **12-VPS-E-ATUALIZACOES**: publicação pelo GitHub, portas, HTTPS, pagamentos e operação na VPS.

Com o servidor no ar, esta documentação também fica disponível no console (ícone 📚) e em `https://SERVIDOR:8443/docs/`.

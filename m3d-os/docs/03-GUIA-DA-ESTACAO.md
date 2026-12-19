# Guia da estação

## Como a estação funciona

1. O **agente** lê a pasta `provision/` (m3d.conf, ca.crt, device.crt, device.key).
2. Faz o boot remoto: autentica por SRP-6a sobre TLS 1.3 (com certificado de cliente se o mTLS estiver ativo).
3. Recebe o perfil (apps do usuário compatíveis com o tipo da estação), baixa os dados e sela o cache em disco com AES-256-GCM.
4. O **shell** (interface em janelas) abre em `http://127.0.0.1:7777`: login, área de trabalho, menu, janela Estação e janelas de apps.
5. **Sem rede**, o login abre o cache cifrado com a mesma senha, até o prazo da política de cache offline (24 h por padrão).

## Instalar o agente num computador

```
./instalar.sh --papel estacao --provision PASTA_PROVISION
```

Cria o serviço (systemd no Linux; launchd e Agendador de Tarefas ao entrar, no macOS e no Windows) e abre o shell em `http://127.0.0.1:7777`.

## Instalação por cabo (celular, relógio e pendrive bootável)

O pacote gerado para a estação traz `instalar.sh` (e `instalar.bat`), o instalador, o agente, o shell, as credenciais e o artefato da plataforma.

| Plataforma | Comando | Observações |
|---|---|---|
| linux (desktop) | `sudo sh instalar.sh --disk /dev/sdX` | Grava a imagem em um disco USB e **apaga o disco**. Só aceita disco USB sem partições montadas; confere o SHA-256 |
| macos (desktop) | `sudo sh instalar.sh` | Executa no próprio Mac e instala o .pkg |
| android (celular e relógio Wear OS) | `sh instalar.sh --serial SERIAL` | Requer adb e depuração USB; `--device-owner` define o modo dedicado em aparelho recém-restaurado |
| ios (iPhone e iPad) | `sh instalar.sh --udid UDID` | Requer libimobiledevice; a IPA precisa estar assinada |

Comandos úteis do instalador: `python3 m3d_installer.py detect` lista aparelhos e discos conectados; `--dry-run` simula; `apps list` mostra os artefatos do catálogo local.

## Apps web nas estações

Apps convertidos pelo [conversor de web apps](#/conversor) aparecem na área de trabalho como os demais. Ao abrir, o shell carrega o HTML (entregue pelo agente, guardado cifrado no cache, portanto disponível offline) em uma janela isolada. O `localStorage` do app é salvo por usuário e o app encontra `window.m3d` com o usuário, o tipo da estação e o modo (online ou offline).

## Limitações

- Celulares e relógios comerciais têm bootloader bloqueado: o sistema entra como app (launcher ou modo dedicado), não substitui o sistema do aparelho.
- Apple Watch não recebe instalação direta por cabo: o app vai embutido no iPhone pareado.
- A imagem bootável do desktop ainda precisa ser construída (receita em `componentes/desktop-image`).
- Os apps de Android, iOS e macOS ainda não existem como binários; o pacote sai sem artefato até você registrá-los.
- Só a Agenda tem módulo próprio no shell; os demais apps abrem uma janela informativa.

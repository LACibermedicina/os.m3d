# Estado e roadmap

## Estado atual (0.8.2)

| Área | Estado |
|---|---|
| Servidor, API e boot SRP com mTLS | Pronto e testado |
| Console web em janelas, 2FA, políticas e auditoria | Pronto; API testada, interface validada por simulação e por script |
| Desempenho em tempo real | Pronto; métricas reais testadas com carga de boots |
| Cache offline cifrado | Pronto e testado |
| Pacote por estação e instalador mestre | Pronto e testado no Linux |
| Apps e módulos .m3dapp (process, docker, pm2) | Pronto; process testado de verdade, docker e pm2 testados com simulação |
| Conversor de web apps e entrega às estações (iframe isolado, cache offline, localStorage por usuário) | Pronto; testado ponta a ponta no servidor, no boot, no cache offline e no agente; o shell foi validado por script |
| Hub: marketplace, carteira TM3D, subdomínios e cofre | Pronto; testado por script e em navegador (Chromium), em um só computador |
| Compra de créditos (Stripe e Mercado Pago) | Pronta; testada com servidores simulados, falta uma compra de teste na conta real |
| Publicação na VPS | Pronta; testada com nginx real em ambiente simulado, sem systemd nem Let's Encrypt reais |
| Entrada no painel com Google, Microsoft, Apple e link por e-mail | Pronta; testada com provedor e SMTP simulados, falta configurar e testar as contas reais |
| Primeiro acesso ao console (senha temporária, sem senha pelo túnel, link de uso único) | Pronto e testado; em uso na VPS |
| Console em https://os.m3d.pro/console | Pronto; testado com nginx real e em uso na VPS |
| Documentação em hotsite servida pelo console | Pronto; rota testada |
| Serviços em macOS e Windows | Arquivos gerados; não executados nesses sistemas |
| Interface em navegador real (arrastar janelas, toque) | Pendente de validação manual |
| Imagem bootável do desktop | Pendente (receita pronta) |
| App Android (celular e relógio), iOS, watchOS e macOS | Pendente |

## Roadmap

| Fase | Entrega |
|---|---|
| Concluída | Servidor, console, agente, shell, PKI, pacotes, instaladores, desempenho e apps .m3dapp |
| Próxima | App Android com SRP nativo; imagem do desktop com partição de configuração |
| Depois | iOS, watchOS e macOS (assinatura Apple); modo dedicado via MDM |
| Endurecimento | OPAQUE, rotação de certificados, assinatura de artefatos, limite de taxa, atualização automática do servidor |
| Escala | PostgreSQL, alta disponibilidade e atualização remota do núcleo |

## Riscos

| Risco | Mitigação |
|---|---|
| Bootloader bloqueado em celulares e relógios | Usar o shell como launcher ou modo dedicado e hardware aberto onde couber |
| Assinatura e distribuição na Apple | Conta Developer e MDM |
| Chave privada dentro do pacote da estação | Transporte seguro, revogação rápida, emissão no próprio aparelho no futuro |
| Servidor único | Backup frequente; alta disponibilidade na fase de escala |
| Apps de terceiros com acesso ao servidor | Instalação desativada por padrão; usar Docker |

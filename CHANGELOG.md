# Histórico de versões

## 0.8.2
- Link secreto de primeiro acesso ao console (`--link-admin NOME SHA256`): uso único, 24 h, funciona pela internet; o servidor guarda só o SHA-256.
- Console também em `https://DOMINIO/console`, sem depender do DNS de `admin.`.

## 0.8.1
- `--temp-admin NOME --sem-senha`: primeiro acesso ao console sem senha, só pelo túnel SSH, com troca e 2FA obrigatórios.

## 0.8.0
- Entrada no painel com Google, Microsoft e Apple, e por link enviado ao e-mail; os botões aparecem conforme o que estiver configurado.
- Cadastro aberto ou só por convite (`M3D_HUB_CADASTRO`); o administrador cadastra o e-mail de cada usuário no console.
- No painel: conectar outras contas e definir uma senha, que também vale nas estações. O login por senha aceita o e-mail.

## 0.7.1
- Senha temporária do console (`--temp-admin`): vale por 48 h, só pelo túnel SSH, e o primeiro acesso obriga a criar a senha definitiva e ativar o 2FA.

## 0.7.0
- Compra de créditos com Stripe Checkout ou Mercado Pago, usando as mesmas chaves do APPet; confirmação por webhook, pelo retorno e por conferência periódica; reembolso retira os créditos.
- Publicação na VPS pelo GitHub: portas livres acima de 1000, nginx, HTTPS por app, backup e volta automática à versão anterior.
- Chaves do servidor protegidas dos apps que rodam no mesmo usuário; endereços de escuta configuráveis.

## 0.6.0
- Hub de soluções: painel web do usuário, marketplace e carteira única de créditos TM3D (compra, licença única, assinatura, cobrança pelos apps, limites, estorno e auditoria).
- Importação de apps com publicação por usuário, gateway de subdomínios com entrada única e registro de apps externos.
- Cofre de dados por usuário e app, cifrado; localStorage dos web apps passa a acompanhar o usuário no hub.
- Console: janelas Marketplace e Créditos TM3D; formulários não são mais apagados enquanto se digita.
- Correções: a estação não abria web apps convertidos; janelas abriam sobre o logo e os ícones.

## 0.5.0
- Conversor de web apps standalone em apps das estações (console e linha de comando) e execução desses apps na estação (iframe isolado, bridge de localStorage, cache offline).
- Documentação em hotsite interativo com fluxogramas animados, servida pelo console em /docs/.
- Documentos novos: elaboração de pacotes e conversor de web apps.

## 0.4.0
- Apps e módulos instalados pelo console (pacotes .m3dapp) com runtimes process, docker e pm2, módulos de console isolados e pacotes base.
- Janela de desempenho em tempo real com métricas reais do servidor.
- Tema visual voxel e logo m3d.pro.
- Simulação standalone com 5 telas (sala de controle) e documentação completa.

## 0.3.0
- Console e estação em gerenciador de janelas; políticas editáveis; MVP interativo e playbook.

## 0.2.0
- SRP-6a, mTLS por estação e 2FA; console web; cache offline cifrado; instalador por cabo; instalador mestre multiplataforma e pacote único.

## 0.1.0
- Protótipo, servidor de boot e provisionamento e simulações.

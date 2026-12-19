# Instalação

## Papéis do instalador mestre

| Papel | Uso |
|---|---|
| servidor | Instala o m3d-server, configura o serviço, cria catálogo, usuários e estações e gera os pacotes |
| estacao | Instala o agente numa estação a partir da pasta provision de um pacote |
| ferramentas | Instala o que falta para instalar estações por cabo (adb, libimobiledevice) |
| detect | Só mostra o diagnóstico da máquina |

## O plano (plano.json)

| Campo | Significado |
|---|---|
| servidor.host | IP ou nome DNS do servidor (obrigatório; entra no certificado TLS) |
| servidor.prefixo | Pasta de instalação (padrão /opt/m3d; no Windows, C:\m3d) |
| servidor.porta_api / porta_admin | 8000 (dispositivos) e 8443 (console) |
| servidor.admin | Nome do administrador (padrão root) |
| servidor.mtls | true exige certificado de cliente por estação na API |
| servidor.permitir_admin | Lista de redes (CIDR) autorizadas a acessar o console |
| servidor.servico | true configura o serviço do sistema (systemd, launchd, Agendador de Tarefas) |
| servidor.instalacao_apps | true habilita a instalação de apps e módulos pelo console (executa código no servidor) |
| catalogo | Apps novos: id, nome, icone, tipos (desktop, phone, watch), descricao |
| usuarios | nome, apps liberados e, opcionalmente, senha (se omitida, é gerada) |
| estacoes | id, tipo, usuario e plataforma (linux, macos, android, ios) |
| artefatos | Arquivos instaláveis por plataforma e tipo (imagem, APK, PKG, IPA) |

## Execução

```
./instalar.sh detect                 # diagnóstico
./instalar.sh --dry-run              # simula
sudo ./instalar.sh                   # servidor + tudo do plano
sudo ./instalar.sh --papel servidor-minimo   # só o servidor
./instalar.sh --papel estacao --provision PASTA_PROVISION
```

Opções: `--plano ARQUIVO`, `--saida PASTA`, `--yes` (sem perguntas), `--sem-servico` (inicia em segundo plano, sem serviço).

Etapas do papel servidor: 0 verifica o SHA-256 dos componentes; 1 instala o servidor (CA, certificado TLS, segredo, administrador com 2FA); 2 configura o serviço e inicia; 3 cria catálogo, usuários, artefatos e estações; 4 gera um pacote por estação; 5 grava `saida/RELATORIO.md`; 6 prepara as ferramentas de instalação por cabo.

Arquivos gerados em `saida/`: `credenciais-admin.txt` (usuário, senha e segredo do 2FA), `credenciais-usuarios.txt`, `pacotes/` e `RELATORIO.md`. Contêm senhas: guarde com segurança e apague depois do uso.

## Serviço por sistema

| Sistema | Serviço |
|---|---|
| Linux | systemd, unidade m3d-server, usuário dedicado m3d, NoNewPrivileges e ProtectSystem=strict |
| macOS | launchd (LaunchDaemon no servidor; LaunchAgent na estação) |
| Windows | Agendador de Tarefas (ao iniciar; ao entrar, na estação) |

Sem privilégio de administrador, ou com `--sem-servico`, o servidor sobe em segundo plano e registra em `<prefixo>/server.log`.

## Variáveis de ambiente do servidor

Ficam em `<prefixo>/etc/m3d.env` (acesso restrito).

| Variável | Função |
|---|---|
| M3D_DB | Caminho do banco SQLite |
| M3D_SECRET | Segredo que assina tokens e sessões (trocar invalida todos) |
| M3D_API_PORT, M3D_ADMIN_PORT | Portas |
| M3D_CERT, M3D_KEY | Certificado TLS do servidor |
| M3D_CA | CA que assina as estações; ativa o mTLS na API |
| M3D_PUBLIC_URL | URL pública da API, gravada nos pacotes das estações |
| M3D_PKI_DIR | Pasta da PKI (inclui a chave da CA) |
| M3D_APPS_DIR | Pasta dos artefatos |
| M3D_ADMIN_ALLOW | Redes autorizadas no console (CIDR, separadas por vírgula) |
| M3D_ALLOW_APP_INSTALL | 1 habilita apps e módulos .m3dapp |
| M3D_SVC_DIR | Pasta dos apps instalados |
| M3D_PKG_MAX_MB | Tamanho máximo de um pacote (padrão 200) |
| M3D_HUB_URL, M3D_HUB_APPS_DOMAIN | Endereço do painel e domínio pai dos apps |
| M3D_HUB_PORT, M3D_HUB_API_PORT, M3D_HUB_BIND | Portas e endereço de escuta do hub |
| M3D_HUB_PLAIN, M3D_HUB_TRUST_PROXY | 1 quando um proxy termina o TLS |
| M3D_HUB_CERT, M3D_HUB_KEY | Certificado próprio do hub (padrão: o do servidor) |
| M3D_VAULT_KEY | Arquivo da chave do cofre (padrão: ao lado do banco) |
| STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, STRIPE_PMC_TEST, STRIPE_PMC_LIVE | Compra de créditos pelo Stripe |
| PAYMENT_PROVIDER, MERCADOPAGO_ACCESS_TOKEN | `mercadopago` para usar o Mercado Pago |
| M3D_PAY_NAME, M3D_PAY_CHECKOUT_URL, M3D_PAY_SECRET | Outro meio de pagamento, pelo contrato do guia do hub |
| M3D_VAULT_HEX | Chave do cofre direto no ambiente, no lugar do arquivo |
| M3D_API_BIND, M3D_ADMIN_BIND | Endereço de escuta da API e do console |
| M3D_DOCS_DIR | Pasta da documentação servida em /docs/ (padrão `<prefixo>/app/docs`) |

## Rede e certificados

- A documentação fica em `https://SERVIDOR:8443/docs/`, sem login, e respeita a lista de redes autorizadas.
- Libere as portas 8000, 8443 e a do hub (8090) no firewall. Restrinja o console com `permitir_admin` sempre que possível.
- O certificado do servidor é assinado pela CA própria. Para o navegador parar de avisar, importe `<prefixo>/data/pki/ca.crt` como autoridade confiável. As estações já recebem o ca.crt no pacote.
- Para expor o console na internet, coloque-o atrás de uma VPN ou de um proxy com restrição de acesso.

## Docker (ambiente de teste)

`docker compose up --build` na pasta `componentes/` sobe o servidor com um banco de teste (usuário teste e 2FA fixo). Não use em produção. O build da imagem não foi testado.

## Atualização, backup e remoção

- **Atualização do servidor (manual):** extraia o novo pacote, copie os arquivos de `componentes/` para `<prefixo>/app` e reinicie o serviço. Os dados em `<prefixo>/data` são preservados. A reaplicação do plano não atualiza os arquivos de um servidor já instalado.
- **Backup:** `<prefixo>/data/m3d.db`, `<prefixo>/data/pki` (inclui a chave da CA), `<prefixo>/data/apps`, `<prefixo>/data/services` e `<prefixo>/etc/m3d.env`.
- **Remoção:** pare e desabilite o serviço, apague a unidade de serviço e a pasta do prefixo.

# Formato .m3dapp: apps e módulos

Um pacote é um `.zip` ou `.tar.gz`:

```
m3dapp.json     manifesto (obrigatório, na raiz)
app/            arquivos do serviço (código, Dockerfile, scripts)
ui/index.html   somente módulos (até 512 KB)
README.md       opcional
```

Para começar, baixe um pacote base em `modelos-m3dapp/` (ou pela janela 🧩 Apps e módulos), edite e envie.

## Manifesto

| Campo | Regra |
|---|---|
| schema | 1 |
| id | a-z, 0-9 e hífen, 2 a 32 caracteres |
| name, version | Obrigatórios (version aceita letras, números, ponto, hífen e sublinhado) |
| description, icon | Opcionais |
| type | service, client ou module |
| kinds | desktop, phone e/ou watch: registra o app no catálogo das estações (obrigatório em client) |
| autostart | true: o servidor volta a iniciar o app ao reiniciar |
| web | Somente em client: caminho `app/....html` de um web app de página única (até 2 MB), entregue às estações |
| hub | Opcional: sugestões para o marketplace (veja o guia do hub de soluções) |

## type service (roda no servidor)

O campo `runtime` escolhe como:

**process**

```
"runtime": "process",
"process": { "cmd": ["python3", "server.py"], "cwd": "app", "port": 9301, "env": { "MENSAGEM": "Olá" } }
```

`cmd[0]` é um nome simples (python3, node) ou um caminho `app/arquivo`. Roda com os privilégios do servidor, sem isolamento.

**docker**

```
"runtime": "docker",
"docker": { "build": "app", "ports": ["9302:8080"], "env": {}, "data": true, "memory": "256m", "cpus": 0.5 }
```

Use `image` (imagem do registro) ou `build` (pasta com Dockerfile), nunca os dois. O servidor roda com `--cap-drop ALL`, `no-new-privileges`, limites de memória (até 2g) e CPU, e publica as portas só em 127.0.0.1. Com `data: true`, a pasta de dados do app é montada em /data.

**pm2**

```
"runtime": "pm2",
"pm2": { "script": "app/index.js", "args": [], "env": {}, "port": 9303, "instances": 1 }
```

O PM2 usa uma pasta própria (PM2_HOME) dentro dos dados do servidor.

## type client

Só registra o app no catálogo (exige `kinds`); libere aos usuários na janela Usuários. Com `web`, o HTML também é entregue às estações, que o abrem em janela isolada (veja o conversor de web apps).

## type module

Adiciona uma janela ao console, carregada de `ui/index.html` em um iframe com `sandbox="allow-scripts"`: sem acesso ao console, à sessão ou à rede do console.

## O que o app recebe

Variáveis de ambiente: `PORT` (se declarada), `M3D_APP_ID` e `M3D_APP_DATA` (pasta de dados, preservada em atualizações). O app **não** recebe as variáveis do servidor (como M3D_SECRET).

## Regras de validação

- Sem links simbólicos, sem caminhos absolutos ou com `..`, e só m3dapp.json, app/, ui/ e README ou LICENSE na raiz.
- Até 5000 arquivos, 500 MB descompactado e o limite de upload do servidor (200 MB por padrão).
- Portas de 1024 a 65535; variáveis de ambiente com nomes em maiúsculas.

## Ciclo de vida

1. Envie o arquivo; o servidor valida e mostra a prévia (manifesto, arquivos, SHA-256 e avisos).
2. Confirme com Instalar ou Instalar e iniciar. Reenviar o mesmo id atualiza o app e mantém os dados.
3. Inicie, pare, reinicie e veja os logs. Depois de reiniciar o servidor, os apps marcados como iniciados voltam sozinhos.
4. Desinstalar remove o app; com `purge`, remove também os dados.

## Segurança

Instalar um app executa código no servidor. A função vem **desativada**: habilite com `instalacao_apps: true` no plano ou `M3D_ALLOW_APP_INSTALL=1`. Instale só pacotes de origem confiável, rode o servidor com um usuário dedicado e prefira Docker para código de terceiros.

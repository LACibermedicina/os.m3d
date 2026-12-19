# Elaboração de pacotes

No ecossistema existem **três famílias de pacote**, cada uma com um mecanismo próprio:

| Família | Para quê | Quem produz |
|---|---|---|
| Pacote de app ou módulo (.m3dapp) | Levar um serviço, um app de estação ou uma janela de console ao servidor | Você (ou o conversor de web apps) |
| Pacote por estação (.zip) | Instalar uma estação específica, com as credenciais dela | O servidor, a pedido do administrador |
| Pacote único de instalação (.tar.gz) | Instalar o servidor e configurar tudo | A distribuição do OS.m3d.pro |

## Ciclo de vida de um app

[[flow:ciclo]]

## Como o servidor processa um pacote .m3dapp

[[flow:pacotes]]

O servidor executa estas etapas, em ordem, e interrompe na primeira falha, devolvendo o motivo:

1. **Recebimento:** o arquivo é gravado em disco (limite de 200 MB por padrão) enquanto o SHA-256 é calculado.
2. **Leitura segura:** aceita `.zip` e `.tar.gz`; recusa links simbólicos, caminhos absolutos ou com `..`, mais de 5000 arquivos e mais de 500 MB descompactado.
3. **Manifesto:** lê `m3dapp.json` (até 64 KB) e confere o JSON.
4. **Validação por tipo:** campos obrigatórios, runtime, portas, imagens, variáveis, caminhos e a existência dos arquivos citados.
5. **Extração controlada:** os arquivos vão para uma área temporária com limites de tamanho, e só o que está em `app/` pode ser executável.
6. **Prévia:** o administrador vê o manifesto, o número de arquivos, o SHA-256 e os avisos (por exemplo, "executa sem isolamento").
7. **Confirmação:** o pacote pendente vale por uma hora; instalar exige o token da prévia.
8. **Instalação:** substitui a versão anterior, preservando a pasta de dados do app.
9. **Registro:** grava o app no banco e, se declarar `kinds`, no catálogo das estações.
10. **Execução ou entrega:** inicia o serviço, abre o módulo no console ou entrega o app às estações no próximo boot.

## Passo a passo para criar um pacote

Estrutura da pasta do app:

```
meu-app/
  m3dapp.json
  app/
    server.py
  ui/
    index.html      (somente módulos)
```

Manifesto mínimo de um serviço:

```
{
  "schema": 1, "id": "meu-app", "name": "Meu App", "version": "1.0.0",
  "type": "service", "runtime": "process",
  "process": { "cmd": ["python3", "server.py"], "port": 9301 }
}
```

Empacotar e enviar:

```
cd meu-app && zip -r ../meu-app.m3dapp m3dapp.json app ui
# ou: tar czf ../meu-app.m3dapp m3dapp.json app ui
```

No console, abra 🧩 Apps e módulos, escolha o arquivo e clique em Enviar e validar. Confira a prévia, instale e, se for um serviço, inicie.

Atalho: baixe um pacote base em `modelos-m3dapp/` e edite o manifesto e os arquivos.

## Escolha do tipo

| Tipo | Quando usar | Resultado após instalar |
|---|---|---|
| service | O app precisa rodar no servidor (API, bot, tarefa) | Processo, contêiner Docker ou PM2 controlado pela janela Apps e módulos |
| client | O app deve aparecer nas estações | Entra no catálogo; com `web`, o app é entregue às estações e roda em janela isolada |
| module | Você quer uma ferramenta dentro do console | Janela nova, em iframe isolado |

Para transformar um web app pronto em app das estações sem escrever o manifesto à mão, use o [conversor de web apps](#/conversor).

## Pacotes por estação

Ao clicar em Gerar pacote na estação, o servidor monta um `.zip` com:

- `provision/`: `m3d.conf` (servidor, id e tipo), `ca.crt`, `device.crt` e `device.key` (emitidos na hora pela CA própria);
- `m3d_installer.py`, o agente, o shell e as bibliotecas de apoio;
- `apps/`: o artefato registrado para a plataforma e o tipo da estação, com o manifesto;
- `instalar.sh` e `instalar.bat`, já com o servidor, o id e os certificados preenchidos;
- `LEIA-ME.txt` com o comando de instalação da plataforma.

O pacote contém a **chave privada** da estação: trate-o como uma credencial.

## Pacote único de instalação

A distribuição reúne `componentes/` (código do servidor, console, agente, shell, instaladores), `plano.json`, `artefatos/` e `docs/`. Um arquivo `SHA256SUMS` lista o hash de cada componente; o instalador confere todos antes de começar e recusa arquivos alterados.

## Boas práticas e armadilhas

- Dê um `id` estável: reenviar o mesmo id atualiza o app e mantém os dados.
- Não coloque segredos dentro do pacote; use `env` no manifesto e dados em `M3D_APP_DATA`.
- Prefira Docker para código de terceiros; process e pm2 rodam sem isolamento.
- Mantenha o pacote pequeno: web apps de estação têm limite de 2 MB.
- Teste o pacote em um servidor de homologação antes de instalar em produção.

# Conversor de web apps

O conversor transforma um **web app standalone** (um arquivo HTML, ou uma pasta com `index.html`, CSS, scripts e imagens) em um **app do ecossistema**: um pacote `.m3dapp` do tipo `client` que as estações recebem no boot e abrem em uma janela isolada.

## Fluxo

[[flow:conversor]]

## O que ele aceita

- Um arquivo `.html`.
- Um `.zip` ou `.tar.gz` com `index.html` na raiz (ou dentro de uma única pasta) e os demais arquivos.
- Uma pasta, na ferramenta de linha de comando.

## O que o conversor faz

| No web app | Na conversão |
|---|---|
| `<link rel="stylesheet" href="x.css">` | Vira um bloco `<style>` com o CSS (resolvendo `@import`) |
| `url(...)` dentro do CSS (imagens, fontes) | Vira data URI |
| `<script src="x.js">` | Vira um `<script>` embutido |
| `<img>`, `<source>`, `<video>`, `<audio>`, `<track>`, `<input>` com arquivo local | O arquivo vira data URI |
| `<link rel="icon">` | O ícone vira data URI |
| Endereços externos (http, https, //) | Mantidos, com aviso: exigem internet na estação |
| Arquivos citados e não encontrados | Mantidos, com aviso |

O resultado final é **um único HTML** de até 2 MB. Se passar, o conversor recusa e diz o tamanho: reduza imagens, fontes ou mídia.

## O que não é suportado

- Navegação entre várias páginas HTML (o app deve ser de página única).
- IndexedDB, cookies e service workers (dentro do sandbox não funcionam). Use `localStorage`.
- A tag `<base>` e `srcset` (geram aviso).

## Como converter pelo web admin

1. Abra a janela **🔄 Conversor de web apps**.
2. Escolha o arquivo e preencha id, nome, ícone, versão, descrição e os tipos de estação (desktop, celular, relógio).
3. Clique em **Converter e pré-visualizar instalação**: o servidor mostra os arquivos incluídos e os avisos. Confirme em **Instalar**. Ou clique em **Converter e baixar .m3dapp** para guardar o pacote.
4. Em **Usuários**, marque o app para quem deve recebê-lo.
5. No próximo boot, a estação baixa o app e ele aparece na área de trabalho.

A instalação exige a função de apps habilitada no servidor; baixar o `.m3dapp` funciona sempre.

## Pela linha de comando

A ferramenta `m3d_webconv.py` roda sem o servidor, só com Python:

```
python3 m3d_webconv.py ./meu-web-app --id meu-app --name "Meu App" --icon 📘 --kinds desktop,phone -o meu-app.m3dapp
```

Ela imprime o relatório (arquivos incluídos e avisos). Envie o `.m3dapp` gerado pela janela 🧩 Apps e módulos.

## Como o app roda na estação

- O agente baixa o HTML do servidor (só se o app estiver liberado ao usuário e o tipo da estação for compatível) e o guarda **cifrado no cache**: funciona offline.
- O shell abre o app em um `iframe` com `sandbox`: o app não acessa o shell, a sessão nem os dados de outros apps.
- Uma **bridge** injetada pelo shell faz `localStorage` funcionar: os dados ficam salvos **por usuário e por app** na estação.
- O app encontra `window.m3d` com `user`, `kind` (tipo da estação), `id` e `mode` (online ou offline), para adaptar o layout (por exemplo, telas pequenas no relógio).

## Segurança

- O conversor só lê arquivos; não executa nada do web app.
- Recusa links simbólicos e caminhos fora do pacote.
- O app roda isolado na estação e é entregue só a quem foi liberado.
- Mesmo assim, instale somente web apps de origem confiável: eles executam código no navegador da estação.

## Experimente aqui

[[demo:conversor]]

## Dicas para adaptar um web app

- Prefira arquivos locais a CDNs: assim o app funciona offline.
- Faça o layout responsivo; o mesmo app pode abrir em desktop, celular e relógio.
- Guarde preferências com `localStorage`; para dados do usuário compartilhados entre estações, use um serviço instalado no servidor.
- Evite vídeos grandes e fontes pesadas por causa do limite de 2 MB.

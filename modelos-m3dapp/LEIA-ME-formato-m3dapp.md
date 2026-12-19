# Formato .m3dapp (OS.m3d.pro)

Um pacote é um .zip ou .tar.gz com:
  m3dapp.json     manifesto (obrigatório, na raiz)
  app/            arquivos do serviço (código, Dockerfile, scripts)
  ui/index.html   somente módulos: janela exibida no console (iframe isolado, 512 KB no máximo)

Campos do manifesto
  schema       1
  id           a-z, 0-9 e hífen (2 a 32)             name, version, description, icon
  type         service | client | module
  kinds        desktop/phone/watch: registra o app no catálogo das estações (obrigatório em client)
  autostart    true: o servidor volta a iniciar o app quando reiniciar

type service (roda no servidor), runtime:
  process  {cmd:[nome, args...], cwd:'app', port, env:{}}      cmd[0]: nome simples (python3, node) ou app/arquivo
  docker   {image | build:'app', ports:['9302:8080'], env:{}, data:true, memory:'256m', cpus:0.5}
           portas publicadas só em 127.0.0.1; --cap-drop ALL; no-new-privileges; data:true monta a pasta de dados em /data
  pm2      {script:'app/index.js', args:[], env:{}, port, instances:1}

O app recebe: PORT (se declarada), M3D_APP_ID e M3D_APP_DATA (pasta de dados que sobrevive a atualizações).
Regras: sem links simbólicos, sem caminhos fora de app/ e ui/, até 5000 arquivos e 500 MB descompactado.
Segurança: instalar um app executa código no servidor. Só instale pacotes de origem confiável; para código de terceiros use docker.

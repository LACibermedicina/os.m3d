# Guia do administrador

Acesse `https://SERVIDOR:8443`. O login pede usuário, senha e o código de 6 dígitos do 2FA (app autenticador ou o segredo gravado em `credenciais-admin.txt`). Após 5 falhas o login é bloqueado por um tempo. A sessão dura 30 minutos por padrão.

O console é um gerenciador de janelas: ícones na área de trabalho, menu (☰), barra de tarefas, e janelas que arrastam, redimensionam, minimizam e maximizam.

## Janelas

| Janela | O que faz |
|---|---|
| 📊 Dashboard | Indicadores, boots por hora, estações por tipo e últimos eventos |
| 🖥️ Estações | Lista, cadastro e detalhe de cada estação (apps efetivos, dados do usuário, certificado, eventos); revogar, reativar, excluir e gerar o pacote |
| 👥 Usuários | Criar, trocar senha e tema, ver dados, excluir e marcar os apps liberados |
| 📦 Apps e artefatos | Catálogo de apps (nome, ícone, tipos) e envio de artefatos (APK, IPA, PKG, imagem) com SHA-256 |
| 🛡️ Segurança | Incidentes das últimas 24 horas e auditoria filtrável por evento, usuário e estação |
| ⚙️ Configurações | Políticas editáveis sem reiniciar e informações do servidor |
| 📈 Desempenho | Métricas reais em tempo real (atualiza a cada 2 s) |
| 🧩 Apps e módulos | Instala pacotes .m3dapp, controla serviços, abre módulos e baixa pacotes base |
| 🔄 Conversor de web apps | Converte um web app standalone em app das estações e instala ou baixa o pacote |
| 📚 Documentação (ícone e menu) | Abre o hotsite de documentação em uma nova aba |

## Fluxos do dia a dia

**Novo usuário com apps.** Usuários, Novo usuário (senha com 8 ou mais caracteres); marque os apps. O app só aparece na estação se o tipo dela for suportado (d=desktop, p=celular, w=relógio).

**Nova estação.** Estações, Nova estação (id, tipo e usuário), Detalhes, Gerar pacote. Escolha a plataforma e leve o .zip ao computador que fará a instalação por cabo (veja o guia da estação).

**Liberar ou retirar um app.** Marque ou desmarque na janela Usuários. A mudança vale no próximo boot da estação.

**Perda ou roubo de uma estação.** Estações, Detalhes, Revogar. Troque também a senha do usuário. A tentativa seguinte de boot recebe 403 e fica na auditoria como revoked_boot.

**Novo app do catálogo.** Apps e artefatos, Novo app; depois libere aos usuários. Se o app precisa de binário, envie o artefato da plataforma e gere o pacote da estação de novo.

**Políticas.** Em Configurações:

| Política | Faixa | Padrão |
|---|---|---|
| Falhas de login até bloquear | 3 a 50 | 5 |
| Janela do bloqueio (s) | 60 a 86400 | 600 |
| Validade do token da estação (s) | 60 a 86400 | 900 |
| Sessão do console (s) | 300 a 86400 | 1800 |
| Cache offline permitido (horas) | 0 a 720 | 24 |

**Desempenho.** A janela mostra requisições por segundo (API e console), latência média e percentis, erros, CPU e memória do processo, estações online, boots e falhas por minuto, threads, sessões pendentes e tamanho do banco.

**Apps e módulos.** Veja o documento 06-FORMATO-M3DAPP. A função precisa estar habilitada no servidor (`instalacao_apps` ou `M3D_ALLOW_APP_INSTALL=1`).

## Boas práticas

- Guarde o segredo do 2FA em dois lugares seguros. Sem ele não há como entrar no console (a recuperação exige acesso ao servidor).
- Trate cada pacote de estação como uma credencial: ele contém a chave privada da estação.
- Revise a auditoria com frequência e restrinja o console por rede.

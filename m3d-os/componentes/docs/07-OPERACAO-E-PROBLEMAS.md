# Operação e solução de problemas

## Rotinas

| Situação | Passos |
|---|---|
| Nova estação | Console, Estações, cadastrar, Detalhes, Gerar pacote, instalar por cabo |
| Estação perdida | Revogar a estação, trocar a senha do usuário, conferir a auditoria |
| Novo app | Catálogo, liberar aos usuários, (opcional) enviar o artefato, novo boot |
| Atualizar artefato | Reenviar o arquivo e gerar os pacotes de novo |
| Trocar o segredo do servidor | Mudar M3D_SECRET em m3d.env e reiniciar: tokens e sessões antigos deixam de valer |
| Backup | m3d.db, vault.key (em local separado), pasta pki, pasta apps, pasta services e m3d.env |
| Incidente | Segurança, auditoria filtrada; revogar e bloquear |

## Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Boot recusado: 401 credenciais inválidas | Senha errada ou usuário inexistente | Confira a senha; troque-a no console se preciso |
| 429 conta bloqueada | Muitas falhas de login | Espere a janela do bloqueio ou ajuste a política |
| 403 dispositivo revogado | A estação foi revogada | Reative em Estações, Detalhes |
| 403 certificado inválido para este dispositivo | O certificado não é o do device_id | Use o pacote gerado para essa estação |
| Falha de conexão TLS sem certificado de cliente | mTLS ativo e a estação sem certificado | Use o provision do pacote da estação |
| Navegador avisa sobre o certificado | CA própria não é confiável no navegador | Importe pki/ca.crt como autoridade confiável |
| Login do console recusa o 2FA | Relógio do servidor ou do celular desajustado | Sincronize os relógios (NTP) |
| O servidor não responde no passo 2 do instalador | Erro na inicialização | Veja `<prefixo>/server.log` |
| Pacote da estação sai sem artefato | Artefato não registrado para a plataforma e tipo | Envie em Apps e artefatos e gere de novo |
| Cache offline expirado | Passou do prazo da política | Faça boot online ou aumente offline_cache_h |
| Instalação de apps desativada (403) | Função desligada | Defina M3D_ALLOW_APP_INSTALL=1 e reinicie |
| docker (ou pm2) indisponível | Ferramenta ausente ou sem permissão | Instale e dê acesso ao usuário do servidor |
| Upload recusado (413) | Arquivo acima do limite | Reduza o pacote ou aumente M3D_PKG_MAX_MB |
| ModuleNotFoundError cryptography | Dependência ausente | O instalador cria um ambiente virtual (precisa de internet) |

## Onde olhar

- Console, janela Segurança: auditoria de todos os eventos.
- Console, janela Desempenho: saúde do servidor em tempo real.
- `<prefixo>/server.log` (início em segundo plano) ou `journalctl -u m3d-server` (systemd).
- Logs de um app instalado: janela Apps e módulos, botão Logs.

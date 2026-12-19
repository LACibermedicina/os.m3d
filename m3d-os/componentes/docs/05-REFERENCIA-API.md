# Referência da API

Todas as rotas respondem JSON, exceto onde indicado. Erros têm o formato `{"error": "mensagem"}`.

## API dos dispositivos (porta 8000)

| Rota | Uso |
|---|---|
| POST /v1/boot/start | Corpo: user, device_id, kind (desktop, phone, watch), version, A. Resposta: sid, salt, B |
| POST /v1/boot/finish | Corpo: sid, M1. Resposta: M2, token, ttl, profile |
| GET /v1/bundle | Cabeçalho Authorization: Bearer TOKEN. Resposta: data |
| PUT /v1/bundle | Mesmo cabeçalho; corpo: data |
| GET /v1/webapp/ID | Mesmo cabeçalho; devolve `{html}` de um app web liberado ao usuário e compatível com a estação (403 se não liberado) |

Códigos: 401 credenciais inválidas ou sessão expirada, 403 dispositivo revogado ou certificado inválido, 429 conta bloqueada.

## Administração (porta 8443)

Primeiro obtenha a sessão e use-a em `Authorization: Bearer SESSAO`.

```
curl -s --cacert ca.crt -X POST https://SERVIDOR:8443/admin/login \
  -d '{"user":"root","password":"SENHA","otp":"123456"}'
```

| Rota | Uso |
|---|---|
| GET /admin/summary, devices, users, apps, artifacts, report, settings, metrics, catalog | Consultas |
| GET /admin/events?kind=&user=&device=&limit= | Auditoria (até 500) |
| GET /admin/devices/ID, GET /admin/users/NOME | Detalhes |
| POST /admin/users | name, password (8 ou mais), apps |
| POST /admin/users/NOME/apps, password, theme, delete | Gestão de usuário |
| POST /admin/devices | id, kind, user |
| POST /admin/devices/ID/revoke, unrevoke, delete | Gestão de estação |
| POST /admin/devices/ID/package | platform; devolve um .zip |
| POST /admin/apps, POST /admin/apps/ID/delete | Catálogo |
| POST /admin/artifacts?platform=&kind=&name=&version=&package= | Corpo: o arquivo (até 1 GiB) |
| POST /admin/artifacts/PLATAFORMA/TIPO/delete | Remove o artefato |
| POST /admin/settings | max_fails, lockout_s, token_ttl, session_s, offline_cache_h (inteiros dentro das faixas) |
| GET /docs/ e /docs/ARQUIVO.md | Documentação (sem login; respeita a lista de redes autorizadas) |

### Métricas (GET /admin/metrics)

Devolve séries dos últimos 60 s (series.api, adm, err, avg_ms) e valores atuais: p50, p95, p99, cpu_pct, rss_mb, threads, load, uptime_s, db_kb, sessoes_srp_pendentes, total, estacoes_online, boots_min e falhas_min.

### Apps e módulos (.m3dapp)

| Rota | Uso |
|---|---|
| GET /admin/packages | Itens instalados e capacidades (ativado, docker, pm2, max_mb) |
| GET /admin/packages/template?kind=process, docker, pm2, module ou client | Baixa o pacote base (.zip) |
| POST /admin/packages | Corpo: o arquivo; valida e devolve a prévia com um token |
| POST /admin/packages/TOKEN/install | start: true inicia após instalar |
| POST /admin/packages/ID/start, stop, restart, uninstall | Ciclo de vida (uninstall aceita purge: true) |
| GET /admin/packages/ID/logs, GET /admin/packages/ID/ui | Logs e interface de módulo |
| POST /admin/webconv?id=&name=&icon=&version=&description=&kinds=&download= | Corpo: .html, .zip ou .tar.gz. Converte em .m3dapp: com download=1 devolve o pacote; sem, devolve a prévia de instalação com o relatório da conversão |

Instalação desativada responde 403; arquivo acima do limite responde 413.

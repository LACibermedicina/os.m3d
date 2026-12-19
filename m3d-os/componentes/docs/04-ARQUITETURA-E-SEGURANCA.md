# Arquitetura e segurança

## Componentes

| Componente | Função | Arquivos |
|---|---|---|
| m3d-core | Núcleo mínimo imutável (Linux mínimo) | desktop-image/ |
| m3d-agent | Boot SRP, cache cifrado, serve o shell em 127.0.0.1:7777 | m3d_agent.py, m3d_boot_client.py, m3d_auth.py |
| m3d-shell | Interface em janelas da estação | shell.html |
| API dos dispositivos | Boot e bundle (porta 8000) | m3d_server.py |
| Console web admin | Administração em janelas (porta 8443) | console.html, m3d_admin_ext.py |
| Apps e módulos | Pacotes .m3dapp | m3d_packages.py |
| PKI | CA própria e certificados | m3d_pki.py |
| Instaladores | Por cabo e mestre | m3d_installer.py, m3d_setup.py |

## Boot remoto (SRP-6a)

| Passo | Mensagem |
|---|---|
| 1 | A estação envia POST /v1/boot/start com user, device_id, kind e A (valor público) |
| 2 | O servidor confere bloqueio, revogação e (com mTLS) se o CN do certificado é o device_id; responde sid, salt e B. Usuário inexistente recebe valores falsos |
| 3 | A estação calcula a prova M1 e envia POST /v1/boot/finish |
| 4 | O servidor confere M1; responde M2, token de 15 minutos e o perfil |
| 5 | A estação confere M2 (autentica o servidor), baixa o bundle e sela o cache |

A senha nunca trafega. O grupo SRP é o MODP de 2048 bits (RFC 3526 grupo 14) com SHA-256.

## Dados

Tabelas SQLite: users (salt, verificador SRP, apps, tema, dados), admins (scrypt e segredo TOTP), devices, apps, settings, events e packages. Senhas de usuários não são gravadas, só o verificador.

## Ameaças e controles

| Ameaça | Controle |
|---|---|
| Interceptação da senha | SRP-6a; TLS 1.3 por cima |
| Servidor falso | Conferência de M2; certificado assinado pela CA própria |
| Estação roubada ou clonada | mTLS por dispositivo, revogação imediata, cache cifrado pela senha |
| Força bruta | Bloqueio configurável; scrypt no administrador |
| Descoberta de usuários | Resposta com salt e B falsos |
| Acesso indevido ao console | TLS, senha + TOTP, sessão curta, lista de redes, bloqueio de login |
| Artefato adulterado | SHA-256 conferido antes de instalar |
| Gravação no disco errado | Só disco USB sem partições montadas, mais confirmação digitada |
| Pacote de app malicioso | Instalação desativada por padrão; validação do arquivo; confirmação; Docker com capacidades removidas; apps sem as variáveis do servidor |
| Módulo de console malicioso | iframe com sandbox sem acesso ao console |
| Pacote de estação vazado | Contém a chave privada: transportar com cuidado e revogar se vazar |

## Limitações conhecidas

- SRP-6a em vez de OPAQUE.
- A senha do administrador trafega dentro de TLS; no cadastro de usuário pelo console o servidor vê a senha uma vez.
- Sem rotação automática de certificados e sem alta disponibilidade (SQLite em um servidor).
- Cache offline protegido só pela senha (sem TPM ou enclave).
- Sem limite de taxa por IP.
- Apps do tipo process e pm2 não têm isolamento; prefira Docker para código de terceiros.

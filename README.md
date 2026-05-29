# TikTok Account Creator Bot

**Robô criador de contas TikTok** — fluxo quase totalmente via API HTTP, com servidor local de assinaturas.

| | |
|---|---|
| **Idioma** | [Português](#português) · [English](#english) |
| **Tipo** | ~**95% API** (requests) + ~**5% browser** (apenas assinaturas) |
| **Email** | Recomendado: **Outlook** ou **Gmail** |

---

## Português

### O que é este projeto?

Este robô automatiza o cadastro de uma conta TikTok por execução. Ele conversa diretamente com os endpoints web do TikTok (passport, registro, login) — **não abre o site no seu navegador para clicar em botões**.

Você informa manualmente:

1. O **e-mail** usado no cadastro  
2. O **código de 6 dígitos** que o TikTok envia para esse e-mail  

O robô gera senha e data de nascimento automaticamente e salva a conta criada em `accounts.txt`.

### Arquitetura: ~95% API, ~5% browser

| Parte | O quê | Tecnologia |
|-------|--------|------------|
| **~95% — API** | Sessão, cookies, `store_region`, verificação de idade, envio de código, registro, login, `auth_broadcast` | Python + `curl_cffi` (requests HTTP assinadas) |
| **~5% — Browser** | Gerar assinaturas **X-Bogus** e **X-Gnarly** exigidas pelo TikTok | Node.js + Puppeteer (`tiktok-signature/server.mjs`) |

O servidor de assinatura sobe **automaticamente** quando você roda `tiktok_creator.py` (porta `8080`). Na primeira vez pode levar **~60 segundos** enquanto o Chrome headless carrega o TikTok.

```text
┌─────────────────┐     HTTP (95%)      ┌──────────────────┐
│ tiktok_creator  │ ──────────────────► │  APIs TikTok     │
│     .py         │                     │  (passport/web)  │
└────────┬────────┘                     └──────────────────┘
         │ POST /signature (~5%)
         ▼
┌─────────────────┐
│ tiktok-signature/ │  Puppeteer → X-Bogus, X-Gnarly, cookies
│ server.mjs        │
└─────────────────┘
```

### E-mail recomendado: Outlook ou Gmail

Use um endereço que você consiga abrir na hora para copiar o código:

| Provedor | Por quê |
|----------|---------|
| **Outlook** (@outlook.com, @hotmail.com) | Entrega estável, boa compatibilidade com cadastros internacionais |
| **Gmail** (@gmail.com) | Fácil de criar, app/web rápidos para pegar o código |

Evite e-mails descartáveis ou domínios que o TikTok costuma bloquear. O robô **não lê sua caixa de entrada** — você cola o código no terminal quando for pedido.

### Requisitos

- **Python 3.10+**
- **Node.js 18+**
- **Google Chrome** (usado pelo Puppeteer no servidor de assinaturas)
- Conexão estável; **proxy residencial** costuma ajudar (opcional via `.env`)
- Um e-mail **Outlook** ou **Gmail** válido para receber o código TikTok

### Instalação

```bash
# 1. Dependências Python
pip install python-dotenv requests curl-cffi faker

# 2. Dependências do servidor de assinaturas
cd tiktok-signature
npm install
cd ..
```

O caminho do servidor de assinaturas é resolvido **automaticamente** (`tiktok-signature/` na mesma pasta que `tiktok_creator.py`).

### Configuração

Crie um arquivo `.env` na raiz do projeto (opcional, mas recomendado se usar proxy):

```env
PROXY=http://user:pass@host:port
PROXY_ENABLED=true
PROXY_HOST=host:port
PROXY_USER=
PROXY_PASS=
```

### Como usar

1. Abra o terminal na pasta do projeto.  
2. Execute:

```bash
python tiktok_creator.py
```

3. Aguarde a mensagem de que o servidor de assinaturas está pronto.  
4. Digite o e-mail quando solicitado:

```text
Enter email for TikTok registration: seu.email@gmail.com
```

5. O robô envia o código para esse e-mail. Abra **Gmail** ou **Outlook**, copie o código de 6 dígitos e cole no terminal:

```text
Enter the 6-digit verification code from your email: 123456
```

6. Se der certo, a conta é salva em `accounts.txt`.

### Arquivos gerados

| Arquivo | Formato | Descrição |
|---------|---------|-----------|
| `accounts.txt` | `username:password:email:sessionid` | Contas criadas com sucesso |
| `failed_accounts.txt` | `email:creation_failed` | Tentativas que falharam |

### Fluxo resumido (API)

1. Inicializar sessão (`GET tiktok.com`)  
2. `store_region` (3 domínios)  
3. Verificação de idade  
4. Obter domínio passport  
5. `send_code` → e-mail com código  
6. **Você informa o código**  
7. `register_verify_login`  
8. `auth_broadcast` + relogin + `auth_broadcast`  

### Solução de problemas

| Problema | O que tentar |
|----------|----------------|
| Servidor de assinaturas não sobe em 90s | Feche outros `node.exe`, libere a porta 8080, rode `cd tiktok-signature && npm install` de novo |
| `send_code` falha | Troque proxy, use outro e-mail Outlook/Gmail, aguarde alguns minutos |
| Código inválido | Use o código mais recente (6 dígitos, sem espaços) |
| Erro de assinatura / `error_code 4` | Reinicie o script para recriar cookies no servidor de assinaturas |

---

## English

### What is this project?

This bot automates creating **one TikTok account per run**. It talks directly to TikTok’s web APIs (passport, registration, login) — **it does not drive the website in your desktop browser**.

You provide manually:

1. The **email** used for signup  
2. The **6-digit code** TikTok sends to that inbox  

The bot auto-generates password and birthday and saves the account to `accounts.txt`.

### Architecture: ~95% API, ~5% browser

| Part | What | Tech |
|------|------|------|
| **~95% — API** | Session, cookies, `store_region`, age check, send code, register, login, `auth_broadcast` | Python + `curl_cffi` (signed HTTP) |
| **~5% — Browser** | **X-Bogus** and **X-Gnarly** signatures required by TikTok | Node.js + Puppeteer (`tiktok-signature/server.mjs`) |

The signature server starts **automatically** when you run `tiktok_creator.py` (port `8080`). First launch may take **~60 seconds** while headless Chrome loads TikTok.

```text
┌─────────────────┐     HTTP (95%)      ┌──────────────────┐
│ tiktok_creator  │ ──────────────────► │  TikTok APIs     │
│     .py         │                     │  (passport/web)  │
└────────┬────────┘                     └──────────────────┘
         │ POST /signature (~5%)
         ▼
┌─────────────────┐
│ tiktok-signature/ │  Puppeteer → X-Bogus, X-Gnarly, cookies
│ server.mjs        │
└─────────────────┘
```

### Recommended email: Outlook or Gmail

Use an inbox you can open immediately to copy the code:

| Provider | Why |
|----------|-----|
| **Outlook** (@outlook.com, @hotmail.com) | Reliable delivery, good fit for international signups |
| **Gmail** (@gmail.com) | Easy to create; fast web/app access for the code |

Avoid throwaway domains TikTok often blocks. The bot **does not read your mailbox** — you paste the code in the terminal when prompted.

### Requirements

- **Python 3.10+**
- **Node.js 18+**
- **Google Chrome** (for Puppeteer in the signature server)
- Stable connection; **residential proxy** often helps (optional via `.env`)
- A valid **Outlook** or **Gmail** address to receive the TikTok code

### Installation

```bash
# 1. Python dependencies
pip install python-dotenv requests curl-cffi faker

# 2. Signature server dependencies
cd tiktok-signature
npm install
cd ..
```

The signature server path is resolved **automatically** (`tiktok-signature/` next to `tiktok_creator.py`).

### Configuration

Create a `.env` file in the project root (optional; recommended if using a proxy):

```env
PROXY=http://user:pass@host:port
PROXY_ENABLED=true
PROXY_HOST=host:port
PROXY_USER=
PROXY_PASS=
```

### How to use

1. Open a terminal in the project folder.  
2. Run:

```bash
python tiktok_creator.py
```

3. Wait until the signature server is ready.  
4. Enter your email when prompted:

```text
Enter email for TikTok registration: your.email@gmail.com
```

5. The bot triggers TikTok’s verification email. Open **Gmail** or **Outlook**, copy the 6-digit code, and paste it:

```text
Enter the 6-digit verification code from your email: 123456
```

6. On success, the account is appended to `accounts.txt`.

### Output files

| File | Format | Description |
|------|--------|-------------|
| `accounts.txt` | `username:password:email:sessionid` | Successfully created accounts |
| `failed_accounts.txt` | `email:creation_failed` | Failed attempts |

### Flow overview (API)

1. Init session (`GET tiktok.com`)  
2. `store_region` (3 domains)  
3. Age verification  
4. Resolve passport domain  
5. `send_code` → email with code  
6. **You enter the code**  
7. `register_verify_login`  
8. `auth_broadcast` + relogin + `auth_broadcast`  

### Troubleshooting

| Issue | Try |
|-------|-----|
| Signature server not ready in 90s | Kill other `node.exe`, free port 8080, rerun `cd tiktok-signature && npm install` |
| `send_code` fails | Change proxy, try another Outlook/Gmail, wait a few minutes |
| Invalid code | Use the latest 6-digit code (no spaces) |
| Signature / `error_code 4` | Restart the script to refresh sig-server cookies |

---

## Disclaimer / Aviso legal

This tool is for educational purposes. Automating account creation may violate TikTok’s Terms of Service. Use responsibly and at your own risk.

Este projeto é para fins educacionais. Automatizar cadastros pode violar os Termos de Uso do TikTok. Use por sua conta e risco.

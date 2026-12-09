# Meu App de Finanças — Servidor Local + Web (`app-financas-web`)

Aplicação web local-first em rede doméstica (LAN) com backend **FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16**, frontend **React 19 + TypeScript estrito + Vite + Tailwind + TanStack Query**, proxy reverso HTTPS **Caddy 2.9** e protocolo de sincronização **Sync V1** em paridade com `JonnConstantino/app-financas-android` (`82578f4c3efba87484865dfa2739691d165bf4f6`).

> **Princípios de segurança e integridade:**
> - **Zero exposição na internet:** serviço vinculado estritamente a `127.0.0.1` ou ao IP interno da sua LAN (`LAN_BIND_IP`). Nunca faça port-forwarding no roteador.
> - **Exatidão monetária absoluta:** todos os valores usam centavos inteiros (`BIGINT` no banco, `int` no Python, `BigInt` no TypeScript, strings decimais na API v1) — zero `float`.
> - **Journal unificado:** toda mutação web passa pelo barramento de comandos semânticos e gera commit atômico no journal global para sincronização com dispositivos Android.

---

## 1. Pré-requisitos

- Linux (ou WSL2/macOS) com **Docker** e **Docker Compose v2**
- Para desenvolvimento local fora de container: **Python 3.11+** e **Node.js 20+**

---

## 2. Subida Reproduzível em Produção Doméstica (Docker Compose)

### 2.1 Configurar variáveis de ambiente
```bash
cp .env.example .env
```
Edite `.env` com valores reais (nunca versione `.env`):
```env
POSTGRES_DB=financas
POSTGRES_USER=financas
POSTGRES_PASSWORD=<SENHA_FORTE_POSTGRES_ALEATORIA>
DATABASE_URL=postgresql+psycopg://financas:<SENHA_FORTE_POSTGRES_ALEATORIA>@postgres:5432/financas

APP_ENV=production
APP_DOMAIN=financas.home.arpa
APP_ORIGIN=https://financas.home.arpa
LAN_BIND_IP=192.168.1.50   # Substitua pelo IP fixo LAN deste servidor (ou 127.0.0.1 para uso apenas local)
FINANCIAL_TIMEZONE=America/Sao_Paulo
COOKIE_SECURE=true
```

### 2.2 Construir e iniciar os containers
```bash
docker compose up -d --build
docker compose ps
```
Os três serviços (`postgres`, `api` e `caddy`) devem aparecer como `healthy`.

### 2.3 Aplicar migrations e criar o proprietário local (CLI segura)
Não existe usuário ou senha padrão. Crie o proprietário via CLI interativa (mínimo 12 caracteres):
```bash
docker compose exec api alembic upgrade head
docker compose exec -it api python -m app.cli init-owner \
  --username jhonatan \
  --display-name "Jhonatan" \
  --timezone America/Sao_Paulo
```
Valide a saúde mínima da API:
```bash
curl -k https://financas.home.arpa/api/v1/health
# Esperado: {"service":"financas","protocolVersion":1}
```

---

## 3. DNS Doméstico (`financas.home.arpa`)

Utilize um nome interno RFC 8375 (`.home.arpa`), **nunca** um domínio público apontado para IP externo:

1. **Roteador / Pi-hole / AdGuard Home / Unbound (recomendado para toda a LAN):**
   - Crie um registro DNS local `A`:
     - Domínio: `financas.home.arpa`
     - IP: `<IP_FIXO_LAN_DO_SERVIDOR>` (ex.: `192.168.1.50`)
   - Configure reserva DHCP no roteador para manter o IP do servidor fixo.
2. **Teste rápido em uma máquina Linux/macOS/Windows (`/etc/hosts`):**
   ```text
   192.168.1.50 financas.home.arpa
   ```
   *(No Windows: `C:\Windows\System32\drivers\etc\hosts` como Administrador.)*

---

## 4. TLS Local e Instalação da CA Interna do Caddy

O [`infra/caddy/Caddyfile`](infra/caddy/Caddyfile) usa `tls internal`, gerando uma Autoridade Certificadora (CA) própria e persistida no volume `caddy_data`.

### 4.1 Extrair o certificado raiz (`root.crt`)
```bash
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./financas-local-ca.crt
```

### 4.2 Instalar a CA nos clientes da LAN
- **Linux (Ubuntu/Debian):**
  ```bash
  sudo cp financas-local-ca.crt /usr/local/share/ca-certificates/financas-local-ca.crt
  sudo update-ca-certificates
  ```
  *(Para Chrome/Chromium no Linux, importe também em `chrome://settings/certificates` → Autoridades → Importar.)*
- **Windows:** clique duplo em `financas-local-ca.crt` → *Instalar Certificado* → *Máquina Local* → *Autoridades de Certificação Raiz Confiáveis*.
- **macOS:** abra no *Acesso às Chaves* (Sistema) e defina confiança como *Sempre Confiar*.
- **Android (dispositivo físico):**
  1. Copie `financas-local-ca.crt` para o aparelho.
  2. Vá em *Configurações → Segurança → Criptografia e credenciais → Instalar um certificado → Certificado de CA*.
  3. No aplicativo `app-financas-android`, certifique-se de configurar `network_security_config.xml` aceitando `<certificates src="user" />` apenas para o domínio da LAN doméstica (ou CA pinada) quando implementar o cliente Sync V1.

---

## 5. Firewall (Isolamento Estrito à LAN)

Permita acesso às portas `80/tcp` e `443/tcp` **exclusivamente** a partir da sub-rede da sua LAN (ex.: `192.168.1.0/24`) e nunca exponha PostgreSQL (`5432`) nem FastAPI (`8000`) no host.

### Exemplo com UFW (Ubuntu/Debian)
```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 192.168.1.0/24 to any port 80 proto tcp comment "Financas LAN HTTP->HTTPS"
sudo ufw allow from 192.168.1.0/24 to any port 443 proto tcp comment "Financas LAN HTTPS"
sudo ufw enable
sudo ufw status verbose
```

### Exemplo com `nftables`
```nft
table inet filter {
  chain input {
    type filter hook input priority 0; policy drop;
    iif "lo" accept
    ct state established,related accept
    ip saddr 192.168.1.0/24 tcp dport { 80, 443 } accept
  }
}
```
> **Atenção:** o `docker-compose.yml` já faz bind explícito em `${LAN_BIND_IP:-127.0.0.1}:80/443` e mantém `postgres` e `api` apenas na rede interna `internal`. Nunca habilite UPnP ou encaminhamento de portas no roteador.

---

## 6. Backup e Restauração

Existem **duas camadas complementares** de backup:

### 6.1 Backup Portável Criptografado (compatível com Android `MY_FINANCE_BACKUP` v1)
- **Via Interface Web:** menu **Backup e Conflitos** (`/backup`):
  - **Exportar:** informa senha forte → gera arquivo `.json` criptografado com PBKDF2-HMAC-SHA256 (120.000 iterações) + AES-256-GCM + SHA-256.
  - **Prévia e Restauração:** envia o arquivo → valida integridade e saldo consolidado antes de confirmar → exige marcação explícita `confirmReplace` → rotaciona automaticamente o `epoch` (forçando `join` nos dispositivos Android) e oferece revogação imediata de todos os dispositivos pareados.

### 6.2 Backup e Restauração de Infraestrutura PostgreSQL
- **Backup (`pg_dump` custom format):**
  ```bash
  ./infra/scripts/backup_postgres.sh ./backups
  ```
- **Restauração autoritativa com rotação obrigatória de `epoch`:**
  ```bash
  ./infra/scripts/restore_postgres.sh ./backups/financas-YYYYMMDD-HHMMSS.dump
  ```
  O script restaura o dump, aplica `alembic upgrade head` e executa automaticamente `python -m app.cli rotate-epoch` para evitar inconsistência de cursor com dispositivos Android já sincronizados.

---

## 7. Atualização e Rollback

### 7.1 Procedimento de atualização segura
```bash
# 1. Backup obrigatório antes de qualquer atualização
./infra/scripts/backup_postgres.sh ./backups

# 2. Obter nova versão e reconstruir imagens
git pull --ff-only
docker compose build

# 3. Subir nova versão e aplicar migrations
docker compose up -d
docker compose exec api alembic upgrade head

# 4. Verificar saúde e configuração
docker compose exec api python -m app.cli check-config
curl -k https://financas.home.arpa/api/v1/health
```

### 7.2 Procedimento de rollback
Caso uma atualização apresente falha:
```bash
# 1. Parar aplicação mantendo PostgreSQL ativo (ou derrubar tudo se for restaurar dump)
git checkout <COMMIT_ANTERIOR_ESTAVEL>
docker compose build

# 2. Se houve migration incompatível, restaurar o dump pré-atualização (já executa rotate-epoch)
./infra/scripts/restore_postgres.sh ./backups/financas-<TIMESTAMP_PRE_UPDATE>.dump

# 3. Subir versão anterior e validar
docker compose up -d
curl -k https://financas.home.arpa/api/v1/health
```

---

## 8. Execução de Testes (Desenvolvimento e Verificação)

### Backend (Pytest — 41 testes)
```bash
# Modo offline (SQLite — 39 testes + 2 PG pulados)
backend/.venv/bin/pytest -v backend/tests

# Modo completo contra PostgreSQL 16 real (41/41 testes)
TEST_POSTGRES_URL="postgresql+psycopg://user:pass@127.0.0.1:5432/financas_test" \
  backend/.venv/bin/pytest -v backend/tests
```

### Frontend (TypeScript estrito + Vitest — 13 testes + Build)
```bash
npm --prefix frontend run typecheck
npm --prefix frontend run test
npm --prefix frontend run build
```

### End-to-End (Playwright contra stack Compose HTTPS real)
```bash
E2E_BASE_URL=https://localhost:18443 npm --prefix frontend run test:e2e
```

---

## 9. Documentos Técnicos do Repositório

- [`ESPECIFICACAO_FINANCAS_WEB.md`](ESPECIFICACAO_FINANCAS_WEB.md) — especificação do produto web
- [`CONTRATO_SYNC_V1.md`](CONTRATO_SYNC_V1.md) — contrato normativo Sync V1
- [`ANDROID_PARITY.md`](ANDROID_PARITY.md) — inventário completo de paridade Android (`82578f4c3efba87484865dfa2739691d165bf4f6`)
- [`contracts/openapi-v1.yaml`](contracts/openapi-v1.yaml) & [`contracts/CONTRACT_FREEZE_V1.md`](contracts/CONTRACT_FREEZE_V1.md) — contrato API v1 congelado e divergências documentadas
- [`contracts/command-catalog-v1.md`](contracts/command-catalog-v1.md) — catálogo dos 46 comandos semânticos
- [`WEB_REVIEW_REPORT.md`](WEB_REVIEW_REPORT.md) — relatório final de auditoria e evidências de teste
- [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) — status consolidado por fase
